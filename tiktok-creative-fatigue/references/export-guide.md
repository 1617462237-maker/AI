# TikTok creative fatigue: export guide

Checked: the menu names come from TikTok's help pages listed in `links.md` (opened on 2026-11-30) and were not clicked through in a live account. If the user's screen differs, describe the table and columns they need. If a path is wrong, please open a "Platform changed" issue.

## How to export (send this to the user)

1. Open TikTok Ads Manager and pick the ad account.
2. Go to **Analytics > Custom reports > Create report**.
3. Dimensions: **Ad** (name and ID), **Ad group**, and a weekly time breakdown if your account offers one.
4. Date range: the last 8 full weeks, Monday to Sunday, ending on the last Sunday.
5. Metrics: the columns below. Export all ads with spend, not a selection.
6. Click **Export** (CSV or XLSX) and save the report for next week.

If the report has no weekly breakdown, run it 8 times, each with one Monday-to-Sunday date range and the same columns, and send all 8 files.

TikTok help: Create and manage reports, https://ads.tiktok.com/resources/help/article/create-manage-reports

## File 1. Ads by week (needed)

| Column | Why |
|---|---|
| Start date, End date (or the week) | which week each row is; full weeks only |
| Campaign name, Ad group name, Ad name, Ad ID | the same ad in the same ad group is compared with itself |
| Spark Ads (yes or no), if you can add it | Spark and non-Spark ads are compared within their own group |
| Cost | yardstick, which ads to check, extra cost |
| Impressions | CTR and 2-second view rate; minimum 1,000 per week |
| Reach | rotate or widen; never added across weeks |
| Frequency | the frequency comparison, valid only for the week it was exported for |
| Clicks (destination) | destination CTR; minimum 30 per week |
| 2-second video views (or 6-second video views) | 2-second view rate, the early hook sign |
| The result event (for example Purchases) | baseline cost per result, extra cost |

TikTok defines Frequency as the average number of times each user saw an ad over the period of the report (metric definitions page in `links.md`). That is why a weekly frequency can never be added or averaged into a two-week one.

## File 2. Ads for exactly the two baseline weeks (optional)

The same columns, no time breakdown, date range = the ad's first two full weeks in file 1. It gives one honest baseline frequency, so the check needs one comparison instead of two.

## Sanity checks

- One currency in the file.
- Every row is a full week; drop a partial last week.
- The same columns in all 8 files when they come one per week.
- Results of different events or attribution settings are never added.
