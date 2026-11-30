"""Tests for conversion into the schema unit."""

import pytest

from core.schema import SUPPORTED_UNITS
from core.units import UnitError, convert_unit


@pytest.mark.parametrize(
    ("value", "from_unit", "to_unit", "expected"),
    [
        (38.2, "cm", "mm", 382),
        (1.5, "kW", "W", 1500),
        (2, "kg", "g", 2000),
        (1.8, "l", "ml", 1800),
        (1, "m", "mm", 1000),
        (15, "bar", "bar", 15),
    ],
)
def test_convert_to_schema_unit(value: float, from_unit: str, to_unit: str, expected: int) -> None:
    converted = convert_unit(value, from_unit, to_unit, as_int=True)

    assert converted.value == expected
    assert isinstance(converted.value, int)
    assert converted.rounding_flag is False


def test_half_up_rounds_2_5_to_3() -> None:
    converted = convert_unit(2.5, "mm", "mm", as_int=True)

    assert converted.value == 3


def test_rounding_flag_when_change_exceeds_two_percent() -> None:
    converted = convert_unit(10.4, "mm", "mm", as_int=True)

    assert converted.value == 10
    assert converted.rounding_flag is True


def test_no_rounding_flag_within_two_percent() -> None:
    converted = convert_unit(100.4, "mm", "mm", as_int=True)

    assert converted.value == 100
    assert converted.rounding_flag is False


def test_float_field_is_not_rounded() -> None:
    converted = convert_unit(1.8, "l", "l", as_int=False)

    assert converted.value == 1.8
    assert isinstance(converted.value, float)
    assert converted.rounding_flag is False


def test_cross_dimension_raises() -> None:
    with pytest.raises(UnitError):
        convert_unit(1, "cm", "W", as_int=False)


def test_unknown_unit_raises() -> None:
    with pytest.raises(UnitError):
        convert_unit(230, "V", "W", as_int=True)


def test_every_schema_unit_converts_to_itself() -> None:
    for unit in SUPPORTED_UNITS:
        converted = convert_unit(1, unit, unit, as_int=False)
        assert converted.value == 1
        assert converted.rounding_flag is False
