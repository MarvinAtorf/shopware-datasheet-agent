"""Eval arms. Each arm is one model and one prompt."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Arm:
    name: str
    model: str
    fewshot: bool


ARMS: tuple[Arm, ...] = (
    Arm("sonnet", "claude-sonnet-5-5", False),
    Arm("haiku", "claude-haiku-5-5", False),
    Arm("haiku-fewshot", "claude-haiku-5-5", True),
)
