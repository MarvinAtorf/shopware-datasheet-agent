"""Build a Shopware custom field set from a category schema file.

Category YAML files supply only category-specific fields. The schema loader
appends manufacturer, model_name, and description. description is written to
product.description later and is intentionally not a custom field.
"""

from typing import Any

from core.schema import SchemaError, load_category_schema

__all__ = [
    "SchemaError",
    "build_custom_field_set",
    "load_category_schema",
    "mapped_fields",
    "verification_sentinel",
]

SCHEMA_TYPES = {
    "str": "text",
    "int": "int",
    "float": "float",
    "bool": "bool",
}

_UI_TYPES = {
    "str": "text",
    "int": "number",
    "float": "number",
    "bool": "checkbox",
}


def build_custom_field_set(schema: dict[str, Any]) -> dict[str, Any]:
    """Return the Admin API payload for one custom field set."""
    category = schema["category"]
    fields = _custom_fields(schema)
    return {
        "name": f"custom_{category}",
        "config": {
            "label": {
                "en-GB": schema["label"],
                "de-DE": schema["label"],
            }
        },
        "relations": [{"entityName": "product"}],
        "customFields": [
            _field_payload(category, field, position)
            for position, field in enumerate(fields, start=1)
        ],
    }


def mapped_fields(schema: dict[str, Any]) -> list[dict[str, str]]:
    """Return custom fields in write order, excluding description."""
    category = schema["category"]
    return [
        {
            "name": field["name"],
            "schema_type": field["type"],
            "technical_name": f"custom_{category}_{field['name']}",
        }
        for field in _custom_fields(schema)
    ]


def verification_sentinel(schema_type: str) -> str | int | bool:
    """Typed value the M1 script writes to prove a product patch."""
    if schema_type == "str":
        return "m1-verify"
    if schema_type in {"int", "float"}:
        return 1
    if schema_type == "bool":
        return True
    raise SchemaError(
        f"Unknown type {schema_type!r}. Supported types: {', '.join(sorted(SCHEMA_TYPES))}."
    )


def _custom_fields(schema: dict[str, Any]) -> list[dict[str, Any]]:
    return [field for field in schema["fields"] if field["name"] != "description"]


def _field_payload(category: str, field: dict[str, Any], position: int) -> dict[str, Any]:
    schema_type = field["type"]
    label = field.get("description") or field["name"]
    return {
        "name": f"custom_{category}_{field['name']}",
        "type": SCHEMA_TYPES[schema_type],
        "config": {
            "label": {"en-GB": label, "de-DE": label},
            "customFieldType": _UI_TYPES[schema_type],
            "customFieldPosition": position,
        },
    }
