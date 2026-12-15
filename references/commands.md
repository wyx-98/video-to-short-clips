# 命令与参数

在独立任务目录执行。将 `SKILL` 指向技能目录，路径按实际安装位置替换。PowerShell 用 `python` 或虚拟环境的 `python.exe`，多行 Bash 命令可合成一行。

## 环境和配置

```bash
SKILL="$HOME/.agents/skills/video-to-short-clips"
python3 "$SKILL/scripts/clip.py" doctor --strict
python3 "$SKILL/scripts/clip.py" config show
python3 "$SKILL/scripts/clip.py" status --work-dir .
```

`doctor --strict` 在缺少核心依赖时返回非零。渲染需要 Python 3.10+、Pillow 10+、中文字体以及 FFmpeg 的 libx264、qtrle 和 AAC 编码器。转写另需 mlx-whisper 或 faster-whisper 及模型。取源按来源检查 curl 或 yt-dlp。缺项由用户安装。配置与样式见[扩展说明](extend.md)。

## 取源

下面三条按来源择一执行。更换视频时使用新目录，避免复用旧视频的转写或成片。

```bash
python3 "$SKILL/scripts/clip.py" fetch --source "https://www.bilibili.com/video/BVxxxxxxxxxx?p=2" --out-dir .
python3 "$SKILL/scripts/clip.py" fetch --source "https://www.youtube.com/watch?v=VIDEO_ID" --out-dir .
python3 "$SKILL/scripts/clip.py" fetch --source "/本机路径/授权访谈.mkv" --out-dir .
```

- B 站也可直接传 BV 号。网址要包含 BV 号，分 P 未指定时取 P1。越界会报错。`--qn` 默认 80，清晰度以输出为准。额外生成 `audio.m4s`。
- B 站 Cookie 支持 Netscape 文本和浏览器导出的 JSON 数组或含 `cookies` 数组的对象。显式 `--cookies PATH` 优先，其次用配置的 `cookies_path`。JSON 转换只保留 B 站域名条目，默认清理中间文件。仅有明确要求时用 `--keep-cookies` 保留 `.cookies_netscape.txt`。
- 通用取源需用户自行安装 yt-dlp。使用单条视频链接，忽略 yt-dlp 本机配置。只有当次传入 `--cookies PATH` 才使用指定的 Netscape 文件。Cookie 内容不分享、不提交、不打印。
- 本地文件需含视频及音轨。MP4 直接复制，其余容器以首个有效视频轨和首个音轨尝试无损转封装。失败时请准备兼容 MP4 的素材。
- 成功后检查 `full.mp4` 和 `status --json` 中的来源、时长及 `fetch` 状态。复用前对照母版与原任务记录，B 站还需核对 BV、分 P、cid 与 UP 主。curl 退出码 22 时先查链接、登录态和访问权限。

## 转写

```bash
python3 "$SKILL/scripts/clip.py" transcribe full.mp4 --out-prefix transcript --prompt "普通话访谈，主持人甲，嘉宾乙。"
```

也可输入本次 B 站取源得到的 `audio.m4s`，脚本会从非 WAV 输入提取 16 kHz 单声道 WAV。默认 `auto` 优先 mlx-whisper，再尝试 faster-whisper。可用 `--backend faster --fw-model medium` 或 `--backend mlx --model 本地模型目录` 指定模型。

输出 `transcript.json`、`transcript.txt` 和 `transcript.srt`。结果为零段时检查音轨与模型，旧转写文件不能用作本次结果。

## 选题定位

```bash
python3 "$SKILL/scripts/clip.py" find transcript.json --kw 育苗,播种
python3 "$SKILL/scripts/clip.py" find transcript.json --window 55:50 57:50
python3 "$SKILL/scripts/clip.py" find transcript.json --seg 56:03-57:57
```

`--kw` 按关键词找命中上下文，`--window` 查看时段文本，`--seg` 逐句显示。时间支持秒、分:秒和时:分:秒，结束要晚于开始。把起止落在语句边界，首尾可留 0.3–0.5 秒。按实际素材定条数，先将选片方案交用户确认。

## 切片与字幕

按确认后的方案写 `clips.json`，时间单位为秒。

```json
[
  {"name": "clip1_育苗", "start": 3363.4, "end": 3476.6},
  {"name": "clip2_播种", "start": 3212.0, "end": 3363.4}
]
```

```bash
python3 "$SKILL/scripts/clip.py" cut --src full.mp4 --transcript transcript.json --spec clips.json --out-dir clips
```

- 有硬字幕校对稿时将 `--transcript` 指向 `subs_checked.json`，格式为 `[{"start": 1.2, "end": 3.4, "text": "示例"}]`。可用 `--fixes fixes.json` 指定纠错表，例如 `{"育秒盘": "育苗盘"}`。
- 规格需为非空列表。片段名用安全纯文件名，忽略大小写后也须唯一。时间为有限秒数，满足 `0 <= start < end`，起点早于片尾。结束超过源片 0.5 秒以内时截到片尾，再长则报错。
- 输出 `clips/<name>.mp4` 和按片段起点计时的 SRT。默认略去重叠不足 0.25 秒的字幕。`--no-video` 只生成字幕。

## 竖屏成片

```bash
python3 "$SKILL/scripts/clip.py" render --clip clips/clip1_育苗.mp4 --srt clips/clip1_育苗.srt \
  --title "阳台育苗示范|怎样选择育苗盘" --out vertical/clip1_育苗.mp4 --tag clip1
```

- 默认用 1080×1920 画布和 1080×810 画面区。根据人物和硬字幕位置调整 `--src-crop 宽:高:x:y`，默认不传。核对人物没有被切掉，画面没有双层字幕。
- 标题可用 `|` 分行。可用 `--font` 和 `--font-index` 指定中文字体。字幕超高时调整字幕长度或 `--sub-h`。没有解析到字幕时检查 SRT 时间码和编码。
- 标题和字幕由 Pillow 生成透明层。渲染失败时查看报错，`--keep-temp` 可保留中间层供排查。渲染后核对成片尺寸、音轨和时长。

## 封面与抽帧

```bash
python3 "$SKILL/scripts/clip.py" cover --video vertical/clip1_育苗.mp4 --time 2 --name cover1_育苗
python3 "$SKILL/scripts/clip.py" frames --video full.mp4 --times "56:05,56:15,56:25" --out-dir frames
```

`cover` 默认将底图、1080×1440 竖封面和 1080×810 横封面写入 `covers/`。按实片替换时间点，打开图片检查标题、人物及商品是否入镜。

## 查看和记录进度

```bash
python3 "$SKILL/scripts/clip.py" status --work-dir . --json
python3 "$SKILL/scripts/clip.py" status --work-dir . --set-step find --state done --note "选片方案已确认"
```

`status` 读取 `project.json`，并展示现有产物。发布或存草稿后按[平台清单](platforms/douyin.md)核验，可用 `status --record-pub` 同步记录。

## 单独使用底层脚本

`bili_fetch.py`、`transcribe.py`、`find_topic.py`、`clips.py`、`render_vertical.py` 仍可单独调用，各自的 `--help` 列出参数。直接调用时按脚本要求准备输入和记录进度。
