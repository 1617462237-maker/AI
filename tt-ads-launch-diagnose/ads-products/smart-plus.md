# Smart+ (automated delivery: website, App, leads, Minis)

Smart+ is an automation layer, not a separate advertising objective. It supports three objectives: WEB_CONVERSIONS, LEAD_GENERATION, APP_PROMOTION; it does not support selling on TikTok Shop (PRODUCT_SALES is rejected, 40002). This file lists only the parameters where each of the three objectives differs from the regular version; shared parameters are in the respective product files. The website version with a catalog is in catalog-shopping.md.

## Shared

smart_plus_campaign_create: objective_type; budget_optimize_on defaults to true (CBO), budget_mode BUDGET_MODE_DYNAMIC_DAILY_BUDGET + budget; operation_status DISABLE; request_id. budget_mode and sales_destination cannot be changed after creation.
smart_plus_adgroup_create required: campaign_id, adgroup_name, promotion_type, optimization_goal, bid_type, billing_event, targeting_spec, schedule_type, schedule_start_time, request_id. bid_type BID_TYPE_NO_BID; billing_event OCPM (CPC only for CLICK); targeting_optimization_mode defaults to AUTOMATIC, targeting_spec gives only location_ids; placements default to automatic and cannot be changed after creation, and if the user wants TikTok only use PLACEMENT_TYPE_NORMAL + ["PLACEMENT_TIKTOK"]; operation_status DISABLE.
smart_plus_ad_create: creative_list, each item with creative_info.ad_format.
Read-back: smart_plus_campaign_get, smart_plus_adgroup_get, smart_plus_ad_get. After a successful read-back, if review_smart_plus_campaign is available, render the review panel (build.md, Stage 7); its listed scope is WEB_CONVERSIONS, LEAD_GENERATION, and APP_PROMOTION; Smart+ Minis is not listed as supported, so use the text report there.
Tell the user two things before creating: automatic placements include Pangle and Global App Bundle; automated creative enhancements may alter the video. Both can be turned off.

## Smart+ Web (Card 2, Card 3 operations stage)

Campaign: WEB_CONVERSIONS + sales_destination WEBSITE. Ad group: promotion_type WEBSITE; optimization_goal CONVERT + pixel_id + optimization_event (SHOPPING, ON_WEB_REGISTER, etc.); to control return, VALUE + deep_bid_type. Not for the first launch; once purchases or registrations are stable, create a new group and switch over.

## Smart+ App (Card 4 operations stage)

Campaign: APP_PROMOTION + app_promotion_type APP_INSTALL or APP_RETARGETING; for iOS 14.5+ use campaign_type IOS14_CAMPAIGN + app_id. Ad group: promotion_type APP_ANDROID or APP_IOS; app_id; optimization_goal INSTALL / IN_APP_EVENT (optimization_event required, deep_bid_type AEO) / VALUE (deep_bid_type VO_MIN_ROAS + roas_bid or VO_HIGHEST_VALUE, vbo_window defaults to SEVEN_DAYS).

## Smart+ Lead (Card 6 operations stage)

Campaign: LEAD_GENERATION. Ad group: promotion_type LEAD_GENERATION + promotion_target_type INSTANT_PAGE or EXTERNAL_WEBSITE; optimization_goal LEAD_GENERATION (Instant Form) or CONVERT + pixel_id + FORM (Website form); for messaging, promotion_type LEAD_GEN_CLICK_TO_SOCIAL_MEDIA_APP_MESSAGE + messaging_app_type + the account parameters; for click-to-call, LEAD_GEN_CLICK_TO_CALL.

## Smart+ Minis (TikTok Series and mini games from Card 5)

Campaign: APP_PROMOTION + app_promotion_type MINIS. Ad group: promotion_type NATIVE_SERIES + native_series_id + identity_id / identity_type (the Series host account), or MINI_GAME + minis_id; optimization_goal and optimization_event per app_optimization_event_get. This is the in-app series and mini-game path the MCP can build right now, outside of Growth Max; mini drama apps themselves still go through Growth Max or regular App Promotion. The review panel (review_smart_plus_campaign) does not list MINIS as supported; use the text read-back report here.

## Known pitfalls

- One Smart+ campaign holds at most 30 adgroups; with CBO on, every adgroup must have the same goal, event and bid.
- Smart+ cannot have automated rules attached (optimizer_rule returns 40002).
- Smart+ has no PRODUCT_SALES; selling on TikTok Shop can only go through GMV Max.
