"""Convert a measured value into the unit declared by a category schema."""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

# Factors are relative to the dimension's base unit: mm, g, ml, W, bar.
_DIMENSIONS: dict[str, dict[str, int]] = {
    "length": {"mm": 1, "cm": 10, "m": 1000},
    "mass": {"g": 1, "kg": 1000},
    "volume": {"ml": 1, "l": 1000},
    "power": {"W": 1, "kW": 1000},
    "pressure": {"bar": 1},
}


class UnitError(ValueError):
    """Raised when a unit is unknown or the units measure different things."""


@dataclass(frozen=True)
class ConvertedValue:
    """A value in the schema unit, plus whether int rounding lost more than 2 %."""

    value: int | float
    exact: float
    rounding_flag: bool


def convert_unit(
    value: float,
    from_unit: str,
    to_unit: str,
    *,
    as_int: bool,
) -> ConvertedValue:
    """Convert ``value`` from ``from_unit`` into ``to_unit``.

    Int fields round half up. ``rounding_flag`` is set when that rounding
    changes the converted value by more than 2 %.
    """
    from_dimension = _dimension(from_unit)
    to_dimension = _dimension(to_unit)
    if from_dimension != to_dimension:
        raise UnitError(f"Cannot convert {from_unit} to {to_unit}.")
    exact = (
        Decimal(str(value))
        * Decimal(_DIMENSIONS[from_dimension][from_unit])
        / Decimal(_DIMENSIONS[to_dimension][to_unit])
    )
    return _from_exact(exact, as_int=as_int)


def measured_number(value: float, *, as_int: bool) -> ConvertedValue:
    """Apply schema rounding when the number is already in the schema unit."""
    return _from_exact(Decimal(str(value)), as_int=as_int)


def _dimension(unit: str) -> str:
    for name, factors in _DIMENSIONS.items():
        if unit in factors:
            return name
    raise UnitError(f"Unknown unit {unit!r}.")


def _from_exact(exact: Decimal, *, as_int: bool) -> ConvertedValue:
    if not as_int:
        number = float(exact)
        return ConvertedValue(value=number, exact=number, rounding_flag=False)
    rounded = int(exact.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return ConvertedValue(
        value=rounded,
        exact=float(exact),
        rounding_flag=_rounding_exceeds(exact, rounded),
    )


def _rounding_exceeds(exact: Decimal, rounded: int) -> bool:
    if exact == 0:
        return rounded != 0
    return abs(Decimal(rounded) - exact) / abs(exact) > Decimal("0.02")
