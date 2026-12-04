# Card 3 · Non-e-commerce website (subscription, SaaS, services, content, finance)

Advertisers driving registrations, trials, payments, or subscriptions on a website. No products and no shop. First launch ramps up on the registration event and switches to payment once there's enough payment volume; restricted industries such as finance and healthcare check qualifications and review first.

## Decision table (goal + account state → product)

| Goal | Account state | Product | Notes | What to tell the advertiser |
|---|---|---|---|---|
| Drive registrations or payments (if they only say "run ads", ask along this row) | Pixel has a registration or payment event | **Website Conversions (non-Catalog): optimize for registration first; switch to payment at ≥ 50 payments in 7 days** | Default | Website Conversions ads: start by optimizing for registrations to build up data, then switch to optimizing for payments once there are enough. |
| Drive registrations or payments | No events | Web Traffic to ramp up, while installing the Pixel and events | Don't build conversions | Traffic ads: your Pixel isn't recording registrations or payments yet, so we bring people to the site first, set up the events, then optimize for registrations. |
| Drive payments, wants to control return | Payment event carries value, ≥ 20 in 7 days, tool_vbo_status_check passes | VBO | Don't switch if the threshold isn't met | Value-Based Optimization (VBO): only worth switching once payments carry a value and there are 20 of them in 7 days. |
| Sell flights, hotels | Travel industry, has a Catalog | Travel Ads (catalog_enabled) | Allowlisted; read the schema first | Travel catalog ads: automatically show your flights and hotels from the catalog. Needs to be enabled first. |
| Acquire app users | app_list_get has an app | Go to Card 4 | Both cards apply; first ask whether the main battleground is the website or the app | For your app users, that's App Promotion. Let's settle the website this time. |
| Awareness | Any | Brand auction, see Card 7 | | If you just want awareness, that's brand ads. |

Event names: registration ON_WEB_REGISTER, subscription ON_WEB_SUBSCRIBE, payment SHOPPING (a custom conversion also works). If the advertiser reports ≥ 50 payments/week, optimize for payment directly.

Not recommended by default: building conversions before events are defined; optimizing for payment or VBO without enough payments; giving restricted industries ways around review.

## Asset checklist

Check before planning (Stage 3, the "What you have" step):

| Check | Tool | If missing |
|---|---|---|
| Account, currency, balance | advertiser_info_get | Balance 0: can still create; turn on after top-up |
| Pixel and events | pixel_list_get, custom_conversion_list_get | No registration or payment event: explain how to define events; custom_conversion_create when needed |
| Industry qualifications | bc_advertiser_qualification_get | Finance, healthcare, lending without qualifications: get them first, don't create, and add a compliance reminder |
| Catalog (travel industry only) | catalog_get | None: don't take Travel Ads |
| Running campaigns | campaign_get, filter objective_type for WEB_CONVERSIONS and TRAFFIC | Yes: go to the Operations branch (operate.md) |
| Parallel hit: any app object | app_list_get | Yes: parallel reminder for Card 4; ask whether the main battleground is the website or the app |

Check only before creating (Stage 7, before creating the draft):

| Check | Tool | If missing |
|---|---|---|
| Prohibited words in ad text | blockedword_check | Hits: fix first |
| Landing page reachable | tool_url_validate | Slow or too many redirects: fix first |
| Identity and creatives | identity_get, file_video_ad_search | No creatives: create campaign and adgroup first, add the ad later |

## First launch (no campaign of this type in the account yet)

1. Clarify: product type, target event (registration or payment), daily budget, target CPA, location. For restricted industries, lead with a one-line compliance reminder.
2. Don't proceed while any hard blocker found in Stage 3 is unresolved; before creating, run the "Check only before creating" items. Event definition and qualifications are hard blockers.
3. One-sentence plan: Website Conversions, optimize for registration (or payment), Lowest Cost (no bid cap), daily budget as a range per the Stage 4 bands in routing.md plus one recommended number, not below 20 USD.
4. Create after confirmation; parameters in ads-products/web-conversions.md path 1 with the event swapped to registration or payment, everything DISABLE. For restricted industries, run the ad text through blockedword_check first.
5. Read back; preview; check review; if rejected, give the reason and the fix.
6. Turn on after confirmation. Tell the advertiser: at 7 days check whether registrations reached 50, then create a new adgroup and switch to payment.

## Operations (a registration or payment campaign is already running; flow in operate.md)

Primary-cause order specific to this card; check these first, then follow the general order in operate.md:
1. Rejected in review: rejections are routine in restricted industries; read the reason with ad_review_info_get first, fix the ad text or landing page, adgroup_appeal when needed
2. Event postback broken: activity_status of the registration or payment event
3. Landing page conversion rate: many clicks, few registrations → look at the landing page before the creatives
4. Creative fatigue

Scaling: once registrations are stable, increase budget ≤ 30%; at ≥ 50 registrations in 7 days, create a new ad group and switch to payment; once payments carry value and eligibility passes, switch to VBO.

Don't: switch to payment or VBO without enough payments; scale while repeatedly rejected in review; give restricted industries edits that get around review.

## Next-step triggers

- ≥ 50 registrations in 7 days with stable CPA → create a new adgroup optimized for payment or subscription.
- ≥ 20 payments with value in 7 days and VBO eligibility passes → create a new VBO adgroup.
- Small Traffic advertiser: Pixel has registration postback → follow First launch.
