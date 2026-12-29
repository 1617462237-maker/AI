---
name: 端原生skill
description: 端原生（单版本、无国内/国外之分）高光片段批量剪辑——从「易创剪辑-syy版v1」派生。覆盖：定位素材→团队任务(新建/认领)→片头0.3+片尾T−0.5裁剪→剪辑(40条/60~150秒/1.15倍)→入库→自动建剧目录→单目录推送→核对。触发词「端原生/端原生原片/端原生skill/整批剪端原生」。核心：**只出一版**，命名一律 `AI剪-<外文剧名>-SYY-<日期>-<序号>`，**不用中文剧名、不出现国内/国外**；目录 `/海外漫剧/端原生原片/<供应商>/<日期>AI/<外文剧名>/`，每剧一个目录、不建子目录；禁 post_adint_rename，put_material 改素材库名安全。
agent_created: true
version: 1.0
---

# 端原生skill（端原生单版本剪辑）

平台 `https://ec.adsl.cn/`，MCP 端点 `https://ec.adsl.cn/prod-api/mcp`（`Authorization: Bearer <JWT>`）。

从 `易创剪辑-syy版v1` 派生，**只跑端原生一种交付**：一个成片版本，没有国内/国外两套，没有区域改名回滚。

## 一、铁律

1. **只出一版**：不剪"国内+国外"两套，不复制两份，不碰 `-国内-` / `-国外-` 字样。素材库命名、文件名、任务名、核对全部单版本。
2. **不用中文剧名**：任务名、素材名、文件名、目录名一律用**外文剧名原文**（英文/西语/泰语原名，含 `&`、`$`、`:`、弯引号、弯撇号都保留）。中文剧名只在前端页面上看，不写进任何交付名。
3. **绝不调用 `post_adint_rename`**：推送后改名会把网盘视频改坏（打不开）。端原生单版本本来也不需要改名。
4. **`put_material` 改素材库名是安全的**：`outputs_save` 会把空格转下划线（平台行为，源头挡不住），入库后逐条改回空格版。
5. **建目录只认用户当次给的根**：不猜路径、不自动补上层、不建子目录、不覆盖不删。原先就存在的目录跳过。
6. **只动本批的剧**：素材库、网盘里别人的文件、别的剧、别的日期一概不碰。

## 二、命名（端原生定版）

| 对象 | 格式 | 例 |
|---|---|---|
| 任务名 `taskName` | `AI剪-<外文剧名>-SYY-<日期6位>` | `AI剪-Stop Pretending-SYY-261222` |
| 素材库名 / 网盘文件名 | `AI剪-<外文剧名>-SYY-<日期6位>-<序号>` | `AI剪-Stop Pretending-SYY-261222-1` |
| 网盘剧目录 | `<外文剧名>`（原文，不加前缀） | `Stop Pretending` |

- 分隔只用 `-`；只允许空格、不允许下划线和其他符号；撇号去掉，中英边界补空格。
- 剧名过长：**任务名 ≤100 字符**，超了按空格截断；文件名/目录名不受限（实测 78 字符目录可建）。
- `SYY` 是剪辑人固定缩写（苏月圆），不要写别人。
- 日期用**入库/推送当天**的 6 位日期，不用素材批次日期。

```python
def clean_name(s):
    import re
    s = s.replace("'", "").replace("\u2019", "")
    s = re.sub(r"[^\u4e00-\u9fff\u0e00-\u0e7fA-Za-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u00ff0-9 ]+", " ", s)
    s = re.sub(r"([A-Za-z0-9\u00c0-\u00ff])([\u4e00-\u9fff\u0e00-\u0e7f])", r"\1 \2", s)
    s = re.sub(r"([\u4e00-\u9fff\u0e00-\u0e7f])([A-Za-z0-9\u00c0-\u00ff])", r"\1 \2", s)
    return re.sub(r" +", " ", s).strip()
```

- **泰文必须保留**（2026-12-29 修）：正则原样只留中文+拉丁，泰剧名会被吃光 →
  `AI剪--SYY-261229`。已加 `\u0e00-\u0e7f`。改任何语言的保留范围前先拿泰剧名测一遍。

## 三、定位素材（**可剪判定以飞书「易创素材库目录」为准**，2026-12-24 用户定）

1. **先查飞书「每日端原生剧目」**（wiki《漫剧分销每日剧目》，base `AEyqbPw70aJgyEsTpk4cKRjYnqI` / table `tblBgTEzArMeAFQY`）：
   - 用户给的剧名对「原剧名」（外文）或「中文剧名」列匹配，取唯一一行；0 行或多行先问用户，不猜。
   - **「易创素材库目录」非空 = 易创已有素材 → 可以剪；为空 = 没传素材 → 跳过并报出**（不再靠关键词瞎搜、不重投）。
   - 「易创素材库目录」的值同时是素材线索（例 `网眼/261223/Back to 1998： Chef God Returns-回到厨神归来/国外`）：拿其中的剧名段（原样，保留全角冒号）去 `material/list?name=` 拉该剧全部集；拉不到再回退 `get_material_drama_options` + 关键词。
2. MCP 的 `get_material_list` 按 dramaId 筛选失效，走 REST：
   `GET /prod-api/material/list?dramas=<urlencode(json数组)>&pageNum=1&pageSize=200`，读 `data.rows`。`vendor` 用剧名清单值（如「网眼」），传空查不到。
3. 按 `episode` 排序，取前 15 集（不足 15 集就全取并在报告写明，如 15 集剧=全集）。`materialId` 是雪花字符串，禁 `Number()`。
   - **搜不到时的降级顺序（2026-12-25 实测）**：中文剧名 → 素材路径剧名段 → 原剧名 → **长剧名冒号前那一段**（如 `Wheelchair Don： Blade Bride` 搜 `Wheelchair Don` 命中 15 集；直接搜中文名会返回 0）。全角冒号/半角冒号都要试。
4. 语种：飞书「原语言」有值就用；空则按剧名/素材名判断，拿不准先问用户。
5. **查朝向（2026-12-28 新增，建任务前必做）**：`python scripts/check_aspect.py --tasks tasks_xxx.json --sample 3`
   - 平台模板全是竖屏（portrait）。原片若是**横屏**（width > height，如 720x404），前端点「开始剪辑」会弹
     **「模板与原片朝向不一致」**并**阻断提交**（点「确定」只关弹窗，状态永远停在 `awaiting_review`）。
   - 横屏剧**单独处理**：默认标记 `hold` 跳过（不建任务、不裁剪、不收尾），在报告里点名，等用户给横屏模板
     或明确「用竖屏硬上」；**不要自己换模板**。
   - `check_aspect.py --mark-hold` 可直接把任务表里的横屏剧标 `hold=true`。

## 四、团队任务（只选一次，定死不换）

| 情形 | 动作 |
|---|---|
| 无主（ownerId=null）+ `awaiting_review` + markers>0 | 认领：`put_task_team_task_id_owner {task_id, ownerId:<自己userId>}`（不带 ownerId 会被当释放） |
| 别人已认领 | 不抢；复制 `post_task_task_id_copy`；复制不可用就新建 |
| 没有任务 / 任务 markers 为空（标记损坏） | 新建 `post_tool_highlight_fragment` |

- **一旦选定就不换**：不许中途发现有"更现成"的无主任务就取消改认领；只有 `failed` 且 retry 无效才重建。
- 新建任务 analyze 长时间卡 90~98% 属正常（25~45 分钟出 markers），**别重建**。
- 改名只允许 `put_tool_highlight_fragment_task_id_title {taskName}`（参数是 `taskName`，不是 `title`），改任务名不改视频。
- 复制后不要重新分析；副本继承标记。要减集数：素材全传，用 `trim_markers(..., max_ep=N)` 在标记层删多余集，不新建任务。

## 五、裁剪 + 剪辑（**必须走网页前端「批量裁剪」**，后端改 markers 不算裁剪）

> 2026-12-22 用户定：裁剪**必须像人工一样在前端点「批量裁剪」**。实测（2026-12-22 对比任务 2133397056230281216）：前端裁剪落库后的形态是每集追加 2 条 `clips`：`{videoIndex, start:0.0, end:0.3, source:"manual", reason:null}` 与 `{videoIndex, start:dur-tail, end:dur, source:"manual"}`（15 集 → clips 30 条），`markers` 原样不动（落在裁剪区里的也不删）。
> 后端直接挪 markers 时间的旧做法结果 `clips=0`，平台判定裁剪没应用到 → **禁止**。

顺序：**分析 100% 且 markers 出来** → 测片尾 → 浏览器开任务页点「批量裁剪」→ 再点「开始剪辑」。

0. **建任务时把剪辑参数一次带齐**（前端点「开始剪辑」用的是任务自身存的参数，默认值 120/360/0 是错的）：
   `durationMin 60`、`durationMax 150`、`startRepeatLimit 2`、`outputCount 40`（**条数/时长以 `scripts/config.json` 为准，改数只改这个文件**；**40 是上限，平台筛完不足 40 就按实际条数交付，不算失败**；**时长 60~150 秒固定，不许为凑条数下调下限**——有多少素材就出多少，2026-12-28 用户定）、`playSpeed 1.15`、`durationFilterManual / startRepeatFilterManual / outputCountFilterManual` 全 true、`templateId` + `texts`（按语种）、`clipModeId 2113150205380800512`。
1. **测片尾**：`python scripts/static_tail.py <第一集.mp4> 20` → 尾部静帧 T；裁剪值 = **T − 0.5**（T ≤ 0.5 不裁）。
   例：T=1.0 → 0.5；T=1.4 → 0.9；T=0.6 → 0.1。
2. **浏览器操作**（browser-agent 常驻服务，`browser_agent.py serve --port 8753 --browser chromium`）：
   - `launch` → `add_cookies` 注入 `{name:"Admin-Token", value:<JWT>, domain:"ec.adsl.cn", path:"/"}`（前端登录态在 cookie，不是 localStorage）
   - `goto https://ec.adsl.cn/tool/highlight-fragment?taskId=<taskId>`
   - `snapshot` 找「批量裁剪」→ click → 弹窗填 片头裁剪(秒)=0.3、片尾裁剪(秒)=T−0.5、选集数（默认全选）→ 点「确认裁剪」→ 等 toast「已按集删除片头/片尾」
   - 立刻点「开始剪辑」（未剪辑任务）或「重新剪辑 → 新增一版」（已出片任务）——前端这一步才会把 markers+clips PUT 落库并提交 clip；**只点确认裁剪不落库**
3. **落库验证**（必做）：`get_task_task_id` 看 `clips` 是否有 `source="manual"` 的区间（片头 0→0.3、片尾 dur−tail→dur）。条数 = 集数 ×（tail>0 ? 2 : 1）——**tail=0（片尾静帧≤0.5不裁）时只有片头，15 集=15 条，不是 30 条**，别误判成失败；仍是 0 = 没落库，回去重点「开始剪辑」。
4. 之后只轮询：`status=success && outputs.length>0`；**绝不重复提交**（重复提交会把任务打回 awaiting_review）。
   - **更狠的坑（2026-12-28 实测）**：反复点「开始剪辑」会真的**多次提交**，平台就出多份同名输出，
     入库/推送后目录里出现 `-39 (2)`、`-40 (2)` 这类副本，且 `nums_ok=false`（extra>0）。
   - 提交**只点一次**；点完若还停在 `awaiting_review`，先看平台是不是弹了「朝向不一致」这类确认框，
     处理弹窗后**再点一次**即可，不要连点。
5. 提交 clip 的其他固定值（体现在任务参数上）：`clipModeId 2113150205380800512`、`templateId/texts` 按语种、`outputCount 40`、`durationMin 60`、`durationMax 150`、`startRepeatLimit 2`、`playSpeed 1.15`、三个 `FilterManual` 全 true。
6. 「重投」= 新建任务当新剧重跑；「重新剪辑」= 同一任务再出一版（V2），只取 `version==2` 的输出入库。
7. **条数不足的交付口径（2026-12-28 用户定：时长定死，有多少素材出多少）**：
   - `durationMin 60 / durationMax 150 / outputCount 40 / startRepeatLimit 2 / playSpeed 1.15` **一律不动**。
   - 平台筛出 17 条就交 17 条，**不许**为了凑 40 条去下调时长下限、放宽重复度或改筛选开关。
   - 不补剪、不重跑；报告里写明「N 条（素材可筛条数上限，非故障）」，飞书照常填「是否完成剪辑=是」。

## 六、入库（素材库）

```
post_tool_highlight_fragment_task_id_outputs_save {
  task_id, outputIds,
  namePrefix: "AI剪-<外文剧名>-SYY-<日期>"
}
```

- 平台自动加 `-1、-2…`，并把空格转下划线；返回 `saved[]` / `updated[]` 带 `materialId`。
- **必须一次性把全部 outputIds 提交完（现行 40 个一次，不许分批）**（2026-12-22 实测）：`outputs_save` 的编号**每次调用都从 -1 重新开始**，分两批提交会得到两套从 1 开始的编号（当时 80 条时是两套 1~40），网盘出现 `-1 (2)` 这种重复名、缺后半段。
- 已分批出错：对同一任务再调一次 `outputs_save`、把**全部** outputIds 按顺序一次传进去（已保存的会走 `updated[]` 改名，不新建），编号即恢复 1..N；之后再把下划线改空格。
- **逐条 `put_material {materialId, version, name:<空格版>}`** 把下划线改回空格。`version` 用 `get_material_material_id` 回显值。这一步必做，否则网盘名带下划线。
- 入库后必须核对：编号 1..N 连续、无重复、无 `(2)`、无下划线。

## 七、建立文件（建剧目录，2026-12-24 用户定：开工前先建）

**日期判定（硬规则）**：日期目录 = `<YYMMDD>AI`，取**执行当天**（北京时间）现场用 `date +%y%m%d` 算，**每次现场算、不写死、不沿用上一批**；用户当次明确指定时以用户为准；跨零点以建目录/推送执行那一刻为准。例：2026-12-24 → `261224AI`。
根 = `/海外漫剧/端原生原片/<供应商>/<当天的YYMMDD>AI/`（供应商默认 网眼）。

1. **先查再建**：列根下现有目录，只建缺的剧目录，已有的跳过；**不覆盖、不删除、不改名、不建子目录**（`--subs ""`）。
2. 日期层 `<YYMMDD>AI` 不存在时一并建（父层 `/海外漫剧/端原生原片/网眼/` 必须已存在，更上层不自动建）。
3. **脚本**：`python ~/.workbuddy/skills/端原生skill/scripts/build_dirs.py --vendor 网眼 --names names.json [--date 261224] [--dry-run]`
   （内部调 ejcop mkdir/mkdramas：先 dry-run，再正式建，最后核对）。
4. **报告格式（照用户示例）**：
   `/海外漫剧/端原生原片/网眼/261224AI：13 个外文原片目录全部补建完成，13/13 全部成功，不含子目录，缺失 0、多余 0`（另写「原有 M 个目录未动」；若本次无需新建则报「目录已齐，无需新建」）。
5. 前置：浏览器 agent 8753 在跑 + adinte（adinte.ejcop.com）登录态有效；**无头模式登录态留不住** → 未登录就 `launch headless:false profile adinte` 打开可见窗口让用户手动登录一次，之后立即建；不代填账号密码。易投登录不可用时可降级为推送 `targetDir + subDir` 兜底（免登录，但目录要到推送那刻才出现，需在报告注明）。
6. `names.json` = 本批外文剧名数组；目录名用纯外文原名（冒号、问号、`&`、`—`、弯引号原样保留）。

## 七之二、回填飞书「每日端原生剧目」（必做，与推送同一批）

素材入库/建好剧目录后，必须把该剧在易投的实际目录回填到飞书表格，交付才算闭环。

- 表格：飞书 wiki《漫剧分销每日剧目》→ 子表「每日端原生剧目」（bitable，`base_token AEyqbPw70aJgyEsTpk4cKRjYnqI`，`table_id tblBgTEzArMeAFQY`）
- 列含义（2026-12-24 用户定）：**「原剧名」= 外文剧名**、**「中文剧名」= 中文名**，两列都是用户发来的剧的对照；**「易创素材库目录」有值 = 易创有素材可剪**（见三章）。
- 三列必填（2026-12-22 用户定）：
  - **「易投素材库目录」**（文本）← 全路径 `/海外漫剧/端原生原片/<供应商>/<日期>AI/<外文剧名>`
  - **「剪辑人员」**（多选）← 选 `月圆`
  - **「是否完成剪辑」**（单选）← 选 `是`
- **第四列「语言」：重剪特殊任务必填（2026-12-28 用户定）**
  - 适用：`备注=重新剪辑` 的新行（原始行不动）；表里是**单选**，写值直接传字符串（传数组会被拒）。
  - 取值顺序：**复制同剧原始行的「语言」** → 取不到再按语种代码映射（`en 英语 / es 西语 / pt 葡语 / th 泰语 / id 印尼语 / ja 日语`）。
  - 实现在 `feishu_fill.language_of()`；`fill(..., language=...)` 会一并写入。
  - 已漏填的历史重剪行（12-26 那 4 部）也已补：西语/英语按原行复制。
- **重剪行常是截短剧名**（例 `My Husband Divorced Me 99`、`Christmas Gift: The Blackwood Family's Little`）：
  `find_record` 必须「精确匹配 + 双向包含匹配」取并集，再按 `备注` 过滤；只用精确匹配会命中原始行、recut 行永远找不到（2026-12-28 修）。
- 剧名段必须是**易投里真实存在的目录名**，不要自己改写。
- 匹配记录用「原剧名」或「中文剧名」二选一命中唯一行；0 行或多行先问用户，不新写记录；**不改「易创素材库目录」列**。
- 命令：`node <...>/@larksuite/cli/scripts/run.js base +record-batch-update --base-token ... --table-id ... --json '<payload>' --as user --format json`（含 `&` 的剧名别走 `cmd /c lark-cli`，会被截断）；`剪辑人员` 多选传数组、`是否完成剪辑` 单选传字符串/数组，写完回读核对三列。
- 其他列（上传时间/类型/实际发布时间等）不擅自填。

## 八、推送（单一目录，无区域）

```
post_adint_push {
  materialIds: [每 20 个一批],
  targetDir: "/海外漫剧/端原生原片/<供应商>/<日期>AI/<外文剧名>/",
  appendPusherSuffix: false
}
```

- `targetDir` 必须已存在（见七）；末尾带 `/`。
- 返回 `taskId`，**异步**：必须 `get_task_task_id` 轮询到 `success` 才算推完；批间 sleep 15 秒。
- 同一部剧的批次可以串行，不同剧可并发（建议 4~6 线程）；每批都落台账 `push_ledger.jsonl`。
- 推送前先查目标目录已有什么：若已有同前缀文件，先确认是否会同名覆盖，别造成两套重复。

## 九、核对

- 素材库：本批条数、编号连续、无下划线、名字是 `AI剪-…-SYY-<日期>-N` 空格版。
- 网盘目录：只筛 `AI剪-` 且含 `-SYY-<日期>-` 的文件计数，条数 = 该剧输出数；**编号必须 1..N 连续、无 ` (2)` 重复名**；**别人的文件不计入、不动**。
- 目录：每剧一个目录、无子目录、没有「国内」「国外」目录、多余目录 0。
- **推送前先过核对**：素材库编号 1..N 连续、目标目录无同名前缀旧文件或 ` (2)`，任一项不过就**不推**，先报给用户。
- 任何一项不符先在报告里写清楚，再问用户怎么处理，不自作主张删改。

## 十、汇报（每完成一步都报）

```
**当前进度汇报（YYYY-MM-DD HH:MM）**

一、已入库（共 X 部 Y 条）
 1. <剧名> N 条
二、已建目录（路径 / 建成数 61、缺失 0、多余 0、子目录 0）
三、飞书回填（剧名 → 易投素材库目录，回读结果）
四、已推送（目录 / 条数 / 是否需要等）
五、卡在哪（分析卡点、未登录、缺目录、素材未上架）
六、待你定（没有就写"无"）
```

- 文字列表，不用表格、不写 md 清单文件。
- 数字必须给总账（总条数、成功/失败数）。


## 十之二、剪辑过程每小时汇报（2026-12-25 用户定）

- **只要还有剧没剪完，每 60 分钟必须汇报一次进度**（在本对话里，不新开会话、不弹窗）。
- 汇报固定四行：`批次 / 总数 / 已裁剪 / 已出片或完成 / 卡在哪`，并给下一小时预计。
- 收尾完成即停止汇报，直接给总账；中途不刷屏（一小时一条）。
- 实现：`hourly_progress.py` 每小时落快照 `progress_hourly.jsonl`；会话重开时先读最后一条快照补报。

## 十一、坑速查

| 现象 | 处理 |
|---|---|
| analyze 卡 90~98% | 正常，等（25~45 分钟）；`status=failed` 才 retry/重建 |
| 整批 `failed`、报「转写失败：模型服务鉴权失败…API Key」 | **平台侧故障**（ASR 鉴权掉了），不是任务参数问题：直接 `post_task_task_id_retry` 全部重提，50 秒内会转 `running`；重提后立即复跑驱动 |
| 任务 `awaiting_review` 但 `markers=[]` | 标记损坏，弃用重建，别硬提交 clip |
| 提交 clip 报"集群渲染服务不可用" | 平台临时故障，**重新提交一次**，通常 2 分钟出片 |
| 提交后状态退回 awaiting_review | 重复提交打断渲染；一次后只轮询 |
| 任务名超 100 字符被拒 | 按空格截断，并 `put_..._title` 同步改短 |
| `用户token已失效` | JWT 7 天过期，让用户重新登录给新 Bearer（写 `ec_probe/token.txt` + `~/.workbuddy/mcp.json`） |
| 素材搜不到 / total 0 | vendor 必须用剧名清单值；keyword 去掉全角符号；pageSize ≤100；确实没上架就记 skipped |
| 目录不存在直接推 | push 会被拒或落错；先按七建目录 |
| 推送后视频打不开 | 检查有没有误调 `post_adint_rename`；禁用 |
| 并行收尾抛 `int() argument must be ... NoneType` | `outputs` 里有 `materialId=None` 的空壳，`ec_api.outputs_of` 必须过滤 |
| 并行时报任务表 JSON 写坏 | 状态修改必须走 `update_task()`（锁内改+原子替换），禁止各线程直接 `json.dump` |
| 复制任务输出过百 | 三个 `FilterManual:true` + `outputCount:40` |
| clips 只有 15 条（15 集） | 片尾静帧≤0.5 不裁，只有片头 manual 区间，属正常 |
| 大批量分析很慢 | 平台 analyze 并发有限（实测约 7 个并行，其余 `pending`），会分波：逐部等、别重建 |
| push success 但目录查不到文件 | 写入有延迟，隔 1~2 分钟再查 `get_adint_entries`，别重复推 |
| 飞书记录更新失败（stdout 空） | 剧名含 `&` 时不能走 `cmd /c lark-cli.cmd`（cmd 会截断）；改用 `node <...>/@larksuite/cli/scripts/run.js base ... --json '<payload>'` 内联 JSON |
| 驱动后台跑到一半进程消失 | 先 `python scripts/pipeline.py --phase status` 全量扫描，再只补缺的那一步；**别整批重跑**（重跑会重推、重编号）。状态一律落在任务表里 |
| 目录查询返回的是字符串不是 JSON | `get_adint_entries` 在**目录不存在**时返回 `"Error executing tool ..."`，必须当空列表处理（`ec_api.list_dir` 已兜住），否则驱动直接抛 `'str' object has no attribute 'get'` |
| 点「开始剪辑」弹「模板与原片朝向不一致」，状态永远 `awaiting_review` | 原片是**横屏**（720x404 之类），竖屏模板被平台拦。**不是 bug**，点确定只关弹窗不会提交。跑 `scripts/check_aspect.py` 查朝向，横屏剧标 `hold` 单独处理，等用户给横屏模板 |
| 目录里出现 `-39 (2)`、`-40 (2)` 副本 | 反复点「开始剪辑」造成**多次提交**，平台出多份同名输出。核对 `finish.extra>0` 时**先报告再问用户**，不自动删 |
| 已裁剪（clips 落库）但任务仍 `awaiting_review`、outputs 空 | 「批量裁剪」落库了但 clip 没提交。回任务页点一次「开始剪辑」；若弹朝向提示先按上一条处理。**别重复裁剪** |
| 条数比 40 少 | 正常：60 秒下限 + 素材长度筛出来的。**时长参数定死不许调**，有多少出多少（见五章第 7 条） |
| 条数只有 6、20 条这种异常少，但任务 `success` + outputs 明明 40 条 | **提前收尾**：任务还在 `running` 时 outputs 是陆续追加的，早收尾只入库了当时那几条。修法：`finish` 清空后重跑收尾（`outputs_save` 全传 40 个会把缺的补建，`push_missing` 按号补推）。`pipeline.phase_finish` 已加 `status=="success"` 硬门槛（2026-12-29） |
| 收工核对还在手搓一次性命令 | 用 `scripts/verify_batch.py --tasks ... --root ... --date ...`，不合格退 1；批循环用 `scripts/run_batch.py`，别再复制 `watch_x.py` |
| 泰语剧任务名变成 `AI剪--SYY-261229`、素材名没剧名 | `clean_name` 不认泰文（`\u0e00-\u0e7f`），已修。已入库的：改任务名（`put_..._title`）→ `save_outputs` 用新前缀全传改名 → 重新推 |
| 素材入库 40 条、`push_missing` 也跑了，但目录里 0 个文件（`folder=0`） | **目录名建不出来**：剧名含 `...`（连续点）或 `!` 之类字符，`subDir` 建目录失败。修法：`dirName` 清成安全名（连续点→空格、去 `!`），`save_outputs` 新前缀改名后重推。**别反复推原目录名** |
| 后台守候进程中途消失 | 驱动被杀/会话切换。重跑 `pipeline.py --phase status` 扫全量，再按缺的那一步补跑；**别整批重跑**（会重推重编号）。收尾幂等：按编号补推 |
| 片尾值算错（各剧 tail 都一样/像别的剧的） | 测片尾的缓存文件**必须带 materialId**（`src/m<materialId>.mp4`）。用 `p01.mp4` 这种序号名会串剧——序号在不同批次里指向不同素材 |
| 重剪行飞书填不上/筛不到 | 重剪行是**截短剧名**，`find_record` 要精确+包含取并集再按备注过滤（2026-12-28 已修）。另外重剪任务必须补「语言」列，值复制同剧原始行 |
| 成片里出现 ` (2)` 重复副本 | 根因是 `outputs_save` 会返回**无编号的裸名素材**，多轮入库后推送撞名。**不要信接口返回的名字**，用 `ec_api.force_names` 按 planIndex 强制命名 `<taskName>-N`；推送前按编号比对、只补缺号 |
| 跨零点后批次目录/命名被改 | 批次日期**开工时定死**写进任务表（`batchDate`），严禁在运行时 `time.strftime("%y%m%d")` 取当天；只有「飞书新扫出来的批次」才用新日期 |
| 分析把渲染饿死（都 `pending / 0%`） | 平台 analyze 并发约 7，几十部同时分析时渲染排不上。**裁剪阶段和收尾阶段分开跑**：先集中裁剪，分析清空后再逐部收尾 |
| 推送接口超时 | 推送**禁止自动重试**（重试会推重）；单次调用 + 按编号补推缺的那几条 |
| 前端页面停在登录页 | 注入浏览器的 cookie 用了旧 token → 用最新 `ec_probe/token.txt` 重建 cookie 再注入 |
| 命令行传的路径变成 `C:/.../PortableGit/海外漫剧/...` | **Git Bash 会把 `/海外漫剧/...` 这种参数自动转成 Windows 绝对路径**，导致接口查错目录、飞书写进脏路径。脚本里统一走 `ec_api.net_path()` 修正，或把路径写进代码/文件而不是命令行参数 |

## 十二、单批标准顺序（脚本化，2026-12-25 迭代）

> 一句话：**定位 → 建任务 → 裁剪阶段 → （等分析清空）→ 收尾阶段 → 核对**。
> 状态全部写在任务表 JSON 里，任一步都能重跑而不重复推送。

1. **飞书预检**：按「原剧名/中文剧名」匹配，**「易创素材库目录」非空才可剪**；空则跳过并报出。
2. **批前准备（一条命令）**：`python scripts/prep_batch.py --pending pending.json --out tasks_x.json --create`
   → 定位素材（中文剧名 → 路径剧名段 → 原剧名 → 冒号前一段，取前 15 集）→ 朝向体检（横屏标 `hold` 跳过）→
   测片尾 T（裁剪值 T−0.5）→ 按语种建任务（参数一次带齐，定死）。**不再临时写 batch_x.py**。
   - 手工分段做也行：定位 → `check_aspect.py --tasks tasks_x.json` → `static_tail.py` → 建任务。
2. 定位素材（飞书「易创素材库目录」剧名段 → REST 拉集；不足 15 集全取），`static_tail.py` 测片尾 T（裁剪值 = T−0.5，T≤0.5 不裁）。
   - **朝向体检（必做）**：`python scripts/check_aspect.py --tasks tasks_x.json --sample 3`；横屏剧（width>height）
     **不建任务**，标 `hold` 并在报告里点名，等用户给横屏模板。
3. **建立文件**：`python scripts/build_dirs.py --names names.json --date <YYMMDD>`（日期现场算），只建缺的剧目录、不含子目录；按「N/N 成功、缺失 0、多余 0」报。
   - 易投未登录 / 懒得登 → 跳过这步，推送时用 `subDir` 自动建目录（见八）。
4. 建任务（认领无主 / 新建，**建任务时把剪辑参数一次带齐**：60~150 秒 / 40 条 / 1.15 倍 / 三个 FilterManual true），定死。
5. **裁剪阶段**：`python scripts/pipeline.py --tasks tasks_x.json --phase crop --budget 600`
   → 前端「批量裁剪」0.3 / T−0.5 → 「开始剪辑」→ 校验 `clips` = 集数×(tail>0?2:1)。
   - 「开始剪辑」**只点一次**；点完仍 `awaiting_review` 就查是不是弹了朝向提示，别连点（连点出副本）。
6. 等平台把**分析队列跑空**（`--phase status` 可看；分析没清空就收尾会一直 `pending / 0%`）。
7. **收尾阶段**：`python scripts/pipeline.py --tasks tasks_x.json --phase finish --budget 900 --root "/海外漫剧/端原生原片/<供应商>/<日期>AI/"`
   → outputs_save（一次全传）→ 强制命名 1..N → 飞书三列（重剪再加语言）→ 按号补推 → 核对。
   - **硬门槛：任务 `status=success` 才收尾**；入库条数必须等于平台输出条数，少了保持 `nums_ok=False` 让下一轮补。
   - 整批循环用 `python scripts/run_batch.py --tasks tasks_x.json --root ...`（自跑 crop+finish 到完成）。
8. 核对：`python scripts/verify_batch.py --tasks tasks_x.json --root "/海外漫剧/端原生原片/<供应商>/<日期>AI/" --date <YYMMDD>`
   → 逐剧打印文件数/编号连续/副本/下划线，并和入库记录对账；**退出码 0 才算这批合格**。
   - **条数不足不是故障**：按实际条数交付，报告写明「N 条（可筛上限）」，**不许调时长去凑 40**。
   - 出现 ` (2)` 副本（extra>0）→ 先报告、列清副本文件名，**等用户决定删留**，不自动删。
9. **搁置（用户说「搁置/先不动」）**：任务表该条打 `hold=true` + `hold_reason`，守候脚本的完成计数**排除 hold**
   （否则会空转到超时）；已建任务不再裁剪/收尾/推送；已推上去的照实报告，等用户决定撤目录还是留着。

## 十二之二、飞书扫描 + 台账 + 对账（2026-12-25 迭代，必修）

> 起因：12-25 上午飞书被补进 26 行（表由 393→419 行），而扫描在 03:42 已结束、扫完又没继续看，
> 导致这批「素材早就上传」的剧被遗留；且「剧目新增时间」是**剧目上架日期**不是**行写入时间**，看着像早有、其实当时还不在表里。

**判据（只用两列，别引入别的元数据）**
- `易创素材库目录` 有值 → 易创有素材；`易投素材库目录` 有值 → 已交付（不再碰）。
- 该剪 = 易创有 + 易投空 + 台账里没有「在剪」任务；缺素材 = 易创空（每轮复扫）。

**两种「新增」信号（不看剧目新增时间）**
1. 出现新的 `record_id`；
2. 已有 `record_id` 的「易创素材库目录」从空变有值。

**每次动手前，必须先扫一轮——不许直接信用户名单/上次快照**
```
python scripts/scan_feishu.py            # dump 全表 → 与快照 diff → 更新台账 → 写 pending.json + scan_report.txt
python scripts/scan_feishu.py --reconcile-only   # 不重新 dump，只对账
```
- 产物：`feishu_snapshot.json`（上轮快照）、`ledger.json`（每剧状态：`缺素材/可剪/在剪/已交付` + 任务id）、`pending.json`（本轮待剪）。
- `pending` 非空就走主流水（十二）；台账里已有 taskId 的不重复建任务。

**去重（2026-12-25 用户定）**
- **剪过的剧不重剪**：台账 `已交付` 的直接跳过，同一部剧只建一次任务。
- 例外两种：① 用户重新发来该剧；② 飞书里同一剧名**第二次出现**（出现多行）。`scan_feishu.py` 会把这类写进 `pending_recut.json` 并在报告里列出来，**默认不自动剪，先报给用户确认**。
- 已交付后飞书「易投素材库目录」被清空的，也不要自动重剪，先问。

**特殊任务：重剪（`备注=重新剪辑` 的新行，2026-12-28 定版）**
1. 触发：用户点名，或飞书里同剧出现「备注=重新剪辑」的新行（该行易创/易投两列通常为空）。
2. 素材：新行没有「易创素材库目录」→ **借同剧原始行的路径**去搜（剧名段/中文名），取前 15 集；30 集剧也只取前 15。
3. 剪辑：**新建全新任务**（`AI剪-<完整外文剧名>-SYY-<当天>`），不复用旧任务、不用历史 V2；参数照 config.json（时长定死）。
4. 交付：卖到当天目录 `<YYMMDD>AI/<完整外文剧名>`，与旧交付目录（老日期）分开，天然不撞名。
5. 飞书：只填「备注=重新剪辑」那一行 —— 易投目录 + 剪辑人员=月圆 + 是否完成剪辑=是 + **语言**（复制原始行）；**不动原始行**。
6. 同一剧若有多行重剪标记（如 `Fake Gold Digger` 2 行）：**只剪一套，填第一行**，其余行先报用户确认要不要第二套。

**收工必对账（把遗留变可见）**
- 每批跑完跑一次 `scan_feishu.py`：打印「本轮待剪 N / 未交付存量 N（待剪/在剪）/ 缺素材 N」。
- **未交付存量必须为 0 才收工**；非 0 就在汇报里点名，别让遗留过夜。

**守候扫描（批次跑完别立刻停手）**
```
python scripts/scan_feishu.py --watch 7200 --interval 600
```
- 有新增可剪会打印 `FOUND=N` 提前退出 → 接着跑主流水；连续 3 轮无新增才退。
- 会话断了也不怕：下次用户发任何消息，**第一条动作先 `scan_feishu.py` 补扫一轮**（防关会话期间被补录）。


## 十二之三、并行（2026-12-25 用户定：易创任务彼此独立，可并行，但必须记账）

**能并行的**：收尾阶段（`--phase finish --workers 4`）。每部剧一个独立任务、独立素材、独立目标目录，互不干扰。
- 实测：串行 ~3.5 分钟/部 → 4 路并行 ~1 分钟/部（37 部从 ~2 小时降到 ~25 分钟）。
- 前提三条，缺一不可：
  1. 任务表**原子写** + 状态修改走 `update_task()`（锁内改字段再落盘），否则并发写坏 JSON；
  2. 每部**幂等**：入库 `outputs_save` 一次全传、命名 `force_names` 强制 1..N、推送 `push_missing` 只补缺号；
  3. 每部一行 `push_ledger.jsonl`（时间/剧名/taskId/目录/条数/是否合规），事后只认台账核查。
- `outputs` 里 `materialId` 为 `None` 的是还没入库的空壳，**必须过滤**，否则并行线程直接抛 `int() argument must be ... NoneType`。

**裁剪也能并行（2026-12-25 用户要求）**：`--crop-workers 2~3`。做法是**每个 worker 独占一个浏览器实例（独立端口 8753/8754/8755，各自登录态）**，不是一个浏览器开多标签（会串页）。
- **同一部剧只能裁一次**：进队列前在锁内打 `crop_claim` 戳；claim 未过期（10 分钟）其他 worker 直接跳过；`clips` 已经够的任务不再点前端。
- 裁剪 22 秒/部，3 路并行 ≈ 8 秒/部；单浏览器/单端口时保持 1 路。

**并行度**：4~6。平台接口是同一个账号，>6 容易触发限流/超时；出现 `_err`/超时就降到 2。

## 十三、模板（按语种，端原生单版本）

| 语种 | templateId | 剧名槽位 |
|---|---|---|
| 英语 | `2120070209343934464` | index 1 |
| 西语 | `2130118922315313152`（西语-syy-国外，端原生统一用这套） | index 0（只填正文不带《》） |
| 印尼语 | `2130933288644661248` | index 2 |
| 泰语 | `2133123566189170688`（泰语-syy） | index 0（剧名字幕槽） |
| 葡语 | `2137355116118847488`（葡语-syy，2026-12-28 用户建） | index 0（字幕 1，剧名槽；CTA 已内置 `Clique, assista episódios grátis`） |

- 平台模板直接用，不改不新建。`texts` 清掉以 `_` 开头的内部字段。
- **模板朝向必须与原片一致**：现有模板全是竖屏；原片横屏时平台前端会拦「开始剪辑」，先查朝向（见三章第 5 条）。
- 语种别信 `detectedLanguage`（印尼语常被标 en）：下载 `highlightFragment.subtitleUrl` 看 `cues[].text` 原文判断。
- 模板/槽位拿不准时**先问用户**。
- 新语种模板（2026-12-28 葡语-syy）：平台模板列表用 `get_system_clipTemplate_list` 拉，`texts` 里 `《剧名》` 那个就是剧名槽；建好后在 `ec_probe/plib.py` 的 `TPL` 里加 `"<语种>": (templateId, 槽位index)`，并在 `templates_v2.json` 里补该模板。

## 十四、可执行脚本（本 skill 自带，别再临时写）

| 脚本 | 作用 |
|---|---|
| `scripts/pipeline.py` | **主流水**：`--phase crop / finish / status`，带预算与断点续跑；收尾支持 `--workers 4` 并行，任务表原子写、每部幂等 |
| `scripts/ec_api.py` | 易创接口封装：`task_detail / outputs_of / save_outputs / force_names / list_dir / nums_in / push / push_missing` |
| `scripts/browser_crop.py` | 前端「批量裁剪」自动化（片头/片尾填值 + 点「开始剪辑」） |
| `scripts/feishu_fill.py` | 飞书三列回填与回读（node 直调，避开 `&` 被 cmd 截断） |
| `scripts/scan_feishu.py` | **飞书增量扫描 + 台账 + 对账**（`--watch` 守候扫描；两种新增信号；禁用剧目新增时间当判据） |
| `scripts/build_dirs.py` | 建剧目录（dry-run → 建 → 核对缺失/多余/子目录） |
| `scripts/static_tail.py` | 测片尾静帧 T |
| `scripts/check_aspect.py` | **朝向体检**：建任务前查素材宽高，横屏剧标 `hold` 跳过（平台会拦「模板与原片朝向不一致」） |
| `scripts/prep_batch.py` | **批前准备（固化版）**：pending.json → 定位素材 → 朝向体检 → 测片尾 → 建任务。以后别再复制 `batch_x.py`：`python scripts/prep_batch.py --pending pending.json --out tasks_x.json --create` |
| `scripts/run_batch.py` | **批循环（固化版）**：循环跑「裁剪→收尾」直到这批全完成，断点续跑、幂等。以后别再复制 `watch_x.py`：`python scripts/run_batch.py --tasks tasks_x.json --root "/海外漫剧/端原生原片/网眼/261229AI/"` |
| `scripts/verify_batch.py` | **交付核对（固化版）**：逐剧核对目录文件数、编号连续、有无 ` (2)` 副本/下划线，并与入库条数对账；不合格退 1。收工前必跑 |
| `scripts/push_ledger.py` | 推送台账（单版本，无国内/国外字段） |

- 任务表（tasks_x.json）每条：`i, title, taskName, taskId, dirName, tail, tail_static, mids, lang, crop, out_mids, out_names, finish`。
- 建任务命名：`AI剪-<外文剧名>-SYY-<批次日期>`；`batchDate` 写在任务表里，跨零点不变。

## 十五、参考

- 接口与字段：`references/api_reference.md`
- 脚本说明与用法：见「十四、可执行脚本」
- 尾静帧检测：`scripts/static_tail.py <视频> [秒数=20]`
- 推送台账：`scripts/push_ledger.py`
- 上下游 skill：建目录用 `ejcop-asset-upload/scripts/ejcop.py`；老的双版本流程留在 `易创剪辑-syy版v1`（不要混用）
