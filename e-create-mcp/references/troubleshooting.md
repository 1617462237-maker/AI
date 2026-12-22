# 易创常见错误、原因与处置

先看 `ECreateError.stage` / `ec_cli.py` 输出的 `stage` 字段：`config`、`login`、`network`、`http`、`rate_limit`、`api`、`mcp`、`directory`、`upload`、`upload_part`、`verify`。

## 1. 登录（`POST /agent/login`）

业务失败是 HTTP 200 + `success:false` + `code:601`，看 `msg`：

| `msg` | 原因 | 处置 |
|---|---|---|
| `用户不存在` | 账号拼错/不存在 | 核对 `EC_USERNAME` |
| `密码错误` | 密码不对 | 核对 `EC_PASSWORD`；**不要循环重试**（连续 5 次锁 10 分钟） |
| `10分钟内密码已输错超过5次，账号已锁定，请10分钟后再试` | 触发锁定 | 等 10 分钟，或请管理员在「登录日志」解锁 |
| `账号已锁定，请稍后再试` | 锁定期内 | 同上 |
| `用户已停用` / `租户已停用，请联系服务商` | 账号或租户被停用 | 联系管理员 |
| `当前IP禁止登录` | 来源 IP 命中登录黑名单 | 换合法出口 IP |
| HTTP 429 | 每 IP 每分钟 12 次限流 | 按 `Retry-After` 等一次（客户端已实现）；不要循环登录 |
| HTTP 422 | 请求体缺字段 | 检查 `.env` 是否为空 |

## 2. 凭据与配置（stage=config）

- `缺少易创登录凭据` → 检查凭据文件路径是否存在：默认 `e-create-mcp/assets/tools/易创/.env`，或环境变量 `EC_USERNAME/EC_PASSWORD`；流程技能用 `config.ecreate.credentials_file`（相对 `config.json` 所在目录解析）。
- 确认 `.env` 里没有多余空格/引号问题；`read_env_file` 会去掉首尾引号。
- 任何情况下不要把 `.env` 内容贴进日志或对话。

## 3. HTTP / 网络（stage=network / http / rate_limit）

| 现象 | 原因 | 处置 |
|---|---|---|
| 连不上 / 超时 | 不在办公网或易创服务未起 | 确认能访问 Base 主机端口（本环境 `192.168.10.200:18703`） |
| 401 反复出现 | token 过期被顶（`APP_SAME_TIME_LOGIN=false`）或改密/停用 | 客户端已自动重登一次；仍失败核对账号状态 |
| 307 重定向 | 服务端版本过旧 | 改用带尾斜杠 `…/mcp/` 或让部署方升级（本环境无尾斜杠可直连） |
| 返回非 JSON | 网关错误页/代理拦截 | 看 HTTP 状态与正文前 200 字符；生产确认走 HTTPS |
| 业务 `success:false` | 参数/权限/业务校验失败 | 读 `msg`；400/4xx 不自动重试 |

## 4. 素材库目录（stage=directory）

| `msg`/现象 | 原因 | 处置 |
|---|---|---|
| `团队 X 不在当前账号可见的素材库目录树中` | 账号无该团队成员资格，或 `team_ids` 填错 | 用 `ec_cli.py teams` / `check` 看可用团队；个人目录用 `team_ids: []` |
| `找不到当前用户的个人素材分区` | `/getInfo` 返回结构变化或账号未初始化个人目录 | 用 `ec_cli.py dir tree --summary` 查看实际 `ownerType/ownerId` |
| `虚拟目录只能归属一个团队` | `teamIds` 传了多个 | 只保留 1 个 |
| 建目录报同级重名/归属不一致 | 同名已存在或父归属不匹配 | 先 `ensure_dir_path` 查找；确保父子 `teamIds` 一致 |

## 5. 素材上传（stage=upload / upload_part / verify）

| 现象 | 原因 | 处置 |
|---|---|---|
| `初始化上传未返回 materialId` | 参数校验失败（目录归属、标签非法、剧名等） | 看响应 `msg`；确认 `dirId` 来自真实目录节点、`tagIds` 是叶子标签 |
| 分片返回 4xx / 大小错误 | 非末片不是恰好 `partSize`，末片不是恰好余数，或 `partNumber` 不连续 | 用 `upload_file` 自动分片；`partSize` 以 init 返回为准 |
| `上传会话失效` | 恢复会话超过 24h 或已完成 | 去掉 `materialId` 重新 `init_upload` |
| 并发 complete 报数据库锁/死锁/超时 | 已知 gap lock 死锁（`mat_material_team_rel`） | **上传串行 `workers=1`**；失败后 `get_upload_status` 确认状态再决定重传/abort |
| 上传后核验 `name/fileSize/dirId/episode/dramaName` 不一致 | 传参或目录选错 | 不覆盖原素材；查明差异后对新素材 `get_material` 核对，必要时人工处理 |
| 同名同大小已存在 | 幂等跳过 | 正常；`--force` 才允许再传一条 |
| 同名不同大小 | 可能是冲突文件 | 默认报错，交人工确认后才 `--force` 或改名，不自动覆盖 |

## 6. MCP（stage=mcp）

| 现象 | 原因 | 处置 |
|---|---|---|
| `工具不存在` | 服务端未暴露或该接口在黑名单（二进制、监控、short_drama、认证） | 二进制类改直连业务接口（本技能 `ecreate_client`） |
| 列表工具返回内容解析失败 | 多个 content 块被拼成一个字符串 | 用 `client.mcp_tool_blocks()` / `parse_mcp_content()` 逐块解析 |
| `isError: true` | 工具执行错误 | 读返回 content 中的错误信息，按中文参数说明核对 schema |
| 参数名不对 | MCP 工具 schema 以 `ec_cli.py mcp describe <tool>` 为准 | 不要凭记忆猜字段名 |

## 7. 长任务与取消

- 建任务类工具立即返回 `task_id`，用 `get_task_task_id` 轮询；`awaiting_review` 是待剪辑（正常中间态）。
- **`post_task_task_id_cancel` 对 running 任务会物理删除产物（含已保存到素材库的）**，执行前必须向用户确认。
- `post_tool_video_merge` 目前仅超管可用；组合乘积 > 10000 会被拒。
