Gold labels were drafted by Claude Opus 5.5 (effort: high) from the PDFs, and a human checks every field against the PDF before it is reviewed.

## Unreviewed gold
None.

## Gates

| arm | parse rate | field accuracy | hallucination rate | cost p50 (USD) | cost p95 (USD) | stability | accuracy vs sonnet | cost p50 vs sonnet |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| sonnet | 1.000 | 1.000 | 0.022 | 0.018130 | 0.076746 | 1.000 | — | — |
| haiku | 1.000 | 1.000 | 0.033 | 0.001016 | 0.004094 | 1.000 | +0.000 | 0.06× (16.7× cheaper) |
| haiku-fewshot | 1.000 | 1.000 | 0.026 | 0.001336 | 0.004352 | 1.000 | +0.000 | 0.07× (14.3× cheaper) |

## Field accuracy

| field | sonnet | haiku | haiku-fewshot |
| --- | --- | --- | --- |
| power_watts | 1.000 | 1.000 | 1.000 |
| water_tank_liters | 1.000 | 1.000 | 1.000 |
| has_grinder | 1.000 | 1.000 | 1.000 |
| pump_pressure_bar | 1.000 | 1.000 | 1.000 |
| width_mm | 1.000 | 1.000 | 1.000 |
| height_mm | 1.000 | 1.000 | 1.000 |
| depth_mm | 1.000 | 1.000 | 1.000 |
| weight_kg | 1.000 | 1.000 | 1.000 |
| manufacturer | 1.000 | 1.000 | 1.000 |
| model_name | 1.000 | 1.000 | 1.000 |

## Hallucinations

| arm | document | run | field | value |
| --- | --- | --- | --- | --- |
| sonnet | delonghi_ecam29x.pdf | 1 | has_grinder | true |
| sonnet | delonghi_ecam29x.pdf | 2 | has_grinder | true |
| sonnet | delonghi_ecam29x.pdf | 3 | has_grinder | true |
| sonnet | jura_a9_a900.pdf | 1 | water_tank_liters | 1.1 |
| sonnet | jura_a9_a900.pdf | 2 | water_tank_liters | 1.1 |
| sonnet | jura_a9_a900.pdf | 3 | water_tank_liters | 1.1 |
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
| haiku-fewshot | melitta_avanza_f270-100.pdf | 2 | has_grinder | true |

## Pareto

| arm | field accuracy | cost p50 (USD) | cost p95 (USD) | latency p50 (s) | latency p95 (s) | on front |
| --- | --- | --- | --- | --- | --- | --- |
| sonnet | 1.000 | 0.018130 | 0.076746 | 5.258791 | 6.023830 | no |
| haiku | 1.000 | 0.001016 | 0.004094 | 4.535370 | 6.230825 | yes |
| haiku-fewshot | 1.000 | 0.001336 | 0.004352 | 5.758395 | 7.630489 | no |

![Pareto](report/pareto.png)

![Document runs](report/runs.png)

## Price source

- sonnet (claude-sonnet-5-5), retrieved 2026-12-01, currency USD, source https://platform.claude.com/docs/en/about-claude/pricing
  - no input limit: input 2.0 USD / 1M tokens, output 10.0 USD / 1M tokens
- haiku (claude-haiku-5-5), retrieved 2026-12-01, currency USD, source https://platform.claude.com/docs/en/about-claude/pricing
  - up to 100000 input tokens: input 0.1 USD / 1M tokens, output 0.5 USD / 1M tokens
  - no input limit: input 0.5 USD / 1M tokens, output 2.5 USD / 1M tokens
- haiku-fewshot (claude-haiku-5-5), retrieved 2026-12-01, currency USD, source https://platform.claude.com/docs/en/about-claude/pricing
  - up to 100000 input tokens: input 0.1 USD / 1M tokens, output 0.5 USD / 1M tokens
  - no input limit: input 0.5 USD / 1M tokens, output 2.5 USD / 1M tokens

## API failures

None.

Winner: haiku.
