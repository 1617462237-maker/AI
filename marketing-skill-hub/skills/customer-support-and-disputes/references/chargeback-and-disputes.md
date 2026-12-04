# Chargeback Prevention & Dispute Handling

## Goal

Keep your dispute rate well below card-network / processor monitoring thresholds (typically under ~0.5%–0.75%, and lower is always safer; confirm current Stripe, PayPal and Shopify Payments rules) and win legitimate disputes with clean evidence.

## 1. Prevention Beats Fighting Every Time

Most disputes for overseas sellers come from preventable friction, not true fraud:

1. **Recognizable billing descriptor**: set your statement descriptor to your store/brand name + URL (e.g. `CORESEAT.COM`), never an unrelated LLC or Chinese pinyin name.
2. **Proactive shipping updates**: send automated tracking emails before buyers worry (see `email-marketing` → `references/flow-copy-examples.md`).
3. **Visible, easy-to-find support**: put support email and response hours in the footer, order confirmation and shipping emails.
4. **Honest delivery promises**: never advertise "fast US shipping" if shipping 7–15 days from China.
5. **High-risk order screening**: hold and manually verify high-value orders with mismatched billing/shipping, failed AVS/CVV, freight-forwarder addresses or rushed overnight shipping requests.

## 2. Refund vs. Fight Decision Matrix

| Situation | Recommended action | Why |
|---|---|---|
| Low-value order (e.g. < $50) where item is delayed or customer is unhappy | **Refund before dispute** (or accept if already disputed and you lack strong proof) | Losing a dispute still costs the $15–$25 dispute fee plus hurts your dispute ratio |
| "Item not received", but tracking shows **delivered** to the customer's verified address | **Fight** with full carrier delivery proof | High win rate when delivery scan matches order address |
| "Fraudulent / Unrecognized", AVS + CVV matched, delivered to billing address, prior email replies from buyer | **Fight** with AVS/CVV + IP/device + delivery + email thread | Strongest evidence bundle for friendly fraud |
| "Product not as described" and item truly arrived defective or late | **Accept / Refund** and fix the root cause | Fighting weak cases wastes time and rarely wins |

## 3. Representment Evidence Checklist (Facts Only)

Submit a concise, scannable PDF/packet (card issuers spend 1–2 minutes reviewing):

1. **One-paragraph executive summary** at the top: order date, amount, tracking number, delivery date, and why the claim is invalid.
2. **Order & payment match**: invoice showing item description, billing/shipping address match, AVS/CVV pass, IP/geolocation consistency.
3. **Delivery proof**: carrier tracking page screenshot showing tracking number, shipped date, delivered date, destination city/ZIP (and signature or delivery photo if available).
4. **Product & policy proof**: screenshot of the product page showing accurate specs/shipping window, and checkout screenshot showing the refund/shipping policy link accepted before purchase.
5. **Customer communication log**: full timestamps of emails showing you responded promptly and offered help (or that the customer never contacted support before disputing).

Never alter screenshots, timestamps or tracking records.

## 4. Concise Dispute Rebuttal Template

> **Summary**: On [Order Date], the cardholder placed order #[Order] for [Product] ($[Amount]) on [Store URL]. Payment passed AVS and CVV verification. The order shipped via [Carrier] (Tracking #[Number]) on [Ship Date] and was confirmed delivered to the cardholder's shipping address in [City, State ZIP] on [Delivery Date].
>
> **Evidence attached**:
> 1. Order confirmation and payment verification (AVS/CVV match, billing & shipping address match)
> 2. Carrier tracking history confirming delivery on [Delivery Date]
> 3. Product page and checkout shipping/return policy accepted at purchase
> 4. Complete support email thread (or confirmation that no support request was received prior to the dispute)
>
> We respectfully request that this dispute be resolved in the merchant's favor.

## 5. Handling PayPal Reserves or Processor Reviews

- Upload valid tracking numbers to PayPal / Shopify automatically on every fulfilled order.
- If funds are held or reviewed, submit requested documents cleanly in one organized package: business license, supplier invoices, carrier manifests/tracking logs, and fulfillment SOP.
- Never open a second account to bypass a hold or review.
