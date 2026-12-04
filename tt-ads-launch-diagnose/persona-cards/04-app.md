# Card 4 · App growth

Advertisers driving app installs and in-app events. For a first launch, bind the app and connect the MMP, ramp up on MAI (optimize for installs) first, switch to AEO (optimize for in-app events) once there are enough events, and move to tROAS / HV once there are purchases with value. Restricted-industry key accounts and marketplace-type e-commerce apps get Operations only; no First launch is written for them.

## Decision table (goal + account state → product)

| Goal | Account state | Product | Notes | What to tell the advertiser |
|---|---|---|---|---|
| Drive installs and in-app events (if they only say "run ads", ask along this row) | App bound, MMP postback working, key event ≥ 50 in 7 days | **App Promotion · AEO (optimize for in-app events)** | Default | App Promotion optimized for key actions inside your app (registration, payment): your events are reporting back in enough volume, so we can go straight to finding people by action. |
| Drive installs and in-app events | New app, or event under 50 in 7 days | App Promotion · MAI (optimize for installs), switch to AEO once the threshold is met | | App Promotion optimized for installs first: events aren't at 50 yet, so we build up installs and switch to optimizing for actions once they are. |
| Drive installs and in-app events | Install postback present, no event postback | MAI (optimize for installs) | Don't pick AEO | App Promotion optimized for installs: you only have install postback, so we run it this way for now. |
| Drive installs and in-app events | Not even install postback | Connect the MMP first; build nothing | | Your MMP isn't sending installs back to TikTok yet. This has to be connected first, otherwise you won't see any results even if the ads run. |
| Drive purchases, wants to control return | ≥ 30 purchases with value in 7 days, tool_vbo_status_check passes | tROAS (Target ROAS) or HV (Highest Value) | Don't switch if the threshold isn't met | Value-based optimization: needs 30 purchases with value in 7 days first. |
| Re-engage existing users | dmp_custom_audience_list_get has an install audience | App Retargeting | Can run alongside once acquisition is stable | Retargeting ads: bring back people who installed but stopped using the app. Can run alongside acquisition once that's stable. |
| Only drive traffic to the store page | Any | App Traffic | | Store page traffic ads: only send people to the app store page, without optimizing for installs. Usually weaker than optimizing for installs directly. |
| Has a website version | pixel_list_get has website events | Go to Card 3 | Both cards apply; first ask which side is the focus this time | For your website users, that's Website Conversions ads. Let's settle the app this time. |
| New product launch needs awareness | Any | Brand auction, see Card 7; Reservation is reports only | | For launch awareness, that's brand ads. |

iOS 14.5+ needs a dedicated campaign, and about 90 installs a day are needed before SKAN data shows; one adgroup each for iOS and Android, never mixed.

Not recommended by default: AEO with no event postback; tROAS / HV from day one; batch copying with no cap; writing a First launch for marketplace-type clients.

## Asset checklist

Check before planning (Stage 3, the "What you have" step):

| Check | Tool | If missing |
|---|---|---|
| Account, currency, balance | advertiser_info_get | Balance 0: can still create; turn on after top-up |
| App object and MMP | app_list_get, app_info_get | No app: app_create and bind the MMP; give the advertiser the steps |
| Available optimization events | app_optimization_event_get (objective APP_PROMOTION, app_promotion_type, optimization_goal) | No events: MAI only |
| Retargeting events and audiences (for re-engagement) | app_optimization_event_retargeting_get, dmp_custom_audience_list_get | No audience: build one from app activity |
| Industry qualifications, quota (for key accounts) | bc_advertiser_qualification_get, campaign_quota_info_get | Missing qualifications: don't create; quota full: clean up first |
| Running campaigns | campaign_get, filter objective_type for APP_PROMOTION | Yes: go to the Operations branch (operate.md) |
| Parallel hit: any website events | pixel_list_get | Yes: parallel reminder for Card 3 |

Check only before creating (Stage 7, before creating the draft):

| Check | Tool | If missing |
|---|---|---|
| VBO eligibility (for Operations) | tool_vbo_status_check | Not eligible: stay on AEO |
| Creatives and identity | file_video_ad_search, identity_get | No creatives: create down to the adgroup first |

## First launch (no campaign of this type in the account yet)

1. Clarify: platform (iOS, Android, both), goal (installs or events), daily budget, target CPI, which MMP they use (for example AppsFlyer, Adjust), location.
2. Don't proceed while any hard blocker found in Stage 3 is unresolved; before creating, run the "Check only before creating" items. App object and install postback are hard blockers: no install postback, no campaign.
3. One-sentence plan: App Promotion, optimize for installs (MAI) first, Lowest Cost (no bid cap), daily budget as a range per the Stage 4 bands in routing.md plus one recommended number, one ad group each for iOS and Android, a separate campaign for iOS 14.5+.
4. Create after confirmation; parameters in ads-products/app-promotion.md, everything DISABLE.
5. Read back; preview; check review.
6. Turn on after confirmation. Tell the advertiser: watch each platform separately; once installs reach 50 in 7 days and events are reporting back, switch to AEO.

## Operations (an App Promotion campaign is already running; flow in operate.md)

Primary-cause order specific to this card; check these first, then follow the general order in operate.md:
1. Attribution postback broken: app_optimization_event_get to check whether the event is still available; reports show installs but no events
2. iOS dedicated campaign has thin data: under about 90 installs a day, SKAN data isn't readable; look at Android first
3. Target too aggressive: AEO event too deep, or tROAS target above history; spend shrinks
4. Creative fatigue; rising rejection rate in restricted industries

Scaling: switching MAI → AEO once stable, and AEO → tROAS once stable, both via a new ad group; increase budget ≤ 30%; turn on Retargeting once there's an install audience. Key-account batching: campaign_copy_task_create ≤ 20 objects per run; confirm if the budget exceeds 3x the source object; campaign_copy_task_check when done.

Don't: change the goal during the learning phase; mix iOS and Android in one group; keep copying while the rejection rate rises; batch with no cap.

## Next-step triggers

- MAI ≥ 50 installs in 7 days with event postback (iOS ≥ 90 per day) → create a new adgroup and switch to AEO.
- After AEO exits the learning phase, ≥ 30 purchases with value in 7 days → create a new adgroup and switch to tROAS / HV.
- Acquisition cost rising and an install audience exists → create a new Retargeting adgroup.
