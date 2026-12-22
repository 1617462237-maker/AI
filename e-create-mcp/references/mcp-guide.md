# 易创 MCP 接入教程（给 Agent / 接入方）

> **本地副本说明**：本文件为 `e-create/docs` 官方文档原样副本（2026-12-21 复制）。本环境易创 Base 为 `http://192.168.10.200:18703/prod-api`（对应文中 `https://<易创主机>:18703/prod-api`），凭据与客户端用法见本技能 `SKILL.md`。


> **读者**：要把自家 Agent（workbuddy / e-agent(deepseek harness) / Claude Code / Codex …）接到易创的人。
> **本文只讲"怎么接、怎么用、怎么排错"**；架构取舍、鉴权模型、以及为什么这么设计，见
> [mcp-integration-design.md](mcp-integration-design.md)。
> **状态**：2026-10-12 在部署环境用真 JWT 端到端跑通（建任务 → 段1 分析 → 剪辑 → 出片）；
> 2026-12-21 起 Agent 可自行用账号密码调 `POST /agent/login` 换取 JWT，不再需要用户手工从浏览器复制。

---

## 0. 它是什么

易创把**自己的全部业务接口**按标准 **MCP** 协议暴露出来。你的 Agent 接上一个 URL、拿到一枚用户 JWT，
就能像人在页面上一样操作：查素材、建剪辑任务、看进度、保存成片……

**端点**（一个，无状态、可多副本）：

```
https://<易创主机>:18703/prod-api/mcp
```

**JWT 怎么来（2026-12-21 起的标准流程）**：

```
用户 ──(告诉 Agent 账号 + 密码)──▶ Agent ──POST /agent/login──▶ 易创：返回 JWT
                                     Agent ──Authorization: Bearer <JWT>──▶ POST /prod-api/mcp
```

**Agent 自己向用户要账号密码，自己调用登录接口换取 JWT，自己带着 JWT 调 MCP 与业务接口。**
用户不需要打开浏览器、不需要从 Cookie 里复制任何东西。

---

## 1. 一句话原理（决定你怎么用）

**Agent 的调用 = 以那位用户的身份发起的调用。**

所以：**Agent 能做什么，完全等于那个用户在网页上能做什么**——权限、数据可见性、任务归属全部一致，
且操作日志里能分清哪些是 Agent 干的。**没有"服务账号"这种中间身份，也没有额外的授权动作。**

---

## 2. 前置条件

| 项 | 说明 |
|---|---|
| 服务端已上线 MCP 与 Agent 登录 | 需部署方 `docker compose build backend` 重建过镜像（`mcp` 是新依赖），且包含 `POST /agent/login` |
| 一个易创账号（账号 + 密码） | 用**谁**的账号，Agent 就有**谁**的能力。建议按最小够用原则选账号 |
| 网络可达 | 能访问上面的域名与端口；**生产务必走 HTTPS**（登录会传密码与 JWT） |

---

## 3. 第一步：Agent 获取 JWT（自动，无需用户手工操作）

### 3.1 流程

1. Agent 发现还没有可用 JWT 时，**直接向用户索要易创的账号和密码**（在当前对话里问，不要让用户去浏览器操作）；
2. Agent 自己调用 `POST /agent/login`，拿到 JWT；
3. 后续所有请求带 `Authorization: Bearer <JWT>`；
4. 当接口返回 401 / 令牌失效时，若手里仍缓存着账号密码则自动重新换取；否则再向用户要一次密码。

> **给 Agent 的提示词模板**（可直接放进 System Prompt / Skill）：
>
> 在调用易创的任何工具之前，如果你还没有有效的易创 JWT：先向用户索要易创账号和密码，然后调用
> `POST https://<易创主机>:18703/prod-api/agent/login`（JSON body：`{"username":"...","password":"..."}`）
> 获取返回体里的 `token`；后续所有请求都带 `Authorization: Bearer <token>`。不要把密码写进日志、
> 复述给其他人或保存到文件。遇到 401 时重新执行上述登录流程。

### 3.2 登录接口

| 项 | 值 |
|---|---|
| 方法 / 路径 | `POST /agent/login` |
| `Content-Type` | `application/json` |
| 鉴权 | 无（本接口就是来换 JWT 的） |

```bash
curl -s -X POST 'https://<易创主机>:18703/prod-api/agent/login' \
  -H 'Content-Type: application/json' \
  -d '{"username":"<账号>","password":"<密码>"}'
```

成功响应（`token` 在**顶层**）：

```json
{
  "code": 200,
  "msg": "登录成功",
  "token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "success": true,
  "time": "2026-12-21T18:10:00"
}
```

可选参数 `rememberMe` 默认 `true`——

| `rememberMe` | JWT 本身有效期 | Redis 会话空闲有效期 |
|---|---|---|
| `true`（默认，推荐给 Agent） | 7 天 | 7 天；每次成功鉴权自动滑动续期 |
| `false` | 1 天 | 30 分钟；每次成功鉴权自动滑动续期 |

完整字段、错误响应、限流与安全须知见
[docs/api/agent-login.md](../api/agent-login.md)。

### 3.3 Agent 侧实现要点

- **缓存 token**：不要每次工具调用都调登录接口（有限流：每 IP 每分钟 12 次）；缓存到内存或密钥存储，到期或 401 再换。
- **密码只用于换取 token**：不要打印、记录到日志、写入对话历史或提交进仓库；能放环境变量/密钥管理就放那里。
- **登录失败不要循环重试**：连续 5 次密码错误会锁定账号 10 分钟；`success=false` 时把 `msg` 告诉用户（如「密码错误」「账号已锁定」「用户已停用」）。
- **区分 401 与限流**：HTTP 429 按 `Retry-After` 等待后再试；不要用循环登录去试探。

最小 Python 示例：

```python
import os
import httpx

BASE = os.environ["EC_BASE"]          # 例：https://<易创主机>:18703/prod-api
USERNAME = os.environ["EC_USERNAME"]
PASSWORD = os.environ["EC_PASSWORD"]


def fetch_token() -> str:
    resp = httpx.post(
        f"{BASE}/agent/login",
        json={"username": USERNAME, "password": PASSWORD, "rememberMe": True},
        timeout=10,
    )
    resp.raise_for_status()
    body = resp.json()
    if not body.get("success"):
        raise RuntimeError(f"登录失败：{body.get('msg')}")
    return body["token"]
```

---

## 4. 第二步：配置客户端

拿到 JWT 后，MCP 客户端只需要两个参数：**URL** 和**一个请求头**——`Authorization: Bearer <JWT>`。

### 4.1 支持 Remote MCP 的客户端（Claude Code / Claude Desktop 等）

静态配置文件只支持固定的请求头，所以用环境变量注入 —— **由 Agent 启动脚本先调 `/agent/login` 再把这个变量传给客户端**：

```bash
# Agent 启动脚本里（示意）
export EC_MCP_JWT="$(curl -s -X POST 'https://<易创主机>:18703/prod-api/agent/login' \
  -H 'Content-Type: application/json' \
  -d "{\"username\":\"$EC_USERNAME\",\"password\":\"$EC_PASSWORD\"}" \
  | python -c 'import sys,json; print(json.load(sys.stdin)["token"])')"
```

```jsonc
{
  "mcpServers": {
    "e-create": {
      "type": "http",
      "url": "https://<易创主机>:18703/prod-api/mcp",
      "headers": { "Authorization": "Bearer ${EC_MCP_JWT}" }
    }
  }
}
```

> **别把密码或 JWT 硬编码进配置文件并提交**——用 `${EC_MCP_JWT}` 这类环境变量插值，或放进客户端的密钥管理。

### 4.2 Codex

按其文档配 remote MCP（`~/.codex/config.toml` 的 `[mcp_servers.e-create]` 段给 `url`，
并把 `Authorization` 放进该段的请求头配置）。**键名以 Codex 当前文档为准。**

### 4.3 自研 Agent（e-agent 等）

你的 Agent 自己完成「向用户要账号密码 → 调 `/agent/login` → 拿到 JWT → 调 MCP」这条链路即可。
调 MCP 时只需要：**POST JSON-RPC 2.0 到这个 URL，带上请求头**。四条必须的细节：

| 项 | 值 |
|---|---|
| 方法 | `POST` |
| `Content-Type` | `application/json` |
| `Accept` | `application/json, text/event-stream`（两个都要给） |
| `Authorization` | `Bearer <JWT>` |

e-agent 那边对应 MCP 注册的 **`header_refs`（凭据**引用**，不是值）**——按用户维度注入这枚 JWT。
易创 ⇄ e-agent 的**完整对接设计与双方待办**见 [e-agent接入设计文档.md](e-agent接入设计文档.md)（含"每个用户的 JWT 怎么送进 e-agent"）。

### 4.4 只支持 stdio 的客户端

加一层**几十行的 stdio→HTTP 桥**（本地 stdio server 启动时调 `/agent/login` 拿 JWT，再把 `tools/call` 原样转发到上面的 URL）。
**业务逻辑永远留在易创侧**，桥不随工具变化。

---

## 5. 第三步：验证连通

```bash
# 1) 用账号密码换 JWT（Agent 自动执行）
TOKEN=$(curl -s -X POST "https://<易创主机>:18703/prod-api/agent/login" \
  -H "Content-Type: application/json" \
  -d '{"username":"<账号>","password":"<密码>"}' \
  | python -c 'import sys,json; print(json.load(sys.stdin)["token"])')

# 2) 带 JWT 调 MCP
curl -s -X POST "https://<易创主机>:18703/prod-api/mcp" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'
```

**通的样子**：HTTP 200，返回 258 个工具（数量随平台迭代增长）。然后就可以让 Agent 干活了，比如：

> "用易创的 MCP，帮我看看素材库里有哪些剧。"

---

## 6. 能力面：有什么、没有什么

- **258 个工具**，由易创的 OpenAPI **自动生成** ⇒ **易创上新接口，MCP 自动就有了**，不用改你的 Agent。
- **命名规则**：`{方法}_{路径}`，如 `get_material_list`、`post_tool_highlight_fragment`。
- **每个工具的参数都带中文说明**，直接照 schema 传即可。

**不在里面的**（服务端黑名单，都是"装不进 JSON 工具"或"不该外露"的）：

| 类别 | 例子 |
|---|---|
| 二进制上传 | 素材上传、头像、以图搜图 |
| 二进制下载/导出 | 各模块的「导出 Excel/CSV」 |
| 平台自身监控 | `/monitor/*` |
| 外供契约 | `/short_drama/*`（那是给第三方定时任务用的，另一套鉴权） |
| 认证入口 | `/login`、`/agent/login`、验证码等（Agent 已通过 `/agent/login` 拿到 JWT，无需也不需要作为 MCP 工具暴露） |

> **列表类工具会返回多个内容块**（每项一块）。客户端按多块读即可，别把它们的文本直接拼成一个字符串再解析。

---

## 7. 典型用法：让 Agent 剪一部剧

下面是**实测跑通**的完整链路（工具名与入参都是从真实 schema 取的）。

### 7.1 工具链

| # | 工具 | 关键入参 | 说明 |
|---|---|---|---|
| 1 | `get_system_clipMode_list` | — | 拿 `clipModeId`（**必须**） |
| 2 | `get_material_list` | `materialType='video'` 等 | 找素材，拿 `materialId` |
| 3 | `post_tool_highlight_fragment` | `taskName`、`materialIds`、`clipModeId` | **建任务**，返回 `taskId` |
| 4 | `get_task_task_id` | `task_id` | **轮询**进度 |
| 5 | `get_tool_clip_template_options` | — | 拿 `templateId`（**朝向必须匹配，见下**） |
| 6 | `post_tool_highlight_fragment_task_id_clip` | `task_id` + 建任务那套 + `templateId` | **开始剪辑** |
| 7 | `get_task_task_id` | `task_id` | 再**轮询**到出片 |
| 8 | `post_tool_highlight_fragment_task_id_outputs_save` | `task_id`、`outputIds`、`tagIds`、`teamIds` | **保存进素材库**（可选） |

### 7.2 三个必须知道的点

**① `materialIds` 是**有序**列表**，下标 + 1 = 集号（`video_index`），决定合并顺序与标记坐标。
只传前 3 集就是"只剪这 3 集"。

**② 段1 的终态是 `awaiting_review`（待剪辑），不是 `success`** ——那是给你/Agent 审阅并定剪点的人工窗口。
看到 `awaiting_review` 就意味着"分析完了，可以剪辑了"。

**③ 朝向硬闸**：段1 会推算出合并片朝向（详情里的 `mergedAspect`，`portrait`/`landscape`），
**「开始剪辑」时模板的朝向必须一致**，不一致会被直接拒。所以**先读 `mergedAspect` 再选模板**。

### 7.3 可以直接丢给 Agent 的提示词

> 用易创的 MCP 帮我剪《<剧名>》的前 3 集：
> 1. `get_system_clipMode_list` 拿一个启用的剪辑模式 id；
> 2. `get_material_list` 找这部剧的素材，按集号排序取前 3 集（**注意同一集可能有重复素材，按集号去重**）；
> 3. `post_tool_highlight_fragment` 建任务（taskName 自己起一个），拿到 taskId；
> 4. 用 `get_task_task_id` **每 30 秒轮询一次**，直到状态是 `awaiting_review`；
> 5. 读详情里的 `mergedAspect`，再用 `get_tool_clip_template_options` 选一个**朝向相同**的模板；
> 6. `post_tool_highlight_fragment_task_id_clip` 开始剪辑（带上第 3 步那套参数 + templateId）；
> 7. 继续轮询到 `success`，把成片的名字和时长列给我。

**实测产出**（同一套流程）：3 集 → 18 个标记 → 2 条成片（166.6s / 266.0s），
建任务到出片全程**约 7 分钟**。

### 7.4 审阅与改剪点（可选）

段1 与段2 之间可以像人在工作台上那样改：

| 工具 | 作用 |
|---|---|
| `put_tool_highlight_fragment_task_id_markers` | 改**审核标记**（剪点）与打码 |
| `put_tool_highlight_fragment_task_id_title` | 改任务名（同步改成片里的剧名占位） |
| `post_tool_highlight_fragment_task_id_outputs_save` | 保存成片（`outputIds` 不传=全部） |

---

### 7.5 视频拼接（`video_merge`，当前仅超管）

**能力**：把素材库里的视频按顺序拼接，或对多个列表做笛卡尔积组合拼接。**当前只有超管账号能调用**
（`tool:merge:add` 未授给其他角色；以后由超管在角色管理页分配菜单 1107 + 按钮 1143）。

**典型对话**：

> 1. `get_material_list` 找素材，按名称/集号确认顺序，拿到 `materialId`；
> 2. `post_tool_video_merge` 建任务——`mode=sequence` 只给 1 个列表；`mode=combination` 给 2~10 个列表；
> 3. 响应里的 `plannedCount` 是**实际会生成的条数**（已应用使用次数限制），直接告诉用户；
> 4. `get_task_task_id` 轮询到 `success` / `failed` / `cancelled`；
> 5. 需要看成片：`get_tool_video_merge_task_id_outputs`（分页，每页 24 条）；
> 6. 需要保存：`post_tool_video_merge_task_id_outputs_save`（`tagIds` / `teamIds` 在这一刻选）；
> 7. 需要撤销：`post_task_task_id_cancel`——**running 撤销会物理删除本次执行的全部产物，含已保存到素材库的**，务必先向用户确认。

**请求体**：

```json
{
  "taskName": "夏日预告-A组",
  "mode": "combination",
  "lists": [
    {"materialIds": ["2101…", "2102…"]},
    {"materialIds": ["2103…"]}
  ],
  "usageLimits": {"2101…": 2}
}
```

**注意**：

- 原始乘积 `|A|×|B|×… > 10,000` 会被拒绝；`sequence` 只能有 1 个列表且不能带 `usageLimits`；
- 每个列表 1~50 条、列表内不能重复；`materialIds` 用字符串，别过 `Number()`；
- 没有"预览端点"：需要向用户报组合数时，自己按列表长度相乘（或直接建任务看 `plannedCount`）；
- 执行是 50 条/批、批次间自动续跑；长任务按 §8 轮询即可。

---

## 8. 长任务约定（重要）

易创的任务动辄分钟级（转录、渲染）。**建任务类工具一律立即返回 `task_id`，不等结果**——
**别同步等待**，用 `get_task_task_id` 轮询。

状态取值：

```
pending → queued → running → awaiting_review ─(开始剪辑)→ running → success
                                    │                                │
                                    └──────── failed / cancelled ────┘
```

`awaiting_review` = **待剪辑**（分析完了，等你审阅/剪辑），不是失败。
失败时详情里的 `errorMessage` 是**已归一的出网文案**，直接读即可，别去猜。

---

## 9. 排错表

**登录（`POST /agent/login`）相关**——业务失败是 HTTP 200 + `success:false`，看 `msg`：

| `msg` | 原因 | 怎么办 |
|---|---|---|
| `用户不存在` | 账号拼错或不存在 | 向用户核对账号 |
| `密码错误` | 密码不对 | 向用户核对密码；**别自己循环重试**（连续 5 次锁定 10 分钟） |
| `10分钟内密码已输错超过5次，账号已锁定，请10分钟后再试` | 触发锁定 | 等 10 分钟，或请管理员在「登录日志」解锁 |
| `账号已锁定，请稍后再试` | 账号处于锁定期 | 同上 |
| `用户已停用` / `租户已停用，请联系服务商` | 账号或租户被停用 | 告知用户联系管理员 |
| `当前IP禁止登录` | 来源 IP 命中登录黑名单 | 换合法出口 IP |
| HTTP **429** | 触发限流（每 IP 每分钟 12 次） | 按 `Retry-After` 等待后再试，别循环登录 |
| HTTP **422** | 请求体缺 `username`/`password` 或为空 | 按 §3.2 补全 JSON body |

**MCP 调用相关**：

| 现象 | 原因 | 怎么办 |
|---|---|---|
| **401 / 令牌失效** | token 过期（`rememberMe=false` 时 30 分钟无操作即失效）或已登出 | Agent 重新调 `POST /agent/login` 换一枚；仍失败再向用户核对密码 |
| **Agent 登录后某个时刻突然 401** | 部署把 `APP_SAME_TIME_LOGIN` 设为 `false`，同账号其他登录顶掉了旧会话；或账号被停用/改密 | 重新调 `POST /agent/login`；仍失败向用户确认账号状态 |
| **307 重定向** | 服务端版本过旧（新版本已消除） | 让部署方重新部署；临时可用**带斜杠**的 `…/prod-api/mcp/` |
| **工具返回空、但没报错** | 服务端版本过旧（分页端点丢 `rows`）；或该端点本身没有可返回内容 | 让部署方重新部署 |
| **连不上 / 超时** | 网络不通，或走了 http 明文被拦 | 确认能访问该域名端口；生产应走 https |
| **工具名找不到** | 服务端还没这个接口，或它被黑名单排除了（见 §6） | 确认接口存在；二进制类端点本就不在 MCP |

---

## 10. 安全须知

- **密码只向用户本人索取，只用于调用 `/agent/login` 换 JWT**——不要打印、不要写入日志/记忆文件/仓库、不要在回复里复述；
  必须落盘时放密钥管理或环境变量。
- **JWT 就是那个用户的全部权限**——泄露 = 对方能替他做任何事。别提交进仓库、别贴聊天记录、别放前端。
- 用户给了账号密码后，**要告知其授权范围**；用最小权限账号，**别给 Agent 用超管账号**，除非确实需要——它的爆炸半径等于超管。
- **一台机器一枚 token、按人分发**，出问题能定位到人。建议每次 Agent 调用带 `X-Agent-Session: <会话标识>`。
- 所有 Agent 调用都进**操作日志**，且标了来源：`operator_type = 3`、操作人显示为 `张三(Agent)`。
  要排查"哪些是 Agent 干的"，按 `operator_type = 3` 筛（**别按名字后缀筛**——名字有长度截断）。
