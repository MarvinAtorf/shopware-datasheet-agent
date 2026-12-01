"""Score extraction results against gold labels."""

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

from evals.gold import GoldDocument
from evals.pareto import ParetoPoint
from evals.records import StoredRun
from extraction.evidence import normalize_for_evidence, number_in_source, quote_in_source

_APOSTROPHES = str.maketrans({"\u2019": "'", "\u2018": "'"})
_WHITESPACE = re.compile(r"\s+")
_TOLERANCE = Decimal("0.02")
_MODEL_FAILURE = ("model-failure",)

Mode = Literal["ok", "model", "api"]


@dataclass(frozen=True)
class FieldJudgement:
    name: str
    correct: bool
    gold: Any
    predicted: Any


@dataclass(frozen=True)
class Hallucination:
    arm: str
    document: str
    run: int
    field: str
    value: Any


@dataclass(frozen=True)
class EvidenceIssues:
    unsupported: list[Hallucination]
    hallucinations: list[Hallucination]


@dataclass
class ArmStats:
    arm: str
    parse_rate: float | None
    accuracy: float | None
    hallucination_rate: float | None
    unsupported_evidence_rate: float | None
    cost_p50: float | None
    cost_p95: float | None
    latency_p50: float | None
    latency_p95: float | None
    stability: float | None
    field_accuracy: dict[str, float | None]


@dataclass(frozen=True)
class RunPoint:
    arm: str
    document: str
    run: int
    latency_seconds: float
    accuracy: float


def normalize_string(value: str) -> str:
    """NFKC, apostrophes, collapsed whitespace, and casefold."""
    text = unicodedata.normalize("NFKC", value).translate(_APOSTROPHES)
    text = _WHITESPACE.sub(" ", text).strip()
    return text.casefold()


def numbers_match(predicted: int | float, gold: int | float) -> bool:
    """True when predicted is within ±2 % of gold. Gold 0 matches only 0."""
    pred = Decimal(str(predicted))
    expected = Decimal(str(gold))
    if expected == 0:
        return pred == 0
    return abs(pred - expected) <= _TOLERANCE * abs(expected)


def values_match(schema_type: str, predicted: Any, gold: Any) -> bool:
    """Compare one field. Null matches only null."""
    if gold is None or predicted is None:
        return gold is None and predicted is None
    if schema_type == "bool":
        return isinstance(predicted, bool) and isinstance(gold, bool) and predicted is gold
    if schema_type == "str":
        if not isinstance(predicted, str) or not isinstance(gold, str):
            return False
        return normalize_string(predicted) == normalize_string(gold)
    if schema_type in {"int", "float"}:
        if isinstance(predicted, bool) or isinstance(gold, bool):
            return False
        if not isinstance(predicted, (int, float)) or not isinstance(gold, (int, float)):
            return False
        return numbers_match(predicted, gold)
    return False


def field_names(schema: dict[str, Any]) -> list[str]:
    """Schema fields that are scored. description is excluded."""
    return [field["name"] for field in schema["fields"] if field["name"] != "description"]


def judgements_for(
    schema: dict[str, Any],
    gold: GoldDocument,
    values: dict[str, Any] | None,
    mode: Mode,
) -> list[FieldJudgement]:
    """Scored fields for one document run. API failures contribute nothing."""
    if mode == "api":
        return []
    types = {field["name"]: field["type"] for field in schema["fields"]}
    found: list[FieldJudgement] = []
    for name in field_names(schema):
        if name in gold.uncertain_fields:
            continue
        gold_value = gold.fields[name].value
        if mode == "model" or values is None or name not in values:
            found.append(FieldJudgement(name, False, gold_value, None))
            continue
        predicted = values[name]
        found.append(
            FieldJudgement(
                name,
                values_match(types[name], predicted, gold_value),
                gold_value,
                predicted,
            )
        )
    return found


def summarize(
    arm_names: list[str],
    documents: list[GoldDocument],
    records: list[StoredRun],
    schema: dict[str, Any],
    sources: dict[str, str],
) -> list[ArmStats]:
    """Gate metrics for each arm, in the given arm order."""
    by_document = {document.document: document for document in documents}
    names = field_names(schema)
    issues = evidence_issues(arm_names, documents, records, schema, sources)
    stats: list[ArmStats] = []
    for arm in arm_names:
        arm_records = [record for record in records if record.arm == arm]
        judged = _judgements(schema, by_document, arm_records)
        slots = _hallucination_slots(arm, by_document, arm_records, names)
        hits = sum(1 for item in issues.hallucinations if item.arm == arm)
        unsupported = sum(1 for item in issues.unsupported if item.arm == arm)
        stats.append(
            ArmStats(
                arm=arm,
                parse_rate=_parse_rate(arm_records),
                accuracy=_ratio([item.correct for item in judged]),
                hallucination_rate=None if slots == 0 else hits / slots,
                unsupported_evidence_rate=None if slots == 0 else unsupported / slots,
                cost_p50=_percentile(
                    [record.cost_usd for record in arm_records if record.ok and record.cost_usd is not None],
                    50,
                ),
                cost_p95=_percentile(
                    [record.cost_usd for record in arm_records if record.ok and record.cost_usd is not None],
                    95,
                ),
                latency_p50=_percentile(
                    [
                        record.latency_seconds
                        for record in arm_records
                        if record.ok and record.latency_seconds is not None
                    ],
                    50,
                ),
                latency_p95=_percentile(
                    [
                        record.latency_seconds
                        for record in arm_records
                        if record.ok and record.latency_seconds is not None
                    ],
                    95,
                ),
                stability=_stability(schema, by_document, arm_records),
                field_accuracy=_per_field(names, judged),
            )
        )
    return stats


def evidence_issues(
    arm_names: list[str],
    documents: list[GoldDocument],
    records: list[StoredRun],
    schema: dict[str, Any],
    sources: dict[str, str],
) -> EvidenceIssues:
    """Unsupported quotes, and the subset whose value is not confirmed.

    Every field except description is eligible, including uncertain fields.
    API and model failures contribute nothing. A scored field is confirmed
    when it matches gold. An uncertain field is confirmed when its value
    occurs in the source.
    """
    by_document = {document.document: document for document in documents}
    fields = {field["name"]: field for field in schema["fields"]}
    names = field_names(schema)
    order = {name: index for index, name in enumerate(arm_names)}
    field_order = {name: index for index, name in enumerate(names)}
    normalized = {
        document: normalize_for_evidence(sources.get(document, ""))
        for document in by_document
    }
    unsupported: list[Hallucination] = []
    hallucinated: list[Hallucination] = []
    for record in records:
        gold = by_document.get(record.document)
        if gold is None or not record.ok:
            continue
        values = record.values or {}
        source = normalized[record.document]
        for name in names:
            value = values.get(name)
            if value is None:
                continue
            if quote_in_source(_evidence_text(record, name), source):
                continue
            item = Hallucination(
                arm=record.arm,
                document=record.document,
                run=record.run,
                field=name,
                value=value,
            )
            unsupported.append(item)
            if not _value_confirmed(fields[name], gold, name, value, source):
                hallucinated.append(item)
    key = lambda item: (
        order.get(item.arm, len(order)),
        item.document,
        item.run,
        field_order.get(item.field, len(field_order)),
    )
    unsupported.sort(key=key)
    hallucinated.sort(key=key)
    return EvidenceIssues(unsupported=unsupported, hallucinations=hallucinated)


def run_points_for(
    documents: list[GoldDocument],
    records: list[StoredRun],
    schema: dict[str, Any],
) -> list[RunPoint]:
    """One point per successful document run. API and model failures are omitted."""
    by_document = {document.document: document for document in documents}
    points: list[RunPoint] = []
    for record in records:
        if not record.ok or record.latency_seconds is None:
            continue
        gold = by_document.get(record.document)
        if gold is None:
            continue
        judged = judgements_for(schema, gold, record.values, "ok")
        accuracy = _ratio([item.correct for item in judged])
        if accuracy is None:
            continue
        points.append(
            RunPoint(
                arm=record.arm,
                document=record.document,
                run=record.run,
                latency_seconds=record.latency_seconds,
                accuracy=accuracy,
            )
        )
    return points


def pareto_points(stats: list[ArmStats]) -> list[ParetoPoint]:
    points: list[ParetoPoint] = []
    for stat in stats:
        if stat.accuracy is None or stat.cost_p50 is None or stat.cost_p50 <= 0:
            continue
        points.append(ParetoPoint(stat.arm, stat.accuracy, stat.cost_p50))
    return points


def nearest_rank(values: list[float], percent: float) -> float:
    """Nearest-rank percentile. percent is 50 or 95."""
    ordered = sorted(values)
    rank = math.ceil(percent / 100 * len(ordered))
    rank = min(max(rank, 1), len(ordered))
    return ordered[rank - 1]


def _percentile(values: list[float], percent: float) -> float | None:
    if not values:
        return None
    return nearest_rank(values, percent)


def _hallucination_slots(
    arm: str,
    by_document: dict[str, GoldDocument],
    records: list[StoredRun],
    names: list[str],
) -> int:
    return sum(
        len(names)
        for record in records
        if record.arm == arm and record.ok and record.document in by_document
    )


def _value_confirmed(
    field: dict[str, Any],
    gold: GoldDocument,
    name: str,
    value: Any,
    normalized_source: str,
) -> bool:
    if name not in gold.uncertain_fields:
        return values_match(field["type"], value, gold.fields[name].value)
    return _value_in_source(field, value, normalized_source)


def _value_in_source(field: dict[str, Any], value: Any, normalized_source: str) -> bool:
    schema_type = field["type"]
    if schema_type == "str":
        if not isinstance(value, str):
            return False
        text = normalize_for_evidence(value)
        return bool(text) and text in normalized_source
    if schema_type == "bool":
        if not isinstance(value, bool):
            return False
        word = "true" if value else "false"
        return word in normalized_source
    if schema_type in {"int", "float"}:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
        return number_in_source(value, schema_type, field.get("unit"), normalized_source)
    return False


def _evidence_text(record: StoredRun, name: str) -> str:
    if record.evidence is None:
        return ""
    raw = record.evidence.get(name, "")
    if not isinstance(raw, str):
        return ""
    return raw


def _parse_rate(records: list[StoredRun]) -> float | None:
    relevant = [record for record in records if record.error_kind != "api"]
    if not relevant:
        return None
    return sum(1 for record in relevant if record.ok) / len(relevant)


def _ratio(flags: list[bool]) -> float | None:
    if not flags:
        return None
    return sum(1 for flag in flags if flag) / len(flags)


def _per_field(names: list[str], judged: list[FieldJudgement]) -> dict[str, float | None]:
    grouped: dict[str, list[bool]] = {name: [] for name in names}
    for item in judged:
        grouped.setdefault(item.name, []).append(item.correct)
    return {name: _ratio(grouped.get(name, [])) for name in names}


def _judgements(
    schema: dict[str, Any],
    by_document: dict[str, GoldDocument],
    records: list[StoredRun],
) -> list[FieldJudgement]:
    found: list[FieldJudgement] = []
    for record in records:
        gold = by_document.get(record.document)
        if gold is None:
            continue
        found.extend(judgements_for(schema, gold, record.values, _mode(record)))
    return found


def _stability(
    schema: dict[str, Any],
    by_document: dict[str, GoldDocument],
    records: list[StoredRun],
) -> float | None:
    types = {field["name"]: field["type"] for field in schema["fields"]}
    ratios: list[float] = []
    for document, gold in by_document.items():
        votes_by_run = [
            record
            for record in records
            if record.document == document and record.error_kind != "api"
        ]
        if not votes_by_run:
            continue
        ordered = sorted(votes_by_run, key=lambda record: record.run)
        for name in field_names(schema):
            if name in gold.uncertain_fields:
                continue
            votes = [_vote(types[name], record, name) for record in ordered]
            winner, winner_count = Counter(votes).most_common(1)[0]
            ratios.append(winner_count / len(votes))
    return _ratio_float(ratios)


def _vote(schema_type: str, record: StoredRun, name: str) -> tuple[Any, ...]:
    if not record.ok or record.values is None or name not in record.values:
        return _MODEL_FAILURE
    value = record.values[name]
    if value is None:
        return ("null",)
    if schema_type == "bool":
        return ("bool", value) if isinstance(value, bool) else ("bad", repr(value))
    if schema_type == "str":
        if not isinstance(value, str):
            return ("bad", repr(value))
        return ("str", normalize_string(value))
    if schema_type in {"int", "float"}:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return ("bad", repr(value))
        return ("num", Decimal(str(value)))
    return ("bad", repr(value))


def _mode(record: StoredRun) -> Mode:
    if record.ok:
        return "ok"
    if record.error_kind == "api":
        return "api"
    return "model"


def _ratio_float(values: list[float]) -> float | None:
    if not values:
        return None
    return sum(values) / len(values)
