---
name: video-random-fission
description: 视频随机裂变引擎。当用户需要把一条或多条视频批量生成多个"画面/时序指纹不同但观感正常"的差异化副本时使用。7 种手法随机组合：智能调色、画面锐化、缩放画面、视频加速、随机抽帧、掐头去尾、动感扫光；支持参数随机化、强度分级、音画同步、清单记录。触发词：视频裂变、视频去重、批量生成不同版本、一鱼多吃、视频随机处理、伪原创视频、矩阵视频差异化。
agent_created: true
---

# 视频随机裂变 Skill

把源视频批量裂变成多个差异化副本，用于多平台矩阵发布、去重、一鱼多吃。
核心是保证每份副本的像素/时序指纹不同而观感正常，且音画同步。

## 何时使用

- 用户要把一条/一批视频生成 N 个"不一样"的版本（要一条龙裂变+整理请用 `video-fission-derivative`）
- 用户提到视频去重、伪原创、矩阵差异化、视频裂变
- 用户列出智能调色/锐化/缩放/加速/抽帧/掐头去尾/扫光等手法并要求随机处理

## 前置检查

1. 确认 `ffmpeg` 和 `ffprobe` 可用（`ffmpeg -version`）。不可用则先让用户安装并加入 PATH。
2. 需要滤镜：`eq unsharp scale crop setpts atempo select trim atrim gradients blend`。缺 `gradients` 时用 `--effects` 排除 `sweep`。

## 标准工作流

### 第 1 步：明确输入与参数
向用户确认：源视频路径、每条生成几个副本（默认 3）、是否指定手法、强度档位、输出目录。

### 第 2 步：执行裂变

```bash
python <skill目录>/scripts/video_fission.py <源视频或目录> -o <输出目录> -n <数量> [选项]
```

常用选项：
- `--seed N`：固定随机种子，可复现
- `--effects color,zoom,speed`：只启用指定手法（color sharpen zoom speed frame_drop trim sweep）
- `--max-effects N`：单个副本最多叠加手法数（默认 3，下限 2）
- `--strength mild|normal|strong`：手法幅度（默认 normal）
- `--recursive`：递归扫描输入目录
- `--jobs N`：并行源视频数（默认 2）
- `--crf N`：画质（默认 23）
- `--name-mode drama --date-tag 261209 --variant-tag "视频裂变衍生-SYY"`：按实际剧名命名，同剧连续编号
- `--dry-run`：只打印命令不执行

### 第 3 步：核验与汇报
1. 核对输出数量 = 源视频数 × 裂变条数
2. 抽查 1~2 条：ffprobe 核对时长/分辨率/音轨
3. 读 `fission_manifest.json` 汇总手法
4. 纯文字汇报（不用 Markdown 表格，不单独建清单 md）

## 关键约束

- 不覆盖源文件，输出写入新目录
- 不处理用户未指定的视频：输入目录时扫描到无关素材先停下来确认
- 音画同步是硬要求：加速配 atempo，抽帧配 atempo=K/(K-1)，掐头去尾音视频同步裁剪
- 输出分辨率与原片一致；宽高取偶数（H.264 yuv420p）
- **每条视频必须至少 2 种手法**（用户 2026-12-09 要求），最多 3 种（默认）；指定 1 种或 `--max-effects 1` 时脚本自动补齐并提示
- **智能调色幅度 ≤3%**（用户 2026-12-09 最终要求）：brightness ±0.03 内，contrast/saturation/gamma 在 0.97~1.03（mild ±1% / normal ±2% / strong ±3%）
- 每份副本手法组合与参数都随机，seed 相同则结果可复现

## 资源

- `scripts/video_fission.py`：主脚本（探测、随机方案、ffmpeg 命令、并行、清单）
- `references/ffmpeg-recipes.md`：7 种手法的命令、参数边界、音画同步原则与坑
