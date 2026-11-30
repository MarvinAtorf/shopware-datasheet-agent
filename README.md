# shopware-datasheet-agent

Clickable prototype that turns supplier datasheet PDFs into reviewed product
data in a local Shopware 6 shop. Milestone M1 is the Shopware container and
Admin API client. Milestone M2 extracts structured fields from a datasheet PDF.
Milestone M3 checks each field's evidence and converts units.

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
host port 8080 so FastAPI can later use 8000.

```bash
docker compose up -d
```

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
