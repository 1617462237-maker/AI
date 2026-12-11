---
name: e-create-highlight-clip
description: 易创(ec.adsl.cn)高光片段批量剪辑技能。走平台 MCP 接口完成「定位素材→团队任务优先（复制/认领/新建）→分析→注入片头片尾裁剪→开始剪辑→入库命名→推送易投网盘国内/国外双目录」全流程。适用"高光片段/废话剪辑/批量剪剧/入库推送/国内国外"等需求。命名一律不含空格。
agent_created: true
version: 1.0
---

# 易创高光片段批量剪辑 (v1.0)

平台：`https://ec.adsl.cn/`，MCP 端点 `https://ec.adsl.cn/prod-api/mcp`（**443 端口，不是 18703**）。
认证：`Authorization: Bearer <JWT>`，`Accept: application/json, text/event-stream`。

## 一、硬规则（违反会返工）

1. **命名一律不能有空格**。任务名、素材库入库前缀、推送文件名，英文剧名内部的空格全部换成下划线，中文直接拼。
   例：`Oops!_The_Mafia_Empire_Bows_to_a_5-Year-Old哎呀！整个黑帮帝国向五岁萌娃低头`
2. **任务名 = 英文剧名 + 中文剧名**，中间不加分隔符；**模板字幕槽位只放英文剧名**，两者绝不混用。
3. **团队任务优先**，顺序是：复制 → 认领 → 新建，逐级降级，不许跳级。
4. **片头/片尾裁剪只能在首次「开始剪辑」之前注入**。已经渲染完的任务再 clip 会卡死在 5%，等于废掉。
5. **进度 5% 是平台显示假象**，实际在渲染。禁止因为卡 5% 就重复提交，多任务同时重试会互相打断，整批 CANCELLED。
6. 只动用户本次点名的剧，绝不碰素材库/网盘里其他人的文件。

## 二、主流程

### 1. 定位素材
```
get_material_drama_options            # 拿全库剧名清单（含 vendor、dramaId）
get_material_list {dramaId, pageNum, pageSize}
```
- 素材库用**中文剧名**入库，一手英文剧名常搜不到，必须先用中文名或 dramaId 匹配。
- 按 `episode` 排序，`materialId` 是字符串雪花 ID，顺序即集号，禁 `Number()`。
- 用户说「15 集」就取 episode 1..15，不要整库。

### 2. 团队任务优先（用户指定的三级降级）
```
get_task_team_list {title:"<中文剧名或英文剧名>", pageNum, pageSize}
```
命中后按顺序：

| 级别 | 动作 | 接口 | 判断 |
|---|---|---|---|
| 1 | 复制任务 | `post_task_task_id_copy {task_id, taskName}` | 先用 `get_task_task_id_copy_options` 查 `available`；true 才复制 |
| 2 | 认领 | `put_task_team_task_id_owner {task_id, ownerId:<自己userId>}` | 复制不可用时，直接认领为已有 |
| 3 | 新建 | `post_tool_highlight_fragment` | 前两级都不可用时走正常流程 |

- 复制不可用的典型返回：`{"available": false, "reason": "任务正在执行中，请等待本轮结束后再复制"}`。
- 认领就是把 `ownerId` 改成自己（超管可强制接管），这是用户指定的第二优先级，不要因为"任务属于别人"就跳过。
- 认领后任务名仍要按命名规范重设，别沿用原标题。
- 只有前两级都不可用（复制 available=false 且认领报错/任务不存在）才走新建。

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
| 模板 | 英文：`2120070209343934464`「英文后续免费看」；印尼语：`2130933288644661248`「印尼语-syy」 |
| 字幕槽位 | 英文模板 index 1（anchor bottom-center，原标题 `juming`）；印尼语模板 index 2 |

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

### 8. 入库命名
```
post_tool_highlight_fragment_task_id_outputs_save {task_id, outputIds, namePrefix}
```
- `namePrefix = <任务名>-<日期6位>-<缩写>-<区域>`，例 `…-261211-SYY-国内`
- 平台自动追加 `-1、-2…`，顺序按 `outputIds`。
- 返回 `saved[]` 含 `materialId`，直接拿这个推网盘，**不要按名称反查**（长中文名搜不到）。

### 9. 推送易投网盘
```
get_adint_entries {path, kinds:"file", pageNum, pageSize}
post_adint_push {materialIds, targetDir, appendPusherSuffix:false}
```
- `targetDir` 必须是已存在的目录，末尾带 `/`。
- `subDir` 只在需要新建一级子目录时用；目录已存在就直接指过去。
- `appendPusherSuffix:false` —— 用户自定义命名不做任何改写。
- 推送是异步任务，返回 `taskId`，用 `get_task_task_id` 查，`status=success / step=uploading` 即完成。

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
| `get_adint_entries` 明明有文件却 total 0 | 不传 `kinds` 默认只列目录 | 传 `kinds:"file"`；只认 `file/dir/all`，中文值 422 |
| `get_material_list` 按长中文名搜 0 条 | 检索字段不等长名 | 改 `dramaId`，或用 `outputs_save` 返回的 materialId |
| `plan_preview` 返回 0 方案 | 未显式传 markers/clips | 补传再试算 |
| 重新 clip 卡 5% | success 后再 clip 的已知缺陷 | 新建任务重头跑 |
| 任务名入库后空格变下划线 | 平台自动转换 | 直接按无空格命名，别依赖转换 |
| 群集渲染全批 CANCELLED | 多任务同时重试互相打断 | 重试一次后纯等待 |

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
