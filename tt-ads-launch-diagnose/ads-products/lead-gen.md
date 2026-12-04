# Lead Generation (forms, messaging, click-to-call)

Read pre-checks: advertiser_info_get for the currency; term_check for the lead generation terms; page_get (business_type LEAD_GEN, status PUBLISHED) for page_id; pixel_list_get for the FORM event; tool_targeting_search for location_ids; identity_get for identities.

## campaign_create

objective_type LEAD_GENERATION; budget_mode BUDGET_MODE_INFINITE; operation_status DISABLE; request_id.

## adgroup_create

| Path | Parameters |
|---|---|
| Instant Form | promotion_type LEAD_GENERATION; promotion_target_type INSTANT_PAGE; optimization_goal LEAD_GENERATION; billing_event OCPM; do not pass pixel_id; page_id goes on the ad level |
| Web Form (Website form) | promotion_type LEAD_GENERATION; promotion_target_type EXTERNAL_WEBSITE; optimization_goal CONVERT + pixel_id + optimization_event FORM; billing_event OCPM. Without a FORM event the only option is optimization_goal CLICK (no pixel), in which case Instant Form is the better choice |
| TikTok Direct Messages (1P) | promotion_type LEAD_GEN_CLICK_TO_TT_DIRECT_MESSAGE; optimization_goal defaults to CLICK; uses the TikTok identity already linked to the account. Open only to advertisers registered in APAC and LATAM; other regions are allowlist-only (whitelisted feature) |
| Third-party messaging (3P: WhatsApp, Messenger, Zalo, LINE) | promotion_type LEAD_GEN_CLICK_TO_SOCIAL_MEDIA_APP_MESSAGE; optimization_goal CONVERSATION (optimizes for conversations started) or CLICK; messaging_app_type determines the account parameters: WHATSAPP passes phone_region_code + phone_region_calling_code + phone_number (get the region code from tool_phone_region_code_get; the number must match the one linked in MMT); MESSENGER passes messaging_app_account_id = Facebook Page ID; LINE passes the LINE Business ID; ZALO passes the Official Account ID or phone number. With CONVERSATION, LINE and IM_URL cannot be selected, and message_event_set_id may be required (look up matched_event_set with ctm_message_event_set_get). Open only to advertisers registered in APAC |
| Click-to-call | promotion_type LEAD_GEN_CLICK_TO_CALL; optimization_goal CLICK |

Shared: bid_type BID_TYPE_NO_BID + pacing PACING_MODE_SMOOTH; budget_mode BUDGET_MODE_DYNAMIC_DAILY_BUDGET, budget ≥ 20 USD; schedule SCHEDULE_FROM_NOW + current UTC; location_ids; placement_type PLACEMENT_TYPE_NORMAL + ["PLACEMENT_TIKTOK"]; operation_status DISABLE; request_id.

## Multi-store (Multiple Location, about 1% in the PRD)

The MCP has no separate multi-store tool. Approach: under one campaign, create one ad group per store, with location_ids set to the cities found via tool_targeting_search or zipcode_ids (ZIP codes are supported in the US); form or click-to-call per the paths above; put the store name in the name. Whether store assets (the store list in Business Center) can be referenced directly is unverified; if nothing is found, group manually as above.

## Auto Ads (automotive inventory ads, allowlist-only, whitelisted feature)

campaign_create objective_type LEAD_GENERATION or WEB_CONVERSIONS, catalog_enabled=true (the schema states this is only for Automotive Ads); requires a vehicle catalog (check with catalog_get whether there is an automotive catalog). For the vehicle parameters on the adgroup and ad levels, read the schema first; if creation is rejected (permission-type), stop, tell the user it has to be enabled first, and go with forms or click-to-call this time.

## When there is no Instant Form

The MCP has no tool for creating forms. Draft the form for the user: title, 3 to 5 questions (name, phone, one qualifying question), privacy policy link, thank-you message. Have the user build and publish it in the Instant Form editor in Ads Manager, then confirm with page_get that you have the page_id. The campaign and adgroup can be created first; the ad waits for the form.

## ad_create

Instant Form: creative_list carries page_id, video, identity, ad_text, call_to_action. Web Form: landing_page_url is the form page. Read the schema first, then fill in.

## Lead export

lead_get reads by page_id or adgroup; for large volumes use page_lead_task_create + page_lead_task_download. Connecting a CRM: crm_list_get to see whether one exists, crm_create to create the event set; only after that talk about optimizing for lead quality.

## Known pitfalls

- If the lead generation terms have not been accepted, create fails outright; term_confirm requires the user's explicit consent.
- More than 5 form fields and lead volume drops noticeably.
- Smart+ Lead (smart_plus_campaign_create objective LEAD_GENERATION) belongs in the operations stage; not for the first launch. When it is created, the review panel step in build.md Stage 7 applies (review_smart_plus_campaign, if available).
