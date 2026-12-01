"""Hand-maintained model prices. The source file is never written."""

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml


class PricingError(ValueError):
    """Raised when the pricing file is missing a model or a tier."""


@dataclass(frozen=True)
class Tier:
    max_input_tokens: int | None
    input_per_mtok: Decimal
    output_per_mtok: Decimal


@dataclass(frozen=True)
class ModelPrice:
    tiers: tuple[Tier, ...]


@dataclass(frozen=True)
class PriceList:
    source_url: str
    retrieved: str
    currency: str
    models: dict[str, ModelPrice]
    path: Path


def load_prices(path: Path) -> PriceList:
    """Read pricing.yaml. Does not modify the file."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise PricingError(f"Cannot read pricing file {path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise PricingError(f"Pricing file {path} is not valid YAML: {exc}") from exc
    if not isinstance(raw, dict):
        raise PricingError(f"Pricing file {path} must contain a mapping.")
    models_raw = raw.get("models")
    if not isinstance(models_raw, dict) or not models_raw:
        raise PricingError(f"Pricing file {path} is missing models.")
    models = {
        str(name): ModelPrice(tiers=_tiers(payload, path, str(name)))
        for name, payload in models_raw.items()
    }
    return PriceList(
        source_url=_text(raw.get("source_url"), path, "source_url"),
        retrieved=_retrieved(raw.get("retrieved"), path),
        currency=_text(raw.get("currency"), path, "currency"),
        models=models,
        path=path,
    )


def require_models(prices: PriceList, model_ids: set[str]) -> None:
    """Fail when an arm's model has no rates."""
    missing = sorted(model_ids - set(prices.models))
    if missing:
        joined = ", ".join(missing)
        raise PricingError(f"Pricing file {prices.path} is missing models: {joined}.")


def select_tier(model: ModelPrice, input_tokens: int) -> Tier:
    """Return the first tier whose limit covers this prompt.

    A null max_input_tokens means no upper limit. The whole request
    pays the selected tier.
    """
    for tier in model.tiers:
        if tier.max_input_tokens is None or input_tokens <= tier.max_input_tokens:
            return tier
    raise PricingError(
        f"No price tier covers {input_tokens} input tokens."
    )


def call_cost(
    prices: PriceList,
    model_id: str,
    input_tokens: int,
    output_tokens: int,
) -> Decimal:
    """USD (or the file's currency) for one call.

    output_tokens already includes thinking tokens. They are not added
    a second time.
    """
    if model_id not in prices.models:
        raise PricingError(f"Pricing file {prices.path} is missing model {model_id}.")
    tier = select_tier(prices.models[model_id], input_tokens)
    return (
        Decimal(input_tokens) * tier.input_per_mtok
        + Decimal(output_tokens) * tier.output_per_mtok
    ) / Decimal(1_000_000)


def prepare_prices(source: Path, run_dir: Path, model_ids: set[str]) -> PriceList:
    """Load rates and copy them into the run directory.

    An existing snapshot is reused so a resumed run keeps its prices.
    The source file is only read.
    """
    snapshot = run_dir / "pricing.yaml"
    if snapshot.is_file():
        prices = load_prices(snapshot)
        require_models(prices, model_ids)
        return prices
    prices = load_prices(source)
    require_models(prices, model_ids)
    run_dir.mkdir(parents=True, exist_ok=True)
    snapshot.write_bytes(source.read_bytes())
    return prices


def _tiers(payload: Any, path: Path, model_id: str) -> tuple[Tier, ...]:
    if not isinstance(payload, dict) or not isinstance(payload.get("tiers"), list):
        raise PricingError(f"Pricing file {path} model {model_id} needs a tier list.")
    tiers_raw = payload["tiers"]
    if not tiers_raw:
        raise PricingError(f"Pricing file {path} model {model_id} has no tiers.")
    tiers: list[Tier] = []
    for index, tier in enumerate(tiers_raw, start=1):
        if not isinstance(tier, dict):
            raise PricingError(
                f"Pricing file {path} model {model_id} tier {index} must be a mapping."
            )
        tiers.append(
            Tier(
                max_input_tokens=_limit(tier.get("max_input_tokens"), path, model_id),
                input_per_mtok=_rate(tier.get("input"), path, model_id, "input"),
                output_per_mtok=_rate(tier.get("output"), path, model_id, "output"),
            )
        )
    return tuple(tiers)


def _limit(value: Any, path: Path, model_id: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise PricingError(
            f"Pricing file {path} model {model_id} max_input_tokens "
            "must be a positive integer or null."
        )
    return value


def _rate(value: Any, path: Path, model_id: str, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PricingError(
            f"Pricing file {path} model {model_id} {name} must be a number."
        )
    return Decimal(str(value))


def _text(value: Any, path: Path, name: str) -> str:
    if isinstance(value, str) and value.strip():
        return value.strip()
    raise PricingError(f"Pricing file {path} {name} must be a non-empty string.")


def _retrieved(value: Any, path: Path) -> str:
    if isinstance(value, dt.datetime):
        return value.date().isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, str) and value.strip():
        return value.strip()
    raise PricingError(f"Pricing file {path} retrieved must be a date.")
