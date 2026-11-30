# SPEC – shopware-datasheet-agent

## 1. Goal
A clickable prototype that turns supplier datasheets (PDF) into reviewed
product data in a Shopware 6 shop. An LLM extracts structured attributes
based on a configurable category schema, a human reviews and approves
them, and only approved data is written to Shopware via the Admin API.

The system is category-agnostic: adding a product category means adding
one schema file, not writing code.

Timebox: 4 working days – clickable prototype (M1–M4) in 2 days,
evaluation and documentation (M5–M6) in 2 days.

## 2. Non-goals
- No authentication / multi-user support
- No product creation – only updating existing products
- No image extraction from PDFs
- No automatic category detection – the user selects the category
- No production deployment

## 3. User flow
1. User selects an existing Shopware product and a category schema,
   then uploads a datasheet PDF.
2. System extracts text and runs LLM extraction against the schema.
3. Review page shows each field with: proposed value, current Shopware
   value, and the source quote from the PDF (evidence).
4. User edits, accepts, or rejects each field.
5. User clicks "Approve" → system writes accepted fields to Shopware.
6. Every run is logged (model, category, tokens, cost, duration,
   decisions).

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
- Storage: SQLite (runs, field decisions, cost log)
- PDF text: pdfplumber
- LLM: provider-agnostic client interface with two implementations:
  - Anthropic API with structured output (tool use) – default,
    used in M2–M4
  - Ollama (local, OpenAI-compatible endpoint) with
    `qwen3:8b` – added in M5 for the model comparison; thinking
    mode disabled for extraction; structured output via tool calling,
    fallback to JSON mode with Pydantic validation
- Shopware 6: local instance via Docker, must run natively on arm64
  (Apple Silicon); Admin API with integration credentials
  (OAuth client_credentials)
- Mapping: schema fields → product custom fields (one custom field
  set per category, `custom_<category>_<field>`), description →
  product description

Modules:
- `schemas/` – category YAML files
- `core/` – schema loader, dynamic model builder, unit conversion
- `ingest/` – PDF to text
- `extraction/` – prompt builder, LLM client interface, Anthropic
  client, Ollama client, evidence check
- `shopware/` – API client (auth, read product, patch product,
  create custom field set from schema if missing)
- `review/` – FastAPI routes + templates
- `evals/` – gold sets, runner, review file, report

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
- M5: Ollama client, eval runner, gold templates, CONVENTIONS.md,
  start labelling; local arm runs overnight

Day 4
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
- Secrets (API keys, Shopware credentials) only via `.env`, never
  committed; provide `.env.example`
- Commits follow Conventional Commits:
  `<type>(<scope>): <summary>`, types feat, fix, test, docs,
  refactor, chore, eval; propose the message, never commit without
  approval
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
- Product picker: Admin API search by product number or name;
  the user selects one existing product.
- Shopware image: pinned image tag that publishes linux/arm64,
  verified with `docker manifest inspect` before use, with demo
  data. Shopware runs on host port 8080 (FastAPI uses 8000).
- The integration is created manually in the Shopware admin;
  the steps are documented in the README.
- The M1 script lists existing products; the user sets one
  product number in SHOPWARE_DEMO_PRODUCT_NUMBER. That variable
  is optional.
- .env variables: ANTHROPIC_API_KEY, SHOPWARE_URL,
  SHOPWARE_ACCESS_KEY_ID, SHOPWARE_SECRET_ACCESS_KEY,
  SHOPWARE_DEMO_PRODUCT_NUMBER. The demo product number is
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
