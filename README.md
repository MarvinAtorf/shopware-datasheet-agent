# shopware-datasheet-agent

Clickable prototype that turns supplier datasheet PDFs into reviewed product
data in a local Shopware 6 shop. Milestone M1 is the Shopware container and
Admin API client. Milestone M2 extracts structured fields from a datasheet PDF.
Milestone M3 checks each field's evidence and converts units. Milestone M4 is
the review UI. Milestone M4.1 runs that UI in Docker next to Shopware.
Milestone M4.2 is the Shopware App inside the admin. Milestone M5 is
the eval runner: a gold set and three Claude arms. Milestone M5.1 adds
three open-weight arms via Melious.

## Results

The current report is run `20261202T111732Z`: the v3 Claude rows plus three Melious arms. Haiku wins. Gemma ties the Claude arms on field accuracy at Haiku's cost, but its latency p50 is about 10× slower. DeepSeek is the cheapest arm and is on the Pareto front. Mistral failed twice because Melious does not enforce the tool schema. There are no hallucinations. The Melious calls cost 0.156 EUR.

| arm | provider | parse rate | field accuracy | unsupported evidence | cost p50 (USD) | latency p50 (s) |
| --- | --- | --- | --- | --- | --- | --- |
| sonnet | Anthropic | 1.000 | 1.000 | 0.011 | 0.018130 | 5.3 |
| haiku | Anthropic | 1.000 | 1.000 | 0.033 | 0.001016 | 4.5 |
| haiku-fewshot | Anthropic | 1.000 | 1.000 | 0.022 | 0.001336 | 5.8 |
| gemma-4-31b | Melious | 1.000 | 1.000 | 0.015 | 0.001071 | 48.1 |
| deepseek-v4-flash | Melious | 0.963 | 0.972 | 0.085 | 0.000866 | 9.3 |
| mistral-small-4 | Melious | 0.926 | 0.912 | 0.072 | 0.002051 | 11.7 |

![Cost per document by arm](evals/report/pareto.png)

Each row is one arm, cheapest at the top. The dot is cost p50 and the line runs to cost p95. The label is field accuracy, and Pareto marks an arm on the front.

![Latency per document call by arm](evals/report/runs.png)

Each dot is one successful call. An x is a failed call. The vertical spread keeps calls in the same row apart.

The full report is [evals/report.md](evals/report.md). The first run is [evals/history/v1/report.md](evals/history/v1/report.md).

## Requirements

- Python 3.12
- [uv](https://docs.astral.sh/uv/)
- Docker with Apple Silicon (`linux/arm64`)

## Setup

```bash
cp .env.example .env
uv sync
```

Setup, verification, the gold set, and the iteration notes are in
[docs/development.md](docs/development.md).
