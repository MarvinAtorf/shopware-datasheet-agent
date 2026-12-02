"""Validated extraction plus the model usage for that call."""

from dataclasses import dataclass
from decimal import Decimal

from pydantic import BaseModel


@dataclass(frozen=True)
class ExtractionUsage:
    """Token counts and duration for one model call.

    thinking_tokens is the subset of output_tokens spent on reasoning.
    Output billing already includes it. billed_eur is the EUR amount
    reported by the provider, when the response includes one.
    """

    model: str
    input_tokens: int
    output_tokens: int
    duration_seconds: float
    thinking_tokens: int = 0
    billed_eur: Decimal | None = None


@dataclass(frozen=True)
class ExtractionResult:
    """One validated extraction and the usage of the call that produced it."""

    extraction: BaseModel
    usage: ExtractionUsage
