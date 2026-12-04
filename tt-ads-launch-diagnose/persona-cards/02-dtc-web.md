# Card 2 · DTC website e-commerce

DTC sellers who sell on their own website (Shopify, custom-built site, cross-border). For a first launch, secure Pixel events first, then build conversions. Small advertisers who have only run Traffic and say "lots of clicks but nobody buys" also enter here.

## Decision table (goal + account state → product)

| Goal | Account state | Product | Notes | What to tell the advertiser |
|---|---|---|---|---|
| Sell products (if they only say "run ads", ask along this row) | Pixel has shopping events fired within 7 days; catalog_get has a feed and many SKUs | **Catalog ads (Smart+ with Catalog, see ads-products/catalog-shopping.md)** | Default | Automated delivery with your product catalog (Smart+ Catalog Ads): with many SKUs the system picks which products to show automatically, as long as your catalog is synced. |
| Sell products | Pixel has shopping events; no Catalog or few SKUs | Website Conversions (non-Catalog) | | Website Conversions ads: optimized for purchases on your site. Good when you have few products or no synced catalog. |
| Sell products | Pixel has shopping events but none fired in the last 7 days | Advertiser reports ≥ 50 orders/week: still build optimized for purchase, and remind them to verify postback in Events Manager; under 50 orders: optimize for add to cart first | Describe the situation based on account facts | You said you get 60 orders a week, but your Pixel hasn't received a purchase in the last 7 days. We can build optimized for purchase now, and you check the postback in Events Manager at the same time. |
| Sell products | Pixel has add to cart (ON_WEB_CART) but no purchase event | Website Conversions optimized for add to cart, while adding CompletePayment | Don't say "not set up"; add to cart is not purchase, so don't write it as purchase-optimized | Your Pixel is installed and has recorded add-to-carts, but no purchases yet. We'll start by optimizing for add to cart, you add the purchase event, and once there are 50 purchases in 7 days we switch to purchase. |
| Sell products | Not even an add-to-cart event, or no Pixel | Web Traffic (Landing Page Views) to ramp up, while installing the Pixel and adding events | Don't build conversions; this is a bridge when events are missing, not the default for new advertisers | Traffic ads: bring people to your site first so the Pixel can collect purchase data, then switch to optimizing for purchase. |
| Sell products | pixel_list_get returned no event details, or a permission error | Go by what they report: ≥ 50 orders/week → purchase, otherwise add to cart. If adgroup_create then rejects the event, fall back to add to cart or Traffic and say why | Don't conclude "not set up" | I can't see your Pixel's event details from here. Based on the 60 orders a week you mentioned, we'll build optimized for purchase, and you check in Events Manager that purchases are reporting back. |
| Sell products, wants to control return | ≥ 20 purchases with value in 7 days, tool_vbo_status_check passes | VBO (switch optimization_goal=VALUE on top of the two options above) | Don't switch if the threshold isn't met | Value-Based Optimization (VBO): the system goes after people who spend more. It needs 20 purchases with value in 7 days first. |
| Sell products, sales happen on TikTok Shop | gmv_max_store_list_get has a shop | Go to Card 1 | Both cards apply; first ask where the sale happens | For the part you sell on TikTok Shop, that's your shop's automated shopping ads. We can set that up separately next time. |
| Awareness | Any | Brand auction, see Card 7 | | If you just want awareness, that's brand ads. |

Event selection: optimize for purchase (SHOPPING) only if the Pixel has purchase postback in the last 7 days or the advertiser reports ≥ 50 orders/week; if neither, optimize for add to cart (ON_WEB_CART) first; without even an add-to-cart event, go Traffic.

Not recommended by default: building conversions when events aren't reporting back; VBO or Cost Cap from day one; many SKUs without using Catalog.

## Asset checklist

Check before planning (Stage 3, the "What you have" step):

| Check | Tool | If missing |
|---|---|---|
| Account, currency, balance | advertiser_info_get | Balance 0: can still create; turn on after top-up |
| Pixel and events | pixel_list_get | Describe one of four states, never mixed: (1) No Pixel: pixel_create, then give install instructions (on Shopify, installing the TikTok app is enough); run Traffic meanwhile; (2) Pixel exists with only view or add to cart, no purchase event: say "installed, recorded add-to-carts, no purchases yet", optimize for add to cart, have them add CompletePayment; (3) Purchase event exists but no activity in the last 7 days: follow the "none fired in the last 7 days" row in the decision table; (4) Tool returned no event details or a permission error: say "I can't see the event details from here", go by what they report, remind them to verify in Events Manager. Use the event names returned; don't guess |
| Catalog and feed | catalog_get, diagnostic_catalog_get | No Catalog and many SKUs, three ways, pick by what they have: (a) a Shopify / WooCommerce / BigCommerce store: the TikTok app for that platform syncs the catalog and Pixel automatically (catalog_create's own notes link the apps; for Shopify it's apps.shopify.com/tiktok); (b) a product feed URL or CSV: get bc_id with bc_get, catalog_create (catalog_type ECOM, catalog_conf with region_code and currency), then catalog_feed_create with the feed URL or catalog_product_file_upload with the CSV, then catalog_eventsource_bind with the Pixel's pixel_code (the alphanumeric code, not the numeric pixel_id); catalog_product_upload also takes product objects directly, up to 5,000 per call; (c) neither: take the non-Catalog row, don't wait. Once it exists, confirm with catalog_get before taking the Catalog row. Feed errors: fix first |
| Running campaigns | campaign_get, filter objective_type for WEB_CONVERSIONS and TRAFFIC | Yes: go to the Operations branch (operate.md); campaigns with other objectives only (App etc.) don't count |
| Parallel hit: any eligible TikTok Shop | gmv_max_store_list_get | Yes: cross-check per routing.md; may go to Card 1 or add a parallel reminder |

Check only before creating (Stage 7, before creating the draft):

| Check | Tool | If missing |
|---|---|---|
| Landing page reachable | tool_url_validate | Unreachable: fix first |
| Identity and creatives | identity_get, identity_video_get, file_video_ad_search (search by product name, store name) | Per build.md Stage 6, search first, then ask; create as many ads as usable creatives found, aiming for the plan sheet's recommended number. No creatives: create campaign and adgroup, create the ad when creatives arrive; no identity: follow the identity handling in ads-products/web-conversions.md |
| VBO eligibility (for Operations) | tool_vbo_status_check | Not eligible: stay on Conversions |

## First launch (no campaign of this type in the account yet)

1. Goal and scope: website, hero product or all products, daily budget, target CPA or ROAS, location. If the advertiser doesn't know what a Pixel is, explain in one sentence and check it for them.
2. Don't proceed while any hard blocker found in Stage 3 is unresolved; before creating, run the "Check only before creating" items. Pixel events decide between conversions and Traffic; catalog_get must be checked and can't be skipped just because the advertiser didn't mention Catalog; take the Catalog row only when a feed is found.
3. One-sentence plan: product (the matching decision-table row), optimization event, daily budget (give a range per the Stage 4 bands in routing.md plus one recommended number, not below 20 USD), location, Lowest Cost (no bid cap), start with one ad group. For Smart+, also mention that automatic placements include Pangle and automated creative enhancements, which the advertiser can turn off.
4. Create after confirmation; parameters in ads-products/web-conversions.md or web-traffic.md, everything DISABLE.
5. Read back campaign, adgroup, ad; creative_ads_preview_create for the preview; adgroup_review_info_get for review status.
6. After confirmation, adgroup_status_update to turn on. Tell the advertiser: check spend and event counts the next day; at 7 days check whether purchases reached 50, then switch to purchase optimization.

## Operations (a Website Conversions or Traffic campaign is already running; flow in operate.md)

Primary-cause order specific to this card; check these first, then follow the general order in operate.md:
1. Event postback broken: pixel_list_get, check activity_status of the shopping events; clicks but no purchases → check this first
2. Creative fatigue: creative_report_get, CTR falling, frequency rising
3. Audience saturation: CPM rising, reach flat; expand with Lookalike (dmp_custom_audience_lookalike_create)
4. Bid too low or Cost Cap stuck: spend won't climb

Scaling: once CPA is stable over 7 days, adgroup_budget_update ≤ 30% per change; if budget goes up but volume doesn't, create a new ad group to expand the audience; at the "Next-step triggers" numbers, switch to VBO or Smart+ (ads-products/smart-plus.md).

Don't: change the event during the learning phase; add budget without adding creatives; change the event or audience of a running ad group (create a new one instead).

## Next-step triggers

- Purchase event exits the learning phase: ≥ 50 in 7 days with stable CPA → go to Operations.
- Shallow event ≥ 50 in 7 days → create a new adgroup and switch to SHOPPING.
- ≥ 20 purchases with value in 7 days and VBO eligibility passes → create a new VBO adgroup.
- Small Traffic advertiser: Pixel has purchase postback within 7 days → follow First launch to build conversions; leave the running Traffic alone.
