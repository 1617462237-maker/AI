# Manual Shop Ads (TikTok Shop, when the user explicitly wants to control products and bids themselves)

Card 1 decision table, row 3. Less than 1% of Shop Ads; do this only when the user explicitly asks for it, and explain that the vast majority of sellers use GMV Max.

Read pre-checks: gmv_max_store_list_get for store_id and store_authorized_bc_id; store_product_get for products; identity_get for identities; tool_targeting_search for location_ids.

campaign_create: objective_type PRODUCT_SALES; campaign_product_source STORE; budget_mode BUDGET_MODE_INFINITE; operation_status DISABLE; request_id. The schema marks Product Sales as allowlist-only (whitelisted feature); if rejected, stop and go back to GMV Max.

adgroup_create, three kinds:

| Type | Parameters |
|---|---|
| Video Shopping Ads | shopping_ads_type VIDEO; product_source STORE; store_id + store_authorized_bc_id; promotion_type VIDEO_SHOPPING; optimization_goal CONVERT or VALUE (VALUE goes with deep_bid_type VO_MIN_ROAS + roas_bid, range 0.01 to 20) |
| Product Shopping Ads (product cards) | shopping_ads_type PRODUCT_SHOPPING_ADS; product_source STORE; store_id + store_authorized_bc_id; promotion_type TIKTOK_SHOP; do not pass catalog parameters |
| Live Shopping Ads | shopping_ads_type LIVE; promotion_type LIVE_SHOPPING; identity_id + identity_type required; optimization_goal MT_LIVE_ROOM or PRODUCT_CLICK_IN_LIVE |

Shared: billing_event OCPM; bid_type BID_TYPE_NO_BID + pacing PACING_MODE_SMOOTH; budget_mode BUDGET_MODE_DYNAMIC_DAILY_BUDGET, budget ≥ 20 USD; schedule SCHEDULE_FROM_NOW + current UTC; location_ids; placements only support ["PLACEMENT_TIKTOK"]; operation_status DISABLE; request_id. spending_power and saved_audience_id are not supported.

ad_create: Video Shopping with products (product_specific_type and product IDs); read the schema first.

Read-back: adgroup_get; review: adgroup_review_info_get; enable: adgroup_status_update.

## Known pitfalls

- When the store's exclusive authorization has been given to a different account, nothing can be created here either; handle the authorization first as described in gmv-max.md.
- Ad groups under the same campaign must be either all CATALOG, or a mix of STORE / SHOWCASE; you cannot have both kinds.
