# TikTok conversion check: export guide

Checked: the menu names come from TikTok's and Google's help pages listed in `links.md` (opened on 2026-11-30) and were not clicked through in a live account. If the user's screen differs, describe the table and columns they need. If a path is wrong, please open a "Platform changed" issue.

All files cover the same 30 complete days, ending at least 3 days ago.

## File 1. Real orders per day (needed)

- **Shopify:** Analytics > Reports > Sales over time (or Orders over time), by day, export CSV. Or export orders and count them per day.
- **Other shops or a CRM:** one row per order or lead with date, ID, value and status, or a daily count.
- Columns: Date, Orders, Net sales, Currency. Remove test and cancelled orders and say how many.

## File 2. TikTok purchases per day (needed)

TikTok Ads Manager > **Analytics > Custom reports > Create report**, dimension Day, at account or campaign level, then **Export**.

| Column | Why |
|---|---|
| Date | the daily comparison |
| Cost | spend on zero days, money at stake |
| The purchase event (for example Purchases or Complete payment) | R, spikes, breaks |
| The same event split into click-through, engaged view-through and view-through, if your account offers these columns | click-only comparison with GA4, view-through share |
| Purchase value | values check |

If the split is not offered as columns, use **Analytics > Conversion Insights** (Attribution Analytics in some accounts) and send it as a separate file or screenshot.

## File 3. Events Manager, purchase event by source (optional)

TikTok Ads Manager > **Tools > Events** > your pixel or dataset > Overview. Read the purchase event per day for browser (Pixel) and server (Events API) events, and send a screenshot or type them into a table: Date, Browser events, Server events. Add a screenshot of the Diagnostics tab.

## File 4. GA4 purchases by source (optional)

GA4 > Reports > Acquisition > Traffic acquisition, primary dimension **Session source / medium**, add **Date** as a secondary dimension, metric Purchases (or the key event). Export CSV. Check the property belongs to the same site.

## File 5. TikTok cost per campaign (optional)

Custom report, dimension Campaign, metrics Cost, with each campaign's optimization goal (a column or a screenshot). If the check found a change date, export it twice: before and from that date.

## Sanity checks

- One currency and one time zone (or say how they differ).
- The same days in every file.
- Purchases and leads are never mixed in one count.
