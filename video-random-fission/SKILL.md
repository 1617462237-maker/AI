---
name: video-random-fission
description: 视频随机裂变引擎。当用户需要把一条或多条视频批量生成多个"画面/时序指纹不同但观感正常"的差异化副本时使用。7 种手法随机组合：智能调色、画面锐化、缩放画面、视频加速、随机抽帧、掐头去尾、动感扫光；支持参数随机化、强度分级、音画同步、清单记录。触发词：视频裂变、视频去重、批量生成不同版本、一鱼多吃、视频随机处理、伪原创视频、矩阵视频差异化。
agent_created: true
---

# 视频随机裂变 Skill

把源视频批量裂变成多个差异化副本，用于多平台矩阵发布、去重、一鱼多吃。
核心是保证每份副本的像素/时序指纹不同而观感正常，且音画同步。

## 何时使用

- 用户要把一条/一批视频生成 N 个"不一样"的版本
- 用户提到视频去重、伪原创、矩阵差异化、视频裂变
- 用户列出智能调色/锐化/缩放/加速/抽帧/掐头去尾/扫光等手法并要求随机处理

## 前置检查

1. 确认 `ffmpeg` 和 `ffprobe` 可用（`ffmpeg -version`）。不可用则先让用户安装并加入 PATH，不要自行安装系统软件。
2. 需要处理的 7 种滤镜：`eq colorbalance unsharp cas scale crop setpts atempo select trim atrim asetpts gradients blend`。
   多数 ffmpeg 构建都含这些；若缺 `gradients`，从 `effects` 中排除 `sweep` 即可继续。

## 标准工作流

### 第 1 步：明确输入与参数

向用户确认（能从上下文推断的不要重复问）：
- 源视频路径（文件或目录）
- 每条生成几个副本（默认 3）
- 是否指定手法（默认 7 种全开、随机组合）
- 强度档位 mild / normal / strong（默认 normal）
- 输出目录

### 第 2 步：执行裂变

调用核心脚本：

```bash
python <skill目录>/scripts/video_fission.py <源视频或目录> -o <输出目录> -n <数量> [选项]
```

常用选项：
- `--seed N`：固定随机种子，可复现同一批结果
- `--effects color,zoom,speed`：只启用指定手法（缩写：color sharpen zoom speed frame_drop trim sweep）
- `--max-effects N`：单个副本最多叠加几种手法（默认 3）
- `--strength mild|normal|strong`：手法幅度（默认 normal）
- `--recursive`：递归扫描输入目录
- `--jobs N`：并行处理的源视频数（默认 2）
- `--crf N`：画质，越小越清晰（默认 23）
- `--dry-run`：只打印 ffmpeg 命令不执行，用于先给用户预览
- `--name-mode drama`：按每条素材自身剧名命名（推荐用于多剧混合目录）
  - `--date-tag 261209`：命名中的日期段
  - `--variant-tag "视频裂变衍生-SYY"`：命名中的衍生标识段
  - 输出格式：`{剧名}-{日期}-{标识}-{两位序号}.mp4`
  - 剧名从文件名第 3 段提取（上传人-语种-剧名-国外-...）；同一剧名下多条素材编号连续累加，不重名
- `--name-mode custom --drama-name X`：所有素材统一用剧名 X
- 默认 `--name-mode stem`：用源文件名做基名，各自从 -01 开始

多剧混合目录的命名实例：
```bash
python video_fission.py <素材目录> -o <导出目录> -n 5 \
  --name-mode drama --date-tag 261209 --variant-tag "视频裂变衍生-SYY" --jobs 4
```
生成如 `Gorda_y_Traicionada_Volvi_a_Ganar-261209-视频裂变衍生-SYY-01.mp4`；
同剧第二条素材自动接 -06..-10。

建议流程：先用 `--dry-run` 展示将生成的命令让用户确认，再正式执行。
用户已明确要直接出片时可直接执行，不必预览。

### 第 3 步：核验与汇报

1. 列出输出文件数量是否与预期一致
2. 抽查 1~2 个副本：用 ffprobe 核对时长/分辨率，确认音轨存在
3. 打开 `fission_manifest.json` 汇总每个副本用了哪些手法和参数
4. 按用户偏好用纯文字汇报（不用 Markdown 表格，不单独建清单 md 文件）

## 关键约束

- 不覆盖源文件，输出一律写入新目录
- 不处理用户未指定的视频：输入目录时只处理其中用户明确要裂变的视频，扫描到无关素材先停下来确认
- 音画同步是硬要求：加速必须配 atempo，掐头去尾必须视频音频同步裁剪
- 输出分辨率保持与原片一致；宽高取偶数（H.264 yuv420p 要求）
- 单个副本最多叠加的手数默认 3，避免全手法叠加导致失真和处理过慢
- 每份副本的手法组合与参数都随机，seed 相同则结果可复现

## 资源

- `scripts/video_fission.py`：主脚本，负责探测视频、生成随机方案、构建 ffmpeg 命令、并行执行、写清单
- `references/ffmpeg-recipes.md`：7 种手法的命令、参数边界、音画同步原则与坑（遇到手法细节问题时加载）
