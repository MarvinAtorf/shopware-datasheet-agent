"""Tests for evidence normalization and one status per field."""

from typing import Any

import pytest

from core.models import build_extraction_model
from extraction.evidence import assess_fields


def _field(name: str, schema_type: str, unit: str | None = None) -> dict[str, str]:
    field = {"name": name, "type": schema_type, "description": name}
    if unit is not None:
        field["unit"] = unit
    return field


def _assessment(field: dict[str, str], source: str, value: Any, evidence: str):
    schema = {"category": "sample", "label": "Sample", "fields": [field]}
    model = build_extraction_model(schema)
    extraction = model.model_validate(
        {field["name"]: {"value": value, "evidence": evidence, "confidence": "high"}}
    )
    return assess_fields(schema, source, extraction)[field["name"]]


def test_ligature_fi_matches() -> None:
    assessment = _assessment(
        _field("manufacturer", "str"),
        "Built-in \ufb01lter",
        "Acme",
        "Filter",
    )

    assert assessment.status == "supported"


def test_nonbreaking_space_matches() -> None:
    assessment = _assessment(
        _field("water_tank_liters", "float", "l"),
        "Capacity 1,8\u00a0l",
        1.8,
        "1,8 l",
    )

    assert assessment.status == "supported"


@pytest.mark.parametrize(
    "source",
    [
        "The Kaffee-\nmaschine is ready.",
        "The Kaffee-\r\nmaschine is ready.",
        "The Kaffee\u00ad\nmaschine is ready.",
    ],
)
def test_hyphenated_line_break_matches(source: str) -> None:
    assessment = _assessment(_field("manufacturer", "str"), source, "Acme", "Kaffeemaschine")

    assert assessment.status == "supported"


def test_dot_thousands_watt() -> None:
    quote = "1.450 Watt"
    assessment = _assessment(_field("power_watts", "int", "W"), quote, 1450, quote)

    assert assessment.status == "supported"
    assert assessment.rounding_flag is False


def test_dot_separator_keeps_decimal_reading() -> None:
    quote = "1.450 Watt"
    assessment = _assessment(_field("power_watts", "float", "W"), quote, 1.45, quote)

    assert assessment.status == "supported"


def test_comma_thousands_watt_is_supported() -> None:
    quote = "1,450 W"
    assessment = _assessment(_field("power_watts", "int", "W"), quote, 1450, quote)

    assert assessment.status == "supported"
    assert assessment.rounding_flag is False


def test_comma_separator_keeps_decimal_reading() -> None:
    quote = "1,450 W"
    assessment = _assessment(_field("power_watts", "float", "W"), quote, 1.45, quote)

    assert assessment.status == "supported"


def test_german_decimal_liters() -> None:
    quote = "1,8 l"
    assessment = _assessment(_field("water_tank_liters", "float", "l"), quote, 1.8, quote)

    assert assessment.status == "supported"


def test_short_comma_fraction_is_not_thousands() -> None:
    quote = "1,8 l"
    assessment = _assessment(_field("water_tank_liters", "float", "l"), quote, 18, quote)

    assert assessment.status == "inconsistent"


def test_cm_to_mm() -> None:
    quote = "38,2 cm"
    assessment = _assessment(_field("width_mm", "int", "mm"), quote, 382, quote)

    assert assessment.status == "supported"
    assert assessment.rounding_flag is False


@pytest.mark.parametrize("quote", ["38,2 x 31,6 x 47,0 cm", "38,2 × 31,6 × 47,0 cm"])
def test_dimension_chain_applies_unit_to_every_number(quote: str) -> None:
    assessment = _assessment(_field("width_mm", "int", "mm"), quote, 382, quote)

    assert assessment.status == "supported"
    assert assessment.rounding_flag is False


def test_chain_matches_a_later_number() -> None:
    """Any converted number in the quote can support the value."""
    quote = "38,2 x 31,6 x 47,0 cm"
    assessment = _assessment(_field("width_mm", "int", "mm"), quote, 470, quote)

    assert assessment.status == "supported"


def test_kw_to_w() -> None:
    quote = "1,5 kW"
    assessment = _assessment(_field("power_watts", "int", "W"), quote, 1500, quote)

    assert assessment.status == "supported"
    assert assessment.rounding_flag is False


def test_voltage_in_quote_is_inconsistent() -> None:
    quote = "230 V, 1450 W"
    assessment = _assessment(_field("power_watts", "int", "W"), quote, 230, quote)

    assert assessment.status == "inconsistent"
    assert assessment.rounding_flag is False


def test_null_value_is_missing() -> None:
    assessment = _assessment(_field("power_watts", "int", "W"), "1450 W", None, "1450 W")

    assert assessment.status == "missing"
    assert assessment.rounding_flag is False


def test_null_description_is_missing() -> None:
    assessment = _assessment(_field("description", "str"), "A datasheet.", None, "")

    assert assessment.status == "missing"


def test_description_is_generated_without_evidence() -> None:
    assessment = _assessment(
        _field("description", "str"),
        "Rated power 1450 W.",
        "A compact machine for daily coffee.",
        "",
    )

    assert assessment.status == "generated"
    assert assessment.rounding_flag is False


def test_unverified_when_no_number() -> None:
    quote = "mit Mahlwerk"
    assessment = _assessment(_field("count", "int"), quote, 2, quote)

    assert assessment.status == "unverified"
    assert assessment.rounding_flag is False


def test_quote_missing_from_source_is_unsupported() -> None:
    assessment = _assessment(
        _field("power_watts", "int", "W"),
        "No power listed.",
        1450,
        "1,450 W",
    )

    assert assessment.status == "unsupported"


def test_tolerance_boundary_is_two_percent() -> None:
    quote = "1,450 W"
    within = _assessment(_field("power_watts", "int", "W"), quote, 1479, quote)
    outside = _assessment(_field("power_watts", "int", "W"), quote, 1480, quote)

    assert within.status == "supported"
    assert outside.status == "inconsistent"


def test_rounding_flag_is_separate_from_status() -> None:
    quote = "10,4 mm"
    assessment = _assessment(_field("width_mm", "int", "mm"), quote, 10, quote)

    assert assessment.status == "supported"
    assert assessment.rounding_flag is True


def test_bool_quote_in_source_is_supported() -> None:
    quote = "Grinder: yes"
    assessment = _assessment(_field("has_grinder", "bool"), quote, True, quote)

    assert assessment.status == "supported"
    assert assessment.rounding_flag is False


def test_bare_number_uses_schema_unit() -> None:
    quote = "1450"
    assessment = _assessment(_field("power_watts", "int", "W"), quote, 1450, quote)

    assert assessment.status == "supported"


def test_label_unit_before_colon_applies_to_watt_value() -> None:
    quote = "Connection rating (W) : 1500"
    assessment = _assessment(_field("power_watts", "int", "W"), quote, 1500, quote)

    assert assessment.status == "supported"


def test_label_unit_before_colon_applies_to_dimension_chain() -> None:
    quote = "(mm) : 382 x 316 x 470"
    assessment = _assessment(_field("width_mm", "int", "mm"), quote, 382, quote)

    assert assessment.status == "supported"
    assert assessment.rounding_flag is False


def test_label_unit_converts_when_it_is_not_the_schema_unit() -> None:
    quote = "(cm) : 38,2 x 31,6 x 47,0"
    assessment = _assessment(_field("width_mm", "int", "mm"), quote, 382, quote)

    assert assessment.status == "supported"
    assert assessment.rounding_flag is False


def test_leader_dots_before_watts() -> None:
    quote = "Connection Rating: .............................................................1500 W"
    assessment = _assessment(_field("power_watts", "int", "W"), quote, 1500, quote)

    assert assessment.status == "supported"
    assert assessment.rounding_flag is False


def test_leader_dots_before_kilograms() -> None:
    quote = "Weight: .................................................................................8.1 kg"
    assessment = _assessment(_field("weight_kg", "float", "kg"), quote, 8.1, quote)

    assert assessment.status == "supported"


def test_jura_a9_newline_quote_is_supported_when_fragments_are_close() -> None:
    source = (
        "Fassungsvermögen 1,1 l Voraussetzung: Der Startbildschirm wird angezeigt. "
        "Wassertank (ohne Filter) zeigt."
    )
    quote = "Fassungsvermögen 1,1 l\nWassertank (ohne Filter)"
    assessment = _assessment(_field("water_tank_liters", "float", "l"), source, 1.1, quote)
    spaced = "Fassungsvermögen 1,1 l Wassertank (ohne Filter)"
    joined = _assessment(_field("water_tank_liters", "float", "l"), source, 1.1, spaced)

    assert assessment.status == "supported"
    assert joined.status == "unsupported"


def test_fragments_more_than_300_characters_apart_are_unsupported() -> None:
    apart = _assessment(
        _field("manufacturer", "str"),
        "alpha" + ("x" * 292) + "beta",
        "Acme",
        "alpha\nbeta",
    )
    close = _assessment(
        _field("manufacturer", "str"),
        "alpha" + ("x" * 291) + "beta",
        "Acme",
        "alpha\nbeta",
    )
    later = _assessment(
        _field("manufacturer", "str"),
        "alpha" + ("x" * 301) + "beta alpha",
        "Acme",
        "alpha\nbeta",
    )

    assert apart.status == "unsupported"
    assert close.status == "supported"
    assert later.status == "supported"


def test_melitta_ellipsis_quote_is_supported() -> None:
    source = (
        "Flüsterleises Mahlwerk steht im Titel. "
        "Ihr Kaffeevollautomat verfügt über ein superleises Stahl-Kegelmahlwerk."
    )
    quote = (
        "Flüsterleises Mahlwerk ... "
        "Ihr Kaffeevollautomat verfügt über ein superleises Stahl-Kegelmahlwerk"
    )
    assessment = _assessment(_field("has_grinder", "bool"), source, True, quote)

    assert assessment.status == "supported"


def test_ellipsis_character_joins_fragments_and_a_short_piece_is_ignored() -> None:
    joined = _assessment(
        _field("manufacturer", "str"),
        "left side words and right side words",
        "Acme",
        "left side \u2026 right side",
    )
    short = _assessment(
        _field("water_tank_liters", "float", "l"),
        "Fassungsvermögen 1,1 l only",
        1.1,
        "Fassungsvermögen 1,1 l\nx",
    )
    code = _assessment(_field("model_name", "str"), "Model E8 here", "E8", "E8")

    assert joined.status == "supported"
    assert short.status == "supported"
    assert code.status == "supported"
