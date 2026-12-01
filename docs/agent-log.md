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
