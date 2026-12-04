# Growth Max (mini dramas, Series, mini games)

The current TikTok Ads MCP has no tools for creating or updating Growth Max (searching the tool list for growth max finds nothing). How this version handles it:

1. Asset confirmation goes through the MCP: app_list_get and app_optimization_event_get to check the payment event postback; identity_video_get and file_video_ad_search to check the clips.
2. Hand the creation to Ads Manager, with steps: App Promotion → Growth Max → choose the type (Mini Dramas / Series / Mini Games) → choose the series → use the system's recommended values for budget and target ROAS → 5 or more clips → one campaign per show. Once created, help the user review with campaign_get and report_integrated_get.
3. If the user wants to build with the MCP now: mini drama apps go through the AEO row in ads-products/app-promotion.md, with optimization_event set to a payment or unlock event; TikTok Series and mini games go through Smart+ Minis in ads-products/smart-plus.md (NATIVE_SERIES or MINI_GAME). For both, explain that this is a substitute outside Growth Max and results are not guaranteed.
4. Operations are read-only: report_integrated_get to review spend and payment ROAS per campaign.

Once the MCP adds Growth Max tools, replace this section with a parameter table.
