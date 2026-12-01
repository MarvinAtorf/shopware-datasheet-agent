"""Tests for category schema loading."""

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
        "Brand name as printed (e.g. JURA, Siemens), not the legal company name"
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
