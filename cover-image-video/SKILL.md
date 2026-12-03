---
name: cover-image-video
description: 封面生成图片技能（2026-12-03 创建）。封面图片生成视频并保证封面自带文字全程保留：用自备 nxxt key（不消耗积分）把封面图生成 720x1280 竖版动态视频，再把封面文字做成镂空层（透明背景纯文字）贴回成片，文字跟随画面运动、全程存在、无任何特效。触发场景包括：封面/海报图片生成视频、图生视频后要求原图文字保留跟随、模型裁掉封面文字需要恢复、i2v 封面视频制作。文字特效方向（粒子/扫光/发光/电影感）已于 2026-12-03 被用户明确否决，禁止再尝试。
agent_created: true
---

# 封面生成图片（Cover Image Video）

## Overview

把封面图（自带剧名/副标题文字）生成 9:16 竖版动态视频，并解决"图生视频模型会把封面文字扭曲/裁掉"的固有问题：将封面文字提取为镂空层（透明背景、纯文字、带描边），贴回成片并**跟随画面运动、全程保留**。文字只跟随、只存在，**不做任何特效**（无粒子、无扫光、无发光、无电影感处理）。

本技能创建于 2026-12-03，以此为界：此前的特效类旧脚本（粒子版/电影感 V1-V4 等）全部作废，不再属于本技能、不得复用。

## 何时使用

- 用户给一张封面图（或指定封面路径）要求生成视频，且封面自带文字需要保留
- 图生视频成片中封面文字被模型裁掉/扭曲，要求"文字镂空、一直跟随、一直存在"
- 批量封面视频制作（每张封面独立跑一遍三段流程）

## 硬性规则（违反即停止）

1. **文字效果 = 镂空文字跟随画面运动 + 全程存在**。禁止粒子、扫光、发光脉冲、电影感调色、金色渐变特效等一切"动效"——2026-12-03 用户已明确否决，不得再尝试或"升级"。
2. **走自备 key（nxxt.adsl.cn），禁止积分通道**。密钥只从 `C:/Users/HP/.workbuddy/models.json` 进程内读取，任何落盘 JSON 必须脱敏（`[REDACTED]`），密钥本身绝不写盘。
3. **OCR 门禁不可省略**：每 0.5s 抽帧，基线文字存在 + 零新增字幕；spec 通过不等于完成，成片必须逐项核验。
4. **成片规格**：720×1280（9:16）、30fps、帧序连续；输出目录与命名遵循项目既定规则（不擅自改）。
5. **同一封面沿用同一套文字处理**；不同封面可各自独立处理，但处理方式都是"镂空跟随"，不换特效风格。

## 工作流（三脚本串行）

全部脚本位于 `scripts/`，用绝对路径调用；cv2 中文路径读写已在脚本内处理。

### 第 1 步：封面图生视频

```bash
python scripts/gen_cover_video.py --cover <封面.jpg> --outdir <工作目录> [--model wan3.0-video] [--duration 6] [--resolution 720p] [--ratio 9:16]
```

- 默认提示词已包含"文字全程保留 + 画面构图固定 + 禁止新增字幕"；如需自定义用 `--prompt`。
- 幂等：`outdir/state.json` 存在则续跑，绝不重复提交；超时（默认 15 分钟）保留任务号，重跑自动续查。
- 产出：`<task_id>_raw.mp4` 原片 + `state.json`（含 `qc_pass` 状态与 baseline_texts）+ `contact_6frames.jpg`。
- **预期**：多数模型（wan3.0-video 等）仍会在中后段裁字——这是正常现象，交给第 2、3 步恢复；提示词尝试无效时**不重试提示词路线**，直接走贴字。

### 第 2 步：提取镂空文字层

```bash
python scripts/extract_text_layer.py --ref <参考帧.png> --out <text_only.png>
```

- 参考帧取文字完整清晰的时刻（成片 0.5s 帧，或第 3 步探测出的文字消失前最后完整帧）：`ffmpeg -ss 0.5 -i <raw> -frames:v 1 ref.png`。
- 原理：RapidOCR 定位文字 union 框 → 框内白字高亮 mask（HSV V≥140 且 S≤150）→ 膨胀纳入描边 → 高斯羽化 → 输出 RGBA（背景透明=镂空）。
- 脚本末尾打印 `BOX=x0,y0,x1,y1`，该值直接作为第 3 步 `--box` 参数。
- 若白像素过少（非白色文字），停止并人工确认文字颜色，不擅自改抠字策略。

### 第 3 步：跟随运动贴字（核心）

```bash
python scripts/patch_text_follow.py --raw <原片.mp4> --cover <封面.jpg> \
    --text-png <text_only.png> --box 27,1071,690,1265 --out <成片.mp4>
```

- 自动用 OCR 每 0.2s 精扫全片定位文字消失时刻 first_miss，取 ref_t = first_miss − 0.2；可用 `--ref-t/--start-patch` 手动覆盖。
- 运动估计：ORB(4000) + BFMatcher(0.78) + RANSAC 仿射，相位相关兜底，0.1s 采样 + boxcar 7 平滑。
- 合成：残迹修复框随真实运动矩阵映射 → `cv2.inpaint`(TELEA, r=5) 逐帧修复 → 文字层 `warpAffine`（**必须带 `cv2.WARP_INVERSE_MAP`**）跟随平移/旋转/缩放 → alpha 混合。
- 跟随参数（已验证经验值，`--base-scale 0.85 --k-follow 0.6 --ema-a 0.30`）：文字块近全宽时全量跟随会被"完整可见"clamp 吞掉位移，故基线缩小 0.85 + 位移取 0.6 比例 + EMA 把模型跳变转成约 1s 缓动。
- 门禁自动执行：全片每 0.5s OCR（基线文字存在 + 零新增字幕）→ 残迹复查 → 6 帧联系表 → `<成片名>_state.json`。

## 批量生产调度（多剧并行提速，2026-12-03 验证）

多剧大批量（如 11 剧 150 条）使用全局调度器 `batch_global.py`（位于项目 edit 目录，随批次复制后改 `round2_batch.py` 顶部 `BASE`/`DATE` 常量），**不要每剧独立进程各自开并发**：

```bash
python batch_global.py --gen-workers 8 --local-workers 8 \
    --model doubao-seedance-2-0-mini --prompt-file 提示词.txt
```

架构与经验值：

1. **全局单一 gen 线程池**（默认 8 并发）：2026-12-03 探针实测 nxxt 在并发 4/6/8 下零失败、组总时长 224s/158s/148s 单调下降，8 并发最优。若未来并发再提高，先重跑 `probe_concurrency.py`（`--no-qc` 纯测 API 侧）。
2. **流水线**：gen 完成 1 条立即 motion→sfx→tts→mix→verify，远程 API 等待与本地 ffmpeg/TTS 完全重叠，消除阶段串行空转。
3. **智能重试**：每条 gen 至多 3 次；第 2 次自动追加"严格禁止改写/删减/新增任何文字"强化提示（`STRONG_APPEND`），第 3 次再加随机 `--seed`（已确认 nxxt 接受 seed 字段）。实测该组合把失败重试轮次从 8-12 轮降到 1-2 轮。
4. **幂等续跑**：per-item `state.json` + TTS 缓存（台词+声线哈希）+ sfx 缓存 + 成片存在性；中断重启直接续跑，不重复生成、不重复计费。
5. **兜底**：单剧循环重试 `retry_loop.py <idx> [rounds] [workers]`（workers 默认 6）。
6. **交付汇报**：调度器输出对话框文字汇总（按剧条数），不生成 md 清单（用户 2026-12-03 要求）。

## 交付门禁清单（逐项核验后才可交付）

1. ffprobe：720×1280、30fps、单视频流、时长符合要求、完整解码无异常
2. OCR：全片每 0.5s 抽帧，每帧基线文字存在，零新增字幕（联系表 6 帧人工复核）
3. 文字跟随正确性：贴字区间内文字重心稳定（±3px 内）、无闪烁消失；残迹修复无漂移白痕
4. 音轨：模型自带环境音允许保留（效果测试批），正式交付按项目规则静音处理
5. `state.json` 完整记录：box、ref_t、patch_start、motion_samples、gate_report、gate_all_pass

## Resources

- `scripts/gen_cover_video.py` — 图生视频（nxxt key、轮询、下载、QC 门禁）
- `scripts/extract_text_layer.py` — 镂空文字层提取
- `scripts/patch_text_follow.py` — 跟随运动贴字 + 残迹修复 + 门禁（核心）
- `references/nxxt_api_notes.md` — nxxt API 细节、状态识别、脱敏与幂等规则
- `references/pitfalls.md` — 已验证的技术坑与经验（OpenCV warpAffine 语义、OCR 局限、参数经验）
