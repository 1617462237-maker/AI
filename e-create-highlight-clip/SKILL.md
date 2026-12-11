---
name: e-create-highlight-clip
description: 易创(ec.adsl.cn)高光片段批量剪辑技能。走平台 MCP 接口完成「定位素材→团队任务优先（无主可认领；已被别人认领则复制后重头跑）→分析→注入片头片尾裁剪→开始剪辑→入库命名→推送易投网盘国内/国外双目录」全流程。适用"高光片段/废话剪辑/批量剪剧/入库推送/国内国外"等需求。命名规则：不允许符号和下划线，允许空格；英语剧片尾静帧 ≤0.5 秒（西语剧不处理）。模板按语种选：英文/西语/印尼语各一套，剧名槽位各不相同。
agent_created: true
version: 1.3
---

# 易创高光片段批量剪辑 (v1.3)

平台：`https://ec.adsl.cn/`，MCP 端点 `https://ec.adsl.cn/prod-api/mcp`（**443 端口，不是 18703**）。
认证：`Authorization: Bearer <JWT>`，`Accept: application/json, text/event-stream`。

## 一、硬规则（违反会返工）

1. **命名不允许符号，允许空格**。任务名、素材库入库前缀、推送文件名都走 `clean_name()` 清洗：除中文/英文/数字/空格以外的字符一律变空格，中英相邻处补一个空格，连续空格压成一个。
   例：`Oops! The Mafia Empire Bows to a 5-Year-Old` + `哎呀！整个黑帮帝国向五岁萌娃低头`
   → `Oops The Mafia Empire Bows to a 5 Year Old 哎呀 整个黑帮帝国向五岁萌娃低头`
   **下划线 `_` 同样不允许**（2026-12-11 用户明确要求）。平台 `outputs_save` 会把空格自动写成下划线，所以入库、推送之后必须补一遍改名，把英文部分的 `_` 全部换回空格（做法见第 8、9 步）。结构分隔符只允许 `-`（任务名/日期/缩写/区域/编号之间）。
2. **任务名 = 该剧对白语种剧名 + 中文剧名**，中间用一个空格分隔（英语剧就是英文+中文，西语剧就是西语+中文，没有中文名就只用该语种名）；**模板剧名字幕槽位只放该剧对白语种的剧名原文**（`!`、`-` 等保持原样，视频里的字幕不能清洗），两者绝不混用。西语剧的字幕绝不填英文名。
3. **团队任务优先看归属**（2026-12-11 定版）：任务无主 → 认领或复制都行；**任务已被别人认领 → 不认领、不抢，直接复制并重新从头分析**；复制也不可用且已被别人认领 → 新建。详见第二节。
4. **片头/片尾裁剪只能在首次「开始剪辑」之前注入**。已经渲染完的任务再 clip 会卡死在 5%，等于废掉。
5. **进度 5% 是平台显示假象**，实际在渲染。禁止因为卡 5% 就重复提交，多任务同时重试会互相打断，整批 CANCELLED。
6. 只动用户本次点名的剧，绝不碰素材库/网盘里其他人的文件。

### 命名清洗实现

```python
import re

def clean_name(s: str) -> str:
    """去符号留空格：中文/英文/数字/空格以外的字符全变空格，中英边界补空格，撇号直接删"""
    s = s.replace("'", "").replace("\u2019", "")          # 撇号删掉，避免 Wife's → Wife s 断词
    s = re.sub(r"[^\u4e00-\u9fffa-zA-Z0-9 ]+", " ", s)     # 其余符号一律变空格
    s = re.sub(r"([a-zA-Z0-9])([\u4e00-\u9fff])", r"\1 \2", s)
    s = re.sub(r"([\u4e00-\u9fff])([a-zA-Z0-9])", r"\1 \2", s)
    return re.sub(r" +", " ", s).strip()
```

实测样例：
| 原始 | 清洗后 |
|---|---|
| `Oops! The Mafia Empire Bows to a 5-Year-Old` + `哎呀！整个黑帮帝国向五岁萌娃低头` | `Oops The Mafia Empire Bows to a 5 Year Old 哎呀 整个黑帮帝国向五岁萌娃低头` |
| `Behind the Second Door My Wife's Affair` | `Behind the Second Door My Wifes Affair` |
| `Dari Lumpur Aku Bangkit dan Melawan` + `被养父母背叛我从泥潭崛起-印尼语` | `Dari Lumpur Aku Bangkit dan Melawan 被养父母背叛我从泥潭崛起 印尼语` |

- 平台入库/建任务时可能把空格自动转成下划线，这是平台行为，不手动写下划线。
- 中文剧名里的 `！`、`，`、`、` 同样清洗掉，不要保留全角标点。

## 二、主流程

### 1. 定位素材
```
get_material_drama_options            # 拿全库剧名清单（含 vendor、dramaId）
get_material_list {dramaId, pageNum, pageSize}
```
- 素材库用**中文剧名**入库，一手英文剧名常搜不到，必须先用中文名或 dramaId 匹配。
- 按 `episode` 排序，`materialId` 是字符串雪花 ID，顺序即集号，禁 `Number()`。
- 用户说「15 集」就取 episode 1..15，不要整库。

### 2. 团队任务优先（2026-12-11 用户定版）
```
get_task_team_list {title:"<中文剧名或英文剧名>", pageNum, pageSize}
```
先看命中任务的 `ownerId` 再决定动作：

| 情形 | 动作 | 接口 |
|---|---|---|
| 无主（ownerId 为 null） | 认领或复制都行，认领最省时间 | `put_task_team_task_id_owner {task_id, ownerId:<自己userId>}` |
| **别人已认领（ownerId 不是自己）** | **不认领、不抢，直接复制，然后重新从头跑**（重跑分析拿全新标记） | `post_task_task_id_copy` → `post_tool_highlight_fragment_task_id_analyze` |
| 复制不可用（`available:false`）且任务无主 | 认领 | 同上 |
| 复制不可用且已被别人认领 | 新建 | `post_tool_highlight_fragment` |

- 别人已认领时**禁止认领**（用户明确要求）：认领等于抢别人正在干的活，直接复制一份干净的从头跑。
- 复制后"重头跑"= 丢掉继承来的标记，用 `post_tool_highlight_fragment_task_id_analyze` 按本次要的集数重新分析，再注入裁剪、剪辑。
- 复制不可用的典型返回：`{"available": false, "reason": "任务正在执行中，请等待本轮结束后再复制"}`。
- **复制的硬限制（2026-12-11 实测）**：副本继承源任务的**整套素材**，剪辑时 `materialIds` 必须与源任务分析时那批完全一致，少一集就报 `原片与本次分析使用的视频不一致（分析结果的时间轴是按当时那批视频算的），请换回原来的参考视频；如需换片请新建任务重新分析`。
  → 只要保留副本，`materialIds` 就得传**全部**素材；只剪前 15 集的做法是把 16 集以后的标记删掉，素材照样全传，出片自然只有前面几集的内容。
  → 非要严格 15 集素材入任务，就新建任务重新分析。
- 认领不要求任务空闲、不要求 status 是 failed/awaiting_review；无主任务在跑也能接管。
- **违规案例（2026-12-11 实际踩过）**：团队任务 copy 返回 `available=false`，我直接判定"不可用"去新建任务，被用户纠正。无主时正确顺序是 `available=false` → 认领 → 认领报错/无权限 → 才新建。

### 3. 新建任务
```
post_tool_highlight_fragment {
  taskName, materialIds, clipModeId, templateId, texts,
  translateEnabled: true, aiSelectMode: "auto",
  durationMin, durationMax, startRepeatLimit, outputCount, playSpeed,
  images: [], stickers: []
}
```
默认口径（用户常用）：

| 参数 | 值 |
|---|---|
| 集数 | 前 15 集 |
| durationMin / durationMax | 10 / 120 |
| startRepeatLimit | 2 |
| outputCount | 0（= 全量，不必填数字） |
| playSpeed | 1.2 |
| clipModeId | `2113150205380800512`（高光剧情分类-废话剪辑） |
| 模板 / 字幕槽位 | 按语种查下表，**槽位 index 各语种不同，绝对不能照搬** |

### 3.1 模板与剧名字幕槽位（按语种，2026-12-11 核对）

| 语种 | templateId | 模板名 | 剧名字幕槽位 | 片尾卡 |
|---|---|---|---|---|
| 英语 | `2120070209343934464` | 英文后续免费看 | **index 1**（bottom-center，原标题 `juming`） | 有 `2120069275830276096` |
| 英语（无片尾卡） | `2131286227569627136` | 英文后续免费看 无片尾卡 | index 1 | 无 |
| **西语（国外）** | `2130118922315313152` | **西语-syy-国外** | **index 0**（bottom-center，原标题 `《剧名》`） | 有 `2124065115760156672` |
| 西语（国内） | `2130111249410764800` | 西语模板-syy-国内 | index 2（top-center，原标题 `剧名`） | 有 `2130111780350930944` |
| 印尼语 | `2130933288644661248` | 印尼语-syy | index 2（top-center，原标题 `剧名`） | 有 `2110981319919763456` |

西语注意事项：
- **用户给定口径：西语剧一律用 `2130118922315313152`「西语-syy-国外」**，剧名填到「剧名字幕」这个槽位——即 index 0、屏幕底部居中那行 `《剧名》`。
- 填剧名**只填正文，不带 `《》`**：占位符里的书名号只是槽位标识，中文书名号出现在西语画面里不合规。
- 西语国外模板的 CTA 两条 `Haz clic para ver los próximos episodios gratis.` / `¡Mira cualquier serie corta que quieras!` 是内置的，**原样保留，不要翻译、不要改位置**。
- 国外版与国内版字幕布局相反（国外剧名在底部、国内剧名在顶部），跨版本改模板时必须重新查槽位，按 index 硬编码会填错行。
- **西语剧不处理片尾卡**（2026-12-11 用户明确「不需要理会」）：直接用原模板 `2130118922315313152`，不建无片尾卡版本、不做片尾静帧检测、不因静帧重跑。片尾 ≤0.5 秒这条只对英语剧执行。

- `texts` 要清掉平台内部字段（以 `_` 开头的键），直接回传会报校验错。
- 模板槽位替换只改 `content`，不动 anchor / 字号 / 时长。

### 4. 等分析（约 15 分钟）
```
get_task_task_id {task_id}
```
状态链：`running(analyze 0→90%)` → `awaiting_review(100%, markers>0)`。
- 只读轮询，30 秒一次，别在分析阶段重复创建任务。
- 分析失败常见 `合并片拼接失败：集群渲染服务不可用`，属平台侧；重试一次，不行就等。

### 5. 注入裁剪（首次 clip 前，必须做）
```
put_tool_highlight_fragment_task_id_markers {task_id, markers, clips, masks}
```
口径：
- 片头 `head`：`start.time < head` 的标记抬到 `head`（用户常给 0.2 秒）
- 片尾 `tail`：`end.time > 该集时长 - tail` 的标记回退到 `该集时长 - tail`（用户常给 1.5 秒）
- 同时按同样差值修正 `globalTime`。
- 改完做配对校验：若某段裁剪后长度 ≤0.05 秒，说明这段被裁废了，要成对删掉，不能只删一头。
- 先干跑打印命中清单，确认影响面再 `--apply`。

### 6. 开始剪辑
```
post_tool_highlight_fragment_task_id_clip {
  task_id, taskName, materialIds, clipModeId, templateId,
  translateEnabled, aiSelectMode, texts, images, stickers,
  durationMin, durationMax, startRepeatLimit, outputCount, playSpeed,
  durationFilterManual, startRepeatFilterManual, outputCountFilterManual
}
```
保持与创建时同一套参数，否则成片规格会漂。

### 7. 等出片
`running(clip 5%→48%)` → `success 100%`。单剧约 5～10 分钟，批量排队时更久。
**卡 5% 时不要重试**，看 `outputs` 数量从 0 涨没涨才是真信号。

判断「正常渲染」还是「平台堵了」：`get_task_team_list` 看别人同时在跑的剪辑任务——2026-12-11 14:00 那次 4 条不同用户的任务全卡 5%，平台最后一条成功出片停在 12:43，说明渲染集群堵了约 2 小时；这种只能等，我们的任务 14:52 自己从 5% 跳到 45→100%，全程 52 分钟。**集群堵的时候盲目重试或新建只会更糟。**

### 7.5 片尾静帧（只针对英语剧；西语剧不处理）

**适用范围**：本节只对英语剧执行。**西语剧按用户 2026-12-11 口径「不需要理会」——原模板直接用，不建无片尾卡版本、不检测、不重跑。**

**根因不是原片结尾，是模板片尾卡**：英文模板 `2120070209343934464` 绑了片尾素材 `2120069275830276096`（`后续免费看`，3.11 秒，后 2.1 秒是静止画面），每条成片都被追加这一段。西语国外模板 `2130118922315313152` 同样绑了片尾卡 `2124065115760156672`（事实如此，但西语不处理）。实测同剧任意两条成片（国内-2 / 国内-3）尾部逐帧差异曲线**完全一致**，证明是平台追加的公共素材，跟剪辑内容无关。所以：
- **改 end 标记的"片尾 1.5 秒裁剪"碰不到它**，裁得再狠，静帧照样留着。
- 平台没有成片裁剪/回传通道（`post_material_upload_init` 只给 materialId + partSize，没有分片地址，无法把裁过的文件传回素材库），所以"保留片尾卡但裁到 0.5 秒"自动化做不到，只能人工在网页端处理。

**能自动化的解法**：用不带片尾卡的模板。已建个人模板 `2131286227569627136`「英文后续免费看 无片尾卡」（texts 与英文模板一致，`endVideoAssetId=null`），剪辑时 `templateId` 指它，成片结尾就没有这段静帧。

**检测口径（每部剧只测第一条成片）**：
```bash
# 结尾静帧时长：取成片尾部，逐帧 32x18 灰度差异 <2.0 视为静止
python static_tail.py <成片.mp4> 15
```
- 静帧 >0.5 秒且来自片尾卡 → 换无片尾卡模板重跑（**仅英语剧**；西语剧跳过本步）。
- 原片本身结尾就是静止画面（源片复检）→ 按用户口径把该集 end 标记回退（如停 3 秒就按片尾 2.5 秒裁），没有停留不处理。

### 8. 入库命名
```
post_tool_highlight_fragment_task_id_outputs_save {task_id, outputIds, namePrefix}
```
- `namePrefix = <清洗后的任务名>-<日期6位>-<缩写>-<区域>`，例 `…-261211-SYY-国内`
- 剧名部分必须先过 `clean_name()`；`-` 只作结构分隔符（任务名/日期/缩写/区域/编号之间），不要出现在剧名内部。
- 平台自动追加 `-1、-2…`，顺序按 `outputIds`。
- 返回 `saved[]` 含 `materialId`，直接拿这个推网盘，**不要按名称反查**（长中文名搜不到）。
- **入库后必做改名（去下划线）**：`outputs_save` 会把英文部分的空格写成 `_`，逐条 `put_material {materialId, version, name:<空格版>}` 改回来（`version` 用 `get_material_material_id` 回显的值，乐观锁）。`put_material` 不转下划线，改完就是最终名。

### 9. 推送易投网盘
```
get_adint_entries {path, kinds:"file", pageNum, pageSize}
post_adint_push {materialIds, targetDir, appendPusherSuffix:false}
```
- `targetDir` 必须是已存在的目录，末尾带 `/`。
- `subDir` 只在需要新建一级子目录时用；目录已存在就直接指过去。
- `appendPusherSuffix:false` —— 用户自定义命名不做任何改写。
- 推送是异步任务，返回 `taskId`，用 `get_task_task_id` 查，`status=success / step=uploading` 即完成。
- **推送后复核并改名去下划线**：`get_adint_entries {kinds:"file"}` 列出目标目录，只挑本批带缩写（如 `SYY`）且含 `_` 的文件，逐条 `post_adint_rename {userFileId, newName:<空格版>}`。`post_adint_rename` 保留空格，改名后网盘文件名即达标。他人文件一律不动。

### 10. 双区域（国内 + 国外）
用户要的通常是一套成片推两个目录：

```
/海外漫剧/<分组>/<日期6位>/<剧名文件夹>/国内/
/海外漫剧/<分组>/<日期6位>/<剧名文件夹>/国外/
```

**关键坑**：平台**没有素材复制接口**。`outputs_save` 对已保存的 outputId 再传新 `namePrefix`，返回的是 `updated`（改名），不会新建副本。所以：
- 想要素材库真有两份记录 → 只能新建任务重跑一遍拿第二套 outputId。
- 只想网盘两边都有文件 → 改名 → 推国外 → 改回国内名，网盘文件已落地不受影响，但素材库只留一份记录。**必须先跟用户讲清楚这个取舍。**

## 三、接口坑速查

| 现象 | 真因 | 处理 |
|---|---|---|
| `get_material_list` 传 `dramaId`/`dramas`/`dramaName` 都返回全库 | MCP 工具把筛选条件丢了（`keyword` 能用，`dramaName` 能筛但常 0 命中） | 直接打 REST：`GET /prod-api/material/list?dramas=<urlencode(json数组)>&pageNum=1&pageSize=100`，返回包在 `data.rows`，筛选正常 |
| 复制任务剪辑报「原片与本次分析使用的视频不一致」 | 副本的素材集不可改，clip 的 `materialIds` 必须与源分析那批完全一致 | 集数不同就别复制，新建重跑 |
| `get_adint_entries` 明明有文件却 total 0 | 不传 `kinds` 默认只列目录 | 传 `kinds:"file"`；只认 `file/dir/all`，中文值 422 |
| `get_material_list` 按长中文名搜 0 条 | 检索字段不等长名 | 改 `dramaId`，或用 `outputs_save` 返回的 materialId |
| `plan_preview` 返回 0 方案 | 未显式传 markers/clips | 补传再试算 |
| 重新 clip 卡 5% | success 后再 clip 的已知缺陷 | 新建任务重头跑 |
| 任务名/素材名里的空格变成下划线 | `outputs_save` 把空格写成 `_`，平台行为 | 入库后用 `put_material` 改回空格版，推送后用 `post_adint_rename` 再改；**下划线不允许留在成品名里** |
| 名字里带 `!` `！` `，` 等标点 | 违反命名规范 | 过 `clean_name()`，符号一律换空格 |
| 群集渲染全批 CANCELLED | 多任务同时重试互相打断 | 重试一次后纯等待 |
| 西语剧剧名填到英文模板的 `juming` 槽位 | 没按语种换模板/槽位 | 西语用 `2130118922315313152`「西语-syy-国外」，剧名进 index 0「剧名字幕」（`《剧名》`），只填正文不带书名号 |
| 西语模板 index 0 被误改 | 把 CTA 当成剧名槽位 | 西语国外版 index 0 是剧名，index 1/2 是内置西语 CTA，一律不动；国内版反过来，剧名在 index 2 |

## 四、交付汇报口径

不用表格、不写交付清单 md，直接在对话里报：
- 任务名 / 任务 ID / 状态
- 成片条数 + 时长区间（必须落在 durationMin～durationMax 内）
- 国内目录 N 个（编号 1..N 连续）、国外目录 N 个
- 目录里他人文件数量，明确说明未触碰
- 素材库记录数与命名，若只有一份要说明原因

## 五、参考

- 完整参数与字段：`references/api_reference.md`
- 同平台另一个技能：`e-create-video-replica`（复刻换人，认证方式一致）
