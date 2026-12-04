# Brand auction (Reach, Video Views, Engagement) and Reservation (read-only)

Read pre-checks: advertiser_info_get for the currency; tool_targeting_search for location_ids; ad_audience_size_estimate for audience size; identity_get for identities.

## campaign_create

objective_type REACH / VIDEO_VIEWS / ENGAGEMENT; budget_mode BUDGET_MODE_INFINITE; operation_status DISABLE; request_id. Ad groups under these three objectives do not pass promotion_type.

## adgroup_create

| Path | Parameters |
|---|---|
| Reach with frequency cap | optimization_goal REACH; billing_event CPM; frequency + frequency_schedule (example: 2 and 3 = at most 2 times in 3 days) |
| Video Views, 6-second | optimization_goal ENGAGED_VIEW; billing_event CPV; bid_display_mode CPV (must be passed); for 15-second use ENGAGED_VIEW_FIFTEEN |
| Engagement, followers / profile visits | optimization_goal FOLLOWERS or PAGE_VISIT; billing_event OCPM |
| Consideration | No separate objective. Start with VIDEO_VIEWS + optimization_goal ENGAGED_VIEW_FIFTEEN (15-second), or ENGAGEMENT + FOLLOWERS, depending on whether the user wants people to "watch through" or "interact"; which optimization_goal the BA Consideration in the Product Tag maps to is unverified; the first version builds on 15-second views |

Shared: bid_type BID_TYPE_NO_BID + pacing PACING_MODE_SMOOTH (only when the user wants to control CPM or CPV use BID_TYPE_CUSTOM + bid_price, getting the value from tool_bid_recommend first; if unavailable, ask the user); budget_mode uses BUDGET_MODE_DAY (dynamic daily budget for these three objectives is allowlist-only, a whitelisted feature) or, with a promotion window, BUDGET_MODE_TOTAL + SCHEDULE_START_END; daily budget ≥ 20 USD, and in testing Video Views below 20 was rejected; lifetime budget ≥ 20 × number of days; location_ids; placement_type PLACEMENT_TYPE_NORMAL + ["PLACEMENT_TIKTOK"]; operation_status DISABLE; request_id.

## ad_create

Same as web-conversions.md; brand ads commonly use Spark Ads (tiktok_item_id + identity). Read the schema first.

## Reservation (TopView, Top Feed, Pulse, R&F)

Read-only: rf_contract_query_get for orders and contracts; report_integrated_get for actual reach, frequency and VTR; bc_invoice_get and bc_account_cost_get for billing. Output the completion rate of actual volume against the reserved volume.

Don't: adgroup_rf_create, adgroup_rf_update, rf_order_cancel. If the user wants to change the schedule or cancel, tell them to go through TikTok sales.

## Known pitfalls

- Video Views billing_event can only be CPV; passing OCPM is rejected.
- Reach frequency caps: no more than 4 times per day; frequency_schedule ≤ 30 days.
- Do not switch these three objectives to a conversion objective; changing the objective means rebuilding.
