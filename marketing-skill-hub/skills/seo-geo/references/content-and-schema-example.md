# SEO & GEO Worked Example (Fictional CoreSeat)

Fictional product: **CoreSeat** ($49 ergonomic memory-foam seat cushion, 30-day trial, ships in 3–5 days from US warehouse).

## 1. Product page SEO rewrite

- **URL**: `/products/ergonomic-memory-foam-seat-cushion`
- **Title tag (56 chars)**: `Ergonomic Memory Foam Seat Cushion for Desk Work | CoreSeat`
- **Meta description (149 chars)**: `High-density U-shaped memory foam cushion built for 8-hour desk work. Free US shipping (3–5 days) and a 30-day risk-free trial. Shop CoreSeat today.`
- **H1**: `CoreSeat Ergonomic Memory Foam Seat Cushion`
- **Answer-first summary block (GEO-friendly)**:
  > CoreSeat is a $49 U-shaped high-density memory foam seat cushion designed for office chairs, car seats and home desks. Its rear cutout reduces direct pressure on the tailbone during 6–10 hour workdays, and it ships from our US warehouse in 3–5 business days with a 30-day return trial.

## 2. Comparison guide outline (high-intent SEO + GEO)

**Title**: `Memory Foam vs. Gel Seat Cushions for 8-Hour Desk Work (2027 Guide)`

1. **Quick verdict table** (40-word answer + table comparing support, heat retention, durability, price range, best-for).
2. **When memory foam wins** (long-session shape retention, tailbone cutout support).
3. **When gel wins** (hot climates where airflow matters more than firm support—be honest).
4. **How to measure your chair before buying** (exact dimensions checklist).
5. **FAQ block** (5 concise Q&As matching "People Also Ask" queries).

## 3. Minimal valid Product + FAQ JSON-LD template

Replace placeholder values with verified store facts only (never fabricate `aggregateRating`):

```json
{
  "@context": "https://schema.org",
  "@type": "Product",
  "name": "CoreSeat Ergonomic Memory Foam Seat Cushion",
  "brand": { "@type": "Brand", "name": "CoreSeat" },
  "description": "High-density U-shaped memory foam seat cushion for office chairs and car seats.",
  "sku": "CS-MF-01",
  "offers": {
    "@type": "Offer",
    "priceCurrency": "USD",
    "price": "49.00",
    "availability": "https://schema.org/InStock",
    "url": "https://example.com/products/ergonomic-memory-foam-seat-cushion"
  }
}
```

Validate any JSON-LD with Google's Rich Results Test before publishing.
