---
name: 易创剪辑-syy版v1
description: 易创(ec.adsl.cn)高光片段批量剪辑——2026-12-14 全流程实测跑通版。覆盖定位素材→认领/复制团队任务→片头0.3+片尾裁剪→剪辑→入库→素材库名改空格→推国内→推国外(改素材库名再推，禁止 post_adint_rename)→核对。适用「高光片段/废话剪辑/批量剪剧/入库推送/国内国外/剪辑这部剧」等需求。核心铁律：post_adint_rename 会把网盘视频改坏，国外版必须靠"素材库改名→推送→改回"实现，绝不推送后改名；put_material 改素材库名不坏视频（实测 HTTP200 可读）。命名 原片-<剧名(中英文)>-SYY-<日期>-国内|国外-N（剪辑人固定 SYY，不加语种前缀）。2026-12-25 更新：outputCount 30（原 80）、最短10秒/最长150秒、片尾裁 T−0.5（结尾停留≤0.5秒）、「重投」=新建任务当新剧、前端「批量裁剪」按钮须再点开始剪辑/重新剪辑才落库、任务定死不换（选定新建或认领后固定跑到底）；推送路径 /海外漫剧/新剧/<日期>/国内|国外/<剧名文件夹>/，找不到就回溯到新剧层级搜。
agent_created: true
version: 1.1
---

# 易创剪辑 - syy版 v1（2026-12-14 全流程实测）

平台：`https://ec.adsl.cn/`，MCP 端点 `https://ec.adsl.cn/prod-api/mcp`（443 端口）。
认证：`Authorization: Bearer <JWT>`。

这是把 2026-12-11 ~ 12-14 所有踩坑和实测结论固化后的**跑通版**。相对旧 skill `e-create-highlight-clip` 的关键修正见文末「实测修正」。

## 一、两条铁律（违反必返工）

1. **绝不调用 `post_adint_rename`**（2026-12-14 实测）。推送到易投网盘后改名，会导致视频在易投后台**打不开**。国外版要正确命名，必须走「素材库改名 → 推送 → 改回」的路子（见第七步），不能推送后改名。
2. **`put_material` 改素材库名是安全的**（2026-12-14 实测）。改名只改 name 字段，视频 URL 不变、HTTP 200 可下载、ffprobe 正常。之前"562 条改视频不能用"的结论不成立，真正元凶是 `post_adint_rename` 和/或并发/version 冲突，不是 `put_material` 本身。

## 二、命名规则（2026-12-14 晚 用户定版：原片-剧名-SYY-日期-国内/国外-序号）

- 用**英文半角空格**（0x20），不用下划线、不用符号。
- 命名格式：`原片-<剧名（中英文）>-SYY-<日期6位>-<国内|国外>-<序号>`
  - 例：`原片-亲吻木乃伊唤醒法老I Kissed a Mummy and Woke-SYY-261214-国内-1`
  - 开头固定加 `原片-` 前缀，后面跟剧名，再跟 `SYY`，再跟日期（6位），再国内/国外，最后序号
  - **剧名用该目录下剧文件夹的名字**（中文+英文原名拼接），不是单独英文或中文；**英文过长可以缩短一部分**（保留核心短语即可）
  - **日期用推送当天的日期**，不是素材批次日期
  - **剪辑人固定 `SYY`**（苏月圆），这是定死的，不要用别人的缩写（如 ZFJ）
  - **任务名 `taskName` 必须 ≤100 字符**：长英文剧名+中文名会超，超限 clip 直接被拒。超了就按空格截断到 100 以内；素材名/网盘名不受此限
  - **不要加语种前缀**（不要用 `US-`、`英语-` 之类）。语言信息靠剧名本身区分，文件名里不标语种
- `clean_name()`：只保留中文/拉丁字母(含重音)/数字/空格，撇号删、中英边界补空格、连续空格压一个。
- **平台 `outputs_save` 会把空格转成下划线**——这是平台行为，源头写空格挡不住。所以入库后必须用 `put_material` 改回空格版（见第六步）。
- `{剪辑人}` 这类占位符平台不会替换，会原样写进名字。要什么名字就直接拼什么。
- 模板字幕槽位里的剧名保持原文（`!`/`-`/撇号不改），只对任务名/素材名/文件名清洗。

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

1. `get_material_drama_options` 拿剧名清单，用中文剧名匹配（英文常搜不到）。若关键词在素材库 `get_material_list` 搜不到，别急着说缺素材——先用剧目清单匹配 dramaId。
2. **MCP 的 `get_material_list` 按 dramaId/dramas 筛选失效**，必须走 REST：
   ```
   GET /prod-api/material/list?dramas=<urlencode(json数组)>&pageNum=1&pageSize=200
   ```
   返回在 `data.rows`。数组元素形如 `{"dramaName":..,"vendor":..,"originPlatform":"","dramaId":..}`。
3. 按 episode 排序，`materialId` 是字符串雪花 ID，禁 `Number()`。用户说 15 集就取 episode 1..15。

## 四、团队任务归属（三级，不跳级）

`put_task_team_task_id_owner` 认领，`post_task_task_id_copy` 复制，`post_tool_highlight_fragment` 新建。

| 情形 | 动作 |
|---|---|
| 无主（ownerId null） | 认领（最省事，省去 analyze） |
| 别人已认领 | 不抢，复制 |
| 复制不可用且无主 | 认领，失败才新建 |

- **任务定死就别换（2026-12-21 用户定，铁律）**：一部剧一旦确定了任务（不管是**新建**的还是**认领**的），就**固定用它跑到底**。中途发现团队里另有更"现成"的任务（无主、awaiting_review、有 markers）**也不许取消当前任务改去认领**——来回换 = 慌，白烧时间还可能丢进度。只有当前任务 `failed` 且 retry 无效时才重建。
- **只在一开始选一次**：进入一批剧时，先看有没有**无主**（ownerId=null）+ `awaiting_review` + markers>0 的任务，有就认领、没有就新建；**选定后不再二次评估**。别人（ownerId 非自己）的任务一律不能碰，直接新建。
- 新建任务 analyze 会长时间停在 90~98%（实测 25~45 分钟），**别以为卡死就重建**，重建等于从头再来。
- **复制后不要重新分析**。副本继承标记。
- **副本减集数**：素材全传（必须与源分析那批一致，否则报"原片与本次分析使用的视频不一致"），在时间轴上删掉多余集数的标记即可（`trim_markers` 的 `max_ep` 参数就是干这个的），不重新分析、不新建任务。
- 改名用 `put_tool_highlight_fragment_task_id_title`，参数是 `taskName`（不是 `title`，传错报 422）。这是唯一允许的"事后改名"，因为不涉及视频。

## 五、裁剪 + 开始剪辑（第二步「开始剪辑」里面做；先等第一步「开始分析」100%）

**顺序（2026-12-16 用户纠错）**：裁剪不是能提前做的独立步骤，它是第二步「开始剪辑」面板里的一步。整条次序是：

1. **第一步「开始分析」**：等 `get_task_task_id` 的 analyze 进度条跑到 100%、`highlightFragment.markers` 出来后，才能做后面的事。分析没跑完（卡 90%）时 markers 还没生成/不全 —— 什么都别做，等。
2. **第二步「开始剪辑」**（按这个顺序，同一轮做完，中间别停、别拆开）：
   - **批量裁剪**：`put_tool_highlight_fragment_task_id_markers {task_id, markers, clips, masks}` 写回裁剪后的标记
     - **片头固定 0.3 秒**（抬 start 到 0.3）
     - **片尾先测再填**：`python scripts/static_tail.py <第一集.mp4> 20` 读结尾静止时长 T，裁剪值 = **T − 0.5**（核心需求：剪完结尾静止停留 ≤0.5 秒，所以裁到只剩 0.5 秒；T≤0.5 不裁）。例：T=1.0→裁0.5；T=1.4→裁0.9；T=0.6→裁0.1
     - `trim_markers(hf, head=0.3, tail=T-0.5, max_ep=15)`：抬 start、回退 end 到 dur−tail、删 videoIndex>15 的标记、重算 globalTime、配对校验
   - 紧接着**开始剪辑**：`post_tool_highlight_fragment_task_id_clip {...}`（参数见六）
3. **前端等价路径（2026-12-17 实测）**：页面「批量裁剪」按钮 → 填片头/片尾秒 + 选集数 → 确认裁剪（toast「已按集删除片头/片尾」）→ 再点「开始剪辑」（未剪任务）或「重新剪辑→新增一版」（已出片任务），这两步背后就是 `put_..._markers` + `post_..._clip`。只点确认裁剪不落库。详见「七点五」。
4. 裁剪只做一次（同一版内）。已出片任务要改裁剪 → 走「重新剪辑 → 新增一版」生成 V2（见六），不是重复提交同一版。**分析没跑完就去调裁剪/剪辑 = 逻辑错，白做（没用上）**。

## 六、剪辑 + 入库（紧接五的第二步「开始剪辑」：裁剪写完标记后同一轮提交）

```
post_tool_highlight_fragment_task_id_clip {task_id, taskName, materialIds, clipModeId, templateId, texts, endVideoAssetId, durationMin:10, durationMax:150, startRepeatLimit:2, outputCount:30, playSpeed:1.15, durationFilterManual:true, startRepeatFilterManual:true, outputCountFilterManual:true, ...}
```
**时长范围：最短 10 秒、最长 150 秒**（2026-12-17 用户改：最短 0→10；2026-12-15 曾从 10~120 改成 0~150）。
**2026-12-25 用户改**：`outputCount:30`（视频输出数量 30 封顶；历史 0→30→50→80，2026-12-16 两次改到 80，**2026-12-25 用户改回 30，以后一律 30**）、`playSpeed:1.15`（原 1.2）、三个筛选开关 `durationFilterManual / startRepeatFilterManual / outputCountFilterManual` 全部 **true**（默认开；= 筛选也作用于人工锚点。这三个字段接口默认就是 True，不要再传 False）。注意：之前 outputCount=0 不限量 + 三个 FilterManual 传 False 导致人工标记任务出过 102 条，别回退。
**「重投」≠ 重新剪辑（2026-12-17 用户定义）**：用户说「重投」= **从头新建一个新任务，当成新剧用**：`post_tool_highlight_fragment` 建新任务 → 等 analyze 出 markers → 裁剪写 markers → `post_tool_highlight_fragment_task_id_clip`。**不是**对老任务再调 clip 出 V2。老任务 V1/V2 保留不动。
**重新剪辑（同一任务再调 clip，生成 V2）**：对已出片的任务再调一次 `post_tool_highlight_fragment_task_id_clip`（**不传 overwriteVersion** → 新增一版），新输出的 `version` 字段=2；旧的 v1 输出还在，取 V2 的。轮询 `get_task_task_id` 到 `status=success` 且 outputs>0。卡 5% 是假象，看 outputs 涨没涨，别重试。

**入库**：
```
post_tool_highlight_fragment_task_id_outputs_save {task_id, outputIds, namePrefix:<空格版前缀-国内>}
```
平台自动加 `-1、-2…`，且把空格转下划线。返回 `saved[]` / `updated[]` 里有 materialId。

**素材库名改空格**（安全，必做）：逐条 `put_material {materialId, version, name:<空格版>}`。version 用 `get_material_material_id` 回显值。
**2026-12-22 提速：优先用批量改名 `post_material_batch_rename {items:[{materialId,name}]}`**——一部剧全部素材一次调用即可（现行 30 条）（实测一条消息"已重命名 N 个素材"，立即生效）。只有单条修正或批量失败回退时才用 put_material。name 传完整名称主体（含 `-SYY-<日期>-国内-N`，不带扩展名）。

## 七、推送国内/国外（核心，别踩坑）

### 国内（简单）
直接 `post_adint_push {materialIds:<27个>, targetDir:<.../国内/>, appendPusherSuffix:false}`。素材库已是空格版名，推上去就是对的。**不调用任何改名接口**。

> **推送是异步任务（2026-12-15 踩坑）**：`post_adint_push` 返回 taskId，文件实际写入可能在 10~60 秒后执行。**必须 `get_task_task_id` 轮询该 taskId 到 `status=success` 之后，再做下一次改名**。若 push 后立刻 rename 回国内名/改国外名，推送任务执行时会读到改名后的名字 → 目录里的文件标识错位（国外目录出现 `-国内-` 名，或国内目录出现 `-国外-` 名）。踩过一次：10部推送后 5 部错位。
> **重推修不了名字**：同一素材已在该目录时，push 会被去重跳过（不新增）。错了只能手动删掉错名文件后重推，或网盘手动改名（不能用 `post_adint_rename`）。诊断用 `get_task_task_id` 看 push 任务 title 里的 target 路径。

### 国外（关键：改素材库名再推，绝不推送后改名）
```
1. 把这批素材名改成"国外"版（原片-<剧名(中英文)>-SYY-<日期>-国外-N）：**优先 `post_material_batch_rename` 一次改完**，不行才逐条 put_material
2. post_adint_push 推到 .../国外/  —— 推上去就是国外名，无需改名
3. 把素材库名改回"国内"版（保持素材库一份、国内名）：同样优先 `post_material_batch_rename` 批量改回
```
**全程不调用 `post_adint_rename`。** 实测：推送后改名 → 视频打不开；改素材库名再推 → 视频正常。

推送分批：每批 20 个 materialId，批间 sleep 15 秒。`get_task_task_id` 查推送任务到 success。

> **限流会静默丢批（2026-12-23 实测，23a 批丢 69 批）**：`post_adint_push` 返回 `Error executing tool post_adint_push: 请求过于频繁，请稍后再试` 时**不等于没提交**，但也会真的没提交 —— 只要代码里"提交失败就跳过"，那一批 20 条就永久丢了，而台账仍记 success。5 线程 × 批间 12 秒必踩。
> 硬规则：
> 1. **提交必须重试**（退避 25s/40s/55s…最多 8 次），拿到 taskId 才算提交成功；
> 2. **每批等 success 再提交下一批**（串行）；实测串行 20 条约 40 秒，一部 30 条约 1.5 分钟，20 部 1200 条约 20 分钟，比返工便宜；
> 3. **核对只认网盘文件**：读出目标目录文件名 → 匹配 `-SYY-<date>-国内|国外-N` 取序号集合 → 和 1..N（现行 30）diff → 缺的序号映射 `saved[i-1]` 重推。不要信台账、不要信推送返回值。
> 4. 补推脚本样板：`ec_probe/repush23a.py`（按缺口补、失败重试、同侧改名先后顺序不变）。

**推送调度（2026-12-17 用户定：可交叉并发，但必须记账）**

推送是**独立任务**（每次 `post_adint_push` 返回一个 taskId），可以多部剧交叉并发，不必等一部推完再推下一部。硬规则只有三条：

1. **粒度**：每 20 个 materialId = 1 个 push task；一个 task 只对应「一部剧 + 一个目标目录」。
2. **互斥**：**同一部剧的国内/国外不能同时进行**（共用素材名，改名会互相踩）；不同剧之间可以任意交叉、并发（建议线程池 4~6）。
3. **台账**：每次 push / 改名都必须落一条记录到 `push_ledger.jsonl`，字段：
   `{drama, side(国内|国外), folder, batch_no, materialIds, taskId, status, at}`
   改名再记 `{type:"rename", drama, materialId, from, to, at}`。
   核对时**只认台账**（taskId→目标目录→文件数），不靠回忆。

默认两种排法都行：
- **两阶段**（简单稳）：全部剧先推国内 → 再统一改「国外」推 → 改回；
- **交叉**（更快）：按剧为单位流水线，A 推国内时 B 可以推国外，只要同一部剧的国内先于国外。
改名仍只在素材库做，禁 `post_adint_rename`。脚本模板见 `scripts/push_ledger.py`。

## 七点五、前端（UI）操作要点（2026-12-17 实测，用浏览器模拟人工）

- 登录态：前端 token 存在 **cookie `Admin-Token`**（不是 localStorage；localStorage 只有一个颜色主题键）。把 MCP 的 JWT 用 add_cookies 注入 `domain=ec.adsl.cn path=/` 即可免密进入。
- 任务页直达：`https://ec.adsl.cn/tool/highlight-fragment?taskId=<taskId>`。
- **批量裁剪按钮**（工具栏，快捷键区旁边）→ 弹窗填「片头裁剪（秒）」「片尾裁剪（秒）」+ 选集数（默认全选）→ 点「确认裁剪」→ toast「已按集删除片头/片尾」。
- **关键**：前端裁剪只改页面内存，不会立刻落库。必须再点：
  - 未剪辑任务（awaiting_review）→ 点「开始剪辑」；
  - 已出片任务（success）→ 点「重新剪辑」→ 选「新增一版」（或「覆盖第 N 版」）。
  这一步前端的 `un()` 会把 markers+clips 通过 `PUT /tool/highlight-fragment/{id}/markers` 写回，然后再提交 clip。
- 落库后的形态：`clips` 增加每集被剪掉的区间（片头 0~N、片尾 N~end），`markers` 相应减少（实测 100→88）；片头 0.3/片尾 0.9 时 clips=30（15 集×2）。
- 单纯切任务/离开页面不保证保存（实测没发 PUT），别指望自动保存。
- **前端「最小时长/最大时长」单位是分钟，后台 clip 参数是秒**（durationMin=10 秒在 UI 上会显示 0 分钟、最长 150 秒显示 3 分钟）。核对一律以后端参数为准，别被 UI 数字带偏。

## 八、模板与槽位（按语种）

| 语种 | templateId | 模板名 | 剧名槽位 |
|---|---|---|---|
| 英语 | `2120070209343934464` | 英文后续免费看 | index 1 |
| 西语国外 | `2130118922315313152` | 西语-syy-国外 | index 0（只填正文不带《》） |
| 西语国内 | `2130111249410764800` | 西语模板-syy-国内 | index 2 |
| 印尼语 | `2130933288644661248` | 印尼语-syy | index 2 |
| 泰语 | `2133123566189170688` | 泰语-syy（2026-12-16 用户指定） | index 0 = 「剧名字幕」槽（content 原是 《剧名》） |

- 平台自带模板直接采用，不改、不新建。
- **别信 `detectedLanguage`**：实测印尼语剧被标成 `en`。用字幕文件判断——下载 `highlightFragment.subtitleUrl`，看 `cues[].text` 原文。
- `clipModeId` = `2113150205380800512`。
- `texts` 清掉以 `_` 开头的内部字段。

### 八之二、用素材库标签筛语种（2026-12-23 加）

- 标签树：`get_system_tag_tree` 拿 id。语种标签：英语 `2104468429684043776`、西语 `2123982720595361792`、葡语 `2123982887373471744`、印尼语 `2104756022931668992`、泰语 `2109926778274881536`（父节点「语种」`2104468205121007616`）。
- 筛法：`get_material_list {andTagIds:"<语种id>", beginTime:"YYYY-MM-DD", endTime:"YYYY-MM-DD", materialType:"video", pageNum, pageSize≤100}`。
- **坑**：`dramaName` 等值 + `andTagIds` 一起传会 total=0；`keyword` 只搜原名/来源平台/URL（原名多为 `001.mp4`），不搜剧名。所以按「标签 + 上传日期」翻页再按 `dramaName` 分组，是找某语种素材的可靠办法。
- **标签会打错（实测）**：261223「继承人双胞胎的隐秘生母」英语标签那套（`md_2135596841673207808`）与西语标签那套（`md_2135597674259329024`）是**同一段音轨**（包络相关 r=1.000、零偏移），平台字幕也是西语 → 用户确认上传时传错了。**标签只能当线索，必须 ASR 或音频比对复核，别直接当结论。**

### 八之三、判两套素材是不是同一内容（打包络相关，秒杀）

```python
# ffmpeg 解 16k mono PCM -> 每 1600 样本取平均绝对值当包络 -> 相关系数
# 零偏移 r≈1.000 = 同一段音轨（只是重新编码，md5 不同很正常）
```
谱/包络相关 <0.8 才是真的不同版本。别用文件大小、md5 判（重编码必不同），也别只靠 ASR 文本（`--language en` 会把西语音轨"翻译"成通顺英语，误判成英语版）。


## 九、网盘目录（2026-12-14 更新为新路径）

**推送根路径：`/海外漫剧/新剧/<推送日期6位>/国内|国外/<剧名文件夹>/`**
（旧路径 `/海外漫剧/成材明星组/<日期>/` 已废弃，不再使用）

结构：根下是 `国内`、`国外` 两个文件夹，各自下面每个剧一个文件夹，成片直接放剧文件夹里。

**目录查找要灵活**（用户明确要求）：
1. 先按推送当天日期找：`get_adint_entries {path:"/海外漫剧/新剧/<当天日期>/国内/", kinds:"dir"}`，在结果里搜剧名关键词。
2. 当天日期下找不到 → **回溯到 `/海外漫剧/新剧/` 层级**，列出所有日期目录，逐个进去搜剧名，看它在哪个日期下。别因为当天没有就报"缺目录"。
3. 找到剧文件夹后，国内/国外各确认一份。两边都缺才问用户，不要自己新建。
4. `get_adint_entries` 必须传 `kinds`（`file`/`dir`/`all`），`pageSize` ≤100。

**只动本次指定的剧**：素材库/网盘里其他剧的文件一概不碰。

**目录名格式会变（2026-12-16 起）**：261216 的剧文件夹改成 `中文剧名-译名`（带横杠），如 `没有你的平安夜-Nochebuena sin ti`、`一美元租来的爸爸-La Niña que Compró un Papá`、`直到面具落下-Tampan… sampai topengnya jatuh`；同一个日期里也可能有旧的 `中文名英文名` 无横杠格式。**统一按「中文剧名子串」匹配**（`cn in name`），两种都命中。
**同目录可能有别人放的同剧文件**（如 HCC 的 `原片-…-HCC-261216-国内-N`）：核对/统计只认自己前缀 `-SYY-<date>-`，别人的不要动、也不计入条数。
**跨天没推出去的剧**（前一天剪完没文件夹）：第二天文件夹建好后，用 `put_material` 把名字里的日期段改成当天日期（如 `-SYY-261215-` → `-SYY-261216-`，安全），再按正常流程推当天目录。不用重剪。

**推送前先查目标文件夹是否已有本批文件**（2026-12-14 踩坑）：命名前缀变了（如 US- → 剧名开头）时，同名覆盖不成立，直接推会产生两套重复。若目标文件夹已有旧命名文件，先让用户清空，或确认能同名覆盖，再推。

## 十、核对收尾

- 素材库、国内目录、国外目录各核对条数、编号连续、无下划线、国内/国外标识正确。
- 目录里可能混着别人的同剧文件（HCC 等）：**只筛自己前缀 `-SYY-<date>-` 再核对**，别把别人的算进去。
- 素材库只留国内名一份。
- 交付汇报：不用表格、不写 md 清单，直接在对话里文字说明条数、命名、目录、标识。
- **后台任务不弹新对话**：监控/自动检查一律后台静默跑，结果回当前对话，不建弹窗自动化。

## 十之二、进度汇报（2026-12-15 用户定：每做完一件事必须主动汇报）

用户要求：做完事情要给汇报进度，列出来，给清晰的思路。不能默默做完不吭声。结构固定按「已入库 → 已推送 → 等什么 → 卡在哪 → 待用户定」来：

```
**当前进度汇报（YYYY-MM-DD HH:MM）**

一、已剪完并入库素材库（共 X 部 Y 条）
 1. <批次/日期命名> N 部 M 条（说清状态）
 ...

二、已推送到网盘（国内+国外，各多少条）
 ...

三、等文件夹的 N 部（已入库未推送，列剧名+条数）
 ...

四、还没上架的 N 部（列剧名）
 ...

五、待你定的事（没有就写无）
 ...
```

- 用文字列表，不用表格。
- 每部/每批都要带条数；有数字总账（总共剪了多少、推了多少）。
- “等什么、卡在哪”必须写清楚（如：等 261215 网盘目录 / 等素材上架）。

## 十一、实测修正（相对旧 skill e-create-highlight-clip）

| 旧口径（错） | 跑通结论（对） |
|---|---|
| 下划线源于命名写错，平台不会转 | `outputs_save` 会把空格转下划线，源头挡不住，入库后必须 `put_material` 改回 |
| 改名逐条太慢（30 条 30 次调用） | 用 `post_material_batch_rename {items:[{materialId,name}]}`，一部剧一次调用；实测立即生效（2026-12-22） |
| `put_material` 会改坏视频，禁止 | 实测安全，视频 URL 独立、HTTP 200 可读 |
| 禁止 `post_adint_rename`（当时归因错） | 确实禁止，但真因是它把网盘视频改坏；国外版改用"素材库改名→推送→改回" |
| 入库后无法补救 | 素材库名可以 `put_material` 改回，网盘名靠推送前定好 |

## 十二、接口坑速查

| 现象 | 处理 |
|---|---|
| 任务在个人"高光任务"列表看不到 | 它是团队任务（有 teamId），在团队任务列表里；认领不会变个人任务 |
| 改名接口 422 | `put_tool_highlight_fragment_task_id_title` 参数是 `taskName` 不是 `title` |
| analyze 卡 90~98% | **属正常，别重建**（2026-12-17 实测 25~45 分钟才出 markers）。优先认领已分析任务绕开；只有 status=failed 才重建 |
| 推送后视频打不开 | 检查是否用了 `post_adint_rename`，改用素材库改名再推 |
| 名字带 `{剪辑人}` 之类占位符 | 平台不替换占位符，拼 namePrefix 时直接写实际值 |
| 复制/认领任务报"原片与本次分析使用的视频不一致" | clip 的 materialIds 必须用任务自己 `params.materials`（源分析那批），不能用重新查的素材；全传，只在标记层删多余集数 |
| 提交 clip 后任务退回 awaiting_review、outs 一直 0 | 重复提交 clip 会打断正在渲染的任务。提交一次后**只轮询、绝不重复提交**。认领的团队任务同样有此坑 |
| 认领的团队任务无法转个人 | 创建人与归属人不一致时平台拒绝转个人；但用源素材集仍能正常 clip |
| REST 查素材返回 0 条、误以为未上架 | **vendor 必须用剧目清单 `get_material_drama_options` 返回的 vendor 值**（如"网眼"），传空字符串查不到素材。素材没上架时 dramaId 存在但 rows=0；先核对 vendor 再下结论 |
| clip 报"集群渲染服务不可用"failed | 平台侧临时故障，任务和标记都在，**重新提交一次 clip** 通常成功（狼族错嫁实测重提交后 2 分钟出片） |
| 团队任务被他人 running 占着 | 不能抢、复制会提示"任务正在执行中"；直接新建任务（mids 用自己查的前15集） |
| `用户token已失效，请重新登录` | JWT 7 天过期（`session_ttl_minutes:10080`）。让用户重新登录把新 Bearer 发来：写 `ec_probe/token.txt`（只放 JWT，不带 Bearer）+ `~/.workbuddy/mcp.json` 里 e-create 的 `headers.Authorization = "Bearer <jwt>"`（两处都要改），改完 `get_material_drama_options` 试通。 |
| 复制别人的任务后输出过百（102 条） | 复制任务带"人工"标记（sourceTag 人工）+ 之前 `outputCount:0` + 三个 `FilterManual:false`（不作用于人工锚点）→ 截不住。**必须 `outputCount:30` + `durationFilterManual/startRepeatFilterManual/outputCountFilterManual:true`**（这三个接口默认就是 true，别传 false）。 |
| 已出片太多要重来 | 「重新剪辑」= 对同一 task 再调一次 clip、**不传 overwriteVersion** → 新增一版，输出的 `version=2`（V2）。取 `version==2` 的 outputId 去 `outputs_save`，V1 的不要。 |
| 复制旧批次脚本改新日期 | 三处容易漏改：`ROOT`（/海外漫剧/新剧/<date>/）、`DATE`（namePrefix 里的日期段）、核对过滤串 `SYY-<date>`。漏了 ROOT → 0/5 缺目录；漏了过滤 → 核对 0 通过。 |
| 任务 awaiting_review 但 `markers=[]`（只有 ai_filler clips，summary.markerCount 184 是假数） | 标记损坏。硬提交 clip 会 failed：`任务标记（markers）已损坏，请重新分析`；analyze 报「不是待分析状态」、retry 也还是同一错。**旧任务别用了 → 新建任务（post_tool_highlight_fragment）走正常分析**（20h/15i 批实测，新任务 analyze 到 100% 后 markers 正常）。 |
| 模板不确定（语种/槽位） | **先问用户**（2026-12-16 用户定：不确定的东西先询问，长期规则）。泰语模板用 `泰语-syy`（不是 泰语-免费看-竖屏/横屏），剧名填 index 0「剧名字幕」。 |
| 剧目清单/素材库/团队任务都搜不到某剧 | 未上架。`get_material_drama_options` 无该名、`get_material_list keyword` total 0、团队任务 0 → 记为 skipped，别硬剪；等用户说上架了再重跑匹配。注意 vendor 要用清单的 vendor 才查得到素材。 |
| 认领任务返回「已释放」 | `put_task_team_task_id_owner` 必须带 `ownerId`（=当前用户 userId），不带会被当成释放 |
| 素材搜索返回 total=0（明明已上架） | keyword 里有全角符号（如「！」「，」）会搜不到：去掉特殊符号，用英文短名或前 4~6 个汉字搜；`pageSize` 上限 100（传 200 返回空） |
| **团队任务搜 0 条 → 误判"要新建"**（2026-12-25 实测） | `get_task_team_list {title}` 的 title **同样吃不了全角符号**：用户剧名带「，」时用 `cn[:8]` 去搜一定是 0 条。必须先把标点去掉再取前 5 字（如「代嫁那天，我嫁给了…」→ 搜「代嫁那天」），25a 批 4 部本来就有无主 awaiting_review 任务，差点白等 45 分钟分析。 |
| 提交 clip 后本地轮询脚本秒退（active=0） | 2026-12-25 实测：`run25a.py` 15 部全提交成功后第一轮 `active` 就是 0 → 直接 break，任务其实在跑。**提交与轮询拆成两个脚本**（`run*.py` 只认领+clip，`wait*.py` 单独轮询），wait 脚本按 state 里的 taskId 查，出片后写回 `status/outputs/outputIds`。 |
| 想确认 outputCount 是否生效 | `get_task_task_id` 里读 `highlightFragment.clipParams.outputCount`（不是顶层 params）。2026-12-25 实测 30 已生效。 |
| clip 提交后状态不动、clipParams 仍是旧值 | 先查原始报错：**任务名超过 100 字符会被拒**（长英文剧名+中文名很容易超）。`taskName` 截到 ≤100（按空格截断），`put_tool_highlight_fragment_task_id_title` 同步改短，再提交。别误判成团队任务坑 |


## 十四、单批标准作业顺序（2026-12-17 定稿）

一批新剧进来，严格按这个顺序做，别跳步：

1. **定位**：`get_material_drama_options` 用中文剧名匹配（拿 vendor + dramaId）→ REST `/material/list` 拉素材（vendor 必须用清单里的值）→ 按 episode 取前 15 集；`get_material_material_id` 取 URL 下载第一集备用。
2. **找任务**：团队任务列表按剧名搜 → ①无主且 awaiting_review 且 markers>0 → 认领；②failed 且报「执行进程已中断，可直接重试」→ `post_task_task_id_retry`；③无任务 → `post_tool_highlight_fragment` 新建；④markers 空的坏任务 → 弃用重建。
3. **测片尾**：`static_tail.py <第一集> 20` 得 T → 裁剪值 `T − 0.5`（T≤0.5 不裁）。
4. **等分析**：轮询到 `status=awaiting_review` 且 `markers` 非空（卡 90~98% 属正常，25~45 分钟，别重建）。
5. **裁剪 + 剪辑（同一轮，别拆开）**：
   - 后端：`trim_markers(hf, head=0.3, tail=T-0.5, max_ep=15)` → `put_tool_highlight_fragment_task_id_markers` → 立刻 `post_tool_highlight_fragment_task_id_clip`
   - 前端：任务页「批量裁剪」→ 填 0.3 / T−0.5 → 确认裁剪 → 点「开始剪辑」（已出片任务用「重新剪辑→新增一版」）
6. **固定参数**：`outputCount 30`、`durationMin 10`、`durationMax 150`、`startRepeatLimit 2`、`playSpeed 1.15`、`durationFilterManual/startRepeatFilterManual/outputCountFilterManual` 全 true；`clipModeId 2113150205380800512`；模板按语种（见八）。
7. **只轮询不重提**：提交一次后看 `outputs` 涨，别重复提交（会把任务打回 awaiting_review）。
8. **入库**：`outputs_save`（namePrefix=原片-…-SYY-<推送日期>-国内）→ 逐条 `put_material` 把下划线改回空格。
9. **推送**：国内先推 → 等 push 任务 success → 素材库改名「国外」→ 推国外 → 改名改回国内；全程禁 `post_adint_rename`。
10. **核对**：只筛 `-SYY-<date>-` 前缀，条数=该剧输出数，国内/国外标识正确，0 错标；别人的文件不算、不动。
11. **汇报**：按「已入库 → 已推送 → 等什么 → 卡在哪 → 待你定」文字列（见十之二）。

**日期判定**：入库/推送用**平台当天新建的日期目录**（例：12-16 晚上传的剧在 261217 目录，命名就用 261217）。

## 十二之二、配套 skill：e-create-mcp（2026-12-22 易创软件更新）

易创官方给了通用操作包，已装到 `~/.workbuddy/skills/e-create-mcp/`。剪辑任务仍按本 skill 走，但下面三件事改用 e-create-mcp：

1. **登录（不再靠手贴 JWT，2026-12-22 起全自动）**：凭据已固化在 `~/.workbuddy/skills/e-create-mcp/assets/tools/易创/.env`（`EC_BASE=https://ec.adsl.cn/prod-api` + 账号密码）。**token 过期（提示"用户token已失效"）或 401 时，直接跑**：
   ```bash
   python -X utf8 "C:/Users/HP/.workbuddy/skills/e-create-mcp/scripts/refresh_ec_token.py"
   ```
   它会用账号密码换新 JWT 并写回 `ec_probe/token.txt` 和 `~/.workbuddy/mcp.json`（先备份 .bak）。**不要再找用户要 token 或密码**。探活用 `refresh_ec_token.py --check`。
2. **素材上传**：MCP 不暴露二进制上传。用 `python -X utf8 scripts/ec_cli.py upload "<本地文件>" --dir-path "<真实目录路径>" --episode N --drama-name "<剧名>" --tag-name 原片`。**分片上传必须串行（workers=1）**，并发 complete 有死锁坑。
3. **素材库虚拟目录**：`ec_cli.py dir tree --summary` 看树、`dir ensure "<路径>"` 逐级建。比 EjCop 那套 adint 目录更直接。**MCP 也已暴露同名接口**：`get_material_dir_tree` / `post_material_dir` / `post_material_dir_move` / `put_material_dir_dir_id` / `delete_material_dir_dir_ids`，可以直接在 ec_probe 里调，不必迁 CLI。
4. **素材上传已进 MCP**：`post_material_upload_init` / `post_material_upload_complete` / `post_material_upload_abort` / `get_material_upload_material_id` / `post_material_upload_check_duplicates`（分片仍要直连 `POST /material/upload/part` 或走 ec_cli.py upload；**并发 complete 有死锁坑，串行**）。
5. **批量接口（2026-12-22 新增，实用）**：`post_material_batch_rename`（批量改名，入库/推国外主力提速）；`post_tool_highlight_fragment_batch` + `get_tool_highlight_fragment_batch_list/candidates/batch_id` + `delete_tool_highlight_fragment_batch_*`（把多个任务组批次，批次内可 `POST .../tasks/{task_id}/reanalyze` 按参数建任务）；`post_material_api_materials_batch_patch`（素材批量更新）。
6. **MCP 工具总数 367 个（2026-12-22 实测）**，比旧文档多出大量素材/目录/批次/选剧类接口。要用先 `tools/list` 查名，别凭记忆。

CLI 通用参数在最前面：`python -X utf8 scripts/ec_cli.py --base https://ec.adsl.cn/prod-api check`（`--base` 必须在子命令前）。所有输出 JSON，不打印密码/JWT。

## 十三、参考

- 完整参数与字段：`references/api_reference.md`（注意：其中 v1.4 的"平台转下划线是正常行为"已在本文件修正）
- 静帧检测：`scripts/static_tail.py <视频> <秒数>`
