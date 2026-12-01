"""Normalize datasheet quotes and assign one status to each field."""

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel

from core.units import ConvertedValue, UnitError, convert_unit, measured_number

FieldStatus = Literal[
    "supported",
    "unsupported",
    "inconsistent",
    "unverified",
    "generated",
    "missing",
]

_TOLERANCE = Decimal("0.02")
_LINE_HYPHEN = re.compile(r"(?<=[^\W\d_])[-\u00ad\u2010]\r?\n(?=[^\W\d_])")
_STITCH = re.compile(r"\.\.\.|\u2026|;|[\r\n]+")
_FRAGMENT_WINDOW = 300
_MIN_FRAGMENT = 3
# A dot before the first digit is a leader, not part of the number.
_NUMBER = re.compile(r"(?<!\d)(\d+(?:[.,]\d+)+|\d+)(?![\d.,])")
_CHAIN_GAP = re.compile(r"\s*[x×]\s*")

# Longest alias is tried first so "kw" wins over "w" and "mm" wins over "m".
_UNIT_NAMES: dict[str, tuple[str, ...]] = {
    "mm": ("mm", "millimeter", "millimeters", "millimetre", "millimetres"),
    "cm": (
        "cm",
        "centimeter",
        "centimeters",
        "centimetre",
        "centimetres",
        "zentimeter",
    ),
    "m": ("m", "meter", "meters", "metre", "metres"),
    "g": ("g", "gram", "grams", "gramm"),
    "kg": ("kg", "kilogram", "kilograms", "kilogramm"),
    "ml": ("ml", "milliliter", "milliliters", "millilitre", "millilitres"),
    "l": ("l", "liter", "liters", "litre", "litres"),
    "W": ("w", "watt", "watts"),
    "kW": ("kw", "kilowatt", "kilowatts"),
    "bar": ("bar",),
}
_ALIAS_TO_UNIT = {
    alias.casefold(): unit for unit, aliases in _UNIT_NAMES.items() for alias in aliases
}
_UNIT_PATTERN = "|".join(
    re.escape(alias) for alias in sorted(_ALIAS_TO_UNIT, key=len, reverse=True)
)
_UNIT_RE = re.compile(rf"\s*({_UNIT_PATTERN})(?![a-z0-9])")
# "(W) :" and "(mm) :" — the unit applies to the bare numbers after the colon.
_LABEL_RE = re.compile(rf"\(({_UNIT_PATTERN})\)\s*:")


@dataclass(frozen=True)
class FieldAssessment:
    """The one status for a field, and whether int rounding lost more than 2 %."""

    status: FieldStatus
    rounding_flag: bool = False


@dataclass
class _Token:
    start: int
    end: int
    readings: tuple[float, ...]
    unit: str | None
    unknown_unit: bool
    span_end: int


def normalize_for_evidence(text: str) -> str:
    """Return text ready for a case-insensitive contiguous quote check."""
    normalized = unicodedata.normalize("NFKC", text)
    normalized = _LINE_HYPHEN.sub("", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized.casefold()


def quote_in_source(evidence: str, normalized_source: str) -> bool:
    """True when the quote is in the source, either whole or as nearby fragments.

    A quote may be several fragments separated by an ellipsis, a semicolon,
    or a line break. Fragments shorter than 3 characters are ignored. When
    more than one fragment remains, every fragment must occur inside one
    300-character span of the normalised source. Order does not matter, and
    every occurrence of the first fragment is tried. A verbatim quote that
    is itself in the source stays supported.
    """
    whole = normalize_for_evidence(evidence)
    if whole and whole in normalized_source:
        return True
    fragments = _quote_fragments(evidence)
    if not fragments:
        return False
    if len(fragments) == 1:
        return fragments[0] in normalized_source
    return _fragments_within_window(normalized_source, fragments, _FRAGMENT_WINDOW)


def assess_fields(
    schema: dict[str, Any],
    source_text: str,
    extraction: BaseModel,
) -> dict[str, FieldAssessment]:
    """Return one status per schema field, in schema order.

    Precedence is missing, then generated, then unsupported. A numeric
    field whose quote is in the source is unverified when no compatible
    number can be parsed, inconsistent when none match, otherwise supported.
    """
    normalized_source = normalize_for_evidence(source_text)
    assessments: dict[str, FieldAssessment] = {}
    for field in schema["fields"]:
        name = field["name"]
        payload = getattr(extraction, name)
        assessments[name] = _assess_field(field, payload.value, payload.evidence, normalized_source)
    return assessments


def _assess_field(
    field: dict[str, Any],
    value: Any,
    evidence: str,
    normalized_source: str,
) -> FieldAssessment:
    if value is None:
        return FieldAssessment("missing")
    if field["name"] == "description":
        return FieldAssessment("generated")
    if not quote_in_source(evidence, normalized_source):
        return FieldAssessment("unsupported")
    if field["type"] not in ("int", "float"):
        return FieldAssessment("supported")
    normalized_quote = normalize_for_evidence(evidence)
    quantities = _quantities(normalized_quote, field.get("unit"), field["type"] == "int")
    if not quantities:
        return FieldAssessment("unverified")
    matches = [item for item in quantities if _within(float(value), float(item.value))]
    if matches:
        return FieldAssessment("supported", rounding_flag=matches[0].rounding_flag)
    closest = min(quantities, key=lambda item: abs(float(item.value) - float(value)))
    return FieldAssessment("inconsistent", rounding_flag=closest.rounding_flag)


def number_in_source(
    value: int | float,
    schema_type: str,
    unit: str | None,
    normalized_source: str,
) -> bool:
    """True when the source contains a reading within ±2 % of value."""
    for item in _quantities(normalized_source, unit, schema_type == "int"):
        if _within(float(value), float(item.value)):
            return True
    return False


def _quote_fragments(evidence: str) -> list[str]:
    """Normalised fragments of at least 3 characters, in quote order."""
    fragments: list[str] = []
    for part in _STITCH.split(evidence):
        normalized = normalize_for_evidence(part)
        if len(normalized) >= _MIN_FRAGMENT:
            fragments.append(normalized)
    return fragments


def _fragments_within_window(source: str, fragments: list[str], window: int) -> bool:
    occurrences = [_occurrences(source, fragment) for fragment in fragments]
    if any(not found for found in occurrences):
        return False
    first_length = len(fragments[0])
    for start in occurrences[0]:
        if _place_fragments(fragments, occurrences, 1, start, start + first_length, window):
            return True
    return False


def _place_fragments(
    fragments: list[str],
    occurrences: list[list[int]],
    index: int,
    span_start: int,
    span_end: int,
    window: int,
) -> bool:
    if span_end - span_start > window:
        return False
    if index == len(fragments):
        return True
    length = len(fragments[index])
    low = span_end - window
    high = span_start + window - length
    for start in occurrences[index]:
        if start < low or start > high:
            continue
        next_start = min(span_start, start)
        next_end = max(span_end, start + length)
        if _place_fragments(fragments, occurrences, index + 1, next_start, next_end, window):
            return True
    return False


def _occurrences(source: str, needle: str) -> list[int]:
    found: list[int] = []
    start = 0
    while True:
        index = source.find(needle, start)
        if index < 0:
            return found
        found.append(index)
        start = index + 1


def _quantities(quote: str, schema_unit: str | None, as_int: bool) -> list[ConvertedValue]:
    found: list[ConvertedValue] = []
    for token in _tokens(quote):
        if token.unknown_unit:
            continue
        for reading in token.readings:
            converted = _convert_reading(reading, token.unit, schema_unit, as_int)
            if converted is not None:
                found.append(converted)
    return found


def _convert_reading(
    reading: float,
    unit: str | None,
    schema_unit: str | None,
    as_int: bool,
) -> ConvertedValue | None:
    if schema_unit is None:
        return measured_number(reading, as_int=as_int)
    try:
        return convert_unit(reading, unit or schema_unit, schema_unit, as_int=as_int)
    except UnitError:
        return None


def _tokens(text: str) -> list[_Token]:
    tokens: list[_Token] = []
    for match in _NUMBER.finditer(text):
        unit, unknown, span_end = _read_unit(text, match.end())
        tokens.append(
            _Token(
                start=match.start(),
                end=match.end(),
                readings=_readings(match.group(1)),
                unit=unit,
                unknown_unit=unknown,
                span_end=span_end,
            )
        )
    _apply_chain_units(text, tokens)
    _apply_label_units(text, tokens)
    return tokens


def _read_unit(text: str, index: int) -> tuple[str | None, bool, int]:
    """Return the canonical unit, whether an unknown unit was present, and the end index."""
    match = _UNIT_RE.match(text, index)
    if match:
        return _ALIAS_TO_UNIT[match.group(1)], False, match.end()
    tail = text[index:].lstrip(" ")
    # "x" and "×" join a dimension chain. They are not units.
    if tail.startswith("×") or (tail[:1] == "x" and not tail[1:2].isalpha()):
        return None, False, index
    word = re.match(r"\s*([^\W\d_]+)", text[index:])
    if word:
        return None, True, index + word.end()
    return None, False, index


def _apply_chain_units(text: str, tokens: list[_Token]) -> None:
    """Copy the unit after the last number of an x/× chain onto the earlier numbers."""
    start = 0
    for index in range(1, len(tokens) + 1):
        linked = False
        if index < len(tokens):
            gap = text[tokens[index - 1].span_end : tokens[index].start]
            linked = _CHAIN_GAP.fullmatch(gap) is not None
        if linked:
            continue
        chain = tokens[start:index]
        start = index
        unit = chain[-1].unit
        if unit is None:
            continue
        for token in chain[:-1]:
            if token.unit is None and not token.unknown_unit:
                token.unit = unit


def _apply_label_units(text: str, tokens: list[_Token]) -> None:
    """Copy a parenthetical unit before a colon onto the bare numbers that follow."""
    labels = list(_LABEL_RE.finditer(text))
    for index, label in enumerate(labels):
        unit = _ALIAS_TO_UNIT[label.group(1)]
        start = label.end()
        end = labels[index + 1].start() if index + 1 < len(labels) else len(text)
        for token in tokens:
            if start <= token.start < end and token.unit is None and not token.unknown_unit:
                token.unit = unit


def _readings(token: str) -> tuple[float, ...]:
    """Parse one numeric token. One separator plus three digits yields both readings."""
    if "." in token and "," in token:
        return (_mixed(token),)
    if "." not in token and "," not in token:
        return (float(token),)
    parts = token.split("." if "." in token else ",")
    if len(parts) == 2 and len(parts[1]) == 3 and all(part.isdigit() for part in parts):
        return (float(f"{parts[0]}.{parts[1]}"), float(parts[0] + parts[1]))
    groups_of_three = all(len(part) == 3 and part.isdigit() for part in parts[1:])
    if len(parts) > 2 and parts[0].isdigit() and groups_of_three:
        return (float("".join(parts)),)
    return (float(parts[0] + "." + "".join(parts[1:])),)


def _mixed(token: str) -> float:
    if token.rfind(".") > token.rfind(","):
        thousands, decimal = ",", "."
    else:
        thousands, decimal = ".", ","
    return float(token.replace(thousands, "").replace(decimal, "."))


def _within(extracted: float, expected: float) -> bool:
    if expected == 0:
        return extracted == 0
    difference = abs(Decimal(str(extracted)) - Decimal(str(expected)))
    return difference / abs(Decimal(str(expected))) <= _TOLERANCE
