---
name: xiaojuchang-replica
description: 小剧场复刻v1.2——把源视频（短剧/小剧场）逐帧复刻成新成片，并把指定角色替换为参考图人物。完整流水线：时长基准 + 5fps抽帧 → 逐帧视觉分析(脚本分析+整体叙述) → 按时长切镜 → 三版候选脚本+导演对照抽帧裁决（动作证据带 + 优化点逐条可校验）→ 镜头语言去AI味扫描（不可拍内容/空镜凑时长/模板运镜/语义重复量化打分）→ 去AI味改写+复评 → 汇总易创剧本【等用户确认】→ 提交分镜+生成（强制改回目标时长）→ 采用保存下载拼接交付。触发词：小剧场复刻、视频复刻、复刻这个视频、换人、角色替换、一秒钟截五帧做脚本、导演裁决、AI味太重、去AI味、按原片时长复刻。
agent_created: true
version: 1.2
---

# 小剧场复刻 v1.2

把源视频里的人物换成参考图中的人物，**时长、镜头节奏、画面内容全部对齐源片**，输出新成片。

这个 Skill 是 `e-create-video-replica`（平台 API 细节）、`script-director-judge`（裁决算法）之上的一层**完整流水线编排**，把两者串成一条可复用生产线，并把用户踩过的坑写成硬规则。

**v1.2 新增 S5 / S6 两阶段**：导演裁决只能保证"事实没说错"，保证不了"话说得像人说的"。台词/脚本一有 AI 味，平台就会套模板镜头生成——这是"AI 味太重"的真正来源，光靠换模型治不了。

---

## 三条铁律（违反即返工）

### 铁律 1：时长基准 = 源视频实际时长

- **唯一基准是源片本身**：`ffprobe` 读出的 `duration`，一切镜头数、每镜时长、成片总时长都从它推导。
- **不套用历史模板**：不要因为"上次做过 30 秒版"就按 30 秒做。30 秒只是那次源片恰好 30.046 秒。
- 目标总时长 = 源片时长（误差 ≤ 0.5 秒；平台按整帧生成会有 0.1–0.7 秒溢出，属正常）。
- 每镜目标时长之和必须 **= 目标总时长**，切镜时就要凑准，不要指望后期裁。

### 铁律 2：脚本必须先经用户确认 OK，确认前绝不触发生成

- 分析/裁决/汇总剧本 → **停下来把剧本给用户看** → 用户明确说"可以/OK/生成"才继续。
- 用户要改，就改剧本再给看，循环直到 OK。**任何一步"先跑一下看看"都必须先得到同意**。
- 未经确认直接调 `generate` = 严重违规（浪费额度且结果作废）。

### 铁律 3：耗时任务不阻塞对话

- 抽帧分析、逐镜裁决、批量生成，一律 `run_in_background` 后台跑，前台汇报进度。
- 看进度用 `python scripts/rc.py status <work>`，**不要**用 sleep 轮询。

### 铁律 4：去 AI 味不过线，不许提交生成（v1.2 新增）

- `deai` 报告总分 < 80 或任一镜 < 80 → 必须 `deai --force` 改写，改完复评仍未过线就回到 S4 让导演重看该镜。
- **去 AI 味只许删与改写，不许加**：不得新增原稿没有的道具、动作、人物、颜色、天气。
- 情绪、心理、氛围评价、比喻一律不可写入分镜，情绪只能落在动作与表情上（嘴角上扬 / 视线停留方向 / 下颌微收）。
- `check` 已把"未跑 deai"和"去 AI 味未达标"列为硬失败，过不了就走不到 `generate`。

---

## 全流水线（9 阶段）

```
S1  时长基准 + 抽帧        rc.py probe / frames             → 时长、150帧/30秒
S2  逐帧视觉分析 + 叙述     rc.py analyze --full            → frame_descriptions.json、synthesis.md
S3  按时长切镜             rc.py split --total <源片秒>     → shots.json（时长必须凑准）
S4  三版候选 + 导演裁决     rc.py playbook → playbook_run    → judge/summary.json
S5  镜头语言去 AI 味扫描    rc.py deai                      → judge/deai_report.json（≥80 才放行）
S6  去 AI 味改写 + 复评     rc.py deai --force               → 覆盖 final_script.txt（备份 .pre-deai.txt）
S7  汇总易创剧本【确认关卡】 rc.py build → **给用户确认** ←── 铁律 2
S8  提交分镜 + 生成         rc.py create/poll/submit/force/generate/retry
S9  采用保存下载拼接        rc.py adopt/save/material/concat → 成片
```

各阶段命令细节见 `references/pipeline.md`；平台 API 与模型通道见 `references/api.md`；去 AI 味规则库见 `references/deai.md`。

---

## S1 时长基准与抽帧

```bash
python scripts/rc.py init   <work>                          # 建目录，jwt.txt 放 work 下
python scripts/rc.py probe  <work> <源视频>                  # 打印时长/分辨率/帧率，写 source_meta.json
python scripts/rc.py frames <work> <源视频> --fps 5          # 抽帧 + 360x640 缩略图
```

- 帧号换算：`帧号 ≈ 秒 × fps + 1`（30 秒 5fps → 150 帧，末帧 150）。
- 单帧大小 ≤ 2MiB、一次 ≤ 50 张图，超了模型会报 `image dimensions exceed max allowed size` / 数量超限。
- 缩略图必须生成：裁决每镜要喂 4–5 张，原图会超限。

## S2 逐帧视觉分析 + 整体叙述

```bash
python scripts/rc.py analyze <work> --full        # 后台跑，15帧一批
python scripts/rc.py analyze <work> --synth       # 已有逐帧结果时只补叙述
```

产物：`frame_descriptions.json`（`[{t,d}]` 逐帧描述）、`synthesis.md`（## 脚本分析 + ## 整体叙述）。

模型：`qwen4-max` 主、`qwen3.8-max` 备，**不要用** `deepseek-*`（网关剥图片）、`gpt-*`（403）、`glm-*`（503）。详见 `references/api.md`。

## S3 按时长切镜

```bash
python scripts/rc.py split <work> --total 30.046 --shots 7
```

- 依据 `synthesis.md` 里"脚本分析"的画面跳变时间点切镜，再**对齐到目标总时长**。
- 约束：每镜 4–15 秒（平台硬限制，<4 秒不落库）。
- 每镜记三样：`index` / `t_start-t_end`（原片时间码）/ `dur`（目标时长，整数秒）/ `title` / `role`（是否有被替换角色）/ `frames`（覆盖起中末的抽帧帧号）。
- 输出 `shots.json`，并在末尾打印 `总时长校验: SUM vs 源片` —— 必须相等才继续。

## S4 三版候选 + 导演裁决

```bash
python scripts/rc.py playbook <work> <参考图> --desc "<角色替换说明>"   # 生成 shotN/desc.txt + 帧号
python scripts/rc.py playbook-run <work>                              # 后台批量裁决全部镜头
```

裁决规则（用户定义，不得改）：

| 情况 | 处理 |
|---|---|
| 三版全不同 | 导演对照抽帧画面选最忠实的一版 |
| 两同一异 | **仍必须调导演**，并提示"相同两版最可能一起看错" |
| 三版全同 | 导演对照画面修订后定稿 |

- **导演是必经节点**：任何情况下都不跳过。相似度只用来生成给导演的风险提示，不作为跳过依据——两版相同最危险（同一处错误被锁死）。
- 导演终审四步固定：① 不看候选稿，自己逐帧列画面事实 → ② 用事实清单比对候选稿，标出漏写/编造 → ③ 只按"谁更接近原片"选底稿（不看文采、不看感染力）→ ④ 在底稿上修正事实错误出定稿。
- **V1.1 改造① 动作证据带**：导演除稀疏关键帧外，额外收到该镜连续帧序列（每秒 2 帧，上限 16 帧，每帧带原片秒数），须先写 `motion_track`（动作主体起始→中间→结束姿态 + 明确方向），再据此比对候选稿。专治「举起写成落下」「靠近写成分开」这类动作反转。连续帧不足 4 帧时退回关键帧模式并要求不确定处标注"不确定"。
- **V1.1 改造② 优化点逐条可校验**：导演须输出 `optimization_items` 数组，每条事实错误一个对象，含 `frame` / `fact` / `draft_error` / `fix` 四字段；`optimization_point` 是同一批优化点用分号连接的展示文本，条数必须一致。代码用二元组覆盖率校验每条 `fix` 是否真落进 `final_script`，不合格自动带问题清单退回重做，最多 3 轮，3 轮仍不合格直接中止该镜——不再出现"只改一处就交付"。
- 三版**视角统一锚定还原原片**：`还原-人物动作` / `还原-场景道具` / `还原-机位构图`，差异只来自观察维度，任何一版都不得强化情绪、改色调、加运镜设计。
- 三版来自三家不同厂商的视觉模型，禁止同一模型占两个槽位：默认 `qwen4-max` / `doubao-seed-2-0-pro` / `qwen3.8-max`，失败按降级池换，已占用的模型不复用。
- 优化点禁止写"加强情绪""优化运镜"这类创作性建议；无事实错误则 `optimization_items` 为 `[]`、`optimization_point` 为空。
- 相似度：字符级 Jaccard，阈值 0.82，**仅作提示**。
- 每镜产物：`judge/shotN/{candidates.json, judge_result.json, final_script.txt}`，汇总 `judge/summary.json`；`judge_result.json` 新增 `motion_track` / `seq_frames` / `optimization_items` / `checks`（自检轮次）字段。
- 任何单镜裁决失败都要重跑该镜，不能跳过——缺一镜后面总时长就不对。

## S5 镜头语言去 AI 味扫描（v1.2）

```bash
python scripts/rc.py deai <work>          # 只扫描，出报告，不改稿
```

产物 `judge/deai_report.json`：每镜三个分——**词面分**（可拍性 + 模板词命中）、**清度分**（这一秒里到底有没有事情发生）、**综合分**（取两者较低值）。

九个类别（详见 `references/deai.md`）：

| 类别 | 抓什么 | 为什么必须抓 |
|---|---|---|
| D1 不可拍 | 情绪、心理推测、氛围评价、比喻、叙事套话 | 模型读到"深情/仿佛/电影感"就只能套模板演一遍，这是 AI 味最直接的来源 |
| D2 过修饰 | 一个名词挂两三个形容词 | 形容词越多，模型的默认打光与构图越强 |
| D3 空镜 | 一条 ≥1 秒的时间码里没有任何动作 | AI 视频最典型的"风光片感"就是空镜凑时长 |
| D4 术语堆叠 | 一条时间码塞多个景别/运镜 | 指令互相打架，模型只能挑最俗的那个 |
| D5 模板镜头 | 缓缓推近、环绕运镜、骤然拉远、光晕闪烁 | 这些是生成模型的默认姿势，写了必中 |
| D6 语义重复 | 相邻两条相似度 ≥0.55，连续重复加罚 | 用文字凑时长，平台会照抄成静止画面 |
| D7 概念词 | 能量、气息、宿命感、空间感 | 概念词无法转成像素，模型只能自由发挥 |
| D8 句长同质 | 句长标准差 <6 字 | 等长句式 = 机器节奏 |
| D9 段落对称 | 75% 以上时间码都是"景别+主体+动作+环境"四件套 | 模板句生成模板镜头 |
| L1–L5 兜底 | 官腔、结尾升华、营销黑话、伪深度、推断句 | 借用 `qu-aiwei-zh` 的跨域思路（不复制其脚本，因为它针对中文文章而非分镜） |

**判定线：总分 ≥80 且每镜 ≥80 才算过。** 不过线时走 S6 改写：

```bash
python scripts/rc.py deai <work> --force                 # 只改不达标的镜
python scripts/rc.py deai <work> --force --only 5        # 只改第 5 镜
python scripts/rc.py deai <work> --force --below 95      # 精修：80-95 分的镜也一起打磨
python scripts/rc.py deai <work> --force --model qwen3.8-max --max-rounds 3
```

## S6 去 AI 味改写 + 复评（v1.2）

`--force` 会做四件事，改完自动复评一次：

1. 从报告里挑出 <80 分的镜，逐镜调模型按该镜的 `rewrite_directives`（机器可读的 AI 味清单）改写，每轮把残留问题塞回提示，最多 `--max-rounds` 轮；
2. 过三道闸门（见下），任何一道不过就保留原稿并打印原因；
3. 写回 `final_script.txt`，原件备份为 `final_script.pre-deai.txt`，可随时回滚；
4. 重新扫描，打印"改写前 → 改写后"分数对照。

三道闸门：

1. **时间码闸**：改写后时间码不得超出该镜时长（允许 0.35 秒余量）；
2. **造型闸**：石雕/大理石/石质/风衣/西装/卷发/络腮胡等关键造型词不得丢（丢了人就走形）；
3. **压缩闸**：改写稿不得低于原文 45% 字数（压过头就是在丢事实）。

复评仍未过线 → 不再硬改，回 S4 让导演重看该镜（说明底稿本身就写偏了）。

## S7 汇总剧本 —— 确认关卡

```bash
python scripts/rc.py build <work> <参考图> --role-name "围裙女子" --ref "摩西1"
```

- 把每镜 `final_script.txt` 拼成本剧集剧本：人物表 → 第N场（标题｜原片时间码｜推荐时长）→ 分镜正文。
- 人物表优先取 `characters.md`（手工定的造型锚点，存在就原样进剧本）；没有该文件才按正文自动归纳。
- 剧本头会打印「去 AI 味：总分 X / 100（未达标镜头：第N场）」，一眼能看到这版脚本过没过线。
- 角色统一替换为 `@图片1`，**残留占位符大括号必须为 0**，`@图片1@图片1` 要去重。
- 输出 `storyboard_final.txt`，**同时直接打印全文**。

然后停手，把剧本贴给用户，说明"共 N 镜 / 总时长 X 秒 / 对齐源片 Y 秒"，等确认。

## S8 提交分镜与生成

```bash
python scripts/rc.py create   <work> --video <原片materialId> --ref-image <图materialId> --name "<任务名>"
python scripts/rc.py poll     <work> --targets awaiting_storyboard,failed,cancelled
python scripts/rc.py submit   <work> --role-name "围裙女子"
python scripts/rc.py force    <work>        # 用裁决定稿重写分镜，时长强制改回 shots.json 的值
python scripts/rc.py generate <work>
python scripts/rc.py retry    <work> 6      # 只重生成第 6 镜
```

关键坑：

- **平台自动切分：** `storyboard` 提交后，平台会按自己的节奏重切，时长会变长（7 镜被切出 36 秒）。必须用 `force`（分镜写入接口 `PUT /shots`）按 `shots.json` 重写整张分镜表，把时长改回目标值。`force` 后重新 `poll` 一次快照再 `generate`。
- **快照覆盖：** `poll` 保存的任务快照会覆盖 `create` 存下的 taskId，所以 taskId 统一从快照 `data.taskId` 取（`rc.py` 已处理）。
- **分镜落库状态是 `awaiting_generate`**，轮询目标别写成 `awaiting_generation`。
- **单镜失败：** 用 `retry <镜号>`，不要整批重跑。
- 生成模型默认 `doubao-seedance-2-0-mini`，`--model` 可换。

## S9 采用、保存、下载、拼接

```bash
python scripts/rc.py adopt    <work>
python scripts/rc.py save     <work> --prefix "<成片名前缀>"     # 幂等，重复跑返回 updated 映射
python scripts/rc.py material <work> --out-dir segments          # 走素材库取直链下载各镜
python scripts/rc.py concat   <work> --out "<成片.mp4>"
python scripts/rc.py verify   <work> --out "<成片.mp4>"          # 对比源片：时长/分辨率/音轨
```

- **resultUrl 直链会 403**，必须 `save` 到素材库后走 `GET /material/{materialId}` 拿 repository 直链下载。
- `save` 响应的 `data.updated` 里有 `outputId → materialId`，脚本自动落盘 `matmap.json`，不要手工猜。
- 拼接：`ffmpeg -f concat -safe 0 -c:v libx264 -crf 20 -c:a aac`（同规格 720×1280/24fps/AAC）。
- 交付时用 `present_files` 展示成片 + 各镜分段，并说明每镜实际时长与源片对应时间码。

---

## 参考文档与脚本

| 文件 | 内容 |
|---|---|
| `references/pipeline.md` | 9 阶段逐命令详解、留档目录结构、故障排查表 |
| `references/deai.md` | 镜头语言去 AI 味 D1–D9 规则库、三分数算法、改写指令模板、评分案例 |
| `references/api.md` | 易创端点清单、任务状态机、模型通道实测结论、复刻剧本格式 |
| `scripts/rc.py` | 流水线主控（init/probe/frames/analyze/split/playbook/playbook-run/build/deai/create/poll/submit/force/generate/retry/adopt/save/material/concat/verify/status/check） |
| `scripts/deai.py` | 镜头脚本扫描器（S5 本体，可独立跑：`python scripts/deai.py --shots <work>/shots.json --judge <work>/judge`） |
| `scripts/judge_pipeline.py` | 三版候选 + 导演裁决（S4，由 `playbook-run` 调用，也可独立跑） |

## 故障排查速查

| 现象 | 原因 / 处理 |
|---|---|
| **成片"AI 味太重"** | 脚本里有不可拍内容（情绪/比喻/氛围）+ 空镜凑时长 + 模板运镜，平台据此套模板生成。跑 `deai --force` 改写，<80 分不许提交 |
| **deai 报 D0 无时间码** | 该镜段落没有 `0-2秒：` 形式的时间码，回 S3/S4 补；起幅可用行尾时间码 + 下一行正文 |
| **deai 改写被闸门打回** | 看打印的原因：越界 → 缩短时间码跨度；丢造型 → 补回石雕/风衣等关键词；压过狠 → 让模型保留细节 |
| 分镜不落库、planVersion=0 | 有镜头 <4 秒或 >15 秒，回 S3 调整 |
| 生成后总时长偏长 | 平台自动切分，跑 `force` 改回 |
| 下载 403 | 没走素材库直链，先 `save` 再 `material` |
| 视觉模型 400 size | 喂了原图，改用 `frames5/small/` |
| 422 缺模型 | create 必须带 textModel / transcriptModel / visionModel |
| token 401 | 网页重新登录顶掉会话，重新复制 Admin-Token 到 `jwt.txt` |
| 某镜生成失败 | `retry <镜号>` 单镜重试 |
