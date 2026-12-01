"""Tests for category schema loading."""

import json
import re
import unicodedata
from pathlib import Path

import pytest

from core.schema import SchemaError, load_category_schema

REPO_ROOT = Path(__file__).resolve().parents[1]


def _write_schema(path: Path, body: str) -> Path:
    path.write_text(body, encoding="utf-8")
    return path


def test_loader_appends_common_fields_once(tmp_path: Path) -> None:
    schema = load_category_schema(
        _write_schema(
            tmp_path / "widget.yaml",
            """
category: widget
label: Widget
fields:
  - name: weight_grams
    type: int
    unit: g
    description: Weight
""",
        )
    )
    names = [field["name"] for field in schema["fields"]]

    assert names == ["weight_grams", "manufacturer", "model_name", "description"]
    assert names.count("manufacturer") == 1
    manufacturer = schema["fields"][-3]
    assert manufacturer["name"] == "manufacturer"
    assert manufacturer["description"] == (
        "Brand name as printed (e.g. Miele, Krups), not the legal company name"
    )
    model_name = schema["fields"][-2]
    assert model_name["name"] == "model_name"
    assert model_name["description"] == (
        "Model code (type number) exactly as printed, without manufacturer or series name"
    )
    assert schema["fields"][-1]["description"].startswith("Product description")


def test_coffee_machine_schema_includes_common_fields() -> None:
    schema = load_category_schema(REPO_ROOT / "schemas" / "coffee_machine.yaml")
    names = [field["name"] for field in schema["fields"]]

    assert names == [
        "power_watts",
        "water_tank_liters",
        "has_grinder",
        "pump_pressure_bar",
        "width_mm",
        "height_mm",
        "depth_mm",
        "weight_kg",
        "manufacturer",
        "model_name",
        "description",
    ]
    assert schema["fields"][0]["unit"] == "W"
    assert schema["fields"][1]["unit"] == "l"


def test_bar_is_a_supported_unit(tmp_path: Path) -> None:
    schema = load_category_schema(
        _write_schema(
            tmp_path / "pump.yaml",
            """
category: pump
label: Pump
fields:
  - name: pump_pressure_bar
    type: float
    unit: bar
    description: Pump pressure
""",
        )
    )

    assert schema["fields"][0]["unit"] == "bar"


def test_unknown_unit_raises_a_clear_error(tmp_path: Path) -> None:
    path = _write_schema(
        tmp_path / "bad.yaml",
        """
category: widget
label: Widget
fields:
  - name: volume
    type: float
    unit: cups
""",
    )
    with pytest.raises(SchemaError, match="unknown unit 'cups'"):
        load_category_schema(path)


def test_redefined_common_field_is_a_duplicate(tmp_path: Path) -> None:
    path = _write_schema(
        tmp_path / "bad.yaml",
        """
category: widget
label: Widget
fields:
  - name: manufacturer
    type: str
""",
    )
    with pytest.raises(SchemaError, match="duplicated"):
        load_category_schema(path)


def test_field_descriptions_do_not_repeat_gold_manufacturer_or_model() -> None:
    forbidden = _gold_identity_values()
    assert forbidden
    leaks: list[str] = []
    for path in sorted((REPO_ROOT / "schemas").glob("*.yaml")):
        schema = load_category_schema(path)
        for field in schema["fields"]:
            description = field.get("description") or ""
            for value in sorted(forbidden):
                if _contains_whole_term(description, value):
                    leaks.append(f"{path.name} field {field['name']} contains {value!r}")
    assert leaks == []


def test_gold_value_leak_match_is_a_whole_word() -> None:
    unrelated = "ranges E80, A90 and X900"
    assert not _contains_whole_term(unrelated, "E8")
    assert not _contains_whole_term(unrelated, "A9")
    assert not _contains_whole_term(unrelated, "X90")
    assert _contains_whole_term("models E8/E80", "E8")
    assert _contains_whole_term("Brand De'Longhi here", "De'Longhi")
    assert not _contains_whole_term("De'Longhix", "De'Longhi")


def _gold_identity_values() -> set[str]:
    values: set[str] = set()
    for path in sorted((REPO_ROOT / "evals").glob("*/gold/*.json")):
        fields = json.loads(path.read_text(encoding="utf-8"))["fields"]
        for name in ("manufacturer", "model_name"):
            value = fields[name]["value"]
            if isinstance(value, str) and value.strip():
                values.add(value)
    return values


def _contains_whole_term(text: str, value: str) -> bool:
    """True when value is a whole word after NFKC and casefold."""
    haystack = unicodedata.normalize("NFKC", text).casefold()
    needle = unicodedata.normalize("NFKC", value).casefold()
    return re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", haystack) is not None
