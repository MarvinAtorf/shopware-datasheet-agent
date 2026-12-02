# SPEC – shopware-datasheet-agent

## 1. Goal
A clickable prototype that turns supplier datasheets (PDF) into reviewed
product data in a Shopware 6 shop. An LLM extracts structured attributes
based on a configurable category schema, a human reviews and approves
them, and only approved data is written to Shopware via the Admin API.

The review happens inside the Shopware admin. An action button
"Datenblatt prüfen" on the product detail page opens the review UI in a
modal (iframe) for that product. The FastAPI service is the app server
of a Shopware App (App System).

The system is category-agnostic: adding a product category means adding
one schema file, not writing code.

Timebox: 5 working days – standalone prototype (M1–M4) in 2 days,
Docker and Shopware App (M4.1–M4.2) in 1 day, evaluation and
documentation (M5–M6) in 2 days.

## 2. Non-goals
- No own user management – requests are authenticated by Shopware App
  signatures
- No product creation – only updating existing products
- No image extraction from PDFs
- No automatic category detection – the user selects the category
- No production deployment
- No publishing to the Shopware Store
- No Meteor Admin SDK styling – plain HTML inside the iframe

## 3. User flow
1. User opens an existing product in the Shopware admin and clicks
   the action button "Datenblatt prüfen". The product comes from the
   action button context; there is no product search in this flow.
2. A modal opens with the review UI. User selects a category schema
   and uploads a datasheet PDF.
3. System extracts text and runs LLM extraction against the schema.
4. Review page shows each field with: proposed value, current Shopware
   value, and the source quote from the PDF (evidence).
5. User edits, accepts, or rejects each field.
6. User clicks "Approve" → system writes accepted fields to Shopware
   with the credentials from the app registration.
7. Every run is logged (model, category, tokens, cost, duration,
   decisions).

Local development mode: the standalone UI from M4 (product search,
then steps 2–7) stays available on http://localhost:8000 and uses the
credentials from `.env`.

## 4. Data model

### 4.1 Category schemas
Each category is defined in `schemas/<category>.yaml`:

```yaml
category: coffee_machine
label: Kaffeemaschine
fields:
  - name: power_watts
    type: int
    unit: W
    description: Rated power consumption
  - name: water_tank_liters
    type: float
    unit: l
    description: Water tank capacity
  - name: has_grinder
    type: bool
    description: Built-in coffee grinder
```

Supported types: `str`, `int`, `float`, `bool`.
Supported units for conversion: length (mm, cm, m), mass (g, kg),
volume (ml, l), power (W, kW), pressure (bar). Values are normalized
to the unit defined in the schema.

The Pydantic model, the extraction prompt, and the Shopware mapping
are generated from the schema at runtime.

### 4.2 Common fields
Every category additionally gets:
- `manufacturer` (str)
- `model_name` (str)
- `description` (str, 2–3 sentences, generated)

### 4.3 Extracted field structure
Every extracted field carries:
- `value` (or `null` if not found – never guess)
- `evidence`: verbatim quote from the PDF supporting the value
- `confidence`: low / medium / high

Rule: a value without evidence found in the source text is flagged as
"unsupported" in the UI and cannot be approved without manual edit.
A quote may be several fragments separated by an ellipsis (`...` or
`…`), a semicolon, or a line break. Fragments shorter than 3
characters are ignored. Every remaining fragment must occur in the
normalised source, all of them inside one window of 300 characters
measured from the start of the leftmost match to the end of the
rightmost. Every occurrence of the first fragment is tried. Fragment
order does not matter. A quote that is itself in the source stays
supported.

### 4.4 Categories in scope
- `coffee_machine` – primary category, full gold set
- `monitor` – stretch goal, proves the schema approach generalizes

## 5. Architecture
- Python 3.12, dependencies managed with uv
- FastAPI, Pydantic v2 (dynamic models via `create_model`), PyYAML
- UI: server-rendered Jinja2 templates + HTMX (no SPA)
- Storage: SQLite (runs, field decisions, cost log, registered shops)
- PDF text: pdfplumber
- LLM: provider-agnostic client interface. The review app uses the
  Anthropic API with structured output (tool use). Evals also call
  Melious through an OpenAI-compatible client.
- Shopware 6: local instance via Docker, must run natively on arm64
  (Apple Silicon); Admin API via OAuth client_credentials
- Mapping: schema fields → product custom fields (one custom field
  set per category, `custom_<category>_<field>`), description →
  product description
- The review app runs as a Docker service next to Shopware (M4.1).

Modules:
- `schemas/` – category YAML files
- `core/` – schema loader, dynamic model builder, unit conversion
- `ingest/` – PDF to text
- `extraction/` – prompt builder, LLM client interface, Anthropic
  client, OpenAI-compatible client, evidence check
- `shopware/` – API client (auth, search, read and patch product,
  create or align custom field set from schema)
- `review/` – FastAPI routes + templates
- `shopware_app/` – registration, signature checks, action button,
  session tokens
- `shopware-app/DatasheetAgent/manifest.xml` – app manifest
- `evals/` – gold sets, runner, review file, report

### 5.1 Shopware App
- Manifest in `shopware-app/DatasheetAgent/manifest.xml`, installed
  into the Shopware container under `custom/apps/DatasheetAgent` and
  activated with `bin/console app:install --activate DatasheetAgent`.
- Registration handshake: `/app/register` and `/app/confirm`. The app
  verifies the shop signature, answers with the proof, and stores per
  shop: shop id, shop URL, API key, secret key, shop secret (SQLite).
  These credentials replace the manually created integration for the
  review flow.
- Action button on entity `product`, view `detail`. Shopware calls the
  app server-to-server; the app verifies the `shopware-shop-signature`
  header and answers with `openModal` and an iframe URL for that
  product.
- Iframe requests: the first request is verified via the signed query
  parameters. The app then issues a short-lived session token (HMAC
  with the app secret, 30 min TTL) that carries shop id and product
  id. The token is passed in the URL and in an HTMX header for all
  following requests. No cookies: third-party cookies inside an
  iframe on http://localhost are not reliable.
- A session token is valid only for the product it was issued for.
  Approve writes only to that product.
- Framing: responses for the iframe set
  `Content-Security-Policy: frame-ancestors <registered shop URL>`.
- Two base URLs: APP_URL_INTERNAL for Shopware → app calls inside the
  Docker network (e.g. http://app:8000) and APP_URL_PUBLIC for the
  browser (e.g. http://localhost:8000). The manifest uses the internal
  URL for registration and the action button, the public URL for the
  iframe.

## 6. Quality & evals

### 6.1 Setup
- Gold sets per category in `evals/<category>/gold/*.json`
  - `coffee_machine`: 9 real manufacturer datasheets; a 10th is
    optional
  - `monitor` (stretch): 5 datasheets
- Arms: each model + prompt combination is one arm. The runner
  finishes run 1 for every arm and document before run 2, and run 2
  before run 3. Within a run it follows the list below.
  - `sonnet` – Claude Sonnet 5.5, zero-shot (baseline)
  - `haiku` – Claude Haiku 5.5, zero-shot
  - `haiku-fewshot` – Claude Haiku 5.5 with the few-shot example
  - `gemma-4-31b` – Gemma 4 31B via Melious, zero-shot
  - `deepseek-v4-flash` – DeepSeek V4 Flash via Melious, zero-shot
  - `mistral-small-4` – Mistral Small 4 via Melious, zero-shot
- The Melious arms use `reasoning_effort` low and no few-shot
  example. They are listed cheapest first, so a balance failure
  still leaves a finished pass on the cheaper models.
- Each arm runs every document 3 times (self-consistency)
- Evals do not need Shopware
- Transient API errors (429, 529, 5xx, timeouts) are retried with
  exponential backoff, up to 4 attempts. A final failure is stored
  as `api` or `model` (no tool call, or the tool input does not
  match the schema). Gate 1 counts model failures only. API
  failures are listed in the report and are run again on resume.
- A Melious `billing_error` other than `billing_hold_creation_failed`
  is `quota`. That cell is not stored, and no later Melious cell is
  called. Claude cells in the same run still execute. The report is
  written, incomplete arms are marked, and the process exits 1.
  `billing_hold_creation_failed` is retried once. A 400 whose code
  is `context_length_exceeded`, or whose message says the context
  is too long, is a `model` error for that cell only. Other 400,
  401, 403, and 404 responses abort before the report. A
  `Retry-After` above 60 seconds is not slept; that call ends as
  `api`. 60 seconds is still slept.

### 6.2 Gold labelling
- Gold templates are pre-filled with baseline output – this is NOT
  ground truth. Every field is checked against the PDF, corrected,
  then marked `reviewed: true`.
- Fields that cannot be determined go into `uncertain_fields` and
  are excluded from scoring.
- Labelling conventions are written down in
  `evals/<category>/CONVENTIONS.md` before labelling starts
  (e.g. rated vs. max power, dimensions with or without handles).
- Templates where arms disagree are reviewed last and most carefully.
- The few-shot example document is excluded from the gold set.
- Known limitation: the few-shot example is a De'Longhi ESAM 3000.B,
  and gold document `delonghi_ecam29x` is also De'Longhi. The
  `haiku-fewshot` arm sees "De'Longhi" in its example. The impact is
  small because the brand is also printed in the ECAM manual. The
  example is not replaced.
- Draft labels were produced by Claude Opus 5.5 (effort: high) from
  the PDF. A human checks every field against the PDF before
  `reviewed` becomes true. `labelled_by` is
  `Claude Opus 5.5 (high), draft` while `reviewed` is false, and
  `Claude Opus 5.5 (high), human-reviewed` once `reviewed` is true.

### 6.3 Gates (each arm vs. baseline)
- Gate 1 – Schema: parse rate of valid structured output. Only
  `model` failures count. `api` failures are excluded and listed.
- Gate 2 – Quality: field accuracy vs. gold
  - exact match for strings/bools (normalized)
  - numeric match within ±2 % tolerance
  - null correctness (field truly absent → must be null)
  - unsupported evidence rate: a non-null value on any field except
    `description` whose evidence is empty or not supported. Uncertain
    fields are included. The rate is that count divided by every
    non-description field on successful runs.
  - hallucination rate: an unsupported value that is not confirmed.
    A scored field is confirmed when it matches gold. An uncertain
    field is confirmed when the value occurs in the source: a string
    after evidence normalisation, a number within ±2 %, or the word
    `true` or `false`. API and model failures are excluded from both
    rates. The report lists hallucinations, then every unsupported value.
- Gate 3 – Cost: cost per document at p50 AND p95 vs. baseline,
  in USD. Thinking tokens are billed as output tokens
  (`output_tokens` already includes them; `thinking_tokens` is
  recorded and is not added a second time). Prices are not in
  code and are not fetched. `evals/pricing.yaml` is maintained by
  hand. The Anthropic block lists `source_url`, `retrieved`,
  `currency: USD`, and per model a list of tiers. The `melious`
  block has its own source, date, and `currency: EUR`. `fx.eur_usd`
  is USD per EUR. A EUR tier cost is multiplied by that rate to
  produce `cost_usd`. Cached prompt tokens are not discounted.
  Each tier has `max_input_tokens` (null means no upper limit) and
  input and output rates per 1M tokens in the model's currency.
  The first tier whose `max_input_tokens` is greater than or equal
  to the request's input tokens applies; the whole request pays
  that tier. Each run copies the current file to
  `evals/results/<run-id>/pricing.yaml` and does not modify the
  original. `--extend` does not copy the source run's snapshot.
  The run fails if an arm's model is missing, or if a model is
  priced in EUR and `fx` is missing.
- Gate 4 – Stability: self-consistency across the 3 runs

### 6.4 Review & report
- Every disagreement with gold is classified in a review file as
  `correct`, `regression`, or `tie` (different but factually right)
- A live run writes `evals/report.md`, `evals/report/pareto.png`,
  `evals/report/runs.png`, and `evals/<category>/review.csv`.
  The report contains: gate results per arm, including hallucination
  rate and unsupported evidence rate, a per-field accuracy table
  (rows are fields, columns are arms), a list of hallucinated values,
  a list of every unsupported value, a Pareto table (quality vs.
  cost, latency p50/p95), and the price source per arm (tier rates,
  retrieved date, source URL, currency).
- `--rescore <run-id>` rebuilds the report, both plots, and the
  review file from `evals/results/<run-id>/` without calling a model.
  It fails when that directory has no results, when the matrix is
  incomplete, or when it is combined with `--dry-run`.
  - `pareto.png`: one row per arm, cheapest cost p50 at the top.
    x = cost per document in USD on a log scale. A dot marks p50
    and a line runs to p95, in that arm's colour. Claude dots are
    circles and Melious dots are squares. Field accuracy is printed
    to the right of the row, and "Pareto" marks an arm on the front
    of the complete arms. Arm colours follow the same order as
    `runs.png`. There is no per-arm legend.
  - `runs.png`: latency per document call, one row per arm. x =
    latency in seconds on a log scale. Successful calls are dots
    and failed calls are x markers, in the same colours as
    `pareto.png`.
- matplotlib draws the plots and seaborn sets the whitegrid style.
  Both are an `evals` dependency group, not a runtime dependency
  of the review app
- A dry run (`--dry-run`) writes the report, both plots, and the
  review file only under `evals/results/<run-id>/`. It does not
  write `evals/report.md`, `evals/report/`, or the category
  review file.
- `--include-unreviewed` scores drafts and marks the report
  preliminary
- An arm with fewer completed cells than scored documents times
  `--runs` is labelled `incomplete (have/expected)`. A cell is
  complete when the row is `ok` or `error_kind` is `model`.
  Metrics use the cells the arm has. An incomplete arm cannot
  win, and the report says so under the gate table. Pareto points
  are still drawn. The Pareto front and the "on front" column use
  complete arms only. Claude points use a circle and Melious
  points use a square.
- When Melious arms are present, the report has an "Open-weight
  models via Melious" section and a "Billed vs computed" section.
  Billed EUR is the amount on the response. Computed EUR is the
  tier price for the same calls, before the FX conversion. Cost
  columns stay in USD. The price-source lines show each model's
  own currency, and the ECB rate for EUR models.
- `--extend <run-id>` starts a new run, copies only that run's
  `results.jsonl` when the new file is absent, and calls the
  missing cells. Combining it with `--rescore`, or reusing the
  source id, is an error. A second invocation of the new id
  resumes. If any arm is short of cells, the process prints the
  missing counts and exits 1. The report is still written.
- No winner is named until every coffee_machine gold file is
  marked reviewed: true, and a dry run never names one. An
  incomplete arm cannot win. The winner is then the complete arm
  with the highest field accuracy; cost p50 breaks a tie.

## 7. Testing
- Unit tests: schema loading and validation, dynamic model building,
  unit conversion, normalization, evidence check, mapping
- Invalid schema files must fail with a clear error message
- Shopware client tested against mocked HTTP (respx)
- One end-to-end test with a fixture PDF and mocked LLM response
- Shopware App: signature verification (valid, invalid, wrong shop),
  registration proof, confirmation stores credentials, action button
  returns openModal, iframe request without valid signature or token
  returns 401, expired session token returns 401, a token issued for
  one product cannot approve another product
- `pytest` must pass before each milestone is considered done

## 8. Milestones (each ends with a verifiable result)
Day 1
- M1: Shopware via Docker running, integration created, client can
  read and patch one product and create a custom field set from a
  schema (test script proves it)
- M2: Schema loader + dynamic model; PDF → text → LLM extraction
  returns a valid object for 3 sample coffee machine PDFs

Day 2
- M3: Evidence check + unit conversion with unit tests
- M4: Review UI: select category, show fields, edit/accept/reject,
  approve writes to Shopware

Day 3
- M4.1: Review app runs as Docker service next to Shopware (required:
  Shopware must reach the app server). Verify: `docker compose up -d`,
  app answers on http://localhost:8000, Shopware container reaches
  http://app:8000.
- M4.2: Shopware App: manifest, registration, signature checks, action
  button, review UI in the admin modal, approve writes with the
  registered credentials. Verify: install the app in the dockware
  container, open product SWDEMO10001 in the admin, click
  "Datenblatt prüfen", upload a PDF, approve, values visible in the
  "Kaffeemaschine" tab.

Day 4
- M5: Eval runner for the three Claude arms (Sonnet 5.5 zero-shot,
  Haiku 5.5 zero-shot, Haiku 5.5 few-shot), scoring, gates, review
  file, and report. Gold drafts stay reviewed: false until a human
  checks them. Verify: a dry run with --include-unreviewed writes
  the report and both plots under evals/results/<run-id>/ and
  names no winner.
- M5.1 (not part of M5): three open-weight arms through Melious
  (Gemma 4 31B, DeepSeek V4 Flash, and Mistral Small 4), hosted in
  the EU, via one OpenAI-compatible client. A live extend reuses
  the v3 Claude rows and calls only the Melious cells.

Day 5
- M5 finished: human review sets reviewed: true, review file
  classifications filled, live report with all four gates
- M6: README with setup, demo GIF, eval results, and
  "Where the agent was wrong" section
- M6.1: the review app follows the Shopware admin look. Meteor
  design tokens (light and dark via prefers-color-scheme), vendored
  Inter font, separate Review (accept/reject) and Edit columns, the
  rounding flag inside the Status cell, and a table that fits the
  admin modal (898x658) without horizontal scrolling. The app uses
  Claude Haiku 5.5 by default (see Decisions). Verify: open the
  modal in the admin, run one datasheet, and check light and dark.
- Stretch, if time allows (not done): `monitor` schema + 5-document
  gold set, run with the best arm from M5, results added to the
  report

## 9. Working rules for the coding agent
- Implement one milestone at a time; do not start the next one
  unprompted
- Before writing code: list the plan and all files to create or
  change, then wait for approval
- Never hardcode category-specific fields in code – everything
  category-specific comes from `schemas/`
- Application code writes to Shopware only from the approve endpoint.
  Sole exception: the M1 verification script may patch the single
  demo product set in SHOPWARE_DEMO_PRODUCT_NUMBER.
- No new dependencies without listing them in the plan first
- All code comments and docstrings in English
- Secrets (API keys, Shopware credentials, app secret) only via
  `.env`, never committed; provide `.env.example`
- Commits follow Conventional Commits:
  `<type>(<scope>): <summary>`, types feat, fix, test, docs,
  refactor, chore, eval; propose the message, never commit without
  approval
- Commit a fix as soon as it is done, before continuing other work,
  so fixes and features never end up in the same commit.
- After each milestone: list changed files and how to verify

## 10. Decisions
- Category-agnostic design via YAML schemas; only one category is
  fully evaluated within the timebox, a second one is a stretch goal
  to prove generalization.
- Datasheets: real, publicly available manufacturer PDFs. Messy
  layouts are intended – they make the evals meaningful. Only PDFs
  are stored in the repo whose license allows it; otherwise store
  download links in `evals/<category>/sources.md`.
- Attributes are stored as custom fields, not properties: faster to
  implement and sufficient for the prototype. Properties (filterable
  in the storefront) are a documented follow-up, not part of scope.
- LLM providers: Anthropic for M2–M5 and for the review app.
  The review app uses Claude Haiku 5.5 by default: in the
  coffee_machine evals it matched Sonnet 5.5 on field accuracy
  with no hallucinations at about 1/18 of the cost. The optional
  EXTRACTION_MODEL variable overrides the model. Evals and the
  verify scripts keep their own model settings.
  M5.1 adds three open-weight models through Melious, an
  EU-hosted OpenAI-compatible gateway: Gemma 4 31B, DeepSeek V4
  Flash, and Mistral Small 4. They are eval-only and are not part
  of M5.
- Evaluation method: arms vs. baseline with four gates, gold labels
  from reviewed templates, review classification
  correct / regression / tie.
- Eval prices live in evals/pricing.yaml, maintained by hand.
  Anthropic models are USD. Melious models are EUR and are
  converted with fx.eur_usd (USD per EUR). The runner copies the
  current file into the run directory. It does not fetch prices
  and does not hardcode them. `--extend` does not reuse the source
  run's price snapshot.
- Common fields: the schema loader appends manufacturer,
  model_name and description to every category schema; category
  YAML files contain only category-specific fields.
- Mapping of common fields: description → product.description in
  the system default language; manufacturer and model_name →
  custom_<category>_manufacturer / custom_<category>_model_name.
  Native Shopware manufacturer and product name stay untouched.
- Approve writes only fields marked accept. Rejected and untouched
  fields are omitted, so existing values are never cleared. A
  manual edit counts as accept with the edited value.
- description is exempt from the evidence check, labeled as
  generated in the UI, and still requires explicit accept.
- Evidence match: before comparison, both quote and source text
  are normalized (Unicode NFKC, line-end hyphenation removed, all
  whitespace variants collapsed, case-insensitive). A quote is
  supported if it is a contiguous substring of the normalized
  source text; otherwise the field is unsupported and can only be
  accepted after a manual edit.
- Unit coercion: convert to the schema unit, then round half up
  for int. If rounding changes the value by more than 2 %, flag
  the field in the UI. rounding_flag is separate from field status.
- Field status is exactly one of supported, unsupported,
  inconsistent, unverified, generated, or missing. A null value
  is missing, including a null description. description with a
  value is generated and is exempt from the evidence check.
  Otherwise the normalized quote must be a contiguous substring
  of the normalized source, or the field is unsupported. A
  supported numeric quote is parsed next. A number with exactly
  one separator and exactly three digits after it yields both
  readings, so "1,450" and "1.450" are each 1.45 and 1450. A
  unit after the last number of a chain joined by "x" or "×"
  applies to every number in that chain. Each reading is
  converted to the schema unit. A number with no unit is read
  as the schema unit. A number whose unit is outside that
  dimension is ignored, so "230 V, 1450 W" on a watt field uses
  1450 W. Any converted reading within ±2 % of the extracted
  value makes the field supported. If readings exist and none
  match, the field is inconsistent. If no number in the schema
  dimension can be parsed, the status is unverified, not an
  error. A run of dots before a number is a leader, not part of
  the number. A unit in parentheses directly before a colon
  applies to the bare numbers after that colon, until the next
  label of the same form. A number that already has a unit keeps
  that unit.
- Known limitation: a value matching any number in the quote
  counts as supported, so swapped dimensions are not detected
  here. Gold labels in M5 catch that.
- Product picker (local development mode only): Admin API search
  by product number or name; the user selects one existing
  product. In the Shopware App flow the product comes from the
  action button.
- Shopware image: pinned image tag that publishes linux/arm64,
  verified with `docker manifest inspect` before use, with demo
  data. Shopware runs on host port 8080 (FastAPI uses 8000).
- Credentials: the review flow inside Shopware uses the API key and
  secret from the app registration. The manually created integration
  (steps in the README) remains only for scripts/m1_verify.py and the
  local development mode.
- The M1 script lists existing products; the user sets one
  product number in SHOPWARE_DEMO_PRODUCT_NUMBER. That variable
  is optional.
- .env variables: ANTHROPIC_API_KEY, MELIOUS_API_KEY,
  MELIOUS_BASE_URL, SHOPWARE_URL, SHOPWARE_ACCESS_KEY_ID,
  SHOPWARE_SECRET_ACCESS_KEY, SHOPWARE_DEMO_PRODUCT_NUMBER,
  APP_NAME, APP_SECRET, APP_URL_INTERNAL, APP_URL_PUBLIC.
  MELIOUS_BASE_URL is optional and defaults to
  https://api.melious.ai/v1. The eval runner reads the Melious
  variables. The review app does not. The demo product number is
  optional and is read only by scripts/m1_verify.py.
  Application code must never read it.
- PDF text extraction: pdfplumber. Compared with PyMuPDF on the
  three M2 samples (Siemens EQ500 TP553G07, Philips EP2230/10,
  Yunio X90). Both kept rated power, water-tank capacity, and
  grinder (pages 2/3/4; characters 4441 vs 4454, 5250 vs 5348,
  1534 vs 1559). pdfplumber stays. PyMuPDF is AGPL and is not
  a dependency.
- No winner is named until every coffee_machine gold file is
  marked reviewed: true; the stretch goal waits on that. An
  incomplete arm cannot win. The winner is the complete arm with
  the highest field accuracy; cost p50 breaks a tie. A dry run
  does not name a winner.
- Shopware integration via App System, not a plugin: no PHP code in
  the shop, the FastAPI service stays the backend, and the approach
  also works with Shopware Cloud. A plugin would be the alternative
  for on-premise-only shops.
- The review app runs in Docker so Shopware can reach it by service
  name. Evals (M5) run on the host with uv, outside Docker.
- Shop URL from app registration: Shopware sends the browser URL
  (for example http://localhost:8080). The app stores it and uses it
  only to identify the shop and as Content-Security-Policy
  frame-ancestors. It is not the Admin API host. Calls from the app
  container go to SHOPWARE_URL (http://shopware in Compose).
- Dockware's PHP-FPM does not read the container APP_URL, so the
  shopware service sets SHOP_DOMAIN=localhost:8080. That origin is
  sent at registration and used for frame-ancestors. Admin API calls
  still go to SHOPWARE_URL.