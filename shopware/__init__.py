"""Shopware Admin API client and schema-to-custom-field mapping."""

from shopware.client import ShopwareClient, ShopwareError
from shopware.mapping import SchemaError, build_custom_field_set, load_category_schema

__all__ = [
    "SchemaError",
    "ShopwareClient",
    "ShopwareError",
    "build_custom_field_set",
    "load_category_schema",
]
