# shopware-datasheet-agent

A supplier datasheet PDF becomes reviewed Shopware custom fields. Every
value keeps a quote from the PDF, and a human approves it in the Shopware
admin.

![Demo](docs/demo.gif)

## How it works

```mermaid
flowchart LR
    admin["Shopware admin: Datenblatt prüfen"] --> upload[Upload PDF]
    upload --> text[pdfplumber text]
    text --> claude["Claude tool call, strict schema"]
    claude --> check[Evidence check and unit conversion]
    check --> modal[Review modal]
    modal --> approve[Approve]
    approve --> api[Admin API writes custom fields]
```

The admin button opens the review for one product. pdfplumber turns the
PDF into text, and Claude must answer with the strict tool. Evidence and
units are checked before a human approves. Only that approval writes the
custom fields through the Admin API.

## Results

The current report is run `20261202T111732Z`: the v3 Claude rows plus three Melious arms. Haiku wins. Gemma ties the Claude arms on field accuracy at Haiku's cost, but its latency p50 is about 10× slower. DeepSeek is the cheapest arm and is on the Pareto front. Mistral failed twice because Melious does not enforce the tool schema. There are no hallucinations. The Melious calls cost 0.156 EUR.

Based on this result the review app uses `claude-haiku-5-5` by default. Set `EXTRACTION_MODEL` in `.env` to use another model.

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

Setup, verification, the gold set, and the iteration notes are in
[docs/development.md](docs/development.md).

## Where the agent was wrong

- Forced `tool_choice` was added after a review suggestion (`0927d8a`).
  Mocked tests passed. A manual code check found that Sonnet 5.5 returns
  HTTP 400 when that tool is forced, so it was reverted to auto
  (`2e1b615`). The first live run was skipped because pytest does not
  read `.env`.
- An existing custom field set was treated as complete, so pump pressure
  and the measurements never appeared in the admin. The manual approve
  onto SWDEMO10001 caught it; the suite did not (`2314eb2`). Missing
  fields are now added, and type mismatches are reported without being
  changed.
- The v2 prompt used "JURA, Siemens" as examples, and both are gold
  answers. Sonnet returned Siemens with empty evidence on
  bosch_tie20301. The report had no hallucination rate, and that field
  is uncertain, so the value stayed invisible until the raw results were
  read. Examples moved outside the gold set (`3bc4e57`), and the report
  gained a hallucination rate (`59d96b9`).
- The first hallucination rate counted stitched quotes as inventions.
  It was split into unsupported evidence and hallucinations. Stitched
  fragments must lie within 300 characters, and the same run was
  rescored with no model calls (`8f0d7ad`, `1f747cf`, `058a3fc`).
- The "Nx cheaper" factor was computed from the already-rounded cost
  ratio (`8ea4c4f`). The displayed ratio stays rounded. The factor uses
  the unrounded costs.
- In run `20261202T111732Z`, two Mistral calls returned description as a
  plain string instead of {value, evidence}. Melious does not enforce a
  strict tool schema the way Claude does. One DeepSeek call spent all
  8192 tokens on reasoning and returned no tool call. Both are recorded
  as model errors.
- Open: bosch_tie20301 prints `378x247x420 mm` with no axis order. Gold
  assumes height × width × depth, so width 247 and height 378, and both
  fields are uncertain. Sonnet read 378/247 in two of three runs, Mistral
  on every run, and DeepSeek on run 1. The PDF still needs a recheck.

## How this was built

The work follows [SPEC.md](SPEC.md). Each milestone starts in Cursor plan
mode, waits for review, and is then implemented in agent mode. One branch
and one pull request carry each milestone, and the commits use
Conventional Commits. [docs/agent-log.md](docs/agent-log.md) records what
the agent did and where it was wrong. The eval report is the acceptance
gate for extraction quality.

## Quickstart

### Requirements

- Python 3.12
- [uv](https://docs.astral.sh/uv/)
- Docker with Apple Silicon (`linux/arm64`)

### Setup

```bash
cp .env.example .env
uv sync
docker compose up -d --build
```

Generate `APP_SECRET`, put it in `.env`, render the manifest, then
install and activate the Shopware app. The full order, including the
Admin API integration, is in
[docs/development.md](docs/development.md#shopware-app).

```bash
openssl rand -hex 32
uv run python scripts/render_manifest.py
docker compose exec shopware bin/console app:install --activate DatasheetAgent
docker compose exec shopware bin/console app:activate DatasheetAgent
```

## Stack

Python 3.12, uv, FastAPI, pdfplumber, Pydantic, Claude via the Anthropic
API, and Shopware 6 in Docker.
