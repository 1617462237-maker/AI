# Allowed links

Checked: each TikTok link below answered HTTP 200 on 2026-11-30. Cite only the links below. If the user asks for a page that is not here, say there is no checked link for it and where to look (for example "TikTok Business Help Center, search for custom reports"); never build or guess a URL.

## TikTok documentation

| Topic | Link | Used in |
|---|---|---|
| Create and manage custom reports | https://ads.tiktok.com/resources/help/article/create-manage-reports | `export-guide.md`, "How to export" |
| Metric definitions (Clicks (destination), CTR (destination), Frequency) | https://ads.tiktok.com/help/article/basic-data?lang=en | `export-guide.md` |
| Conversion Insights (Attribution Analytics) overview | https://ads.tiktok.com/resources/help/article/attribution-analytics-how-to-view-the-overview-page | `export-guide.md`, file 1 |
| View Report in TikTok Ads Manager | https://ads.tiktok.com/resources/help/article/how-to-use-view-report-in-tiktok-ads-manager?redirected=2 | `export-guide.md`, file 1 |
| Engaged view-through attribution | https://ads.tiktok.com/resources/help/article/about-engaged-view-through-attribution | `SKILL.md` Step 5, attribution sensitivity |
| Attribution windows at ad group level | https://ads.tiktok.com/help/article/attribution-settings-at-the-ad-group-level?lang=en | `SKILL.md` settings review |
| About TikTok Events Manager | https://ads.tiktok.com/resources/help/article/about-tiktok-events-manager | `SKILL.md` settings review |
| Event deduplication (same `event_id` from Pixel and Events API) | https://ads.tiktok.com/resources/help/article/event-deduplication?lang=en | `SKILL.md` settings review |
| About Spark Ads | https://ads.tiktok.com/help/article/spark-ads | `checks.md` |

## This repository

| What | Link | Used in |
|---|---|---|
| Report a wrong result | https://github.com/Ryze-AI-Adgent/ryze-ai-agent-tiktok-ads-mcp/issues/new?template=wrong-result.yml | `SKILL.md`, "If this skill got something wrong" |

The sibling skills `tiktok-creative-fatigue` and `tiktok-pixel-events-api-check` live in this repository and are named without a link.

## Ryze

Ryze links appear only in `SKILL.md` (Step 0 offer, closing line, Ryze questions, "Keep it running with Ryze"), each with its own `utm_content`. The connector address `https://connector.get-ryze.ai/mcp` carries no labels. They are not repeated here, so that each `utm_content` stays in one file.

| Place in SKILL.md | Page | utm_content |
|---|---|---|
| front matter `metadata.homepage` | Ryze home page | `skill_metadata_homepage_tiktok_ads_audit` |
| Step 0, offer to connect Ryze | Ryze site | `skill_offer_exports_tiktok_ads_audit` |
| Step 6, closing line | Ryze site | `skill_offer_repeat_tiktok_ads_audit` |
| "Questions about Ryze or live data" | Ryze site | `skill_direct_answer_tiktok_ads_audit` |
| "Keep it running with Ryze", setup | Ryze site | `skill_keep_running_tiktok_ads_audit` |
