---
name: gomarble
description: GoMarble 广告账户诊断复盘技能套件。当用户要查 Meta/Google/TikTok/LinkedIn/微软广告的 ROAS 下滑、CPA 飙升、预算浪费、素材疲劳、跨渠道周报、竞品广告调研，或要按账户→广告系列→素材逐层定位问题时使用。核心入口为 skills/diagnose-performance/SKILL.md；配套 analyse-creative、build-reports、research-competitors、meta-ads-audit、google-search-audit 等子技能。所有分析默认只读，改动必须先演练并经用户批准。需要连接 GoMarble MCP 服务；未连接时先说明，不要编造账户数据。
---

# GoMarble 账户诊断复盘

本目录是从 `gomarble-ai/marketing-agent` 安装的 WorkBuddy 技能套件，`skills/` 下共 60 个原子技能。根据用户问题只读取相关子技能及其引用的同级技能，不要一次加载全部。

## 核心路由

| 用户需求 | 读取的子技能 |
| --- | --- |
| 账户掉量、ROAS/CPA 异常、逐层定位根因（账户→广告系列→广告组→素材） | `skills/diagnose-performance/SKILL.md` |
| 素材疲劳、钩子/留存/CTR 排名、创意复盘 | `skills/analyse-creative/SKILL.md` |
| 跨渠道周报、定时盯盘、7 天行动建议 | `skills/build-reports/SKILL.md` |
| 竞品广告库调研、在投广告与创意角度归纳 | `skills/research-competitors/SKILL.md` |
| Meta 账户 30 天体检、像素/CAPI、受众与预算 | `skills/meta-ads-audit/SKILL.md` |
| Google Search 搜索词浪费、否定词建议 | `skills/google-search-term-audit/SKILL.md` |
| 预算挪动、关停浪费、建计划等写操作 | `skills/shift-budget/SKILL.md`、`skills/clean-wasted-spend/SKILL.md`、`skills/launch-campaigns/SKILL.md` |
| 首次连接、账户列表、权限说明 | `skills/get-started/SKILL.md`、`skills/accounts-and-connections/SKILL.md`、`skills/access-and-permissions/SKILL.md` |

## 硬规则

1. 分析只读；任何账户改动必须先给出 dry-run 变更清单，用户批准后才可应用。
2. 新建广告默认暂停；新 Agent 默认为草稿，不自动执行。
3. 不编造花费、转化或竞品数据；缺失数据要明说。
4. 子技能引用的同级技能（如 `meta-performance-analysis`、`meta-guardrails`）位于 `skills/<名称>/SKILL.md`，按需读取。
5. GoMarble 为第三方托管服务，账户数据经其服务处理；使用前用户需自行注册并连接广告账户。免费档每平台仅一个账户且只读。

来源：`gomarble-ai/marketing-agent`（MIT）；CWYZ 页面所列 `gomarble` v2026.11.30。
