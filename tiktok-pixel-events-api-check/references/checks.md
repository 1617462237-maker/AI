# TikTok conversion checks and their sources

Use this file when writing the findings table. Each fix says where to make it. Never apply a fix yourself.

| # | Check | Fails when | Type of rule | Source | Minimal set? |
|---|---|---|---|---|---|
| A1 | TikTok total against real orders | R above 1.00 | rule of thumb | TikTok counts only purchases it credits to its own ads, so it should stay below the real count | yes |
| A2 | GA4 total against real orders | R below 0.80 or above 1.02 | rule of thumb | check date ranges, order filters, missing events, and duplicates | with file 4 |
| B1 | Spike | R above 1.5 × baseline R for 2 or more 3-day windows in a row, with no matching rise in orders | rule of thumb | one high window is noise; two in a row at 1.5 × the stable level rarely are | yes |
| B2 | Break | TikTok at 0 on days with spend, expected count (orders × baseline R) summed over the zero days reaching 3 | rule of thumb | below 3 expected, a zero happens by chance too often | yes |
| C1 | Values | average value / real average order outside 0.8 to 1.2, or 0, or all equal | rule of thumb | matches the usual mistakes (cents as units, a static value, no value) | with value |
| D1 | Deduplication | Pixel and Events API both send the purchase and browser + server events per real order are 1.3 or more | documented rule (fix) + rule of thumb (1.3) | TikTok event deduplication: both must share `event_id` (link in `links.md`) | with file 3 |
| D2 | Server events | only browser (Pixel) events | option, not a fault | TikTok Events API page (link in `links.md`) | with file 3 |
| E1 | Lost TikTok source in GA4 | GA4 TikTok source at 0 for 2 or more days in a row while TikTok reports at least 3 click-through purchases and spend each day | rule of thumb | campaign data in GA4 comes from UTM tags on the landing URL (Google help, link in `links.md`) | with file 4 |
| F1 | View-through share | share of purchases from engaged-view or view credit, reported always | information | TikTok engaged view-through attribution (link in `links.md`) | with the split |

Every number in "Fails when" has its source in the same row. A threshold without a source is not used.

**Not enough data:** a spike needs 2 windows in a row above the line and a baseline of at least 7 stable days; a break needs 3 expected purchases. Below that, write "not enough data".

## Preparing the ground truth

- Remove test, cancelled and fully refunded orders. Say how many you removed. TikTok usually keeps a purchase that was later refunded, so when TikTok comes out above the real count, also compare it with the count before removals.
- Count by the order date in the shop's time zone.

## Likely causes and fixes

| Evidence | Likely cause | Fix and where |
|---|---|---|
| Server events start on a date, TikTok purchases jump the same day | a shop app or server integration added the Events API without sharing `event_id` with the Pixel | send the same event name and the same `event_id` from Pixel and Events API (or turn off one source for the purchase event); confirm in Events Manager > Test Events |
| Pixel installed twice (theme code and an app) | two browser events per purchase | remove one install; Test Events shows one browser event per test purchase |
| TikTok at 0 on days with spend | pixel removed by a site release, purchase event renamed, consent banner blocking | check Events Manager diagnostics and the thank-you page |
| Diagnostics: code not installed in the page header | the base code loads late, early events are lost | move the base code high in the page head |
| GA4 TikTok source at 0, (direct) rises | new ads without UTM tags, or a redirect that drops the query string (and `ttclid`) | add `utm_source` and `utm_medium` to every ad's URL; fix the redirect to keep the query string |
| Values about 100 × the order value | value sent in cents | send units with the currency |

After a deduplication fix, TikTok may report fewer purchases. Watch cost per purchase for one to two weeks as delivery adjusts.

## Money in findings

- Observed numbers are exact (counts, ratios, dates, cost), with the formula shown once.
- Projections are an order of magnitude; never promise a saving.
- Spend at stake = cost of campaigns optimizing for the affected event, in the affected window. Reach and video-view campaigns are not affected by purchase counts. A GA4-only problem is reporting only.
- Never add overlapping amounts.
