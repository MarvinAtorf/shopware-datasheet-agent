"""Validated extraction plus the model usage for that call."""

from dataclasses import dataclass

from pydantic import BaseModel


@dataclass(frozen=True)
class ExtractionUsage:
    """Token counts and duration for one Messages API call. No prices."""

    model: str
    input_tokens: int
    output_tokens: int
    duration_seconds: float


@dataclass(frozen=True)
class ExtractionResult:
    """One validated extraction and the usage of the call that produced it."""

    extraction: BaseModel
    usage: ExtractionUsage
