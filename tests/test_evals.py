"""Eval scoring, prices, resume, and the dry-run report. No live API calls."""

import json
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
import respx

from core.models import build_extraction_model
from core.schema import load_category_schema
from evals.arms import Arm
from evals.gold import (
    DRAFT_LABEL,
    REVIEWED_LABEL,
    GoldDocument,
    GoldError,
    GoldField,
    load_fewshot,
    load_gold,
)
from evals.pareto import ParetoPoint, pareto_front
from evals.pricing import PricingError, call_cost, load_prices, native_cost, select_tier
from evals.records import StoredRun
from evals.report import _latency_points, _marker, render_report, write_plots, write_review
from evals.runner import EvalError, EvalOutput, _winner, main, run_evaluation
from evals.score import ArmStats, evidence_issues, judgements_for, summarize, values_match
from extraction.anthropic import API_URL, AnthropicClient, ExtractionError
from extraction.prompt import build_prompt
from extraction.result import ExtractionResult, ExtractionUsage

REPO = Path(__file__).resolve().parents[1]

WIDGET_SCHEMA = """
category: widget
label: Widget
fields:
  - name: weight_grams
    type: int
    unit: g
    description: Weight
"""

PRICES = """
source_url: https://example.test/pricing
retrieved: 2026-12-01
currency: USD
models:
  claude-sonnet-5-5:
    tiers:
      - max_input_tokens: null
        input: 2
        output: 10
  claude-haiku-5-5:
    tiers:
      - max_input_tokens: 100000
        input: 0.10
        output: 0.50
      - max_input_tokens: null
        input: 0.50
        output: 2.50
  gemma-4-31b:
    tiers:
      - max_input_tokens: null
        input: 0.10
        output: 0.30
  deepseek-v4-flash-0731:
    tiers:
      - max_input_tokens: null
        input: 0.10
        output: 0.25
  mistral-small-4-119b-instruct:
    tiers:
      - max_input_tokens: null
        input: 0.20
        output: 0.70
"""

EUR_PRICES = """
source_url: https://example.test/pricing
retrieved: 2026-12-01
currency: USD
fx:
  eur_usd: "1.0907"
  source: ECB euro reference rate
  source_url: https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/eurofxref-graph-usd.en.html
  retrieved: 2026-12-02
melious:
  source_url: https://api.melious.ai/v1/models?include_meta=true
  retrieved: 2026-12-02
  currency: EUR
  models:
    gemma-4-31b:
      tiers:
        - max_input_tokens: null
          input: 0.10
          output: 0.30
models:
  claude-sonnet-5-5:
    tiers:
      - max_input_tokens: null
        input: 2
        output: 10
"""

_ORDER_ARMS = (
    Arm("sonnet", "claude-sonnet-5-5", False, "anthropic"),
    Arm("gemma-4-31b", "gemma-4-31b", False, "melious"),
    Arm("deepseek-v4-flash", "deepseek-v4-flash-0731", False, "melious"),
    Arm("mistral-small-4", "mistral-small-4-119b-instruct", False, "melious"),
)

SCHEMA = {
    "category": "widget",
    "fields": [
        {"name": "weight_grams", "type": "int"},
        {"name": "manufacturer", "type": "str"},
        {"name": "model_name", "type": "str"},
        {"name": "description", "type": "str"},
    ],
}


def test_strings_fold_apostrophes_and_numbers_use_two_percent() -> None:
    curly = "De\u2019Longhi"
    opening = "De\u2018Longhi"
    assert values_match("str", curly, "De'Longhi")
    assert values_match("str", opening, "de'longhi")
    assert values_match("str", "A  B", "a b")
    assert not values_match("str", "DeLonghi", "De'Longhi")
    assert values_match("int", 102, 100)
    assert not values_match("int", 103, 100)
    assert values_match("float", 0, 0)
    assert values_match("float", 0.0, 0)
    assert not values_match("int", 1, 0)
    assert values_match("str", None, None)
    assert not values_match("str", "", None)
    assert not values_match("int", 0, None)
    assert not values_match("str", None, "x")
    assert values_match("bool", True, True)
    assert not values_match("bool", False, True)
    assert not values_match("bool", 1, True)


def test_uncertain_fields_and_description_are_not_scored() -> None:
    gold = _gold(uncertain={"manufacturer": "logo only"})
    judged = judgements_for(
        SCHEMA,
        gold,
        {
            "weight_grams": 102,
            "manufacturer": "Other",
            "model_name": "w1",
            "description": "different",
        },
        "ok",
    )

    assert [item.name for item in judged] == ["weight_grams", "model_name"]
    assert all(item.correct for item in judged)


def test_unreviewed_gold_is_listed_and_scored_only_when_requested(tmp_path: Path) -> None:
    pytest.importorskip("matplotlib")
    root = _build_tree(tmp_path / "off", reviewed=False)
    report = _read_report(
        run_evaluation(
            root=root,
            category="widget",
            run_id="off",
            include_unreviewed=False,
            dry_run=True,
            client_factory=_forbid_client,
        ).report
    )

    assert "widget.json" in report
    assert "preliminary" not in report.lower()
    assert "cost p50 (USD)" in report
    assert "cost p95 (USD)" in report
    assert "latency p50 (s)" in report
    assert "latency p95 (s)" in report
    assert "cheaper" not in report
    assert _field_row(report, "model_name") == ["model_name", "—", "—", "—", "—", "—", "—"]

    flagged = tmp_path / "on"
    root = _build_tree(flagged, reviewed=False)
    report = _read_report(
        run_evaluation(
            root=root,
            category="widget",
            run_id="on",
            include_unreviewed=True,
            dry_run=True,
            client_factory=_forbid_client,
        ).report
    )

    assert "preliminary" in report.lower()
    assert "× cheaper" in report
    assert _field_row(report, "haiku")[-1].endswith("× cheaper)")
    assert _field_row(report, "model_name") == [
        "model_name",
        "1.000",
        "0.000",
        "1.000",
        "1.000",
        "1.000",
        "1.000",
    ]
    assert _field_row(report, "manufacturer") == [
        "manufacturer",
        "1.000",
        "1.000",
        "0.000",
        "1.000",
        "1.000",
        "1.000",
    ]
    assert "| description |" not in report


def test_fewshot_document_in_gold_fails_before_results(tmp_path: Path) -> None:
    root = _build_tree(
        tmp_path,
        document="delonghi_esam3000b.pdf",
        fewshot_document="delonghi_esam3000b.pdf",
    )

    with pytest.raises(GoldError, match="delonghi_esam3000b.pdf"):
        run_evaluation(
            root=root,
            category="widget",
            run_id="leak",
            include_unreviewed=True,
            dry_run=True,
        )

    assert not (root / "evals" / "results").exists()


def test_pareto_front_drops_dominated_points() -> None:
    front = pareto_front(
        [
            ParetoPoint("cheap", 0.4, 1),
            ParetoPoint("good", 0.9, 5),
            ParetoPoint("mid", 0.4, 5),
        ]
    )

    assert [point.arm for point in front] == ["cheap", "good"]


def test_cost_bills_output_tokens_once_and_selects_the_tier(tmp_path: Path) -> None:
    prices = load_prices(_write_prices(tmp_path / "pricing.yaml"))
    billed = call_cost(prices, "claude-sonnet-5-5", 1000, 348)
    expected = (Decimal(1000) * Decimal(2) + Decimal(348) * Decimal(10)) / Decimal(1_000_000)
    doubled = (Decimal(1000) * Decimal(2) + Decimal(348 + 312) * Decimal(10)) / Decimal(1_000_000)

    assert billed == expected
    assert billed != doubled
    haiku = prices.models["claude-haiku-5-5"]
    assert select_tier(haiku, 100_000) == haiku.tiers[0]
    assert select_tier(haiku, 100_001) == haiku.tiers[1]
    assert call_cost(prices, "claude-haiku-5-5", 100_000, 10) < call_cost(
        prices, "claude-haiku-5-5", 100_001, 10
    )


def test_missing_model_fails_before_results_are_written(tmp_path: Path) -> None:
    root = _build_tree(tmp_path, pricing=PRICES.replace("claude-haiku-5-5", "claude-missing"))

    with pytest.raises(PricingError, match="claude-haiku-5-5"):
        run_evaluation(
            root=root,
            category="widget",
            run_id="prices",
            include_unreviewed=True,
            dry_run=True,
        )

    results = root / "evals" / "results"
    assert not results.exists() or list(results.rglob("results.jsonl")) == []


def test_resume_reruns_api_failures_and_skips_ok_and_model(tmp_path: Path) -> None:
    pytest.importorskip("matplotlib")
    root = _build_tree(tmp_path, reviewed=True)
    run_dir = root / "evals" / "results" / "resume"
    run_dir.mkdir(parents=True)
    document = "widget.pdf"
    seeded = [
        _stored("sonnet", document, 1, ok=True, values=_values(100), cost_usd=0.01),
        _stored("sonnet", document, 2, ok=False, error_kind="model", error="schema"),
        _stored("sonnet", document, 3, ok=False, error_kind="api", error="overloaded"),
    ]
    jsonl = run_dir / "results.jsonl"
    jsonl.write_text(
        "".join(json.dumps(record.to_json()) + "\n" for record in seeded),
        encoding="utf-8",
    )
    counts: dict[str, int] = {}

    run_evaluation(
        root=root,
        category="widget",
        run_id="resume",
        include_unreviewed=False,
        dry_run=False,
        runs=3,
        client_factory=lambda model: _Recorder(model, counts),
    )

    assert counts["claude-sonnet-5-5"] == 1
    assert counts["claude-haiku-5-5"] == 6
    rows = [json.loads(line) for line in jsonl.read_text(encoding="utf-8").splitlines()]
    sonnet = [row for row in rows if row["arm"] == "sonnet"]
    assert [row["run"] for row in sonnet if row["run"] == 1] == [1]
    assert [row for row in sonnet if row["run"] == 3][-1]["ok"] is True


def test_gate_report_counts_model_failures_and_lists_api_failures(tmp_path: Path) -> None:
    prices = load_prices(_write_prices(tmp_path / "pricing.yaml"))
    gold = _gold()
    records = [
        _stored("sonnet", gold.document, 1, ok=True, values=_values(100)),
        _stored("sonnet", gold.document, 2, ok=True, values=_values(100)),
        _stored("sonnet", gold.document, 3, ok=False, error_kind="model", error="no tool call"),
        _stored("sonnet", gold.document, 4, ok=False, error_kind="api", error="overloaded"),
    ]
    stats = summarize(["sonnet", "haiku"], [gold], records, SCHEMA, {})

    assert stats[0].parse_rate == pytest.approx(2 / 3)
    assert stats[1].parse_rate is None
    text = render_report(
        stats=stats,
        field_names=["weight_grams", "manufacturer", "model_name"],
        unreviewed_names=[],
        preliminary=False,
        dry_run=False,
        winner="sonnet",
        no_winner_reason=None,
        prices=prices,
        arm_models={"sonnet": "claude-sonnet-5-5", "haiku": "claude-haiku-5-5"},
        api_failures=[records[3]],
        hallucinations=[],
        unsupported=[],
        pareto_image=None,
        runs_image=None,
    )

    assert "0.667" in text
    assert "overloaded" in text
    assert "cost p50 (USD)" in text
    assert "cost p95 (USD)" in text
    assert "latency p50 (s)" in text
    assert "latency p95 (s)" in text
    assert _field_row(text, "sonnet")[-1] == "—"
    assert "| field | sonnet | haiku |" in text
    assert "| weight_grams |" in text
    assert "| manufacturer |" in text
    assert "| model_name |" in text
    assert "| description |" not in text


def test_hallucination_rate_includes_uncertain_fields_and_skips_description(
    tmp_path: Path,
) -> None:
    gold = _gold(uncertain={"manufacturer": "logo only"})
    source = "Weight: 100 g. Model W1."
    supported = _stored(
        "sonnet",
        gold.document,
        1,
        ok=True,
        values={
            "weight_grams": 999,
            "manufacturer": None,
            "model_name": "W1",
            "description": "Generated without a quote.",
        },
        evidence={
            "weight_grams": "100 g",
            "manufacturer": "",
            "model_name": "W1",
            "description": "",
        },
    )
    leaked = _stored(
        "sonnet",
        gold.document,
        2,
        ok=True,
        values={
            "weight_grams": None,
            "manufacturer": "Siemens",
            "model_name": "W1",
            "description": "Still generated.",
        },
        evidence={
            "weight_grams": "",
            "manufacturer": "",
            "model_name": "not in the sheet",
            "description": "",
        },
    )
    failed = _stored(
        "sonnet",
        gold.document,
        3,
        ok=False,
        error_kind="model",
        error="no tool call",
    )
    records = [supported, leaked, failed]
    issues = evidence_issues(["sonnet"], [gold], records, SCHEMA, {gold.document: source})

    assert [(item.run, item.field, item.value) for item in issues.hallucinations] == [
        (2, "manufacturer", "Siemens"),
    ]
    assert [(item.run, item.field, item.value) for item in issues.unsupported] == [
        (2, "manufacturer", "Siemens"),
        (2, "model_name", "W1"),
    ]
    stats = summarize(["sonnet", "haiku"], [gold], records, SCHEMA, {gold.document: source})
    assert stats[0].hallucination_rate == pytest.approx(1 / 6)
    assert stats[0].unsupported_evidence_rate == pytest.approx(2 / 6)
    assert stats[1].hallucination_rate is None
    assert stats[1].unsupported_evidence_rate is None
    text = render_report(
        stats=stats,
        field_names=["weight_grams", "manufacturer", "model_name"],
        unreviewed_names=[],
        preliminary=False,
        dry_run=False,
        winner=None,
        no_winner_reason="not reviewed",
        prices=load_prices(_write_prices(tmp_path / "pricing.yaml")),
        arm_models={"sonnet": "claude-sonnet-5-5", "haiku": "claude-haiku-5-5"},
        api_failures=[],
        hallucinations=issues.hallucinations,
        unsupported=issues.unsupported,
        pareto_image=None,
        runs_image=None,
    )
    assert "hallucination rate" in text
    assert "unsupported evidence" in text
    assert _field_row(text, "sonnet")[3] == "0.167"
    assert _field_row(text, "sonnet")[4] == "0.333"
    hallucinations_only = text.split("## Hallucinations", 1)[1].split("## Unsupported evidence", 1)[0]
    assert "Siemens" in hallucinations_only
    assert "model_name" not in hallucinations_only
    assert '| sonnet | widget.pdf | 2 | model_name | "W1" |' in text
    assert "| description |" not in text


def test_uncertain_number_in_the_source_is_not_a_hallucination() -> None:
    gold = _gold(uncertain={"weight_grams": "unlabelled"})
    record = _stored(
        "sonnet",
        gold.document,
        1,
        ok=True,
        values={"weight_grams": 100, "manufacturer": None, "model_name": None},
        evidence={"weight_grams": "", "manufacturer": "", "model_name": ""},
    )
    invented = _stored(
        "sonnet",
        gold.document,
        2,
        ok=True,
        values={"weight_grams": 250, "manufacturer": None, "model_name": None},
        evidence={"weight_grams": "", "manufacturer": "", "model_name": ""},
    )
    source = {gold.document: "Weight: 100 g."}

    confirmed = evidence_issues(["sonnet"], [gold], [record], SCHEMA, source)
    missing = evidence_issues(["sonnet"], [gold], [invented], SCHEMA, source)

    assert confirmed.hallucinations == []
    assert [item.field for item in confirmed.unsupported] == ["weight_grams"]
    assert [(item.run, item.field, item.value) for item in missing.hallucinations] == [
        (2, "weight_grams", 250),
    ]


def test_rescore_rebuilds_the_report_without_calling_a_model(tmp_path: Path) -> None:
    pytest.importorskip("matplotlib")
    root = _build_tree(tmp_path, reviewed=True)
    run_evaluation(
        root=root,
        category="widget",
        run_id="kept",
        include_unreviewed=True,
        dry_run=True,
        client_factory=_forbid_client,
    )
    jsonl = root / "evals" / "results" / "kept" / "results.jsonl"
    before = jsonl.read_bytes()

    report = run_evaluation(
        root=root,
        category="widget",
        run_id="kept",
        include_unreviewed=True,
        dry_run=False,
        rescore=True,
        client_factory=_forbid_client,
    ).report

    assert jsonl.read_bytes() == before
    assert report == root / "evals" / "report.md"
    text = report.read_text(encoding="utf-8")
    assert "hallucination rate" in text
    assert "unsupported evidence" in text


def test_rescore_rejects_a_missing_or_incomplete_run(tmp_path: Path) -> None:
    pytest.importorskip("matplotlib")
    root = _build_tree(tmp_path, reviewed=True)
    with pytest.raises(EvalError, match="No results"):
        run_evaluation(
            root=root,
            category="widget",
            run_id="missing",
            include_unreviewed=True,
            dry_run=False,
            rescore=True,
            client_factory=_forbid_client,
        )

    run_evaluation(
        root=root,
        category="widget",
        run_id="partial",
        include_unreviewed=True,
        dry_run=True,
        runs=1,
        client_factory=_forbid_client,
    )
    with pytest.raises(EvalError, match="incomplete"):
        run_evaluation(
            root=root,
            category="widget",
            run_id="partial",
            include_unreviewed=True,
            dry_run=False,
            rescore=True,
            runs=3,
            client_factory=_forbid_client,
        )


def test_rescore_rejects_a_dry_run_and_a_different_run_id(tmp_path: Path) -> None:
    root = _build_tree(tmp_path)
    with pytest.raises(EvalError, match="dry-run"):
        run_evaluation(
            root=root,
            category="widget",
            run_id="kept",
            include_unreviewed=True,
            dry_run=True,
            rescore=True,
        )

    assert (
        main(
            [
                "--root",
                str(tmp_path),
                "--category",
                "widget",
                "--rescore",
                "kept",
                "--run-id",
                "other",
            ]
        )
        == 1
    )


def test_report_states_cost_as_a_ratio_and_accuracy_as_a_difference(tmp_path: Path) -> None:
    prices = load_prices(_write_prices(tmp_path / "pricing.yaml"))
    text = render_report(
        stats=[
            _stats("sonnet", 1.0, 0.02),
            _stats("haiku", 0.9, 0.001),
            _stats("haiku-fewshot", 0.8, 0.04),
        ],
        field_names=[],
        unreviewed_names=[],
        preliminary=False,
        dry_run=False,
        winner=None,
        no_winner_reason="dry run",
        prices=prices,
        arm_models={
            "sonnet": "claude-sonnet-5-5",
            "haiku": "claude-haiku-5-5",
            "haiku-fewshot": "claude-haiku-5-5",
        },
        api_failures=[],
        hallucinations=[],
        unsupported=[],
        pareto_image=None,
        runs_image=None,
    )

    assert _field_row(text, "sonnet")[-2:] == ["—", "—"]
    assert _field_row(text, "haiku")[-2:] == ["-0.100", "0.05× (20× cheaper)"]
    assert _field_row(text, "haiku-fewshot")[-2:] == ["-0.200", "2.00× (2× more expensive)"]
    assert "-0.019" not in text
    assert "+0.020" not in text


def test_cost_factor_uses_the_unrounded_costs(tmp_path: Path) -> None:
    prices = load_prices(_write_prices(tmp_path / "pricing.yaml"))
    text = render_report(
        stats=[
            _stats("sonnet", 1.0, 0.018130),
            _stats("haiku", 1.0, 0.001016),
        ],
        field_names=[],
        unreviewed_names=[],
        preliminary=False,
        dry_run=False,
        winner=None,
        no_winner_reason="dry run",
        prices=prices,
        arm_models={
            "sonnet": "claude-sonnet-5-5",
            "haiku": "claude-haiku-5-5",
        },
        api_failures=[],
        hallucinations=[],
        unsupported=[],
        pareto_image=None,
        runs_image=None,
    )

    assert _field_row(text, "haiku")[-1] == "0.06× (17.8× cheaper)"


def _titled(base: str, *, dry_run: bool, preliminary: bool) -> str:
    parts = [base]
    if dry_run:
        parts.append("DRY RUN – synthetic data")
    if preliminary:
        parts.append("preliminary")
    return " — ".join(parts)


def test_plot_titles_mark_dry_run_and_preliminary(tmp_path: Path, monkeypatch) -> None:
    pytest.importorskip("matplotlib")
    import matplotlib.pyplot as plt

    captured: list[str] = []
    original = plt.Figure.savefig

    def save(self, *args, **kwargs):
        captured.append(self.get_suptitle())
        return original(self, *args, **kwargs)

    monkeypatch.setattr(plt.Figure, "savefig", save)
    stats = [_stats("sonnet", 1.0, 0.02), _stats("haiku", 0.5, 0.001)]
    cases = (
        (True, False),
        (False, True),
        (True, True),
        (False, False),
    )
    for dry_run, preliminary in cases:
        captured.clear()
        write_plots(
            tmp_path / "pareto.png",
            tmp_path / "runs.png",
            stats,
            [],
            "USD",
            dry_run=dry_run,
            preliminary=preliminary,
        )
        assert captured == [
            _titled(
                "Cost per document by arm",
                dry_run=dry_run,
                preliminary=preliminary,
            ),
            _titled(
                "Latency per document call by arm",
                dry_run=dry_run,
                preliminary=preliminary,
            ),
        ]


def test_cost_plot_labels_each_row_and_latency_keeps_jitter(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("matplotlib")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import FixedLocator

    sonnet = _stats("sonnet", 1.0, 0.02)
    sonnet.cost_p95 = 0.05
    haiku = _stats("haiku", 0.9, 0.001)
    haiku.cost_p95 = 0.004
    fewshot = _stats("haiku-fewshot", 0.5, 0.01)
    fewshot.cost_p95 = 0.02
    stats = [sonnet, haiku, fewshot]
    calls = [
        _stored("sonnet", "widget.pdf", 1, ok=True),
        _stored("haiku", "widget.pdf", 1, ok=True),
        _stored("haiku", "widget.pdf", 2, ok=True),
        StoredRun(
            arm="haiku",
            model="claude-haiku-5-5",
            document="widget.pdf",
            run=3,
            ok=False,
            error_kind="model",
            error="schema",
            values=None,
            evidence=None,
            input_tokens=None,
            output_tokens=None,
            thinking_tokens=None,
            latency_seconds=3.0,
            cost_usd=None,
        ),
    ]
    plotted = _latency_points(stats, calls, [])
    haiku = [item for item in plotted if item[0] == "haiku"]
    assert len(haiku) == 3
    assert len({item[2] for item in haiku}) == 3
    failed = next(item for item in haiku if item[3])
    assert abs(failed[2] - 1) < 0.5

    notes: list[dict[str, list[str]]] = []
    original = plt.Figure.savefig

    def save(self, *args, **kwargs):
        axis = self.axes[0]
        legend = axis.get_legend()
        labels = [] if legend is None else [text.get_text() for text in legend.get_texts()]
        locator = axis.xaxis.get_major_locator()
        formatter = axis.xaxis.get_major_formatter()
        xticks = []
        if isinstance(locator, FixedLocator):
            xticks = [formatter(float(value), index) for index, value in enumerate(locator.locs)]
        rows: dict[int, tuple[float, float, float]] = {}
        failed_size: list[float] = []
        failed_width: list[float] = []
        for coll in axis.collections:
            if coll.get_gid() == "x":
                failed_size.append(float(coll.get_sizes()[0]))
                failed_width.append(float(coll.get_linewidths()[0]))
                continue
            offsets = coll.get_offsets()
            if offsets is None or len(offsets) == 0:
                continue
            color = tuple(round(float(channel), 4) for channel in coll.get_facecolor()[0][:3])
            for _x, y in offsets:
                rows[int(round(float(y)))] = color
        notes.append(
            {
                "labels": labels,
                "texts": [text.get_text() for text in axis.texts],
                "gids": [coll.get_gid() for coll in axis.collections],
                "yticks": [tick.get_text() for tick in axis.get_yticklabels()],
                "xticks": xticks,
                "legend_loc": None if legend is None else legend._loc,
                "rows": rows,
                "lines": len(axis.lines),
                "failed_size": failed_size,
                "failed_width": failed_width,
            }
        )
        return original(self, *args, **kwargs)

    monkeypatch.setattr(plt.Figure, "savefig", save)
    write_plots(
        tmp_path / "pareto.png",
        tmp_path / "runs.png",
        stats,
        [],
        "USD",
        dry_run=False,
        preliminary=False,
        providers={
            "sonnet": "anthropic",
            "haiku": "anthropic",
            "haiku-fewshot": "melious",
        },
        calls=calls,
    )

    assert notes[0]["yticks"] == ["haiku", "haiku-fewshot", "sonnet"]
    assert notes[0]["texts"] == ["acc 0.900 Pareto", "acc 0.500", "acc 1.000 Pareto"]
    assert notes[0]["labels"] == ["o = Claude", "s = Melious", "line = p50 to p95"]
    assert notes[0]["xticks"] == ["$0.001", "$0.002", "$0.005", "$0.01", "$0.02", "$0.05"]
    assert notes[0]["legend_loc"] == notes[1]["legend_loc"] == 1  # upper right
    assert "o" in notes[0]["gids"]
    assert "s" in notes[0]["gids"]
    assert notes[0]["lines"] == 3
    assert notes[0]["rows"][0] == notes[1]["rows"][1]
    assert notes[0]["rows"][2] == notes[1]["rows"][0]
    assert notes[0]["rows"][0] != notes[0]["rows"][2]
    assert notes[1]["xticks"] == ["3", "5", "10", "30", "100", "300"]
    assert "x" in notes[1]["gids"]
    assert notes[1]["failed_size"] == [80]
    assert notes[1]["failed_width"] == [2]


def test_plots_have_an_opaque_white_background(tmp_path: Path) -> None:
    pytest.importorskip("matplotlib")
    import matplotlib.image as mpimg

    pareto = tmp_path / "pareto.png"
    runs = tmp_path / "runs.png"
    write_plots(
        pareto,
        runs,
        [_stats("sonnet", 1.0, 0.02), _stats("haiku", 0.5, 0.001)],
        [],
        "USD",
        dry_run=False,
        preliminary=False,
    )
    for path in (pareto, runs):
        image = mpimg.imread(path)
        assert image.ndim == 3
        assert image.shape[2] in (3, 4)
        for corner in (
            image[0, 0],
            image[0, -1],
            image[-1, 0],
            image[-1, -1],
        ):
            assert all(channel >= 0.99 for channel in corner[:3])
            if image.shape[2] == 4:
                assert corner[3] >= 0.99


def test_dry_run_writes_only_inside_the_run_directory(tmp_path: Path) -> None:
    pytest.importorskip("matplotlib")
    root = _build_tree(tmp_path)
    report_md = root / "evals" / "report.md"
    plot = root / "evals" / "report" / "pareto.png"
    review = root / "evals" / "widget" / "review.csv"
    report_md.write_text("CANARY-REPORT", encoding="utf-8")
    plot.parent.mkdir(parents=True)
    plot.write_bytes(b"CANARY-PLOT")
    review.write_text("CANARY-REVIEW", encoding="utf-8")
    source = (root / "evals" / "pricing.yaml").read_bytes()

    report = run_evaluation(
        root=root,
        category="widget",
        run_id="dry1",
        include_unreviewed=True,
        dry_run=True,
        client_factory=_forbid_client,
    ).report

    assert report_md.read_text(encoding="utf-8") == "CANARY-REPORT"
    assert plot.read_bytes() == b"CANARY-PLOT"
    assert review.read_text(encoding="utf-8") == "CANARY-REVIEW"
    assert not (root / "evals" / "report" / "runs.png").exists()
    assert (root / "evals" / "pricing.yaml").read_bytes() == source
    run_dir = root / "evals" / "results" / "dry1"
    assert report == run_dir / "report.md"
    assert report.read_text(encoding="utf-8").splitlines()[0].startswith(
        "Gold labels were drafted by Claude Opus 5.5"
    )
    assert (run_dir / "pareto.png").read_bytes().startswith(b"\x89PNG")
    assert (run_dir / "runs.png").read_bytes().startswith(b"\x89PNG")
    assert (run_dir / "review.csv").is_file()
    assert (run_dir / "pricing.yaml").read_bytes() == source
    assert "https://example.test/pricing" in report.read_text(encoding="utf-8")
    text = report.read_text(encoding="utf-8")
    assert "Open-weight models via Melious" in text
    assert "gemma-4-31b" in text
    assert "deepseek-v4-flash" in text
    assert "mistral-small-4" in text
    assert "reasoning_effort low" in text

    bare = _build_tree(tmp_path / "bare")
    run_evaluation(
        root=bare,
        category="widget",
        run_id="dry2",
        include_unreviewed=True,
        dry_run=True,
        client_factory=_forbid_client,
    )
    assert not (bare / "evals" / "report.md").exists()
    assert not (bare / "evals" / "report").exists()
    assert not (bare / "evals" / "widget" / "review.csv").exists()
    assert (bare / "evals" / "results" / "dry2" / "pareto.png").is_file()
    assert (bare / "evals" / "results" / "dry2" / "runs.png").is_file()


def test_review_file_keeps_an_existing_classification(tmp_path: Path) -> None:
    path = tmp_path / "review.csv"
    path.write_text(
        "arm,document,run,field,gold,predicted,classification\n"
        'haiku,widget.pdf,1,model_name,"W1","WRONG",regression\n',
        encoding="utf-8",
    )

    write_review(
        path,
        [
            {
                "arm": "haiku",
                "document": "widget.pdf",
                "run": "1",
                "field": "model_name",
                "gold": '"W1"',
                "predicted": '"WRONG"',
                "classification": "",
            }
        ],
    )

    assert "regression" in path.read_text(encoding="utf-8")


def test_winner_uses_accuracy_then_cost() -> None:
    sonnet = _stats("sonnet", 0.9, 0.05)
    haiku = _stats("haiku", 0.9, 0.01)
    better = _stats("sonnet", 0.95, 0.20)

    assert _winner([sonnet, haiku], allow=True) == "haiku"
    assert _winner([better, haiku], allow=True) == "sonnet"
    assert _winner([sonnet, haiku], allow=False) is None
    assert (
        _winner(
            [_stats("sonnet", 0.9, 0.05), _stats("gemma-4-31b", 1.0, 0.001)],
            allow=True,
            complete={"sonnet"},
        )
        == "sonnet"
    )
    assert _winner([sonnet, _stats("gemma-4-31b", 1.0, 0.001)], allow=True, complete=set()) is None


def test_marker_distinguishes_open_weight_arms() -> None:
    assert _marker("melious") == "s"
    assert _marker("anthropic") == "o"
    assert _marker(None) == "o"


def test_pareto_front_skips_an_incomplete_arm(tmp_path: Path) -> None:
    pytest.importorskip("matplotlib")
    front = write_plots(
        tmp_path / "pareto.png",
        tmp_path / "runs.png",
        [_stats("sonnet", 0.9, 0.05), _stats("gemma-4-31b", 1.0, 0.001)],
        [],
        "USD",
        dry_run=False,
        preliminary=False,
        providers={"sonnet": "anthropic", "gemma-4-31b": "melious"},
        coverage={"sonnet": (27, 27), "gemma-4-31b": (12, 27)},
        complete={"sonnet"},
    )

    assert [point.arm for point in front] == ["sonnet"]


def test_eur_cost_uses_the_fx_rate(tmp_path: Path) -> None:
    prices = load_prices(_write_prices(tmp_path / "pricing.yaml", EUR_PRICES))

    assert prices.fx is not None
    assert prices.fx.eur_usd == Decimal("1.0907")
    assert native_cost(prices, "gemma-4-31b", 1_000_000, 2_000_000) == Decimal("0.70")
    assert call_cost(prices, "gemma-4-31b", 1_000_000, 0) == Decimal("0.10") * Decimal("1.0907")
    assert call_cost(prices, "claude-sonnet-5-5", 1_000_000, 0) == Decimal(2)


def test_eur_prices_without_fx_fail(tmp_path: Path) -> None:
    with pytest.raises(PricingError, match="fx"):
        load_prices(_write_prices(tmp_path / "pricing.yaml", EUR_PRICES.replace("fx:", "ignored:")))


def test_result_without_billed_eur_loads() -> None:
    row = _stored("sonnet", "widget.pdf", 1, ok=True, values=_values(100)).to_json()
    del row["billed_eur"]

    assert StoredRun.from_json(row).billed_eur is None


def test_calls_are_breadth_first_and_melious_is_cheapest_first(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("matplotlib")
    root = _build_tree(tmp_path, reviewed=True)
    _add_gold(root, "other.json", "other.pdf")
    monkeypatch.setattr("evals.runner.ARMS", _ORDER_ARMS)
    log: list[tuple[str, str]] = []

    run_evaluation(
        root=root,
        category="widget",
        run_id="order",
        include_unreviewed=False,
        dry_run=False,
        runs=2,
        client_factory=lambda model: _Log(model, log),
    )

    models = [arm.model for arm in _ORDER_ARMS]
    texts = {"other.pdf": "other.pdf", "widget.pdf": "Weight: 100 g."}
    cycle = [(model, texts[document]) for model in models for document in ("other.pdf", "widget.pdf")]
    assert log == cycle + cycle


def test_quota_stops_only_melious_arms(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("matplotlib")
    root = _build_tree(tmp_path, reviewed=True)
    monkeypatch.setattr(
        "evals.runner.ARMS",
        (
            Arm("sonnet", "claude-sonnet-5-5", False, "anthropic"),
            Arm("haiku", "claude-haiku-5-5", False, "anthropic"),
            Arm("gemma-4-31b", "gemma-4-31b", False, "melious"),
            Arm("deepseek-v4-flash", "deepseek-v4-flash-0731", False, "melious"),
        ),
    )
    calls: list[str] = []
    output = run_evaluation(
        root=root,
        category="widget",
        run_id="quota",
        include_unreviewed=False,
        dry_run=False,
        runs=2,
        client_factory=lambda model: _Quota(model, calls),
    )

    assert calls == [
        "claude-sonnet-5-5",
        "claude-haiku-5-5",
        "gemma-4-31b",
        "claude-sonnet-5-5",
        "claude-haiku-5-5",
    ]
    assert output.stopped_for_quota is True
    assert ("gemma-4-31b", 0, 2) in output.missing
    assert ("deepseek-v4-flash", 0, 2) in output.missing
    assert all(arm != "sonnet" for arm, _, _ in output.missing)
    rows = [
        json.loads(line)
        for line in (root / "evals" / "results" / "quota" / "results.jsonl").read_text().splitlines()
    ]
    assert [row["arm"] for row in rows] == ["sonnet", "haiku", "sonnet", "haiku"]
    text = output.report.read_text(encoding="utf-8")
    assert "gemma-4-31b incomplete (0/2)" in text
    assert "deepseek-v4-flash incomplete (0/2)" in text
    assert "An incomplete arm is scored only on the cells it has and cannot win." in text
    assert "Winner: gemma-4-31b" not in text
    assert "Winner: haiku." in text


def test_main_exits_nonzero_when_cells_are_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    report = tmp_path / "report.md"
    report.write_text("report", encoding="utf-8")

    def fake(**kwargs: object) -> EvalOutput:
        return EvalOutput(report, (("gemma-4-31b", 12, 27),), True)

    monkeypatch.setattr("evals.runner.run_evaluation", fake)

    assert main(["--root", str(tmp_path), "--category", "widget", "--run-id", "quota"]) == 1
    captured = capsys.readouterr()
    assert str(report) in captured.out
    assert "Melious calls stopped: quota." in captured.err
    assert "gemma-4-31b: 15 cells missing (12/27)" in captured.err


def test_missing_melious_key_fails_before_any_call(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("matplotlib")
    root = _build_tree(tmp_path, reviewed=True)
    monkeypatch.delenv("MELIOUS_API_KEY", raising=False)
    created: list[str] = []

    class Boom:
        def __init__(self, *args: object, **kwargs: object) -> None:
            created.append("client")

        def close(self) -> None:
            return None

    monkeypatch.setattr("evals.runner.AnthropicClient", Boom)
    monkeypatch.setattr("evals.runner.OpenAICompatClient", Boom)

    with pytest.raises(EvalError, match="MELIOUS_API_KEY is not set"):
        run_evaluation(
            root=root,
            category="widget",
            run_id="nokey",
            include_unreviewed=False,
            dry_run=False,
            runs=1,
        )

    assert created == []


def test_extend_copies_results_and_fills_only_missing_cells(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("matplotlib")
    root = _build_tree(tmp_path, reviewed=True)
    monkeypatch.setattr("evals.runner.ARMS", _ORDER_ARMS[:1] + _ORDER_ARMS[1:])
    source = root / "evals" / "results" / "source"
    source.mkdir(parents=True)
    (source / "pricing.yaml").write_text("not: copied\n", encoding="utf-8")
    seeded = _stored("sonnet", "widget.pdf", 1, ok=True, values=_values(100), cost_usd=0.01)
    (source / "results.jsonl").write_text(json.dumps(seeded.to_json()) + "\n", encoding="utf-8")
    calls: list[str] = []

    run_evaluation(
        root=root,
        category="widget",
        run_id="extended",
        include_unreviewed=False,
        dry_run=False,
        runs=1,
        extend="source",
        client_factory=lambda model: _Log(model, calls),
    )

    assert calls == [
        (arm.model, "Weight: 100 g.") for arm in _ORDER_ARMS if arm.name != "sonnet"
    ]
    snapshot = (root / "evals" / "results" / "extended" / "pricing.yaml").read_text(encoding="utf-8")
    assert "not: copied" not in snapshot
    assert "https://example.test/pricing" in snapshot
    rows = [
        json.loads(line)
        for line in (root / "evals" / "results" / "extended" / "results.jsonl").read_text().splitlines()
    ]
    assert [row["arm"] for row in rows] == ["sonnet", "gemma-4-31b", "deepseek-v4-flash", "mistral-small-4"]


def test_resume_skips_finished_cells_for_every_provider(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("matplotlib")
    root = _build_tree(tmp_path, reviewed=True)
    monkeypatch.setattr("evals.runner.ARMS", _ORDER_ARMS[:2])
    run_dir = root / "evals" / "results" / "resume-providers"
    run_dir.mkdir(parents=True)
    seeded = [
        _stored("sonnet", "widget.pdf", 1, ok=False, error_kind="api", error="overloaded"),
        _stored("gemma-4-31b", "widget.pdf", 1, ok=True, values=_values(100)),
    ]
    (run_dir / "results.jsonl").write_text(
        "".join(json.dumps(record.to_json()) + "\n" for record in seeded),
        encoding="utf-8",
    )
    calls: list[str] = []

    run_evaluation(
        root=root,
        category="widget",
        run_id="resume-providers",
        include_unreviewed=False,
        dry_run=False,
        runs=1,
        client_factory=lambda model: _Log(model, calls),
    )

    assert calls == [("claude-sonnet-5-5", "Weight: 100 g.")]


def test_context_overflow_does_not_stop_the_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("matplotlib")
    root = _build_tree(tmp_path, reviewed=True)
    monkeypatch.setattr("evals.runner.ARMS", _ORDER_ARMS[1:3])
    calls: list[str] = []

    output = run_evaluation(
        root=root,
        category="widget",
        run_id="context",
        include_unreviewed=False,
        dry_run=False,
        runs=1,
        client_factory=lambda model: _Failing(model, calls, {"gemma-4-31b"}),
    )

    assert calls == ["gemma-4-31b", "deepseek-v4-flash-0731"]
    assert output.missing == ()
    rows = [
        json.loads(line)
        for line in (root / "evals" / "results" / "context" / "results.jsonl").read_text().splitlines()
    ]
    gemma = next(row for row in rows if row["arm"] == "gemma-4-31b")
    assert gemma["error_kind"] == "model"
    assert gemma["ok"] is False


def test_fatal_melious_error_stops_before_the_report(tmp_path: Path) -> None:
    root = _build_tree(tmp_path, reviewed=True)

    with pytest.raises(ExtractionError) as caught:
        run_evaluation(
            root=root,
            category="widget",
            run_id="fatal",
            include_unreviewed=False,
            dry_run=False,
            runs=1,
            client_factory=lambda model: _Fatal(),
        )

    assert caught.value.kind == "fatal"
    assert not (root / "evals" / "results" / "fatal" / "report.md").exists()


def test_prompt_includes_the_worked_example_only_when_given() -> None:
    schema = {
        "fields": [
            {"name": "manufacturer", "type": "str", "description": "Manufacturer"},
        ]
    }
    bare = build_prompt(schema, "Target text")
    shown = build_prompt(
        schema,
        "Target text",
        ("Example text", {"manufacturer": {"value": "Acme", "evidence": "Acme", "confidence": "high"}}),
    )

    assert "Worked example" not in bare
    assert "Example text" in shown
    assert shown.index("Example text") < shown.index("Target text")


def test_coffee_machine_gold_set_is_reviewed() -> None:
    schema = load_category_schema(REPO / "schemas" / "coffee_machine.yaml")
    fewshot = load_fewshot(
        REPO / "evals" / "coffee_machine" / "fewshot" / "delonghi_esam3000b.json",
        schema,
    )
    gold = load_gold(REPO / "evals" / "coffee_machine" / "gold", schema, fewshot.document)

    assert len(gold) == 9
    assert {document.reviewed for document in gold} == {True}
    assert {document.labelled_by for document in gold} == {REVIEWED_LABEL}
    assert fewshot.document == "delonghi_esam3000b.pdf"
    assert fewshot.labelled_by == REVIEWED_LABEL
    by_name = {document.path.name: document for document in gold}
    assert by_name["bosch_tie20301.json"].uncertain_fields["manufacturer"] == "logo only"
    assert by_name["siemens_tk60001.json"].uncertain_fields["manufacturer"] == "logo only"
    multi_model = "document covers several models; target variant is not stated in the document"
    assert by_name["jura_e8.json"].uncertain_fields["model_name"] == multi_model
    assert by_name["jura_a9.json"].uncertain_fields["model_name"] == multi_model
    assert by_name["jura_e8.json"].target_variant == "E8"
    assert by_name["jura_a9.json"].target_variant == "A9"
    siemens = by_name["siemens_eq500_tp553g07.json"]
    assert "manufacturer" not in siemens.uncertain_fields
    assert siemens.fields["manufacturer"].value == "Siemens"


def test_committed_pricing_file_is_only_read() -> None:
    path = REPO / "evals" / "pricing.yaml"
    before = path.read_bytes()
    prices = load_prices(path)

    assert path.read_bytes() == before
    assert prices.currency == "USD"
    assert prices.source_url.startswith("https://")
    assert prices.retrieved
    assert prices.models["claude-sonnet-5-5"].currency == "USD"
    assert prices.models["claude-haiku-5-5"].currency == "USD"
    assert prices.models["gemma-4-31b"].currency == "EUR"
    assert prices.models["deepseek-v4-flash-0731"].currency == "EUR"
    assert prices.models["mistral-small-4-119b-instruct"].currency == "EUR"
    assert prices.fx is not None
    assert prices.fx.eur_usd == Decimal("1.0907")
    assert "melious.ai" in prices.models["gemma-4-31b"].source_url


@respx.mock
def test_transient_status_is_retried_then_succeeds(tmp_path: Path) -> None:
    slept: list[float] = []
    route = respx.post(API_URL).mock(
        side_effect=[
            httpx.Response(429, text="slow down"),
            _ok_response(),
        ]
    )
    schema, model = _widget_model(tmp_path)

    with AnthropicClient("test-key", sleep=slept.append) as client:
        result = client.extract(schema, "Weight: 100 g.", model)

    assert route.call_count == 2
    assert slept == [0.5]
    assert result.usage.output_tokens == 348
    assert result.usage.thinking_tokens == 312


@respx.mock
def test_timeout_is_retried(tmp_path: Path) -> None:
    route = respx.post(API_URL).mock(
        side_effect=[httpx.ReadTimeout("timed out"), _ok_response()]
    )
    schema, model = _widget_model(tmp_path)

    with AnthropicClient("test-key", sleep=lambda _seconds: None) as client:
        client.extract(schema, "Weight: 100 g.", model)

    assert route.call_count == 2


@respx.mock
def test_api_failure_after_four_attempts(tmp_path: Path) -> None:
    slept: list[float] = []
    route = respx.post(API_URL).mock(
        side_effect=[httpx.Response(503, text="unavailable") for _ in range(4)]
    )
    schema, model = _widget_model(tmp_path)

    with AnthropicClient("test-key", sleep=slept.append) as client:
        with pytest.raises(ExtractionError) as caught:
            client.extract(schema, "Weight: 100 g.", model)

    assert caught.value.kind == "api"
    assert route.call_count == 4
    assert slept == [0.5, 1.0, 2.0]


@respx.mock
def test_missing_tool_call_is_a_model_error_without_retry(tmp_path: Path) -> None:
    route = respx.post(API_URL).mock(
        return_value=httpx.Response(
            200,
            json={"content": [{"type": "text", "text": "no"}], "usage": _usage_json()},
        )
    )
    schema, model = _widget_model(tmp_path)

    with AnthropicClient("test-key", sleep=lambda _seconds: None) as client:
        with pytest.raises(ExtractionError) as caught:
            client.extract(schema, "Weight: 100 g.", model)

    assert caught.value.kind == "model"
    assert route.call_count == 1


@respx.mock
def test_other_client_errors_are_fatal(tmp_path: Path) -> None:
    route = respx.post(API_URL).mock(return_value=httpx.Response(400, text="bad request"))
    schema, model = _widget_model(tmp_path)

    with AnthropicClient("test-key", sleep=lambda _seconds: None) as client:
        with pytest.raises(ExtractionError) as caught:
            client.extract(schema, "Weight: 100 g.", model)

    assert caught.value.kind == "fatal"
    assert route.call_count == 1


class _Recorder:
    def __init__(self, model: str, counts: dict[str, int]) -> None:
        self.model = model
        self.counts = counts

    def extract(self, schema, source_text, model_cls, example=None):
        self.counts[self.model] = self.counts.get(self.model, 0) + 1
        payload = {
            field["name"]: {"value": None, "evidence": "", "confidence": "low"}
            for field in schema["fields"]
        }
        return ExtractionResult(
            extraction=model_cls.model_validate(payload),
            usage=ExtractionUsage(self.model, 20, 10, 0.2, thinking_tokens=4),
        )

    def close(self) -> None:
        return None


class _Log:
    def __init__(self, model: str, log: list) -> None:
        self.model = model
        self.log = log

    def extract(self, schema, source_text, model_cls, example=None):
        self.log.append((self.model, source_text))
        payload = {
            field["name"]: {"value": None, "evidence": "", "confidence": "low"}
            for field in schema["fields"]
        }
        return ExtractionResult(
            extraction=model_cls.model_validate(payload),
            usage=ExtractionUsage(self.model, 20, 10, 0.2, thinking_tokens=4),
        )

    def close(self) -> None:
        return None


class _Quota:
    def __init__(self, model: str, calls: list[str]) -> None:
        self.model = model
        self.calls = calls

    def extract(self, schema, source_text, model_cls, example=None):
        self.calls.append(self.model)
        if self.model == "gemma-4-31b":
            raise ExtractionError("no balance", kind="quota")
        payload = {
            field["name"]: {"value": None, "evidence": "", "confidence": "low"}
            for field in schema["fields"]
        }
        return ExtractionResult(
            extraction=model_cls.model_validate(payload),
            usage=ExtractionUsage(self.model, 20, 10, 0.2, thinking_tokens=4),
        )

    def close(self) -> None:
        return None


class _Failing:
    def __init__(self, model: str, calls: list[str], fail: set[str]) -> None:
        self.model = model
        self.calls = calls
        self.fail = fail

    def extract(self, schema, source_text, model_cls, example=None):
        self.calls.append(self.model)
        if self.model in self.fail:
            raise ExtractionError("context is too long", kind="model")
        payload = {
            field["name"]: {"value": None, "evidence": "", "confidence": "low"}
            for field in schema["fields"]
        }
        return ExtractionResult(
            extraction=model_cls.model_validate(payload),
            usage=ExtractionUsage(self.model, 20, 10, 0.2, thinking_tokens=4),
        )

    def close(self) -> None:
        return None


class _Fatal:
    def extract(self, schema, source_text, model_cls, example=None):
        raise ExtractionError("bad key", kind="fatal")

    def close(self) -> None:
        return None


def _forbid_client(model: str) -> None:
    raise AssertionError(f"dry run constructed a client for {model}")


def _gold(uncertain: dict[str, str] | None = None) -> GoldDocument:
    return GoldDocument(
        path=Path("widget.json"),
        document="widget.pdf",
        category="widget",
        target_variant="W1",
        reviewed=True,
        labelled_by=REVIEWED_LABEL,
        fields={
            "weight_grams": GoldField(100, "100 g"),
            "manufacturer": GoldField("Acme", "Acme"),
            "model_name": GoldField("W1", "W1"),
        },
        uncertain_fields={} if uncertain is None else uncertain,
        notes=[],
    )


def _values(weight: int) -> dict:
    return {"weight_grams": weight, "manufacturer": "Acme", "model_name": "W1"}


def _stored(
    arm: str,
    document: str,
    run: int,
    *,
    ok: bool,
    values: dict | None = None,
    evidence: dict | None = None,
    error_kind: str | None = None,
    error: str | None = None,
    cost_usd: float | None = 0.02,
) -> StoredRun:
    model = "claude-sonnet-5-5" if arm == "sonnet" else "claude-haiku-5-5"
    return StoredRun(
        arm=arm,
        model=model,
        document=document,
        run=run,
        ok=ok,
        error_kind=error_kind,
        error=error,
        values=values,
        evidence=evidence,
        input_tokens=20 if ok else None,
        output_tokens=10 if ok else None,
        thinking_tokens=4 if ok else None,
        latency_seconds=0.2 if ok else None,
        cost_usd=cost_usd if ok else None,
    )


def _stats(arm: str, accuracy: float, cost: float) -> ArmStats:
    return ArmStats(
        arm=arm,
        parse_rate=1,
        accuracy=accuracy,
        hallucination_rate=None,
        unsupported_evidence_rate=None,
        cost_p50=cost,
        cost_p95=cost,
        latency_p50=1,
        latency_p95=1,
        stability=1,
        field_accuracy={},
    )


def _field_row(report: str, name: str) -> list[str]:
    for line in report.splitlines():
        if line.startswith(f"| {name} |"):
            return [cell.strip() for cell in line.strip("|").split("|")]
    raise AssertionError(f"{name} is missing from the report")


def _read_report(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _write_prices(path: Path, pricing: str = PRICES) -> Path:
    path.write_text(pricing, encoding="utf-8")
    return path


def _add_gold(root: Path, name: str, document: str) -> None:
    gold_dir = root / "evals" / "widget" / "gold"
    payload = json.loads((gold_dir / "widget.json").read_text(encoding="utf-8"))
    payload["document"] = document
    (gold_dir / name).write_text(json.dumps(payload), encoding="utf-8")
    (root / "evals" / "widget" / "pdfs" / document).write_bytes(_minimal_pdf(document))


def _build_tree(
    root: Path,
    *,
    reviewed: bool = False,
    document: str = "widget.pdf",
    fewshot_document: str = "example.pdf",
    pricing: str = PRICES,
) -> Path:
    (root / "schemas").mkdir(parents=True)
    (root / "schemas" / "widget.yaml").write_text(WIDGET_SCHEMA, encoding="utf-8")
    (root / "evals").mkdir(parents=True)
    (root / "evals" / "pricing.yaml").write_text(pricing, encoding="utf-8")
    gold_dir = root / "evals" / "widget" / "gold"
    few_dir = root / "evals" / "widget" / "fewshot"
    pdf_dir = root / "evals" / "widget" / "pdfs"
    gold_dir.mkdir(parents=True)
    few_dir.mkdir(parents=True)
    pdf_dir.mkdir(parents=True)
    label = REVIEWED_LABEL if reviewed else DRAFT_LABEL
    gold = {
        "document": document,
        "category": "widget",
        "target_variant": "W1",
        "reviewed": reviewed,
        "labelled_by": label,
        "fields": {
            "weight_grams": {"value": 100, "evidence": "100 g"},
            "manufacturer": {"value": "Acme", "evidence": "Acme"},
            "model_name": {"value": "W1", "evidence": "W1"},
        },
        "uncertain_fields": {},
        "notes": [],
    }
    (gold_dir / "widget.json").write_text(json.dumps(gold), encoding="utf-8")
    fewshot = {
        "document": fewshot_document,
        "purpose": "example",
        "labelled_by": DRAFT_LABEL,
        "output": {
            "weight_grams": {"value": 100, "evidence": "100 g", "confidence": "high"},
            "manufacturer": {"value": "Acme", "evidence": "Acme", "confidence": "high"},
            "model_name": {"value": "W1", "evidence": "W1", "confidence": "high"},
            "description": {"value": "A widget.", "evidence": "", "confidence": "low"},
        },
    }
    (few_dir / "example.json").write_text(json.dumps(fewshot), encoding="utf-8")
    written = {document, fewshot_document}
    for name in written:
        (pdf_dir / name).write_bytes(_minimal_pdf("Weight: 100 g."))
    return root


def _widget_model(tmp_path: Path):
    schema_path = tmp_path / "widget.yaml"
    schema_path.write_text(WIDGET_SCHEMA, encoding="utf-8")
    schema = load_category_schema(schema_path)
    return schema, build_extraction_model(schema)


def _usage_json() -> dict:
    return {
        "input_tokens": 25,
        "output_tokens": 348,
        "output_tokens_details": {"thinking_tokens": 312},
    }


def _ok_response() -> httpx.Response:
    payload = {
        "weight_grams": {"value": 100, "evidence": "100 g", "confidence": "high"},
        "manufacturer": {"value": "Acme", "evidence": "Acme", "confidence": "high"},
        "model_name": {"value": None, "evidence": "", "confidence": "low"},
        "description": {"value": "A widget.", "evidence": "", "confidence": "low"},
    }
    return httpx.Response(
        200,
        json={
            "model": "claude-sonnet-5-5",
            "usage": _usage_json(),
            "content": [
                {
                    "type": "tool_use",
                    "name": "record_product_data",
                    "input": payload,
                }
            ],
        },
    )


def _minimal_pdf(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 18 Tf 72 720 Td ({escaped}) Tj ET\n".encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    chunks = [b"%PDF-1.4\n"]
    offsets = [0]
    for index, body in enumerate(objects, start=1):
        offsets.append(sum(len(chunk) for chunk in chunks))
        chunks.append(f"{index} 0 obj\n".encode("ascii") + body + b"\nendobj\n")
    xref_at = sum(len(chunk) for chunk in chunks)
    xref = [f"xref\n0 {len(objects) + 1}\n".encode("ascii"), b"0000000000 65535 f \n"]
    xref.extend(f"{offset:010d} 00000 n \n".encode("ascii") for offset in offsets[1:])
    trailer = (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_at}\n%%EOF\n"
    ).encode("ascii")
    return b"".join(chunks + xref + [trailer])
