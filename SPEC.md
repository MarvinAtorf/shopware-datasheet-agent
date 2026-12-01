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

### 4.4 Categories in scope
- `coffee_machine` – primary category, full gold set
- `monitor` – stretch goal, proves the schema approach generalizes

## 5. Architecture
- Python 3.12, dependencies managed with uv
- FastAPI, Pydantic v2 (dynamic models via `create_model`), PyYAML
- UI: server-rendered Jinja2 templates + HTMX (no SPA)
- Storage: SQLite (runs, field decisions, cost log, registered shops)
- PDF text: pdfplumber
- LLM: provider-agnostic client interface with two implementations:
  - Anthropic API with structured output (tool use) – default,
    used in M2–M4
  - Ollama (local, OpenAI-compatible endpoint) with
    `qwen3:8b` – added in M5 for the model comparison; thinking
    mode disabled for extraction; structured output via tool calling,
    fallback to JSON mode with Pydantic validation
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
  client, Ollama client, evidence check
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
  - `coffee_machine`: 10 real manufacturer datasheets
  - `monitor` (stretch): 5 datasheets
- Arms: each model + prompt combination is one arm
  - `sonnet` – Claude Sonnet, zero-shot (baseline)
  - `haiku` – Claude Haiku, zero-shot
  - `haiku-fewshot` – Claude Haiku with one worked example in the
    prompt
  - `qwen3-8b-local` – qwen3:8b via Ollama on the local machine,
    zero-shot, thinking disabled (data never leaves the machine)
- Each arm runs every document 3 times (self-consistency)
- Evals do not need Shopware; stop the Shopware container during
  local model runs to free memory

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

### 6.3 Gates (each arm vs. baseline)
- Gate 1 – Schema: parse rate of valid structured output
- Gate 2 – Quality: field accuracy vs. gold
  - exact match for strings/bools (normalized)
  - numeric match within ±2 % tolerance
  - null correctness (field truly absent → must be null)
  - hallucination rate: values whose evidence is not in the source
- Gate 3 – Cost: cost per document at p50 AND p95 vs. baseline.
  The local arm has no API cost; report it as 0 € marginal cost
  and state clearly that hardware and energy are not included.
- Gate 4 – Stability: self-consistency across the 3 runs

### 6.4 Review & report
- Every disagreement with gold is classified in a review file as
  `correct`, `regression`, or `tie` (different but factually right)
- `evals/report.md` contains: gate results per arm, Pareto table
  (quality vs. cost, latency p50/p95), price source per arm,
  hardware used for the local arm (MacBook Air M4, 16 GB)
- No winner is declared before gold labels are complete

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
- M5: Ollama client, eval runner, gold templates, CONVENTIONS.md,
  start labelling; local arm runs overnight

Day 5
- M5 finished: labelling complete, review file, report with all four
  gates
- M6: README with setup, demo GIF, eval results, and
  "Where the agent was wrong" section
- Stretch, if time allows: `monitor` schema + 5-document gold set,
  run with the best arm from M5, results added to the report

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
- LLM providers: Anthropic as default for development; a local
  model via Ollama is added only for the comparison, to evaluate an
  on-premise option for clients whose data must not leave their
  infrastructure. Hosted EU providers are a documented follow-up,
  not part of scope.
- Evaluation method: arms vs. baseline with four gates, gold labels
  from reviewed templates, review classification
  correct / regression / tie.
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
- .env variables: ANTHROPIC_API_KEY, SHOPWARE_URL,
  SHOPWARE_ACCESS_KEY_ID, SHOPWARE_SECRET_ACCESS_KEY,
  SHOPWARE_DEMO_PRODUCT_NUMBER, APP_NAME, APP_SECRET,
  APP_URL_INTERNAL, APP_URL_PUBLIC. The demo product number is
  optional and is read only by scripts/m1_verify.py.
  Application code must never read it.
- PDF text extraction: pdfplumber. Compared with PyMuPDF on the
  three M2 samples (Siemens EQ500 TP553G07, Philips EP2230/10,
  Yunio X90). Both kept rated power, water-tank capacity, and
  grinder (pages 2/3/4; characters 4441 vs 4454, 5250 vs 5348,
  1534 vs 1559). pdfplumber stays. PyMuPDF is AGPL and is not
  a dependency.
- No winner is named until every coffee_machine gold file is
  marked reviewed: true; the stretch goal waits on that.
- Shopware integration via App System, not a plugin: no PHP code in
  the shop, the FastAPI service stays the backend, and the approach
  also works with Shopware Cloud. A plugin would be the alternative
  for on-premise-only shops.
- The review app runs in Docker so Shopware can reach it by service
  name. Evals (M5) and Ollama run on the host with uv, outside
  Docker.
- Shop URL from app registration: Shopware sends the browser URL
  (for example http://localhost:8080). The app stores it and uses it
  only to identify the shop and as Content-Security-Policy
  frame-ancestors. It is not the Admin API host. Calls from the app
  container go to SHOPWARE_URL (http://shopware in Compose).
- Dockware's PHP-FPM does not read the container APP_URL, so the
  shopware service sets SHOP_DOMAIN=localhost:8080. That origin is
  sent at registration and used for frame-ancestors. Admin API calls
  still go to SHOPWARE_URL.