"""Markdown report, plots, and the disagreement review file."""

import csv
import json
import os
import random
from pathlib import Path

from decimal import Decimal

from evals.pareto import ParetoPoint, pareto_front
from evals.pricing import PriceList, Tier, native_cost
from evals.records import StoredRun
from evals.score import ArmStats, Hallucination, RunPoint, pareto_points

PROVENANCE = (
    "Gold labels were drafted by Claude Opus 5.5 (effort: high) from the PDFs, "
    "and a human checks every field against the PDF before it is reviewed."
)
_REVIEW_COLUMNS = (
    "arm",
    "document",
    "run",
    "field",
    "gold",
    "predicted",
    "classification",
)


def render_report(
    *,
    stats: list[ArmStats],
    field_names: list[str],
    unreviewed_names: list[str],
    preliminary: bool,
    dry_run: bool,
    winner: str | None,
    no_winner_reason: str | None,
    prices: PriceList,
    arm_models: dict[str, str],
    api_failures: list[StoredRun],
    hallucinations: list[Hallucination],
    unsupported: list[Hallucination],
    pareto_image: str | None,
    runs_image: str | None,
    melious_arms: list[tuple[str, str]] | None = None,
    coverage: dict[str, tuple[int, int]] | None = None,
    records: list[StoredRun] | None = None,
) -> str:
    """Return the markdown report. The first line is the gold provenance."""
    lines = [PROVENANCE, ""]
    if dry_run:
        lines.extend(
            [
                "**Dry run.** No model was called. Values and token counts are synthetic.",
                "",
            ]
        )
    if preliminary:
        lines.extend(
            [
                "**Preliminary.** Unreviewed gold files are included in the scores. "
                "No winner is named while a gold file is unreviewed.",
                "",
            ]
        )
    if melious_arms:
        lines.extend(_melious_section(melious_arms))
    lines.append("## Unreviewed gold")
    if unreviewed_names:
        lines.extend(f"- {name}" for name in unreviewed_names)
    else:
        lines.append("None.")
    lines.extend(
        ["", "## Gates", "", _gate_table(stats, prices.currency, coverage), ""]
    )
    if _any_incomplete(coverage):
        lines.extend(
            [
                "An incomplete arm is scored only on the cells it has and cannot win.",
                "",
            ]
        )
    lines.extend(["## Field accuracy", ""])
    lines.append(_field_table(stats, field_names, coverage))
    lines.extend(["", "## Hallucinations", ""])
    lines.extend(_value_lines(hallucinations))
    lines.extend(["", "## Unsupported evidence", ""])
    lines.extend(_value_lines(unsupported))
    lines.extend(["", "## Pareto", "", _pareto_table(stats, prices.currency, coverage)])
    if pareto_image is not None:
        lines.extend(
            [
                "",
                f"![Cost per document by arm]({pareto_image})",
                "",
                "Each row is one arm, cheapest at the top. The dot is cost p50 "
                "and the line runs to cost p95. The label is field accuracy, "
                "and Pareto marks an arm on the front.",
            ]
        )
    if runs_image is not None:
        lines.extend(["", f"![Latency per document call by arm]({runs_image})"])
    if melious_arms:
        lines.extend(["", "## Billed vs computed", ""])
        lines.extend(
            _billed_lines(records or [], prices, melious_arms, coverage)
        )
    lines.extend(["", "## Price source", ""])
    lines.extend(_price_lines(stats, prices, arm_models, coverage))
    lines.extend(["", "## API failures", ""])
    if api_failures:
        lines.append("| arm | document | run | error |")
        lines.append("| --- | --- | --- | --- |")
        for failure in api_failures:
            error = (failure.error or "").replace("|", "\\|").replace("\n", " ")
            lines.append(
                f"| {failure.arm} | {failure.document} | {failure.run} | {error} |"
            )
    else:
        lines.append("None.")
    lines.append("")
    if winner is not None:
        lines.append(f"Winner: {winner}.")
    else:
        lines.append(f"No winner: {no_winner_reason}.")
    lines.append("")
    return "\n".join(lines)


def write_plots(
    pareto_path: Path,
    runs_path: Path,
    stats: list[ArmStats],
    run_points: list[RunPoint],
    currency: str,
    *,
    dry_run: bool,
    preliminary: bool,
    providers: dict[str, str] | None = None,
    coverage: dict[str, tuple[int, int]] | None = None,
    complete: set[str] | None = None,
    calls: list[StoredRun] | None = None,
) -> list[ParetoPoint]:
    """Write both PNGs. Returns the Pareto front that was drawn.

    calls are the stored rows for the latency strip. When omitted, the
    strip uses run_points and draws those as successful calls.
    """
    import matplotlib
    import seaborn as sns

    matplotlib.use("Agg", force=True)

    points = pareto_points(stats)
    eligible = points if complete is None else [point for point in points if point.arm in complete]
    front = pareto_front(eligible)
    if any(point.cost_p50 <= 0 for point in points):
        raise ValueError("Pareto cost must be positive for a log scale.")
    pareto_path.parent.mkdir(parents=True, exist_ok=True)
    with matplotlib.rc_context():
        sns.set_theme(style="whitegrid")
        figure, axis = _new_figure()
        _draw_cost(axis, points, stats, providers, front)
        if not points:
            axis.set_xscale("log")
        axis.set_xlabel(f"Cost per document ({currency}, log scale)")
        axis.set_ylabel("")
        _save_plot(
            figure,
            axis,
            pareto_path,
            _plot_title(
                "Cost per document by arm",
                dry_run=dry_run,
                preliminary=preliminary,
            ),
        )

        figure, axis = _new_figure()
        _draw_latency(axis, stats, calls, run_points)
        _save_plot(
            figure,
            axis,
            runs_path,
            _plot_title(
                "Latency per document call by arm",
                dry_run=dry_run,
                preliminary=preliminary,
            ),
        )
    return front


def write_review(path: Path, rows: list[dict[str, str]]) -> None:
    """Write the disagreement file, keeping a classification already filled in."""
    previous = _load_classifications(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=_REVIEW_COLUMNS, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            key = (row["arm"], row["document"], row["run"], row["field"])
            saved = previous.get(key, "")
            writer.writerow({**row, "classification": saved})


def image_link(report_path: Path, image_path: Path) -> str:
    return Path(os.path.relpath(image_path, report_path.parent)).as_posix()


def _gate_table(
    stats: list[ArmStats],
    currency: str,
    coverage: dict[str, tuple[int, int]] | None = None,
) -> str:
    baseline = next((stat for stat in stats if stat.arm == "sonnet"), None)
    header = (
        "| arm | parse rate | field accuracy | hallucination rate | "
        "unsupported evidence | "
        f"cost p50 ({currency}) | cost p95 ({currency}) | stability | "
        "accuracy vs sonnet | cost p50 vs sonnet |"
    )
    rule = "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"
    rows = [header, rule]
    for stat in stats:
        rows.append(
            "| "
            + " | ".join(
                [
                    _arm_label(stat.arm, coverage),
                    _fmt_ratio(stat.parse_rate),
                    _fmt_ratio(stat.accuracy),
                    _fmt_ratio(stat.hallucination_rate),
                    _fmt_ratio(stat.unsupported_evidence_rate),
                    _fmt_number(stat.cost_p50),
                    _fmt_number(stat.cost_p95),
                    _fmt_ratio(stat.stability),
                    _fmt_delta(
                        None
                        if baseline is None or stat.arm == "sonnet"
                        else _subtract(stat.accuracy, baseline.accuracy)
                    ),
                    _fmt_cost_ratio(
                        None if baseline is None or stat.arm == "sonnet" else stat.cost_p50,
                        None if baseline is None else baseline.cost_p50,
                    ),
                ]
            )
            + " |"
        )
    return "\n".join(rows)


def _field_table(
    stats: list[ArmStats],
    names: list[str],
    coverage: dict[str, tuple[int, int]] | None = None,
) -> str:
    header = "| field | " + " | ".join(_arm_label(stat.arm, coverage) for stat in stats) + " |"
    rule = "| --- | " + " | ".join("---" for _ in stats) + " |"
    rows = [header, rule]
    for name in names:
        cells = [_fmt_ratio(stat.field_accuracy.get(name)) for stat in stats]
        rows.append("| " + " | ".join([name, *cells]) + " |")
    return "\n".join(rows)


def _value_lines(found: list[Hallucination]) -> list[str]:
    if not found:
        return ["None."]
    rows = [
        "| arm | document | run | field | value |",
        "| --- | --- | --- | --- | --- |",
    ]
    for item in found:
        value = json.dumps(item.value, ensure_ascii=False).replace("|", "\\|").replace("\n", " ")
        rows.append(
            f"| {item.arm} | {item.document} | {item.run} | {item.field} | {value} |"
        )
    return rows


def _pareto_table(
    stats: list[ArmStats],
    currency: str,
    coverage: dict[str, tuple[int, int]] | None = None,
) -> str:
    points = pareto_points(stats)
    if coverage is not None:
        points = [
            point
            for point in points
            if coverage.get(point.arm, (0, 0))[0] >= coverage.get(point.arm, (0, 0))[1]
        ]
    front = {point.arm for point in pareto_front(points)}
    header = (
        "| arm | field accuracy | "
        f"cost p50 ({currency}) | cost p95 ({currency}) | "
        "latency p50 (s) | latency p95 (s) | on front |"
    )
    rule = "| --- | --- | --- | --- | --- | --- | --- |"
    rows = [header, rule]
    for stat in stats:
        rows.append(
            "| "
            + " | ".join(
                [
                    _arm_label(stat.arm, coverage),
                    _fmt_ratio(stat.accuracy),
                    _fmt_number(stat.cost_p50),
                    _fmt_number(stat.cost_p95),
                    _fmt_number(stat.latency_p50),
                    _fmt_number(stat.latency_p95),
                    "yes" if stat.arm in front else "no",
                ]
            )
            + " |"
        )
    return "\n".join(rows)


def _price_lines(
    stats: list[ArmStats],
    prices: PriceList,
    arm_models: dict[str, str],
    coverage: dict[str, tuple[int, int]] | None = None,
) -> list[str]:
    lines: list[str] = []
    for stat in stats:
        model_id = arm_models[stat.arm]
        model = prices.models[model_id]
        lines.append(
            f"- {_arm_label(stat.arm, coverage)} ({model_id}), retrieved {model.retrieved}, "
            f"currency {model.currency}, source {model.source_url}"
        )
        for tier in model.tiers:
            lines.append(f"  - {_tier_text(tier, model.currency)}")
        if model.currency == "EUR" and prices.fx is not None:
            lines.append(
                f"  - converted to USD at {prices.fx.eur_usd} USD per EUR "
                f"({prices.fx.source}, retrieved {prices.fx.retrieved}, {prices.fx.source_url})"
            )
    return lines


def _tier_text(tier: Tier, currency: str) -> str:
    if tier.max_input_tokens is None:
        limit = "no input limit"
    else:
        limit = f"up to {tier.max_input_tokens} input tokens"
    return (
        f"{limit}: input {tier.input_per_mtok} {currency} / 1M tokens, "
        f"output {tier.output_per_mtok} {currency} / 1M tokens"
    )


def _arm_label(arm: str, coverage: dict[str, tuple[int, int]] | None) -> str:
    if coverage is None or arm not in coverage:
        return arm
    have, expected = coverage[arm]
    if have < expected:
        return f"{arm} incomplete ({have}/{expected})"
    return arm


def _any_incomplete(coverage: dict[str, tuple[int, int]] | None) -> bool:
    if coverage is None:
        return False
    return any(have < expected for have, expected in coverage.values())


def _marker(provider: str | None) -> str:
    if provider == "melious":
        return "s"
    return "o"


def _melious_section(arms: list[tuple[str, str]]) -> list[str]:
    named = [f"{name} ({model})" for name, model in arms]
    if len(named) == 1:
        joined = named[0]
    else:
        joined = ", ".join(named[:-1]) + ", and " + named[-1]
    return [
        "## Open-weight models via Melious",
        "",
        f"{joined} are open-weight models served by Melious in the EU. "
        "Each arm uses the base prompt, no few-shot example, and reasoning_effort low.",
        "",
    ]


def _billed_lines(
    records: list[StoredRun],
    prices: PriceList,
    melious_arms: list[tuple[str, str]],
    coverage: dict[str, tuple[int, int]] | None,
) -> list[str]:
    lines = [
        "Credits are the EUR equivalent reported by Melious, including when "
        "the request was paid in energy. Computed EUR is the tier price for the same calls.",
        "",
        "| arm | billed calls | billed EUR | computed EUR | billed − computed |",
        "| --- | --- | --- | --- | --- |",
    ]
    notes: list[str] = []
    for name, model_id in melious_arms:
        billed_sum = Decimal(0)
        computed_sum = Decimal(0)
        billed_calls = 0
        unbilled = 0
        for record in records:
            if record.arm != name or not record.ok:
                continue
            if (
                record.billed_eur is None
                or record.input_tokens is None
                or record.output_tokens is None
            ):
                unbilled += 1
                continue
            billed_calls += 1
            billed_sum += Decimal(record.billed_eur)
            computed_sum += native_cost(
                prices,
                model_id,
                record.input_tokens,
                record.output_tokens,
            )
        label = _arm_label(name, coverage)
        lines.append(
            "| "
            + " | ".join(
                [
                    label,
                    str(billed_calls),
                    _fmt_eur(billed_sum),
                    _fmt_eur(computed_sum),
                    _fmt_eur(billed_sum - computed_sum),
                ]
            )
            + " |"
        )
        if unbilled:
            notes.append(f"{label}: {unbilled} calls without billing_cost.")
    lines.extend(notes)
    return lines


def _fmt_eur(value: Decimal) -> str:
    return f"{value:.6f}"


def _arm_color(index: int) -> str:
    return f"C{index % 10}"


def _palette(stats: list[ArmStats]) -> dict[str, str]:
    """Arm colour by position in the stats list, shared by both figures."""
    return {stat.arm: _arm_color(index) for index, stat in enumerate(stats)}


def _draw_cost(axis, points: list[ParetoPoint], stats: list[ArmStats], providers, front) -> None:
    """One row per arm, cheapest cost p50 at the top."""
    from matplotlib.lines import Line2D

    by_arm = {point.arm: point for point in points}
    on_front = {item.arm for item in front}
    colors = _palette(stats)
    rows = []
    for order, stat in enumerate(stats):
        point = by_arm.get(stat.arm)
        if point is None:
            continue
        provider = None if providers is None else providers.get(stat.arm)
        rows.append(
            {
                "arm": stat.arm,
                "order": order,
                "cost": point.cost_p50,
                "p95": stat.cost_p95,
                "accuracy": point.accuracy,
                "marker": _marker(provider),
                "color": colors[stat.arm],
                "pareto": stat.arm in on_front,
            }
        )
    rows.sort(key=lambda row: (row["cost"], row["order"]))
    for y, row in enumerate(rows):
        p95 = row["p95"]
        if p95 is not None and p95 > row["cost"]:
            axis.plot(
                [row["cost"], p95],
                [y, y],
                color=row["color"],
                linewidth=1.6,
                solid_capstyle="butt",
                zorder=2,
            )
        collection = axis.scatter(
            [row["cost"]],
            [y],
            marker=row["marker"],
            color=row["color"],
            s=42,
            zorder=3,
        )
        collection.set_gid(row["marker"])
        label = f"acc {row['accuracy']:.3f}"
        if row["pareto"]:
            label = f"{label} Pareto"
        axis.text(
            1.02,
            y,
            label,
            transform=axis.get_yaxis_transform(),
            va="center",
            ha="left",
            fontsize=8,
            clip_on=False,
        )
    if rows:
        axis.set_yticks(range(len(rows)))
        axis.set_yticklabels([row["arm"] for row in rows])
        axis.set_ylim(len(rows) - 0.5, -0.5)
        _place_legend(
            axis,
            [
                Line2D(
                    [0],
                    [0],
                    marker="o",
                    color=_INK,
                    linestyle="None",
                    label="o = Claude",
                ),
                Line2D(
                    [0],
                    [0],
                    marker="s",
                    color=_INK,
                    linestyle="None",
                    label="s = Melious",
                ),
                Line2D([0], [0], color="0.35", linewidth=1.6, label="line = p50 to p95"),
            ],
        )
    xs = [row["cost"] for row in rows]
    xs.extend(row["p95"] for row in rows if row["p95"] is not None and row["p95"] > 0)
    if xs:
        _set_log_ticks(axis, _COST_TICKS, _format_usd, xs)


_LATENCY_JITTER = 0.18
_COST_TICKS = (0.001, 0.002, 0.005, 0.01, 0.02, 0.05)
_LATENCY_TICKS = (3, 5, 10, 30, 100, 300)
_FAILED_MARKER_SIZE = 80
_FAILED_MARKER_WIDTH = 2.0


def _latency_points(
    stats: list[ArmStats],
    calls: list[StoredRun] | None,
    run_points: list[RunPoint],
) -> list[tuple[str, float, float, bool]]:
    """One plotted call: arm, latency, y with a fixed jitter, and failed."""
    index = {stat.arm: position for position, stat in enumerate(stats)}
    raw: list[tuple[str, float, bool]] = []
    if calls is not None:
        for record in calls:
            latency = record.latency_seconds
            if latency is None or latency <= 0 or record.arm not in index:
                continue
            if record.ok:
                raw.append((record.arm, latency, False))
            elif record.error_kind in {"model", "api"}:
                raw.append((record.arm, latency, True))
    else:
        for point in run_points:
            if point.latency_seconds <= 0 or point.arm not in index:
                continue
            raw.append((point.arm, point.latency_seconds, False))
    rng = random.Random(0)
    plotted: list[tuple[str, float, float, bool]] = []
    for arm, latency, failed in raw:
        y = index[arm] + rng.uniform(-_LATENCY_JITTER, _LATENCY_JITTER)
        plotted.append((arm, latency, y, failed))
    return plotted


def _draw_latency(axis, stats: list[ArmStats], calls, run_points: list[RunPoint]) -> None:
    from matplotlib.lines import Line2D

    plotted = _latency_points(stats, calls, run_points)
    arms = [stat.arm for stat in stats]
    colors = _palette(stats)
    for arm in arms:
        color = colors[arm]
        for failed, marker in ((False, "o"), (True, "x")):
            subset = [item for item in plotted if item[0] == arm and item[3] is failed]
            if not subset:
                continue
            collection = axis.scatter(
                [item[1] for item in subset],
                [item[2] for item in subset],
                marker=marker,
                color=color,
                s=_FAILED_MARKER_SIZE if failed else 28,
                linewidths=_FAILED_MARKER_WIDTH if failed else 0.8,
                zorder=4 if failed else 3,
            )
            collection.set_gid(marker)
    if arms:
        axis.set_yticks(range(len(arms)))
        axis.set_yticklabels(arms)
        axis.set_ylim(len(arms) - 0.5, -0.5)
    if plotted:
        _set_log_ticks(
            axis,
            _LATENCY_TICKS,
            _format_seconds,
            [item[1] for item in plotted],
        )
    axis.set_xlabel("Latency (s)")
    axis.set_ylabel("")
    _place_legend(
        axis,
        [
            Line2D(
                [0],
                [0],
                marker="o",
                color=_INK,
                linestyle="None",
                label="dot = successful call",
            ),
            Line2D(
                [0],
                [0],
                marker="x",
                color=_INK,
                linestyle="None",
                markersize=8,
                markeredgewidth=_FAILED_MARKER_WIDTH,
                label="x = failed call",
            ),
        ],
    )


def _set_log_ticks(axis, ticks: tuple[float, ...], formatter, values: list[float]) -> None:
    """Plain major ticks on a log axis, including the tick that brackets the data."""
    from matplotlib.ticker import FixedLocator, FuncFormatter, NullLocator

    axis.set_xscale("log")
    axis.xaxis.set_major_locator(FixedLocator(ticks))
    axis.xaxis.set_major_formatter(FuncFormatter(formatter))
    axis.xaxis.set_minor_locator(NullLocator())
    low = min(values)
    high = max(values)
    below = [tick for tick in ticks if tick <= low]
    above = [tick for tick in ticks if tick >= high]
    left = min(below[-1] if below else low, low)
    right = max(above[0] if above else high, high)
    axis.set_xlim(left / 1.2, right * 1.15)


def _format_usd(value: float, _pos: float | None) -> str:
    text = f"{value:.3f}".rstrip("0").rstrip(".")
    return f"${text}"


def _format_seconds(value: float, _pos: float | None) -> str:
    return f"{value:.0f}"


def _place_legend(axis, handles) -> None:
    axis.legend(
        handles=handles,
        loc="upper right",
        frameon=True,
        fontsize=8,
        facecolor=_PAPER,
        edgecolor=_INK,
    )


def _load_classifications(path: Path) -> dict[tuple[str, str, str, str], str]:
    if not path.is_file():
        return {}
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        found: dict[tuple[str, str, str, str], str] = {}
        for row in reader:
            key = (row["arm"], row["document"], row["run"], row["field"])
            found[key] = row.get("classification") or ""
        return found


def _fmt_ratio(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value:.3f}"


def _fmt_number(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value:.6f}"


def _fmt_delta(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value:+.3f}"


def _fmt_cost_ratio(cost: float | None, baseline: float | None) -> str:
    """Cost p50 as a multiple of the baseline, e.g. 0.05× (20× cheaper).

    The displayed ratio is rounded. The cheaper or more-expensive factor
    uses the unrounded costs.
    """
    if cost is None or baseline is None or baseline <= 0 or cost <= 0:
        return "—"
    ratio = cost / baseline
    shown = f"{ratio:.2f}"
    if shown == "0.00":
        shown = f"{ratio:.3g}"
    if float(shown) == 1:
        return "1.00×"
    if ratio < 1:
        return f"{shown}× ({_fmt_times(baseline / cost)}× cheaper)"
    return f"{shown}× ({_fmt_times(ratio)}× more expensive)"


def _fmt_times(value: float) -> str:
    nearest = round(value)
    if abs(value - nearest) < 0.05:
        return str(int(nearest))
    return f"{value:.1f}"


_PAPER = "white"
_INK = "black"


def _new_figure():
    import matplotlib.pyplot as plt

    figure, axis = plt.subplots(figsize=(7.0, 4.5), layout="constrained")
    figure.patch.set_facecolor(_PAPER)
    axis.set_facecolor(_PAPER)
    return figure, axis


def _save_plot(figure, axis, path: Path, title: str) -> None:
    import matplotlib.pyplot as plt

    axis.xaxis.label.set_color(_INK)
    axis.yaxis.label.set_color(_INK)
    for text in axis.texts:
        text.set_color(_INK)
    legend = axis.get_legend()
    if legend is not None:
        for text in legend.get_texts():
            text.set_color(_INK)
    figure.suptitle(title, color=_INK)
    figure.savefig(
        path,
        dpi=120,
        facecolor=_PAPER,
        transparent=False,
        bbox_inches="tight",
        pad_inches=0.2,
    )
    plt.close(figure)


def _plot_title(base: str, *, dry_run: bool, preliminary: bool) -> str:
    parts = [base]
    if dry_run:
        parts.append("DRY RUN – synthetic data")
    if preliminary:
        parts.append("preliminary")
    return " — ".join(parts)


def _subtract(left: float | None, right: float | None) -> float | None:
    if left is None or right is None:
        return None
    return left - right
