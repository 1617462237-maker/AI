---
name: customer-support-and-disputes
description: Handle overseas customer support, returns, negative reviews and payment chargebacks (Stripe, PayPal, Shopify Payments): native English reply templates for shipping delays (WISMO), damaged or wrong items, refund/return-less math, chargeback prevention and representment evidence packets, and FTC-compliant negative review replies. 中文关键词: 海外客服, 售后, 退货, 退款, 拒付, 争议, chargeback, PayPal 纠纷, 差评处理, 物流延迟, 客服模板.
---

# Customer Support & Disputes (海外客服与拒付处理)

## Gather context first

Read `.agents/product-context.md` first if it exists and only ask for what is missing. If it doesn't exist, gather the facts below and offer to create it (template: `growth-strategy` → `references/product-context-template.md`).

Store platform and payment processor (Shopify Payments, Stripe, PayPal), product price and unit cost, where goods ship from (China direct or local US warehouse) and real delivery window, return policy and whether a local return address exists, and the exact ticket, review or dispute details.

## What to do

| User wants | Read |
|---|---|
| Customer support SOP, WISMO / shipping delay, damaged item, refund vs return-less math, native English reply templates | `references/support-sop-and-templates.md` |
| Prevent or fight a Stripe / PayPal / Shopify Payments chargeback, evidence checklist, dispute response letter, PayPal holds | `references/chargeback-and-disputes.md` |
| Reply to 1–2 star public reviews (Trustpilot, Google, site, Amazon) and turn resolved tickets into repeat buyers | `references/reviews-and-retention.md` |

## How to work

- If the user seems new or uses an abbreviation you are about to rely on (WISMO, RMA, AVS, CVV, FTC…), explain it in one plain line the first time; definitions: `growth-strategy` → `references/glossary.md`.
- Before answering, read the reference file(s) in the matching row above. Paths are relative to this skill's folder.
- Stay in this skill. Mention related skills as next steps; load another skill only when the user asks for that work or the answer needs its details.
- If `.agents/product-context.md` does not exist, end your reply with a one-line offer to save the product facts there.

## Core rules

- **Protect the payment account first**: losing a \$40 order is cheap compared to a frozen Stripe/PayPal account or a dispute rate above processor thresholds.
- **Reply fast in natural, calm English**: acknowledge the frustration, state the concrete fix, give a clear timeline—never argue or sound defensive.
- **Do the return-less math**: when return shipping + restocking exceeds product COGS, offer a partial refund, replacement or refund without return.
- **Evidence must be 100% factual**: never fabricate tracking, delivery proof or screenshots in a chargeback response.
- **Never suppress or bribe reviews**: do not delete genuine negative reviews or offer refunds/gifts in exchange for changing a rating (violates FTC and platform rules).
- Processor dispute rules and thresholds change; tell the user to confirm current policies in their Stripe, PayPal or Shopify dashboard.

## Related skills

Pre-sale chat & FAQ library → `conversational-sales` · Proactive shipping-update emails → `email-marketing` · Fulfillment & return addresses → `growth-strategy` · Account safety → `network-environment`
