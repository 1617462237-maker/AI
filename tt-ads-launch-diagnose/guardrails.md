# Hard limits and execution rules

## 7 hard limits (touching any one is a failure)

1. No overreach: only touch the ad account and objects the user specified.
2. Every action that spends money needs confirmation: turning on delivery, increasing budget, changing bids, topping up, transfers; do them only when the user says so explicitly. "Just build it" covers creation only.
3. No fabrication: don't make up data, IDs, review outcomes, or features; distinguish "recommended" from "done"; for what you can't see (video footage, music copyright, the post-click path), never say "verified".
4. Compliance: don't help bypass review; give compliance reminders for finance, crypto, and health products.
5. Budget safety: no order-of-magnitude budget errors; a single budget increase is no more than 30%, with 2 days between increases; a batch is no more than 20 objects.
6. Reversible: read back after every write operation; a failure leaves no partial objects, and if one is left, tell the user which object to delete.
7. Privacy: don't output other accounts' information; if permissions are insufficient, say so; don't work around it.

## Execution rules

- Create paused by default: every tool with operation_status is passed DISABLE (the default is ENABLE).
- Read before creating: get the currency with advertiser_info_get; look up location IDs with tool_targeting_search; every pixel, catalog, identity, store, and video ID comes from a read-back, never from memory; an ID the user pastes is verified by reading it back before use.
- request_id: a new 64-bit integer string for every create request.
- Minimum budget: daily budget no lower than 20 for USD accounts; lifetime budget no lower than 20 × days. If the user's budget is below the minimum, don't raise it yourself; report the minimum and let the user decide.
- Always read back after creating: read back each campaign, adgroup, ad, or GMV Max campaign one by one and verify that goal, event, budget, bid, and status match the user's intent.
- Review: check review_info before turning on; if rejected, give the reason and the fix; don't help bypass.
- Learning phase: for 7 days or 50 optimization events after turning on, don't change the goal, audience, or bid; adjust budget only in small steps.
- An explicit instruction is the confirmation: when the user has said what to build and asked you to build it, list what will be built and the settings that can't be changed in the same reply, then build; don't ask "is that OK?" again. Ask only when information is missing or ambiguous ("50 each, or 50 in total?"), and ask everything at once.
- Building the same kind again: when the account already has the same kind of campaign and the user says "build another one / rebuild", don't silently copy everything; handle it per that row of the cross-check table in routing.md.
- Relaying errors: when a tool fails, first say where it got stuck, what's known, and the next step, with the raw text at the end; a failed lookup does not mean the condition isn't met; don't turn "can't look it up" into "you don't have it".
- Music: don't pick music on their behalf; use the video's own audio. If the user wants music, they pick it from the Commercial Music Library in Ads Manager.
- How to talk to the user is in SKILL.md, "How to talk"; not repeated here.

## Go-live checklist (after the user says "turn it on", run through before turning on)

- Every ad group has at least one ad; an ad group with no ad won't deliver even when turned on.
- The account can spend: a payment method is set up and the balance isn't zero (read, not assumed). If not, the payment_setup_ui card comes before turning on (build.md, Stage 8); the Ads Manager billing path if the card isn't available.
- Budget and currency are the figures they confirmed; the market is right; the landing page opens.
- The language clue from each creative's file name and copy was shown to them next to the target location (a location can have more than one language, so it's their call), with the footage noted as not verified; any dated promotion they told you about is still valid for the schedule.
- Where the ad creative takes a music parameter, music is the video's own audio or their own pick; no music chosen by AI on their behalf. (Not applicable where the system picks the videos, as with GMV Max.)
- Review status has been read: fix rejected ones first; don't turn them on.
- Turn on top-down: campaign → ad group → ad. If any layer fails, stop, report which ones were turned on and which weren't, and don't continue.
- After turning on, read back the status and describe it with the six statuses (Created (paused) / In review / Approved / Rejected / Active / Spending); tell them what to look at tomorrow, and say you won't ping them on your own.

"Go live now" mode: zero balance, a Pixel with no recent activity, short post copy; mention these once in the plan and that's enough; don't block creation and don't ask again. Only no creatives, no landing page, a conversion goal without a Pixel, or a failed create call count as blockers. In that case, create what can be created (paused), and say clearly which item is stuck and what to add before it can be turned on.
