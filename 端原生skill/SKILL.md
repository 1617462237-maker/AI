---
name: 端原生skill
description: 端原生（单版本、无国内/国外之分）高光片段批量剪辑——从「易创剪辑-syy版v1」派生。覆盖：定位素材→团队任务(新建/认领)→片头0.3+片尾T−0.5裁剪→剪辑(80条/10~150秒/1.15倍)→入库→自动建剧目录→单目录推送→核对。触发词「端原生/端原生原片/端原生skill/整批剪端原生」。核心：**只出一版**，命名一律 `AI剪-<外文剧名>-SYY-<日期>-<序号>`，**不用中文剧名、不出现国内/国外**；目录 `/海外漫剧/端原生原片/<供应商>/<日期>AI/<外文剧名>/`，每剧一个目录、不建子目录；禁 post_adint_rename，put_material 改素材库名安全。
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
    s = re.sub(r"[^\u4e00-\u9fffA-Za-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u00ff0-9 ]+", " ", s)
    s = re.sub(r"([A-Za-z0-9\u00c0-\u00ff])([\u4e00-\u9fff])", r"\1 \2", s)
    s = re.sub(r"([\u4e00-\u9fff])([A-Za-z0-9\u00c0-\u00ff])", r"\1 \2", s)
    return re.sub(r" +", " ", s).strip()
```

## 三、定位素材

1. `get_material_drama_options` 拿剧名清单（中文剧名常搜不到，用清单里的 `vendor`+`dramaId`）。
2. MCP 的 `get_material_list` 按 dramaId 筛选失效，走 REST：
   `GET /prod-api/material/list?dramas=<urlencode(json数组)>&pageNum=1&pageSize=200`，读 `data.rows`。
   `vendor` 必须用剧名清单里的值（如「网眼」），传空查不到。
3. 按 `episode` 排序，取前 15 集（用户指定集数从用户）。`materialId` 是雪花字符串，禁 `Number()`。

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

## 五、裁剪 + 剪辑（第二步「开始剪辑」里一轮做完）

顺序：**第一步「开始分析」到 100% 且 markers 出来** → 测试片尾 → 写标记 → 提交 clip。分析没跑完就调裁剪等于白做。

1. **测片尾**：`python scripts/static_tail.py <第一集.mp4> 20` → 读尾部静帧 T。
   裁剪值 = **T − 0.5**（目标：剪完结尾静止 ≤0.5 秒；T ≤ 0.5 不裁）。
   例：T=1.0 → 0.5；T=1.4 → 0.9；T=0.6 → 0.1。
2. **写标记**：`trim_markers(hf, head=0.3, tail=T-0.5, max_ep=15)` →
   `put_tool_highlight_fragment_task_id_markers {task_id, markers, clips, masks}`（整体替换，clips/masks 带原值）。
3. **立刻提交剪辑**（同一轮，别拆开）：

```
post_tool_highlight_fragment_task_id_clip {
  task_id, taskName: "AI剪-<外文剧名>-SYY-<日期>",
  materialIds,                       # 必须用任务 params.materials 那批（源分析素材），全传
  clipModeId: "2113150205380800512",
  templateId, texts,
  durationMin: 10, durationMax: 150,
  startRepeatLimit: 2, outputCount: 80, playSpeed: 1.15,
  durationFilterManual: true, startRepeatFilterManual: true, outputCountFilterManual: true
}
```

- `outputCount 80` 是封顶；三个 `FilterManual` **必须 true**（默认就是 true，别传 false，传 false 会放过人工锚点导致过百）。
- 提交一次后**只轮询、绝不重复提交**：重复提交会把任务打回 `awaiting_review`，已渲染的作废。
- 轮询判据：`status=success && outputs.length>0`；进度卡 5% 是假象，看 outputs 涨没涨。
- 「重投」= 新建任务当新剧重跑（不是对老任务调 clip）。「重新剪辑」= 同一任务再调一次 clip（不传 overwriteVersion）出新版 V2，只取 `version==2` 的 outputId 入库。
- 前端等价路径：任务页「批量裁剪」填 0.3 / T−0.5 + 选集数 → 确认裁剪 → 再点「开始剪辑」（已出片点「重新剪辑→新增一版」）。只点确认裁剪不落库。

## 六、入库（素材库）

```
post_tool_highlight_fragment_task_id_outputs_save {
  task_id, outputIds,
  namePrefix: "AI剪-<外文剧名>-SYY-<日期>"
}
```

- 平台自动加 `-1、-2…`，并把空格转下划线；返回 `saved[]` / `updated[]` 带 `materialId`。
- **必须一次性把全部 outputIds 提交完（80 个一次），不许分批**（2026-12-22 实测）：`outputs_save` 的编号**每次调用都从 -1 重新开始**，分两批 40 会得到两套 1~40，网盘出现 `-1 (2)` 这种重复名、缺 -41~-80。
- 已分批出错：对同一任务再调一次 `outputs_save`、把**全部** outputIds 按顺序一次传进去（已保存的会走 `updated[]` 改名，不新建），编号即恢复 1..N；之后再把下划线改空格。
- **逐条 `put_material {materialId, version, name:<空格版>}`** 把下划线改回空格。`version` 用 `get_material_material_id` 回显值。这一步必做，否则网盘名带下划线。
- 入库后必须核对：编号 1..N 连续、无重复、无 `(2)`、无下划线。

## 七、建剧目录（端原生固定动作）

根目录由用户当次指定，形如 `/海外漫剧/端原生原片/<供应商>/<日期>AI`（例 `/海外漫剧/端原生原片/网眼/261222AI`）。

1. **边界**：`<日期>AI` 这层可以建（当天目录），**再往上的层不自动建**——父目录不存在就停下问用户。每剧一个目录，`--subs ""` **不建任何子目录**（不产生「国内」「国外」）。
2. **先试跑**（只列清单不建）：
   `python C:/Users/HP/.workbuddy/skills/ejcop-asset-upload/scripts/ejcop.py mkdramas --parent "<根>" --names names.json --subs "" --dry-run`
3. **正式建**（去掉 `--dry-run`）。
4. **核对**（只认台账/接口，不靠回忆）：总数对不对、有没有多余目录、每个目录内是否为空、有没有子目录。缺一条补建，最后按「61/61 创建成功、缺失 0、多余 0、含子目录 0」格式报。
5. 同名目录已存在直接跳过；**不覆盖、不删除、不改名**。
6. 前置：浏览器 agent 在跑 + adinte（adinte.ejcop.com）profile 已登录。未登录就停下让用户在那个窗口手动登录，不代填账号密码。

`names.json` 内容就是本批外文剧名数组（或 `{"names":[...]}`），顺序不限。

## 七之二、回填飞书「每日端原生剧目」（必做，与推送同一批）

素材入库/建好剧目录后，必须把该剧在易投的实际目录回填到飞书表格，交付才算闭环。

- 表格：飞书 wiki《漫剧分销每日剧目》→ 子表「每日端原生剧目」（bitable，`base_token AEyqbPw70aJgyEsTpk4cKRjYnqI`，`table_id tblBgTEzArMeAFQY`）
- 列：**「易投素材库目录」**（文本）← 填全路径 `/海外漫剧/端原生原片/<供应商>/<日期>AI/<外文剧名>`
- 剧名段必须是**易投里真实存在的目录名**（例 `Vida robada: La esposa talla grande del millonario`，冒号半角、空格保留），不要自己改写、不要带中文
- 匹配记录用 **「原剧名」** 列（可能带前导空格）；`中文剧名` 列放的是 AIGC 编号，不能用来匹配。匹配不到或多条命中先问用户，不要新写记录
- 命令：`base +record-batch-update ... --json '{"update_records":{"<record_id>":{"易投素材库目录":"<全路径>"}}}'`，写完 `+record-get` 回读核对整串
- 只改「易投素材库目录」这一个单元格，其他列（是否完成剪辑、剪辑人员、实际发布时间等）不擅自填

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

## 十一、坑速查

| 现象 | 处理 |
|---|---|
| analyze 卡 90~98% | 正常，等（25~45 分钟）；`status=failed` 才 retry/重建 |
| 任务 `awaiting_review` 但 `markers=[]` | 标记损坏，弃用重建，别硬提交 clip |
| 提交 clip 报"集群渲染服务不可用" | 平台临时故障，**重新提交一次**，通常 2 分钟出片 |
| 提交后状态退回 awaiting_review | 重复提交打断渲染；一次后只轮询 |
| 任务名超 100 字符被拒 | 按空格截断，并 `put_..._title` 同步改短 |
| `用户token已失效` | JWT 7 天过期，让用户重新登录给新 Bearer（写 `ec_probe/token.txt` + `~/.workbuddy/mcp.json`） |
| 素材搜不到 / total 0 | vendor 必须用剧名清单值；keyword 去掉全角符号；pageSize ≤100；确实没上架就记 skipped |
| 目录不存在直接推 | push 会被拒或落错；先按七建目录 |
| 推送后视频打不开 | 检查有没有误调 `post_adint_rename`；禁用 |
| 复制任务输出过百 | 三个 `FilterManual:true` + `outputCount:80` |

## 十二、单批标准顺序

1. 定位素材（剧名清单 vendor+dramaId → REST 拉 15 集）。
2. 选任务（认领无主 / 复制 / 新建），定死。
3. 测片尾 `static_tail.py` 得 T。
4. 等 analyze 100% + markers。
5. `trim_markers(head=0.3, tail=T-0.5, max_ep=15)` → 写 markers → 立刻 clip。
6. 只轮询到 `success`，取 outputs。
7. `outputs_save`（`AI剪-<外文剧名>-SYY-<日期>`）→ 逐条 `put_material` 改空格。
8. 建剧目录（dry-run → 建 → 核对）。
9. **回填飞书**「每日端原生剧目」→「易投素材库目录」= `/海外漫剧/端原生原片/<供应商>/<日期>AI/<外文剧名>`，回读核对。
10. 逐剧 `post_adint_push` 到 `<根>/<外文剧名>/`，20/批，轮询 success。
11. 核对条数/命名/无子目录。
12. 按十汇报。

## 十三、模板（按语种，端原生单版本）

| 语种 | templateId | 剧名槽位 |
|---|---|---|
| 英语 | `2120070209343934464` | index 1 |
| 西语 | `2130118922315313152`（西语-syy-国外，端原生统一用这套） | index 0（只填正文不带《》） |
| 印尼语 | `2130933288644661248` | index 2 |
| 泰语 | `2133123566189170688`（泰语-syy） | index 0（剧名字幕槽） |

- 平台模板直接用，不改不新建。`texts` 清掉以 `_` 开头的内部字段。
- 语种别信 `detectedLanguage`（印尼语常被标 en）：下载 `highlightFragment.subtitleUrl` 看 `cues[].text` 原文判断。
- 模板/槽位拿不准时**先问用户**。

## 十四、参考

- 接口与字段：`references/api_reference.md`
- 尾静帧检测：`scripts/static_tail.py <视频> [秒数=20]`
- 推送台账：`scripts/push_ledger.py`
- 上下游 skill：建目录用 `ejcop-asset-upload/scripts/ejcop.py`；老的双版本流程留在 `易创剪辑-syy版v1`（不要混用）
