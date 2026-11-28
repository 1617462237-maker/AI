---
name: short-video-freeze-ui
description: 将短视频末帧定格补齐到指定时长，并叠加海外短视频暂停键或旋转加载圈；支持单条/批量、两种样式对半分配或同时出两版。用户提出“片尾定格”“暂停视频”“加载中”“TK缓冲界面”“两个版本对半出”等需求时使用。
agent_created: true
---

# 短视频片尾定格与暂停加载界面

## 适用范围

在短视频原有播放段结束后复制**最后一个画面**，适度压暗，仅从定格开始叠加中央白色暂停键或持续旋转的加载圈。保留原段音视频与字幕，原段结束后静音。保留原生画幅，输出 H.264/AAC MP4，不改写输入文件。

专用于用户已指定的片尾定格工作流；复杂剪辑、口播转写、字幕生成等改走 `video-use`。

## 工作流程

1. 先核对输入是单个 MP4 还是含 MP4 的文件夹、输出位置、总时长和所需样式。明确交代原片不足目标时长才能补足；长于目标时长时**报错，不默默裁剪**。针对剪辑策略按 `video-use` 的要求先取得用户确认；用户已经指明定格、目标时长、样式及目录时，直接执行。
2. 使用 `scripts/freeze_ui.js`。依赖 Node.js 18+ 和 FFmpeg/FFprobe；可用 `--ffmpeg`、`--ffprobe` 传可执行文件绝对路径。使用 `--dry-run` 预览数量与分配后执行；先确定目标目录存在或明确创建它。不可将输出覆盖到输入，已有输出默认拒绝覆盖。
3. 批量“对半出”使用 `--mode balanced`：文件名字典序交替分配。如果文件名含 `FA_001_01` 一类集号/片段序号，自动按每集片段序号奇数暂停、偶数旋转；奇数条总数时无法严格对半，先让用户决定多出的那一条。需要每条素材两种成片，使用 `--mode both`。
4. 编码完成后脚本逐条核对时长、帧数、原生画幅和音轨，并打印汇总。再抽样查看原片、切换瞬间、定格中段与结尾，确认图标出现时机、加载圈转动与原音不在补长段继续播放。向用户报告实际成功数、两种样式数量、异常及输出目录。
5. 如果用户指定可发布成品，另做音频响度检查与内容复核。只对新成品执行处理，不移动或删除原视频。

## 调用示例（PowerShell）

```powershell
node "<skill-dir>\scripts\freeze_ui.js" --input "C:\input\clips" --output "C:\output\paused" --mode balanced --duration 10 --ffmpeg "C:\tools\ffmpeg.exe" --ffprobe "C:\tools\ffprobe.exe" --dry-run
node "<skill-dir>\scripts\freeze_ui.js" --input "C:\input\clips" --output "C:\output\paused" --mode balanced --duration 10 --ffmpeg "C:\tools\ffmpeg.exe" --ffprobe "C:\tools\ffprobe.exe"
```

单条可直接把 `--input` 指向 MP4；`--mode pause` / `spinner` 仅输出指定样式，`both` 为每条输出两个版本。可选 `--jobs 4`（并发量）和 `--skip-existing`（仅跳过**通过参数校验**的既有文件）。默认目标30fps、压暗25%、加载圈每秒1.15圈、质量CRF 18；修改风格前先在一条代表视频上预览。输出命名 `<原文件名去扩展名>_<时长>s_pause.mp4` 或 `_spinner.mp4`，如 `FA_001_01_007.27-009.67_10s_pause.mp4`。

## 资源

- `scripts/freeze_ui.js`：通用批处理、渲染、逐条核验；无案例专属路径或数量限制。
- `assets/ui_pause.png` / `assets/ui_spinner.png`：透明白色暂停键与加载圈形状；后者由视频滤镜旋转。
