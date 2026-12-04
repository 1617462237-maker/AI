---
name: script-director-judge
description: 三版候选脚本 + 导演对照抽帧画面裁决的脚本质量控制 Skill。当用户要求"优化抽帧画面生成的脚本""生成三个脚本对比""导演 Skill 判断哪个脚本更好""三个相同加优化点"等场景时使用；在视频复刻/逐帧脚本流程中，对某一镜头先产出三版候选脚本，再按多数一致或导演裁决规则选出定稿脚本，之后才进入画面生成。
agent_created: true
version: 1.0
---

# Script Director Judge（脚本导演裁决）

## Overview

为视频复刻的"抽帧画面 → 脚本"环节增加一道质量控制：针对单个镜头/场景，先由多模型（或多提示视角）生成三版候选脚本，再按裁决规则选出唯一可用脚本。核心原则：**导演裁决必须对照抽帧画面**，脚本再漂亮，与画面不符即淘汰。裁决完成后才允许进入画面生成。

## 裁决规则（用户定义，不得自行更改）

1. **三个候选都不同** → 交导演 Skill，对照抽帧画面裁决哪一版更好，取导演选定版。
2. **两个相同、一个不同** → 直接取两个相同的那一版（多数一致），不调用导演。
3. **三个都相同** → 不直接采用；导演对照抽帧画面提出**恰好一个**基于画面事实的优化点，输出按该优化点修订后的脚本。
4. 裁决产出 `final_script.txt` 后，才进入下一步画面生成（如易创 Seedance 复刻）。

## 视觉模型通道（实测）

- 稳定可用：`qwen4-max`（主）、`qwen3.8-max`（备），均支持 base64 data URI 图片。
- 不可用：`deepseek-v4-pro`（网关剥离图片）、`glm-5.3*` / `qwen3.7-max`（400/503）、`gpt-5.5` 及 `gpt-5.6-*` / `gpt-6-*`（额度不足 403）、`NovaMind-1111`（503）。
- 模型配置从 `C:/Users/HP/.workbuddy/models.json` 读取，字段：`id` / `url` / `apiKey`。
- 第三版默认仍用 `qwen4-max`，通过不同提示视角（忠实还原 / 情绪强化 / 镜头语言）制造实质差异，不依赖不稳定的第三通道。

## Workflow

### 前置准备

1. 确认抽帧目录存在：`frames5/f_001.jpg` 等（5fps 抽帧，可用 `small/` 缩略图加速）。
2. 准备场景描述文件：纯文本，写清该镜头原始时间码、角色约定、目标时长。
3. 确定抽帧帧号列表：选取能覆盖该镜头起、中、末的若干帧（如 `1,6,11`）。

### 运行流水线

```bash
python scripts/judge_pipeline.py run <工作目录> <场景描述文件> <帧号列表>
# 例：python scripts/judge_pipeline.py run C:/.../work shot1_desc.txt 1,3,6,9
```

`run` = 生成三版候选 → 裁决 → 打印定稿。也可分步执行：

```bash
python scripts/judge_pipeline.py candidates <工作目录> <场景描述文件> <帧号列表>
python scripts/judge_pipeline.py judge       <工作目录> <帧号列表>
python scripts/judge_pipeline.py review      <工作目录>
```

自定义模型通道：`--models qwen4-max,qwen3.8-max,qwen4-max`。

### 产物

| 文件 | 内容 |
|---|---|
| `candidates.json` | 三版候选脚本（来源模型、写作视角、脚本正文） |
| `judge_result.json` | 判定类型、选定版本、导演理由、优化点、定稿脚本 |
| `final_script.txt` | 定稿脚本，供下一步生成直接读取 |

### 与复刻流程衔接

定稿后，把 `final_script.txt` 内容并入该剧集的总剧本（保持角色占位符 `{角色名}` 或 `@图片N` 约定），再走易创复刻 / Seedance 生成的建任务 → 提交分镜 → 生成流程。**脚本未经裁决定稿，不得进入生成。**

## 关键实现说明

- 相似度判定：字符级 Jaccard，阈值 0.82；≥0.82 视为"相同"。
- 导演裁决返回严格 JSON（`best`/`reason`/`optimization_point`/`final_script`），解析失败会直接报错，不静默降级。
- 三版候选写作视角：忠实还原（纯画面事实）/ 情绪强化（气氛与情绪）/ 镜头语言（景别机位运镜），保证候选之间可比对。
- 导演 prompt 明确要求对照抽帧画面，禁止脱离画面臆造。
