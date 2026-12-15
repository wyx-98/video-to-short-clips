# video-to-short-clips

把已获授权的 B 站长视频按主题剪成带标题和字幕的 1080×1920 竖屏短片。适合访谈、播客等以对话为主的素材。可以只制作本地文件，也可以由具备浏览器操作能力的 Agent 在逐条确认后协助发布到抖音，按需关联商品。

取流脚本只处理 BV 号或含 BV 号的链接。已有带音轨的授权母版可从转写开始。脚本负责媒体处理，选片、校对、封面检查和发布确认由 Agent 与使用者共同完成。仓库不提供账号、模型权重、素材或自动发布接口。

## 安装为 Agent Skill

下载仓库并解压，把含 `SKILL.md` 的目录命名为 `video-to-short-clips`。按所用客户端选择一个位置，复制整个目录，保留 `scripts/` 与 `references/`。不要在目标位置再嵌套一层仓库目录。

| 客户端 | 用户目录 | 仅供一个项目使用 |
| --- | --- | --- |
| Codex | `~/.agents/skills/` | `<项目>/.agents/skills/` |
| Claude Code | `~/.claude/skills/` | `<项目>/.claude/skills/` |
| 其他兼容客户端 | 选用客户端配置的 Skills 目录 | 以客户端的项目配置为准 |

例如在仓库的上一级目录执行以下命令，目标目录已存在时先核对版本。使用 Claude Code 时把 `.agents` 换成 `.claude`。

```bash
mkdir -p "$HOME/.agents/skills"
cp -R video-to-short-clips "$HOME/.agents/skills/"
```

Windows PowerShell 可用以下命令。

```powershell
$dest = Join-Path $HOME '.agents\skills'
New-Item -ItemType Directory -Force -Path $dest
Copy-Item -Recurse .\video-to-short-clips -Destination $dest
```

在客户端重新加载技能或新开会话，检查技能列表中是否出现 `video-to-short-clips`。执行脚本的 Agent 需要能访问所选 Python 环境与任务目录。

## 环境与依赖

使用 Python 3.10+、Pillow 10+、可编码 libx264、qtrle 和 AAC 的 FFmpeg、ffprobe、curl 及中文字体。转写另选一个后端。第一次使用模型可能需要联网下载权重，离线运行前准备好本地模型。

| 系统 | 环境准备 | 字体与转写 |
| --- | --- | --- |
| macOS | 安装 Python、FFmpeg、curl，检查命令可用 | 可用 Hiragino Sans GB。Apple Silicon 推荐 `mlx-whisper`，Intel 推荐 `faster-whisper` |
| Linux | 通过发行版软件包安装 Python、venv、FFmpeg、curl 和中文字体 | 推荐 Noto Sans CJK 与 `faster-whisper` |
| Windows | 安装 Python 和 FFmpeg，将含 ffmpeg.exe、ffprobe.exe 的 bin 目录加入 PATH，检查 curl.exe | 可用微软雅黑与 `faster-whisper`，在 PowerShell 中用 `python` |

在安装后的技能根目录执行。macOS / Linux 示例使用虚拟环境，最后两条安装后端的命令只选一条。

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 -m pip install mlx-whisper     # macOS Apple Silicon
python3 -m pip install faster-whisper  # 其他平台
```

Windows PowerShell 示例直接调用虚拟环境解释器。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install faster-whisper
```

详见[环境预检和脚本命令](references/commands.md)。本地剪辑无需抖音账号。挂车预检、上传、保存草稿与发布需要浏览器文件上传、读取页面状态及交还用户操作的能力。

## 快速使用

将下面的占位链接替换为已获授权的视频。明确授权范围、主题和是否挂车。需要登录态时只提供本机 Cookie 文件路径，不在对话中粘贴内容。将任务目录放在仓库外。

**不挂车，只做本地成片**

> 使用 video-to-short-clips，把已获剪辑授权的 https://www.bilibili.com/video/BVxxxxxxxxxx?p=2 中讲解阳台育苗的部分剪成两条，不挂车。先给我选片方案，确认后交付成片、字幕和封面，不上传。

**挂车，先核对商品与账号权限**

> 这段演示已获剪辑及商业推广授权。请从 https://www.bilibili.com/video/BVxxxxxxxxxx 剪一条介绍育苗盘使用方法的短片，挂车商品是示例园艺六格育苗盘，ID 为示例值 123456。先查权限并确认实物入镜。给我看成片和商品锚点标题，等我逐条确认后再发布。

## 处理流程

1. 核对授权、链接、主题和挂车要求。挂车时先查账号权限及目标商品可用性。
2. 核对 BV 号、分 P、cid 和时长。下载并校验 DASH 双轨，合成含音轨的 `full.mp4`，另存 `audio.m4s`。
3. 提取 16 kHz 单声道 WAV，转写并校对，生成 JSON、文本和 SRT。
4. 按关键词找上下文，抽帧核对人物和商品，提交选片方案供使用者确认。
5. 按确认后的起止时间切片，将字幕时间重定到各片段起点。
6. 渲染标题、字幕与模糊背景，检查音轨、时长、画面与字幕。
7. 从每条成片制作 3:4、4:3 两张封面。
8. 交付成片、字幕、封面及文案。只做本地素材时到此结束。
9. 获得上传授权后逐条查重、上传、按需绑定商品。核对账号、文案、设置和商品信息后，按明确选择发布或保存草稿，回读状态并记录。详见[发布与草稿流程](references/douyin-publish.md)。

## 仓库目录

| 路径 | 用途 |
| --- | --- |
| [SKILL.md](SKILL.md) | Agent 入口、步骤、确认条件及异常处理 |
| [scripts/bili_fetch.py](scripts/bili_fetch.py) | 取流、校验、合并音视频 |
| [scripts/transcribe.py](scripts/transcribe.py) | 转写并导出三种格式 |
| [scripts/find_topic.py](scripts/find_topic.py) | 检索关键词、查看时间窗口 |
| [scripts/clips.py](scripts/clips.py) | 校验切片方案、剪辑与字幕重定时 |
| [scripts/render_vertical.py](scripts/render_vertical.py) | 渲染竖屏成片 |
| [references/](references/) | 命令参考与抖音操作清单 |
| [requirements.txt](requirements.txt) | 核心 Python 依赖 |
| [.gitignore](.gitignore) | 排除常见凭证、本地环境和媒体产物 |
| [LICENSE](LICENSE) | MIT 许可证 |

## 版权与合规声明

本项目仅用于已获授权的素材二次创作与个人学习。使用者应自行确认下载、剪辑、传播及商业推广的授权范围，自行承担版权、肖像、隐私及平台规则等合规责任。未经授权不得上传、发布或挂车。请勿将凭证、原始媒体或个人数据放入公开仓库。

项目代码和随附文档按 MIT 许可证提供。该许可不授予第三方视频、音乐、字体、模型、商品或平台内容的使用权。
