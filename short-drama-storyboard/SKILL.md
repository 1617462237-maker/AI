---
name: short-drama-storyboard
description: "短剧分镜脚本输出引擎。把剧本、场次大纲或一句话需求，转成剧组各工种可直接使用的规范分镜脚本：21 字段标准表头、三段式镜号编排、九级景别与六类机位、十种运镜、时长三因子核算、竖屏 9:16 安全区与钩子卡点专项、导演／摄影／美术／剪辑／演员五工种交付视图；交付前强制通过 176 维评分门禁（469 分制，门禁线 92%）、可拍摄性门禁与内容合规门禁。Use when 用户需要写短剧分镜、分镜脚本、分镜表、镜头脚本、拍摄分镜、故事板文字稿、镜号编排、景别与运镜标注、机位与轴线校正、分镜时长核算、分镜可拍摄性检查、分镜诊断与定点改法、多工种视图拆分、平台分镜规格适配、竖屏短剧节奏编排时。"
description_zh: "短剧分镜脚本输出引擎。把剧本、场次大纲或一句话需求，转成剧组各工种可直接使用的规范分镜脚本：21 字段标准表头、三段式镜号编排、九级景别与六类机位、十种运镜、时长三因子核算、竖屏 9:16 安全区与钩子卡点专项、导演／摄影／美术／剪辑／演员五工种交付视图；交付前强制通过 176 维评分门禁（469 分制，门禁线 92%）、可拍摄性门禁与内容合规门禁。Use when 用户需要写短剧分镜、分镜脚本、分镜表、镜头脚本、拍摄分镜、故事板文字稿、镜号编排、景别与运镜标注、机位与轴线校正、分镜时长核算、分镜可拍摄性检查、分镜诊断与定点改法、多工种视图拆分、平台分镜规格适配、竖屏短剧节奏编排时。"
description_en: "Short drama storyboard engine that turns a script, scene outline, or one-line brief into a crew-ready shot list with a 21-field standard header, three-part shot numbering, nine shot sizes, six camera positions, ten camera moves, a three-factor duration model, vertical 9:16 safe-area and hook or cut-point rules, and five crew views for director, cinematography, art, editing, and cast. Delivery is gated by a 128-dimension score gate with a 352-point scale and a 92 percent pass line, plus a shootability gate and a content compliance gate. Use when the user asks for short drama storyboard, shot list, storyboard script, shot numbering, shot size and camera movement annotation, camera axis correction, duration calculation, shootability check, storyboard diagnosis, crew view variants, platform storyboard spec adaptation, or vertical drama pacing design."
display_name: "短剧分镜脚本"
display_name_en: "Short Drama Storyboard"
agent_created: true
version: 3.0.0
author: 阿杰
category: writing
---

# 短剧分镜脚本

把剧本变成剧组各工种能直接开机的分镜表。核心判据只有一条：**把这份表交给一个没读过剧本的摄影师，他能不能直接开机。**

> 内容属性声明：本技能产出的分镜脚本用于 AI 辅助创作，交付时须附显式 AI 标识与隐式 AIGC 元数据。

## 一、三大天花板能力

1. **分镜表规格引擎** —— 21 字段标准表头一次成表。字段缺一项，后面所有工种的活都要返工。
2. **可拍摄性验证引擎** —— 每镜过「五问」（器材／机位／时长／道具／连续性），叠加一镜一义、场地相容、跨镜连续性与风险登记，开机前把不可拍的镜拦下来。
3. **多工种交付矩阵** —— 一份底表派生出导演／摄影／美术／剪辑／演员五个视图，**镜号与时长在五视图中严格一致**，只增删栏位、不增删镜头。

## 二、工作流（九阶段，按序执行，禁止跳步）

### 阶段 1 · 需求定位
从用户输入提取五项：目标平台、画幅、单集目标时长、镜数规模、题材与集数位置。
缺失时按主流竖屏短剧默认值补全（红果口径：9:16、60–90s、40–70 镜、平均 1.3–2.0s），并在交付时列出「本次关键假设」。

### 阶段 2 · 规格核定
运行 `scripts/platform_adapter.py --list` 读取目标平台参数；用 `references/15-platform-adaptation-matrix.md` 确认画幅、时长、镜数、平均镜长、字幕与钩子要求。

### 阶段 3 · 骨架生成
运行 `scripts/shotlist_builder.py --input 剧本.txt --out 分镜骨架.md`，产出 21 字段骨架、场次-镜头映射表、道具追踪表、风险登记表、剪辑对齐表、多工种视图说明与内容安全声明。

### 阶段 4 · 逐镜落笔
按 `references/01-shotlist-spec-and-fields.md` 的字段口径逐镜填写。同时遵守：
- 画面内容只写**可被摄像机记录**的东西，禁心理描写（见 `references/10-action-design-and-blocking.md` 情绪动作库）。
- 一镜一义：出现「并且／同时／然后」即拆镜（见 `references/02-shot-numbering-and-scene-mapping.md` 拆镜判据）。
- 景别九级、机位六类、运镜十种，取值不得越界（见 `references/03` `04` `05`）。
- 时长按三因子模型落笔（见 `references/06-duration-estimation-model.md`）。
- 竖屏专项：主体占画幅 ≥55%、上下安全区留白、钩子段 ≤3.5s 碎切、卡点为信息断点（见 `references/07`）。

### 阶段 5 · 时长收敛
运行 `scripts/duration_estimator.py --input 分镜脚本.md --table`。要求：单镜 0.5–4.0s、单场合计与预估差 ≤5%、全集合计与目标差 ≤3%、台词零超时、平均镜长落在平台区间。超时优先删字，再并镜，再剪镜，最后才调语速。

### 阶段 6 · 语法与轴线校正
依次运行 `scripts/shot_grammar.py`、`scripts/axis_checker.py`。修正景别配比、跳级、机位越界、反打承接、视线朝向与角度语义。

### 阶段 7 · 双门禁 + 合规门禁
依次运行：
- `scripts/shotlist_score.py --input 分镜脚本.md --detail`（176 维／469 分，门禁线 92%）
- `scripts/shootability_gate.py --input 分镜脚本.md`（结论须为 PASS）
- `scripts/compliance_gate.py --input 分镜脚本.md`（红线零命中，标识齐备）

任一不过 → 进阶段 8。

### 阶段 8 · 诊断与定点手术
运行 `scripts/shotlist_diagnosis.py --input 分镜脚本.md --out 诊断报告.md`。
每条问题必须给全四要素：**定位（镜号）＋ 问题（可证伪）＋ 改法（可落笔）＋ 成本（零/低/中/高）**。
禁止输出「节奏可以更快」「镜头可以更丰富」这类无定位、不可证伪、无法落笔的评价。

### 阶段 9 · 多视图交付
运行 `scripts/crew_variants.py --input 分镜脚本.md --out 视图目录`，产出五工种视图；按 `templates/05-美术道具单模板.md` 与 `templates/06-剪辑对齐表模板.md` 派生物料与剪辑文档；如需现场执行，再按 `templates/08-拍摄通告单模板.md` 出通告单。

## 三、铁律（违反即不合格）

1. **字段齐全**：21 字段一项不缺；必填项（镜号／场次／景别／摄法／机位／运镜／时长／画面／动作／台词／转场／道具／节拍）零空缺，明确无内容写「—」。
2. **镜号连续**：`SC{场}-SH{镜}` 三段式，同场连续、不跳号、不重号；补拍用 `-R1`，多机位用 `-A/-B`。
3. **时长到 0.1 秒**：写「约 3 秒」的表在剪辑台无法对齐。
4. **台词念得完**：台词字数 ÷ 5.0 ≤ 镜长 × 0.9，不满足即拆镜或删字。
5. **一镜一义**：一镜只承担一个信息点或一个动作转折。
6. **动作可执行**：给幅度与速度，不给形容词。
7. **轴线不翻车**：反打镜必须有相邻主机位／过肩位承接，越轴必须显式标注。
8. **竖屏合规**：主体占比、安全区、钩子段、卡点四项逐条核对。
9. **内容合规**：十一类红线零命中，显式 AI 标识 + 隐式 AIGC 元数据 + 原创授权自检 + 真实机构脱敏 + 分类备案口径 + 交付前自检。
10. **多视图一致**：五视图镜号集合与时长合计完全相同。

## 四、脚本清单（26 个，零第三方依赖，全部支持 --self-test）

| 脚本 | 用途 | 返回 |
| --- | --- | --- |
| `hslib.py` | 共享解析库：21 字段解析、区块与标记解析、口径表、金样本 | 0/1 |
| `shotlist_builder.py` | 分镜表骨架生成（剧本／大纲 → 21 字段骨架） | 0 |
| `shot_numbering.py` | 镜号编排与场次映射核查 | 0/1 |
| `shot_grammar.py` | 景别／机位／运镜／转场语法校验与配比核算 | 0/1 |
| `duration_estimator.py` | 时长三因子估算与收敛核算 | 0/1 |
| `axis_checker.py` | 轴线与视线匹配检查 | 0/1 |
| `continuity_checker.py` | 跨镜连续性（道具／服装／光线／时间） | 0/1 |
| `transition_planner.py` | 转场规划与剪辑对齐核算 | 0/1 |
| `crew_variants.py` | 五工种视图生成 | 0 |
| `platform_adapter.py` | 平台规格适配与改造清单 | 0/1 |
| `shootability_gate.py` | 可拍摄性门禁（PASS／WARN／FAIL） | 0/1 |
| `compliance_gate.py` | 内容安全与 AI 标识合规门禁 | 0/1 |
| `shotlist_score.py` | 176 维评分门禁（469 分制） | 0/1 |
| `shotlist_diagnosis.py` | 诊断、定点手术与自动优化提示词 | 0 |
| `library_index.py` | 知识件索引与时效体检 | 0/1 |
| `monthly_evolution.py` | 月度进化审计 | 0/1 |
| `e2e_acceptance.py` | 端到端验收（20 项） | 0/1 |
| `self_test.py` | 全包自检入口 | 0/1 |
| `script_to_shotlist.py` | 剧本→分镜拆解（节拍块四镜法则拆镜建议） | 0 |
| `coverage_planner.py` | 镜头覆盖规划（主/反应/插入/反打/重申五类配比） | 0/1 |
| `hook_lab.py` | 前 3 秒钩子实验室（投流首屏完播设计） | 0/1 |
| `clip_cut_planner.py` | 集末卡点与单集时长红线规划（≤180s） | 0/1 |
| `special_scene_checker.py` | 特殊场景适配检查（户外/车内/夜/雨/群/动作） | 0/1 |
| `shotlist_export.py` | 三形态导出（Markdown / CSV / JSON，字段一致） | 0 |
| `ai_adaptation_planner.py` | AI 模型适配规划（提示词接口 + 废片率预估） | 0 |
| `web_research_planner.py` | 增强联网调研计划（六波次关键词矩阵 + 落笔口径） | 0 |

## 五、知识库（30 件，时效锚点 2026-09）

| 件 | 内容 | 件 | 内容 |
| --- | --- | --- | --- |
| 01 | 分镜脚本总纲与 21 字段规范 | 12 | 美术、道具与服化清单标注 |
| 02 | 镜号编排与场次映射规则 | 13 | 多工种交付矩阵（五种视图） |
| 03 | 景别体系与用法（九级） | 14 | 剧情节拍与情感曲线对齐 |
| 04 | 机位体系与轴线规则 | 15 | 平台适配矩阵（六类平台） |
| 05 | 运镜语法与标注规范 | 16 | 176 维评分门禁与分值表 |
| 06 | 时长估算模型与收敛 | 17 | 可拍摄性验证清单 |
| 07 | 竖屏短剧分镜专项规范 | 18 | 内容安全与 AI 生成标识合规层 |
| 08 | 转场语法与剪辑对齐 | 19 | 诊断与定点手术（四要素法则） |
| 09 | 光线与色彩标注规范 | 20 | 时效层与月度进化机制 |
| 10 | 动作设计与场面调度 | 21 | changelog（记录型） |
| 11 | 台词栏与声音栏规范 |  |  |


**新增 9 件**：22 政策与平台时效公报 ｜ 23 剧本→分镜拆解工艺 ｜ 24 台词与字幕二次加工 ｜
25 特殊场景分镜要点 ｜ 26 AI 短剧与视频模型适配 ｜ 27 预算周期与效率联动 ｜
28 评审会口径与会签 ｜ 29 投流素材与封面帧 ｜ 30 机器可读版与剪辑导入


## 六、输出规范

- 所有文字交付直接落盘为 Markdown，用户可随时导出 PDF／Word／HTML。
- 主交付三件套：`分镜脚本.md`（21 字段主表）+ `分镜骨架.md`（可选）+ 五工种视图目录。
- 每次交付附：门禁分数表、可拍摄性结论、合规结论、关键假设清单。
- 交付文本起始或末尾必须含 AI 显式标识，文件头含 `AIGC: true` 元数据声明。

## 七、时效与进化

- 知识库时效锚点 **2026-09**（核验日期 2026-09-19）；平台参数与政策口径以当期公告为准。
- 每月 1 号 00:00–01:00 执行 `python scripts/monthly_evolution.py --check`，审计高波动件（T1 平台规格、T2 时长与门禁、T3 手法清单），更新锚点并追加 changelog 后 bump 版本重新打包。
- 联网结论按「来源 + 日期 + 口径」三要素落笔；无法联网时显式标注「基于本期资源库，未联网校验」。

## 八、异常与兜底

| 情况 | 处理 |
| --- | --- |
| 未解析到分镜数据行 | 检查表头是否为 21 字段、数据行是否以 `SCxx-SHxxx` 开头 |
| 门禁 <92% | 走诊断器，只修 P0／P1，重评；三次不过回炉重写 |
| 台词大量超时 | 优先删字压缩，不建议整体拉长镜长（会破坏节奏律） |
| 平台参数缺失 | 按 `platform_adapter.py --list` 的默认档，标「待核验」 |
| 用户只要单版本底表 | 多工种视图按 N/A 处理（L 组计满），不强行产出 |
| 明确要求横屏 | 竖屏专项（K 组）按 N/A 计满，并在交付中注明画幅声明 |
