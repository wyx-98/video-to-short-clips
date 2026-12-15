# 命令与参数

## 环境预检

使用已安装依赖的 Python 3.10+ 环境。渲染需要 Pillow 10+ 和中文字体，转写需要 mlx-whisper 或 faster-whisper。缺少依赖时告知用户，不自动安装。

在独立任务目录执行。下面的 `SKILL` 指向实际安装路径，按需替换。检查每种编码器是否有独立的匹配行。

### macOS / Linux

```bash
SKILL="$HOME/.agents/skills/video-to-short-clips"
for t in ffmpeg ffprobe curl python3; do command -v "$t" || echo "缺 $t"; done
for enc in libx264 qtrle aac; do
  ffmpeg -hide_banner -encoders 2>/dev/null | grep -E "[[:space:]]${enc}[[:space:]]" || echo "缺 $enc"
done
python3 -c "import sys, PIL; print(sys.version, PIL.__version__)"
python3 -c "import mlx_whisper" || python3 -c "import faster_whisper"
ls "/System/Library/Fonts/Hiragino Sans GB.ttc" 2>/dev/null || fc-list :lang=zh | head -3
```

没有 `fc-list` 时可直接检查字体文件，渲染时用 `--font` 指定路径。

### Windows PowerShell

```powershell
$SKILL = Join-Path $HOME '.agents\skills\video-to-short-clips'
Get-Command ffmpeg, ffprobe, curl.exe, python -ErrorAction Stop
$encoders = ffmpeg -hide_banner -encoders
foreach ($enc in 'libx264','qtrle','aac') {
    if (-not ($encoders | Select-String -Pattern "\s$enc\s")) { Write-Warning "缺 $enc" }
}
python -c "import sys, PIL, faster_whisper; print(sys.version, PIL.__version__)"
Test-Path "$env:WINDIR\Fonts\msyhbd.ttc"
```

以下命令使用 Bash。在 PowerShell 中用 `python` 或虚拟环境的 `python.exe` 替换 `python3`，多行命令去掉行尾反斜杠并合成一行。使用 `curl.exe` 调用 curl。

## 取流

```bash
python3 "$SKILL/scripts/bili_fetch.py" --url "https://www.bilibili.com/video/BVxxxxxxxxxx?p=2" --cookies cookies.json --out-dir .
```

- 把占位 BV 号替换为实际值。URL 用双引号包住，避免 shell 解释 `?` 和 `&`。未传 `p` 时默认 P1，超出分 P 范围时报错。`--qn` 默认 80，以实际返回的清晰度为准。
- `--cookies` 可省略。支持 Netscape 文本、JSON 数组 `[...]` 或包装对象 `{"cookies": [...]}`。JSON 仅保留 bilibili.com 和其子域的条目，临时转换文件退出时清理。原文件不删除。只有显式使用 `--keep-cookies` 才将转换结果保留为输出目录中的 `.cookies_netscape.txt`。勿分享、提交或打印凭证。
- 脚本优先选择 AVC 视频和 ID 30280 音轨，缺少该音轨时取最高 ID。用 ffprobe 校验两轨和所选分 P 的时长，再由 ffmpeg 无重编码合并。成功后得到带音轨的 `full.mp4` 与独立转写音轨 `audio.m4s`。
- 记录输出中的 BV 号、page、cid、标题、UP 主、分 P 时长、清晰度、分辨率与大小。出现时长异常或缺轨应停止。curl 退出码 22 时先核对访问权限、登录态和链接，不反复请求。
- 复用前检查母版的音视频轨道和时长，并与原任务记录逐项比对。

```bash
ffprobe -v error -show_entries stream=codec_type,codec_name,width,height,duration -of json full.mp4
```

## 转写

```bash
ffmpeg -y -i audio.m4s -ar 16000 -ac 1 audio16k.wav
python3 "$SKILL/scripts/transcribe.py" audio16k.wav --prompt "以下是普通话访谈，主持人甲，嘉宾乙。" --out-prefix transcript
```

已有本地带音轨母版时，可将第一行的输入换成 `full.mp4`。默认 `--backend auto` 优先导入 mlx_whisper，其次尝试 faster-whisper。可指定 `--backend faster --fw-model medium` 或 `--backend mlx --model 本地模型目录`。

输出 `transcript.json`、`transcript.txt` 和 `transcript.srt`，父目录按需创建。结果为 0 段时脚本报错并保留旧文件，此时不能把旧文件当成本次结果。

## 选题定位

```bash
python3 "$SKILL/scripts/find_topic.py" transcript.json --kw 育苗,播种
python3 "$SKILL/scripts/find_topic.py" transcript.json --window 55:50 57:50
python3 "$SKILL/scripts/find_topic.py" transcript.json --seg 56:03-57:57
```

`--kw` 英文不区分大小写，命中上下文按 45 秒分组。`--window` 按时间窗打印成段文本，`--seg` 逐句打印原文。时间可用秒、分:秒或时:分:秒，必须有限且非负。带冒号时秒数小于 60，三段式的分钟数也小于 60。结束要晚于开始。

## 切片与字幕

先按确认后的方案写 `clips.json`，单位为秒。下例仅示意结构，实际时间应按所选分 P 调整。

```json
[
  {"name": "clip1_育苗", "start": 3363.4, "end": 3476.6},
  {"name": "clip2_播种", "start": 3212.0, "end": 3363.4}
]
```

可选的 `fixes.json` 将统一替换字幕中的错字。

```json
{"育秒盘": "育苗盘", "波种": "播种"}
```

```bash
python3 "$SKILL/scripts/clips.py" --src full.mp4 --transcript transcript.json --spec clips.json --fixes fixes.json --out-dir clips
```

- 有原片硬字幕校对稿时将 `--transcript` 改为 `subs_checked.json`，格式为 `[{"start": 1.2, "end": 3.4, "text": "示例"}]`。没有纠错表时省略 `--fixes fixes.json`。
- 规格需为非空列表。名称须为纯文件名，不含路径、`..`、控制字符和 Windows 非法字符，忽略大小写后仍须唯一。要求有限秒数且 `0 <= start < end`。起点须早于片尾，end 超出源片 0.5 秒以内（含）时截到片尾，超过 0.5 秒整批报错退出。
- 生成 `clips/<name>.mp4` 和从片段起点计时的 `clips/<name>.srt`。`--no-video` 只生成字幕，跳过源片时长检查。
- 转写与切片均写标准逗号 SRT，例如 `00:01:00,000`。渲染器兼容逗号与小数点、UTF-8 BOM 及 CRLF。

## 竖屏渲染

```bash
python3 "$SKILL/scripts/render_vertical.py" --clip clips/clip1_育苗.mp4 --srt clips/clip1_育苗.srt \
  --title "阳台育苗示范|怎样选择育苗盘" --out vertical/clip1_育苗.mp4 --tag clip1
```

- 输出目录自动创建。临时层 `v_<tag>_<pid>_title.png` 和 `v_<tag>_<pid>_sub.mov` 默认在退出时清理，需要排查时用 `--keep-temp`。并发任务应使用不同的成片路径。
- 默认从源画面按比例取景并缩放到 1080×810。1920×1080 素材对应 `--src-crop 1080:810:420:105`，按画面调整以避开硬字幕。检查人物是否被裁切。
- 自动尝试 Hiragino Sans GB、Noto Sans CJK、文泉驿微米黑、微软雅黑。也可用 `--font` 指定字体。Hiragino 默认索引 2，其他字体默认 0，显式 `--font-index` 优先。
- 标题用 `|` 分行，长行自动换行。字幕超高会缩小字号。仍有溢出警告时缩短单条字幕或调整 `--sub-h`，未解析到字幕时先检查 SRT。透明轨失败会停止合成。
- 用前述 ffprobe 命令检查成片尺寸、音轨和时长，再抽看首、中、尾画面。

## 封面与抽帧

将示例中的时间替换为实际选中的秒数。检查两张封面的裁切范围、标题与人物。

```bash
mkdir -p covers frames
ffmpeg -y -ss 2 -i vertical/clip1_育苗.mp4 -frames:v 1 -q:v 2 covers/cover1_育苗.jpg
ffmpeg -y -i covers/cover1_育苗.jpg -vf "crop=1080:1440:0:180" -frames:v 1 -q:v 2 covers/cover1_竖封面3x4.jpg
ffmpeg -y -i covers/cover1_育苗.jpg -vf "crop=1080:810:0:480" -frames:v 1 -q:v 2 covers/cover1_横封面4x3.jpg
ffmpeg -y -ss 3365 -i full.mp4 -frames:v 1 -q:v 3 frames/f_3365.jpg
```

打开抽出的画面核对说话人以及商品是否实际入镜，不能只凭字幕判断。
