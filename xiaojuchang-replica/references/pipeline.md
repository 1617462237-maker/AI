# 10 阶段逐命令详解（v2.0）

约定：`<work>` 是本剧集留档目录，`<src>` 是源视频路径，`<ref>` 是角色参考图。

## 留档目录结构

```
<work>/
  jwt.txt                  Admin-Token
  source_meta.json         源片时长/分辨率/帧率/materialId（S1 唯一基准）
  ref.json                 参考图 id、characterRefMapping、look、lang、genModel
  frames/                  f_001.jpg … 原图
  frames/small/            f_001.jpg … 360x640 缩略图（喂模型用这个）
  frames_meta.json
  frame_descriptions.json  [{frame, t, d}] 逐帧描述
  synthesis.md             ## 脚本分析 + ## 整体叙述
  plan.json                分镜计划（含 space 字段）
  shots.json               分镜表（时长之和必须 = 源片时长）
  characters.md            人物表锚点（可选；存在则原样进剧本）
  judge/
    shotN/desc.txt         该镜场景描述 + 抽帧路径
    shotN/candidates.json  三版候选
    shotN/judge_result.json 裁决结果
    shotN/final_script.txt 定稿脚本（S6 改写后覆盖，原件留 .pre-deai.txt）
    summary.json           全部镜头汇总
    deai_report.json       去 AI 味扫描报告（S5）
  storyboard_final.txt     给用户确认的最终剧本
  dialogue.json            英语台词稿（S10 唯一台词源）
  task.json                任务快照（taskId 从这里取）
  matmap.json              outputId → materialId
  segments.json            各镜分段信息
  segments/shotN.mp4       下载的分段
  concat_list.txt
  cut.mp4                  拼接成片（未配音）
  final.mp4                最终成片（配音 + 电平 + 闸门通过）
  subs_en.srt              英文字幕（只出文件，不烧画面）
  audit.json               造型/场景闸门结果
  cost.json                成本核算
```

---

## S0 素材上传与人物替换登记

**先登记替换，再动分析。** 顺序反了会导致剧本已经写死原片角色名。

```bash
python scripts/rc.py init   <work>
python scripts/rc.py upload <work> "<src>" --kind video
python scripts/rc.py ref    <work> --image "<ref>" --replace "<口语角色名>" --look ref \
                            --model doubao-seedance-2-0-mini
```

- `look=ref`（默认）：连服装鞋袜一起按参考图；`--look src` 是旧的"只换脸、服装沿用原片"。
- `refPath` 必须是用户原始图；`ref` 会拒绝 `_diag/ frames/ segments/ _audit/` 下的路径。
- **参考图长宽比必须 ≤1:3（v2.0.1 硬约束）**：`430×1600`（1:3.72）会被模型服务直接拒单，症状是"只有带 `@图片N` 的镜失败、报模型服务不接受本次请求"，换 2.5 也一样。从多格拼版里裁人物时**按整格裁**（同片实测整格 `712×1600`＝1:2.25 即正常出片），别贴人像紧裁。上传前先 `ffprobe -show_entries stream=width,height` 量一眼。
- 多角色按 `--replace A,B` 的上传顺序对应 `@图片1`、`@图片2`，顺序错会串脸。
- `--model` 写进 `ref.json.genModel`，`submit` 会沿用它。先用 mini，闸门不过的镜再换 2.5。

## S1 时长基准 + 抽帧

```bash
python scripts/rc.py probe  <work> "<src>"
python scripts/rc.py frames <work> "<src>" --fps 5 --width 360
```

`probe` 打印 `★ 目标总时长 = X 秒`，这就是后面所有时长的基准。**不是 30 秒，是源片实际秒数。**

帧号换算：`帧号 ≈ 秒 × fps + 1`。单帧 ≤2MiB、一次 ≤50 张图；裁决必须用 `frames/small/`。

## S2 逐帧视觉分析 + 整体叙述

```bash
python scripts/rc.py analyze <work> --full --fps 5 --batch 15   # 后台跑
python scripts/rc.py analyze <work> --synth                     # 只补叙述
```

- 15 帧一批，每批带时间码标签；逐帧只写事实（主体/动作/场景道具/景别运动/画面文字）。
- `synthesis.md` 产出 `## 脚本分析`（跳变点 + 总时长统计）与 `## 整体叙述`（连贯故事）。
- 这是 S3 切镜的唯一依据，叙述没出来不要切镜。

## S3 按空间切镜（一镜一空间）

```bash
python scripts/rc.py split <work> --plan <work>/plan.json
# 兜底：等分（最后补足）
python scripts/rc.py split <work> --total 29.07 --shots 9
```

`plan.json` 格式：

```json
[
  {"index":1,"title":"甲板上抱紧","dur":4,"role":true,"space":"海边甲板","t_start":0,"t_end":4},
  {"index":2,"title":"船舱门口","dur":4,"role":true,"space":"船舱门口","t_start":4,"t_end":8}
]
```

- **先找空间边界**（室外/室内、地面材质、背后元素变化），空间变了就切；再按"这个空间里有几件事"定时长，最后对齐总时长。
- 每镜 4–15 秒（平台硬限制，<4 秒不落库）。为空间连续多切一镜是允许且推荐的。
- `space` 字段是 `audit` 判断"计划内换景"还是"串场"的依据，必须写。
- 输出 `shots.json` 并打印 `总时长校验`，不一致直接 `exit 2`。

## S4 三版候选 + 导演裁决

```bash
python scripts/rc.py playbook     <work> "<ref>" --desc "把XX换成YY"
python scripts/rc.py playbook-run <work>            # 后台
python scripts/rc.py playbook-run <work> --only 6   # 补跑第 6 镜
```

| 情况 | 处理 |
|---|---|
| 三版全不同 | 导演对照抽帧选最忠实的一版 |
| 两同一异 | **仍必须调导演**，提示"相同两版最可能一起看错" |
| 三版全同 | 导演对照画面修订后定稿 |

- **导演必经**，Jaccard（阈值 0.82）只作风险提示。
- 三版视角：`还原-人物动作` / `还原-场景道具` / `还原-机位构图`；三家不同厂商，禁止同模型占两槽。
- 动作证据带：关键帧锚点 + 每秒 2 帧（上限 16），导演先写 `motion_track` 再比对候选稿。
- `optimization_items` 逐条校验（`frame/fact/draft_error/fix`），最多 3 轮，失败中止该镜。

## S5 镜头语言去 AI 味扫描

```bash
python scripts/rc.py deai <work>
```

产物 `judge/deai_report.json`，每镜三个分：词面分、清度分、综合分（取较低值）。

- 判定线：总分 ≥80 且每镜 ≥80；`passed` 是全剧布尔值。
- 退出码：`0` 全过，`2` 有未达标镜。
- 规则库与算法见 `references/deai.md`。

## S6 去 AI 味改写 + 复评

```bash
python scripts/rc.py deai <work> --force
python scripts/rc.py deai <work> --force --only 5
python scripts/rc.py deai <work> --force --below 95
```

流程：取低于阈值（默认 80）的镜 → 按 `rewrite_directives` 改写 → 过三道闸门（时间码不越界 / 造型词不丢 / 字数 ≥45%）→ 写回 `final_script.txt`（备份 `.pre-deai.txt`）→ 重扫并打印前后分数对照。

复评仍不过线 → 回 S4 让导演重看该镜，不要反复硬改。

## S7 汇总剧本（确认关卡）

```bash
python scripts/rc.py build <work> --role-name "<角色名>" --ref "<参考名>"
```

- 拼成：人物表 → 第N场（标题｜原片时间码｜推荐时长）→ 分镜正文。
- 剧本头打印「去 AI 味：总分 X / 100」。
- 自检：残留 `{}` 为 0、无 `@图片1@图片1`、总时长与源片一致。
- `look=ref` 时自动在人物表后追加「造型以参考图为准」与「画面零文字」两条全局禁令。
- **v2.2 台词入镜**：`dialogue.json` 每条台词要带 `shot`，且台词原文必须已写进该镜 `judge/shotN/final_script.txt`。`build` 会在该镜末尾追加「【本镜对白｜原生发声】」，并自检"缺 shot / 该镜没有台词原文 / 词数超镜长"。缺台词原文时模型会自己编一句中文（work_18 实测"目标锁定，准备执行。"）。

**然后停手。** 把剧本给用户，说明"共 N 镜 / 总时长 X 秒 / 对齐源片 Y 秒 / 去 AI 味 X 分"，等明确同意。

## S8 提交分镜与生成

```bash
python scripts/rc.py check    <work>     # 生成前自检（含去 AI 味硬门槛）
python scripts/rc.py create   <work> --name "<英文任务名>"
python scripts/rc.py poll     <work> --interval 10 --timeout 600
python scripts/rc.py storyboard <work>   # 平台立项，出第 1 版方案
python scripts/rc.py poll     <work> --interval 15 --timeout 900
python scripts/rc.py submit   <work>     # 用定稿覆盖平台改写 + 送参考图
python scripts/rc.py force    <work>     # 时长强制改回 shots.json
python scripts/rc.py poll     <work> --interval 15 --timeout 600
python scripts/rc.py generate <work>
python scripts/rc.py retry    <work> 6   # 单镜重试
```

要点：

- 顺序不能反：`create → poll → storyboard → poll → submit/force → generate`。`planVersion=0` 时直接 `PUT /shots` 不生效。
- 平台会把正文改写成自己的一版，必须 `submit` 写回 `final_script.txt`。
- `submit` 会把台词注入行一起写进平台分镜。提交后拉一次快照核对：该镜 `script` 里应含「【本镜对白」与台词原文；不含就说明 `dialogue.json` 的 `shot` 没对上。
- 平台会按自己节奏重切（7 镜被切出 36 秒），必须 `force` 改回。
- `characterRefMapping` 键 = 平台 `characters[].name` 去掉大括号的原文。
- 正文首次出现该角色处必须带 `@图片1`，否则参考图不生效。
- `force` 后重新 `poll` 一次快照再 `generate`。

## S9 采用 / 保存 / 下载 / 拼接 / 双闸门

```bash
python scripts/rc.py adopt    <work>
python scripts/rc.py save     <work> --prefix "<英文前缀>"
python scripts/rc.py material <work> --out-dir segments
python scripts/rc.py concat   <work> --out "<work>/cut.mp4" --target <源片秒数> --max-trim 0.12
python scripts/rc.py verify   <work> --out "<work>/cut.mp4" --speed 1.20
python scripts/rc.py audit    <work> --video "<work>/cut.mp4" --ref-image "<ref>"
python scripts/rc.py stable   <work> --out "<work>/cut.mp4"
```

- `save` 幂等，`matmap.json` 落 `outputId → materialId`；下载必须走 `GET /material/{id}` 的 `repository` 直链，绕开 resultUrl 403。
- **倍率**：`--target` 反算 `削减后总时长 ÷ 目标` 并向下吸附到 1.00/1.05/1.10/1.15/1.20，上限 1.20 写死。
- **帧率**：提速后统一 30fps CFR。源 24fps × 1.20 = 28.8，就近锁 30；**不把 28.8 压回 24**（那是丢帧，顿挫来源）。
- **削静止帧**：默认每段首尾最多 0.40 秒（阈值 0.010）；`--max-trim 0.12` 轻削保节奏；`--no-trim` 关闭。
- `verify --speed`：把提速版折算回原速再比时长，否则 1.20x 必然报超出 0.5 秒。
- **`audit`**：逐镜 mid 帧判定 ①同一角色 ②同一地点 ③服装是参考图那套。`shots.json` 里 `space` 不同的相邻镜视为计划内换景，不计失败。
  - v2.0.1 三条免误判：无人物镜（`plan.role=false` 或服装描述含"无人物/手部/无服装"）不判人物一致性；剧本明写的血迹/污渍类元素与 `final_script.txt` 做意图对齐，命中降为警告；文字按 `text_kind` 分档——`subtitle/mark/ui` 失败，`prop`（报纸书页包装）只警告。
  - v2.2.1 读数分档：文字再按 `text_readable` 判一次——`ui` 且读不出具体字形（模糊刻度、短竖条、点阵、光斑）记警告；能读出字/词/数字才判失败。字幕与水印不豁免。验收表新增"画面文字"列，直接显示 `类型/可读|不可读`。
  - 模型返回的 JSON 常带裸引号/尾逗号，`_loads_loose` 逐级修复，修不好会收紧提示重问一次。
- **`stable`** 六项：整数帧率 / 无 ≥0.4 秒冻帧 / 音画差 ≤1 帧 / 切点突变 ≤1 次 / -14 LUFS±1 且真峰 ≤-1.0 / 时长差 ≤0.5 秒。
- **电平**：生成片环境声常只有 -26 LUFS，源片约 -12。`level` 统一拉到 -14 LUFS；别用 `loudnorm` 单遍。

## S10 海外音频链：原生英语发声 + 英文字幕（不烧画面）

用户口径：**口播说英语、字幕也是英语，但字幕只给 .srt，画面里一个字都不许出现。**

v2.2 起口播走**原生音画同出**：台词在 S7 写进分镜，模型生成视频时同步用英语说，口型与语音同源。后期 TTS 只在抽检判定失败时兜底。

```bash
python scripts/rc.py sync   <work> --video "<work>/cut.mp4"                          # 画面里有人说话吗（视觉）
python scripts/rc.py voice  <work> --video "<work>/cut.mp4" --write                   # 说的是不是这句英语（ASR，可选）
python scripts/rc.py dub    <work> --video "<work>/cut.mp4" --out "<work>/final.mp4"  # 默认 native 直通
python scripts/rc.py subs   <work> --out "<work>/subs_en.srt" --lang en
python scripts/rc.py stable <work> --out "<work>/final.mp4"
```

**`dialogue.json` 必须带 `shot`**，时间码写成成片时间轴（源片时间码 ÷ 倍率）：

```json
[{"shot": 7, "start": 21.8, "end": 24.95, "role": "woman", "text": "Target down. Now it's my turn."}]
```

- `shot` 指向哪一镜说这句。`build` 与 `submit` 会在该镜末尾自动追加"【本镜对白｜原生发声】"（用英语逐字说出这句、口型同步、不切镜、画面不出字幕），不用手写。
- `check` 拦三种错：缺 `shot`、该镜 `final_script.txt` 里没有台词原文、词数超过镜长（英语 2.8 词/秒）。
- 说话镜只写一条时间码；台词跨到第二段，模型就会切子镜，口型必错。

**`voice`（可选闸门）**：本地 ASR 抽检原生音轨，判定语言与台词内容。本机 faster-whisper 在 Python 3.13 下会段错误，跑不了时跳过并提示人工听，**不会误杀**。`--write` 把实测发声时间写回 `dialogue.json`，字幕按真实语音走。

**`dub --mode`**：

| 模式 | 行为 | 何时用 |
|---|---|---|
| `native`（默认） | 原生音轨直通，只做 -14 LUFS 归一 | 正常路径，口型与语音同源 |
| `auto` | `voice.json` 判定失败才回落 TTS | 不确定模型有没有按台词说 |
| `tts` | 强制 TTS 重配 | 模型怎么都不肯说英语时兜底，口型会对不上 |

- 只有 TTS 兜底才需要 `--bed`：`duck`（默认，口播窗口 `start-0.35 ~ end+0.15` 内硬静音原声）/ `none`（丢弃原声）/ `ambient`（原样压低，仅原声零人声时用）。
- 声线：`girl`/`boy` → en-US-AnaNeural，`woman` → AriaNeural，`man`/`narrator` → GuyNeural。
- 多语言：对象里加键（`{"text":"中文","en":"English"}`），`--lang en` 取对应字段。
- 混音后按实测响度补 `normalize_lufs`（偏差 ≤0.5dB 跳过），**不加任何 BGM**。
- 字幕断行：每行 ≤42 字符、最多 2 行，超了均分，宁短不断句。
- `dub` 只重做音轨（`-c:v copy`），画面不重编码、不叠加任何文字。

**`sync` 与 `voice` 分工**：`sync` 看画面有没有人张嘴（视觉），`voice` 听音轨说得对不对（听觉）；两个都过才算音画同步。

---

## 故障排查

| 现象 | 原因 / 处理 |
|---|---|
| **成片"AI 味太重"** | 脚本有不可拍内容 + 空镜凑时长 + 模板运镜。跑 `deai --force`，<80 分不许提交。换模型治不了 |
| `deai` 报 D0 无时间码 | 该段没写 `0-2秒：` 形式时间码，回 S4 补 |
| `deai` 改写被闸门打回 | 越界→缩短跨度；丢造型→补回关键词；压过狠→提示保留细节 |
| `check` 报"未跑 deai" | 先 `deai <work>` 再 `--force` |
| `check` 报"去 AI 味未达标镜头" | `deai --force`，复评仍不过就回 S4 重裁 |
| 分镜不落库 `planVersion=0` | 有镜头 <4 或 >15 秒，回 S3 |
| 生成后总时长偏长 | 平台自动切分，跑 `force` |
| 下载 403 | 先 `save` 再 `material`，别用 resultUrl |
| 视觉模型 400 size | 喂了原图，改 `frames/small/` |
| create 422 | 缺 textModel/transcriptModel/visionModel |
| token 401 | 网页重登顶掉会话，重抄 Admin-Token |
| 某镜生成失败 | `retry <镜号>` |
| 剧本残留角色原名 | `build` 时同时传 `--role-name` 和 `--ref` |
| 裁决某镜失败 | `playbook-run --only N` 补跑 |
| **成片衣服跟参考图不一样** | 查 `ref.json.refPath` 是否用户原图；再查正文有无残留服装文字（`norm` 漏删） |
| **场景串场** | 单镜塞了多个空间。回 S3 按空间重切，补空间卡与过渡物件，用 `audit` 卡 |
| **模型说了中文/自造对白** | `dialogue.json` 缺 `shot`，或台词原文没写进该镜 `final_script.txt`。补上后 `build`/`submit` 会注入「本镜对白｜原生发声」，重出该镜；别用 TTS 去盖，口型对不上 |
| **口型对不上声音** | 先确认走的是原生音轨（`dub --mode native`）。若之前用 TTS 配过，画面里根本没有说这句的嘴型，只能按台词入镜重出；`sync` 可定位是哪一句 |
| **界面/全息屏出现小字** | 屏内别写"显示图表/数据/刻度"，改成"只发均匀蓝光的磨砂光板，板面无图像无字符"；或把屏内内容挪到前一镜 |
| **`voice` 跳过不判** | 本机 ASR 后端不可用（faster-whisper 在 Python 3.13 下段错误、torch 缺 DLL）。人工听一遍即可，`dub` 默认仍保留原生音轨 |
| **动作不利索、像慢放** | 先看 A 类命中（慢速词/首段等动作/运镜填时），再调 `--speed`（≤1.20） |
| **`stable` 帧率非整数** | 检查是否走提速分支（只 `speed>1` 才锁 30fps） |
| **`stable` 冻帧** | 用 `--max-trim 0.12`，或单镜重生成 |
| **`stable` 切点抖动** | 阈值 0.010 → 0.012，或该镜缩 0.2 秒 |
| **`stable` 电平不达标** | `level --video x.mp4 --target -14` |
| **`concat` 倍率 <1.00** | 分镜总量不够，回 S3 加镜 |
| **`dub` 缺 dialogue.json** | 先写台词稿（成片时间轴） |
| **TTS 超槽位** | 台词改短，别让 atempo 超 1.35 |
| **成片出现字幕/文字** | 画面必须零文字。查剧本残留字样并重生成该镜；`subs` 只出文件，不加 `subtitles` 滤镜 |
