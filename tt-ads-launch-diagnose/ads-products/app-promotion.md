# App Promotion (installs, in-app events, tROAS, retargeting, App Traffic)

Read pre-checks: advertiser_info_get for the currency; app_list_get for app_id, platform, skan_allowed, advanced_dedicated_campaign_allowed; app_optimization_event_get (objective APP_PROMOTION, app_promotion_type, optimization_goal) for the available event names; tool_targeting_search for location_ids; identity_get for identities; for retargeting, dmp_custom_audience_list_get for audiences.

## campaign_create

| Parameter | Value |
|---|---|
| objective_type | APP_PROMOTION |
| app_promotion_type | APP_INSTALL (acquisition); APP_RETARGETING (retargeting) |
| campaign_type | For iOS 14.5+ acquisition use IOS14_CAMPAIGN and pass app_id (at most 2 active adgroups per campaign); otherwise REGULAR_CAMPAIGN |
| budget_mode | BUDGET_MODE_INFINITE |
| operation_status | DISABLE |
| request_id | A new 64-bit integer as a string |

## adgroup_create, shared

promotion_type APP_ANDROID or APP_IOS; app_id; operating_systems with only one entry; billing_event OCPM; bid_type BID_TYPE_NO_BID + pacing PACING_MODE_SMOOTH; budget_mode BUDGET_MODE_DYNAMIC_DAILY_BUDGET, budget ≥ 20 USD (amount in the range from routing.md Stage 4; the user decides); schedule SCHEDULE_FROM_NOW + current UTC; location_ids; placement_type PLACEMENT_TYPE_NORMAL + ["PLACEMENT_TIKTOK"]; operation_status DISABLE; request_id. iOS 14.5+: ios14_targeting IOS14_PLUS, min_ios_version "14.5".

## The four paths change only these items

| Path | optimization_goal | Other |
|---|---|---|
| MAI (Mobile App Install) | INSTALL | Do not pass secondary_optimization_event (no longer supported on the TikTok placement) |
| AEO (App Event Optimization) | IN_APP_EVENT | optimization_event from app_optimization_event_get; deep_bid_type AEO |
| tROAS / HV | VALUE | optimization_event is a purchase-type event; deep_bid_type VO_MIN_ROAS + roas_bid, or VO_HIGHEST_VALUE; vbo_window defaults to SEVEN_DAYS; some scenarios are allowlist-only (whitelisted feature) |
| App Retargeting | IN_APP_EVENT or INSTALL | Campaign uses APP_RETARGETING; audience_type NEW_CUSTOM_AUDIENCE; audience_ids; events from app_optimization_event_retargeting_get; on iOS use ios14_targeting ALL + min_ios_version 14.5 |

App Traffic (driving traffic to the store page only): campaign objective_type TRAFFIC, adgroup promotion_type APP_ANDROID / APP_IOS + app_id, optimization_goal CLICK, billing_event CPC, bid_type BID_TYPE_NO_BID + pacing SMOOTH. Only when the user wants to control the bid use BID_TYPE_CUSTOM + bid_price, getting the value from tool_bid_recommend first; if unavailable, ask the user and never make one up.

## ad_create

creative_list with one creative per video: ad_format SINGLE_VIDEO, video_id, identity, ad_text, call_to_action; App promotion does not use landing_page_url, the system supplies the app's download link. Read the schema first, then fill in.

## Read-back and enabling

adgroup_get to verify app_id, event, bid and status; adgroup_review_info_get for review; after confirmation, adgroup_status_update ENABLE. Reports: report_integrated_get, broken down by platform.

## Known pitfalls

- iOS 14.5+ without the dedicated campaign gets no SKAN data; the dedicated campaign cannot use APP_RETARGETING.
- optimization_goal INSTALL with secondary_optimization_event only works on the Pangle or Global App Bundle placements.
- After a batch copy with campaign_copy_task_create, always run campaign_copy_task_check; no more than 20 objects per run.
