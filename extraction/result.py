"""Validated extraction plus the model usage for that call."""

from dataclasses import dataclass

from pydantic import BaseModel


@dataclass(frozen=True)
class ExtractionUsage:
    """Token counts and duration for one Messages API call. No prices.

    thinking_tokens is the subset of output_tokens spent on reasoning.
    Output billing already includes it.
    """

    model: str
    input_tokens: int
    output_tokens: int
    duration_seconds: float
    thinking_tokens: int = 0


@dataclass(frozen=True)
class ExtractionResult:
    """One validated extraction and the usage of the call that produced it."""

    extraction: BaseModel
    usage: ExtractionUsage
