# video-to-short-clips

把你拿到授权的长视频按主题剪成带大标题、大字幕的竖屏短片，每条配一张竖封面和一张横封面。视频可以来自 B 站、YouTube 等 yt-dlp 支持的网站，也可以是你电脑里的文件。你可以只要本地成片，也可以让助手在你逐条确认之后，帮你存草稿或发到抖音。

## 平时怎么用

像平时聊天一样告诉助手你要什么。

- “这是 B 站的链接，帮我挑两段讲育苗的内容剪成短片，文件留在电脑上就行。”
- “这期 YouTube 播客我拿到了剪辑授权，帮我找一段讲睡眠的内容，先给我看看打算剪哪段。”
- “用我电脑里这段录好的访谈，剪一条嘉宾讲换工作的短片。”
- “这条想挂小黄车，先查账号能不能挂这件商品，再看看视频里有没有拍到实物。”
- “以后默认用 faster-whisper 来把讲话转成字幕。”
- “以后换个默认字体，字幕也再大一点。”

## 安装和自检

最省事的办法是把这句话发给你正在用的 AI 助手。

```text
帮我安装这个 skill：https://github.com/wyx-98/video-to-short-clips
```

如果你在几个助手里都要用，可以把文件放在 `~/.agents/skills/`，再给其他助手建一个指向它的软链接。这样更新时只改一份。macOS 和 Linux 可以在终端执行下面这些命令，只给你用的助手建链接即可。

```bash
mkdir -p ~/.agents/skills
git clone https://github.com/wyx-98/video-to-short-clips.git ~/.agents/skills/video-to-short-clips

# Claude Code
mkdir -p ~/.claude/skills
ln -s ~/.agents/skills/video-to-short-clips ~/.claude/skills/video-to-short-clips

# Antigravity
mkdir -p ~/.gemini/config/skills
ln -s ~/.agents/skills/video-to-short-clips ~/.gemini/config/skills/video-to-short-clips
```

Windows 可以用 PowerShell 复制到对应目录。以后更新原目录后，也要更新你用到的副本。

```powershell
$shared = Join-Path $HOME '.agents\skills'
New-Item -ItemType Directory -Force -Path $shared | Out-Null
$skill = Join-Path $shared 'video-to-short-clips'
git clone https://github.com/wyx-98/video-to-short-clips.git $skill

# Claude Code
$claude = Join-Path $HOME '.claude\skills'
New-Item -ItemType Directory -Force -Path $claude | Out-Null
Copy-Item -Recurse -Path $skill -Destination $claude

# Antigravity
$antigravity = Join-Path $HOME '.gemini\config\skills'
New-Item -ItemType Directory -Force -Path $antigravity | Out-Null
Copy-Item -Recurse -Path $skill -Destination $antigravity
```

装好后，如果助手还找不到这个技能，开一个新对话再试。

剪视频需要 Python 3.10 或更新版本、FFmpeg（支持 libx264、qtrle 和 AAC）、ffprobe 和中文字体。给 B 站链接还需要 curl。要处理 YouTube 等其他网站的链接，再装 yt-dlp。本机视频只需要剪辑和转字幕用的工具。

在技能目录里用 `python3 -m pip install -r requirements.txt` 安装 Python 依赖。要把讲话转成字幕，还要选装一个工具。有 Apple 芯片的 Mac 可用 `python3 -m pip install mlx-whisper`，其他电脑可用 `python3 -m pip install faster-whisper`。第一次转字幕时，如果电脑上还没有模型文件，可能需要联网下载。Windows 上可以把这里的 `python3` 换成 `python`。

第一次使用时，可以让助手先跑自检，看看本机有哪些工具、能做哪些步骤、还缺哪些东西。想自己查，在技能目录执行 `python3 scripts/clip.py doctor`。其他命令见[命令与参数](references/commands.md)。

## 改默认设置、保存样式和扩展

你可以直接告诉助手以后用哪个转字幕工具、哪种字体，或把一套标题和字幕样式存起来，下次剪同类视频时继续用。默认设置和样式放在 `~/.config/video-to-short-clips/`，升级技能时会保留。需要登录文件时，设置里只记文件路径，Cookie 内容和密钥由你自己保管。

想自己改样式、接入新的网站或增加发布平台，可以看[配置和扩展说明](references/extend.md)。

## 支持范围、实测情况与边界

支持 B 站、yt-dlp 在你电脑上能处理的网站，以及带声音的本地视频。仓库附带[抖音发布与草稿清单](references/platforms/douyin.md)，用于核对账号、商品和发布结果。协助上传、存草稿或发布需要助手能操作浏览器。

macOS 上实测过剪辑、生成竖屏成片、做封面和改配置，也用模拟数据离线测过下载和转字幕。Windows 和 Linux 已做适配，欢迎反馈真机使用情况。

- 只用已获授权的素材，传播和带货也要在授权范围内。
- 技能不会把 Cookie 明文存进设置或项目记录。需要登录时，给助手本机文件路径即可。
- 缺软件时，助手会告诉你缺什么，由你决定是否安装。
- 每条都要由你明确确认保存草稿或发布。遇到验证码，请你自己完成验证。

## 卸载

删掉技能目录即可。如果为其他助手建了软链接或复制了目录，也一起移除。想清掉保存的个人设置和样式，再删掉 `~/.config/video-to-short-clips/`。

## 仓库目录与协议

```text
.
├── .gitignore
├── LICENSE
├── README.md
├── SKILL.md
├── requirements.txt
├── references/
│   ├── commands.md
│   ├── extend.md
│   └── platforms/
│       └── douyin.md
├── scripts/
│   ├── bili_fetch.py
│   ├── clip.py
│   ├── clips.py
│   ├── find_topic.py
│   ├── render_vertical.py
│   └── transcribe.py
└── tests/
    ├── lint_skill.py
    └── test_skill.py
```

在仓库根目录运行以下命令，分别检查文档和脚本，再用本地测试视频检查剪辑流程。第二条需要 Pillow、FFmpeg、ffprobe 和可用字体。两条都可以离线运行。

```bash
python3 -B tests/lint_skill.py
python3 -B -m unittest discover -s tests -p 'test_*.py' -v
```

项目采用 [MIT 协议](LICENSE)。
