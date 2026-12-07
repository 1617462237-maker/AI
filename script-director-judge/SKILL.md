---
name: script-director-judge
description: 三版候选脚本 + 导演对照抽帧画面裁决的脚本质量控制 Skill。当用户要求"优化抽帧画面生成的脚本""生成三个脚本对比""导演 Skill 判断哪个脚本更好""三个相同加优化点"等场景时使用；在视频复刻/逐帧脚本流程中，对某一镜头先由三家不同厂商模型各出一版「还原原片」候选脚本，再由导演对照抽帧画面终审选出定稿脚本，之后才进入画面生成。导演是必经节点，任何一致情况都不跳过。
agent_created: true
version: 1.1
---

# Script Director Judge（脚本导演裁决）

## Overview

为视频复刻的"抽帧画面 → 脚本"环节增加一道质量控制：针对单个镜头/场景，先由多模型（或多提示视角）生成三版候选脚本，再按裁决规则选出唯一可用脚本。核心原则：**导演裁决必须对照抽帧画面**，脚本再漂亮，与画面不符即淘汰。裁决完成后才允许进入画面生成。

## 裁决规则（用户定义，不得自行更改）

1. **导演是必经节点**：三版全不同 / 两同一异 / 三版全同，三种情况**都必须**由导演对照抽帧画面终审，不存在任何跳过分支。
2. 字符级 Jaccard（阈值 0.82）只用于生成给导演的**风险提示**：两版相同最危险（同一处错误被锁死），必须重点核验两版共有的每个画面事实；不得据此直接采信。
3. 三版内容**全部锚定「还原原片」**，差异只来自观察维度，不按情绪分视角：
   - `还原-人物动作`（人物、服装、动作起止、相对位置）
   - `还原-场景道具`（环境、材质、道具、光线色温）
   - `还原-机位构图`（景别、机位、构图、镜头运动）
4. 三版必须由**三家不同厂商**的视觉模型生成；默认 `qwen4-max` / `doubao-seed-2-0-pro` / `qwen3.8-max`，降级池按顺序替换，**已占用模型绝不复用**。
5. 导演终审四步固定：① 不看候选稿，自己逐帧列画面事实 → ② 用事实清单比对候选稿，标出漏写/编造 → ③ 只按"谁更接近原片"选底稿（不看文采、不看感染力）→ ④ 在底稿上修正事实错误出定稿，**每处事实错误必须改完，不许只改一处**。
6. **V1.1 动作证据带**：导演除稀疏关键帧外，额外收到该镜连续帧序列（每秒 2 帧、上限 16 帧、每帧带原片秒数），必须先写 `motion_track`（动作主体起始姿态→中间→结束姿态 + 明确方向），特别警惕抬起/落下、靠近/分开、进入/离开三类动作反转，再据此比对候选稿。连续帧不足 4 帧时退回关键帧模式，方向不确定处必须写"不确定"，不得猜测。
7. **V1.1 优化点逐条可校验**：导演输出 `optimization_items` 数组，每条事实错误含 `frame`/`fact`/`draft_error`/`fix` 四字段；`optimization_point` 为同批优化点用分号连接的展示文本，条数须一致。代码用二元组覆盖率逐条核验 `fix` 是否落进 `final_script`，不合格自动带问题清单退回重做，最多 3 轮，3 轮不合格即中止该镜。禁止写"加强情绪""优化运镜"这类创作性建议；无事实错误则数组为 `[]`、文本为空。
8. 裁决产出 `final_script.txt` 后，才进入下一步画面生成（如易创 Seedance 复刻）。

## 视觉模型通道（实测 2026-12-07）

- 三版候选默认：`qwen4-max`（约 3.4s）、`doubao-seed-2-0-pro`（约 10.9s）、`qwen3.8-max`（约 11.6s），三家不同厂商，均支持 base64 data URI 图片。
- 降级池：`doubao-seed-2-0-lite` / `doubao-seed-2-1-pro`（约 53.9s）/ `qwen4-max` / `qwen3.8-max`；按顺序尝试，跳过已占用模型。
- 导演终审通道：`doubao-seed-2-0-pro` → `qwen4-max` → `qwen3.8-max`。
- 不可用：`glm-5.2`（仅文本）、`qwen3.7-max`（content 结构不符）、`deepseek-flash`（图能读但输出思维链，易截断）；`gpt-*` 403、`NovaMind-1111` 503。
- 模型配置从 `C:/Users/HP/.workbuddy/models.json` 读取，字段：`id` / `url` / `apiKey`。

## Workflow

### 前置准备

1. 确认抽帧目录存在：`frames/f_001.jpg` 等（5fps 抽帧，优先 `frames/small/` 缩略图；可用环境变量 `RC_FRAME_DIR` 覆盖目录名）。
2. 准备场景描述文件：纯文本，写清该镜头原始时间码、角色约定、目标时长。
3. 确定抽帧帧号列表：选取能覆盖该镜头起、中、末的若干帧（如 `1,6,11`）。
4. V1.1 连续帧序列由 `build_seq_indexes()` 自动生成（以关键帧为锚、每秒 2 帧、上限 16 帧）；如需手工指定，在 `judge`/`run` 后加 `--seq 帧号列表`。

### 运行流水线

```bash
python scripts/judge_pipeline.py run <工作目录> <场景描述文件> <帧号列表>
# 例：python scripts/judge_pipeline.py run C:/.../work shot1_desc.txt 1,3,6,9
```

`run` = 生成三版候选 → 裁决 → 打印定稿。也可分步执行：

```bash
python scripts/judge_pipeline.py candidates <工作目录> <场景描述文件> <帧号列表>
python scripts/judge_pipeline.py judge       <工作目录> <帧号列表> [--seq 帧号列表]
python scripts/judge_pipeline.py review      <工作目录>
```

自定义模型通道（必须三家不同厂商、禁止重复）：`--models qwen4-max,doubao-seed-2-0-pro,qwen3.8-max`。

### 产物

| 文件 | 内容 |
|---|---|
| `candidates.json` | 三版候选脚本（来源模型、写作视角、脚本正文） |
| `judge_result.json` | 判定类型、选定版本、导演理由、`motion_track`、`seq_frames`、`optimization_items`、`optimization_point`、`checks`（自检轮次）、定稿脚本 |
| `final_script.txt` | 定稿脚本，供下一步生成直接读取 |

### 与复刻流程衔接

定稿后，把 `final_script.txt` 内容并入该剧集的总剧本（保持角色占位符 `{角色名}` 或 `@图片N` 约定），再走易创复刻 / Seedance 生成的建任务 → 提交分镜 → 生成流程。**脚本未经裁决定稿，不得进入生成。**

## 关键实现说明

- 相似度判定：字符级 Jaccard，阈值 0.82；≥0.82 仅作风险提示，**不再触发任何跳过导演的分支**（`director_used` 恒为 `true`）。
- 导演裁决返回严格 JSON（`motion_track`/`best`/`reason`/`optimization_items`/`optimization_point`/`final_script`），解析失败带提示重试，不静默降级。
- 三版候选共用「复刻铁律」：只写抽帧中肉眼可见的事实，不得强化情绪、改色调、加运镜设计；差异只来自观察维度（人物动作 / 场景道具 / 机位构图）。
- 导演 prompt 固定四步终审流程 + 前置 `motion_track` 动作证据；`optimization_items` 每条四字段，`optimization_point` 用分号连接、条数一致。
- `validate_items()` 用二元组覆盖率（阈值 0.34）逐条核验 `fix` 是否进入定稿；不合格在最多 3 轮内带问题清单退回，`checks` 留痕每轮结果。
- 降级逻辑：`cmd_candidates` 按降级池顺序换模型，已占用模型跳过，避免同源模型"同错"；`call_chat` 对 `reasoning_content` 做兜底提取。
