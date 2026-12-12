# 易创高光片段 MCP 接口参考

端点：`https://ec.adsl.cn/prod-api/mcp`
请求头：`Authorization: Bearer <JWT>`、`Content-Type: application/json`、`Accept: application/json, text/event-stream`

MCP 无状态，一次请求一个工具调用；`tools/list` 无需鉴权，验证 token 必须调鉴权工具看返回文本（`用户token已失效`）。

## 一、工具清单（高光剪辑相关）

| 工具 | 用途 |
|---|---|
| `get_system_clipMode_list` | 剪辑模式列表 |
| `get_tool_clip_template_options` | 模板列表（含 texts 槽位） |
| `get_material_drama_options` | 剧名清单（dramaName / vendor / dramaId） |
| `get_material_list` | 素材列表（支持 dramaName / dramaId / beginTime / endTime / name） |
| `post_tool_highlight_fragment` | 新建高光任务 |
| `get_task_task_id` | 任务详情（status / progress / currentStep / highlightFragment） |
| `post_task_task_id_retry` | 失败重试 |
| `put_tool_highlight_fragment_task_id_markers` | 整体替换标记（裁剪注入） |
| `post_tool_highlight_fragment_task_id_plan_preview` | 试算方案（必须显式传 markers+clips） |
| `post_tool_highlight_fragment_task_id_clip` | 开始剪辑 |
| `post_tool_highlight_fragment_task_id_outputs_save` | 成片入库 |
| `get_task_team_list` | 团队任务列表 |
| `get_task_task_id_copy_options` | 复制可行性（available / versions） |
| `post_task_task_id_copy` | 复制任务 |
| `put_task_team_task_id_owner` | 认领/释放/指派团队任务 |
| `get_adint_entries` | 浏览易投网盘目录 |
| `post_adint_push` | 推送素材到易投网盘 |
| `post_material_api_materials_batch_patch` | 批量修订剧集元数据（不改名） |

## 二、任务状态机

```
running(analyze) → awaiting_review → running(clip) → success
                        ↘ failed / cancelled
```

- `currentStep`：`analyze` / `clip` / `uploading`
- 分析完成判据：`status=awaiting_review && markers>0`
- 出片判据：`status=success && outputs.length>0`
- 进度 5% 是平台假象，看 `outputs` 数量增长才准。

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
  markerVersions: [...],
  clipParamVersions: [...]
}
```

- `videoIndex` 1-based，`time` 是集内秒，`globalTime` 是跨集拼接后的全局秒。
- `markers` 整体替换，不是增量；PUT 必须带 `clips` 和 `masks` 原值。

### params（重建 clip 请求时用）
`materials[]`、`clipModeId`、`templateId`、`texts`、`transcriptModel`、`translateEnabled`、`aiSelectMode`、`images`、`stickers`、`endVideoAssetId`

## 四、入库与推送

### outputs_save
```
{task_id, outputIds[], namePrefix?, dirId?, tagIds?, teamIds?, tenantId?}
```
- `namePrefix` 非空 → 按 outputIds 顺序命名 `前缀-1…前缀-N`
- 已保存过的 outputId 再调用：**改名，不新建**（返回 `updated[]` 而非 `saved[]`）
- 返回的 `saved[].materialId` 直接用于推送

### post_adint_push
```
{materialIds[], targetDir, subDir?, appendPusherSuffix?}
```
- `targetDir` 必须已存在，末尾 `/`
- `subDir` 只建一级子目录
- `appendPusherSuffix:false` 保持自定义名不改写
- 返回 `{taskId}`，异步任务，用 `get_task_task_id` 跟踪到 `success/uploading`

### get_adint_entries
```
{path, kinds:"file"|"dir"|"all", pageNum, pageSize}
```
- 不传 `kinds` → 只返回目录（最容易误判为空目录）
- 中文 kinds 值直接 HTTP 422

## 五、命名规范

- 不允许符号，允许空格。剧名部分统一过 `clean_name()`（实现见 SKILL.md）。
- 结构分隔只用 `-`：`<清洗后的任务名>-<日期6位>-<缩写>-<区域>-<编号>`。
- 模板字幕槽位保留英文剧名原文（`!`、`-`、撇号都不改），只对任务名/素材名/文件名清洗。
- 平台不会把空格转下划线；下划线只来自自己在命名源头写错。任务名、`namePrefix`、推送名都要在生成那一刻写空格版。
- 素材一旦入库就不能改：禁止 `put_material` / `post_adint_rename` 事后改名，会把视频改坏。入库后无补救通道。

## 六、错误对照

| 返回 | 含义 | 处理 |
|---|---|---|
| `用户token已失效` | JWT 过期 | 重新取 Admin-Token |
| `合并片拼接失败：集群渲染服务不可用` | 平台渲染集群故障 | 重试一次后纯等待 |
| `任务正在执行中，请等待本轮结束后再复制` | copy available=false | 无主 → 先认领 `put_task_team_task_id_owner{ownerId:自己userId}`，认领失败才新建；别人已认领 → 新建 |
| `HTTP 422`（adint） | kinds 传了中文 | 改 `file/dir/all` |
| 进度长期 5%（clip） | 已渲染任务被重剪 | 放弃该任务，新建重跑 |
