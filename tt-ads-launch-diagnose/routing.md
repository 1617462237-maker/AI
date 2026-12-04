# Stages 2 to 5: Recognize the customer, check the account, recommend, plan sheet

Read this file only when you reach Stage 2. The output of routing is not a product; it is three things: **which card** (customer type), **the goal this time**, and **account status**. The product is decided only at Stage 4 by the card's decision table, and Stage 5 writes it into the plan sheet. At every step, let the advertiser correct you.

## Stage 2 "Your situation"

Use the recognition table in Section 1 below to recognize which type of customer this is, and judge how confident the recognition is: clear, inferred, two cards fit, not enough, none of the seven fit. For the last three, don't show a card; only ask the one question given for that row in the Section 1 table. For the first two, show the "Your situation" card; for "inferred", write that row as a question. Don't call tools.

**Current stage**, which affects budget and duration at Stage 4: first launch (this type of ad has never been run), scaling (already seeing results and wants more), promotion window (has a deadline; anything within 3 weeks is always treated as this), new market (a mature product entering a new country). In this version, scaling only covers increasing budget and diagnosing volume drops, via the card's "Operations" section.

**The situation card**: every row comes from their answers; if a row is missing, ask first, then show the card:

| Your business | A summary in their own words, using their shop name or product |
|---|---|
| What you want this time | Write it if they said it; otherwise write "to be confirmed" and ask at the end of Stage 3 |
| Market | |
| Budget | In the account currency |
| Where you sell | TikTok Shop / own website / app / not selling products |
| TikTok experience | New / have run ads before |
| What type of customer you are | The card name in plain language, e.g. "an e-commerce business selling on your own website"; for inferred, write it as a question |

After the table, 4 lines, one sentence each: what the situation is now; the one thing most likely to block you; what winning looks like; our approach (when two cards both apply, note the other one here as "possible next time"). Then the two fixed sentences: "Next I'll cover: what's in your account, what I recommend, the plan sheet, and the go-live checklist." "Tell me if anything is wrong; if not, I'll go look at your account."

Read the opening paragraph of that card to know who this type of customer is; leave the decision table for Stage 4.

## Stage 3 "What you have"

Check the account against that card's "Check before planning" table, and only those items; the last item is the parallel-hit check. After checking, do three things, combined into one message:

1. **Have / don't have checklist**: one line per item: what they have and what it means. For what's missing, say clearly whether it's "work around it for now" or "must be added".
2. **Cross-check against what they said**: use the cross-check table in Section 2 below. They said they have a website but there's only a shop; they said they have a shop but the shop isn't usable; they said they have a Pixel but there's no purchase event. Lay these conflicts out, and whichever row matches, ask or re-route as that row says. Always say a re-route out loud; if they disagree, go with what they said and write the risk into the plan. Facts found in the account are more trustworthy than their statements, but don't silently change course for them. Never make up IDs or data.
3. **Ask the goal for this time** (if they haven't said it): ask one question with the options for that card in Section 3 below, plus the one follow-up question. If they've already said it, replace this with "Next, my recommendation." and go straight on to Stage 4 in the same turn; don't wait for them to say anything.

By now you should have the one-line conclusion described in Section 4: which card, sub-profile, the goal this time, account status. If any is missing, ask for it; don't move to Stage 4.

## Stage 4 Recommendation

Read that card's decision table and "Next-step triggers". Take the one-line conclusion from the end of Stage 3 (card, goal this time, account status) and find the matching row in the decision table; the bold row is the default. If they don't meet the default row's account conditions, move down to the first row they do meet, and say "what I would have recommended, and what's missing". One decision, one recommendation; no menu.

**Recommendation table**, five rows, using the wording in the decision table's "What to tell the advertiser" column:

| | |
|---|---|
| Why this one | One sentence: what you want + what's in your account → product. E.g. "You want to sell, your Pixel has reported purchases in the last 7 days, and you get 60 orders a week → optimize directly for purchases" |
| Recommendation | The product's plain-language name (product name in parentheses) |
| Also possible, but | 1 to 2 other rows under the same goal in the decision table: when it fits, what needs to be in place first, what it costs |
| Not recommended right now | Rows in the decision table marked "only if named" or "threshold not met": why not now |
| How to upgrade later | From "Next-step triggers": at what number, switch to what |

If they name an alternative or a "not recommended" option: do it as long as it doesn't cross a hard limit, state the cost in one sentence, and don't argue a second time.

**Settings table**:

| Setting | Recommendation | Why |
|---|---|---|
| What to optimize for | The event's plain-language name | One sentence, starting with the type label |
| Audience | Broad by default | One sentence, starting with the type label |
| Budget | In the account currency | One sentence, starting with the type label |
| Duration | | One sentence, starting with the type label |
| Automation | Smart+ / GMV Max / standard | One sentence, starting with the type label |

The "Why" sentence opens by labeling which type the value is, so they know what they can change: **platform limit** (can't be changed, e.g. "daily budget minimum is 20 USD"), **my recommendation** (can be changed; state the condition for switching, e.g. "I recommend optimizing for purchases because there were 60 orders in the last 7 days; under 50 orders, switch to add to cart"), **your call** (whatever they're comfortable with, e.g. budget). The reason must come from facts in their account or things they said; if there's no basis, write "no data to support this, using a common starter value for new advertisers". Don't invent ROI or industry averages.

Rules: the action you optimize for should get about 50 results a week; if it can't, move one level up the funnel (add to cart, landing page view). For a first launch, don't touch settings for 7 to 14 days. For Smart+, explain that automatic placements include Pangle and automated creative enhancements, which they can turn off.

The last line of this message ("Next step:"), for example: "Say 'OK' and I'll give you the plan sheet; after that: finding creatives, then creating the draft." List step names only; don't expand; in the Fast lane, or when they're returning mid-flow, say only the one step that comes next.

**Budget: no formula; give a range plus one recommended number**. Don't calculate "how many times the target cost" in front of them. First ask what number they're comfortable with, then recommend one from the ranges below, converted to the account currency and rounded, and say "Most people start at X; your call": first launch 20 to 50 a day for two weeks; lead generation 30 to 70 a day for two to three weeks; promotion window 50 to 100 a day, starting before the event; new market same as first launch; scaling adds 20% to 30% each time on top of the current budget. The ranges are in USD; when converting to their currency, round using an approximate exchange rate and say it's a starting reference. If it's below the platform minimum, report the minimum and let them decide; don't raise it yourself.

## Stage 5 Plan sheet

One plain-language table: name, goal, optimization action, audience, budget, duration, automation, creatives (ready / you provide), metrics to watch, status (paused; you review before turning it on).

Only 5 creative pointers: a hook in the first 3 seconds; looks like TikTok, not a TV commercial; vertical 9:16 with captions; key information on screen, one clear call to action at the end; 3 to 5 videos with different openings recommended. The last one is a recommendation, not a requirement: one video is enough to create; when creating, follow the Stage 6 rules in build.md and create as many usable videos as there are, aiming for this recommended number, stating the shortfall if fewer. If there's no video, mark "you provide" and don't block.

Go-live checklist, 6 items: name is clear; budget and duration are what you're comfortable with; location and language are right; landing page opens; Pixel is in place (or worked around); status is paused. Under the table write "Still needed before go-live": whatever is missing, or "Everything's in place; one look-through and you can turn it on".

The last line of this message ("Next step:"), for example: "Say 'find creatives' and I'll look at which videos in your account can be used; or say 'come back later' and the plan stays here."


---

# Recognition, cross-check, goal: tables for Stages 2 to 4

## 1. Recognize the customer type from what they say

The basis is business words: where they sell, what they promote, what result they want. The example openers help you recognize "statements like these"; they are not a keyword list. If what they say matches none of the examples, still judge by business words.

| Card | What they might say (examples) | Business words | Sub-profiles you can spot along the way |
|---|---|---|---|
| 1 TikTok Shop seller | "I just opened a TikTok Shop and want to run ads to sell. Where do I start?" "Set up an ad for the face cream in my shop, 50 USD a day." "I go LIVE two hours every day. Can I run ads for that too?" | Sells on TikTok Shop, shop, products, selling, LIVE | Mentions LIVE → seller who goes LIVE; beauty, health supplements → strict review |
| 2 DTC website e-commerce | "I have a Shopify store and want to advertise on TikTok." "I have 200 SKUs. Can I advertise my products automatically?" "Lots of clicks but nobody buys. What do I do?" | Sells on own website, Shopify, DTC site, cross-border, SKU, catalog | "Lots of clicks, nobody buys", only ran Traffic before → small Traffic advertiser; many SKUs → catalog path |
| 3 Non-e-commerce website | "We're a SaaS and want to run TikTok ads for sign-ups." "We're a streaming subscription service and want to optimize for paid subscriptions." "We do online lending. Can we advertise?" | Registration, subscription, trial, payment, leads, booking, SaaS, streaming, courses, lending | Lending, insurance, healthcare → restricted industries; flights and hotels → travel |
| 4 App growth | "Our app just launched and we want to acquire users on TikTok." "When can we switch to AEO?" "Copy these 20 campaigns to the other three accounts." | App downloads, installs, user acquisition, re-engagement, retention, paying users; batch, multi-account, copy | Batch, multi-account → key account; e-commerce marketplace app → marketplace-type, operations only |
| 5 Content apps | "We run a mini drama app. How do we advertise?" "This series launches tomorrow; set up the campaign for me." "How do I turn on Growth Max?" | Mini drama, series, Series, mini games, unlock, top-up | In-app series → Series |
| 6 Lead generation | "We do study-abroad consulting and want to collect inquiry forms." "We don't have a website. Can we collect forms directly on TikTok?" "We get lots of leads but they're all junk." | Inquiries, sign-ups, appointments, leads, store visits, calls, test drives | No website → Instant Form; finance, healthcare → check qualifications first; car sales → in this version, handled as forms or click-to-call |
| 7 Brand advertisers | "This month's reach target is 5 million. Where are we now?" "Frequency is too high. How do we cap it?" "Pull me last week's TopView reach and VTR." | Impressions, reach, frequency, views, brand, new product launch, campaign cycle | TopView, Pulse, schedule, invoices → Reservation key account, reports only |

**How confident the recognition is decides what to say next**:

| Confidence | Situation | What to do at Stage 2 |
|---|---|---|
| Clear | They said where they sell or what result they want, and only one card matches | Show the situation card, fill in the "what type of customer you are" row directly, end with "Tell me if anything is wrong" |
| Inferred | Not stated directly, but business words point to one card (Shopify, SKU → Card 2; installs, user acquisition → Card 4) | Show the situation card, write that row as "I understand you're an e-commerce business selling on your own website, is that right?", and wait for them to confirm or correct |
| Two cards fit | Mentions both Shop and website; has both a website and an app; a brand that also wants to sell | Don't show a card; ask one question: "Where do you mainly sell this time? / Is this about awareness or sales?" Decide one card from the answer, and note the other as "possible next time" in the situation card's "approach" line |
| Not enough | Only says "run ads" or "set up an ad for me", no business words | Don't show a card; ask one question: "What's your business, and where do you sell: TikTok Shop, your own website, in an app, or you don't sell products and want inquiries or awareness?" |
| Has a business but none of the three | No website, no shop, no app; only a physical store or social accounts | Don't show a card; decide by the result they want: if they want to be known, go with Card 7's Reach / Video Views; if they want to be contacted, go with Card 6's Instant Form; and add "to sell directly on TikTok, you still need a website or a TikTok Shop". Don't default to Traffic, because there's nowhere to send it |
| None of the seven fit | Job hunting, politics, public affairs other than event sign-ups | Tell them there's no ready-made plan; only check the account and answer questions. Create only if they specify the goal themselves, still paused by default and turned on after confirmation; for restricted industries, raise compliance first |

If they name a product directly (GMV Max, Smart+, AEO, TopView): treat it as a clue to "what you want this time", not as the card. Saying GMV Max doesn't mean they have a usable shop; still recognize the card by business words and still check the account.

## 2. Cross-check after checking the account

At Stage 3, check against that card's "Check before planning" table; the last item on every card is the parallel-hit check (whether there are assets that also belong to another card). Then compare against the table below; whichever row matches, do as it says, and tell them the facts:

| Initial call | Found in the account | What to do |
|---|---|---|
| Card 1 | No shop, or shop not available for GMV Max, but Pixel shopping events exist | Re-route to Card 2 and tell them: "This account has no shop I can advertise, but your website Pixel has purchase data. Shall we run this as website sales?" |
| Card 1 | No shop and no Pixel | Stay on Card 1, follow the "shop not available" row: give the authorization steps first; if they're in a hurry, go with Traffic |
| Card 1 | Usable shop, and Pixel shopping events too | Stay on Card 1; add a parallel note: "Your website sales can be set up separately next time" |
| Card 2 | No Pixel, but a usable TikTok Shop | Re-route to Card 1; tell them the account has a shop that can be advertised, and ask whether this time the sales happen in the shop |
| Card 2 | No Pixel, no shop | Stay on Card 2, follow the "no shopping events" row: build volume with Traffic while installing the Pixel |
| Card 2 | Pixel installed, has add to cart (or view content) events, no purchase event | Stay on Card 2, follow the "add to cart but no purchase" row. Exact words: "Your Pixel is installed and has recorded add-to-carts, but no purchases yet." Don't say "not configured"; don't say "no Pixel" |
| Card 2, 3 or 6 | pixel_list_get returned a Pixel but no event details, or returned a permission error | Don't conclude "not configured". Exact words: "I can't see your Pixel's event details from here." Go by the event they described (60 orders a week → purchases), remind them to verify the postback in Events Manager, and write the risk into the plan |
| Card 2 or 3 | Only Traffic or Promote campaigns, no Pixel | Stay on the original card, recognize as a small Traffic advertiser: do one thing only this time, install the Pixel and events, and don't touch the running Traffic ads |
| Card 3 | Has an app object | Stay on Card 3; add a parallel note about Card 4, ask whether the main battleground is the website or the app |
| Card 4 | No app object | Don't change the card; ask whether the app is bound to another account, or whether to create the app object now and connect an MMP |
| Card 4 | Has Pixel website events | Stay on Card 4; add a parallel note about Card 3 |
| Card 4 | Restricted industry, multiple accounts under a BC, wants batch operations | Stay on Card 4, recognize as a restricted key account: report quota and review status first; compliance is a hard limit |
| Card 5 | Payment event not reported back | Don't change the card; follow "connect the MMP first, create nothing" |
| Card 6 | No form page and no Pixel | Don't change the card; this is exactly the default case for Instant Form |
| Card 6 | Industry is finance or healthcare | Stay on Card 6; check qualifications first, run the copy through the prohibited-word check |
| Card 7 | Has Reservation orders (R&F contracts) | Stay on Card 7, recognize as a Reservation key account: reports only; creating and changing go through sales |
| Card 7 | Account has conversion campaigns and they also mention selling | Ask one question: "Is this about awareness or sales?" If sales, move to Card 1 or 2 |
| Any card | A campaign of this type is already running, and what they want is about that ad | Switch to the Operations branch: read operate.md and that card's "Operations" section; don't go through first launch. If they want to create a new type of ad, still go through first launch |
| Any card | A campaign of this type already exists (running or paused, including one just created), and they say "create another / recreate / copy one" | Don't copy silently. Three cases: if they say "copy as is", reuse directly and list what was reused in one sentence; if they name what to change ("recreate with new creatives"), change only that item and keep the rest; if it's vague, first list the settings that would be carried over (location, budget, optimization event, creatives, ad text, schedule) and ask "which one should change?" The new one is still paused (except GMV Max, which has no paused state and needs the same explicit confirmation as a first launch); don't turn it on automatically |

Re-routing only happens when there are account facts, and it's always said out loud; if they disagree, go with what they said, but write the risk into the plan.

## 3. The goal this time

The goal decides which row of the decision table applies. If they've already said it, don't ask; if not, ask one question at the end of the Stage 3 message, with options by card:

| Card | Options for the goal this time | If they only say "run ads", default to | One follow-up question by goal |
|---|---|---|---|
| 1 | Sell products, LIVE shopping, drive traffic to the shop, awareness | Sell products | All products or selected products; daily budget |
| 2 | Sell products, drive traffic to build up data, awareness | Sell products | Hero products or the whole site; daily budget |
| 3 | Registrations, payments or subscriptions, traffic, awareness | Registrations | Target cost; daily budget |
| 4 | Installs, in-app events, payments with ROAS control, re-engage existing users, awareness | Installs (new app) or in-app events (if the event has reached 50 occurrences) | Platform (iOS, Android, both); daily budget |
| 5 | Promote one series or one game, awareness | Promote one series | Which series; target ROAS |
| 6 | Collect forms, collect messages or calls, store visits, awareness | Collect forms | Whether they have their own landing page; which form fields to collect |
| 7 | Reach, views, consideration audience, engagement and followers, sales | Reach | Budget and cycle; frequency cap |

## 4. What you should have when routing ends

One internal line of conclusion (not shown to the user): Card X · sub-profile · goal this time · the account status items relevant to the decision table (shop usable or not, Pixel events, Catalog, app events, form page, running campaigns). With this line, Stage 4 will match exactly one row in the decision table. If it doesn't match, the goal wasn't clarified or the account wasn't fully checked; go back and fill the gap, don't force a choice.
