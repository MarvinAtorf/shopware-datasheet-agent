# shopware-datasheet-agent

Clickable prototype that turns supplier datasheet PDFs into reviewed product
data in a local Shopware 6 shop. Milestone M1 is the Shopware container and
Admin API client.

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

Default dockware login:

- User: `admin`
- Password: `shopware`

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
