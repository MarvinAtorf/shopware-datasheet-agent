Gold labels were drafted by Claude Opus 5.5 (effort: high) from the PDFs, and a human checks every field against the PDF before it is reviewed.

## Open-weight models via Melious

gemma-4-31b (gemma-4-31b), deepseek-v4-flash (deepseek-v4-flash-0731), and mistral-small-4 (mistral-small-4-119b-instruct) are open-weight models served by Melious in the EU. Each arm uses the base prompt, no few-shot example, and reasoning_effort low.

## Unreviewed gold
None.

## Gates

| arm | parse rate | field accuracy | hallucination rate | unsupported evidence | cost p50 (USD) | cost p95 (USD) | stability | accuracy vs sonnet | cost p50 vs sonnet |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| sonnet | 1.000 | 1.000 | 0.000 | 0.011 | 0.018130 | 0.076746 | 1.000 | — | — |
| haiku | 1.000 | 1.000 | 0.000 | 0.033 | 0.001016 | 0.004094 | 1.000 | +0.000 | 0.06× (17.8× cheaper) |
| haiku-fewshot | 1.000 | 1.000 | 0.000 | 0.022 | 0.001336 | 0.004352 | 1.000 | +0.000 | 0.07× (13.6× cheaper) |
| gemma-4-31b | 1.000 | 1.000 | 0.000 | 0.015 | 0.001071 | 0.002653 | 1.000 | +0.000 | 0.06× (16.9× cheaper) |
| deepseek-v4-flash | 0.963 | 0.972 | 0.000 | 0.085 | 0.000866 | 0.002596 | 0.972 | -0.028 | 0.05× (20.9× cheaper) |
| mistral-small-4 | 0.926 | 0.912 | 0.000 | 0.072 | 0.002051 | 0.008277 | 0.912 | -0.088 | 0.11× (8.8× cheaper) |

## Field accuracy

| field | sonnet | haiku | haiku-fewshot | gemma-4-31b | deepseek-v4-flash | mistral-small-4 |
| --- | --- | --- | --- | --- | --- | --- |
| power_watts | 1.000 | 1.000 | 1.000 | 1.000 | 0.963 | 0.926 |
| water_tank_liters | 1.000 | 1.000 | 1.000 | 1.000 | 0.963 | 0.926 |
| has_grinder | 1.000 | 1.000 | 1.000 | 1.000 | 0.963 | 0.926 |
| pump_pressure_bar | 1.000 | 1.000 | 1.000 | 1.000 | 0.963 | 0.926 |
| width_mm | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.867 |
| height_mm | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.867 |
| depth_mm | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.867 |
| weight_kg | 1.000 | 1.000 | 1.000 | 1.000 | 0.958 | 0.917 |
| manufacturer | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.905 |
| model_name | 1.000 | 1.000 | 1.000 | 1.000 | 0.944 | 0.944 |

## Hallucinations

None.

## Unsupported evidence

| arm | document | run | field | value |
| --- | --- | --- | --- | --- |
| sonnet | delonghi_ecam29x.pdf | 1 | has_grinder | true |
| sonnet | delonghi_ecam29x.pdf | 2 | has_grinder | true |
| sonnet | delonghi_ecam29x.pdf | 3 | has_grinder | true |
| haiku | delonghi_ecam29x.pdf | 1 | has_grinder | true |
| haiku | delonghi_ecam29x.pdf | 2 | has_grinder | true |
| haiku | delonghi_ecam29x.pdf | 3 | has_grinder | true |
| haiku | jura_a9_a900.pdf | 1 | water_tank_liters | 1.1 |
| haiku | jura_a9_a900.pdf | 1 | has_grinder | true |
| haiku | jura_a9_a900.pdf | 2 | water_tank_liters | 1.1 |
| haiku | jura_a9_a900.pdf | 2 | has_grinder | true |
| haiku | jura_a9_a900.pdf | 3 | water_tank_liters | 1.1 |
| haiku | jura_a9_a900.pdf | 3 | has_grinder | true |
| haiku-fewshot | jura_a9_a900.pdf | 1 | water_tank_liters | 1.1 |
| haiku-fewshot | jura_a9_a900.pdf | 1 | has_grinder | true |
| haiku-fewshot | jura_a9_a900.pdf | 2 | water_tank_liters | 1.1 |
| haiku-fewshot | jura_a9_a900.pdf | 2 | has_grinder | true |
| haiku-fewshot | jura_a9_a900.pdf | 3 | water_tank_liters | 1.1 |
| haiku-fewshot | jura_a9_a900.pdf | 3 | has_grinder | true |
| gemma-4-31b | delonghi_ecam29x.pdf | 3 | height_mm | 360 |
| gemma-4-31b | jura_a9_a900.pdf | 1 | water_tank_liters | 1.1 |
| gemma-4-31b | jura_a9_a900.pdf | 2 | water_tank_liters | 1.1 |
| gemma-4-31b | jura_a9_a900.pdf | 3 | water_tank_liters | 1.1 |
| deepseek-v4-flash | bosch_tie20301.pdf | 1 | width_mm | 378 |
| deepseek-v4-flash | bosch_tie20301.pdf | 1 | height_mm | 247 |
| deepseek-v4-flash | bosch_tie20301.pdf | 1 | depth_mm | 420 |
| deepseek-v4-flash | bosch_tie20301.pdf | 1 | weight_kg | 7.1 |
| deepseek-v4-flash | bosch_tie20301.pdf | 3 | width_mm | 247 |
| deepseek-v4-flash | bosch_tie20301.pdf | 3 | height_mm | 378 |
| deepseek-v4-flash | bosch_tie20301.pdf | 3 | depth_mm | 420 |
| deepseek-v4-flash | bosch_tie20301.pdf | 3 | weight_kg | 7.1 |
| deepseek-v4-flash | delonghi_ecam29x.pdf | 1 | has_grinder | true |
| deepseek-v4-flash | delonghi_ecam29x.pdf | 1 | manufacturer | "De'Longhi" |
| deepseek-v4-flash | delonghi_ecam29x.pdf | 2 | manufacturer | "De'Longhi" |
| deepseek-v4-flash | delonghi_ecam29x.pdf | 3 | has_grinder | true |
| deepseek-v4-flash | delonghi_ecam29x.pdf | 3 | manufacturer | "De'Longhi" |
| deepseek-v4-flash | jura_a9_a900.pdf | 1 | water_tank_liters | 1.1 |
| deepseek-v4-flash | jura_a9_a900.pdf | 1 | has_grinder | true |
| deepseek-v4-flash | jura_a9_a900.pdf | 1 | manufacturer | "JURA" |
| deepseek-v4-flash | jura_a9_a900.pdf | 2 | water_tank_liters | 1.1 |
| deepseek-v4-flash | jura_a9_a900.pdf | 2 | has_grinder | true |
| deepseek-v4-flash | jura_a9_a900.pdf | 3 | water_tank_liters | 1.1 |
| deepseek-v4-flash | jura_a9_a900.pdf | 3 | has_grinder | true |
| deepseek-v4-flash | jura_e8_e80.pdf | 3 | has_grinder | true |
| deepseek-v4-flash | jura_e8_e80.pdf | 3 | manufacturer | "JURA" |
| mistral-small-4 | bosch_tie20301.pdf | 1 | width_mm | 378 |
| mistral-small-4 | bosch_tie20301.pdf | 1 | height_mm | 247 |
| mistral-small-4 | bosch_tie20301.pdf | 1 | depth_mm | 420 |
| mistral-small-4 | bosch_tie20301.pdf | 1 | weight_kg | 7.1 |
| mistral-small-4 | bosch_tie20301.pdf | 2 | width_mm | 378 |
| mistral-small-4 | bosch_tie20301.pdf | 2 | height_mm | 247 |
| mistral-small-4 | bosch_tie20301.pdf | 2 | depth_mm | 420 |
| mistral-small-4 | bosch_tie20301.pdf | 2 | weight_kg | 7.1 |
| mistral-small-4 | delonghi_ecam29x.pdf | 1 | manufacturer | "De'Longhi" |
| mistral-small-4 | delonghi_ecam29x.pdf | 2 | has_grinder | true |
| mistral-small-4 | delonghi_ecam29x.pdf | 2 | manufacturer | "De'Longhi" |
| mistral-small-4 | delonghi_ecam29x.pdf | 3 | manufacturer | "De'Longhi" |
| mistral-small-4 | melitta_avanza_f270-100.pdf | 2 | has_grinder | true |
| mistral-small-4 | siemens_eq500_tp553g07.pdf | 2 | power_watts | 1500 |
| mistral-small-4 | siemens_eq500_tp553g07.pdf | 2 | width_mm | 378 |
| mistral-small-4 | siemens_eq500_tp553g07.pdf | 2 | height_mm | 272 |
| mistral-small-4 | siemens_eq500_tp553g07.pdf | 2 | depth_mm | 472 |
| mistral-small-4 | siemens_eq500_tp553g07.pdf | 2 | weight_kg | 8.1 |

## Pareto

| arm | field accuracy | cost p50 (USD) | cost p95 (USD) | latency p50 (s) | latency p95 (s) | on front |
| --- | --- | --- | --- | --- | --- | --- |
| sonnet | 1.000 | 0.018130 | 0.076746 | 5.258791 | 6.023830 | no |
| haiku | 1.000 | 0.001016 | 0.004094 | 4.535370 | 6.230825 | yes |
| haiku-fewshot | 1.000 | 0.001336 | 0.004352 | 5.758395 | 7.630489 | no |
| gemma-4-31b | 1.000 | 0.001071 | 0.002653 | 48.060861 | 149.001462 | no |
| deepseek-v4-flash | 0.972 | 0.000866 | 0.002596 | 9.298812 | 20.891692 | yes |
| mistral-small-4 | 0.912 | 0.002051 | 0.008277 | 11.732073 | 41.684777 | no |

![Cost per document by arm](report/pareto.png)

Each row is one arm, cheapest at the top. The dot is cost p50 and the line runs to cost p95. The label is field accuracy, and Pareto marks an arm on the front.

![Latency per document call by arm](report/runs.png)

## Billed vs computed

Credits are the EUR equivalent reported by Melious, including when the request was paid in energy. Computed EUR is the tier price for the same calls.

| arm | billed calls | billed EUR | computed EUR | billed − computed |
| --- | --- | --- | --- | --- |
| gemma-4-31b | 27 | 0.035579 | 0.037459 | -0.001880 |
| deepseek-v4-flash | 26 | 0.028236 | 0.031677 | -0.003441 |
| mistral-small-4 | 25 | 0.083112 | 0.083112 | 0.000000 |

## Price source

- sonnet (claude-sonnet-5-5), retrieved 2026-12-01, currency USD, source https://platform.claude.com/docs/en/about-claude/pricing
  - no input limit: input 2.0 USD / 1M tokens, output 10.0 USD / 1M tokens
- haiku (claude-haiku-5-5), retrieved 2026-12-01, currency USD, source https://platform.claude.com/docs/en/about-claude/pricing
  - up to 100000 input tokens: input 0.1 USD / 1M tokens, output 0.5 USD / 1M tokens
  - no input limit: input 0.5 USD / 1M tokens, output 2.5 USD / 1M tokens
- haiku-fewshot (claude-haiku-5-5), retrieved 2026-12-01, currency USD, source https://platform.claude.com/docs/en/about-claude/pricing
  - up to 100000 input tokens: input 0.1 USD / 1M tokens, output 0.5 USD / 1M tokens
  - no input limit: input 0.5 USD / 1M tokens, output 2.5 USD / 1M tokens
- gemma-4-31b (gemma-4-31b), retrieved 2026-12-02, currency EUR, source https://api.melious.ai/v1/models?include_meta=true
  - no input limit: input 0.1 EUR / 1M tokens, output 0.3 EUR / 1M tokens
  - converted to USD at 1.0907 USD per EUR (ECB euro reference rate, retrieved 2026-12-02, https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/eurofxref-graph-usd.en.html)
- deepseek-v4-flash (deepseek-v4-flash-0731), retrieved 2026-12-02, currency EUR, source https://api.melious.ai/v1/models?include_meta=true
  - no input limit: input 0.1 EUR / 1M tokens, output 0.25 EUR / 1M tokens
  - converted to USD at 1.0907 USD per EUR (ECB euro reference rate, retrieved 2026-12-02, https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/eurofxref-graph-usd.en.html)
- mistral-small-4 (mistral-small-4-119b-instruct), retrieved 2026-12-02, currency EUR, source https://api.melious.ai/v1/models?include_meta=true
  - no input limit: input 0.2 EUR / 1M tokens, output 0.7 EUR / 1M tokens
  - converted to USD at 1.0907 USD per EUR (ECB euro reference rate, retrieved 2026-12-02, https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/eurofxref-graph-usd.en.html)

## API failures

None.

Winner: haiku.
