"""Accept, reject, and edit rules for one reviewed field."""

import re
from typing import Any, Protocol

from shopware.mapping import mapped_fields

_INT = re.compile(r"[+-]?\d+")
_FLOAT = re.compile(r"[+-]?(\d+)(?:([.,])(\d+))?")
_ACCEPTABLE = {"supported", "unverified", "generated"}


class EditError(ValueError):
    """The edited text does not match the schema type."""


class DecidedField(Protocol):
    """The fields the approve payload needs from one stored decision."""

    field_name: str
    decision: str | None
    final_value: Any


def accept_error(status: str) -> str | None:
    """Return the reason Accept is refused, or None when it is allowed."""
    if status == "unsupported":
        return "This field is unsupported. Edit it before accepting."
    if status == "inconsistent":
        return "This field is inconsistent. Edit it before accepting."
    if status == "missing":
        return "This field is missing. Enter a value instead of accepting it."
    if status in _ACCEPTABLE:
        return None
    return "This field cannot be accepted without an edit."


def parse_edited_value(schema_type: str, raw: str) -> Any:
    """Parse an edit box into the schema type. Raises EditError when it does not fit."""
    if schema_type == "int":
        return _parse_int(raw)
    if schema_type == "float":
        return _parse_float(raw)
    if schema_type == "bool":
        return _parse_bool(raw)
    if schema_type == "str":
        return raw.strip()
    raise EditError(f"Unknown type {schema_type}.")


def format_value(value: Any) -> str:
    """Render a stored value. None is a dash. False and 0 stay visible."""
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return format(value, "g")
    return str(value)


def build_patch(schema: dict[str, Any], fields: list[DecidedField]) -> dict[str, Any]:
    """Return the product patch for decisions accept and edit.

    Rejected and untouched fields are omitted. description is the product
    description. Every other field is a custom field. False and 0 are written.
    """
    technical = {item["name"]: item["technical_name"] for item in mapped_fields(schema)}
    by_name = {field.field_name: field for field in fields}
    custom: dict[str, Any] = {}
    payload: dict[str, Any] = {}
    for field_def in schema["fields"]:
        decided = by_name.get(field_def["name"])
        if decided is None or decided.decision not in {"accept", "edit"}:
            continue
        if decided.final_value is None:
            continue
        if field_def["name"] == "description":
            payload["description"] = decided.final_value
        else:
            custom[technical[field_def["name"]]] = decided.final_value
    if custom:
        payload["customFields"] = custom
    return payload


def written_fields(schema: dict[str, Any], payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the payload values in schema order, with each field's unit."""
    technical = {item["name"]: item["technical_name"] for item in mapped_fields(schema)}
    custom = payload.get("customFields") or {}
    if not isinstance(custom, dict):
        custom = {}
    rows: list[dict[str, Any]] = []
    for field in schema["fields"]:
        name = field["name"]
        unit = field.get("unit") or None
        if name == "description":
            if "description" not in payload:
                continue
            value = payload["description"]
        else:
            key = technical[name]
            if key not in custom:
                continue
            value = custom[key]
        rows.append({"name": name, "value": format_value(value), "unit": unit})
    return rows


def _parse_int(raw: str) -> int:
    text = raw.strip()
    if _INT.fullmatch(text):
        return int(text)
    raise EditError("Enter an integer.")


def _parse_float(raw: str) -> float:
    """Accept one decimal comma or point. Reject thousands separators."""
    text = raw.strip()
    if not text or ("," in text and "." in text):
        raise EditError("Enter a number.")
    if text.count(",") > 1 or text.count(".") > 1:
        raise EditError("Enter a number.")
    match = _FLOAT.fullmatch(text)
    if match is None:
        raise EditError("Enter a number.")
    fraction = match.group(3)
    # "1.500" and "1,500" are thousands groups, not three decimal places.
    if fraction is not None and len(fraction) == 3:
        raise EditError("Enter a number.")
    sign = -1 if text.startswith("-") else 1
    if fraction is None:
        return sign * float(match.group(1))
    return sign * float(f"{match.group(1)}.{fraction}")


def _parse_bool(raw: str) -> bool:
    text = raw.strip().casefold()
    if text == "true":
        return True
    if text == "false":
        return False
    raise EditError("Enter true or false.")
