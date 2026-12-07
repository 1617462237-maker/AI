# 9 阶段逐命令详解

约定：`<work>` 是本剧集留档目录，`<src>` 是源视频路径，`<ref>` 是角色参考图。

## 留档目录结构

```
<work>/
  jwt.txt                  Admin-Token
  source_meta.json         源片时长/分辨率/帧率（S1 唯一基准）
  frames/                  f_001.jpg … 原图
  frames/small/            f_001.jpg … 360x640 缩略图（喂模型用这个）
  frames_meta.json
  frame_descriptions.json  [{frame, t, d}] 逐帧描述
  synthesis.md             ## 脚本分析 + ## 整体叙述
  shots.json               分镜表（时长之和必须 = 源片时长）
  characters.md            人物表锚点（可选；存在则原样进剧本，保证造型一致）
  judge/
    shotN/desc.txt         该镜的场景描述 + 抽帧路径
    shotN/candidates.json  三版候选
    shotN/judge_result.json 裁决结果
    shotN/final_script.txt 定稿脚本（S6 改写后覆盖，原件留 .pre-deai.txt）
    summary.json           全部镜头汇总
    deai_report.json       ★ 去 AI 味扫描报告（S5）
  storyboard_final.txt     ★ 给用户确认的最终剧本
  task.json                任务快照（taskId 从这里取）
  matmap.json              outputId → materialId
  segments.json            各镜分段信息
  segments/shotN.mp4       下载的分段
  concat_list.txt
```

---

## S1 时长基准 + 抽帧

```bash
python scripts/rc.py init   <work>
# 把 Admin-Token 写入 <work>/jwt.txt
python scripts/rc.py probe  <work> <src>
python scripts/rc.py frames <work> <src> --fps 5 --width 360
```

`probe` 会打印 `★ 目标总时长 = X 秒`，这就是后面所有时长的基准。**不是 30 秒，是源片实际的秒数。**

帧号换算：`帧号 ≈ 秒 × fps + 1`。

## S2 逐帧视觉分析 + 整体叙述

```bash
python scripts/rc.py analyze <work> --full     # 建议 run_in_background
python scripts/rc.py analyze <work> --synth    # 已有逐帧结果时只补叙述
```

- 15 帧一批（`--batch` 可调），每批带时间码标签。
- 逐帧格式：`帧号|主体|动作|场景道具|景别运动|画面文字`，只写事实。
- `synthesis.md` 产出两部分：`## 脚本分析`（跳变点 + 总时长统计）、`## 整体叙述`（连贯故事）。
- 这一步是 S3 切镜的唯一依据，叙述没出来不要切镜。

## S3 按时长切镜

两种方式：

```bash
# A 让脚本自己凑（等分，最后一镜补足）
python scripts/rc.py split <work> --total 30.046 --shots 7

# B 按 synthesis.md 里看到的跳变点手写 plan（推荐：忠实于原片节奏）
python scripts/rc.py split <work> --plan plan.json
```

`plan.json` 格式：

```json
[
  {"title":"小楼亮灯前的情侣对话","dur":4,"role":true,"t_start":0,"t_end":4},
  {"title":"干冰倾泻成河","dur":5,"role":true,"t_start":4,"t_end":9}
]
```

`role` 表示该镜有被替换的人物（无替换写 `false`，S4 会跳过角色替换要求）。

脚本会：
1. 自动补 `frames`（起/中/末三帧）
2. 打印每镜时间码与时长
3. 打印 `总时长校验`，不一致直接 `exit 2`
4. 检查 4–15 秒硬限制

## S4 三版候选 + 导演裁决

```bash
python scripts/rc.py playbook <work> <ref> --desc "把围裙女子换成摩西1小朋友"
python scripts/rc.py playbook-run <work>                # 全部镜头，建议后台
python scripts/rc.py playbook-run <work> --only 6        # 只补跑第 6 镜
```

裁决逻辑见 `script-director-judge` Skill，规则表：

| 情况 | 处理 |
|---|---|
| 三版全不同 | 导演对照抽帧选最忠实的一版 |
| 两同一异 | **仍必须调导演**，提示"相同两版最可能一起看错" |
| 三版全同 | 导演对照画面修订后定稿 |

- **导演必经**，任何情况都不跳过；Jaccard 只作风险提示，不作跳过依据。
- 三版视角统一为还原原片：`还原-人物动作` / `还原-场景道具` / `还原-机位构图`。
- 三版用三家不同厂商模型，禁止同一模型占两槽。
- **V1.1 动作证据带**：`build_seq_indexes()` 以关键帧为锚、每秒取 2 帧（上限 16 帧），每帧带原片秒数送入导演；导演须先写 `motion_track` 写清动作方向与起止姿态，再比对候选稿。少于 4 帧退回关键帧模式。命令可用 `--seq` 手工指定连续帧列表。
- **V1.1 优化点逐条校验**：导演输出 `optimization_items`（每项 `frame`/`fact`/`draft_error`/`fix`）+ `optimization_point`（分号连接，条数一致）；`validate_items()` 用二元组覆盖率逐条检查 `fix` 是否进了定稿，不合格带清单退回，最多 3 轮，3 轮失败即中止该镜。
- `judge` 命令支持 `--seq 帧号列表`；`run` 同样可带 `--seq`。

相似度用字符级 Jaccard，阈值 `0.82`（仅提示用）。

单镜裁决失败必须重跑该镜——缺一镜总时长就对不上。

## S5 镜头语言去 AI 味扫描（v1.2）

```bash
python scripts/rc.py deai <work>        # 只扫描出报告，不改稿
```

产物 `judge/deai_report.json`：

```json
{
  "total": 96,
  "pass_line": 80,
  "passed": true,
  "shots": [
    {"index":1,"title":"...","chars":406,"seg_count":6,
     "action_segs":6,"static_segs":0,
     "word_score":93,"clean_score":100,"score":93,"level":"🟢 人话",
     "hits":[{"code":"D4","name":"机位术语堆叠","text":"特写-大特写","hint":"...","penalty":4}],
     "structure":[],
     "rewrite_directives":["D4 机位术语堆叠：一条时间码只保留一个景别 + 一个主导运动"]}
  ]
}
```

- 每镜三个分：词面分（可拍性 + 模板词）、清度分（有没有事情发生）、综合分（取较低值）。
- 判定线 **总分 ≥80 且每镜 ≥80**；`passed` 是全剧布尔值，`shots[].score` <80 的就是要改的镜。
- 规则库、算法、实测基线见 `references/deai.md`。
- 退出码：`0` 全过，`2` 有未达标镜。

## S6 去 AI 味改写 + 复评（v1.2）

```bash
python scripts/rc.py deai <work> --force                      # 改所有 <80 分的镜
python scripts/rc.py deai <work> --force --only 5             # 只改第 5 镜
python scripts/rc.py deai <work> --force --below 95            # 精修 80-95 分的镜
python scripts/rc.py deai <work> --force --model qwen3.8-max --max-rounds 3
```

`--force` 流程：

1. 从报告取低于 `--below`（默认 80）的镜；
2. 模型池 `qwen4-max` → `doubao-seed-2-0-pro` → `qwen3.8-max`，逐镜按该镜 `rewrite_directives` 改写；
3. 过**三道闸门**（时间码不越界 / 造型词不丢 / 字数 ≥45%），不过就保留原稿并打印原因，进入下一轮（把残留问题塞回提示），最多 `--max-rounds` 轮；
4. 通过后写回 `judge/shotN/final_script.txt`，原件备份 `final_script.pre-deai.txt`；
5. 重新扫描，打印"改写前 → 改写后"分数对照。

复评仍未过线 → 回 S4 让导演重看该镜，不要反复硬改。

## S7 汇总剧本（确认关卡）

```bash
python scripts/rc.py build <work> --role-name "围裙女子" --ref "摩西1"
```

- 拼成：人物表 → 第N场（标题｜原片时间码｜推荐时长）→ 分镜正文。
- 剧本头会打印「去 AI 味：总分 X / 100（未达标镜头：第N场）」。
- 角色名替换：`--role-name` 和 `--ref` 两个名字及其变体都替换成 `@图片1`。
- 自检：残留 `{}` 为 0、无 `@图片1@图片1`、总时长与源片一致。
- 脚本会把全文直接打印出来。

**然后停手。** 把剧本贴给用户，说明"共 N 镜 / 总时长 X 秒 / 对齐源片 Y 秒 / 去 AI 味 X 分"，等明确同意。

用户要改就改 `judge/shotN/final_script.txt` 后重跑 `build`，循环到 OK。

## S8 提交分镜与生成

```bash
python scripts/rc.py check    <work>     # 生成前自检（含去 AI 味硬门槛），不通过不要往下走
python scripts/rc.py create   <work> --video <源片materialId> --ref-image <图materialId> --name "任务名"
python scripts/rc.py poll     <work> --targets awaiting_storyboard,failed,cancelled
python scripts/rc.py submit   <work>
python scripts/rc.py force    <work>     # 对抗平台自动切分，把时长改回 shots.json 的值
python scripts/rc.py poll     <work> --targets awaiting_generate,failed,cancelled
python scripts/rc.py generate <work>
python scripts/rc.py poll     <work> --targets completed,failed,cancelled --timeout 3600
python scripts/rc.py retry    <work> 6   # 某镜失败时单镜重试
```

要点：

- `submit` 与 `force` 都是 `PUT /shots` 写整张分镜表，`force` 会打印改回后的时长列表。
- `force` 之后必须重新 `poll` 一次快照再 `generate`，否则用的是旧分镜。
- 生成全程后台轮询，前台汇报每镜状态。

## S9 采用 / 保存 / 下载 / 拼接

```bash
python scripts/rc.py adopt    <work>
python scripts/rc.py save     <work> --prefix "剧名-版本"
python scripts/rc.py material <work> --out-dir segments
python scripts/rc.py concat   <work> --out "<成片.mp4>"
python scripts/rc.py verify   <work> --out "<成片.mp4>"
```

- `save` 幂等，重跑会重新给出完整 mapping 落到 `matmap.json`。
- `material` 从 `GET /material/{id}` 取 `repository` 直链下载，绕开 resultUrl 403。
- `concat` 用 `-f concat -safe 0 -c:v libx264 -crf 20 -c:a aac -movflags +faststart`。
- `verify` 对比源片时长/分辨率/音轨，超出 0.5 秒会警告。

交付：`present_files` 展示成片 + 各镜分段，附每镜实际时长与源片对应时间码。

---

## 故障排查

| 现象 | 原因 / 处理 |
|---|---|
| **成片"AI 味太重"** | 脚本有不可拍内容 + 空镜凑时长 + 模板运镜，平台据此套模板生成。跑 `deai --force`，<80 分不许提交。换模型治不了 |
| `deai` 报 D0 无时间码 | 该段没写 `0-2秒：` 形式时间码，回 S4 补；起幅可用行尾时间码 + 下一行正文 |
| `deai` 改写被闸门打回 | 看打印原因：越界→缩短跨度；丢造型→补回石雕/风衣等词；压过狠→提示保留细节 |
| `check` 报"未跑 deai" | 先跑 `rc.py deai <work>`，再跑 `--force` |
| `check` 报"去 AI 味未达标镜头" | `rc.py deai <work> --force`，复评仍不过就回 S4 重裁该镜 |
| 分镜不落库 `planVersion=0` | 有镜头 <4 或 >15 秒，回 S3 |
| 生成后总时长偏长 | 平台自动切分，跑 `force` |
| 下载 403 | 没走素材库直链，先 `save` 再 `material` |
| 视觉模型 400 size | 喂了原图，改 `frames/small/` |
| create 422 | 缺 textModel/transcriptModel/visionModel |
| token 401 | 网页重登顶掉会话，重新复制 Admin-Token |
| 某镜生成失败 | `retry <镜号>` |
| 剧本残留角色原名 | `build` 时同时传 `--role-name` 和 `--ref` |
| 裁决某镜失败 | `playbook-run --only N` 补跑 |
