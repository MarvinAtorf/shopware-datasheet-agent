Gold labels were drafted by Claude Opus 5.5 (effort: high) from the PDFs, and a human checks every field against the PDF before it is reviewed.

## Unreviewed gold
None.

## Gates

| arm | parse rate | field accuracy | cost p50 (USD) | cost p95 (USD) | stability | accuracy vs sonnet | cost p50 vs sonnet |
| --- | --- | --- | --- | --- | --- | --- | --- |
| sonnet | 1.000 | 1.000 | 0.018064 | 0.076830 | 1.000 | — | — |
| haiku | 1.000 | 1.000 | 0.001009 | 0.004093 | 1.000 | +0.000 | 0.06× (16.7× cheaper) |
| haiku-fewshot | 1.000 | 1.000 | 0.001365 | 0.004390 | 1.000 | +0.000 | 0.08× (12.5× cheaper) |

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

## Pareto

| arm | field accuracy | cost p50 (USD) | cost p95 (USD) | latency p50 (s) | latency p95 (s) | on front |
| --- | --- | --- | --- | --- | --- | --- |
| sonnet | 1.000 | 0.018064 | 0.076830 | 5.452232 | 6.334711 | no |
| haiku | 1.000 | 0.001009 | 0.004093 | 4.013633 | 6.812434 | yes |
| haiku-fewshot | 1.000 | 0.001365 | 0.004390 | 5.839563 | 7.524924 | no |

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
