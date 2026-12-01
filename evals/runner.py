"""Run arms against the gold set and write the report."""

import argparse
import json
import os
import sys
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from core.models import build_extraction_model
from core.schema import SchemaError, load_category_schema
from evals.arms import ARMS, Arm
from evals.gold import GoldDocument, GoldError, load_fewshot, load_gold
from evals.pricing import PriceList, PricingError, call_cost, prepare_prices
from evals.records import StoredRun
from evals.report import image_link, render_report, write_plots, write_review
from evals.score import evidence_issues, field_names, judgements_for, run_points_for, summarize
from extraction.anthropic import AnthropicClient, ExtractionError
from extraction.result import ExtractionResult, ExtractionUsage
from ingest.pdf import IngestError, extract_text

_DRY_OUTPUT_TOKENS = 800
_DRY_THINKING_TOKENS = 500
_DRY_LATENCY = {"sonnet": 1.0, "haiku": 0.35, "haiku-fewshot": 0.45}


class EvalError(RuntimeError):
    """Raised when the eval cannot run."""


class Layout:
    def __init__(
        self,
        run_dir: Path,
        report_md: Path,
        pareto_png: Path,
        runs_png: Path,
        review_csv: Path,
    ) -> None:
        self.run_dir = run_dir
        self.report_md = report_md
        self.pareto_png = pareto_png
        self.runs_png = runs_png
        self.review_csv = review_csv


def run_evaluation(
    *,
    root: Path,
    category: str,
    run_id: str,
    include_unreviewed: bool,
    dry_run: bool,
    runs: int = 3,
    client_factory: Callable[[str], Any] | None = None,
    rescore: bool = False,
) -> Path:
    """Score the category and return the report path.

    A dry run writes only under evals/results/<run-id>/.
    Rescore rebuilds the report from results already stored for run_id.
    """
    if runs < 1:
        raise EvalError("--runs must be at least 1.")
    if rescore and dry_run:
        raise EvalError("--rescore cannot be combined with --dry-run.")
    _check_run_id(run_id)
    root = root.resolve()
    try:
        schema = load_category_schema(root / "schemas" / f"{category}.yaml")
    except SchemaError as exc:
        raise EvalError(str(exc)) from exc
    if schema["category"] != category:
        raise EvalError(
            f"Schema category is {schema['category']!r}, expected {category!r}."
        )
    fewshot_dir = root / "evals" / category / "fewshot"
    fewshot_files = sorted(fewshot_dir.glob("*.json"))
    if len(fewshot_files) != 1:
        raise EvalError(f"{fewshot_dir} must contain exactly one few-shot JSON file.")
    fewshot = load_fewshot(fewshot_files[0], schema)
    gold = load_gold(root / "evals" / category / "gold", schema, fewshot.document)
    layout = _layout(root, category, run_id, dry_run)
    prices = prepare_prices(
        root / "evals" / "pricing.yaml",
        layout.run_dir,
        {arm.model for arm in ARMS},
    )
    scored = [document for document in gold if document.reviewed or include_unreviewed]
    unreviewed = [document for document in gold if not document.reviewed]
    results_path = layout.run_dir / "results.jsonl"
    if rescore and not results_path.is_file():
        raise EvalError(f"No results to rescore in {layout.run_dir}.")
    stored = _load_results(results_path)
    pending = _pending(scored, stored, runs)
    if rescore and pending:
        arm, document, run = pending[0]
        raise EvalError(
            f"Results for {run_id} are incomplete: "
            f"missing {arm.name} {document.document} run {run}."
        )
    if pending:
        if dry_run:
            _fill_dry_run(
                pending,
                stored,
                layout.run_dir / "results.jsonl",
                prices,
                root / "evals" / category / "pdfs",
            )
        else:
            _fill_live(
                pending,
                stored,
                layout.run_dir / "results.jsonl",
                prices,
                schema,
                root / "evals" / category / "pdfs",
                fewshot.document,
                fewshot.output,
                client_factory,
            )
    records = _ordered_records(scored, stored, runs)
    pdf_dir = root / "evals" / category / "pdfs"
    cache: dict[str, str] = {}
    sources = {
        document.document: _pdf_text(pdf_dir, document.document, cache)
        for document in scored
    }
    _write_outputs(
        layout=layout,
        schema=schema,
        scored=scored,
        unreviewed=unreviewed,
        records=records,
        prices=prices,
        sources=sources,
        dry_run=dry_run,
        preliminary=any(not document.reviewed for document in scored),
    )
    return layout.report_md


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run datasheet extraction evals.")
    parser.add_argument("--category", default="coffee_machine")
    parser.add_argument("--include-unreviewed", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--rescore", default=None, metavar="RUN_ID")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--root", type=Path, default=None)
    args = parser.parse_args(argv)
    root = args.root or Path(__file__).resolve().parents[1]
    if args.rescore and args.run_id and args.run_id != args.rescore:
        print("--rescore and --run-id name different runs.", file=sys.stderr)
        return 1
    run_id = args.rescore or args.run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    try:
        report = run_evaluation(
            root=root,
            category=args.category,
            run_id=run_id,
            include_unreviewed=args.include_unreviewed,
            dry_run=args.dry_run,
            runs=args.runs,
            rescore=args.rescore is not None,
        )
    except (EvalError, GoldError, PricingError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except ExtractionError as exc:
        if exc.kind != "fatal":
            raise
        print(str(exc), file=sys.stderr)
        return 1
    print(report)
    return 0


def _layout(root: Path, category: str, run_id: str, dry_run: bool) -> Layout:
    run_dir = root / "evals" / "results" / run_id
    if dry_run:
        return Layout(
            run_dir=run_dir,
            report_md=run_dir / "report.md",
            pareto_png=run_dir / "pareto.png",
            runs_png=run_dir / "runs.png",
            review_csv=run_dir / "review.csv",
        )
    return Layout(
        run_dir=run_dir,
        report_md=root / "evals" / "report.md",
        pareto_png=root / "evals" / "report" / "pareto.png",
        runs_png=root / "evals" / "report" / "runs.png",
        review_csv=root / "evals" / category / "review.csv",
    )


def _pending(
    scored: list[GoldDocument],
    stored: dict[tuple[str, str, int], StoredRun],
    runs: int,
) -> list[tuple[Arm, GoldDocument, int]]:
    pending: list[tuple[Arm, GoldDocument, int]] = []
    for arm in ARMS:
        for document in scored:
            for run in range(1, runs + 1):
                prior = stored.get((arm.name, document.document, run))
                if prior is not None and (prior.ok or prior.error_kind == "model"):
                    continue
                pending.append((arm, document, run))
    return pending


def _fill_dry_run(
    pending: list[tuple[Arm, GoldDocument, int]],
    stored: dict[tuple[str, str, int], StoredRun],
    jsonl_path: Path,
    prices: PriceList,
    pdf_dir: Path,
) -> None:
    texts: dict[str, str] = {}
    for arm, document, run in pending:
        text = _pdf_text(pdf_dir, document.document, texts)
        record = _synthetic_record(arm, document, run, prices, len(text))
        stored[(arm.name, document.document, run)] = record
        _append_result(jsonl_path, record)


def _fill_live(
    pending: list[tuple[Arm, GoldDocument, int]],
    stored: dict[tuple[str, str, int], StoredRun],
    jsonl_path: Path,
    prices: PriceList,
    schema: dict[str, Any],
    pdf_dir: Path,
    fewshot_document: str,
    fewshot_output: dict[str, Any],
    client_factory: Callable[[str], Any] | None,
) -> None:
    model_cls = build_extraction_model(schema)
    texts: dict[str, str] = {}
    clients: dict[str, Any] = {}
    try:
        for arm, document, run in pending:
            text = _pdf_text(pdf_dir, document.document, texts)
            example = None
            if arm.fewshot:
                example = (
                    _pdf_text(pdf_dir, fewshot_document, texts),
                    fewshot_output,
                )
            client = _client_for(clients, arm.model, client_factory)
            record = _live_record(
                arm,
                document.document,
                run,
                client,
                schema,
                text,
                model_cls,
                example,
                prices,
            )
            stored[(arm.name, document.document, run)] = record
            _append_result(jsonl_path, record)
    finally:
        for client in clients.values():
            close = getattr(client, "close", None)
            if close is not None:
                close()


def _live_record(
    arm: Arm,
    document: str,
    run: int,
    client: Any,
    schema: dict[str, Any],
    text: str,
    model_cls: type[BaseModel],
    example: tuple[str, dict[str, Any]] | None,
    prices: PriceList,
) -> StoredRun:
    try:
        result = client.extract(schema, text, model_cls, example)
    except ExtractionError as exc:
        if exc.kind == "fatal" or exc.kind not in {"api", "model"}:
            raise
        return _failed_record(arm, document, run, exc, prices)
    return _success_record(arm, document, run, result, prices)


def _success_record(
    arm: Arm,
    document: str,
    run: int,
    result: ExtractionResult,
    prices: PriceList,
) -> StoredRun:
    raw = result.extraction.model_dump()
    values = {name: field["value"] for name, field in raw.items()}
    evidence = {name: field["evidence"] for name, field in raw.items()}
    usage = result.usage
    return StoredRun(
        arm=arm.name,
        model=arm.model,
        document=document,
        run=run,
        ok=True,
        error_kind=None,
        error=None,
        values=values,
        evidence=evidence,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        thinking_tokens=usage.thinking_tokens,
        latency_seconds=usage.duration_seconds,
        cost_usd=_cost(prices, arm.model, usage),
    )


def _failed_record(
    arm: Arm,
    document: str,
    run: int,
    exc: ExtractionError,
    prices: PriceList,
) -> StoredRun:
    usage = exc.usage
    return StoredRun(
        arm=arm.name,
        model=arm.model,
        document=document,
        run=run,
        ok=False,
        error_kind=exc.kind,
        error=str(exc),
        values=None,
        evidence=None,
        input_tokens=None if usage is None else usage.input_tokens,
        output_tokens=None if usage is None else usage.output_tokens,
        thinking_tokens=None if usage is None else usage.thinking_tokens,
        latency_seconds=exc.latency_seconds,
        cost_usd=None if usage is None else _cost(prices, arm.model, usage),
    )


def _synthetic_record(
    arm: Arm,
    document: GoldDocument,
    run: int,
    prices: PriceList,
    characters: int,
) -> StoredRun:
    values = {name: field.value for name, field in document.fields.items()}
    evidence = {name: field.evidence for name, field in document.fields.items()}
    if arm.name == "haiku":
        values["model_name"] = "WRONG"
    elif arm.name == "haiku-fewshot":
        values["manufacturer"] = "WRONG"
    input_tokens = max(1, characters // 3)
    if arm.fewshot:
        input_tokens += 800
    usage = ExtractionUsage(
        model=arm.model,
        input_tokens=input_tokens,
        output_tokens=_DRY_OUTPUT_TOKENS,
        duration_seconds=(0.4 * _DRY_LATENCY[arm.name]) + (characters / 50_000),
        thinking_tokens=_DRY_THINKING_TOKENS,
    )
    return StoredRun(
        arm=arm.name,
        model=arm.model,
        document=document.document,
        run=run,
        ok=True,
        error_kind=None,
        error=None,
        values=values,
        evidence=evidence,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        thinking_tokens=usage.thinking_tokens,
        latency_seconds=usage.duration_seconds,
        cost_usd=_cost(prices, arm.model, usage),
    )


def _cost(prices: PriceList, model_id: str, usage: ExtractionUsage) -> float:
    amount = call_cost(prices, model_id, usage.input_tokens, usage.output_tokens)
    return float(amount)


def _write_outputs(
    *,
    layout: Layout,
    schema: dict[str, Any],
    scored: list[GoldDocument],
    unreviewed: list[GoldDocument],
    records: list[StoredRun],
    prices: PriceList,
    sources: dict[str, str],
    dry_run: bool,
    preliminary: bool,
) -> None:
    names = [arm.name for arm in ARMS]
    stats = summarize(names, scored, records, schema, sources)
    issues = evidence_issues(names, scored, records, schema, sources)
    points = run_points_for(scored, records, schema)
    write_plots(
        layout.pareto_png,
        layout.runs_png,
        stats,
        points,
        prices.currency,
        dry_run=dry_run,
        preliminary=preliminary,
    )
    scored_names = {document.document for document in scored}
    failures = [
        record
        for record in records
        if record.error_kind == "api" and record.document in scored_names
    ]
    winner = _winner(stats, allow=not dry_run and not unreviewed)
    if unreviewed:
        count = len(unreviewed)
        if count == 1:
            reason = "1 gold file is not reviewed"
        else:
            reason = f"{count} gold files are not reviewed"
    elif dry_run:
        reason = "dry run"
    else:
        reason = "no scored fields"
    text = render_report(
        stats=stats,
        field_names=field_names(schema),
        unreviewed_names=[document.path.name for document in unreviewed],
        preliminary=preliminary,
        dry_run=dry_run,
        winner=winner,
        no_winner_reason=reason,
        prices=prices,
        arm_models={arm.name: arm.model for arm in ARMS},
        api_failures=failures,
        hallucinations=issues.hallucinations,
        unsupported=issues.unsupported,
        pareto_image=image_link(layout.report_md, layout.pareto_png),
        runs_image=image_link(layout.report_md, layout.runs_png),
    )
    layout.report_md.parent.mkdir(parents=True, exist_ok=True)
    layout.report_md.write_text(text, encoding="utf-8")
    write_review(layout.review_csv, _disagreements(schema, scored, records, names))


def _winner(stats: list[Any], *, allow: bool) -> str | None:
    if not allow:
        return None
    candidates = [stat for stat in stats if stat.accuracy is not None]
    if not candidates:
        return None

    def sort_key(stat: Any) -> tuple[float, float, str]:
        cost = stat.cost_p50 if stat.cost_p50 is not None else float("inf")
        return (-stat.accuracy, cost, stat.arm)

    return min(candidates, key=sort_key).arm


def _disagreements(
    schema: dict[str, Any],
    scored: list[GoldDocument],
    records: list[StoredRun],
    arm_names: list[str],
) -> list[dict[str, str]]:
    by_document = {document.document: document for document in scored}
    order = {name: index for index, name in enumerate(arm_names)}
    rows: list[dict[str, str]] = []
    for record in records:
        gold = by_document.get(record.document)
        if gold is None:
            continue
        mode = "ok" if record.ok else "api" if record.error_kind == "api" else "model"
        for item in judgements_for(schema, gold, record.values, mode):
            if item.correct:
                continue
            rows.append(
                {
                    "arm": record.arm,
                    "document": record.document,
                    "run": str(record.run),
                    "field": item.name,
                    "gold": json.dumps(item.gold, ensure_ascii=False),
                    "predicted": json.dumps(item.predicted, ensure_ascii=False),
                    "classification": "",
                }
            )
    rows.sort(key=lambda row: (order[row["arm"]], row["document"], int(row["run"]), row["field"]))
    return rows


def _ordered_records(
    scored: list[GoldDocument],
    stored: dict[tuple[str, str, int], StoredRun],
    runs: int,
) -> list[StoredRun]:
    records: list[StoredRun] = []
    for arm in ARMS:
        for document in scored:
            for run in range(1, runs + 1):
                key = (arm.name, document.document, run)
                if key not in stored:
                    raise EvalError(f"Missing result for {arm.name} {document.document} run {run}.")
                records.append(stored[key])
    return records


def _client_for(
    clients: dict[str, Any],
    model: str,
    client_factory: Callable[[str], Any] | None,
) -> Any:
    if model not in clients:
        if client_factory is not None:
            clients[model] = client_factory(model)
        else:
            api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
            if not api_key:
                raise EvalError("ANTHROPIC_API_KEY is not set.")
            clients[model] = AnthropicClient(api_key, model=model)
    return clients[model]


def _pdf_text(pdf_dir: Path, document: str, cache: dict[str, str]) -> str:
    if document not in cache:
        path = pdf_dir / document
        if not path.is_file():
            raise EvalError(f"PDF {path} is missing.")
        try:
            cache[document] = extract_text(path)
        except IngestError as exc:
            raise EvalError(str(exc)) from exc
    return cache[document]


def _load_results(path: Path) -> dict[tuple[str, str, int], StoredRun]:
    latest: dict[tuple[str, str, int], StoredRun] = {}
    if not path.is_file():
        return latest
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            record = StoredRun.from_json(json.loads(line))
        except (json.JSONDecodeError, ValueError, TypeError) as exc:
            raise EvalError(f"{path} line {line_number} is invalid: {exc}") from exc
        latest[(record.arm, record.document, record.run)] = record
    return latest


def _append_result(path: Path, record: StoredRun) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record.to_json(), ensure_ascii=False) + "\n")


def _check_run_id(run_id: str) -> None:
    if not run_id or run_id in {".", ".."} or "/" in run_id or "\\" in run_id:
        raise EvalError(f"Run id {run_id!r} is not a single path segment.")


if __name__ == "__main__":
    raise SystemExit(main())
