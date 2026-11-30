"""Build the extraction prompt from a loaded category schema."""

from typing import Any


def build_prompt(schema: dict[str, Any], source_text: str) -> str:
    """Tell the model to call the extraction tool and not to guess."""
    lines = [
        "Extract product data from the datasheet text.",
        "Call the record_product_data tool once.",
        "Never guess. If the datasheet does not state a field, set value to null, "
        "evidence to an empty string, and confidence to low.",
        "evidence is a verbatim quote from the datasheet. confidence is low, medium, or high.",
        "",
        "Fields:",
    ]
    lines.extend(_field_line(field) for field in schema["fields"])
    lines.extend(["", "Datasheet text:", source_text])
    return "\n".join(lines)


def _field_line(field: dict[str, Any]) -> str:
    unit = f" Unit: {field['unit']}." if field.get("unit") else ""
    detail = field.get("description") or field["name"]
    line = f"- {field['name']} ({field['type']}).{unit} {detail}."
    if field["name"] == "description":
        line += (
            " Write 2-3 sentences generated from the datasheet."
            " evidence may be an empty string."
        )
    return line
