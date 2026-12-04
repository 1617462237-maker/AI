# Catalog ads (Catalog Ads, for DTC websites with many SKUs)

The default product for Card 2. Two ways to build it; take the first one first, since its parameters have been checked against the schema; the second is allowlist-only (whitelisted feature).

## Path 1 - Smart+ with a Catalog (schema verified)

Read pre-checks: catalog_get for catalog_id and the BC it belongs to (catalog_authorized_bc_id); pixel_list_get for pixel_id and shopping events; tool_targeting_search for location_ids; diagnostic_catalog_get for feed health.

smart_plus_campaign_create:

| Parameter | Value |
|---|---|
| objective_type | WEB_CONVERSIONS |
| sales_destination | WEBSITE (cannot be changed after creation) |
| catalog_enabled / catalog_type | true / ECOMMERCE |
| budget_optimize_on / budget_mode / budget | CBO on by default: BUDGET_MODE_DYNAMIC_DAILY_BUDGET + daily budget (budget_mode cannot be changed after creation) |
| operation_status | DISABLE |
| request_id, campaign_name | A new 64-bit integer as a string; catalog + date |

smart_plus_adgroup_create:

| Parameter | Value |
|---|---|
| promotion_type | WEBSITE |
| catalog_id / catalog_authorized_bc_id | From catalog_get; both are required |
| optimization_goal / optimization_event / pixel_id | CONVERT / SHOPPING / from pixel_list_get; to control return, use VALUE + deep_bid_type VO_MIN_ROAS + roas_bid, or VO_HIGHEST_VALUE |
| bid_type / billing_event | BID_TYPE_NO_BID / OCPM |
| targeting_optimization_mode / targeting_spec | AUTOMATIC; in targeting_spec give only location_ids (and language). Only for retargeting existing customers use MANUAL + shopping_ads_retargeting_type LAB1/LAB2 + shopping_ads_retargeting_actions_days |
| placement_type / placements | Automatic by default, including Pangle and Global App Bundle; cannot be changed after creation. If the user wants TikTok only: PLACEMENT_TYPE_NORMAL + ["PLACEMENT_TIKTOK"] |
| schedule_type / schedule_start_time | SCHEDULE_FROM_NOW + current UTC |
| operation_status / request_id | DISABLE / a new value |

smart_plus_ad_create: creative_list, each item with creative_info.ad_format; for catalog ads the products are pulled from the catalog by the system, and the video can be the advertiser's own post or from the creative library. Read the schema first, then fill in.

Read-back: smart_plus_campaign_get, smart_plus_adgroup_get, smart_plus_ad_get. After a successful read-back, if review_smart_plus_campaign is available, render the review panel (build.md, Stage 7).

Tell the user before creating: automatic placements include Pangle, and automated creative enhancements may alter the video; both can be turned off.

## Path 2 - Regular catalog Video Shopping Ads (allowlist-only, whitelisted feature)

campaign_create objective_type PRODUCT_SALES + campaign_product_source CATALOG (the schema marks Product Sales as allowlist-only); adgroup_create shopping_ads_type VIDEO, product_source CATALOG, catalog_id, catalog_authorized_bc_id, shopping_ads_retargeting_type OFF, promotion_type WEBSITE, optimization_goal CONVERT + pixel_id + SHOPPING; everything else as in web-conversions.md Path 1. If creation is rejected (permission-type error), do not retry; fall back to Path 1.

## Fallback

If Path 1 errors and it is not a parameter error (for example, the account has not been enabled for Smart+ catalog ads) → fall back to web-conversions.md Path 1 and build the non-catalog version; tell the user the catalog version can be added once it is enabled in Ads Manager. Few SKUs (a few dozen or fewer) should not come here in the first place.

## Known pitfalls

- The catalog and the Pixel must be bound as an event source (check with catalog_eventsource_bind_get); catalog ads without the binding get no shopping data.
- Fix feed errors first (diagnostic_catalog_get), otherwise products will not be shown.
- Smart+ objects cannot have automated rules attached (optimizer_rule returns 40002).
