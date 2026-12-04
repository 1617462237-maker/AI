# Web Traffic (the scaling path when there are no events)

Purpose: the Pixel has no shopping events, or the store is not yet authorized and the advertiser urgently needs traffic. The goal is to get events firing first; once a purchase fires within 7 days, go back to the conversion path and leave the running Traffic alone.

campaign_create: objective_type=TRAFFIC, budget_mode=BUDGET_MODE_INFINITE, operation_status=DISABLE, request_id.

adgroup_create:

| Parameter | Value |
|---|---|
| promotion_type | WEBSITE |
| optimization_goal / billing_event | Landing Page View: TRAFFIC_LANDING_PAGE_VIEW + OCPM (default; closer to real visits). Click: CLICK + CPC; bid_type BID_TYPE_NO_BID also works; only when the user wants to control cost per click use BID_TYPE_CUSTOM + bid_price, getting the value from tool_bid_recommend first; if unavailable, ask the user and never make one up. In the PRD overall numbers, Click is 49% and Landing Page View 30%; both are common |
| bid_type / pacing | BID_TYPE_NO_BID + PACING_MODE_SMOOTH |
| budget_mode / budget | BUDGET_MODE_DYNAMIC_DAILY_BUDGET; USD ≥ 20; new advertisers 20 to 50 a day, run for 2 weeks |
| schedule | SCHEDULE_FROM_NOW + current UTC |
| location_ids | tool_targeting_search |
| placements | PLACEMENT_TYPE_NORMAL + ["PLACEMENT_TIKTOK"] |
| operation_status | DISABLE |

No pixel_id needed. ad_create is the same as web-conversions.md.

Do at the same time: if there is no Pixel, pixel_create and give installation instructions; if there is a Pixel, have the user add ViewContent, AddToCart and CompletePayment. Agreement: once pixel_list_get shows the purchase event firing within 7 days, create a new conversion adgroup.
