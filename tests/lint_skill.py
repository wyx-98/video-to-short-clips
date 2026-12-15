"""离线检查技能仓库的脚本和文档。"""

import ast
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
COMMANDS = (
    "doctor", "config", "fetch", "transcribe", "find",
    "cut", "render", "cover", "frames", "status",
)
FORBIDDEN = re.compile(
    r"/Users/|bilibili-to-douyin-clips|\b(?:REDACTED|PRIVATE_[A-Z_]+)\b"
    r"|(?:已脱敏|已删除|已隐藏)[\]】>]|脱敏占位",
    re.IGNORECASE,
)
DESTINATION = r"(?:<(?P<angle>[^<>\r\n]+)>|(?P<plain>(?:[^\s()<>]|\([^\s()<>]*\))+))"
INLINE_LINK = re.compile(
    r"(?<!\\)\[(?:\\.|[^\[\]\\]|\[[^\]\r\n]*\])*\]\(\s*"
    + DESTINATION + r"(?=\s|\))"
)
LINK_DEFINITION = re.compile(
    r"^ {0,3}\[(?!\^)[^\]\r\n]+\]:[ \t]*(?:\n[ \t]*)?" + DESTINATION, re.M,
)
FENCE = re.compile(r"^ {0,3}(\x60{3,}|~{3,})(.*)$")
INLINE_CODE = re.compile(r"(?<!\x60)(\x60+)(?!\x60).*?(?<!\x60)\1(?!\x60)", re.S)


def check_python(paths, errors):
    for path in paths:
        try:
            ast.parse(path.read_bytes(), filename=str(path.relative_to(ROOT)))
        except SyntaxError as exc:
            errors.append(f"{path.relative_to(ROOT)}:{exc.lineno}: {exc.msg}")
        except OSError as exc:
            errors.append(f"{path.relative_to(ROOT)}: 无法读取，{exc}")


def check_skill(markdown, errors):
    lines = markdown.splitlines()
    if len(lines) > 80:
        errors.append(f"SKILL.md 有 {len(lines)} 行，最多允许 80 行")
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        errors.append("SKILL.md 开头缺少完整的 frontmatter")
        return

    header = "\n".join(lines[1:lines.index("---", 1)])
    fields = re.findall(r"^([a-zA-Z][\w-]*):[ \t]*(.*(?:\n[ \t]+[^\n]*)*)", header, re.M)
    names = [value.strip() for key, value in fields if key == "name"]
    if len(names) != 1 or names[0] not in {
        "video-to-short-clips", '"video-to-short-clips"', "'video-to-short-clips'",
    }:
        errors.append("SKILL.md 的 name 必须且只能有一个，值为 video-to-short-clips")
    descriptions = [value for key, value in fields if key == "description"]
    if len(descriptions) == 1:
        description = descriptions[0].strip()
        if re.match(r"^[|>][0-9+-]*(?:\n|$)", description):
            description = description.partition("\n")[2].strip()
        if (description.strip("\"'").strip() and not description.startswith("#")
                and description.lower() not in {"~", "null", "[]", "{}"}):
            return
    errors.append("SKILL.md 必须有一条非空 description")


def markdown_without_code(markdown):
    lines = []
    fence = None
    for line in markdown.splitlines():
        marker = FENCE.match(line)
        if fence is None and marker:
            fence = marker.group(1)
            lines.append("")
        elif fence is not None:
            if marker and marker.group(1).startswith(fence) and not marker.group(2).strip():
                fence = None
            lines.append("")
        else:
            lines.append(line)
    return INLINE_CODE.sub(lambda match: "\n" * match[0].count("\n"), "\n".join(lines))


def check_links(path, markdown, errors):
    prose = markdown_without_code(markdown)
    for pattern in (INLINE_LINK, LINK_DEFINITION):
        for match in pattern.finditer(prose):
            target = match["angle"] or match["plain"]
            line = prose.count("\n", 0, match.start()) + 1
            location = f"{path.relative_to(ROOT)}:{line}"
            try:
                url = urlsplit(target)
            except ValueError:
                errors.append(f"{location}: 链接格式无效 {target}")
                continue
            if url.scheme or url.netloc or not url.path:
                continue
            relative = unquote(url.path)
            destination = (ROOT / relative.lstrip("/") if relative.startswith("/")
                           else path.parent / relative).resolve()
            if not destination.is_relative_to(ROOT):
                errors.append(f"{location}: 链接指向仓库之外 {target}")
            elif not destination.exists():
                errors.append(f"{location}: 链接目标不存在 {target}")


def check_text(path, content, errors):
    for number, line in enumerate(content.splitlines(), 1):
        location = f"{path.relative_to(ROOT)}:{number}"
        for match in FORBIDDEN.finditer(line):
            errors.append(f"{location}: 残留旧名称、本机路径或脱敏词 {match[0]}")
        if path.suffix == ".md" and re.search(r"[!！]", line):
            errors.append(f"{location}: 文档中含感叹号")


def check_help(errors):
    entry = [sys.executable, "-B", str(ROOT / "scripts" / "clip.py")]
    with tempfile.TemporaryDirectory(prefix="video-clips-lint-") as temp:
        env = os.environ | {
            "VIDEO_CLIPS_CONFIG": str(Path(temp) / "config.json"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONIOENCODING": "utf-8",
        }
        registered = set()
        for command in ("", *COMMANDS):
            args = [*entry, *([command] if command else []), "--help"]
            label = f"clip.py {command + ' ' if command else ''}--help"
            try:
                result = subprocess.run(
                    args, cwd=temp, env=env, capture_output=True,
                    encoding="utf-8", errors="replace", timeout=10,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                errors.append(f"{label}: {exc}")
                continue
            if result.returncode or not result.stdout.strip():
                detail = result.stderr.strip() or "没有帮助输出"
                errors.append(f"{label}: 退出码 {result.returncode}，{detail}")
            elif not command:
                registered = set(re.findall(
                    r"^[ \t]+([a-z][a-z-]*)(?:[ \t]+[^\n]*)?$", result.stdout, re.M,
                ))
        missing = set(COMMANDS) - registered
        if missing:
            errors.append("clip.py --help 未列出子命令：" + "、".join(sorted(missing)))


def main():
    scripts = sorted(ROOT.glob("scripts/*.py"))
    python_files = scripts + sorted(ROOT.glob("tests/*.py"))
    skill = ROOT / "SKILL.md"
    docs = [ROOT / "README.md", skill, *sorted(ROOT.glob("references/**/*.md"))]
    errors = []
    check_python(python_files, errors)
    for path in [*docs, *scripts]:
        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            errors.append(f"{path.relative_to(ROOT)}: 无法读取，{exc}")
            continue
        if path == skill:
            check_skill(content, errors)
        if path in docs:
            check_links(path, content, errors)
        check_text(path, content, errors)
    check_help(errors)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print(f"5 类静态检查通过（{len(python_files)} 个 Python 文件、"
          f"{len(docs)} 份文档、{len(COMMANDS)} 个子命令）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
