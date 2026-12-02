"""Load and validate a category schema YAML file.

Category files contain only category-specific fields. manufacturer,
model_name, and description are appended for every category.
"""

from pathlib import Path
from typing import Any

import yaml

SCHEMA_TYPES = ("bool", "float", "int", "str")
SUPPORTED_UNITS = ("mm", "cm", "m", "g", "kg", "ml", "l", "W", "kW", "bar")

# Appended to every category. description is generated text, not a measured attribute.
COMMON_FIELDS = (
    {
        "name": "manufacturer",
        "type": "str",
        "description": "Brand name as printed (e.g. Miele, Krups), not the legal company name",
    },
    {
        "name": "model_name",
        "type": "str",
        "description": "Model code (type number) exactly as printed, without manufacturer or series name",
    },
    {
        "name": "description",
        "type": "str",
        "long": True,
        "description": "Product description, 2-3 sentences, generated from the datasheet",
    },
)

_NAME_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789_")
_RESERVED_NAMES = {field["name"] for field in COMMON_FIELDS}


class SchemaError(ValueError):
    """Raised when a category schema file is invalid."""


def load_category_schema(path: Path) -> dict[str, Any]:
    """Load a category schema and append the common fields."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise SchemaError(f"Cannot read schema file {path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise SchemaError(f"Schema file {path} is not valid YAML: {exc}") from exc
    _validate(raw, path)
    loaded = dict(raw)
    loaded["fields"] = [dict(field) for field in raw["fields"]]
    loaded["fields"].extend(dict(field) for field in COMMON_FIELDS)
    return loaded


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

    seen: set[str] = set()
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
            supported = ", ".join(SCHEMA_TYPES)
            raise SchemaError(
                f"Schema file {path} field '{name}' has unknown type {schema_type!r}. "
                f"Supported types: {supported}."
            )
        if name in seen or name in _RESERVED_NAMES:
            raise SchemaError(f"Schema file {path} field '{name}' is duplicated.")
        _validate_unit(field, name, path)
        seen.add(name)


def _validate_unit(field: dict[str, Any], name: str, path: Path) -> None:
    if "unit" not in field or field["unit"] is None:
        return
    unit = field["unit"]
    if isinstance(unit, str) and unit in SUPPORTED_UNITS:
        return
    supported = ", ".join(SUPPORTED_UNITS)
    raise SchemaError(
        f"Schema file {path} field '{name}' has unknown unit {unit!r}. "
        f"Supported units: {supported}."
    )


def _require_technical_name(value: str, what: str) -> None:
    if any(char not in _NAME_CHARS for char in value):
        raise SchemaError(
            f"{what} {value!r} must contain only lowercase letters, digits, and underscores."
        )
