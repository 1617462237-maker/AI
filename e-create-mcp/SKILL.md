---
name: e-create-mcp
description: 易创（e-create）平台通用操作技能：账号密码换 JWT（POST /agent/login）、调用易创 MCP（JSON-RPC 2.0 tools/list、tools/call）、以及 MCP 未暴露的直连业务接口（素材库虚拟目录 /material/dir、分片上传 /material/upload/init|part|complete、素材查询 /material/list 与 /material/{id}、标签 /system/tag/tree、团队 /system/team/teamOptions）。提供可复用的 Python 客户端 ecreate_client.py 与命令行 ec_cli.py。只要任务涉及易创平台（查素材、上传素材到易创素材库、易创剪辑/拼接任务、易创标签/团队/目录、易创登录或 MCP 工具调用），就使用此技能获取操作指导与脚本；具体业务流程（如飞书底表下载后上传易创）由各自流程技能/Agent 编排。
metadata:
  compatibility: Python 3.10+（仅标准库 urllib，无第三方依赖）；可访问易创 Base（本环境默认 http://192.168.10.200:18703/prod-api，生产跨网请用 HTTPS）。
---

# 易创（e-create）通用操作技能

易创把业务接口按 **MCP** 协议暴露在 `POST <BASE>/mcp`，同时 agent 可用账号密码调 `POST <BASE>/agent/login` 换取 JWT。本技能沉淀了：
- 接入协议与完整接口说明（`references/`）；
- 一个零依赖客户端 `scripts/ecreate_client.py` 与通用 CLI `scripts/ec_cli.py`；
- MCP 未暴露的能力（素材二进制上传、素材库虚拟目录、标签/团队查询）的直连 HTTP 封装。

**本技能不绑定任何单一业务流程**：其他技能/Agent 可直接 `import ecreate_client` 或调用 `ec_cli.py`。

## 本环境的连接参数

| 项 | 值 |
|---|---|
| Base（默认） | `http://192.168.10.200:18703/prod-api`（来自 `e-create/.env.prod` 的 `EAGENT_MCP_URL`；生产/跨网应走 HTTPS） |
| MCP 端点 | `POST <BASE>/mcp`（无尾斜杠） |
| 登录端点 | `POST <BASE>/agent/login` |
| 凭据文件 | 本技能 `assets/tools/易创/.env`（由 `.env.example` 复制），字段 `EC_BASE`、`EC_USERNAME`、`EC_PASSWORD` |
| 环境变量覆盖 | `EC_BASE`、`EC_USERNAME`、`EC_PASSWORD`、`EC_ENV_FILE`、`EC_AGENT_SESSION` |

> `references/mcp-guide.md` 与 `references/agent-login.md` 是易创官方文档原样副本（文中 `https://<易创主机>:18703/prod-api` 即本环境 `http://192.168.10.200:18703/prod-api`）。

## 安全红线（必须遵守）

- **凭据只从约定 `.env` 或环境变量读取**；禁止在命令行参数、脚本、日志、状态 JSON、对话回复中打印密码。
- 密码**仅**用于 `POST /agent/login` 换 JWT；JWT 只存于进程内存（`ECreateClient.token`），不落盘。
- **登录失败不循环重试**：连续 5 次密码错误锁账号 10 分钟；`success=false` 时把 `msg` 原样报告。
- HTTP 429 按 `Retry-After` 至多等待重试一次（登录限流：每 IP 每分钟 12 次）。
- 写操作（建目录、上传、建任务、取消任务、保存产物）前先确认目标与影响；`post_task_task_id_cancel` 对 running 任务会**物理删除产物**，必须先向用户确认。
- 用最小权限账号；每次请求自动带 `X-Agent-Session`（操作日志 `operator_type=3` 可溯源）。

## token 自动续期（2026-12-22 加，日常主用）

`scripts/refresh_ec_token.py` 用 `.env` 里的账号密码换 JWT，并写回两处，让所有对话共用同一 token：

```bash
python -X utf8 scripts/refresh_ec_token.py --check   # 只探活当前 token（调 /getInfo）
python -X utf8 scripts/refresh_ec_token.py           # 续期：写 ec_probe/token.txt + ~/.workbuddy/mcp.json（先备份 .bak）
```

- 密码错误时**不循环重试**，直接把 `msg` 报出来（连续 5 次错误锁号 10 分钟）。
- 不打印密码、不打印完整 JWT。
- 已配置路径：`EC_BASE=https://ec.adsl.cn/prod-api`（官方默认内网 `192.168.10.200:18703` 本机不通）、token 写 `C:/Users/HP/WorkBuddy/spaces/2026_11_27_14-39-00/ec_probe/token.txt`、MCP 写 `C:/Users/HP/.workbuddy/mcp.json`（只改 `e-create` 那个 server 的 Authorization）。
- **MCP 侧生效需要重连连接器**：`mcp.json` 改完后，WorkBuddy 的已连接会话不一定立刻换新 token；报 401 时重连连接器或重启客户端。

## 快速开始

1. 配置凭据（首次）：
   ```bash
   cp assets/tools/易创/.env.example assets/tools/易创/.env
   # 编辑 .env 填 EC_USERNAME / EC_PASSWORD（不要把内容贴到对话里）
   ```
2. 连通自检（登录 + /getInfo + 目录树归属节点 + 团队列表）：
   ```bash
   python -X utf8 scripts/ec_cli.py check
   ```
   返回 `ok=true`、`user.userId`、`dirTree.owners`（个人/团队合成节点）、`teams`。**不会输出密码或 JWT**。
3. 列出 MCP 工具 / 查看 schema / 调用：
   ```bash
   python -X utf8 scripts/ec_cli.py mcp tools --filter material
   python -X utf8 scripts/ec_cli.py mcp describe get_material_list
   python -X utf8 scripts/ec_cli.py mcp call get_material_list --args '{"pageNum":1,"pageSize":5,"materialType":"video"}'
   ```

## 登录与请求约定

- 登录：`POST /agent/login`，JSON `{"username","password","rememberMe":true}`；成功 HTTP 200，**`token` 在顶层**（`{code:200,msg:"登录成功",token:"...",success:true}`）。
- 后续请求头：`Authorization: Bearer <JWT>`，可选 `X-Agent-Session: <会话标识>`。
- 业务响应：成功 `{code:200,msg,data/rows,success:true}`；业务失败 HTTP 200 + `success:false` + `code`（如 601）+ `msg`；401 自动重登一次；429 看 `Retry-After`；422 为 FastAPI 校验错误。
- MCP：`POST <BASE>/mcp`，headers 必须 `Content-Type: application/json` + `Accept: application/json, text/event-stream`；JSON-RPC 2.0 `tools/list` / `tools/call`；工具名 `{method}_{path}`（如 `get_material_list`）。列表类工具返回**多个 content 块**，需逐块解析（`parse_mcp_content` 已处理，兼容 SSE `data:` 行）。
- MCP **不包含**：二进制上传/下载、`/monitor/*`、`/short_drama/*`、认证入口（`/login`、`/agent/login`）→ 这些需直连 HTTP，见下。

详见 `references/mcp-guide.md`（完整教程）与 `references/agent-login.md`（登录接口）。

## 直连业务接口（MCP 之外）

### 素材库虚拟目录
- 目录树 `GET /material/dir/tree` → `{totalCount, nodes}`：层级为 租户根 → `personal_group`/`team_group`（/`shared_group`）→ **合成归属节点**（`materialId` 为空，`ownerType='personal'` 且 `ownerId=<当前 userId>`，或 `ownerType='team'` 且 `ownerId=<teamId>`）→ 真实目录节点（`materialId` 非空）。
- 新建目录 `POST /material/dir` 体 `{name, parentId?, tenantId?, teamIds?}` → `data.dirId`。`teamIds` 为空 = 个人目录；非空只能 1 个团队；父归属必须一致；同级不可重名。
- 删除 `DELETE /material/dir/{dir_ids}`；改父 `PUT /material/dir/{dir_id}`；移动素材 `POST /material/dir/move`。**删除/移动属破坏性操作，先确认。**
- 客户端封装：`client.ensure_dir_path(["网眼","261221","剧目","国外"], team_ids=[])` 按路径逐级查找/创建，返回 `{dirId, path, trail, owner}`。

### 素材分片上传（JSON 字段 camelCase）
1. `POST /material/upload/init` 体 `{name, size, dirId, dramaName?, episode?, tagIds?, teamIds?, tenantId?, contentMd5?, confirmedDuplicate?}` → `data: {materialId, partSize(8MB), uploadedParts, name, size}`。`contentMd5` 为 32 位小写 hex；带 `materialId` 可恢复 24h 内会话。
2. `POST /material/upload/part`（multipart/form-data）：`materialId`、`partNumber`（从 1 开始；非末片必须恰好 8MB，末片恰好余数）、`file` → `data: {partNumber, etag}`。
3. `POST /material/upload/complete` `{materialId}` → `data: {materialId}`（创建 `mat_material` 行，视频异步生成缩略图/元数据）。
4. 核验：`GET /material/{material_id}` 检查 `name / fileSize / dirId / episode / dramaName`。
5. 查会话 `GET /material/upload/{material_id}`；放弃 `POST /material/upload/abort`（会清理已传分片）；查重提示 `POST /material/upload/check-duplicates`（只读）。
- **并发 complete 存在已知死锁坑（`mat_material_team_rel` gap lock）→ 素材上传一律串行（workers=1）**。
- `dramaName` 手填剧名；`episode` 由调用方从文件名传入；`tagIds` 传叶子标签 id（complete 时自动展开父链）。

CLI：
```bash
python -X utf8 scripts/ec_cli.py upload "D:\\path\\原片.mp4" \
  --dir-path "网眼/261221/剧目名/国外" --episode 1 --drama-name "剧目名" --tag-name 原片
```

### 素材查询
- `GET /material/list`（query 参数 camelCase）：`dirId`（递归含子孙）、`parentId`、`dirUnfiled`、`scope`、`teamId`、`userId`、`tenantId`、`name`/`keyword`、`materialType`、`pageNum`、`pageSize`、`isPage` → `data: {rows, pageNum, pageSize, total, hasNext, matchInfo}`。
- `GET /material/{material_id}` → `data: MaterialDetailVO`（`materialId, name, fileSize, episode, vendor, dramaName, dirId, dirName, dirPath, contentMd5, durationMs, width, height, tags, teams, teamIds, url, ...`；大整数在 JSON 中为字符串）。

### 标签 / 团队 / 当前用户
- `GET /system/tag/tree` → `data: [TagTreeVO]`（`id, label, parentId, tagType, tenantId, children`）；**只挂叶子标签**（`client.resolve_tag_ids(["原片"])` 按名称解析）。
- `GET /system/team/teamOptions` → `data: [TeamOptionVO]`（`teamId, teamName, tenantId, member`）。
- `GET /getInfo` → `{permissions, roles, user:{userId, userName, nickName, tenantId, roleLevel...}, tenantId, roleLevel}`。

更细的字段与约束见 `references/material-library.md`。

## 典型剪辑 / 拼接链路（MCP）

剪辑：`get_system_clipMode_list` → `get_material_list`（`materialIds` 有序=集号）→ `post_tool_highlight_fragment` 建任务 → 轮询 `get_task_task_id` 到 `awaiting_review` → 读 `mergedAspect` 选同朝向模板 `get_tool_clip_template_options` → `post_tool_highlight_fragment_task_id_clip` → 轮询到 `success` →（可选）`post_tool_highlight_fragment_task_id_outputs_save`。

拼接（`post_tool_video_merge`，仅超管）：`mode=sequence|combination`，`plannedCount` 是实际生成条数；取消任务会物理删除产物。

长任务状态机：`pending → queued → running → awaiting_review → running → success / failed / cancelled`；`awaiting_review` 是待剪辑不是失败。完整说明见 `references/mcp-guide.md` §7–§8。

## CLI 速查（`scripts/ec_cli.py`，所有输出为 JSON，不打印密码/JWT）

| 命令 | 作用 |
|---|---|
| `check` | 登录自检：当前用户、目录树归属节点、可见团队 |
| `mcp tools [--filter X]` / `mcp describe <tool>` / `mcp call <tool> --args JSON` | 列工具 / 看 schema / 调工具（多块 content 逐块解析） |
| `dir tree [--summary]` / `dir ensure <路径> [--team-id] [--no-create]` | 看目录树 / 逐级确保目录 |
| `material list [--dir-id] [--name] [--material-type] [--page-size]` / `material get <id>` | 查素材列表 / 详情 |
| `tags` / `teams` | 标签树（扁平）/ 团队选项 |
| `upload <file> [--dir-id|--dir-path] [--episode] [--drama-name] [--tag-name]` | 分片上传 + 详情核验 |

全局参数：`--base`、`--env-file`（默认技能内 `assets/tools/易创/.env`）。

## 在其他技能/脚本中复用

```python
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "e-create-mcp" / "scripts"))
from ecreate_client import ECreateClient, ECreateError, load_credentials

base, username, password = load_credentials(
    {"ecreate": {"base_url": "...", "credentials_file": "../e-create-mcp/assets/tools/易创/.env"}},
    config_file=r"path\to\config.json",
)
client = ECreateClient(base, username, password)
client.login()               # POST /agent/login，JWT 只存内存
dir_info = client.ensure_dir_path([...])
client.upload_file(path, dir_id=dir_info["dirId"], episode=1, drama_name="...", tag_ids=[...])
client.verify_material(material_id, expected_name=path.name, expected_size=size)
```

## 排错与红线

见 `references/troubleshooting.md`（登录 msg 对照、429/401、目录归属错误、上传分片大小、并发 complete 死锁、MCP 工具缺失等）。

## 资源导航

- `references/mcp-guide.md`：易创 MCP 接入教程（官方原样副本，含剪辑/拼接链路）。
- `references/agent-login.md`：`POST /agent/login` 接口契约（官方原样副本）。
- `references/material-library.md`：素材库虚拟目录、分片上传、素材查询、标签/团队接口字段与约束。
- `references/troubleshooting.md`：常见错误、原因与处置。
- `scripts/ecreate_client.py`：零依赖客户端（登录、HTTP、MCP、目录、上传、核验）。
- `scripts/ec_cli.py`：通用命令行。
- `assets/tools/易创/.env.example`：凭据模板（复制为 `.env` 后填写，仅本机保存）。
