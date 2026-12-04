# 广告投放

> 中文阅读指南。给 AI 执行的指令见同目录 `SKILL.md`，详细打法见 `references/`。

覆盖 Meta、Google、TikTok 三个平台的海外付费广告：从开户、小预算起步、追踪配置到放量、旺季大促和合规防封。

## 数据怎么给

直接把广告后台的数据表截图发给 AI 就行，复制粘贴表格或 CSV 也可以。不用导出特定格式，也不用授权连接账户。

## 内容目录

| 需求 | 参考文件 |
|---|---|
| 开户与权限（自助 vs 官方代理） | [account-setup.md](references/account-setup.md)（中文） |
| 小预算起步（约 $500–2,000 两周计划） | [small-budget-start.md](references/small-budget-start.md)（中文） |
| 旺季投放：黑五网一与圣诞 | [peak-season-bfcm.md](references/peak-season-bfcm.md)（中文） |
| 商品目录、动态广告与再营销 | [catalog-and-retargeting.md](references/catalog-and-retargeting.md)（中文） |
| Meta 广告：结构、测试、关停、放量、排查 | [meta-ads.md](references/meta-ads.md) + [launch-checklist.md](references/launch-checklist.md) |
| Google 广告：系列组合、关键词、否定词、RSA、Feed | [google-ads.md](references/google-ads.md) + [keywords-and-rsa-example.md](references/keywords-and-rsa-example.md) |
| TikTok 广告：素材优先结构、Spark Ads、更新节奏 | [tiktok-ads.md](references/tiktok-ads.md) + [creative-calendar.md](references/creative-calendar.md) |
| 追踪配置：Pixel、CAPI、Events API、GA4、UTM | [tracking-setup.md](references/tracking-setup.md) + [qa-checklist.md](references/qa-checklist.md) |
| 广告合规、拒审、封号与高风险词替换 | [ad-policy-compliance.md](references/ad-policy-compliance.md) + [risky-phrases.md](references/risky-phrases.md) |

## 核心规则

- 追踪没通过 QA 前不要花广告费。
- 默认宽泛定向 + 强素材，保持账户结构简单，让每组拿到足够转化数据。
- 按规则判断，不凭一天数据关停：通常花到约 1–2 倍目标 CPA 再做决定。
- 赢家逐步放量（每 2–3 天加约 20%），CPA 上涨时改横向扩量。
- 合规第一：不做伪装页、不买号租号、不开新号绕过封禁。
