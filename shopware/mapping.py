"""Build a Shopware custom field set from a category schema file.

Category YAML files supply only category-specific fields. manufacturer and
model_name are appended here. description is written to product.description
later and is intentionally not a custom field.
"""

from pathlib import Path
from typing import Any

import yaml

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

_NAME_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789_")

# Common custom fields. description is excluded on purpose.
_COMMON_FIELDS = (
    {"name": "manufacturer", "type": "str", "description": "Manufacturer"},
    {"name": "model_name", "type": "str", "description": "Model name"},
)


class SchemaError(ValueError):
    """Raised when a category schema file is invalid."""


def load_category_schema(path: Path) -> dict[str, Any]:
    """Load and validate a category schema YAML file."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise SchemaError(f"Cannot read schema file {path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise SchemaError(f"Schema file {path} is not valid YAML: {exc}") from exc
    _validate(raw, path)
    return raw


def build_custom_field_set(schema: dict[str, Any]) -> dict[str, Any]:
    """Return the Admin API payload for one custom field set."""
    category = schema["category"]
    fields = [*schema["fields"], *_COMMON_FIELDS]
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
    """Return custom fields in write order, including the two common fields."""
    category = schema["category"]
    fields = [*schema["fields"], *_COMMON_FIELDS]
    return [
        {
            "name": field["name"],
            "schema_type": field["type"],
            "technical_name": f"custom_{category}_{field['name']}",
        }
        for field in fields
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


def _validate(raw: Any, path: Path) -> None:
    if not isinstance(raw, dict):
        raise SchemaError(f"Schema file {path} must contain a mapping.")
    category = raw.get("category")
    if not isinstance(category, str) or not category.strip():
        raise SchemaError(f"Schema file {path} is missing 'category'.")
    _require_technical_name(category, f"Schema file {path} category")
    label = raw.get("label")
    if not isinstance(label, str) or not label.strip():
        raise SchemaError(f"Schema file {path} is missing 'label'.")
    fields = raw.get("fields")
    if not isinstance(fields, list):
        raise SchemaError(f"Schema file {path} is missing 'fields'.")

    seen = set()
    for index, field in enumerate(fields, start=1):
        if not isinstance(field, dict):
            raise SchemaError(f"Schema file {path} field {index} must be a mapping.")
        name = field.get("name")
        if not isinstance(name, str) or not name.strip():
            raise SchemaError(f"Schema file {path} field {index} is missing 'name'.")
        _require_technical_name(name, f"Schema file {path} field {index} name")
        schema_type = field.get("type")
        if not isinstance(schema_type, str) or not schema_type.strip():
            raise SchemaError(f"Schema file {path} field '{name}' is missing 'type'.")
        if schema_type not in SCHEMA_TYPES:
            supported = ", ".join(sorted(SCHEMA_TYPES))
            raise SchemaError(
                f"Schema file {path} field '{name}' has unknown type {schema_type!r}. "
                f"Supported types: {supported}."
            )
        if name in seen or name in {item["name"] for item in _COMMON_FIELDS}:
            raise SchemaError(f"Schema file {path} field '{name}' is duplicated.")
        seen.add(name)


def _require_technical_name(value: str, what: str) -> None:
    if any(char not in _NAME_CHARS for char in value):
        raise SchemaError(
            f"{what} {value!r} must contain only lowercase letters, digits, and underscores."
        )
