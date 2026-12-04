# GEO: Generative Engine Optimization (AI Search)

## Goal

Increase the chance that AI answer engines (ChatGPT Search, Perplexity, Google AI Overviews, Claude) understand your brand accurately and cite your pages when shoppers ask buying questions.

## How AI search differs from classic SEO

Classic SEO ranks a list of 10 blue links. AI search retrieves passages from multiple sources, synthesizes an answer, and cites brands that provide **clear, verifiable, structured facts** corroborated across the web.

## Core levers that actually move citations

1. **Entity clarity (who you are & what you sell)**
   - State the brand name, product category, exact specs, price range, shipping origin and warranty in plain text on the homepage, About page and product pages.
   - Keep brand name, address, support email and product specs identical across your site, Amazon/marketplaces, social profiles and press mentions.
2. **Answer-first formatting (passage-level clarity)**
   - Put a direct 40–60 word answer immediately under each question heading (`H2`/`H3`), followed by a bullet list or comparison table.
   - Replace vague marketing copy ("premium quality") with concrete numbers ("4.5 lb/ft³ high-density memory foam, 18 × 15 × 2.8 in, machine-washable cover, 30-day trial").
3. **Structured data (Schema / JSON-LD)**
   - Add valid `Organization`, `Product` (with `offers`, `shippingDetails`, `hasMerchantReturnPolicy`, and real `aggregateRating`), and `FAQPage` JSON-LD where applicable.
   - Ensure schema values match visible page text exactly—mismatches trigger manual actions or get ignored.
4. **High-citation page types**
   - **Original comparison pages**: "Memory foam vs gel vs inflatable seat cushions" with honest pros/cons (including when your product is *not* the best fit—balanced pages get cited far more than pure sales pitches).
   - **Spec & sizing guides**: exact chair-fit dimensions, care instructions, material safety data.
   - **Real buyer FAQs**: sourced directly from support tickets and Reddit/Amazon questions.
5. **Off-site corroboration (third-party trust)**
   - AI models heavily weight independent mentions: real customer reviews (Trustpilot, Google Reviews, Amazon), niche editorial roundups, YouTube reviews and authentic Reddit discussions (never astroturf or buy fake mentions).
6. **Crawler access**
   - Check `robots.txt` to make sure you are not accidentally blocking search and AI retrieval crawlers (such as `Googlebot`, `OAI-SearchBot`, `PerplexityBot`) if you want your catalog and guides to be cited. Policies and user-agent names evolve; verify current crawler docs.

## What to avoid

- Publishing dozens of thin AI-rewritten blog posts with no unique data or specs
- Inventing statistics, fake awards or fake comparison scores
- Hiding critical specs, pricing or shipping times inside images only (text + HTML tables are far easier for crawlers to parse)

## How to check progress

- Run 10–15 real buyer prompts monthly across ChatGPT, Perplexity and Google (e.g. "best seat cushion for 8 hours of desk work under $60") and log: (1) whether your brand is mentioned, (2) whether your URL is cited, (3) whether specs/price are stated accurately.
- Track referral traffic from `chatgpt.com`, `perplexity.ai` and similar sources in GA4 alongside branded search growth in GSC.
