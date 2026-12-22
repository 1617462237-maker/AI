# Agent 登录接口（账号密码换取 JWT）

> **本地副本说明**：本文件为 `e-create/docs` 官方文档原样副本（2026-12-21 复制）。本环境易创 Base 为 `http://192.168.10.200:18703/prod-api`（对应文中 `https://<易创主机>:18703/prod-api`），凭据与客户端用法见本技能 `SKILL.md`。


> **读者**：需要以用户身份调用易创接口的外部 Agent / 自动化脚本（含 MCP 客户端）。
> **状态**：2026-12-21 落地。
> **关联**：[docs/agent/mcp-agent-guide.md](../agent/mcp-agent-guide.md)（MCP 接入教程）、
> [docs/agent/mcp-integration-design.md](../agent/mcp-integration-design.md)（MCP 能力面设计）。

---

## 1. 这个接口做什么

一句话：**用易创账号 + 密码直接换取一枚用户 JWT，不需要图形验证码。**

拿到的 JWT 与网页登录拿到的**是同一枚**（同一套签发与校验链路）：

- 后续所有业务接口在请求头带 `Authorization: Bearer <token>` 即可直接调用；
- MCP 端点 `POST /prod-api/mcp` 同样用它鉴权；
- 权限、数据可见性、任务归属**完全等于该账号在网页上的能力**（没有"服务账号"这种中间身份）。

**它只跳过验证码这一道**——IP 黑名单、账号锁定、密码错误计数、账号/租户停用校验仍照常生效。

---

## 2. 请求

| 项 | 值 |
|---|---|
| 方法 / 路径 | `POST /agent/login` |
| `Content-Type` | `application/json` |
| 鉴权 | **无**（本接口就是来换取 JWT 的） |

**访问地址**（按部署方式选其一）：

```text
# 容器部署（经 nginx 转发）
https://<易创主机>:18703/prod-api/agent/login

# 本地直连后端
http://127.0.0.1:9099/agent/login
```

### 2.1 请求体

```json
{
  "username": "agent_user",
  "password": "your-password",
  "rememberMe": true
}
```

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `username` | string | 是 | — | 登录账号（非空）。也兼容写成 `userName` |
| `password` | string | 是 | — | 登录密码（非空） |
| `rememberMe` | boolean | 否 | `true` | 是否签发长期令牌，见 §4 |

### 2.2 curl 示例

```bash
curl -s -X POST 'https://<易创主机>:18703/prod-api/agent/login' \
  -H 'Content-Type: application/json' \
  -d '{"username":"agent_user","password":"your-password"}'
```

---

## 3. 响应

### 3.1 成功

HTTP 200，响应体（**注意 `token` 在顶层**，不在 `data` 里，与 `/login` 一致）：

```json
{
  "code": 200,
  "msg": "登录成功",
  "token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "success": true,
  "time": "2026-12-21T18:10:00"
}
```

拿到后这样调用其他接口：

```bash
curl -s 'https://<易创主机>:18703/prod-api/getInfo' \
  -H 'Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...'
```

调用 MCP 时用同一枚 JWT：

```bash
curl -s -X POST 'https://<易创主机>:18703/prod-api/mcp' \
  -H 'Authorization: Bearer <token>' \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'
```

建议在后续业务请求里带一个自定义头 `X-Agent-Session: <本次会话标识>`：平台据此在操作日志里标记来源为 Agent
（`operator_type = 3`、操作人名加 `(Agent)` 后缀），是排查"哪些操作是 Agent 做的"的唯一判据。

### 3.2 登录失败（业务失败）

HTTP 仍为 **200**，但响应体 `success=false`、`code=601`，按 `msg` 判断原因：

```json
{
  "code": 601,
  "msg": "密码错误",
  "success": false,
  "time": "2026-12-21T18:10:00"
}
```

| `msg` | 含义 | 处理建议 |
|---|---|---|
| `用户不存在` | 账号不存在 | 检查账号是否拼错 |
| `密码错误` | 密码错误 | 重新输入；注意连续错误会触发锁定 |
| `10分钟内密码已输错超过5次，账号已锁定，请10分钟后再试` | 刚触发锁定 | 等 10 分钟再试，不要循环重试 |
| `账号已锁定，请稍后再试` | 账号处于锁定期 | 同上（或由管理员在「登录日志」里解锁） |
| `用户已停用` | 账号被停用 | 联系管理员 |
| `租户已停用，请联系服务商` | 账号所属租户被停用 | 联系服务商 |
| `当前IP禁止登录` | 来源 IP 命中了登录黑名单 | 换合法出口 IP |

### 3.3 参数校验失败

字段缺失或为空时返回 FastAPI 标准 422：

```json
{
  "detail": [
    {"type": "missing", "loc": ["body", "username"], "msg": "Field required", "input": {}}
  ]
}
```

### 3.4 限流

本接口采用与 `/login` 相同的登录限流预设（**每 IP 每分钟 12 次**，滑动窗口；按路径独立计数）。超限返回 HTTP **429**：

```json
{
  "code": 429,
  "msg": "请求过于频繁，请稍后再试",
  "success": false,
  "time": "2026-12-21T18:10:00"
}
```

响应头含 `X-RateLimit-Limit` / `X-RateLimit-Remaining` / `X-RateLimit-Reset` / `Retry-After`。
**正确做法是按 `Retry-After` 等待后重试一次，不要拿限流当探测密码的手段。**

---

## 4. 令牌有效期与会话规则

`rememberMe` 决定三端（JWT `exp`、JWT 内 `session_ttl_minutes` claim、Redis 会话 TTL）的同一组时长：

| `rememberMe` | JWT 本身有效期 | Redis 会话空闲有效期 |
|---|---|---|
| `true`（默认，推荐给 Agent） | 7 天（`JWT_REMEMBER_EXPIRE_MINUTES`，默认 10080） | 7 天；每次成功鉴权自动滑动续期 |
| `false` | 1 天（`JWT_EXPIRE_MINUTES`，默认 1440） | 30 分钟（`JWT_REDIS_EXPIRE_MINUTES`）；每次成功鉴权自动滑动续期 |

- **JWT 与 Redis 双校验**：JWT 签名/过期合法还不行，Redis 里必须仍存着同一枚 token；
  登出（`POST /logout`）或过期会导致 401。
- **同账号多会话**：`APP_SAME_TIME_LOGIN=true`（当前 dev/prod 模板均为 true）时每次登录签发独立会话，
  旧 token 不会被网页登录顶掉；若部署方将其改为 `false`，则同一账号**后登录顶掉先登录**，
  Agent 的 token 会失效，需重新调用本接口换取。
- **建议 Agent 的用法**：启动时用本接口拿一枚（默认 7 天），缓存到密钥存储；收到 401 时重新换取一次，
  不要每次请求都调本接口（会吃限流）。
- 登录成功会更新账号的"最后登录时间"并写入登录日志（「系统管理 → 登录日志」可见）。

---

## 5. 安全须知

- **能拿到账号密码就等于能拿到该账号的全部权限**。本接口**有意不做验证码**，安全边界落在：
  按 IP 限流（12 次/分钟）、连续 5 次密码错误锁定 10 分钟、IP 黑名单、账号/租户停用校验、登录日志审计。
- **给 Agent 用最小权限账号**，不要给超管账号。
- **密码与 JWT 不要硬编码进仓库**，放环境变量或密钥管理；JWT 泄露 = 对方能替该账号做任何事。
- **生产环境务必走 HTTPS**，避免密码与 token 明文传输。
- 本接口**不在 MCP 工具能力面内**（`mcp_server/exposure.py` 已排除），调用方应自行在你自己的链路里完成换取。

---

## 6. 最小接入示例（Python）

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

后续请求带：

```python
headers = {
    "Authorization": f"Bearer {token}",
    "X-Agent-Session": "my-agent-session-001",   # 可选：操作日志溯源用
}
```
