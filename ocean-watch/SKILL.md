---
name: ocean-watch
description: OceanWatch 巨量引擎投放技能套件，对接官方 Marketing API（巨量营销、巨量千川、巨量星图）。当用户要查千川/营销账户的消耗、GMV、ROI，查计划卡在审核/学习期/预算，看素材首发与低效标签，批量预检并创建计划，或做盯盘策略分析时使用。所有读写操作先预览再执行；写入必须经本机确认弹窗批准。仅支持巨量引擎体系，不做 Meta/Google/TikTok。需要本机 OAuth 授权与 ocean-watch 本地 MCP 连接；不向聊天透露 Secret、Token 或 Cookie。
---

# OceanWatch · 巨量引擎投放

本目录是从 `westng/ocean-watch` 安装的 WorkBuddy 技能套件。按渠道严格隔离，不得混用应用、凭据、模板、广告主映射或接口。

## 渠道路由

| 用户需求 | 读取的子技能 | 渠道 |
| --- | --- | --- |
| 巨量营销：账户、模板、素材、计划预检与报表、授权同步 | `skills/ads-plan-monitor/SKILL.md` | marketing |
| 巨量千川：账户、商品/直播计划、素材、消耗/ROI/GMV 报表、批量建计划 | `skills/qc-plan-monitor/SKILL.md` | qianchuan |
| 巨量星图：达人/星图相关任务 | `skills/xt-plan-monitor/SKILL.md` | xingtu |

## 硬规则

1. WorkBuddy 中只使用 `ocean-watch` 本地 MCP 工具；子技能文档里的 `./run`、`run.cmd` 是其他宿主（Codex/Claude）的 CLI 写法，不要切换到 Shell 执行。
2. 普通业务请求直接使用子技能表格里点名的 MCP 工具；工具声明延迟加载时，仅按准确工具名做定向发现并读取 Schema，不扫描整个仓库。
3. 预检只读，展示给用户确认清单；真正写入必须经过本机确认流程，聊天里说“同意”不算批准。
4. 不要求用户提供 App Secret、Token、授权码或 Cookie；这些只在插件打开的本机页面填写，存本机钥匙串。
5. 授权失效时调用 `start_authorization` 并沿用原 authorization_id；账户同步用 `start_account_sync`；用 `get_authorization_session` 查询状态，不用紧密轮询。
6. Windows 仅支持命令行版运行时；GUI 确认弹窗在 macOS/Linux 可用。未连接本地 MCP 时如实报告阻塞，不编造账户数据。

来源：`westng/ocean-watch`（MIT）；CWYZ 页面所列 `ocean-watch` v2026.11.30。
