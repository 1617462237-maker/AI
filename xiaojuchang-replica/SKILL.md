---
name: xiaojuchang-replica
description: 小剧场复刻v2.1.0——把源视频（短剧/小剧场）逐帧复刻成新成片，并把指定角色替换为参考图人物。完整流水线：素材上传+人物替换登记（原片角色名→@图片N映射，120种写法变体全覆盖）→ 时长基准 + 5fps抽帧 → 逐帧视觉分析(脚本分析+整体叙述) → 按空间切镜（一镜一空间）→ 三版候选脚本+导演对照抽帧裁决（动作证据带 + 优化点逐条可校验）→ 镜头语言去AI味扫描（不可拍内容/空镜凑时长/模板运镜/慢速等动作/A 类动作力度）→ 去AI味改写+复评 → 汇总易创剧本【等用户确认】→ 提交分镜+生成（强制改回目标时长）→ 采用保存下载拼接（削静止帧+提速至 1.20 倍、锁 30fps）→ 成片双闸门（audit 造型/场景 + stable 帧率/冻帧/音画/切点/电平/时长）→ 海外音频链（口型对位 sync + 英语口播 dub + 英文字幕 subs 只出文件不烧画面）。含换模型成本核算 cost（火山方舟 token 牌价）。触发词：小剧场复刻、口型对不上、音画不同步、动作太假、物理引擎、真人动作、海外版英语口播、英文字幕、stable 稳定性检查、换模型多花多少、视频复刻、复刻这个视频、换人、角色替换、替换人物、换脸、一秒钟截五帧做脚本、导演裁决、AI味太重、去AI味、按原片时长复刻、衣服变了、场景跳了、动作不利索。
agent_created: true
version: 2.1.0
---

# 小剧场复刻 v2.1.0

把源视频里的人物换成参考图中的人物，**时长、镜头节奏、画面内容全部对齐源片**，输出新成片。

这个 Skill 是 `e-create-video-replica`（平台 API 细节）、`script-director-judge`（裁决算法）之上的一层**完整流水线编排**，把两者串成一条可复用生产线，并把用户踩过的坑写成硬规则。

**v1.2 新增 S5 / S6 两阶段**：导演裁决只能保证"事实没说错"，保证不了"话说得像人说的"。台词/脚本一有 AI 味，平台就会套模板镜头生成——这是"AI 味太重"的真正来源，光靠换模型治不了。

**v1.3 新增 S0 人物替换登记**：把「上传素材、参考图落库、原片角色名→@图片N 映射」从手工零散操作固化成两条命令。角色名不再要求跟原片一字不差——`粉色衣服的女孩 / 粉衣女孩 / 穿粉红衣服的女生 / 粉色衣服女子` 等 120 种写法都会在 `build` 时并成同一个 `@图片1`，而裸「女子」不会被误伤。

**v1.4 三处口径变更（都是在 work_15 上量出来的）**：① 造型改为**全取参考图**（含服装鞋袜），不再"只换脸、服装沿用原片"；② 切镜改为**一镜一空间**，空间变了必须切；③ 拼接后**削静止帧 + 可提速至 1.15 倍**（v2.0 起放宽到 1.20），并加 `audit` 成片验收闸门。另修复 deai 一个静默 bug：`ACTION_RE` 长期匹配空串，导致 D3 空镜与清度分从未真正生效。

**v1.4.1 三处修复（work_16 上量出来的）**：① `create` 不再覆盖 `ref.json`（原来只补 `referenceImageId`，会把已登记的 `characterRefMapping / look / genModel` 全冲掉，导致映射退回孤儿键 + 模型悄悄退回 mini）；② `submit` 不再硬写 `DEFAULT_GEN_MODEL`，改读工作区 `ref.json` 的 `genModel`（否则 `--model 2-5` 白设）；③ 新增 **`cost` 成本核算**，按火山方舟 token 牌价算出各模型单条花费与差额，供换模型前先算账。

**v2.0 海外线三件事（2026-12-07 用户拍板）**：① 提速上限由 1.15 放到 **1.20**，但倍率不再手拍——由「削帧后总时长 ÷ 源片时长」反算并吸附到 1.00/1.05/1.10/1.15/1.20 五档；提速后**统一输出 30fps CFR**（24×1.20=28.8 就近锁 30），把"靠丢帧加速"换成"低频补帧"，这是提了速反而更稳的原因。② 新增 **`stable` 稳定性闸门**（帧率/冻帧/音画漂移/切点抖动/电平/时长 六项）。③ 新增海外音频链 **`dub` + `subs`**：人物口播改英语、字幕只出 .srt 文件**不烧进画面**，画面内不得出现任何文字。另修完换模型的最后一环——`create --model` 原先只写 `task.json`、不写 `ref.json.genModel`，`submit` 读不到就静默退回 mini；现在模型口径统一由 `create` 落盘，`storyboard`/`submit` 全程沿用。

**v2.0.1 七处修复（work_18 首条海外片上量出来的，全是会静默坏交付的坑）**：
1. **参考图长宽比超 1:3 会被模型服务拒单**（`430×1600` 全军覆没），裁图改整格 → 见铁律 9。
2. **`_snap_speed` 浮点误差把 1.100 压成 1.05**：`27.61/25.101` 算出 `1.0999996`，原逻辑"向下取整"直接掉档，成片比目标长 1.3 秒过不了时长闸门。改为「落在档位 ±0.01 内直接归该档，其余向下取」。
3. **音画不同长触发闸门③**：CFR 取整让视频比音频长几十毫秒（实测 0.09 秒，超过 1 帧）。`concat` 音频链加 `apad` + `-shortest`，`dub` 混音链同样处理，实测压到 0.017 秒。
4. **`material` 增量下载把 `segments.json` 覆盖成单段**：重出 1 镜后再 `concat` 直接报"分段不足 2 个"。改为按下标合并、按 index 排序。
5. **`audit` 解析崩在模型返回的裸引号上**：新增 `_loads_loose`（尾逗号 / 中文引号 / 字符串内未转义英文双引号逐级修复）+ 一次收紧提示重问。
6. **`audit` 误判两类正常画面**：无人物镜头被判"人物不一致"（现按 `plan.role` 与服装描述里"无人物/手部/无服装"跳过）；剧本明写的血迹污渍被判"服装不连续"（现与 `final_script.txt` 做意图对齐，命中即降为警告）。
7. **铁律 8 分档**：`audit` 新增 `text_kind` 区分字幕/水印/界面字（失败）与道具印刷字（警告）。

**v2.0.2 音频链两处修复（用户复听"有中文声音叠在一起"）**：
1. **模型生成的分镜自带源语（中文）对白**：镜 7 音轨里是"指令确认，目标已锁定"，旧 `dub` 把它压到 -11dB 直接混入，正撞英语口播窗口 → 两种语言叠着说。新增 `dub --bed {duck,none,ambient}`：默认 `duck` 在每句口播窗口（`start-0.35 ~ end+0.15`）内把原声硬静音；`none` 整轨丢弃只留英语；`ambient` 是旧行为。
2. **底噪一改响度就跑**：固定 `+16dB` 在 duck 后实测 -12.0 LUFS，超出 -14±1。新增 `normalize_lufs()`（ebur128 实测 → 单遍增益 → 偏差 ≤0.5dB 跳过），`dub` 收尾自动补一次，`level` 复用同一函数。
   限幅会把整体响度吃掉 1~2 dB（实测加 +2.6dB 后只到 -15.5），所以归一必须**迭代**（最多 3 轮，`limit=0.70` 对应真峰约 -2 dBFS）。单遍归一必然过不了闸门⑤。
3. **`audit` 把"计划内无人物镜"判成主角断裂**：模型看到镜 4 水下、镜 5 爆炸没有人，就报"主角连续性中断"。现按 `shots.json` 的 `role=False` 对齐——问题句里点到的镜头全是无人物镜时降为警告。

**v2.1.0 音画对位 + 动作物理（用户反馈"口型对不上""人物动作太假"）**：

1. **新增 `sync` 交付闸门**：切点检测 + 抽帧视觉判定"这句台词期间画面里有没有人在说话"。跨切点（声音还在说、画面已切走）或落在没人说话的画面上，都判失败。`--fix` 把台词吸附到该画面段开头；`--allow-vo` 仅用于整条确实是旁白的片子。
2. **`deai` 新增四条动作规则**：
   - `S1 台词镜拆镜`（-8）：有台词的镜却分了 ≥2 条时间码。模型会把 4 秒切成"脸→屏幕→手指"，声音必然跨镜，口型永远对不上。
   - `P1 无重量位移`（-6）：漂浮/悬浮/滑行/匀速/整体平移——没有支撑点与摩擦的位移，看着就是"纸片人"。
   - `P2 慢动作升格`（-8）：慢动作/升格/时间凝固。真人实拍不用升格，节奏靠剪辑。
   - `P3 橡皮人关节`（-6）：腰直接扭过、头直接转到背后、关节反折。
   - `P4 动作无物理`（-6）：统计"有动作的时间码"里写了受力/重心/收势的比例，低于 40% 判失败。
3. **`build` 注入两条全局口径**：动作三拍（预备→发力→收势，含惯性跟随与次级动态）+ 说话镜单镜连续、时长 ≥ 台词 + 0.3 秒。这两条写在人物表后面，逐镜不重复写。

---

## 九条铁律（违反即返工）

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

### 铁律 5：造型以参考图为唯一来源（v1.4）

- `ref.json` 的 `look` 默认 `ref`：**发型、脸型、五官、体型、服装鞋袜全部以参考图为准**。`--look src` 才是旧的"只换脸"。
- **参考图只收用户原始图**：`ref` 命令会拒绝 `_diag/ / frames/ / segments/ / _audit/` 下的文件——那是从生成帧裁出来的东西。v1.3 就栽在这：为救镜3 换成生成帧裁剪图，原片服装被锁进参考位，全片造型都跟着原片走。
- `look=ref` 时 `norm` 会删掉正文里**这个角色**的服装描写（背景人群的服装保留），换成「按参考图造型」。文字权重高于图，留着文字图就拉不回来。
- 正文里不许再出现"不穿黑色/不穿西装"这类否定词堆叠：它会把"服装"这个概念重新拉回模型注意力里，实测四种写法都没救回镜3，最后靠"参考图自带正确服装"才过。

### 铁律 6：一镜一空间（v1.4）

- **空间变了必须切镜**，时长服从空间，不许把两个空间压进一个镜头。v1.3 的镜6 就是反例：7 秒里塞了「门外碎石 → 地下走廊 → 室内搂抱」，成片在 2.0s→3.4s 直接换了个地方。
- 每镜的目标时长只能由"这个空间里有几件事"决定，不许为了凑总时长把单镜拉长。
- 每个空间写一张**空间卡**（地面材质 / 墙面材质 / 背景元素 / 光源方向 / 时间天气），逐镜**逐字复用**，不做同义改写。跨镜一致靠复制粘贴，不靠模型理解。
- 相邻镜换空间时，两镜之间必须有同一个过渡物件（同一扇门 / 同一段台阶 / 同一道光），正文写明"承接上一镜 X"。

### 铁律 7：`stable` 不过，不许交付（v2.0）

- 成片交付前必须跑 `stable`，六项（整数帧率 / 冻帧 / 音画漂移 / 切点抖动 / 电平 / 时长）任意一项不过，返回非零退出码，**不许用"看着还行"糊过去**。
- 提速只允许 1.00/1.05/1.10/1.15/1.20 五档，超过 1.20 直接报错。倍率优先由 `--target` 反算，不手拍。
- 提速后统一 30fps CFR（24×1.20=28.8 → 就近锁 30）。**不许再把 28.8fps 压回 24fps**——那是丢帧，顿挫的真正来源。

### 铁律 8：画面零文字，字幕只出文件（v2.0）

- 海外默认语言 `en`（`ref.json.lang`，不写即 en）。口播与字幕都用英语，但**字幕绝不烧进画面**：`subs` 只吐 `.srt`。
- 分镜正文里不许写任何"字幕/文字/招牌/标题"字样，`build` 会在人物表后统一追加一条全局禁令。逐镜重复写反而会诱导模型画一条空字幕条。
- 交付时 `.srt` 与成片分开给，成片画面里出现任何文字（含模型自加的中文小字、水印、标牌）都算差错。
- **`audit` 按类型分档（v2.0.1）**：`subtitle / mark / ui` 判失败（字幕、水印台标、屏幕界面字）；`prop`（报纸、书页、包装等实物道具上的印刷字）只记**警告**不判失败——客户要的是"画面不许有字幕"，把道具字抹干净反而假。分档由审计模型的 `text_kind` 字段决定。

### 铁律 9：参考图必须落在模型吃得住的长宽比（v2.0.1）

- **参考图长宽比不得超过 1:3**（work_18 实测：`430×1600`＝1:3.72 被模型服务直接拒单，5 镜全报"模型服务不接受本次请求"，换 2.5 一模一样；改成整格 `712×1600`＝1:2.25 后同一条脚本立刻出片）。
- 症状识别：**只有带 `@图片N` 的镜失败，纯场景镜成功**，且 `shotGenerateErrors` 报"模型服务不接受本次请求"——这不是内容审核、不是模型档位、不是占位符语法问题，先量参考图长宽比。
- 从拼版素材（多格人物图）裁参考图时，**按整格裁**，别贴人像紧裁；紧裁最容易把比例搞到 1:3 以上。

### 铁律 10：台词必须落在"看得见在说话"的那一镜里（v2.1）

- **说话镜单镜连续、不切镜。** 一镜里塞 2–3 条时间码，模型就会切成"脸→屏幕→手指"几个子镜头，声音一旦跨过去，嘴和声音必然错位——这是"音画不同步"最常见的真因（work_18：人物近景只占 0.67 秒，3.4 秒台词全说在界面和手部上，观众听到的是"没人说话却有声音"）。
- 台词时长 ≤ 该镜时长 − 0.3 秒；不够就改短台词，别靠 `atempo` 硬压（>1.35 一定赶）。
- **`sync` 是交付闸门，不是可选项**：`concat` 之后先跑 `sync`，它用切点 + 抽帧视觉判定"这句台词期间画面里有没有人在说话"，跨切点或没人都判失败；整条确实要配旁白才加 `--allow-vo`。


---

## 全流水线（10 阶段）

```
S0  素材上传 + 人物替换登记  rc.py upload / ref --look ref   → source_meta.videoId、ref.json（角色→@图片1、look、genModel）
S1  时长基准 + 抽帧        rc.py probe / frames             → 时长、5fps 抽帧 + 360px 缩略图
S2  逐帧视觉分析 + 叙述     rc.py analyze --full            → frame_descriptions.json、synthesis.md
S3  按空间切镜             rc.py split --plan               → shots.json（一镜一空间 + space 字段，时长凑准）
S4  三版候选 + 导演裁决     rc.py playbook → playbook-run    → judge/summary.json
S5  镜头语言去 AI 味扫描    rc.py deai                      → judge/deai_report.json（≥80 才放行）
S6  去 AI 味改写 + 复评     rc.py deai --force               → 覆盖 final_script.txt（备份 .pre-deai.txt）
S7  汇总易创剧本【确认关卡】 rc.py build → **给用户确认** ←── 铁律 2
S8  提交分镜 + 生成         rc.py create/poll/storyboard/submit/force/generate/retry
S9  采用拼接 + 双闸门       rc.py adopt/save/material/concat → verify → audit / stable
S10 海外音频链             rc.py sync / dub / subs / level  → 对位检查 + 英语口播音轨 + 独立 .srt（画面零文字）
```

一句话记忆：**登记 → 量长 → 看帧 → 按空间切 → 裁决 → 去味 → 改味 → 确认 → 生成 → 拼装过闸门 → 配英语**。

各阶段命令细节见 `references/pipeline.md`；平台 API 与模型通道见 `references/api.md`；去 AI 味规则库见 `references/deai.md`；人物替换规则见 `references/replace.md`。

---

## 开单清单（每条新片照这个跑）

**开单前必须问清四件事**，缺一项就停：

1. 源片路径（`<src>`）。
2. 参考图路径（用户原始图，不许用生成帧裁剪）。
3. 造型口径：`look=ref`（连服装鞋袜按参考图）还是 `look=src`（只换脸、服装沿用原片）。**场景季节不对（海边穿羽绒服）要主动提醒用户换图或改 `src`。**
4. 语言：默认 `en`；多角色是否一并替换。

标准链路（`<work>` 例：`work_17`）：

```bash
R="python C:/Users/HP/.workbuddy/skills/xiaojuchang-replica/scripts/rc.py"

$R init    <work>
$R upload  <work> "<src>" --kind video
$R probe   <work> "<src>"
$R frames  <work> "<src>" --fps 5 --width 360
$R analyze <work> --full --fps 5 --batch 15          # 后台，15 帧一批
$R ref     <work> --image "<ref>" --replace "<口语角色名>" --look ref
$R split   <work> --plan <work>/plan.json            # plan 里每镜带 space
$R playbook <work> "<ref>" --desc "<一句话替换说明>"
$R playbook-run <work>                               # 后台
$R deai    <work>                                    # 扫描，≥80 才继续
$R deai    <work> --force                            # 只改 <80 的镜
$R build   <work>                                    # ← 停手，给用户确认（铁律 2）
# 用户确认后才继续：
$R create  <work> --name "<英文任务名>" --model doubao-seedance-2-0-mini   # 先 mini 定型
$R poll    <work> --interval 10 --timeout 600
$R storyboard <work>
$R poll    <work> --interval 15 --timeout 900
$R submit  <work>
$R force   <work>
$R poll    <work> --interval 15 --timeout 600
$R generate <work>
$R adopt   <work> && $R save <work> --prefix "<英文前缀>"
$R material <work> --out-dir segments
$R concat  <work> --out "<work>/cut.mp4" --target <源片秒数> --max-trim 0.12
$R verify  <work> --out "<work>/cut.mp4" --speed <实际倍率>
$R audit   <work> --video "<work>/cut.mp4" --ref-image "<ref>"
$R dub     <work> --video "<work>/cut.mp4" --out "<work>/final.mp4" --lang en
$R subs    <work> --out "<work>/subs_en.srt" --lang en
$R stable  <work> --out "<work>/final.mp4"
$R cost    <work> --runs <实际生成次数>
```

交付四件套：成片（`final.mp4`）+ 原速参考（`--speed 1.00` 再拼一版）+ `subs_en.srt` + 闸门结果（audit/stable 输出与 cost.json 金额）。

---

## S0 素材上传与人物替换登记（v1.4）

**先登记替换，再动分析。** 顺序反了会导致剧本已经写死原片角色名，最后还得重写一遍。

```bash
# 1) 源片上传 → materialId 写进 source_meta.json（create 时自动读，不必再传 --video）
python scripts/rc.py upload <work> <源视频> --kind video

# 2) 参考图上传 + 登记替换关系（一句话搞定）
#    v1.4：默认 look=ref —— 连服装鞋袜一起按参考图来；要旧的"只换脸"才加 --look src
python scripts/rc.py ref <work> --image <参考图.png> --replace "粉色衣服的女孩" --look ref

# 只想改替换名单（图已传过）：
python scripts/rc.py ref <work> --replace "粉色衣服的女孩,白衣女子" --look ref
```

`ref.json` 结构：

```json
{
  "referenceImageId": 2129793917169774592,
  "refName": "摩西1.png",
  "refPath": "C:/Users/HP/Downloads/摩西1.png",
  "characterRefMapping": {"金发小女孩": 1},
  "replace": ["金发小女孩"],
  "look": "ref"
}
```

- `characterRefMapping` 直接用于平台 `PUT /references` 与 `POST /storyboard`，键是**平台解析出来的角色名**（`create` 后读 `characters[].name`，不是用户口述那个），值是 `@图片N` 的 N。
- **`refPath` 必须指向用户原始图**。`ref` 命令会拒绝 `_diag/ frames/ segments/ _audit/` 下的路径——v1.3 曾用生成帧裁剪图顶替，结果原片服装被锁进参考位，全片造型回不去。
- 多个角色配多张参考图时：`upload --kind ref` 依次上传会按顺序编号；`ref --replace A,B` 按上传顺序对应到 1、2。**顺序错了人就会串脸**，务必核对。
- 角色名写成**用户的口语叫法**即可（「粉色衣服的女孩」），不要自己改写成「女主」——变体派生是从这个词根长出来的。

**变体覆盖**（`_name_variants`，按结构拆分 + 受限组合，约 120 种）：

| 词根维度 | 覆盖写法 |
|---|---|
| 颜色 | 粉色 / 粉 / 粉红 |
| 衣物 | 衣服 / 衣 |
| 结构助词 | 有「的」/ 无「的」 |
| 性别 | 女孩 / 女子 / 女人 / 女生 / 姑娘 |
| 动词前缀 | 有「穿」/ 无「穿」 |

裸「女子」「女孩」**不会**被替换——只有带颜色或衣物限定的整体词才会命中，避免把同片其他角色一起换掉。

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

## S3 按空间切镜

```bash
python scripts/rc.py split <work> --total 30.046 --shots 7
```

- 先按 `synthesis.md` 里"脚本分析"的画面跳变点找**空间边界**，空间变了就切；再按"这个空间里有几件事"定时长，最后**对齐到目标总时长**。
- 约束：每镜 4–15 秒（平台硬限制，<4 秒不落库）。为了空间连续而多切一镜是允许且推荐的——宁可 8 镜 28 秒，也不要 6 镜里串三个地方。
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

### 4.1 替换规则必须交给导演，否则会被"改回去"（v1.3）

实测踩坑：不告诉导演「这个角色要换人」，他会**把替换后的造型判成事实错误**，并"修正"回原片人物的长相——一镜白做。

- 候选与导演都会读到 `work/replace_brief.md`（任务根目录，由 `ref` 之后手写或从 `characters.md` 派生），其中写明：**发型/脸型/五官/肤色/体型以参考图为准，服装鞋袜以原片为准**。
- 导演提示词里第二块就是「人物替换规则（最高优先级）」：替换项不得判错、不得改回；服装、动作、位置、道具照常严格校验。
- `replace_brief.md` 末尾可写一行 `FORBID: 浅金色, 丸子头, 金发女孩`——**这是硬闸门**：定稿里出现这些词，`judge` 直接判不合格、带问题清单退回重做（默认 3 轮）。光靠提示词，导演仍会犯，必须代码兜底。

### 4.2 S4.5 定稿清洗 `norm`

```bash
python scripts/rc.py norm <work> --dry     # 先看要改什么
python scripts/rc.py norm <work>           # 落盘，原件备份 final_script.pre-norm.txt
```

三个模型经常把**制作说明写进正文**（「（替换为参考图形象：棕卷发…）」「服装沿用原片：…」），或把同一件衣服写成四五种措辞。这些都会污染生成提示词。

- 默认剥掉：`（替换为参考图…）`、`（替换后…）`、`（服装沿用原片…）`、`（镜头）`。
- `work/normalize.json` 提供 `pairs`（字面量替换）、`regex_pairs`（正则改写）、`strip`（追加要删的正则），把造型措辞收敛成唯一写法。
- 清洗后重跑 `deai`，分数应不降。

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
| **A1 慢速修饰** | 缓慢、缓缓、轻轻、微微、逐渐、一点一点 | 写了"缓"，模型就给你磨——这是"动作不利索"最直接的触发词 |
| **A2 首段等动作** | 第一条时间码 ≥1.2 秒且没人动 | 观众第一眼看到的是等，整镜节奏就塌了；动作峰值必须落在前 1/3 |
| **A3 时间预算超支** | 平均每条时间码 >2.2 秒，或整镜只有一段无时间码 | 一件事给 1.2–2.0 秒；多出来的秒数会被模型变成慢动作 |
| **A4 运镜代替动作** | 只有机位在推拉摇移，画面里没人动 | 机位动不等于有事件，这类段落一定"飘" |
| **S1 台词镜拆镜**（v2.1） | 有台词的镜分了 ≥2 条时间码 | 模型会把 4 秒切成"脸→屏幕→手指"，声音跨镜，口型永远对不上 |
| **P1 无重量位移**（v2.1） | 漂浮、悬浮、滑行、匀速、整体平移 | 没有支撑点与摩擦的位移，看着就是纸片人 |
| **P2 慢动作升格**（v2.1） | 慢动作、慢镜头、升格、子弹时间、时间凝固 | 真人实拍不升格；节奏靠剪辑，放慢等于"假" |
| **P3 橡皮人关节**（v2.1） | 腰直接扭过、头直接转到背后、关节反折 | 关节有活动范围，转身要带肩胯、上身先动 |
| **P4 动作无物理**（v2.1） | 有动作的时间码里，写了受力/重心/收势的不足 40% | 只写"抬手抬手"，模型就给你飘；三拍才落地 |

> v1.4 修了一个静默 bug：`ACTION_RE` 原先用 `"|".join(ACTION_VERBS)` 构造，而该常量本身已是 `"a|b|c"` 字符串，join 会按单字符拆开产生大量空分支，**永远匹配空串** → D3 空镜与清度分自 v1.2 起从未真正生效（所以历史报告里清度分恒为 100）。现已改为直接编译原字符串。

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
python scripts/rc.py create     <work> --video <原片materialId> --name "<任务名>"
python scripts/rc.py poll       <work> --interval 10 --timeout 600          # 等 awaiting_storyboard
python scripts/rc.py storyboard <work>                                     # 平台立项，出第 1 版方案
python scripts/rc.py poll       <work> --interval 15 --timeout 900          # 等 awaiting_generate
python scripts/rc.py submit     <work>                                     # 用定稿正文覆盖平台改写 + 送参考图
python scripts/rc.py force      <work>        # 时长强制改回 shots.json 的值
python scripts/rc.py generate   <work>
python scripts/rc.py retry      <work> 6      # 只重生成第 6 镜
```

关键坑：

- **顺序不能反：`create` → `poll` → `storyboard` → `poll` → `submit`/`force` → `generate`。** `planVersion=0` 时直接 `PUT /shots` 不生效（返回 200 但分镜表仍是空），必须先 `storyboard` 让平台立项出第 1 版方案，再用 `submit` 覆盖。
- **平台会把正文改写成自己的一版**：`storyboard` 后平台重写每镜提示词，内部还带「镜头1｜2秒」这种与 `durationSec` 冲突的标签。必须再跑一次 `submit` 把 `judge/shotN/final_script.txt` 原样写回去。
- **平台自动切分：** `storyboard` 提交后，平台会按自己的节奏重切，时长会变长（7 镜被切出 36 秒）。必须用 `force`（分镜写入接口 `PUT /shots`）按 `shots.json` 重写整张分镜表，把时长改回目标值。`force` 后重新 `poll` 一次快照再 `generate`。
- **映射键必须是平台自己的角色名（v1.3）**：`create` 后先读快照 `videoReplica.characters[].name`，拿到形如 `{金发小女孩}` 的名字，`ref.json` 的 `characterRefMapping` 键要写**去掉大括号的那个名字**。写我们自己起的「粉色衣服的女孩」这种名字，平台匹配不到，参考图等于没传。
- **正文要出现 `@图片1`（v1.3）**：映射只声明「谁对应哪张图」，真正让模型用参考图的是正文里的 `@图片1`。定稿里该角色第一次出现的位置必须带 `@图片1`，服装仍用文字写死（参考图的衣服往往和原片不同，不写就会被换掉）。
- **快照覆盖：** `poll` 保存的任务快照会覆盖 `create` 存下的 taskId，所以 taskId 统一从快照 `data.taskId` 取（`rc.py` 已处理）。
- **分镜落库状态是 `awaiting_generate`**，轮询目标别写成 `awaiting_generation`。
- **单镜失败：** 用 `retry <镜号>`，不要整批重跑。
- 生成模型在 `create --model` 指定，会写进 `ref.json.genModel`，`storyboard`/`submit` 全程沿用；不传则沿已登记值，再回落 `doubao-seedance-2-0-mini`。要换 2.5 就重跑 `create --model doubao-seedance-2-5`（含重试镜时同口径）。

## S9 采用、保存、下载、拼接

```bash
python scripts/rc.py adopt    <work>
python scripts/rc.py save     <work> --prefix "<成片名前缀>"     # 幂等，重复跑返回 updated 映射
python scripts/rc.py material <work> --out-dir segments          # 走素材库取直链下载各镜
python scripts/rc.py concat   <work> --out "<成片.mp4>" --target <源片秒数>   # 反算倍率，上限 1.20
python scripts/rc.py concat   <work> --out "<成片.mp4>" --speed 1.20 --max-trim 0.12  # 指定倍率，只轻削静止帧
python scripts/rc.py verify   <work> --out "<成片.mp4>" --speed 1.20   # 折算回原速比时长 + 分辨率/音轨
python scripts/rc.py audit    <work> --ref-image "<用户原始参考图>"   # 造型/场景闸门（v1.4）
python scripts/rc.py stable   <work> --out "<成片.mp4>"               # 技术稳定性六项闸门（v2.0）
python scripts/rc.py level    <work> --video "<成片.mp4>"             # 电平兜底，测出来再补增益
```

- **resultUrl 直链会 403**，必须 `save` 到素材库后走 `GET /material/{materialId}` 拿 repository 直链下载。
- `save` 响应的 `data.updated` 里有 `outputId → materialId`，脚本自动落盘 `matmap.json`，不要手工猜。
- 拼接：`ffmpeg -f concat -safe 0 -c:v libx264 -crf 20 -c:a aac`（同规格 720×1280/24fps/AAC）。
- **削静止帧**：`concat` 默认先按场景差分削掉每段首尾最多 **0.40 秒**（阈值 0.010）的静止帧——AI 生成片常在动作前留 0.2–0.5 秒微动。`--max-trim 0.12` 只轻削（保节奏用这个），`--no-trim` 完全不削。
- **倍率反算**：给了 `--target <源片秒数>` 就用「削减后总时长 ÷ 目标」算，再向下吸附到五档；打印 `拼接总时长 ÷ 目标 = 需要 X 倍` 与 `倍率吸附到刻度 Y`。倍率算出来 <1.00 会报错——说明分镜总量不够，回 S3 加镜。
- **提速（v2.0）**：只允许 1.00/1.05/1.10/1.15/1.20 五档，超过 1.20 直接报错。优先用 `--target <源片秒数>` 让脚本反算（`削减后总时长 ÷ 源片时长` 再向下吸附），不要手拍——手拍出来的倍率跟时长对不上。提速后统一 `fps=30` CFR + `-r 30 -fps_mode cfr`，源帧按比例落到时间轴上，不做丢帧重采样。提速后必须跑 `verify --speed` 与 `stable`。
- **音效口径（用户定）**：只允许环境声与拟音——脚步、开锁、火焰、门轴、撞击、人物说话；**禁止任何 BGM / 配乐 / 旋律**。加音效后要复听，确认没有人声被替换、没有音乐床。
- **电平必须归一（v1.4.1）**：生成片的环境声普遍只有 -26 LUFS 左右，比源片（约 -12 LUFS）低十几 dB，直接交付会被听成"没声音"。交付前统一 `volume=16dB,alimiter=level=disabled:limit=0.7:attack=3:release=80`，把整片拉到约 **-14 LUFS / 真峰 -2 dBFS**；视频轨 `-c:v copy` 不重编码。别用 `loudnorm` 单遍（动态模式会自己把响度拉回 -18 左右，白做）。
- **验收闸门**：`audit` 逐镜取mid帧，判定①这一镜的人是否与上一镜同一角色、②相邻镜是否同一地点、③服装是否就是参考图那套。任何一项 false 都返回退出码 2，列镜号，重生成该镜。
- **稳定性闸门（v2.0）**：`stable` 六项写死判据——① 帧率是整数且等于 24×倍率就近锁 30（1.20 → 30fps，出现 28.8 判失败）；② 无 ≥0.4 秒冻帧；③ 音频流与视频流时长差 ≤1 帧（0.033 秒）；④ 每个拼接点前后 0.4 秒场景差分突变 ≤1 次；⑤ 整片 -14 LUFS ±1、真峰 ≤-1.0 dBFS；⑥ 时长与目标差 ≤0.5 秒。任一项不过返回非零，列具体时间点。
- 交付时用 `present_files` 展示成片 + 各镜分段，并说明每镜实际时长与源片对应时间码。

---

## S10 海外音频链：英语口播 + 英文字幕（不烧画面）

用户口径（2026-12-07）：**口播说英语、字幕也是英语，但字幕只给 .srt 文件，画面里一个字的字幕都不许出现。** 成片画面必须干净——不能有烧入字幕、不能有招牌/水印/任何文字。

```bash
python scripts/rc.py concat <work> --out "<work>/cut.mp4" --speed 1.20 --max-trim 0.12
python scripts/rc.py sync   <work> --video "<work>/cut.mp4"                            # 口型对位（跨切点/没人说话判失败）
python scripts/rc.py dub    <work> --video "<work>/cut.mp4" --out "<work>/final.mp4"   # 英语口播压混
python scripts/rc.py subs   <work> --out "<work>/subs_en.srt"                          # 只出文件
python scripts/rc.py stable <work> --out "<work>/final.mp4"                            # 六项闸门
```

`dialogue.json` 是唯一台词源，时间码**一律写成片时间轴**（源片时间码 ÷ 倍率）：

```json
[{"start": 2.5, "end": 4.2, "role": "woman", "text": "Stay behind me."}]
```

- `role` 决定声线：`girl`/`boy` → en-US-AnaNeural，`woman` → AriaNeural，`man` → GuyNeural，`narrator` → GuyNeural。
- 想多语言就在对象里加键（`{"text": "中文", "en": "English"}`），`dub --lang en` / `subs --lang en` 取对应字段，不写 `--lang` 取 `ref.json` 的 `lang`，默认 `en`。
- TTS 超出槽位会自动 `atempo` 加速（上限 1.35），打印每条的 TTS 时长与倍速，超太多说明台词要重写短一点。
- **原声处理（v2.0.2，必须看）**：模型生成的分镜自带一条音轨，里面常是**中文对白**（实测镜 7 有"指令确认，目标已锁定"）。旧版把它压到 -11dB 直接混进来，会跟英语口播叠成"两种语言一起说话"。现在 `dub --bed` 三档：
  - `duck`（默认）：保留环境声/拟音，但在每句口播窗口（`start-0.35 ~ end+0.15`）把原声**硬静音**，口播处只剩英语。
  - `none`：原声整轨丢弃，只留英语口播。原声里人声多、duck 后仍有残留时用这个。
  - `ambient`：旧行为，仅当确认原声零人声时用。
- 混音后按**实测响度**补一次归一（`normalize_lufs`，偏差 ≤0.5dB 跳过），所以底噪一改也不用再手调固定增益；**不加任何 BGM**。
- 交付前对成片音轨做一次 ASR 抽检，确认没有源语残留（只应听到英语口播）。
- 字幕断行：每行 ≤42 字符、最多 2 行，超了均分两行，宁短不断句。

**画面零文字**：`build` 生成剧本时在人物表后追加一行全局禁令，逐镜正文不重复写（写了反而会让模型去"画空字幕条"）。

---

## 成本核算口径（v1.4.1，用户要求"统一换了模型多花多少"）

**平台侧查不到账**：`/system/aiModel/list`、`/system/package/list` 均 403，没有任何计费接口。所有金额一律按火山方舟官方牌价折算，属估算，汇报时必须写明。

计费公式（官方文档 82379/1544106）：

```
token 用量 = (输入视频时长 + 输出视频时长) × 宽 × 高 × 帧率 ÷ 1024
费用 = token 用量 ÷ 1e6 × 单价(元/M token)
```

复刻链路每镜都带一段原片片段，走**"输入含视频"**档。720×1280@24fps 每 1 秒视频 = 21600 token，即 0.0216 M token。

| 模型 | 720p 含视频（元/M token） | 单镜 4 秒（元） | 7 镜一条（元） |
|---|---|---|---|
| doubao-seedance-2-0-mini | 14 | 2.42 | 16.93 |
| doubao-seedance-2-0-fast | 22 | 3.80 | 26.61 |
| doubao-seedance-2-0 | 28 | 4.84 | 33.87 |
| doubao-seedance-2-5-flash | 28 | 4.84 | 33.87 |
| doubao-seedance-2-5 | 42 | 7.26 | 50.80 |

**结论：2.5 是 mini 的整 3.00 倍**（42 ÷ 14；输入视频让 token 翻倍、单价降 40%，正好抵消）。换个说法：720P 竖屏带原片输入，mini ≈ 0.60 元/输出秒，2.5 ≈ 1.81 元/输出秒。

```bash
python scripts/rc.py cost <work> --runs <实际生成次数>        # 默认对比 mini，落盘 cost.json
python scripts/rc.py cost <work> --model doubao-seedance-2-5 --compare doubao-seedance-2-0-mini
```

- 重试要计入账：7 镜跑 10 次就是 ×10/7，别只用镜数乘。
- 想压成本：mini 出草稿定型 → 只对不过闸门的镜用 2.5 重出（2.5 重出 1 镜 = 7.26 元，比整条换 2.5 便宜）。

---

## 参考文档与脚本

| 文件 | 内容 |
|---|---|
| `references/pipeline.md` | 10 阶段逐命令详解、留档目录结构、故障排查表 |
| `references/deai.md` | 镜头语言去 AI 味 D1–D9 规则库、三分数算法、改写指令模板、评分案例 |
| `references/api.md` | 易创端点清单、任务状态机、模型通道实测结论、复刻剧本格式 |
| `scripts/rc.py` | 流水线主控（init/upload/ref/probe/frames/analyze/split/playbook/playbook-run/deai/norm/build/create/poll/storyboard/submit/force/generate/retry/adopt/save/material/concat/stable/subs/sync/dub/level/audit/cost/verify/status/check） |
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
| **成片衣服跟参考图不一样** | 查 `ref.json.refPath` 是不是用户原图（v1.3 事故：指向了 `_diag/ref_child.jpg`）；再看正文有没有残留服装文字，`norm` 会删，没删干净说明句子结构不在识别范围内 |
| **场景串场 / 换个地方拍** | 单镜里塞了多个空间。回 S3 按空间重切，补空间卡，换空间处加过渡物件；改完用 `audit` 卡 |
| **动作不利索、像慢放** | 先看 deai 的 A 类命中（慢速词/首段等动作/运镜填时），再调 `concat --speed`（≤1.20）；模型档位仍为 mini 的话动作惯性偏弱 |
| `audit` 报场景不连贯 | 按列出的镜号重写该镜的空间描述并单镜重生成，不要整片重跑 |
| **`stable` 报帧率非整数** | 输出没锁 30fps。检查 `concat` 是否走了提速分支（`speed>1` 才锁 `OUT_FPS=30`），不要手工 `-r 28.8` |
| **`stable` 报冻帧** | 该镜生成片头尾有静态微动。用 `--max-trim 0.12` 轻削，或单镜重生成；情绪镜最容易冻 |
| **`stable` 报切点抖动** | 提速把切点多余额帧暴露出来。削静止帧阈值从 0.010 调到 0.012，或缩短该镜 0.2 秒 |
| **`stable` 报电平不达标** | 跑 `level --video x.mp4 --target -14`；不要用 `loudnorm` 单遍（动态模式会拉回 -18） |
| **`concat` 报倍率 <1.00** | 分镜总时长不够。回 S3 加镜或把单镜时长拉到 4 秒，不要硬压倍率 |
| **`dub` 报缺少 dialogue.json** | 先按成片时间轴写台词稿（源片时间码 ÷ 倍率），格式 `[{start,end,role,text}]` |
| **`dub` 打印 TTS 超槽位** | 该句台词太长，被 atempo 压到 1.35 上限。把句子改短，别让加速超过 1.35 |
| **成片里出现字幕/文字** | 画面必须零文字。查 `build` 后剧本有没有残留"字幕/字牌"字样，重生成该镜；`subs` 只出文件，不许加 `subtitles` 滤镜 |
