Gold labels were drafted by Claude Opus 5.5 (effort: high) from the PDFs, and a human checks every field against the PDF before it is reviewed.

## Unreviewed gold
None.

## Gates

| arm | parse rate | field accuracy | cost p50 (USD) | cost p95 (USD) | stability | accuracy vs sonnet | cost p50 vs sonnet |
| --- | --- | --- | --- | --- | --- | --- | --- |
| sonnet | 1.000 | 0.946 | 0.018110 | 0.076776 | 1.000 | — | — |
| haiku | 1.000 | 0.932 | 0.000930 | 0.004158 | 1.000 | -0.014 | 0.05× (20× cheaper) |
| haiku-fewshot | 1.000 | 0.950 | 0.001329 | 0.004332 | 0.982 | +0.005 | 0.07× (14.3× cheaper) |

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
| manufacturer | 0.714 | 0.571 | 0.762 |
| model_name | 0.750 | 0.750 | 0.750 |

## Pareto

| arm | field accuracy | cost p50 (USD) | cost p95 (USD) | latency p50 (s) | latency p95 (s) | on front |
| --- | --- | --- | --- | --- | --- | --- |
| sonnet | 0.946 | 0.018110 | 0.076776 | 5.381075 | 6.230116 | no |
| haiku | 0.932 | 0.000930 | 0.004158 | 4.582424 | 6.302832 | yes |
| haiku-fewshot | 0.950 | 0.001329 | 0.004332 | 5.324167 | 7.136725 | yes |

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

Winner: haiku-fewshot.
