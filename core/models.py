"""Dynamic Pydantic models built from a loaded category schema."""

from typing import Any, Literal

from pydantic import BaseModel, create_model

PYTHON_TYPES: dict[str, type[Any]] = {
    "str": str,
    "int": int,
    "float": float,
    "bool": bool,
}

Confidence = Literal["low", "medium", "high"]


def build_extraction_model(schema: dict[str, Any]) -> type[BaseModel]:
    """Return a model with one nested value, evidence, and confidence per field."""
    field_models: dict[str, Any] = {}
    category = schema["category"]
    for field in schema["fields"]:
        name = field["name"]
        value_type = PYTHON_TYPES[field["type"]]
        nested = create_model(
            _class_name(category, name, "Field"),
            value=(value_type | None, ...),
            evidence=(str, ...),
            confidence=(Confidence, ...),
        )
        field_models[name] = (nested, ...)
    return create_model(_class_name(category, "", "Extraction"), **field_models)


def _class_name(category: str, field: str, suffix: str) -> str:
    words: list[str] = []
    for part in (category, field):
        words.extend(piece for piece in part.split("_") if piece)
    return "".join(word.capitalize() for word in words) + suffix
