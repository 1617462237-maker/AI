# Ecommerce SEO (Shopify & Independent Stores)

## Goal

Turn an overseas store into a clean, crawlable site that ranks for high-intent buyer searches (collection and product queries first, then supporting guides).

## Priority order (do not start with a blog)

1. **Technical hygiene**: Google Search Console (GSC) verified, XML sitemap submitted, clean `robots.txt`, no accidental `noindex`, fast mobile load (target ~3s or under; compress images to WebP, remove unused apps).
2. **Collection pages**: target broad commercial keywords (e.g. "ergonomic office seat cushions"). Include a concise intro above or below the grid, clean filters (avoid indexing infinite filter URLs with canonicals), and internal links to sub-collections.
3. **Product pages**: target specific product/problem keywords. Include:
   - Title tag (~50–60 chars): primary keyword + key differentiator + brand
   - Meta description (~140–155 chars): concrete benefit + shipping/guarantee hook
   - Single `H1` matching the product name and main attribute
   - Real specs table (dimensions, materials, weight, care), clear shipping & return summary, real customer reviews, and 4–6 buyer FAQs
   - Descriptive image `alt` text (what is shown, not keyword stuffing)
4. **Comparison & buyer-guide content**: capture research-stage buyers ("best seat cushion for 8-hour desk work", "memory foam vs gel seat cushion"). Link directly to the matching product and collection pages.

## Keyword research by intent

| Intent | Example query | Best page type |
|---|---|---|
| Commercial / category | "ergonomic seat cushion for office chair" | Collection page |
| Product / spec | "u-shaped tailbone memory foam cushion" | Product page |
| Comparison | "memory foam vs gel seat cushion" | Comparison article |
| Problem / how-to | "how to relieve tailbone pain sitting at desk" | Educational guide |

Check Google autocomplete, "People Also Ask", Reddit threads, and Amazon Q&A/reviews for the exact words US buyers use.

## Internal linking & URL hygiene

- Keep URLs short, lowercase and readable (`/products/memory-foam-seat-cushion`, not `/products/2026-new-best-hot-sale-cushion-v2`).
- Link every guide to 1–2 relevant product or collection pages using natural descriptive anchor text.
- Avoid duplicate product URLs across collections (on Shopify, ensure canonical tags point to `/products/<handle>`).

## Monthly check-in (GSC)

- **Queries with high impressions, low CTR (positions 4–15)**: rewrite title tag and meta description to better match intent.
- **Indexing report**: fix 404s, broken redirects and unintended `noindex` pages.
- **Core Web Vitals**: check mobile LCP and CLS after installing any new theme or app.

## Output format

1. Technical & indexing quick-audit checklist
2. Keyword-to-page map (keyword, intent, target URL, page type)
3. Rewritten title tags, meta descriptions and H1s for top pages
4. 30-day action plan (money pages first, then 2–4 high-intent guides)
