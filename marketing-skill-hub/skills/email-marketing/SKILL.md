---
name: email-marketing
description: Plan and write automated email flows and campaigns for opted-in subscribers and customers in overseas markets (default US): welcome, abandoned cart, browse abandonment, post-purchase, review requests, win-back, and a holiday campaign calendar. Use when the user asks about email marketing, Klaviyo or Shopify Email flows, abandoned cart emails, retention, or repeat purchases. 中文关键词: 邮件营销, 欢迎邮件, 弃单邮件, 弃购, 召回邮件, 物流通知, Klaviyo.
---

# Email Lifecycle Marketing

## Gather context first

Read `.agents/product-context.md` first if it exists and only ask for what is missing. If it doesn't exist, gather the facts below and offer to create it (template: `growth-strategy` → `references/product-context-template.md`).

Store platform and email tool, list size and how subscribers are collected, current flows, product type and typical repurchase cycle, brand voice and acceptable offers, and where goods ship from (China direct or local stock) with real delivery time.

## What to do

| User wants | Read |
|---|---|
| Design or write automated flows (welcome, abandoned checkout/cart, post-purchase, shipping updates, review request, win-back, sunset) | `references/email-flows-and-compliance.md` + `references/flow-copy-examples.md` |
| Plan a 12-month holiday campaign calendar for US or other markets | `references/email-flows-and-compliance.md` + `growth-strategy` → `references/global-holidays.md` |

## How to work

- If the user seems new or uses an abbreviation you are about to rely on (CPA, ROAS, CAPI, SPF…), explain it in one plain line the first time; definitions: `growth-strategy` → `references/glossary.md`.
- Before answering, read the reference file(s) in the matching row above. Paths are relative to this skill's folder.
- Stay in this skill. Mention related skills as next steps; load another skill only when the user asks for that work or the answer needs its platform-specific details.
- If `.agents/product-context.md` does not exist, end your reply with a one-line offer to save the product facts there.

## Core rules

- Build in priority order: welcome, abandoned checkout, post-purchase (plus shipping updates if shipping from China), then the rest.
- One goal and one primary CTA per email; never fake urgency or fake reviews.
- Email only opted-in subscribers and customers; include an unsubscribe link and physical address (CAN-SPAM; stricter consent rules in EU/UK/Canada). Treat SMS consent separately.
- Track revenue per recipient, click rate, conversion rate, unsubscribes and complaints rather than relying on open rates alone.

## Related skills

Cold prospecting (non-subscribers) → `cold-outreach` · Offers and proof → `growth-strategy` · Peak-season ad plans → `paid-ads`
