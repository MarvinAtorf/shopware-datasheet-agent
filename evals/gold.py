"""Load gold labels and the few-shot example."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DRAFT_LABEL = "Claude Opus 5.5 (high), draft"
REVIEWED_LABEL = "Claude Opus 5.5 (high), human-reviewed"
_LABELS = {DRAFT_LABEL, REVIEWED_LABEL}
_GOLD_KEYS = {
    "document",
    "category",
    "target_variant",
    "reviewed",
    "labelled_by",
    "fields",
    "uncertain_fields",
    "notes",
}
_FEWSHOT_KEYS = {"document", "purpose", "labelled_by", "output"}


class GoldError(ValueError):
    """Raised when a gold or few-shot file does not match the schema."""


@dataclass(frozen=True)
class GoldField:
    value: Any
    evidence: str


@dataclass(frozen=True)
class GoldDocument:
    path: Path
    document: str
    category: str
    target_variant: str
    reviewed: bool
    labelled_by: str
    fields: dict[str, GoldField]
    uncertain_fields: dict[str, str]
    notes: list[str]


@dataclass(frozen=True)
class FewShot:
    path: Path
    document: str
    labelled_by: str
    output: dict[str, Any]


def load_gold(
    gold_dir: Path,
    schema: dict[str, Any],
    fewshot_document: str,
) -> list[GoldDocument]:
    """Load every gold file. Fail if the few-shot document is included."""
    if not gold_dir.is_dir():
        raise GoldError(f"Gold directory {gold_dir} is missing.")
    paths = sorted(gold_dir.glob("*.json"))
    if not paths:
        raise GoldError(f"Gold directory {gold_dir} has no JSON files.")
    documents: list[GoldDocument] = []
    seen: set[str] = set()
    for path in paths:
        document = _load_gold_file(path, schema)
        if document.document == fewshot_document:
            raise GoldError(
                f"Gold file {path} uses the few-shot document {fewshot_document}. "
                "The few-shot example must not appear in gold/."
            )
        if document.document in seen:
            raise GoldError(f"Gold document {document.document} is duplicated.")
        seen.add(document.document)
        documents.append(document)
    return documents


def load_fewshot(path: Path, schema: dict[str, Any]) -> FewShot:
    """Load the worked example. Its output covers every schema field."""
    raw = _read_json(path)
    _require_keys(raw, _FEWSHOT_KEYS, path)
    document = _nonempty_str(raw.get("document"), path, "document")
    labelled_by = raw.get("labelled_by")
    if labelled_by not in _LABELS:
        raise GoldError(
            f"Few-shot file {path} labelled_by must be {DRAFT_LABEL!r} "
            f"or {REVIEWED_LABEL!r}."
        )
    output = raw.get("output")
    if not isinstance(output, dict):
        raise GoldError(f"Few-shot file {path} is missing output.")
    expected = [field["name"] for field in schema["fields"]]
    missing = [name for name in expected if name not in output]
    if missing:
        raise GoldError(
            f"Few-shot file {path} is missing fields: {', '.join(missing)}."
        )
    extra = [name for name in output if name not in expected]
    if extra:
        raise GoldError(
            f"Few-shot file {path} has unknown fields: {', '.join(extra)}."
        )
    for name in expected:
        _validate_fewshot_field(output[name], path, name, schema)
    return FewShot(
        path=path,
        document=document,
        labelled_by=labelled_by,
        output=output,
    )


def _load_gold_file(path: Path, schema: dict[str, Any]) -> GoldDocument:
    raw = _read_json(path)
    if not isinstance(raw, dict):
        raise GoldError(f"Gold file {path} must contain an object.")
    extra = [key for key in raw if key not in _GOLD_KEYS]
    if extra:
        raise GoldError(f"Gold file {path} has unknown keys: {', '.join(extra)}.")
    missing = [key for key in _GOLD_KEYS if key not in raw]
    if missing:
        raise GoldError(f"Gold file {path} is missing {', '.join(missing)}.")
    category = _nonempty_str(raw["category"], path, "category")
    if category != schema["category"]:
        raise GoldError(
            f"Gold file {path} category is {category!r}, "
            f"expected {schema['category']!r}."
        )
    reviewed = raw["reviewed"]
    if not isinstance(reviewed, bool):
        raise GoldError(f"Gold file {path} reviewed must be true or false.")
    labelled_by = raw["labelled_by"]
    expected_label = REVIEWED_LABEL if reviewed else DRAFT_LABEL
    if labelled_by != expected_label:
        raise GoldError(
            f"Gold file {path} labelled_by must be {expected_label!r} "
            f"while reviewed is {str(reviewed).lower()}."
        )
    fields = _gold_fields(raw["fields"], path, schema)
    uncertain = _uncertain(raw["uncertain_fields"], path, fields)
    notes = raw["notes"]
    if not isinstance(notes, list) or any(not isinstance(item, str) for item in notes):
        raise GoldError(f"Gold file {path} notes must be a list of strings.")
    return GoldDocument(
        path=path,
        document=_nonempty_str(raw["document"], path, "document"),
        category=category,
        target_variant=_nonempty_str(raw["target_variant"], path, "target_variant"),
        reviewed=reviewed,
        labelled_by=labelled_by,
        fields=fields,
        uncertain_fields=uncertain,
        notes=notes,
    )


def _gold_fields(
    raw: Any,
    path: Path,
    schema: dict[str, Any],
) -> dict[str, GoldField]:
    if not isinstance(raw, dict):
        raise GoldError(f"Gold file {path} fields must be an object.")
    types = {field["name"]: field["type"] for field in schema["fields"]}
    required = [name for name in types if name != "description"]
    missing = [name for name in required if name not in raw]
    if missing:
        raise GoldError(f"Gold file {path} is missing fields: {', '.join(missing)}.")
    unknown = [name for name in raw if name not in types]
    if unknown:
        raise GoldError(f"Gold file {path} has unknown fields: {', '.join(unknown)}.")
    loaded: dict[str, GoldField] = {}
    for name, payload in raw.items():
        loaded[name] = _gold_field(payload, path, name, types[name])
    return loaded


def _gold_field(payload: Any, path: Path, name: str, schema_type: str) -> GoldField:
    if not isinstance(payload, dict):
        raise GoldError(f"Gold file {path} field {name} must be an object.")
    extra = [key for key in payload if key not in {"value", "evidence"}]
    if extra or "value" not in payload or "evidence" not in payload:
        raise GoldError(
            f"Gold file {path} field {name} must have value and evidence."
        )
    evidence = payload["evidence"]
    if not isinstance(evidence, str):
        raise GoldError(f"Gold file {path} field {name} evidence must be a string.")
    _check_value(payload["value"], schema_type, path, name)
    return GoldField(value=payload["value"], evidence=evidence)


def _validate_fewshot_field(
    payload: Any,
    path: Path,
    name: str,
    schema: dict[str, Any],
) -> None:
    types = {field["name"]: field["type"] for field in schema["fields"]}
    if not isinstance(payload, dict):
        raise GoldError(f"Few-shot file {path} field {name} must be an object.")
    expected = {"value", "evidence", "confidence"}
    if set(payload) != expected:
        raise GoldError(
            f"Few-shot file {path} field {name} must have value, evidence, "
            "and confidence."
        )
    if not isinstance(payload["evidence"], str):
        raise GoldError(f"Few-shot file {path} field {name} evidence must be a string.")
    if payload["confidence"] not in {"low", "medium", "high"}:
        raise GoldError(
            f"Few-shot file {path} field {name} confidence must be "
            "low, medium, or high."
        )
    _check_value(payload["value"], types[name], path, name)


def _uncertain(raw: Any, path: Path, fields: dict[str, GoldField]) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise GoldError(f"Gold file {path} uncertain_fields must be an object.")
    loaded: dict[str, str] = {}
    for name, reason in raw.items():
        if name not in fields:
            raise GoldError(
                f"Gold file {path} uncertain field {name!r} is not in fields."
            )
        if not isinstance(reason, str) or not reason.strip():
            raise GoldError(
                f"Gold file {path} uncertain field {name} needs a reason."
            )
        loaded[name] = reason
    return loaded


def _check_value(value: Any, schema_type: str, path: Path, name: str) -> None:
    if value is None:
        return
    if schema_type == "str" and isinstance(value, str):
        return
    if schema_type == "bool" and isinstance(value, bool):
        return
    if schema_type == "int" and isinstance(value, int) and not isinstance(value, bool):
        return
    if (
        schema_type == "float"
        and isinstance(value, (int, float))
        and not isinstance(value, bool)
    ):
        return
    raise GoldError(
        f"Gold file {path} field {name} value does not match type {schema_type}."
    )


def _read_json(path: Path) -> Any:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise GoldError(f"Cannot read {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise GoldError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise GoldError(f"{path} must contain an object.")
    return raw


def _require_keys(raw: dict[str, Any], keys: set[str], path: Path) -> None:
    missing = [key for key in sorted(keys) if key not in raw]
    if missing:
        raise GoldError(f"{path} is missing {', '.join(missing)}.")


def _nonempty_str(value: Any, path: Path, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise GoldError(f"{path} {name} must be a non-empty string.")
    return value
