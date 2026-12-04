# UGC 视频

> 中文阅读指南。给 AI 执行的指令见同目录 `SKILL.md`，详细打法见 `references/`。

面向 TikTok、Reels 和 Meta 的 UGC 短视频广告：写前 3 秒强冲突脚本、逐帧拆解上传的视频并生成原创改写脚本、筛选并对接海外达人。

## 内容目录

| 需求 | 参考文件 / 工具 |
|---|---|
| 写短视频脚本、冲突开头、达人拍摄简报 | [ugc-video-scripts.md](references/ugc-video-scripts.md) + [conflict-hooks-and-script-example.md](references/conflict-hooks-and-script-example.md) |
| 上传视频逐帧拆解并生成新脚本 | [ugc-video-teardown.md](references/ugc-video-teardown.md) + [teardown-example.md](references/teardown-example.md) + [extract_frames.sh](scripts/extract_frames.sh) |
| 找达人、筛选、邀约、谈价与授权 | [influencer-outreach.md](references/influencer-outreach.md) + [outreach-templates.md](references/outreach-templates.md) |

## 核心规则

- **前 3 秒必须有戏剧冲突**（人与问题、人与人、预期与现实反转、时间压力），没有冲突就重写。
- 原生胜过精致：9:16 竖屏、真人真场景、全程字幕。
- 一条视频只讲一个核心信息；每条脚本至少配 5 个不同开头用于测试。
- 借鉴结构不抄内容：不抄台词、画面、配乐和品牌元素；不造假评价或医疗功效宣称。
- 达人付费合作必须按 FTC 要求标注披露（平台标签 + `#ad`）。
