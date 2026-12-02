"""Eval arms. Each arm is one model and one prompt.

Melious arms are listed cheapest first. The runner calls arms in this
order inside each run, so a balance failure still leaves a finished
pass on the cheaper models.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Arm:
    name: str
    model: str
    fewshot: bool
    provider: str = "anthropic"


ARMS: tuple[Arm, ...] = (
    Arm("sonnet", "claude-sonnet-5-5", False, "anthropic"),
    Arm("haiku", "claude-haiku-5-5", False, "anthropic"),
    Arm("haiku-fewshot", "claude-haiku-5-5", True, "anthropic"),
    Arm("gemma-4-31b", "gemma-4-31b", False, "melious"),
    Arm("deepseek-v4-flash", "deepseek-v4-flash-0731", False, "melious"),
    Arm("mistral-small-4", "mistral-small-4-119b-instruct", False, "melious"),
)
