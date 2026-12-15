#!/usr/bin/env python3
"""视频剪辑的本地命令入口。"""

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from urllib.parse import urlsplit


SCRIPTS = Path(__file__).resolve().parent
BACKENDS = ("auto", "mlx", "faster")
STATES = ("pending", "in_progress", "done", "blocked")
ENCODERS = ("libx264", "qtrle", "aac")
CONFIG_DEFAULTS = {
    "transcribe_backend": "auto",
    "mlx_model": "mlx-community/whisper-large-v3-turbo",
    "fw_model": "medium",
    "language": "zh",
    "font": None,
    "font_index": None,
    "preset": None,
    "cookies_path": None,
    "default_platform": "douyin",
    "work_root": None,
}
STYLE_LIMITS = {
    "title_size": (1, None),
    "sub_size": (1, None),
    "title_y": (0, 1919),
    "pic_y": (0, 1919),
    "sub_y": (0, 1919),
    "sub_h": (1, 1920),
    "fps": (1, None),
    "crf": (0, 51),
    "font_index": (0, None),
}
STYLE_KEYS = (*STYLE_LIMITS, "src_crop", "font")


def json_text(data):
    return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)


def read_object(path):
    try:
        with path.open(encoding="utf-8") as handle:
            data = json.load(handle)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path} 的 JSON 无效（第 {exc.lineno} 行第 {exc.colno} 列）") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path} 必须包含一个 JSON 对象")
    return data


def write_object(path, data):
    content = json_text(data) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".clip-", dir=path.parent) as temp:
        target = Path(temp) / path.name
        target.write_text(content, encoding="utf-8")
        os.replace(target, path)


def safe_name(name):
    # 与 clips.py 的片段名规则一致，包含 Windows 保留名。
    if (not name.strip() or ".." in name or name.endswith((".", " "))
            or re.search(r'[/\\:*?"<>|\x00-\x1f\x7f-\x9f]', name)
            or re.match(r"(?i)^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\.|$)", name)):
        raise ValueError("名称必须是安全的纯文件名")
    return name


def nonempty(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} 必须是非空字符串")
    return value


def path_value(value, label):
    nonempty(value, label)
    if re.search(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]", value):
        raise ValueError(f"{label} 必须是单行本地文件路径")
    return value


def integer(value, label, minimum, maximum=None):
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value):
        value = int(value)
    if type(value) is not int or value < minimum or (maximum is not None and value > maximum):
        bound = f"{minimum} 到 {maximum}" if maximum is not None else f"大于等于 {minimum}"
        raise ValueError(f"{label} 必须是{bound}的整数")
    return value


def config_value(key, value):
    if key not in CONFIG_DEFAULTS:
        raise ValueError(f"未知配置键 {key}，可用键为 {', '.join(CONFIG_DEFAULTS)}")
    if key == "font_index":
        return None if value is None or value == "" else integer(value, key, 0)
    if key == "cookies_path":
        path_value(value, key)
        if re.search(
            r"(?i)^\s*(?:[\w.-]+\s*=|(?:set-)?cookie\s*:|# netscape cookie)"
            r"|;\s*[\w.-]+\s*=|\b(?:SESSDATA|bili_jct|DedeUserID|buvid3)\s*=",
            value,
        ):
            raise ValueError("cookies_path 只接受文件路径，请移除原始 Cookie 内容")
        return value
    if key in ("font", "work_root"):
        return path_value(value, key)
    nonempty(value, key)
    if key == "preset":
        return safe_name(value)
    if key == "transcribe_backend" and value not in BACKENDS:
        raise ValueError(f"{key} 必须是 {', '.join(BACKENDS)} 之一")
    return value


def config_path():
    override = os.environ.get("VIDEO_CLIPS_CONFIG")
    return Path(override or "~/.config/video-to-short-clips/config.json").expanduser().absolute()


def read_config(path):
    try:
        saved = read_object(path)
    except FileNotFoundError:
        return {}
    return {key: config_value(key, value) for key, value in saved.items()}


def preset_dir(path):
    directory = path.parent / "presets"
    if directory.is_symlink():
        raise ValueError(f"预设目录不能是符号链接（{directory}）")
    return directory


def preset_files(path):
    directory = preset_dir(path)
    if not directory.exists():
        return []
    return sorted(
        entry for entry in directory.iterdir()
        if entry.suffix == ".json" and not entry.is_symlink() and entry.is_file()
    )


def preset_path(path, name):
    target = preset_dir(path) / (safe_name(name) + ".json")
    if target.is_symlink():
        raise ValueError(f"预设不能是符号链接（{target}）")
    return target


def style_value(key, value):
    if key in STYLE_LIMITS:
        return integer(value, key.replace("_", "-"), *STYLE_LIMITS[key])
    if key == "font":
        return path_value(value, key)
    if key == "src_crop":
        if (not isinstance(value, str)
                or not re.fullmatch(r"[0-9]+:[0-9]+:[0-9]+:[0-9]+", value)
                or min(int(part) for part in value.split(":")[:2]) == 0):
            raise ValueError("src-crop 必须是 宽:高:x:y，宽高为正整数，偏移为非负整数")
        return value
    raise ValueError(f"未知预设键 {key}")


def read_preset(path, name):
    target = preset_path(path, name)
    try:
        data = read_object(target)
    except FileNotFoundError as exc:
        raise ValueError(f"找不到预设 {name}（{target}）") from exc
    return {key: style_value(key, value) for key, value in data.items()}


def explicit_style(args):
    return {
        key: style_value(key, getattr(args, key)) for key in STYLE_KEYS
        if getattr(args, key) is not None
    }


def config_command(args):
    path = config_path()
    action = args.config_action
    if action == "show":
        data = {
            "config_path": str(path),
            "config": CONFIG_DEFAULTS | read_config(path),
            "presets": [entry.stem for entry in preset_files(path)],
        }
        if args.json:
            print(json_text(data))
        else:
            print(f"配置文件  {path}")
            for key, value in data["config"].items():
                print(f"  {key} = {value if value is not None else '未设置'}")
            print("可用预设  " + (", ".join(data["presets"]) or "无"))
    elif action in ("set", "unset"):
        saved = read_config(path)
        if action == "set":
            saved[args.key] = config_value(args.key, args.value)
        else:
            saved.pop(args.key, None)
        write_object(path, saved)
        print(f"已更新 {path}")
    elif action == "reset":
        files = preset_files(path) if args.all else []
        write_object(path, {})
        for entry in files:
            entry.unlink()
        print(f"已清空配置（{path}），移除 {len(files)} 个预设")
    elif action == "preset-list":
        print("\n".join(entry.stem for entry in preset_files(path)) or "无预设")
    elif action == "preset-save":
        target = preset_path(path, args.name)
        write_object(target, explicit_style(args))
        print(f"已保存预设 {target}")
    elif action == "preset-delete":
        target = preset_path(path, args.name)
        target.unlink()
        print(f"已删除预设 {target}")
    return 0


def chinese_fonts(config):
    from PIL import ImageFont

    windows_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    candidates = [
        (Path("/System/Library/Fonts/Hiragino Sans GB.ttc"), 2),
        (Path("/System/Library/Fonts/PingFang.ttc"), 0),
        (Path("/System/Library/Fonts/STHeiti Medium.ttc"), 0),
        (Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"), 0),
        (Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"), 0),
        (Path("/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc"), 0),
        (Path("/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc"), 0),
        (Path("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"), 0),
        (windows_fonts / "msyh.ttc", 0),
        (windows_fonts / "msyhbd.ttc", 0),
        (windows_fonts / "simsun.ttc", 0),
    ]
    if config.get("font"):
        path = Path(config["font"]).expanduser()
        index = config.get("font_index")
        if index is None:
            index = 2 if "hiragino" in path.name.lower() else 0
        candidates.insert(0, (path, index))

    matches, warnings = [], []
    for path, index in dict.fromkeys(candidates):
        if not path.is_file():
            if config.get("font") and (path, index) == candidates[0]:
                warnings.append(f"找不到配置字体 {path}")
            continue
        try:
            font = ImageFont.truetype(path, 16, index=index)
            missing = bytes(font.getmask("\U0010ffff"))
            if any(bytes(font.getmask(char)) == missing for char in "中文"):
                warnings.append(f"字体缺少中文字形（{path}，索引 {index}）")
            else:
                matches.append(str(path.resolve()))
        except (OSError, ValueError, OverflowError) as exc:
            warnings.append(f"字体无法读取（{path}，索引 {index}）{exc}")
    return list(dict.fromkeys(matches)), warnings


def check_tool(path, flags, *, cwd=None, timeout=0.6):
    try:
        result = subprocess.run(
            [path, *flags], cwd=cwd, capture_output=True, text=True, errors="replace", timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return "", "检查超时"
    except OSError as exc:
        return "", str(exc)
    if result.returncode:
        detail = result.stderr.strip().splitlines()
        return "", f"退出码 {result.returncode}" + (f"（{detail[0]}）" if detail else "")
    return result.stdout, None


def doctor(args):
    path = config_path()
    flags = {
        "ffmpeg": ("-hide_banner", "-encoders"),
        "ffprobe": ("-version",),
        "curl": ("--disable", "--version"),
        "yt-dlp": ("--ignore-config", "--version"),
    }
    paths = {name: shutil.which(name) for name in flags}
    paths["curl"] = paths["curl"] or shutil.which("curl.exe")
    warnings, available = [], set()
    with ThreadPoolExecutor(max_workers=len(flags)) as executor:
        checks = {name: executor.submit(check_tool, binary, flags[name])
                  for name, binary in paths.items() if binary}
        for name, future in checks.items():
            output, error = future.result()
            if error:
                warnings.append(f"{name} 无法运行（{paths[name]}，{error}）")
                paths[name] = None
            elif name == "ffmpeg":
                available.update(re.findall(r"^\s*[VAS][A-Z.]{5}\s+(\S+)", output, re.M))

    try:
        pillow = version("Pillow")
    except PackageNotFoundError:
        pillow = None
    pillow_major = re.match(r"[0-9]+", pillow or "")
    pillow_ok = bool(pillow_major and int(pillow_major.group()) >= 10)
    python_ok = sys.version_info >= (3, 10)
    backend = {name: importlib.util.find_spec(name) is not None
               for name in ("mlx_whisper", "faster_whisper")}
    config, presets = {}, []
    try:
        config = read_config(path)
    except (OSError, ValueError) as exc:
        warnings.append(f"无法读取配置（{exc}）")
    try:
        presets = [entry.stem for entry in preset_files(path)]
        if config.get("preset"):
            config.update(read_preset(path, config["preset"]))
    except (OSError, ValueError) as exc:
        warnings.append(f"无法读取预设（{exc}）")
    try:
        fonts, font_warnings = chinese_fonts(config)
        warnings.extend(font_warnings)
    except ImportError as exc:
        fonts = []
        warnings.append(f"无法用 Pillow 检测中文字体（{exc}）")

    missing_encoders = [name for name in ENCODERS if name not in available]
    checks = [
        (python_ok, f"Python {sys.version.split()[0]}", "Python 3.10+"),
        (pillow_ok, f"Pillow {pillow}", f"Pillow 10+（当前 {pillow or '未安装'}）"),
        (paths["ffmpeg"], f"ffmpeg  {paths['ffmpeg']}", "ffmpeg"),
        (not missing_encoders, "编码器  " + ", ".join(ENCODERS),
         "ffmpeg 编码器  " + ", ".join(missing_encoders)),
        (paths["ffprobe"], f"ffprobe  {paths['ffprobe']}", "ffprobe"),
        (fonts, "中文字体  " + "、".join(fonts), "中文字体"),
    ]
    missing = [failure for ok, _, failure in checks if not ok]
    suggestions = []
    if missing:
        suggestions.append("补齐核心依赖后运行 doctor --strict。")
    if not any(backend.values()):
        suggestions.append("需要转写时准备 mlx_whisper 或 faster_whisper 及本地模型。")
    if not paths["curl"] or not paths["yt-dlp"]:
        suggestions.append("需要取流时按视频来源准备 curl 或 yt-dlp。")
    data = {
        "ready": not missing,
        "python": {"version": sys.version.split()[0], "ok": python_ok},
        "pillow": {"version": pillow, "ok": pillow_ok},
        "tools": paths,
        "encoders": {name: name in available for name in ENCODERS},
        "transcribe_backends": backend,
        "fonts": fonts,
        "config_path": str(path),
        "presets": presets,
        "missing_core": missing,
        "warnings": warnings,
        "suggestions": suggestions,
    }
    if args.json:
        print(json_text(data))
    else:
        print("已就绪")
        for ok, label, _ in checks:
            if ok:
                print(f"  {label}")
        print("缺少或可选")
        for label in missing + warnings:
            print(f"  {label}")
        for name in ("curl", "yt-dlp"):
            print(f"  {name}  {paths[name] or '未找到（取流时使用）'}")
        for name, found in backend.items():
            print(f"  {name}  {'可发现' if found else '未找到'}")
        print(f"配置文件  {path}")
        print("可用预设  " + (", ".join(presets) or "无"))
        print("下一步建议")
        for item in suggestions or ["可以开始本地剪辑。"]:
            print(f"  {item}")
    return int(args.strict and bool(missing))


def work_dir(args):
    return Path(args.work_dir or ".").expanduser().resolve()


def read_project(path):
    try:
        project = read_object(path)
    except FileNotFoundError:
        project = {}
    steps = project.setdefault("steps", {})
    publications = project.setdefault("publications", [])
    if not isinstance(steps, dict) or not all(isinstance(item, dict) for item in steps.values()):
        raise ValueError(f"{path} 的 steps 必须是以步骤名为键的对象")
    if not isinstance(publications, list) or not all(isinstance(item, dict) for item in publications):
        raise ValueError(f"{path} 的 publications 必须是发布记录列表")
    return project


def update_step(path, step, state, note=None):
    project = read_project(path)
    entry = project["steps"].setdefault(step, {})
    entry.update(state=state, updated_at=datetime.now(timezone.utc).isoformat())
    if note is not None:
        entry["note"] = note
    write_object(path, project)


def mark_done(args, directory):
    path = directory / "project.json"
    if args.work_dir is not None or path.exists():
        update_step(path, args.command, "done")


def status_command(args):
    if not args.record_pub and any(value is not None for value in
                                   (args.file, args.title, args.status, args.platform, args.account)):
        raise ValueError("发布记录参数须与 --record-pub 一起使用")
    if args.note is not None and not (args.record_pub or args.set_step is not None):
        raise ValueError("--note 需要 --set-step 或 --record-pub")
    directory = work_dir(args)
    path = directory / "project.json"
    if args.set_step is not None:
        if args.state is None:
            raise ValueError("--set-step 需要同时提供 --state")
        update_step(path, nonempty(args.set_step, "--set-step"), args.state, args.note)
    elif args.state is not None:
        raise ValueError("--state 仅用于 --set-step")
    if args.record_pub:
        config = read_config(config_path())
        project = read_project(path)
        record = {
            "file": nonempty(args.file, "--record-pub 需要 --file"),
            "title": nonempty(args.title, "--record-pub 需要 --title"),
            "status": nonempty(args.status, "--record-pub 需要 --status"),
            "platform": nonempty(
                args.platform if args.platform is not None
                else config.get("default_platform", CONFIG_DEFAULTS["default_platform"]), "--platform"
            ),
            "account": args.account or None,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        identity = ("file", "platform", "account")
        existing = next(
            (entry for entry in project["publications"]
             if all(entry.get(key) == record[key] for key in identity)), None
        )
        if args.note is not None:
            record["note"] = args.note
        if existing is None:
            project["publications"].append(record)
        else:
            existing.update(record)
        write_object(path, project)

    project = read_project(path)
    files = ("full.mp4", "audio.m4s", "transcript.json", "clips.json")
    patterns = ("clips/*.mp4", "vertical/*.mp4", "covers/*.jpg")
    artifacts = {name: int((directory / name).is_file()) for name in files}
    artifacts.update({pattern: sum(item.is_file() for item in directory.glob(pattern))
                      for pattern in patterns})
    detected = {
        "fetch": artifacts["full.mp4"] or artifacts["audio.m4s"],
        "transcribe": artifacts["transcript.json"],
        "cut": artifacts["clips/*.mp4"],
        "render": artifacts["vertical/*.mp4"],
        "cover": artifacts["covers/*.jpg"],
    }
    steps = {step: {"state": "done" if count else "pending"}
             for step, count in detected.items()} | project["steps"]
    source = project.get("source")
    publications = project["publications"]
    if args.json:
        print(json_text({
            "work_dir": str(directory), "project_path": str(path), "project_exists": path.is_file(),
            "source": source, "steps": steps, "artifacts": artifacts,
            "publications": publications,
        }))
    else:
        print(f"工作目录  {directory}")
        print(f"进度文件  {path}" if path.is_file() else "尚未创建 project.json，以下状态来自产物扫描")
        print("来源  " + (json.dumps(source, ensure_ascii=False) if source else "未记录"))
        print("步骤")
        for step, entry in steps.items():
            detail = "  ".join(str(entry[key]) for key in ("updated_at", "note") if entry.get(key))
            print(f"  {step}  {entry.get('state', 'pending')}  {detail}".rstrip())
        print("产物")
        for name, count in artifacts.items():
            print(f"  {name}  {count}")
        print(f"发布记录  {len(publications)} 条")
        for entry in publications:
            print("  " + "  ".join(str(entry[key]) for key in
                                   ("platform", "account", "status", "file", "title")
                                   if entry.get(key)))
    return 0


def local_path(directory, value):
    return directory / Path(value).expanduser()


def media_info(video):
    if not video.is_file():
        raise ValueError(f"找不到视频文件（{video}）")
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "V:0", "-show_entries",
         "stream=index,width,height,duration:format=duration", "-of", "json", str(video)],
        check=True, stdout=subprocess.PIPE,
    )
    info = json.loads(result.stdout)
    streams = info.get("streams", [])
    if not streams:
        raise ValueError(f"文件没有可用的视频流（{video}）")
    stream = streams[0]
    for value in (stream.get("duration"), info.get("format", {}).get("duration")):
        if value in (None, "N/A"):
            continue
        duration = Decimal(value)
        if duration.is_finite() and duration > 0:
            return stream, duration
    raise ValueError(f"无法读取有效的视频时长（{video}）")


def parse_time(value):
    parts = value.strip().split(":")
    seconds = r"(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)"
    if (len(parts) > 3 or not re.fullmatch(seconds, parts[-1])
            or any(not re.fullmatch(r"[0-9]+", part) for part in parts[:-1])):
        raise ValueError(f"时间格式无效（{value!r}），请用 秒 / 分:秒 / 时:分:秒")
    if ((len(parts) > 1 and Decimal(parts[-1]) >= 60)
            or (len(parts) == 3 and int(parts[1]) >= 60)):
        raise ValueError(f"时间格式无效（{value!r}），组合时间中的秒和时分秒中的分须小于 60")
    # 用十进制秒保留命名精度，例如 12.501 与 12.504 生成不同文件。
    seconds, _, fraction = parts[-1].partition(".")
    whole = sum(int(part or "0") * 60 ** index
                for index, part in enumerate(reversed([*parts[:-1], seconds])))
    return Decimal(f"{whole}.{fraction}")


def frame_name(value):
    whole, _, fraction = format(value, "f").partition(".")
    return f"f_{whole.zfill(4)}.{fraction.rstrip('0').ljust(2, '0')}s.jpg"


def extract_jpeg(source, target, *, time=None, stream=0, crop=None):
    command = ["ffmpeg", "-nostdin", "-y", "-loglevel", "error"]
    seek = [] if time is None else ["-ss", format(time, "f")]
    inputs = ["-i", str(source), "-map", f"0:{stream}"]
    filters = ["-vf", f"crop={crop}"] if crop else []
    output = ["-c:v", "mjpeg", "-pix_fmt", "yuvj420p", "-q:v", "2", "-update", "1", str(target)]
    subprocess.run(command + seek + inputs + filters + ["-frames:v", "1"] + output, check=True)
    if time is not None and (not target.is_file() or target.stat().st_size == 0):
        # 位于最后一帧和视频结束之间时，保留末尾仍显示的那一帧。
        start = max(0, int(time) - 1)
        subprocess.run(
            command + ["-noaccurate_seek", "-ss", str(start)] + inputs
            + filters + ["-fps_mode", "passthrough"] + output, check=True,
        )
    if not target.is_file() or target.stat().st_size == 0:
        raise ValueError(f"ffmpeg 未生成有效图片（{target.name}）")


def prepare_outputs(directory, names):
    directory.mkdir(parents=True, exist_ok=True)
    for name in names:
        target = directory / name
        if target.is_symlink() or (target.exists() and not target.is_file()):
            raise ValueError(f"输出路径不是普通文件（{target}）")


def probe_fetch_video(video):
    if not shutil.which("ffprobe"):
        raise ValueError("未找到 ffprobe，请自行安装 FFmpeg 并将其加入 PATH")
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=codec_type,width,height,duration:stream_disposition=attached_pic:"
         "format=duration,format_name:format_tags=major_brand", "-of", "json", str(video)],
        check=True, stdout=subprocess.PIPE,
    )
    info = json.loads(result.stdout)
    streams = info.get("streams", [])
    picture = next((stream for stream in streams if stream.get("codec_type") == "video"
                    and not stream.get("disposition", {}).get("attached_pic")), None)
    if not picture:
        raise ValueError(f"文件没有可用的视频流（{video}）")
    if not any(stream.get("codec_type") == "audio" for stream in streams):
        raise ValueError(f"文件缺少音轨（{video}）")
    width, height = picture.get("width", 0), picture.get("height", 0)
    if min(width, height) <= 0:
        raise ValueError(f"无法读取有效的视频宽高（{video}）")
    container = info.get("format", {})
    for value in (picture.get("duration"), container.get("duration")):
        if value in (None, "N/A"):
            continue
        duration = Decimal(value)
        if duration.is_finite() and duration > 0:
            is_mp4 = (video.suffix.lower() == ".mp4"
                      and "mp4" in container.get("format_name", "").split(",")
                      and container.get("tags", {}).get("major_brand", "").strip() != "qt")
            return float(duration), f"{width}x{height}", is_mp4
    raise ValueError(f"无法读取有效的视频时长（{video}）")


def stage_mp4(video, target, *, move=False):
    duration, size, is_mp4 = probe_fetch_video(video)
    if is_mp4:
        if move:
            os.replace(video, target)
        else:
            shutil.copyfile(video, target)
    else:
        if not shutil.which("ffmpeg"):
            raise ValueError("转封装需要 ffmpeg，请自行安装 FFmpeg 并将其加入 PATH")
        result = subprocess.run(
            ["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(video),
             "-map", "0:V:0", "-map", "0:a:0", "-c", "copy", str(target)],
        )
        if result.returncode:
            raise ValueError(f"无法无损转封装为 MP4（{video.name}），请提供兼容 MP4 的音视频")
        duration, size, _ = probe_fetch_video(target)
    return duration, size


def fetch_bilibili(args, staging):
    cookies = args.cookies
    settings = config_path()
    if cookies is None:
        configured = read_config(settings).get("cookies_path")
        if configured is not None:
            cookies = local_path(settings.parent, configured)
    if cookies is not None:
        cookies = Path(cookies).expanduser().resolve()
        if not cookies.is_file():
            raise ValueError(f"找不到 B 站 Cookie 文件（{cookies}）")
        if args.keep_cookies and cookies == staging.parent / ".cookies_netscape.txt":
            raise ValueError("保留路径与原始 Cookie 相同，请更换输出目录")
    command = script_command("bili_fetch.py", options={
        "url": args.source, "out_dir": staging, "qn": args.qn,
        "cookies": cookies, "keep_cookies": args.keep_cookies,
    })
    result = subprocess.run(command, stdout=subprocess.PIPE, encoding="utf-8", errors="replace",
                            env=os.environ | {"PYTHONIOENCODING": "utf-8"})
    print(result.stdout, end="", flush=True)
    result.check_returncode()
    fields = ("bvid", "page", "cid", "title", "owner", "duration", "quality", "size")
    start = re.search(r"^\{", result.stdout, re.M)
    if not start:
        raise ValueError("bili_fetch.py 未输出视频元信息")
    info, _ = json.JSONDecoder().raw_decode(result.stdout, start.start())
    if not all(key in info for key in fields):
        raise ValueError("bili_fetch.py 输出的视频元信息不完整")
    return {"type": "bilibili", **{key: info[key] for key in fields}}


def fetch_ytdlp(args, staging):
    executable = shutil.which("yt-dlp")
    if not executable:
        raise ValueError("未找到 yt-dlp，请自行安装并将其加入 PATH")
    executable = str(Path(executable).absolute())
    _, error = check_tool(executable, ("--ignore-config", "--version"), cwd=staging, timeout=5)
    if error:
        raise ValueError(f"yt-dlp 无法运行（{error}），请自行安装或检查 PATH")
    command = [executable, "--ignore-config", "--no-playlist", "-f",
               "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b", "--merge-output-format", "mp4",
               "--write-info-json", "-o", str(staging / "source.%(ext)s")]
    if args.cookies is not None:
        cookies = Path(args.cookies).expanduser().resolve()
        if not cookies.is_file():
            raise ValueError(f"找不到 yt-dlp Cookie 文件（{cookies}）")
        command.extend(["--cookies", str(cookies)])
    subprocess.run(command + [args.source], cwd=staging, check=True)
    info = read_object(staging / "source.info.json")
    videos = [path for path in staging.glob("source.*") if path.is_file()
              and path.stem == "source" and path.suffix not in (".part", ".ytdl")]
    if len(videos) != 1:
        raise ValueError("yt-dlp 未生成唯一的视频文件，请提供单条视频链接")
    duration, _ = stage_mp4(videos[0], staging / "full.mp4", move=True)
    return {"type": "yt-dlp", **{key: info.get(key) for key in
                                 ("extractor", "id", "title", "uploader")},
            "duration": info.get("duration") if info.get("duration") is not None else duration}


def save_fetch(directory, staging, names, project):
    # 在替换前检查所有目标，并为多文件更新保留旧产物供失败时恢复。
    prepare_outputs(directory, names)
    backups = staging / "previous"
    backups.mkdir()
    for name in names:
        old = directory / name
        if old.exists():
            try:
                os.link(old, backups / name)
            except OSError:
                shutil.copy2(old, backups / name)
    replaced = []
    try:
        for name in names:
            os.replace(staging / name, directory / name)
            replaced.append(name)
        write_object(directory / "project.json", project)
    except BaseException:
        for name in reversed(replaced):
            old = backups / name
            if old.exists():
                os.replace(old, directory / name)
            else:
                (directory / name).unlink()
        raise


def fetch(args):
    value = nonempty(args.source, "--source")
    remote = value.lower().startswith(("http://", "https://"))
    bvid = r"BV[0-9A-Za-z]{10}"
    video = None if remote or re.fullmatch(bvid, value) else Path(value).expanduser().resolve()
    directory = Path(args.out_dir).expanduser().resolve()
    target = directory / "full.mp4"
    prepare_outputs(directory, ["project.json"])
    project = read_project(directory / "project.json")
    with tempfile.TemporaryDirectory(prefix=".clip-fetch-", dir=directory) as temp:
        staging = Path(temp)
        names = ["full.mp4"]
        if video is not None and video.is_file():
            if target.exists() and video.samefile(target):
                duration, size, _ = probe_fetch_video(video)
                names.clear()
            else:
                duration, size = stage_mp4(video, staging / target.name)
            source = {"type": "local", "path": str(video), "duration": duration, "size": size}
        else:
            host = (urlsplit(value).hostname or "").rstrip(".") if remote else ""
            if re.search(bvid, value) or host == "bilibili.com" or host.endswith(".bilibili.com"):
                source = fetch_bilibili(args, staging)
                names.append("audio.m4s")
                if (staging / ".cookies_netscape.txt").is_file():
                    names.append(".cookies_netscape.txt")
            elif host:
                source = fetch_ytdlp(args, staging)
            else:
                raise ValueError(f"请提供已有的本地视频文件、BV 号或 HTTP(S) 视频链接（{value}）")
        project["source"] = source
        project["steps"].setdefault("fetch", {}).update(
            state="done", updated_at=datetime.now(timezone.utc).isoformat(),
        )
        save_fetch(directory, staging, names, project)
    if source["type"] != "bilibili":
        print(json_text(source))
    print(f"已就绪 {target}")
    return 0


def cover(args):
    from PIL import Image

    name = safe_name(args.name)
    directory = work_dir(args)
    video = local_path(directory, args.video)
    time = parse_time(args.time)
    stream, duration = media_info(video)
    if time >= duration:
        raise ValueError(f"封面时间 {time} 秒必须小于视频时长 {duration} 秒")
    if (stream["width"], stream["height"]) != (1080, 1920):
        raise ValueError(f"封面要求源视频为 1080x1920，实际为 {stream['width']}x{stream['height']}")
    out_dir = local_path(directory, args.out_dir).resolve()
    names = [name + suffix for suffix in (".jpg", "_竖封面3x4.jpg", "_横封面4x3.jpg")]
    prepare_outputs(out_dir, names)
    with tempfile.TemporaryDirectory(prefix=".clip-", dir=out_dir) as temp:
        base, vertical, horizontal = [Path(temp) / filename for filename in names]
        extract_jpeg(video, base, time=time, stream=stream["index"])
        with Image.open(base) as image:
            if image.size != (1080, 1920):
                raise ValueError(f"封面底图实际为 {image.width}x{image.height}，请检查源视频旋转信息")
        for image_path, height, y in ((vertical, 1440, 180), (horizontal, 810, 480)):
            extract_jpeg(base, image_path, crop=f"1080:{height}:0:{y}")
            with Image.open(image_path) as image:
                image.load()
                if image.size != (1080, height):
                    raise ValueError(f"{image_path.name} 的尺寸应为 1080x{height}")
        for filename in names:
            os.replace(Path(temp) / filename, out_dir / filename)
    mark_done(args, directory)
    for filename in names:
        print(out_dir / filename)
    return 0


def frames(args):
    times = list(dict.fromkeys(parse_time(value) for value in args.times.split(",")))
    video = Path(args.video).expanduser().resolve()
    stream, duration = media_info(video)
    for time in times:
        if time > duration:
            raise ValueError(f"取帧时间 {time} 秒超过视频时长 {duration} 秒")
    out_dir = Path(args.out_dir).expanduser().resolve()
    names = [frame_name(time) for time in times]
    prepare_outputs(out_dir, names)
    with tempfile.TemporaryDirectory(prefix=".clip-", dir=out_dir) as temp:
        for time, filename in zip(times, names):
            extract_jpeg(video, Path(temp) / filename, time=time, stream=stream["index"])
        for filename in names:
            os.replace(Path(temp) / filename, out_dir / filename)
    for filename in names:
        print(out_dir / filename)
    return 0


def script_command(script, positional=(), options=None):
    command = [sys.executable, str(SCRIPTS / script), *map(str, positional)]
    for key, value in (options or {}).items():
        flag = "--" + key.replace("_", "-")
        if value is True:
            command.append(flag)
        elif isinstance(value, (list, tuple)):
            command.extend([flag, *map(str, value)])
        elif value is not None and value is not False:
            command.append(f"{flag}={value}")
    return command


def run_script(script, positional=(), options=None, cwd=None):
    code = subprocess.run(script_command(script, positional, options), cwd=cwd).returncode
    return code if code >= 0 else 128 - code


def transcribe(args):
    config = CONFIG_DEFAULTS | read_config(config_path())
    directory = work_dir(args)
    audio = local_path(directory, args.input)
    if not audio.is_file():
        raise ValueError(f"找不到转写输入（{audio}）")
    out_prefix = local_path(directory, args.out_prefix)
    if audio.suffix.lower() != ".wav":
        prepare_outputs(out_prefix.parent, ["audio16k.wav"])
        with tempfile.TemporaryDirectory(prefix=".clip-", dir=out_prefix.parent) as temp:
            wav = Path(temp) / "audio16k.wav"
            subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-i", str(audio),
                 "-ar", "16000", "-ac", "1", str(wav)], check=True,
            )
            audio = out_prefix.parent / wav.name
            os.replace(wav, audio)
    code = run_script("transcribe.py", [audio], {
        "out_prefix": out_prefix,
        "prompt": args.prompt,
        "backend": args.backend if args.backend is not None else config["transcribe_backend"],
        "model": args.model if args.model is not None else config["mlx_model"],
        "fw_model": args.fw_model if args.fw_model is not None else config["fw_model"],
        "language": args.language if args.language is not None else config["language"],
    }, cwd=directory)
    if code == 0:
        mark_done(args, directory)
    return code


def find(args):
    options = {key: getattr(args, key) for key in ("kw", "window", "seg", "before", "after", "block")}
    return run_script("find_topic.py", [Path(args.transcript).expanduser()], options)


def cut(args):
    directory = work_dir(args)
    options = {key: local_path(directory, getattr(args, key))
               for key in ("src", "transcript", "spec", "fixes", "out_dir")
               if getattr(args, key) is not None}
    options.update(no_video=args.no_video, min_overlap=args.min_overlap)
    code = run_script("clips.py", options=options, cwd=directory)
    if code == 0:
        mark_done(args, directory)
    return code


def render(args):
    path = config_path()
    config = read_config(path)
    directory = work_dir(args)
    style = {key: config[key] for key in ("font", "font_index") if config.get(key) is not None}
    preset_name = args.preset if args.preset is not None else config.get("preset")
    preset = read_preset(path, preset_name) if preset_name is not None else {}
    for overrides in (preset, explicit_style(args)):
        if "font" in overrides and "font_index" not in overrides:
            style.pop("font_index", None)
        style.update(overrides)
    if "font" in style:
        font_root = directory if args.font is not None else path.parent
        style["font"] = local_path(font_root, style["font"])
    paths = {key: local_path(directory, getattr(args, key)) for key in ("clip", "srt", "out")}
    code = run_script("render_vertical.py", options={
        **paths, "title": args.title, "tag": args.tag, "keep_temp": args.keep_temp, **style,
    }, cwd=directory)
    if code == 0:
        mark_done(args, directory)
    return code


def add_style_options(parser):
    for key in STYLE_KEYS:
        parser.add_argument("--" + key.replace("_", "-"), metavar="SPEC" if key == "src_crop"
                            else "PATH" if key == "font" else "N")


def make_parser():
    parser = argparse.ArgumentParser(description="环境自检、配置、进度与本地视频剪辑。")
    commands = parser.add_subparsers(dest="command", metavar="子命令")
    check = commands.add_parser("doctor", help="检查本机剪辑环境")
    check.add_argument("--json", action="store_true")
    check.add_argument("--strict", action="store_true")
    check.set_defaults(handler=doctor)

    settings = commands.add_parser("config", help="管理用户配置和样式预设")
    actions = settings.add_subparsers(dest="config_action", metavar="操作", required=True)
    actions.add_parser("show", help="查看生效配置").add_argument("--json", action="store_true")
    set_key = actions.add_parser("set", help="设置配置项")
    set_key.add_argument("key", choices=CONFIG_DEFAULTS, metavar="key")
    set_key.add_argument("value")
    actions.add_parser("unset", help="取消配置项").add_argument("key", choices=CONFIG_DEFAULTS, metavar="key")
    actions.add_parser("reset", help="清空配置，可加 --all 清理预设").add_argument("--all", action="store_true")
    actions.add_parser("preset-list", help="列出样式预设")
    preset = actions.add_parser("preset-save", help="保存样式预设")
    preset.add_argument("name")
    add_style_options(preset)
    actions.add_parser("preset-delete", help="删除样式预设").add_argument("name")
    settings.set_defaults(handler=config_command)

    source = commands.add_parser("fetch", help="从 B 站、其他网站或本地文件准备母版")
    source.add_argument("--source", required=True, help="视频链接、BV 号或已有视频文件路径")
    source.add_argument("--out-dir", default=".")
    source.add_argument("--cookies", help="本地 Cookie 文件路径")
    source.add_argument("--qn", type=int, default=80, help="B 站清晰度，默认 80")
    source.add_argument("--keep-cookies", action="store_true", help="保留转换后的 B 站 Cookie")
    source.set_defaults(handler=fetch)

    status = commands.add_parser("status", help="查看项目产物或记录进度与发布")
    group = status.add_mutually_exclusive_group()
    group.add_argument("--set-step")
    group.add_argument("--record-pub", action="store_true")
    status.add_argument("--state", choices=STATES)
    for key in ("file", "title", "status", "platform", "account", "note"):
        status.add_argument("--" + key)
    status.add_argument("--json", action="store_true")
    status.set_defaults(handler=status_command)

    covers = commands.add_parser("cover", help="生成底图及 3:4、4:3 封面")
    for key in ("video", "time", "name"):
        covers.add_argument("--" + key, required=True)
    covers.add_argument("--out-dir", default="covers")
    covers.set_defaults(handler=cover)

    stills = commands.add_parser("frames", help="按逗号分隔的时间点抽帧")
    stills.add_argument("--video", required=True)
    stills.add_argument("--times", required=True)
    stills.add_argument("--out-dir", default="frames")
    stills.set_defaults(handler=frames)

    words = commands.add_parser("transcribe", help="转写音视频，必要时先提取 16k WAV")
    words.add_argument("input")
    words.add_argument("--out-prefix", default="transcript")
    words.add_argument("--backend", choices=BACKENDS)
    for key in ("prompt", "model", "fw-model", "language"):
        words.add_argument("--" + key)
    words.set_defaults(handler=transcribe)

    topic = commands.add_parser("find", help="从转写结果定位主题或查看时间段")
    topic.add_argument("transcript")
    topic.add_argument("--kw")
    topic.add_argument("--window", nargs=2)
    topic.add_argument("--seg")
    for key in ("before", "after", "block"):
        topic.add_argument("--" + key, type=float)
    topic.set_defaults(handler=find)

    cutter = commands.add_parser("cut", help="按切片规格生成片段和字幕")
    for key in ("src", "transcript", "spec"):
        cutter.add_argument("--" + key, required=True)
    cutter.add_argument("--fixes")
    cutter.add_argument("--out-dir", default="clips")
    cutter.add_argument("--no-video", action="store_true")
    cutter.add_argument("--min-overlap", type=float)
    cutter.set_defaults(handler=cut)

    vertical = commands.add_parser("render", help="用选定样式渲染竖屏成片")
    for key in ("clip", "srt", "title", "out"):
        vertical.add_argument("--" + key, required=True)
    vertical.add_argument("--tag")
    vertical.add_argument("--preset")
    vertical.add_argument("--keep-temp", action="store_true")
    add_style_options(vertical)
    vertical.set_defaults(handler=render)
    for command in (status, covers, words, cutter, vertical):
        command.add_argument("--work-dir", help="项目目录，默认使用当前目录")
    return parser


def main():
    parser = make_parser()
    args = parser.parse_args()
    if args.command is None:
        parser.print_help()
        return 0
    try:
        return args.handler(args)
    except subprocess.CalledProcessError as exc:
        code = exc.returncode if exc.returncode >= 0 else 128 - exc.returncode
        print(f"错误  {exc.cmd[0]} 执行失败（退出码 {code}）", file=sys.stderr)
        return code
    except (OSError, ValueError, InvalidOperation, ImportError) as exc:
        print(f"错误  {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
