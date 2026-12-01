"""Prove the Shopware client can list, read, patch, and create a custom field set.

This script is the only Shopware write allowed before the approve endpoint exists.
It patches the single demo product named by SHOPWARE_DEMO_PRODUCT_NUMBER.
"""

import os
import sys
from pathlib import Path

from shopware.client import ShopwareClient, ShopwareError
from shopware.mapping import (
    build_custom_field_set,
    load_category_schema,
    mapped_fields,
    verification_sentinel,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = REPO_ROOT / "schemas" / "coffee_machine.yaml"
REQUIRED_ENV = (
    "SHOPWARE_URL",
    "SHOPWARE_ACCESS_KEY_ID",
    "SHOPWARE_SECRET_ACCESS_KEY",
)


def main() -> int:
    _load_env(REPO_ROOT / ".env")
    missing = [name for name in REQUIRED_ENV if not os.environ.get(name)]
    if missing:
        print("Missing environment variables: " + ", ".join(missing), file=sys.stderr)
        return 1

    try:
        with ShopwareClient(
            os.environ["SHOPWARE_URL"],
            os.environ["SHOPWARE_ACCESS_KEY_ID"],
            os.environ["SHOPWARE_SECRET_ACCESS_KEY"],
        ) as client:
            product_number = os.environ.get("SHOPWARE_DEMO_PRODUCT_NUMBER", "").strip()
            if not product_number:
                _print_products(client.list_products())
                return 0
            _verify_product(client, product_number)
    except (OSError, ShopwareError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


def _verify_product(client: ShopwareClient, product_number: str) -> None:
    schema = load_category_schema(SCHEMA_PATH)
    field_set = build_custom_field_set(schema)
    fields = mapped_fields(schema)
    target = fields[0]
    sentinel = verification_sentinel(target["schema_type"])

    before = client.read_product_by_number(product_number)
    outcome = client.ensure_custom_field_set(field_set)
    client.patch_custom_fields(before["id"], {target["technical_name"]: sentinel})
    after = client.read_product_by_number(product_number)

    print(
        f"Product {before.get('productNumber')} "
        f"({before.get('name') or 'unnamed'}, id {before['id']})"
    )
    print(f"custom field set {field_set['name']}: {outcome.outcome}")
    for mismatch in outcome.mismatches:
        print(
            f"type mismatch {mismatch.name}: "
            f"Shopware type {mismatch.shopware_type}, schema type {mismatch.schema_type}"
        )
    print(f"patched {target['technical_name']}")
    print(f"before: {_custom_value(before, target['technical_name'])}")
    print(f"after: {_custom_value(after, target['technical_name'])}")


def _print_products(products: list[dict]) -> None:
    if not products:
        print("No products found. Stop. This script does not create products.")
        return
    print("Products:")
    for product in products:
        number = product.get("productNumber") or ""
        name = product.get("name") or ""
        print(f"{number}  {name}".rstrip())
    print("Set SHOPWARE_DEMO_PRODUCT_NUMBER and run this script again.")


def _custom_value(product: dict, technical_name: str) -> object:
    custom_fields = product.get("customFields") or {}
    return custom_fields.get(technical_name)


def _load_env(path: Path) -> None:
    """Fill missing process environment keys from a local .env file."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        if key and key not in os.environ:
            os.environ[key] = value.strip().strip('"').strip("'")


if __name__ == "__main__":
    raise SystemExit(main())
