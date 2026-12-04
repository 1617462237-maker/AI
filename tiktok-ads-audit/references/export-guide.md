# TikTok Ads audit: export guide

Checked: the menu names come from TikTok's help pages listed in `links.md` (opened on 2026-11-30) and were not clicked through in a live account. TikTok renames menus often. If the user's screen differs, describe the table and columns they need. If a path is wrong, please open a "Platform changed" issue.

## How to export (send this to the user)

1. Open TikTok Ads Manager and pick the ad account.
2. Go to **Analytics > Custom reports > Create report**.
3. Pick the dimensions and metrics below, set a custom date range, and run the report.
4. Click **Export** and choose CSV or XLSX.
5. Run one report per level (ad group by day; ad group by placement). Use the same filters in each.
6. Save the report so next time it is one click.

TikTok help: Create and manage reports, https://ads.tiktok.com/resources/help/article/create-manage-reports

Column names in the file can differ a little from the names on screen. That is fine: map them by meaning. TikTok's own definitions of Clicks (destination), CTR (destination) and Frequency are on the metric definitions page in `links.md`.

## File 1. Ad groups by day (needed)

**Dimensions:** Day, Campaign name and ID, Ad group name and ID
**Period:** the latest 14 complete days and the 14 days before (28 days in one export is fine)

| Column | Why |
|---|---|
| Date | which period each row belongs to |
| Campaign name, Ad group name, Ad group ID | grouping |
| Optimization goal | which event the ad group bids on |
| Budget | budget moves need the daily budget |
| Cost | every check |
| Impressions | CTR, CPM |
| Clicks (destination) | CTR, load rate, click-to-purchase rate |
| Landing page views | load rate (page-load friction) |
| The result event (for example Purchases or Complete payment) | CPA, zero results, budget moves |
| The same event split into click-through, engaged view-through and view-through, if your account offers these columns | attribution sensitivity |
| Purchase value | ROAS and break-even |

If the split by attribution type is not offered as columns, open **Analytics > Conversion Insights** (some accounts call it Attribution Analytics) or **View Report** on an eligible ad group, and send the attribution view as a separate file or screenshot.

## File 2. Ad groups by placement (optional)

**Dimensions:** Ad group, Placement. Run it once for each period (or add a period column).
**Columns:** Cost, Impressions, Clicks (destination), the result event.

## File 3. Settings (optional, screenshots are fine)

- Ad group > Optimization and attribution settings (click, engaged-view and view windows).
- Ad group > Placements.
- Learning status shown in the ad group list.
- Tools > Events: the pixel or dataset, the result event and any diagnostics.

## Sanity checks before the audit

- One currency and one time zone in all files.
- The two periods have the same number of days and the same weekdays.
- Results in all files use the same event and attribution setting.
- Blank cells stay unknown; do not turn them into zeros.
