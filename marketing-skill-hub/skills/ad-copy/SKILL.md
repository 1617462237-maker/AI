---
name: ad-copy
description: Generate ad copy from many different angles for Meta, Google and TikTok, written in natural native English (default US audience). Use when the user asks for ad copy, hooks, headlines, primary text, RSA headlines, multiple angles or variations, or wants copy that doesn't sound translated. 中文关键词: 广告文案, 文案, 标题, 钩子, 多角度文案, 英文文案.
---

# Multi-Angle Ad Copy

## Gather context first

Read `.agents/product-context.md` first if it exists and only ask for what is missing. If it doesn't exist, gather the facts below and offer to create it (template: `growth-strategy` → `references/product-context-template.md`).

Product, price, offer, key benefits and real proof (reviews, numbers, guarantees), target customer and main problem, audience awareness level, platforms and placements, words or claims to avoid, and where goods ship from (China direct or local stock) with real delivery time.

## What to do

| User wants | Read |
|---|---|
| Write multi-angle ad copy, Meta primary text/headlines, Google RSAs, TikTok ad text | `references/copy-frameworks-and-formats.md` + `references/hook-bank-and-native-english.md` |
| Fix translated-sounding English copy or brainstorm hooks by angle | `references/hook-bank-and-native-english.md` |

## How to work

- If the user seems new or uses an abbreviation you are about to rely on (CPA, ROAS, CAPI, SPF…), explain it in one plain line the first time; definitions: `growth-strategy` → `references/glossary.md`.
- Before answering, read the reference file(s) in the matching row above. Paths are relative to this skill's folder.
- Stay in this skill. Mention related skills as next steps; load another skill only when the user asks for that work or the answer needs its platform-specific details.
- If `.agents/product-context.md` does not exist, end your reply with a one-line offer to save the product facts there.

## Core rules

- Never invent numbers, reviews, certifications or fake urgency; flag any claim the user must verify.
- Write conversational native English: short sentences, contractions, concrete specifics, zero "high quality / best choice / Dear customer".
- Label every variant by ID and angle so test results can be traced back to the angle.
- Respect platform character limits and policy rules: no personal-attribute questions or unprovable superlatives (see `paid-ads` → `references/ad-policy-compliance.md`).

## Related skills

Video scripts → `ugc-video` · Testing copy → `ads-optimization` · Platform setup and policy → `paid-ads` · Landing page copy → `growth-strategy`
