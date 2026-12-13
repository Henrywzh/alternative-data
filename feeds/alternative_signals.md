# alternative_signals research feed

Generated: 2026-12-13T22:53:05.135834Z · Status: **degraded**

Source commit: `6c788da4f1de3502d8d5580954a7ea8cb4f2149f`

Observation dates differ by record. Generated time is not a market-data timestamp.

| Section | Record | Observation | Quality | Values |
|---|---|---|---|---|
| OpenRouter usage economics | completion_tokens_per_request/all_models (1d window) | 2026-12-12 | current | value: 599.6198871998408 tokens_per_request |
| OpenRouter usage economics | completion_tokens_per_request/all_models (7d window) | 2026-12-12 | current | value: 576.5661785813279 tokens_per_request |
| OpenRouter usage economics | prompt_tokens_per_request/all_models (1d window) | 2026-12-12 | current | value: 36487.3177571758 tokens_per_request |
| OpenRouter usage economics | prompt_tokens_per_request/all_models (7d window) | 2026-12-12 | current | value: 32260.539811952007 tokens_per_request |
| OpenRouter usage economics | realized_market_average/all_models (7d window) | 2026-12-12 | degraded (partial_pricing_coverage) | value: 0.6557747138528177 USD_per_million_tokens |
| OpenRouter usage economics | realized_sota_price/sota (7d window) | 2026-12-12 | degraded (partial_pricing_coverage) | value: 3.5701983278716063 USD_per_million_tokens |
| OpenRouter usage economics | sota_median_list_price/sota (1d window) | 2026-12-12 | current | value: 3.276 USD_per_million_tokens |
| OpenRouter usage economics | total_tokens_per_request/all_models (1d window) | 2026-12-12 | current | value: 37086.937644375634 tokens_per_request |
| OpenRouter usage economics | total_tokens_per_request/all_models (7d window) | 2026-12-12 | current | value: 32837.10599053333 tokens_per_request |
| PyPI core SDK downloads (without mirrors) | anthropic/anthropic | 2026-12-12 | current | downloads: 5285613 downloads |
| PyPI core SDK downloads (without mirrors) | google/google-genai | 2026-12-12 | current | downloads: 4407835 downloads |
| PyPI core SDK downloads (without mirrors) | google/google-generativeai | 2026-12-12 | current | downloads: 172022 downloads |
| PyPI core SDK downloads (without mirrors) | mistral/mistralai | 2026-12-12 | current | downloads: 239362 downloads |
| PyPI core SDK downloads (without mirrors) | openai/openai | 2026-12-12 | current | downloads: 10850021 downloads |
| PyPI core SDK downloads (without mirrors) | qwen/dashscope | 2026-12-12 | current | downloads: 39811 downloads |
| Taiwan semiconductor / AI supply-chain monthly revenue | 聯電 | 2026-11 | current | monthly_revenue_ntd: 24949570.0 TWD_thousand; yoy_pct: 17.5 percent; mom_pct: -0.9840725671 percent; ytd_revenue_ntd: 254156783.0 TWD_thousand |
| Taiwan semiconductor / AI supply-chain monthly revenue | 鴻海 | 2026-11 | current | monthly_revenue_ntd: 1260797140.0 TWD_thousand; yoy_pct: 49.33 percent; mom_pct: -3.4108483157 percent; ytd_revenue_ntd: 10235889261.0 TWD_thousand |
| Taiwan semiconductor / AI supply-chain monthly revenue | 台積電 | 2026-11 | current | monthly_revenue_ntd: 561906541.0 TWD_thousand; yoy_pct: 63.53 percent; mom_pct: -4.2569756548 percent; ytd_revenue_ntd: 5047523834.0 TWD_thousand |
| Taiwan semiconductor / AI supply-chain monthly revenue | 華邦電 | 2026-11 | current | monthly_revenue_ntd: 30520196.0 TWD_thousand; yoy_pct: 253.67 percent; mom_pct: 3.9494509192 percent; ytd_revenue_ntd: 240307943.0 TWD_thousand |
| Taiwan semiconductor / AI supply-chain monthly revenue | 廣達 | 2026-11 | current | monthly_revenue_ntd: 370243708.0 TWD_thousand; yoy_pct: 91.89 percent; mom_pct: 4.8105517578 percent; ytd_revenue_ntd: 3684852410.0 TWD_thousand |
| Taiwan semiconductor / AI supply-chain monthly revenue | 南亞科 | 2026-11 | current | monthly_revenue_ntd: 47328491.0 TWD_thousand; yoy_pct: 365.43 percent; mom_pct: 1.8341489469 percent; ytd_revenue_ntd: 359089513.0 TWD_thousand |
| Taiwan semiconductor / AI supply-chain monthly revenue | 緯創 | 2026-11 | current | monthly_revenue_ntd: 560866508.0 TWD_thousand; yoy_pct: 99.86 percent; mom_pct: 39.3059934721 percent; ytd_revenue_ntd: 3854317351.0 TWD_thousand |
| Taiwan semiconductor / AI supply-chain monthly revenue | 世界 | 2026-11 | current | monthly_revenue_ntd: 5302020.0 TWD_thousand; yoy_pct: 41.2 percent; mom_pct: 12.5370514427 percent; ytd_revenue_ntd: 52491875.0 TWD_thousand |
| Taiwan semiconductor / AI supply-chain monthly revenue | 力成 | 2026-11 | current | monthly_revenue_ntd: 9197987.0 TWD_thousand; yoy_pct: 28.82 percent; mom_pct: 5.3988512219 percent; ytd_revenue_ntd: 87689053.0 TWD_thousand |
| Taiwan semiconductor / AI supply-chain monthly revenue | 緯穎 | 2026-11 | current | monthly_revenue_ntd: 171565687.0 TWD_thousand; yoy_pct: 77.08 percent; mom_pct: 3.8961955899 percent; ytd_revenue_ntd: 1325975531.0 TWD_thousand |
| Taiwan semiconductor / AI supply-chain monthly revenue | 群聯 | 2026-11 | current | monthly_revenue_ntd: 30215566.0 TWD_thousand; yoy_pct: 330.32 percent; mom_pct: -4.1700031309 percent; ytd_revenue_ntd: 256677491.0 TWD_thousand |

## Rule candidates

- **continuing** `262dc26f3e72230eea15adde`: taiwan_semiconductor/2317 / tw.revenue.yoy_abs_20pct.v1
- **continuing** `524ddb985a98fbd09b9f0050`: taiwan_semiconductor/2330 / tw.revenue.yoy_abs_20pct.v1
- **continuing** `6e00484f787a1a5fbb5cbf36`: taiwan_semiconductor/2344 / tw.revenue.yoy_abs_20pct.v1
- **continuing** `e157e5d6fca9215e95cbbce6`: taiwan_semiconductor/2382 / tw.revenue.yoy_abs_20pct.v1
- **continuing** `0ff46ea3805b80990202a585`: taiwan_semiconductor/2408 / tw.revenue.yoy_abs_20pct.v1
- **continuing** `2eb5ae2e56606074873ecf8f`: taiwan_semiconductor/3231 / tw.revenue.yoy_abs_20pct.v1
- **continuing** `6606cd86793947ba69c11088`: taiwan_semiconductor/5347 / tw.revenue.yoy_abs_20pct.v1
- **continuing** `49f768858f6e0e0d632ccdcd`: taiwan_semiconductor/6239 / tw.revenue.yoy_abs_20pct.v1
- **continuing** `17fe04ed3f913704b2179a42`: taiwan_semiconductor/6669 / tw.revenue.yoy_abs_20pct.v1
- **continuing** `d0ed99bb349b83460ae0dd4a`: taiwan_semiconductor/8299 / tw.revenue.yoy_abs_20pct.v1

## Changes

- new_observation: developer_adoption/anthropic/anthropic
- new_observation: developer_adoption/google/google-genai
- new_observation: developer_adoption/google/google-generativeai
- new_observation: developer_adoption/mistral/mistralai
- new_observation: developer_adoption/openai/openai
- new_observation: developer_adoption/qwen/dashscope
- new_observation: openrouter_economics/completion_tokens_per_request/all_models/1
- new_observation: openrouter_economics/completion_tokens_per_request/all_models/7
- new_observation: openrouter_economics/prompt_tokens_per_request/all_models/1
- new_observation: openrouter_economics/prompt_tokens_per_request/all_models/7
- new_observation: openrouter_economics/realized_market_average/all_models/7
- new_observation: openrouter_economics/realized_sota_price/sota/7
- new_observation: openrouter_economics/sota_median_list_price/sota/1
- new_observation: openrouter_economics/total_tokens_per_request/all_models/1
- new_observation: openrouter_economics/total_tokens_per_request/all_models/7
- methodology_change: taiwan_semiconductor/2303
- methodology_change: taiwan_semiconductor/2317
- methodology_change: taiwan_semiconductor/2330
- methodology_change: taiwan_semiconductor/2344
- methodology_change: taiwan_semiconductor/2382
- methodology_change: taiwan_semiconductor/2408
- methodology_change: taiwan_semiconductor/3231
- methodology_change: taiwan_semiconductor/5347
- methodology_change: taiwan_semiconductor/6239
- methodology_change: taiwan_semiconductor/6669
- methodology_change: taiwan_semiconductor/8299

## Excluded coverage

- licensed_memory_prices: ADATA/DRAMeXchange payloads, images and derived price baskets are excluded pending redistribution review.
- minerals_google_trends: Local processed datasets and source permissions need separate adapters; not read by V1.
- apps_rankings: App rankings and rolling-window usage are not exported as unqualified demand signals.
- positions_theses_news: Positions, private theses, credentials, raw responses and full news bodies are never exporter inputs.
- npm_github_hf_momentum: Zero latest npm observations, changing GitHub sampling and rolling HF downloads require separate coverage gates.

Use the JSON for provenance, definitions, methodology, previous observations and quality evidence.
