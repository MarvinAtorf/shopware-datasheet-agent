# Agent log

One section per milestone. This is the coding-agent log, not the
extraction-model review.

## M2

Times are Europe/Berlin on 2026-11-30.

- 18:57 — M2 requested (plan first, then wait).
- 19:03 — plan approved, implementation started.
- 19:12:20 — commit `9c47533`.
- 19:18 — `scripts/m2_verify.py` exited 0 for the three sample PDFs.
  The run itself took 15 seconds. Two earlier runs the same evening
  returned HTTP 401 because the API key was invalid.

From the request to a successful extraction: about 21 minutes.
From approval to the commit: 9 minutes. The live check passed
about 6 minutes after the commit.

The BSH sheet `TP553G07` was filed and described as a Bosch EQ500.
The filename was `bosch_eq500_tp553g07.pdf`. The same Bosch label was
in `evals/coffee_machine/sources.md` and in the PDF decision in
`SPEC.md`. The PDF text contains "Siemens" and does not contain
"Bosch". The extraction returned manufacturer Siemens, with a quote
from the sheet. Cursor kept calling the file a Bosch datasheet in the
result summary after that output was already visible.

The EQ500 name and the BSH host were treated as proof of the Bosch
brand. The sheet itself was not checked. The review renamed the sample
reference to `siemens_eq500_tp553g07.pdf`.

Forced tool choice was added after a review suggestion, although Cursor
had warned that Sonnet 5.5 rejects it. The mocked tests passed. A manual
code check found the forced choice. It was reverted to auto.

The first live test run was skipped, not passed, because pytest does not
read `.env`. The run that called the API used `uv run --env-file .env`.

## M3

Times are Europe/Berlin on 2026-11-30.

- 19:59 — M3 plan approved with five changes: both readings for a
  three-digit separator, dimension chains, `scripts/m3_verify.py`,
  the demo product number stays out of application code, and swapped
  dimensions are a known limitation.
- 20:08 — implementation started.
- 20:10 — `uv run pytest`: 70 passed, 1 live test deselected.

Verify with `uv run pytest`. The live check is
`uv run python scripts/m3_verify.py`. It reads `ANTHROPIC_API_KEY`
from `.env` and prints `status` and `rounding_flag` for each field.
It does not read `SHOPWARE_DEMO_PRODUCT_NUMBER`.

## M4

Times are Europe/Berlin on 2026-12-01.

- 11:59 — M4 approved with five changes: float edits accept a decimal
  comma or point, units sit next to values, approve runs once,
  a Shopware error can be retried, and the review page shows usage.
- 12:13 — `uv run pytest`: 98 passed, 1 live test deselected.

Verify with `uv run pytest`. The app is

```bash
uv run --env-file .env uvicorn review.asgi:app --host 127.0.0.1 --port 8000
```

It does not read `SHOPWARE_DEMO_PRODUCT_NUMBER`. A product search
against the local shop returned the demo catalogue. Approve was not
sent to that shop; the write path is covered by the TestClient tests.

- 12:57 — manual end-to-end approve of the Philips sheet onto
  SWDEMO10001. The custom field set already existed. It had been
  created from the schema before pump pressure and the measurements
  were added. Those values were written onto the product and did not
  appear in the admin, because the approve only created a set when
  its name was missing. The bug was found in that manual test, not
  by the test suite. The suite only covered "set missing" and "set
  complete", not "set created by an older schema".

## M4.1

Times are Europe/Berlin on 2026-12-01.

- 13:29 — plan approved with two changes: copy the whole build
  context after the dependency layer, and take the container uid
  from `APP_UID` (default 1000).
- 13:31 — `uv run pytest`: 102 passed, 1 live test deselected.
  `docker compose up -d --build` started the app as uid 1000.
  http://localhost:8000 returned the review page. Product search
  for `SWDEMO` returned Shopware products, including SWDEMO10001.
  From the Shopware container, `http://app:8000` returned the same
  page. `APP_NAME`, `APP_SECRET`, `APP_URL_INTERNAL`, and
  `APP_URL_PUBLIC` were unset, and the app was already running.

The image installs runtime dependencies only. `SHOPWARE_URL` inside
the app container is `http://shopware`. `.env` on the host is still
`http://localhost:8080`.

## M4.2

Times are Europe/Berlin on 2026-12-01. The milestone took 20 minutes,
from 13:50 to 14:10.

Built the DatasheetAgent Shopware app: a manifest template rendered on
the host, registration and confirmation with signature checks, a signed
product action button, an app-signed product ticket for the iframe, and
a cookie-free session token bound to one product. The review UI opens
inside the admin for that product and approves with the credentials from
registration. The app container stays non-root.

- 13:50 — implementation started from the approved plan.
- 14:05 — `uv run pytest`: 114 passed, 1 live test deselected.
  The suite does not run Dockware.
- 14:10 — manual install. Registration and confirmation succeeded.
  **Datenblatt prüfen** on SWDEMO10001 opened the review iframe.
  Uploading a datasheet, accepting the fields, and approving wrote the
  values. Shopware returned 204. The Kaffeemaschine tab shows them,
  including Siemens, TP553G07, and 1500 W.

`APP_URL` on the shopware service had no effect on Dockware. PHP-FPM
does not read that variable, so the admin still used `http://localhost`
from the image `.env`. The test suite did not catch it. The manual
install did: Shopware asked to change the shop identifier. `SHOP_DOMAIN`
is `localhost:8080` so Dockware writes the browser origin into the shop
`.env` on startup. The app mount is writable because Dockware chowns
`custom/apps` while it starts. Shopware's QuerySigner signs the iframe
query after it adds its own parameters, so the iframe URL this app
returns is unsigned.

## M5

Times are Europe/Berlin on 2026-12-01. The milestone took 1 hour
52 minutes, from 14:54 to 16:46.

- 14:54 — M5 requested (plan first).
- 14:59 — plan approved.
- 15:03 — implementation started.
- 15:53 — runner, reviewed gold set, and the first live report committed.
- 16:46 — pull request merged.

v1: the errors in `manufacturer` and `model_name` were specification
gaps, not model errors. The prompt asked for the manufacturer, and
every arm returned the legal company name "JURA Elektroapparate AG".
The multi-model manuals (E8/E80/E800, A9/A900) do not name the target
variant; that variant is only in `sources.md`. Numeric fields were
correct for every arm. This was found through the classified review
file.

v2 was discarded and is only in git history. The fixed prompt used
"JURA, Siemens" as examples, and both are gold answers. Sonnet returned
"Siemens" with empty evidence for `bosch_tie20301`. The report had no
hallucination rate, and that manufacturer field is uncertain, so the
value stayed invisible. It was found by reading the raw results, not
by the report or the tests.

v3: the first hallucination rate mixed stitched quotes with invented
values. It was split into unsupported evidence and hallucinations.
Stitched fragments must lie within 300 characters. The same run was
rescored without model calls.

## M5.1

Times are Europe/Berlin on 2026-12-02.

- 11:51 — M5.1 requested (plan first).
- 12:03 — plan approved with five changes, implementation started.
- 12:15 — `uv run pytest`: 184 passed, 2 live tests deselected.
  Commits `0c34ce6` and `ebcb3bb`.

Three open-weight arms sit beside the Claude arms: `gemma-4-31b`,
`deepseek-v4-flash`, and `mistral-small-4`. Melious is called with
httpx, not the OpenAI SDK, so a billing refusal is not retried.
`reasoning_effort` is low. None of the new arms uses the few-shot
example. Prices are EUR and `cost_usd` multiplies by the ECB rate
1.0907 USD per EUR, retrieved 2026-12-02.

The runner finishes one run for every arm before the next run, and
calls the Melious arms cheapest first. A quota response is not
stored and stops later Melious cells. Claude cells in that run still
execute. The report is written, incomplete arms are labelled, and
the process exits 1. A context overflow is a model error for that
cell only. Other 400, 401, 403, and 404 responses still abort
before the report. `Retry-After` above 60 seconds is not slept.

The review app still uses the Anthropic client. `evals/results/`
stays gitignored.

The live extend finished as run `20261202T111732Z`:

```bash
uv run --group evals --env-file .env python -m evals.runner --extend 20261201T151730Z
```

It reused the 81 v3 Claude rows and called the 81 Melious cells.
The published report, both plots, and `evals/coffee_machine/review.csv`
come from that run. The review file has 25 rows, all classified
`regression`, all from the three failed calls. `results.jsonl` is
not added.

`gemma-4-31b` matches the Claude arms on field accuracy (1.000) at
about Haiku's cost: p50 0.001071 USD, against Haiku's 0.001016.
Latency is the gap. p50 is 48 s, p95 is 149 s, and the slowest call
took 325 s. Haiku wins the tie on cost.

`mistral-small-4` failed twice, on `jura_a9_a900` run 1 and
`melitta_avanza_f270-100` run 1. `description` came back as a plain
string instead of `{value, evidence}`. Melious does not enforce a
strict tool schema the way Claude does, so that cell is a model
error. Field accuracy is 0.912.

`deepseek-v4-flash` hit `max_tokens` once, on `bosch_tie20301` run 2.
That completion was 8192 reasoning tokens and no tool call.
Otherwise it is the cheapest arm (cost p50 0.000866 USD) and it is
on the Pareto front. Field accuracy is 0.972.

Unsupported evidence is 0.085 on DeepSeek and 0.072 on Mistral.
Gemma is 0.015, next to Sonnet's 0.011. Hallucinations are zero on
every arm.

Billed EUR and the computed tier price differ by at most a few
tenths of a cent. The billed-vs-computed table sums to 0.147 EUR.
The three failed calls were billed as well, so the gateway total is
0.156 EUR.

Open point: `bosch_tie20301` prints `378x247x420 mm` with no axis
order. Gold assumes height × width × depth, so width 247 and height
378, and both fields are uncertain. Sonnet read width 378 / height
247 in two of three runs. Mistral read that pair on every run, and
DeepSeek read it on run 1. Re-check the PDF before treating the
assumption as settled.
