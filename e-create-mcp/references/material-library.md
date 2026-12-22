# 易创素材库接口契约（虚拟目录 / 分片上传 / 查询 / 标签团队）

Base：`http://192.168.10.200:18703/prod-api`（本环境默认；生产走 HTTPS）。所有请求带 `Authorization: Bearer <JWT>`（由 `POST /agent/login` 换取，见 `agent-login.md`）与可选 `X-Agent-Session`。

响应信封：成功 HTTP 200 `{code:200, msg, data/rows, success:true, time}`；业务失败 HTTP 200 `{code: (~500/WARN), msg, success:false}`；401 重登一次；429 按 `Retry-After`；422 为 FastAPI 校验错误（DTO 字段 camelCase，`alias_generator=to_camel`）。

## 1. 当前用户 `GET /getInfo`

顶层 `{permissions, roles, user:{userId, userName, nickName, tenantId, roleLevel, ...}, tenantId, roleLevel}`。`user.userId` 用于在目录树里定位个人归属合成节点。

## 2. 素材库虚拟目录

### 2.1 目录树 `GET /material/dir/tree`

`data: {totalCount, nodes}`。层级：

```text
tenant root
 └─ personal_group / team_group (/ shared_group)      分组节点
     └─ 合成归属节点：{ id: "root:personal:<uid>" | "root:team:<tid>",
                        ownerType: "personal" | "team", ownerId: "<uid|tid>",
                        materialId: null }              ← 不能直接当上传目录
         └─ 真实目录节点：{ id: "<dirId>", materialId: "<dirId>", name, children: [...] }
```

- 归属判定：`materialId is None and ownerType == "team" and ownerId == team_id` → 团队分区；`materialId is None and ownerType == "personal" and ownerId == <me.userId>` → 个人分区。
- 真实目录以 `materialId` 非空为准，`id` 与 `materialId` 同值（字符串形式）。
- 客户端 `ensure_dir_path(parts, team_ids, tenant_id, create=True)`：在归属节点下逐级按 `name` 查找真实目录，缺失则创建（首层 `parentId` 不传）。

### 2.2 新建目录 `POST /material/dir`

请求体 `{name, parentId?, tenantId?, teamIds?}` → `data.dirId`（字符串）。

约束：
- `teamIds` 为空数组/不传 = 个人目录；非空只能包含 1 个团队。
- 父目录的归属必须与 `teamIds` 一致（不能在团队目录下建个人目录）。
- 同级不可重名。

### 2.3 其他写操作（破坏性，先向用户确认）

| 操作 | 接口 |
|---|---|
| 重命名/换父 | `PUT /material/dir/{dir_id}` |
| 移动素材 | `POST /material/dir/move` |
| 删除目录 | `DELETE /material/dir/{dir_ids}` |

## 3. 分片上传

### 3.1 初始化 `POST /material/upload/init`

```json
{
  "name": "原片-剧目-261221-国外-1.mp4",
  "size": 12345678,
  "dirId": "2101...",
  "dramaName": "中文剧名",
  "episode": 1,
  "tagIds": [2101875716473901056],
  "teamIds": [],
  "tenantId": 100,
  "contentMd5": "32位小写hex",
  "confirmedDuplicate": false
}
```

返回 `data: {materialId, partSize, uploadedParts, name, size}`。

- `teamIds` 为空 = 个人素材；非空与目标目录归属保持一致（团队素材写 `mat_material_team_rel`）。
- `dramaName`：手输新剧只传 `dramaName`；关联已有剧目时可由平台按剧名匹配。
- `episode`：由调用方从文件名提取后传入。
- `tagIds`：只传**叶子标签** id（`GET /system/tag/tree` 解析）；complete 时服务端展开父链落库。种子标签「原片」= `2101875716473901056`（不要硬编码，按名称解析更稳妥）。
- `contentMd5`：32 位小写 hex，用于秒传/查重提示。
- 带 `materialId` 可恢复 24h 内的上传会话（未命中报会话失效）。
- `partSize` 默认 8MB（8388608），以服务端返回为准。

### 3.2 上传分片 `POST /material/upload/part`

`multipart/form-data` 字段：`materialId`、`partNumber`（从 1 开始）、`file`。

- 非末片**必须恰好** `partSize` 字节；末片必须恰好剩余字节数；分片号连续。
- 返回 `data: {partNumber, etag}`。
- 可重试网络抖动，但业务 4xx/校验错误不重试。

### 3.3 完成 `POST /material/upload/complete`

体 `{materialId}` → `data: {materialId}`（msg「上传成功」）。complete 创建 `mat_material` 行，视频类素材会异步生成缩略图/探测元数据。

**并发 complete 已知死锁**：`INSERT INTO mat_material_team_rel` 的 gap lock 在 4 并发下常导致 3 个失败 → **上传串行（workers=1）**。

### 3.4 辅助接口

| 接口 | 作用 |
|---|---|
| `GET /material/upload/{material_id}` | 查会话与已传分片（断点续传时可跳过 `uploadedParts`） |
| `POST /material/upload/abort` `{materialId}` | 放弃上传并清理 OBS 分片（best effort） |
| `POST /material/upload/check-duplicates` `{contentMd5, tenantId?, pageNum, pageSize}` | 只读查重提示，不阻断上传；确认要传时 init 带 `confirmedDuplicate: true` |

## 4. 素材查询

### 4.1 列表 `GET /material/list`

Query 参数（camelCase）：`dirId`（**递归包含子孙目录**）、`parentId`（仅直接子级）、`dirUnfiled`、`scope`、`teamId`、`userId`、`tenantId`、`name`/`keyword`、`materialType`、`pageNum`、`pageSize`、`isPage` 等。

返回 `data: {rows, pageNum, pageSize, total, hasNext, matchInfo}`。`client.list_materials(dir_id=..., name=..., material_type=...)` 自动翻页。

### 4.2 详情 `GET /material/{material_id}`

`data: MaterialDetailVO`：`materialId, name, fileSize, episode, vendor, dramaName, dirId, dirName, dirPath, contentMd5, durationMs, width, height, tags, teams, teamIds, url, ...`。大整数在 JSON 中为**字符串**，比较时统一 `str()`。

### 4.3 核验约定

上传后调 `client.verify_material(material_id, expected_name, expected_size, expected_dir_id, expected_episode, expected_drama_name)`，任一不一致抛 `ECreateError(stage="verify")`。批量上传完成后应再按 `dirId` 列一次素材目录，核对每个期望文件都存在且大小一致。

## 5. 标签 / 团队

- `GET /system/tag/tree`（登录即可）→ `data: [TagTreeVO]`，节点 `{id, label, parentId, tagType, tenantId, children}`。只挂叶子标签。`client.resolve_tag_ids(names)` 按名称找叶子 id，返回 `(ids, missing_names)`。
- `GET /system/team/teamOptions` → `data: [TeamOptionVO]`，`{teamId, teamName, tenantId, member}`。用于配置可写团队目录/团队素材，并校验账号是否有该团队权限。

## 6. 客户端速查（`scripts/ecreate_client.py`）

| 方法 | 对应接口 |
|---|---|
| `login()` | `POST /agent/login`（内存 JWT；失败不重试；429 等一次） |
| `request(method, path, params, body)` | 通用业务接口（校验 `success/code`，401 重登一次） |
| `mcp_call / mcp_tools_list / mcp_tool_call / mcp_tool_blocks` | MCP JSON-RPC |
| `get_me()` | `GET /getInfo` |
| `get_dir_tree(recycle=False)` / `ensure_dir_path(parts, team_ids, tenant_id, create=True)` | `GET /material/dir/tree` / `POST /material/dir` |
| `list_materials(dir_id, material_type, name, page_size)` / `get_material(id)` | `GET /material/list` / `GET /material/{id}` |
| `get_tag_tree()` / `resolve_tag_ids(names)` / `list_team_options()` | `GET /system/tag/tree` / `GET /system/team/teamOptions` |
| `check_duplicates(md5, tenant_id)` | `POST /material/upload/check-duplicates` |
| `init_upload(...)` / `upload_part(...)` / `complete_upload(id)` / `get_upload_status(id)` / `abort_upload(id)` | 上传四步 |
| `upload_file(path, dir_id, drama_name, episode, team_ids, tag_ids, tenant_id, timeout_seconds)` | 完整分片上传（自动续传 `uploadedParts`、失败 abort、分片网络重试 2 次） |
| `verify_material(id, expected_*)` | 上传后详情核验 |
| `file_md5(path)` / `iter_tree_nodes(tree)` / `parse_mcp_content(result)` | 工具函数 |
