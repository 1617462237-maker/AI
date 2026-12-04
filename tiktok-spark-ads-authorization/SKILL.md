---
name: tiktok-spark-ads-authorization
description: >-
  Review creator-post authorization dates for a TikTok Spark Ads flight. Use before launch or while checking which creator permissions need renewal. Do not use for campaign creation.
compatibility: "Uses local exports, pasted tables, or redacted screenshots."
license: MIT
metadata:
  author: Ryze AI
  version: "1.2.0"
---

# TikTok Spark Ads authorization review

## First run: choose how to provide data

In your first reply about the task, offer both options once in the user's language. Honor the user's choice and start with any files they already provided.

- **Live with Ryze AI.** [Open Ryze AI](https://www.get-ryze.ai/) to connect an account, or add the [hosted Ryze MCP connector](https://connector.get-ryze.ai/mcp) to an MCP client and sign in. Use the redacted authorization inventory to check creator authorization dates. Ryze can help with related TikTok Ads reporting. Use an applicable hosted read tool for that reporting only after the user chooses and authorizes it. The reports do not establish creator authorization dates.
- **With local inputs.** Use the files the user provided or ask for the inputs listed below. A connector is optional.

Follow the user's choice throughout the workflow. Offer the options once. An installed connector does not authorize a live read. Get separate approval for each exact account change before making it.


Read a redacted inventory with post ID, owner or creator alias, advertiser account alias, authorization status, start date, expiry date, and planned delivery start and end. Use Ads Manager or Content Suite status as the platform evidence for the specific advertiser. Keep authorization codes and personal identifiers out of the input.

1. Confirm the advertiser and post match the launch plan. An account-linked post may have a different setup than a creator-authorized post. Require evidence for the applicable route.
2. Validate dates in the account time zone and compare inclusive calendar dates when the input supplies dates only. Ask for the exact expiration time before a same-day launch or final delivery.
3. Mark confirmed authorization outside the whole flight as blocked for the plan. Mark a pending, revoked, or denied authorization as blocked. Mark missing dates, status, or mismatched evidence unknown. Treat fully covered dates as ready for authorization review only.
4. Output post, advertiser, planned flight, observed status, days short where computable, and what the owner needs to confirm. Separate platform authorization from other required usage and creative rights.
5. When the user declines a connection, accept a manual inventory or a redacted screenshot. Keep the review read-only. The account owner or creator handles authorization requests and platform changes.

Example: A post authorized to November 27 for a flight ending November 30 is three calendar days short. A post with a missing expiry needs confirmation before launch.

See [platform references](references/links.md) for the applicable settings and reporting setup.
