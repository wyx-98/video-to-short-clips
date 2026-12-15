# 默认配置、预设和扩展

在任务目录运行命令。先将 `SKILL` 设为本技能的安装目录，Windows 用 `python`。完整流程见[命令与参数](commands.md)。

## 修改默认设置

用 `config show` 查看当前值，`config set <键> <值>` 修改，`config unset <键>` 恢复该项的内置默认值。

```bash
python3 "$SKILL/scripts/clip.py" config show
python3 "$SKILL/scripts/clip.py" config set transcribe_backend faster
python3 "$SKILL/scripts/clip.py" config set fw_model medium
python3 "$SKILL/scripts/clip.py" config set font "/本机路径/中文字体.ttc"
python3 "$SKILL/scripts/clip.py" config set cookies_path "/本机路径/bilibili.cookies.json"
python3 "$SKILL/scripts/clip.py" config set default_platform douyin
```

转写模型可用 `mlx_model` 或 `fw_model` 设置，`language` 保存默认语言，`font_index` 指定字体集合的索引。默认平台用于填写发布记录，实际操作仍以用户确认的平台为准。

配置保存在 `~/.config/video-to-short-clips/config.json`，可通过环境变量 `VIDEO_CLIPS_CONFIG` 指定其他路径。配置在技能目录外，升级技能不会覆盖。只存凭证文件的路径，不存 Cookie 内容或密钥。默认 Cookie 只用于 B 站，其他网站仅使用当次显式指定的 Cookie 文件。

## 保存竖屏样式

```bash
python3 "$SKILL/scripts/clip.py" config preset-save interview --title-y 290 --sub-size 64 --sub-y 1320
python3 "$SKILL/scripts/clip.py" config preset-list
python3 "$SKILL/scripts/clip.py" config set preset interview
```

预设保存为配置文件旁的 `presets/<名称>.json`，可记录字号、纵向位置、字体、裁切范围、帧率和画质。渲染时可用 `--preset interview` 选用，命令行上的样式参数优先。

## 增加视频来源

- B 站链接或 BV 号走 `bili_fetch.py`。需要选分 P 时在链接带上 `?p=N`。
- 其他 HTTP(S) 链接走 `yt-dlp`，取决于本机版本支持的站点和该视频的访问权限。
- 已有授权的本地文件直接传路径。MP4 复制为母版，其他容器尝试无损转封装。

站点确实需要专用脚本时，在 `scripts/` 添加适配器，并在 `clip.py fetch` 按主机名接入。只让该站点使用明确授权的凭证。先在临时目录准备母版、校验音视频轨和时长，成功后才替换 `full.mp4`，并记录 `source.type`、可核对的来源标识、时长及 `steps.fetch`。接入后补上取源示例，并用模拟响应覆盖成功和失败路径。

## 增加发布平台

在 `references/platforms/` 添加平台清单，例如 `xiaohongshu.md` 或 `channels.md`。以[抖音清单](platforms/douyin.md)为参考，按实际页面维护以下内容。

1. 入口、账号、授权、素材规格与封面要求，可能变化的权限门槛附核验日期和来源。
2. 上传前查重，上传后从表单回读标题、描述、封面、可见性、保存权限、发布时间和商品信息。平台没有的字段按实际情况说明。
3. 每条都需明确选择发布或保存草稿，任何确认项变更后重新确认。验证码由用户自行处理。
4. 从草稿列表或内容管理回读状态。状态不明时暂停提交，核实后用 `status --record-pub --platform <平台>` 记录结果。
