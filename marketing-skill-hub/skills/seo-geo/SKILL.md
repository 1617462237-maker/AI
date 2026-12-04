---
name: seo-geo
description: Grow organic search and AI-search traffic for overseas websites (default US): technical and on-page SEO for Shopify/independent stores, product and collection pages, keyword and content clusters, structured data (Schema/JSON-LD), and GEO (Generative Engine Optimization) to get cited by ChatGPT, Perplexity and Google AI Overviews. 中文关键词: SEO, GEO, 独立站 SEO, 谷歌 SEO, AI 搜索优化, 自然搜索流量, 关键词, 结构化数据, Schema.
---

# SEO & GEO (Organic & AI Search)

## Gather context first

Read `.agents/product-context.md` first if it exists and only ask for what is missing. If it doesn't exist, gather the facts below and offer to create it (template: `growth-strategy` → `references/product-context-template.md`).

Website URL and platform (Shopify, WooCommerce, custom), product category and top 3 products, target market and language (default US English), current organic traffic or Search Console status, main competitors, and realistic content capacity (articles per month).

## What to do

| User wants | Read |
|---|---|
| Store SEO audit, technical setup, product/collection page optimization, keyword research, internal linking | `references/ecommerce-seo.md` + `references/content-and-schema-example.md` |
| Optimize for AI search (GEO): ChatGPT, Perplexity, Google AI Overviews, entity clarity, citation-ready pages, Schema | `references/geo-ai-search.md` + `references/content-and-schema-example.md` |

## How to work

- If the user seems new or uses an abbreviation you are about to rely on (SEO, GEO, CTR, SERP, JSON-LD…), explain it in one plain line the first time; definitions: `growth-strategy` → `references/glossary.md`.
- Before answering, read the reference file(s) in the matching row above. Paths are relative to this skill's folder.
- Stay in this skill. Mention related skills as next steps; load another skill only when the user asks for that work or the answer needs its details.
- If `.agents/product-context.md` does not exist, end your reply with a one-line offer to save the product facts there.

## Core rules

- Fix money pages first: collection pages and product pages before writing blog posts.
- Write for real buyers with specific specs, measurements, comparisons and real proof—never mass-generate thin AI articles.
- One clear search intent per page; avoid creating multiple pages competing for the same keyword.
- Make facts machine-readable: clean headings, concise Q&A blocks, comparison tables and valid Product/FAQ JSON-LD schema.
- No link farms, PBNs, cloaking, fake reviews or keyword stuffing; search algorithms and AI crawlers penalize manipulation.
- Search and AI-crawler rules change frequently; tell the user to verify current settings in Google Search Console and `robots.txt`.

## Related skills

Landing page CRO → `growth-strategy` · Native English copy → `ad-copy` · Paid search keywords → `paid-ads` · Organic social distribution → `social-media`
