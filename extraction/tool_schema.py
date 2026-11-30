"""JSON Schema for the Anthropic strict extraction tool.

Built by hand so every object sets additionalProperties to false and each
value is a nullable type array. Pydantic's model_json_schema() emits $ref
and anyOf, which strict tool use rejects or counts against a tight cap.
Each nullable value counts as one union parameter. The API allows 16.
"""

from typing import Any

JSON_TYPES = {
    "str": "string",
    "int": "integer",
    "float": "number",
    "bool": "boolean",
}

_CONFIDENCE = ["low", "medium", "high"]
MAX_NULLABLE_FIELDS = 16


def tool_input_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Return the tool input schema for one loaded category."""
    fields = schema["fields"]
    if len(fields) > MAX_NULLABLE_FIELDS:
        raise ValueError(
            f"Category {schema['category']!r} has {len(fields)} fields. "
            f"Strict tool use allows at most {MAX_NULLABLE_FIELDS} nullable values."
        )
    properties: dict[str, Any] = {}
    for field in fields:
        json_type = JSON_TYPES[field["type"]]
        detail = field.get("description") or field["name"]
        if field.get("unit"):
            detail = f"{detail} ({field['unit']})"
        properties[field["name"]] = {
            "type": "object",
            "description": detail,
            "properties": {
                "value": {
                    "type": [json_type, "null"],
                    "description": "Extracted value, or null when the datasheet does not state it.",
                },
                "evidence": {
                    "type": "string",
                    "description": "Verbatim quote from the datasheet, or an empty string.",
                },
                "confidence": {
                    "type": "string",
                    "enum": list(_CONFIDENCE),
                },
            },
            "required": ["value", "evidence", "confidence"],
            "additionalProperties": False,
        }
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }
