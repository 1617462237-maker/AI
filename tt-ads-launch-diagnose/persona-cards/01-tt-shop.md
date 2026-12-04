# Card 1 · TikTok Shop seller

Sellers with a TikTok Shop who sell through GMV Max. New sellers build one campaign from scratch; established sellers scale or diagnose. Manual Shop Ads account for under 1% of usage and are not recommended by default.

## Decision table (goal + account state → product)

| Goal | Account state | Product | Notes | What to tell the advertiser |
|---|---|---|---|---|
| Sell products (if they only say "run ads", ask along this row) | Shop authorized and is_gmv_max_available, products eligible | **GMV Max Product** | Default | Automated shopping ads for your shop (GMV Max): the system picks the products and videos itself and optimizes for shop orders. New shops can ramp up too. |
| Sell products | No shop, or the shop's is_gmv_max_available is false, or exclusive authorization was given to another account | First give the steps to authorize or switch accounts; if they're in a hurry, run Web Traffic to the shop (landing page is the shop's or product's TikTok Shop link; ask the advertiser for it) | GMV Max cannot be created; don't try | Your shop can't use automated shopping ads (GMV Max) yet. You first need to authorize ads for this account in your Shop backend. If you're in a hurry, you can run traffic ads to bring people into the shop in the meantime. |
| Sell products, and explicitly wants to control products and bids | Shop authorized | Manual Shop Ads (Video / Product Shopping) | Only when the advertiser asks for it by name; explain that very few sellers use it | Shop ads where you pick the products and set the bids yourself: you get finer control, but the vast majority of sellers get better results with the automated version. |
| LIVE shopping | gmv_max_identity_get returns an identity with live_gmv_max_available | Live GMV Max | Can run in parallel with Product | Automated LIVE shopping ads (Live GMV Max): brings people into your LIVE room while you're streaming, and can run alongside product ads. |
| LIVE shopping | No LIVE identity | GMV Max Product, and show the tiktok_identity_connect_ui card for the account that goes LIVE; after they scan it, check gmv_max_identity_get for live_gmv_max_available before offering Live GMV Max | | For LIVE ads you first need to connect the TikTok account that goes LIVE to your ad account; I can show you the QR code for that, and once it's connected we can set up the LIVE ad. |
| Sell products, but sales happen on their own website | pixel_list_get shows website events | Go to Card 2 | Both cards apply; first ask where the sale happens | For the part you sell on your own website, that's Website Conversions ads. We can set that up separately next time. |
| Awareness | Any | Brand auction Reach / Video Views, see Card 7 | | If you just want awareness, that's brand ads, measured by how many people see or finish watching. |

Not recommended by default: manual Shop Ads as the default; creating GMV Max when the shop is not authorized; using Promote (TikTok's in-app one-tap boost) instead of GMV Max.

## Asset checklist

Check before planning (Stage 3, the "What you have" step):

| Check | Tool | If missing |
|---|---|---|
| Account, currency, balance | advertiser_info_get | Balance 0: can still create; tell the advertiser to top up before turning it on |
| Shop eligible for GMV Max, exclusive authorization | gmv_max_store_list_get | No shop or not eligible: give the authorization steps, don't create. Exclusive authorization empty: after the advertiser confirms, gmv_max_exclusive_authorization_create to authorize this account. Authorized to another account: don't touch it; tell the advertiser to change the authorization or switch accounts |
| Whether store-wide promotion is allowed | gmv_max_store_shop_ad_usage_check_check | Not allowed: switch to selected products |
| Eligible products | store_product_get (ad_creation_eligible=GMV_MAX) | No products that are AVAILABLE and UNOCCUPIED: prompt them to list products or check review |
| Recommended ROAS and budget | gmv_max_bid_recommend_get | Unavailable: ask the advertiser for their break-even point and start ROAS at 1.2x that |
| Running GMV Max | gmv_max_campaign_get | Yes: go to the Operations branch (operate.md); campaigns with other objectives only don't count |
| LIVE identity (needed for the two "LIVE shopping" rows of the decision table) | gmv_max_identity_get (live_gmv_max_available), identity_live_get | None: for LIVE shopping, show the tiktok_identity_connect_ui card (advertiser_id + bc_id, SKILL.md "UI tools") for the account that goes LIVE, then re-read gmv_max_identity_get; scanning alone doesn't make it LIVE-eligible. Not needed for product-only with auto-selected videos |
| Parallel hit: any website shopping events | pixel_list_get | Yes: cross-check per routing.md; may go to Card 2 or add a parallel reminder |

Check only before creating (Stage 7, before creating the draft):

| Check | Tool | If missing |
|---|---|---|
| Publishing identity | gmv_max_identity_get | None: auto-generate from product images, not a blocker; required for LIVE |

## First launch (no campaign of this type in the account yet)

1. Goal and scope: all products or selected products, daily budget, target ROAS or break-even point. Ask everything in one go; ask only for what's missing.
2. Don't proceed while any hard blocker found in Stage 3 is unresolved; before creating, run the "Check only before creating" items. Shop authorization and eligible products are hard blockers.
3. One-sentence plan: Product GMV Max, all products or N products, daily budget X, target ROAS Y (recommended value), and state clearly that "it starts delivering and spending as soon as it's created; with a 0 balance it only spends after you top up." If the budget is below the recommended minimum, explain the impact and let the advertiser decide.
4. Create only after the advertiser sees the line above and says to create ("just build it" doesn't count, because creating means spending). Parameters in ads-products/gmv-max.md. Naming: product or "All products" + date.
5. Read back with campaign_gmv_max_info_get to verify scope, budget, ROAS, and status; fix any mismatch.
6. Tell the advertiser: GMV Max enters delivery as soon as it's created (see the pause handling in gmv-max.md); check spend and ROAS the next day; don't change ROAS within the first 7 days.

## Operations (a GMV Max campaign is already running; flow in operate.md)

Primary-cause order specific to this card; check these first, then follow the general order in operate.md:
1. Products delisted or occupied by another GMV Max (store_product_get: status, gmv_max_ads_status)
2. ROAS target above the recommended value (compare gmv_max_bid_recommend_get against roas_bid)
3. LIVE ads: the stream isn't live or the identity has expired (identity_live_get)
4. Creative fatigue: product videos running for more than 2 weeks (gmv_max_video_get, gmv_max_report_get by product)

Reports use gmv_max_report_get, pulled once by campaign and once by product. Increase budget with campaign_gmv_max_update, ≤ 30% per change; add products or videos with gmv_max_creative_update; with a LIVE identity, a new Live GMV Max can be created in parallel.

Don't: lower the target as soon as ROAS dips (lower it only when confirmed too high); run only 1 to 2 products; change budget and ROAS at the same time; create manual Shop Ads as a replacement.

## Next-step triggers

- 3 consecutive days of spend with ROAS within the target range → go to Operations.
- 7-day ROAS more than 20% below the 30-day average while spend holds → rotate creatives and products first.
- No spend for 3 days → check balance, review, whether ROAS is too high, whether products are delisted; change only one thing at a time.
