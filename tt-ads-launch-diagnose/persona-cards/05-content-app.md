# Card 5 · Content apps (mini dramas, TikTok Series, mini games)

Publishers of mini dramas, Series, and mini games: one campaign per title, almost all new advertisers. The normal path is managed delivery through Growth Max.

**Limitation in this version**: the current TikTok Ads MCP has no tool for creating Growth Max; don't force it with campaign_create. What can be done, how to give Ads Manager steps, and how to bridge are in ads-products/growth-max.md.

## Decision table (goal + account state → product)

| Goal | Account state | Product | Notes | What to tell the advertiser |
|---|---|---|---|---|
| Promote a mini drama or mini game (if they only say "run ads", ask along this row) | App bound, payment event reporting back | **Growth Max (Mini Dramas / Mini Games)**, one campaign per title | Default; MCP can't create it, give the Ads Manager steps | Managed delivery for mini dramas and mini games (Growth Max), one campaign per title: right now this has to be built in Ads Manager, and I'll give you the steps. |
| Promote in-app paid episodes | Has a Series asset | Growth Max Series | Same as above | Managed delivery for in-app paid episodes (Growth Max Series), also built in Ads Manager. |
| Promote a mini drama or mini game, and wants to build via MCP right now | Payment event reporting back | Mini drama app: regular App Promotion AEO as a bridge (ads-products/app-promotion.md); Series and mini games: Smart+ Minis (ads-products/smart-plus.md) | Only with the advertiser's agreement; explain it's weaker than Growth Max | As a bridge, regular App Promotion optimized for payments: we can build it right now, but results won't match managed delivery. |
| Promote a mini drama or mini game | Payment event not reporting back | Connect the MMP first; build nothing | | Your payment event isn't reporting back to TikTok yet. Connect your MMP first, otherwise the system can't tell who's paying. |
| New title launch needs awareness | Any | Brand auction Video Views, see Card 7 | | For launch awareness, that's brand video view ads. |

Not recommended by default: multiple titles in one campaign; a budget too low to accumulate payments; frequent changes to the target ROAS.

## Asset checklist

Check before planning (Stage 3, the "What you have" step):

| Check | Tool | If missing |
|---|---|---|
| Account, currency, balance | advertiser_info_get | Balance 0: prompt a top-up |
| App object and payment event | app_list_get, app_optimization_event_get | Payment event not reporting back: connect the MMP first, don't create |
| TikTok Series (in-app paid episodes) asset | identity_native_series_get | None: don't take the Series row |
| Running campaigns and performance | campaign_get, report_integrated_get | Yes: go to the Operations branch (operate.md) |

Check only before creating (Stage 7, before creating the draft):

| Check | Tool | If missing |
|---|---|---|
| Content clips | identity_video_get, file_video_ad_search | No clips: make 5 highlight clips first |

## First launch (no campaign of this type in the account yet)

1. Clarify: which title, goal (payment or installs), daily budget, target ROAS, location.
2. Don't proceed while any hard blocker found in Stage 3 is unresolved; before creating, run the "Check only before creating" items. Payment postback is a hard blocker.
3. Lay out the two paths (steps in ads-products/growth-max.md): Growth Max, built in Ads Manager; or regular App Promotion AEO built via MCP now as a bridge. Let the advertiser choose.
4. Create only if they choose the bridge; parameters in the AEO row of ads-products/app-promotion.md, one campaign per title, everything DISABLE.
5. Read back; check review.
6. Turn on after confirmation; check spend and payment ROAS the next day.

## Operations (a drama or mini-game campaign is already running; flow in operate.md)

Primary-cause order specific to this card; check these first, then follow the general order in operate.md:
1. Content status: title taken down, Series unavailable (identity_native_series_get)
2. Clip fatigue: the same batch of clips running for more than 1 week; swap in 5 new highlights
3. ROAS target too high: payment ROAS 20% below the 30-day average → rotate clips first, then look at the target

Growth Max campaign budget and target are changed in Ads Manager; MCP only reads reports (report_integrated_get). Smart+ Minis and regular App Promotion follow the general actions. To scale, prefer adding titles and running several titles in parallel; budget ≤ 30% per change.

Don't: multiple titles in one campaign; frequent changes to the target ROAS; a budget too low to accumulate payments.

## Next-step triggers

- 3 consecutive days of spend with ROAS within range → increase budget, add titles.
- ROAS 20% below the 30-day average → rotate clips, check content status.
