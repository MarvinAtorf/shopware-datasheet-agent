"""Tests for category schema loading and custom field mapping."""

from pathlib import Path

import pytest

from shopware.mapping import (
    SchemaError,
    build_custom_field_set,
    load_category_schema,
    mapped_fields,
    verification_sentinel,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _write_schema(path: Path, body: str) -> Path:
    path.write_text(body, encoding="utf-8")
    return path


def test_mapping_uses_schema_names_and_appends_common_fields(tmp_path: Path) -> None:
    schema = load_category_schema(
        _write_schema(
            tmp_path / "widget.yaml",
            """
category: widget
label: Widget
fields:
  - name: weight_grams
    type: int
    description: Weight
""",
        )
    )
    field_set = build_custom_field_set(schema)
    names = [field["name"] for field in field_set["customFields"]]

    assert field_set["name"] == "custom_widget"
    assert field_set["relations"] == [{"entityName": "product"}]
    assert names == [
        "custom_widget_weight_grams",
        "custom_widget_manufacturer",
        "custom_widget_model_name",
    ]
    assert "description" not in names
    assert field_set["customFields"][0]["type"] == "int"
    assert field_set["customFields"][1]["type"] == "text"
    assert field_set["customFields"][2]["type"] == "text"


def test_coffee_machine_schema_matches_the_spec_example() -> None:
    schema = load_category_schema(REPO_ROOT / "schemas" / "coffee_machine.yaml")
    names = [field["technical_name"] for field in mapped_fields(schema)]

    assert names == [
        "custom_coffee_machine_power_watts",
        "custom_coffee_machine_water_tank_liters",
        "custom_coffee_machine_has_grinder",
        "custom_coffee_machine_pump_pressure_bar",
        "custom_coffee_machine_width_mm",
        "custom_coffee_machine_height_mm",
        "custom_coffee_machine_depth_mm",
        "custom_coffee_machine_weight_kg",
        "custom_coffee_machine_manufacturer",
        "custom_coffee_machine_model_name",
    ]
    types = {field["name"]: field["type"] for field in build_custom_field_set(schema)["customFields"]}
    assert types["custom_coffee_machine_power_watts"] == "int"
    assert types["custom_coffee_machine_water_tank_liters"] == "float"
    assert types["custom_coffee_machine_has_grinder"] == "bool"
    assert types["custom_coffee_machine_pump_pressure_bar"] == "float"
    assert types["custom_coffee_machine_width_mm"] == "int"
    assert types["custom_coffee_machine_weight_kg"] == "float"
    assert "custom_coffee_machine_description" not in types


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("label: Widget\nfields: []\n", "missing 'category'"),
        ("category: widget\nfields: []\n", "missing 'label'"),
        ("category: widget\nlabel: Widget\n", "missing 'fields'"),
        (
            "category: widget\nlabel: Widget\nfields:\n  - type: int\n",
            "missing 'name'",
        ),
        (
            "category: widget\nlabel: Widget\nfields:\n  - name: weight\n",
            "missing 'type'",
        ),
        (
            "category: widget\nlabel: Widget\nfields:\n  - name: weight\n    type: watts\n",
            "unknown type 'watts'",
        ),
        (
            "category: Widget\nlabel: Widget\nfields: []\n",
            "lowercase letters",
        ),
    ],
)
def test_invalid_schema_raises_a_clear_error(tmp_path: Path, body: str, message: str) -> None:
    path = _write_schema(tmp_path / "bad.yaml", body)
    with pytest.raises(SchemaError, match=message):
        load_category_schema(path)


def test_verification_sentinels_match_the_schema_type() -> None:
    assert verification_sentinel("str") == "m1-verify"
    assert verification_sentinel("int") == 1
    assert verification_sentinel("float") == 1
    assert verification_sentinel("bool") is True
