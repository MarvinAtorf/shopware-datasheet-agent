"""One stored extraction attempt."""

from dataclasses import asdict, dataclass
from typing import Any


@dataclass
class StoredRun:
    arm: str
    model: str
    document: str
    run: int
    ok: bool
    error_kind: str | None
    error: str | None
    values: dict[str, Any] | None
    evidence: dict[str, Any] | None
    input_tokens: int | None
    output_tokens: int | None
    thinking_tokens: int | None
    latency_seconds: float | None
    cost_usd: float | None

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_json(cls, row: dict[str, Any]) -> "StoredRun":
        missing = [name for name in _FIELDS if name not in row]
        if missing:
            joined = ", ".join(missing)
            raise ValueError(f"Result is missing {joined}.")
        error_kind = row["error_kind"]
        if error_kind not in {None, "api", "model"}:
            raise ValueError(f"Result error_kind {error_kind!r} is unknown.")
        return cls(
            arm=str(row["arm"]),
            model=str(row["model"]),
            document=str(row["document"]),
            run=int(row["run"]),
            ok=bool(row["ok"]),
            error_kind=error_kind,
            error=row["error"],
            values=row["values"],
            evidence=row["evidence"],
            input_tokens=_optional_int(row["input_tokens"]),
            output_tokens=_optional_int(row["output_tokens"]),
            thinking_tokens=_optional_int(row["thinking_tokens"]),
            latency_seconds=_optional_float(row["latency_seconds"]),
            cost_usd=_optional_float(row["cost_usd"]),
        )


_FIELDS = (
    "arm",
    "model",
    "document",
    "run",
    "ok",
    "error_kind",
    "error",
    "values",
    "evidence",
    "input_tokens",
    "output_tokens",
    "thinking_tokens",
    "latency_seconds",
    "cost_usd",
)


def _optional_int(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Result token count {value!r} is not an integer.")
    return value


def _optional_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"Result number {value!r} is not numeric.")
    return float(value)
