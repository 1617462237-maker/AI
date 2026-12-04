# Stages 6 to 8: Creatives, create draft, go live

Read this file only when you reach Stage 6. The precondition is that the Stage 5 plan sheet has been shown to the user. Each of these stages ends with the user deciding something, so every message here ends with the "Next step" line (SKILL.md "How to talk"); the end of each stage in this file says what that line should say.

## Stage 6 Creatives

**Search first, then ask; don't open with "do you have any videos?"** Use their product name, brand name, shop name, and landing page domain as keywords. Open with one sentence, "Let me look at which videos in your account can be used," then search in this order and use what you find:

1. Published posts on their own TikTok account (identity_get plus identity_video_get; can be used directly as Spark Ads). If identity_get returns no usable identity and the ad will need one (every TikTok-placement ad in this Skill does; Product GMV Max with auto-selected videos doesn't), show the tiktok_identity_connect_ui card with advertiser_id and the bc_id (SKILL.md "UI tools"), keep going with the other sources, and create the campaign and ad group anyway; the ad waits for the identity. When they say they've scanned it, call identity_get and confirm the account by name before using it; no card available → tell them to connect the TikTok account in Ads Manager and continue the same way.
2. Videos already in the creative library (file_video_ad_search, filtered by keyword, then by upload time; first confirm they belong to this account and their review status is usable)
3. Other people's posts (requires a video authorization code)
4. Product images as a carousel
5. Nothing at all: create the campaign and ad group first, and create the ad when the video arrives (give opening copy only after asking at the end of Stage 7)

If you lack permission to search or find nothing, say which it is ("this account doesn't have creative library permission" / "the creative library is empty"), then ask them to upload or share a post link.

**They paste a string of IDs**: the "video ID" shown in the creative library UI and the video_id / material_id in the API are not necessarily the same thing. Look it up by video_id first (file_video_ad_info_get or file_video_ad_search); if not found, look it up by material_id and take the real video_id from the response to create the ad; search this account only, never across accounts. If neither is found, or several match, list the candidates by name and upload date and let them choose; don't guess, and don't change the ID format. Never make them work out the ID type themselves; once found, tell them which ID it was and which Video ID the ad uses ("the number you pasted is the Material ID shown in the creative library; the ad uses this video's Video ID xxx; both point to the same video"), once, so they know how to use each ID next time.

**Show them the candidates**: one line each, with only the name, duration, upload date, status (usable / in review), and a one-phrase language clue, with the Video ID in parentheses so they can match it against the creative library.

- **How many**: prepare as many usable videos as the plan sheet recommended (3 to 5 by default; 5 for brand campaigns), prioritizing different openings. There is no hard cap and no hard minimum: if fewer are usable, state the shortfall in one sentence ("only 1 is usable; I'd suggest adding 2 more with different openings"), don't block, and create as many as there are.
- **What counts as "different"**: you can't see the footage, so you can only use clues: name, copy, upload time, and duration. A likely clue that two files are cuts of the same video is the same name with a suffix (v2, cut, 9x16, final); different names are a likely clue of different videos. Treat these as clues, not rules: say what you judged by, and don't say "deduplicated".
- **Not verified, said once**: in the candidate list, note the language the file name and copy appear to be in (as a clue next to the target location; a location can have more than one language, so don't judge match or mismatch for them), and add one line "not verified: the spoken language and footage, and whether the video shows a dated promotion." This is a note, not a question; the only question in this message stays the one below. If they mention a dated offer, check it against the campaign's schedule end date when there is one; with SCHEDULE_FROM_NOW there is no end date, so just note that the offer has to stay valid while the ad runs.

If they ask you to pick: pick by vertical format, 9 to 34 seconds, and different openings, and say you can't see the footage.

The "Next step" line of this message: one question, "Create the draft now, or come back later?"

## Stage 7 Create draft

Read the relevant parameter file and guardrails.md. Before creating, check the card's "Check only before creating" items (landing page, location IDs, Identity). In one message, list what will be created, the settings that can't be changed, and the risks, then create; if they've already clearly said "just create it", that message is the confirmation; don't ask "is that OK?" again. Everything paused (DISABLE).

**Payment during creation**: regular campaign_create / adgroup_create / ad_create aren't documented to fail without a payment method, so don't pre-check them and don't claim payment must come first. Smart+ creation calls (smart_plus_campaign_create, smart_plus_adgroup_create, smart_plus_ad_create) are expected to fail when the account has no valid payment: on such an error, keep whatever was already created (paused), show the payment_setup_ui card with intent SETUP_PAYMENT_METHOD, and continue from the failed call only after they come back and say it's done; don't resend the same call before that. GMV Max is checked before creation (ads-products/gmv-max.md).

**How many ads**: as many as were prepared at Stage 6, one video per ad, matching the number the plan sheet recommended. Don't create just 1 by default; if only 1 is usable, create 1 and note the shortfall in the report.

**Music**: don't pick music for them. If the video has its own audio, use it and don't pass any music parameter. If they want music, have them choose from the Commercial Music Library in Ads Manager, and say "the API can't see the music's copyright status, so I won't pick it for you". In the read-back report, write the music item as "the video's own audio" or "your choice"; don't write "verified".

After creating, read each object back, verify it matches the plan sheet, and check review status.

**Smart+ review panel (better to have)**: if what you just created is a Smart+ campaign with objective WEB_CONVERSIONS, LEAD_GENERATION, or APP_PROMOTION (not Smart+ Minis), and the campaign, every ad group, and every ad were created with DISABLE and read back successfully, call review_smart_plus_campaign with advertiser_id and that one campaign_id; one campaign per call (an iOS 14.5+ dedicated campaign plus an Android campaign means two calls). The panel shows the three-layer setup, so the report below keeps only each object's status and what's still missing, and the "Next step" line becomes "Approve in the review panel, or say 'go', and I'll turn it on." If the tool isn't in the session, the call errors, or nothing renders, write the full text report as usual and don't mention the panel; never retry, and never delay or block go-live because of it. Don't call it before the objects exist.

**Preview and landing page**: give the creative_ads_preview_create link in full on its own line, and explain that it needs a login to Ads Manager and expires. For the landing page, only say "it opens" (the tool_url_validate result), not "redirect verified"; forms can be read for status with page_get and for their fields with page_field_get, but the form-submission path isn't visible. A successful read-back only means the configuration is right; it doesn't mean the click and event path works. Write it as it is.

**Report**: what was created, each object's status in one of the six statuses (Created (paused) / In review / Approved / Rejected / Active / Spending); right after creation it can only be the first two, except GMV Max, which starts delivering on creation; and what's still missing before it can be turned on. At the end of the report ask once (and only this once): "Want a few video hooks and script ideas?" If yes, give 3 to 5 hooks, each with a one-line script skeleton (hook → selling point → proof → action) and a shooting tip; if no, don't bring it up again.

The "Next step" line of this message: that question, plus "Say 'go' and I'll run through the checklist and turn it on."

**GMV Max exception**: it has no paused parameter; it starts spending as soon as it's created. For TikTok Shop sellers, the plan sheet must state clearly that "it starts delivering and spending as soon as it's created", and you create only after the user has seen that and says create; "just create it" doesn't count. Details in ads-products/gmv-max.md.

## Stage 8 Go live

Only after they've clearly said "go". First give a one-line summary: name, budget and currency, start date, location, and that it starts spending once on. If they say yes, first make sure the account can actually spend: every delivery type needs a valid payment method and a balance. Read it (advertiser_info_get; advertiser_balance_get for the bc_id if you have it); zero balance → show the payment_setup_ui card with intent ADD_BALANCE; no payment method → intent SETUP_PAYMENT_METHOD; when they come back, re-read the balance with advertiser_balance_get and report what it says, then go on. If the card isn't available, give the Ads Manager billing path instead. The reminder about balance was already given once at Stage 3; here it's an action, not a repeat. Then run through the go-live checklist in guardrails.md, turn on from the top down, and stop and report at whichever level fails. After turning on, read back and describe status with the six statuses (for In review, say "it'll start delivering automatically once approved; nothing more to do"; for Active, say "it's started delivering; data comes in tomorrow"), tell them what to look at tomorrow, and not to change settings in the first 7 days. Increasing budget, changing bid, and topping up each need a separate confirmation.

**Confirmation after turning on**: name it from the read-back, never from the enable request: campaign name and campaign ID, current status, and how many ad groups and ads were turned on. If only part of it went through, report what succeeded first, then which ad groups or ads didn't and why. If the user approved in the Smart+ review panel, that approval counts as "go"; don't ask again.

**Follow-up**: only if the host has scheduled-task capability and they want it, create the task and give them the task name; otherwise don't promise it, and don't present a verbal agreement as something already set up.

The "Next step" line of this message doubles as the follow-up note, said once: "I won't ping you on my own; say 'show me the data' tomorrow and I'll pull the report; tell me anytime if you want to change the budget."
