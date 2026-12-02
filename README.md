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

## Shopware (M1)

Pinned image: `dockware/shopware:6.7.16.2` (`linux/arm64`). Shopware is on
host port 8080 so the review app can use 8000.

Shopware alone:

```bash
docker compose up -d shopware
```

The Compose file also defines the review app. Starting both is described
in [Run with Docker](#run-with-docker).

Wait until the storefront answers at http://localhost:8080, then open
http://localhost:8080/admin.

### Create the Admin API integration

Do this once in the Shopware admin. The keys are not created by code.

1. Open **Settings → System → Integrations** (Einstellungen → System → Integrationen).
2. Add an integration named `datasheet-agent`.
3. Enable administrator access.
4. Copy the access key id and the secret access key.
5. Save the integration.
6. Put both values into `.env` as `SHOPWARE_ACCESS_KEY_ID` and
   `SHOPWARE_SECRET_ACCESS_KEY`. Leave `SHOPWARE_URL=http://localhost:8080`.

The MySQL volume keeps this integration across `docker compose` restarts.

## Verify M1

Unit tests do not need Docker:

```bash
uv run pytest
```

List existing products (read-only). The script never creates a product:

```bash
uv run python scripts/m1_verify.py
```

If the list is empty, stop. Otherwise set one product number in `.env`:

```bash
SHOPWARE_DEMO_PRODUCT_NUMBER=...
```

Run the script again. It reads that product, creates the custom field set
`custom_coffee_machine` when missing, patches the first mapped field with a
typed sentinel, and prints before and after.

```bash
uv run python scripts/m1_verify.py
```

Expected output includes the product number, `custom field set custom_coffee_machine: created` (or `exists` on a second run), and a non-empty `after` value.

## Verify M2

Unit tests do not need an API key or the sample PDFs:

```bash
uv run pytest
```

The live smoke test calls Claude with a short inline datasheet. The command reads `ANTHROPIC_API_KEY` from `.env`. Without that key the test is skipped:

```bash
uv run --env-file .env pytest -m live
```

The live check calls Claude for three manufacturer datasheets. Put
`ANTHROPIC_API_KEY` in `.env`, then download the PDFs listed in
[evals/coffee_machine/sources.md](evals/coffee_machine/sources.md):

```bash
mkdir -p evals/coffee_machine/pdfs
curl -L -o evals/coffee_machine/pdfs/siemens_eq500_tp553g07.pdf \
  https://media3.bsh-group.com/Documents/specsheet/en-GB/TP553G07.pdf
curl -L -o evals/coffee_machine/pdfs/philips_ep2230.pdf \
  https://www.documents.philips.com/assets/20231113/eda4b51991d04ec295f0b0b90110c91f.pdf
curl -L -o evals/coffee_machine/pdfs/yunio_x90.pdf \
  https://yunio.eu/cdn/shop/files/YUNIO_X90_EN_FACTSHEET_1.pdf
```

```bash
uv run python scripts/m2_verify.py
```

The script exits 0 and prints one validated JSON object per PDF, then
`valid: coffee_machine`, then the model, input tokens, output tokens, and
duration. Each object has the category fields plus `manufacturer`,
`model_name`, and `description`, and each field has `value`, `evidence`,
and `confidence`. A missing file, a missing API key, or an invalid model
response exits 1 and names the file.

## Verify M3

Unit tests cover evidence normalization, ambiguous numbers, dimension
chains, unit conversion, and field status. They do not need an API key:

```bash
uv run pytest
```

The live check extracts the three sample PDFs and prints each field's
status and rounding flag. It reads `ANTHROPIC_API_KEY` from `.env`.
Download the PDFs listed under Verify M2 first.

```bash
uv run python scripts/m3_verify.py
```

The script exits 0 and, for each PDF, prints one line per field with
`status`, `rounding_flag`, and `value`. A field that is not `supported`
also prints its `evidence` quote. Then it prints `valid: coffee_machine`
and the token counts. A missing file, a missing API key, or an invalid
model response exits 1 and names the file.

## Verify M4

Unit tests use a fake LLM and a mocked Shopware Admin API. They do not
need Docker or an API key:

```bash
uv run pytest
```

The review app listens on port 8000. Shopware stays on port 8080.
`uv run --env-file .env` loads the API key and the Admin API credentials.
The app does not read `SHOPWARE_DEMO_PRODUCT_NUMBER`. HTMX is served from
the repo, so the pages do not fetch it from the network.

```bash
uv run --env-file .env uvicorn review.asgi:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. Search for a product by number or name, choose
a category, and upload one PDF. Extraction usually takes 5–10 seconds; the
button stays disabled and the page shows “Extracting fields…” while it
runs. Review the rows, then click Approve once. The result page lists the
values written and the Shopware status. Uploaded PDFs are stored in
`uploads/`, and the run log in `data/review.sqlite`. Both directories are
git-ignored. A missing `ANTHROPIC_API_KEY`, `SHOPWARE_URL`,
`SHOPWARE_ACCESS_KEY_ID`, `SHOPWARE_SECRET_ACCESS_KEY`, `APP_NAME`,
`APP_SECRET`, `APP_URL_INTERNAL`, or `APP_URL_PUBLIC` stops startup
and names the missing variables.

## Run with Docker

The review app is the Compose service `app`, built for `linux/arm64`,
next to Shopware. The browser uses http://localhost:8000. Inside the
Compose network Shopware reaches the app at `http://app:8000`.

Stop anything already listening on port 8000, then:

```bash
docker compose up -d --build
```

The uv command in Verify M4 stays the way to run the same app on the
host. `.env` keeps `SHOPWARE_URL=http://localhost:8080` for that.
The `app` service overrides it to `http://shopware`, because the
Shopware service listens on port 80 inside the network.

`data/` and `uploads/` are bind-mounted. Category schemas are copied
into the image. The container runs as uid 1000. On macOS, if it cannot
write `data/` or `uploads/`, set `APP_UID=501` in `.env` or the shell
and build again:

```bash
APP_UID=501 docker compose up -d --build
```

From the Shopware container:

```bash
docker compose exec -T shopware curl -fsS http://app:8000/
```

## Shopware App

`APP_NAME` stays `DatasheetAgent`. It is part of the registration proof
and matches the manifest name.

Generate `APP_SECRET` and put it in `.env`. The value has to be hex:

```bash
openssl rand -hex 32
```

Render the manifest. The rendered file contains the secret and is
git-ignored:

```bash
uv run python scripts/render_manifest.py
```

Dockware's PHP-FPM does not read the container `APP_URL`. The shopware
service sets `SHOP_DOMAIN=localhost:8080`, and Dockware writes
`http://localhost:8080` into the shop `.env`. That origin is what
Shopware sends at registration and what the app uses for
`frame-ancestors`. Restart Shopware so it picks that up before the app
is installed:

```bash
docker compose up -d shopware
```

Install only after http://localhost:8000 answers. Shopware's handshake
timeout is 5 seconds.

```bash
docker compose exec shopware bin/console app:refresh
docker compose exec shopware bin/console app:install --activate DatasheetAgent
docker compose exec shopware bin/console app:activate DatasheetAgent
docker compose exec shopware bin/console cache:clear
```

The installer lists the manifest permissions and asks before it grants them. `--force` grants those permissions without the prompt. `app:activate` turns the action button on when the app is already installed.

If `APP_URL` changes after the app is installed:

```bash
docker compose exec shopware bin/console app:url-change:resolve
```

The registered shop URL is the browser origin. The app uses it to
identify the shop and to set `frame-ancestors`. Admin API calls from
the app container use `SHOPWARE_URL` (`http://shopware`), with the API
key and secret from the registration. The standalone UI at
http://localhost:8000 still uses the integration in `.env`.

In the admin, open a product and click **Datenblatt prüfen**. The review
UI opens for that product. There is no product search in the modal.

## Gold set

Nine real manufacturer datasheets for `coffee_machine`, labelled
according to [evals/coffee_machine/CONVENTIONS.md](evals/coffee_machine/CONVENTIONS.md).

Drafts were created with Claude Opus 5.5 (effort: high). A human checks
every field against the PDF before `reviewed` is set to true.

The drafting model and the three Claude arms are from the same model
family. That is a bias risk. The three open-weight arms are from other
families, and `gemma-4-31b` also scores 1.000, which argues against a
gold set that favours Claude. The mitigation is the human review
against the PDF and the evidence quote stored on every field.

The few-shot example is a De'Longhi ESAM 3000.B. Gold document
`delonghi_ecam29x` is the same brand. The haiku-fewshot arm sees
"De'Longhi" in its example. The impact is small because the brand is
also printed in the ECAM manual. The example is not replaced.

The report names a winner only when every gold file is reviewed.

## Verify M5

Unit tests do not call a model API (Anthropic or Melious). Matplotlib
and seaborn are in the `evals` dependency group:

```bash
uv run --group evals pytest
```

The dry run scores the nine drafts and writes the report and both plots
under `evals/results/<run-id>/`. It does not call the Messages API, and
it does not write `evals/report.md`.

```bash
uv run --group evals python -m evals.runner \
  --category coffee_machine \
  --include-unreviewed \
  --dry-run
```

That command spends nothing on a model API. The eval runner reads
`MELIOUS_API_KEY`. `MELIOUS_BASE_URL` is optional and defaults to
`https://api.melious.ai/v1`.

The Melious extend reuses the v3 Claude rows and calls only the
open-weight cells:

```bash
uv run --group evals --env-file .env python -m evals.runner --extend 20261201T151730Z
```

That extend cost 0.156 EUR. A live run of the Claude-only matrix,
without `--dry-run`, is about $1–$3.

## Iteration

The first run found specification gaps, not model errors. Numeric fields
were correct for all Claude arms in v1 and v3.

v2 was discarded because the manufacturer prompt named gold brands (JURA,
Siemens) and the report had no hallucination rate, so Sonnet returned
Siemens with empty evidence on bosch_tie20301.

The first hallucination count mixed stitched quotes with invented values,
and rescoring splits unsupported evidence from hallucinations.

Run `20261202T111732Z` reused the 81 v3 Claude rows and added three
open-weight arms. Two Mistral calls failed because description came
back as a plain string, not {value, evidence}; Melious does not enforce
strict tool schemas the way Claude does. One DeepSeek call spent all
8192 tokens on reasoning and returned no tool call. gemma-4-31b matched
the Claude arms on field accuracy, which supports the gold set as a
model-independent reference. Open point: on bosch_tie20301 most arms
read width 378 / height 247, the opposite of the uncertain gold
assumption. The PDF still needs a recheck.

v1 is [evals/history/v1/report.md](evals/history/v1/report.md). The
current [evals/report.md](evals/report.md) keeps the v3 Claude rows and
adds the Melious extend.

The table compares the Claude arms only, v1 against v3.

| arm | field accuracy v1 | field accuracy v3 | manufacturer v1 | manufacturer v3 | model_name v1 | model_name v3 | cost p50 v1 (USD) | cost p50 v3 (USD) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| sonnet | 0.946 | 1.000 | 0.714 | 1.000 | 0.750 | 1.000 | 0.018110 | 0.018130 |
| haiku | 0.932 | 1.000 | 0.571 | 1.000 | 0.750 | 1.000 | 0.000930 | 0.001016 |
| haiku-fewshot | 0.950 | 1.000 | 0.762 | 1.000 | 0.750 | 1.000 | 0.001329 | 0.001336 |
