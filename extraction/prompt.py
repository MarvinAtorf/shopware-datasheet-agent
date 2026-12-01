"""Build the extraction prompt from a loaded category schema."""

import json
from typing import Any


def build_prompt(
    schema: dict[str, Any],
    source_text: str,
    example: tuple[str, dict[str, Any]] | None = None,
) -> str:
    """Tell the model to call the extraction tool and not to guess.

    example is the datasheet text and tool input of one worked example.
    Zero-shot callers omit it.
    """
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
    if example is not None:
        example_text, example_output = example
        lines.extend(
            [
                "",
                "Worked example:",
                "Datasheet text:",
                example_text,
                "record_product_data input:",
                json.dumps(example_output, ensure_ascii=False, indent=2),
            ]
        )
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
