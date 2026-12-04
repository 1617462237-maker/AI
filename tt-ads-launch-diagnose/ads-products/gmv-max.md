# GMV Max (TikTok Shop)

## Pre-checks (fixed order)

1. gmv_max_store_list_get: pick the store with is_gmv_max_available=true and note its store_id and store_authorized_bc_id. Check exclusive_authorized_advertiser_info: empty → after the user confirms, run gmv_max_exclusive_authorization_create to authorize this account (costs nothing); this account → use it directly; a different account → do not touch it, tell the user to change the authorization or switch accounts, and this card ends here.
2. Product, all products (store-wide): gmv_max_store_shop_ad_usage_check_check and look at promote_all_products_allowed; if not allowed, switch to selected products.
3. Selected products: store_product_get (ad_creation_eligible=GMV_MAX); take only item_group_id values with status=AVAILABLE and gmv_max_ads_status=UNOCCUPIED, up to 400.
4. Identity: gmv_max_identity_get. Product can be left out (product images are used); if passed, take identities with product_gmv_max_available=true, 0 to 20 of them. Live must have exactly 1 identity with live_gmv_max_available=true.
5. gmv_max_bid_recommend_get for the recommended roas_bid and budget values.
6. Payment: campaign_gmv_max_create needs a valid payment method on the ad account and returns "Complete payment to continue." without one (same for PRODUCT and LIVE). Two different things: no payment method blocks creation; a zero balance with a payment method does not (see Pause handling). If the account has no payment method, or the create call returns that message, show the payment_setup_ui card with intent SETUP_PAYMENT_METHOD (advertiser_id + bc_id, SKILL.md "UI tools") and create only after they come back and say it's done; don't resend the call before that. No card available → give the Ads Manager billing path.
7. Identity for hand-picked posts: with product_video_specific_type CUSTOM_SELECTION, every entry in item_list needs its identity_info; a post whose account has no identity can't be used. Show the tiktok_identity_connect_ui card, then confirm with identity_get / gmv_max_identity_get before using it. For LIVE, the identity must also have live_gmv_max_available=true; scanning the code doesn't guarantee that, so read it back.

## Parameter presets - Product

| Parameter | Value |
|---|---|
| shopping_ads_type | PRODUCT |
| optimization_goal | VALUE (the only allowed value) |
| deep_bid_type | VO_MIN_ROAS (the only allowed value); roas_bid required, one decimal place |
| roas_bid | Recommended value; if the user gives a break-even point, start at 1.2x that, and don't go much above the recommended value |
| budget | Daily budget, not below the recommended minimum; if the user insists on less, use the user's number and explain the impact |
| product_specific_type | ALL (store-wide) or CUSTOMIZED_PRODUCTS + item_group_ids |
| product_video_specific_type | AUTO_SELECTION (identity_list optional); only when the user explicitly asks for specific posts use CUSTOM_SELECTION + item_list |
| schedule_type / schedule_start_time | SCHEDULE_FROM_NOW, current UTC time "YYYY-MM-DD HH:MM:SS" |
| request_id | A new 64-bit integer as a string |
| campaign_name | Product name or "All products" + date |
| store_id / store_authorized_bc_id | From store_list |

For Live, change only: shopping_ads_type=LIVE, identity_list with exactly one LIVE identity, and do not pass any product_* parameters.

## Pause handling

campaign_gmv_max_create has no operation_status; the campaign starts delivering as soon as it is created. Therefore:
- Budget and ROAS must be confirmed by the user before creation ("let the user see what will be created" and "the user explicitly says go" are merged into this one step; make it clear that "it starts delivering and spending as soon as it's created").
- An account with a balance of 0 can create first; it will not spend. Remind the user that delivery starts automatically after they top up.
- If the user wants to create first and review afterwards: right after creation, read back with campaign_gmv_max_info_get, then ask whether to pause; pause by changing the status with campaign_gmv_max_update (this parameter is unverified; if it fails, say so honestly and give the Ads Manager path).

## Read-back and operations

- Read-back: campaign_gmv_max_info_get to verify product scope, budget, roas_bid and status.
- Reports: gmv_max_report_get, pulled once per campaign and once per product.
- Change budget / ROAS: campaign_gmv_max_update, one item per change, budget change ≤ 30% per step.
- Add videos: gmv_max_creative_update.

## Known pitfalls

- Smart+ has no PRODUCT_SALES objective; the API rejects it outright (40002). Selling on TikTok Shop can only go through GMV Max.
- If the store's exclusive authorization has been given to a different ad account, nothing can be created; switch accounts or change the authorization first.
- Products occupied by another GMV Max campaign (gmv_max_ads_status not UNOCCUPIED) cannot be selected again.
