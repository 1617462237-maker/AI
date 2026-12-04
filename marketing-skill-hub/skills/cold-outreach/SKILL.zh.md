# 冷邮件与开发信

> 中文阅读指南。给 AI 执行的指令见同目录 `SKILL.md`，详细打法见 `references/`。

面向海外 B2B 客户（进口商、经销商、零售商、合作伙伴）的冷邮件全流程：从零搭建保护主域名的发信基础设施、预热放量，到写出高回复率的英文开发信与跟进序列。

## 内容目录

| 需求 | 参考文件 |
|---|---|
| 从零搭建：副域名、SPF/DKIM/DMARC、预热、放量、进垃圾箱排查 | [cold-email-setup.md](references/cold-email-setup.md) + [dns-and-ramp.md](references/dns-and-ramp.md) |
| 写开发信、标题、多轮跟进序列、回复处理 | [cold-outreach-copy.md](references/cold-outreach-copy.md) + [sequence-examples.md](references/sequence-examples.md) |

## 核心规则

- 绝不用公司主域名发冷邮件，用独立的关联副域名。
- 新邮箱预热 2–4 周；靠增加邮箱扩量，而不是猛拉单个邮箱日发量。
- 发送前验证所有邮箱地址，退信率控制在 2% 以下、投诉率接近零。
- 每封 50–125 词：开头说对方、一个硬证据、一个低门槛问题。
- 遵守 CAN-SPAM 及 Gmail / Yahoo / Microsoft 要求：附实体地址和清晰退订方式，收到退订立即停止。
- 不伪造 `Re:` 标题、不装熟、不夸大承诺。
