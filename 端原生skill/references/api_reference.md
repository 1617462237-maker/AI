# 端原生skill 接口参考（易创 MCP + 易投网盘 + 建目录）

端点：`https://ec.adsl.cn/prod-api/mcp`
请求头：`Authorization: Bearer <JWT>`、`Content-Type: application/json`、`Accept: application/json, text/event-stream`

MCP 无状态，一次请求一个工具调用；`tools/list` 无需鉴权，验证 token 要调鉴权工具看返回文本（`用户token已失效`）。

## 一、工具清单（端原生用到的）

| 工具 | 用途 |
|---|---|
| `get_material_drama_options` | 剧名清单（dramaName / vendor / dramaId） |
| `get_material_list` | 素材列表（按 dramaId 筛选失效，走 REST） |
| `post_tool_highlight_fragment` | 新建高光任务 |
| `get_task_task_id` | 任务详情（status / progress / currentStep / highlightFragment） |
| `post_task_task_id_retry` | 失败重试 |
| `put_tool_highlight_fragment_task_id_markers` | 整体替换标记（裁剪注入） |
| `put_tool_highlight_fragment_task_id_title` | 改任务名（参数 `taskName`） |
| `post_tool_highlight_fragment_task_id_clip` | 开始剪辑 / 重新剪辑 |
| `post_tool_highlight_fragment_task_id_outputs_save` | 成片入库 |
| `get_task_team_list` | 团队任务列表 |
| `get_task_task_id_copy_options` / `post_task_task_id_copy` | 复制可行性 / 复制任务 |
| `put_task_team_task_id_owner` | 认领 / 释放团队任务（必须带 `ownerId`） |
| `get_adint_entries` | 浏览易投网盘（`kinds: file/dir/all`，pageSize ≤100） |
| `post_adint_push` | 推送素材到易投网盘 |
| `put_material` / `get_material_material_id` | 改素材库名 / 读 version |
| `get_material_dir_tree` / `post_material_dir` | 素材库目录（不用于网盘剧目录） |

**端原生不用**：`post_adint_rename`（会改坏网盘视频，禁止）、区域改名回滚整套。

## 二、任务状态机

```
running(analyze) → awaiting_review → running(clip) → success
                        ↘ failed / cancelled
```

- `currentStep`：`analyze` / `clip` / `uploading`
- 分析完成判据：`status=awaiting_review && markers>0`（卡 90~98% 属正常）
- 出片判据：`status=success && outputs.length>0`；进度 5% 是假象，看 outputs 数量。

## 三、关键结构

### highlightFragment
```
{
  markers: [{type:"start"|"end", videoIndex:1..N, time, globalTime, source, score, reason}],
  clips:   [{videoIndex, start, end}],
  masks:   ...,
  episodes:[{videoIndex, duration, ...}],
  clipParams: {durationMin, durationMax, startRepeatLimit, outputCount, playSpeed, ...},
  outputs: [{outputId, materialId, materialName, durationMs, saved, expired, resultUrl, coverUrl, subtitleUrl}],
  mergedDuration,
  markerVersions, clipParamVersions
}
```

- `videoIndex` 1-based；`time` 集内秒、`globalTime` 全局秒。
- `markers` 整体替换；PUT 必须带 `clips` 和 `masks` 原值。

### clip 请求参数
`materials[]`（= 任务 `params.materials` 原文那批，全传）、`clipModeId`、`templateId`、`texts`、`transcriptModel`、`translateEnabled`、`aiSelectMode`、`images`、`stickers`、`endVideoAssetId`。

端原生固定值：
```
clipModeId: "2113150205380800512"
durationMin: 10, durationMax: 150
startRepeatLimit: 2, outputCount: 80, playSpeed: 1.15
durationFilterManual: true, startRepeatFilterManual: true, outputCountFilterManual: true
```

## 四、入库与推送

### outputs_save
```
{task_id, outputIds[], namePrefix?, dirId?, tagIds?, teamIds?, tenantId?}
```
- `namePrefix` 非空 → 按 outputIds 顺序命名 `前缀-1…前缀-N`
- 已保存过的 outputId 再调：**改名不新建**（返回 `updated[]`）
- 返回 `saved[].materialId` 直接用于推送
- **平台把空格转下划线**（实测），入库后必须逐条 `put_material` 改回空格版；`put_material` 只改 name，视频 URL 不变、不改坏

### put_material
```
{materialId, version, name}
```
- `version` 用 `get_material_material_id` 回显值
- 素材名/任务名里的中文剧名一律不要，端原生只用外文剧名

### post_adint_push
```
{materialIds[], targetDir, subDir?, appendPusherSuffix?}
```
- `targetDir` 必须已存在、末尾 `/`
- `appendPusherSuffix:false` 保持自定义名
- 返回 `{taskId}` 异步任务 → `get_task_task_id` 轮询到 `success`
- `subDir` 只建一级子目录；端原生**不用** `subDir`

### get_adint_entries
```
{path, kinds:"file"|"dir"|"all", pageNum, pageSize}
```
- 不传 `kinds` → 只返回目录，最容易误判空目录
- 中文 kinds 直接 HTTP 422

### post_adint_rename（禁用）
推送后改名会导致网盘视频打不开。端原生不需要它。

## 五、建目录（易投 adinte）

MCP 没有建目录工具，必须走 `ejcop-asset-upload` 的脚本（浏览器 + adinte 登录态）：

```
python C:/Users/HP/.workbuddy/skills/ejcop-asset-upload/scripts/ejcop.py mkdramas \
  --parent "/海外漫剧/端原生原片/<供应商>/<日期>AI" \
  --names names.json --subs "" [--dry-run]
```

- `--subs ""` → 不建子目录（端原生不要国内/国外）
- 已存在同名目录自动跳过（`skipped`）
- 输出 JSON：`total / ok / created / skipped / report[]`
- 接口：`POST /prod-api/assets/drive/directories {targetParentId, name}`（浏览器内 fetch，cookie 登录）
- 前置：浏览器 agent 在跑 + profile `C:/Users/HP/.browser_profiles/adinte` 已登录；未登录停下问用户

## 六、命名规范（端原生）

- 任务名 `AI剪-<外文剧名>-SYY-<日期>`（≤100 字符，超了按空格截断）
- 文件名 `AI剪-<外文剧名>-SYY-<日期>-<序号>`
- 网盘剧目录 `<外文剧名>` 原文
- 分隔只用 `-`；空格用真空格；**不用下划线、不加语种前缀、不出现中文剧名、不出现国内/国外**
- 模板字幕槽位保留剧名原文（`!`、撇号、`&` 都不改），只对任务名/素材名/文件名清洗

## 七、错误对照

| 返回 | 含义 | 处理 |
|---|---|---|
| `用户token已失效` | JWT 过期（7 天） | 重新登录取 Admin-Token，写 token.txt + mcp.json |
| `任务标记（markers）已损坏，请重新分析` | markers 空 | 弃用任务，新建重跑 |
| `原片与本次分析使用的视频不一致` | clip 的 materialIds 换了 | 用任务 `params.materials` 原批 |
| `合并片拼接失败：集群渲染服务不可用` | 渲染集群故障 | 重提交一次 |
| `任务正在执行中` | 别人/自己上一轮 running | 不抢，新建 |
| `HTTP 422`（adint） | kinds 传中文 | 改 `file/dir/all` |
| clip 提交后无变化 | taskName 超 100 字符 | 截断后重试 |
| 推送后视频打不开 | 误用 `post_adint_rename` | 禁用；重新推正确目录 |
