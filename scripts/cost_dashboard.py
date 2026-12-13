"""Render the cost and time of developing Assayer as one self-contained local HTML page.

The page holds costs and the project is public: it is only ever written to a git-ignored
file. It has no script and loads nothing. Every bar sits next to its number as text.
"""

import sys
from html import escape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import cost_aggregate as aggregate
from cost_classify import FIX, PHASES, UNCLASSIFIED, classify
from cost_rows import NANO

TOP = 15
_STYLE = """
:root { color-scheme: light dark; --surface: #fcfcfb; --ink: #0b0b0b; --muted: #52514e;
  --line: #e4e3df; --bar: #2a78d6; }
@media (prefers-color-scheme: dark) { :root { --surface: #1a1a19; --ink: #ffffff;
  --muted: #c3c2b7; --line: #383835; --bar: #3987e5; } }
body { background: var(--surface); color: var(--ink); max-width: 70rem; margin: 2rem auto;
  padding: 0 1rem; font: 14px/1.5 system-ui, sans-serif; }
table { border-collapse: collapse; margin: .5rem 0 1rem; }
th, td { text-align: left; vertical-align: top; padding: .25rem .75rem .25rem 0;
  border-bottom: 1px solid var(--line); font-variant-numeric: tabular-nums; }
.track { display: inline-block; width: 10rem; margin-right: .5rem; }
.bar { display: block; height: .7rem; background: var(--bar); border-radius: 0 4px 4px 0; }
.note { color: var(--muted); }
details { margin: .25rem 0; }
"""


def _money(nano):
    if nano is None:
        return "unknown"
    if 0 < nano < NANO / 100:
        return "under $0.01"
    return f"${nano / NANO:,.2f}"


def _time(seconds):
    if seconds is None:
        return "unknown"
    if seconds < 60:
        return f"{seconds:.0f} s"
    hours, minutes = divmod(round(seconds / 60), 60)
    return f"{hours} h {minutes:02d} min" if hours else f"{minutes} min"


def _days(days):
    return "unknown" if days is None else f"{days:.1f} d"


def _count(number, noun):
    return f"{number} {noun}{'' if number == 1 else 's'}"


def _table(headers, rows):
    """A table of cells that are already HTML."""
    if not rows:
        return "<p class='note'>None.</p>"
    head = "".join(f"<th>{header}</th>" for header in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
    return f"<table><tr>{head}</tr>{body}</table>"


def _bar(value, largest, written):
    width = 100 * value / largest if value and largest else 0
    return (
        f"<span class='track'><span class='bar' style='width:{width:.1f}%' "
        f"title='{written}'></span></span> {written}"
    )


def _chart(label, items):
    """Money and active time of ``(name, Total)`` items, each measure on its own scale."""
    cost = max((total.cost or 0 for _, total in items), default=0)
    seconds = max((total.seconds or 0 for _, total in items), default=0)
    return _table(
        (label, "Cost", "Active agent time", "Rows", "Rows of unknown cost"),
        [
            (
                escape(name),
                _bar(total.cost, cost, _money(total.cost)),
                _bar(total.seconds, seconds, _time(total.seconds)),
                total.rows,
                total.unknown_cost,
            )
            for name, total in items
        ],
    )


def _totals_by(rows, key, names):
    return [(name, aggregate.total([row for row in rows if row[key] == name])) for name in names]


def _totals(rows):
    everything = aggregate.total(rows)
    tokens = {}
    for row in rows:
        for model, kinds in row["tokens"].items():
            found = tokens.setdefault(model, {})
            for kind, count in kinds.items():
                found[kind] = found.get(kind, 0) + count
    kinds = sorted({kind for found in tokens.values() for kind in found})
    return (
        f"<p><strong>All: {_money(everything.cost)}, {_time(everything.seconds)}, "
        f"{_count(everything.rows, 'row')}</strong> (a row is a segment of a session, or an "
        "Actions run without a transcript).</p>"
        + _chart("Where it ran", _totals_by(rows, "source", ("local", "factory")))
        + _chart("Side", _totals_by(rows, "side", ("upstream", "downstream", UNCLASSIFIED)))
        + _chart(
            "Product or factory",
            _totals_by(rows, "kind", ("product", "factory", "mixed", "undefined")),
        )
        + _table(
            ("Tokens per model", *(escape(kind.replace("_", " ")) for kind in kinds)),
            [
                (escape(model), *(f"{found.get(kind, 0):,}" for kind in kinds))
                for model, found in sorted(tokens.items())
            ],
        )
    )


def _phases(rows):
    rework = aggregate.total([row for row in rows if row["rework"]])
    return _chart("Phase", _totals_by(rows, "phase", PHASES)) + (
        f"<p>Rework (planning after the issue was ready, counted as upstream): "
        f"{_count(rework.rows, 'row')}, {_money(rework.cost)}, {_time(rework.seconds)}.</p>"
    )


def _review(rows):
    fixes = [row for row in rows if row["phase"] == FIX]
    pairs = sorted({(row["fix"]["origin"], row["fix"]["place"]) for row in fixes})
    of_pair = [
        (
            f"from {origin} review, fixed {place}",
            aggregate.total(
                [r for r in fixes if (r["fix"]["origin"], r["fix"]["place"]) == (origin, place)]
            ),
        )
        for origin, place in pairs
    ]
    return (
        _chart("Review or fix", _totals_by(rows, "phase", ("verification", FIX)))
        + "<h3>Origin of the review and where it was fixed</h3>"
        + _chart("Fix after review", of_pair)
        + "<p class='note'>A mixed origin means more than one review came with no fix between "
        "them; its cost is not split. A review called inside another skill opens no fix.</p>"
    )


def _calendar(rows, github):
    stages = aggregate.stage_days(rows, github)
    largest = max((stage.median or 0 for _, stage in stages), default=0)
    table = _table(
        ("Stage", "Median", "Issues counted", "Left out", "Individual values"),
        [
            (
                name,
                _bar(stage.median, largest, _days(stage.median)),
                len(stage.values),
                f"left out: {stage.left_out}",
                ", ".join(f"#{number} {_days(value)}" for number, value in stage.values) or "none",
            )
            for name, stage in stages
        ],
    )
    return (
        "<p class='note'>Delivered top-level issues. A stage with a missing or out-of-order "
        "date is left out of its bar, not estimated.</p>" + table
    )


def _name(number, issues):
    title = issues.get(str(number), {}).get("title") or "title unknown"
    return f"#{number} {escape(title)}"


def _family(entry, issues, depth=0):
    """One line for the issue and one for each sub-issue under it, indented."""
    lines = [
        (
            "&nbsp;&nbsp;&nbsp;" * depth + _name(entry.number, issues),
            _money(entry.total.cost),
            _time(entry.total.seconds),
            _money(entry.own.cost),
            _time(entry.own.seconds),
            entry.total.unknown_cost,
        )
    ]
    for child in entry.children:
        lines += _family(child, issues, depth + 1)
    return lines


def _ranking(entries, issues, field, written):
    ranked = sorted(entries, key=lambda e: (-(getattr(e.total, field) or 0), e.number))
    largest = max((getattr(e.total, field) or 0 for e in ranked), default=0)
    headers = ("Issue", "Cost", "Active time", "Own cost", "Own time", "Rows of unknown cost")
    parts = []
    for entry in ranked:
        value = getattr(entry.total, field)
        parts.append(
            f"<details><summary>{_bar(value, largest, written(value))} "
            f"{_name(entry.number, issues)} "
            f"({_count(len(entry.children), 'sub-issue')})</summary>"
            f"{_table(headers, _family(entry, issues))}</details>"
        )
    if rest := parts[TOP:]:
        parts[TOP:] = [
            f"<details><summary>{_count(len(rest), 'more issue')}</summary>"
            f"{''.join(rest)}</details>"
        ]
    unknown = sum(getattr(entry.total, field) is None for entry in entries)
    return "".join(parts) + (
        f"<p class='note'>{_count(len(ranked), 'top-level issue')} with rows; "
        f"sub-issues are included in their parent. Wholly unknown: {unknown}.</p>"
    )


def _delivered(entries, issues):
    cost, seconds = aggregate.delivered_medians(entries, issues)
    numbers = aggregate.delivered_top_level(issues)
    partial = sum(
        entry.number in numbers and entry.total.cost is not None and entry.total.unknown_cost > 0
        for entry in entries
    )
    of_cost, of_seconds = dict(cost.values), dict(seconds.values)
    return (
        "<p>Delivered means closed as completed. Median over delivered top-level issues "
        f"({len(numbers)}), sub-issues included.</p>"
        f"<p><strong>Median cost: {_money(cost.median)}</strong> "
        f"({_count(cost.left_out, 'issue')} left out)</p>"
        f"<p><strong>Median active time: {_time(seconds.median)}</strong> "
        f"({_count(seconds.left_out, 'issue')} left out)</p>"
        f"<p class='note'>Counted with some rows of unknown cost, so too low: {partial}.</p>"
        + _table(
            ("Issue", "Cost", "Active time"),
            [(_name(n, issues), _money(of_cost.get(n)), _time(of_seconds.get(n))) for n in numbers],
        )
    )


def _waste(rows, github):
    issues, pulls = github.get("issues", {}), github.get("pulls", {})
    repeated = aggregate.repeated_implements(rows)
    runs = aggregate.runs_without_pull(rows)
    unlinked = aggregate.runs_of_unknown_link(rows)
    closed = aggregate.closed_unmerged(rows, pulls)

    def spent(total):
        if not total.rows:
            return ("no rows", "no rows")
        return (_money(total.cost), _time(total.seconds))

    return (
        f"<h3>Repeated implement sessions: {_count(len(repeated), 'issue')}</h3>"
        "<p class='note'>A spec with several tickets can need several sessions.</p>"
        + _table(
            ("Issue", "Sessions", "Cost", "Active time"),
            [(_name(n, issues), count, *spent(total)) for n, count, total in repeated],
        )
        + f"<h3>Factory implement runs without a pull request: {len(runs)}</h3>"
        + _table(
            ("Actions run", "Cost", "Active time"),
            [(escape(str(run_id)), *spent(total)) for run_id, total in runs],
        )
        + f"<h3>Factory implement runs with an unknown link: {len(unlinked)}</h3>"
        "<p class='note'>Not a waste signal: no issue is known for them, so neither is "
        "whether they have a pull request.</p>"
        + _table(
            ("Actions run", "Cost", "Active time"),
            [(escape(str(run_id)), *spent(total)) for run_id, total in unlinked],
        )
        + f"<h3>Pull requests closed without merge: {len(closed)}</h3>"
        + _table(
            ("Pull request", "Cost", "Active time", "Rows"),
            [(f"#{number}", *spent(total), total.rows) for number, total in closed],
        )
    )


def _missing(rows, github, entries):
    def line(label, found):
        total = aggregate.total(found)
        return (
            f"<li>{label}: {_count(total.rows, 'row')}, {_money(total.cost)} cost, "
            f"{_time(total.seconds)} active</li>"
        )

    unknown = [row for row in rows if row["cost_nanousd"] is None]
    lasted = [r["recorded_duration_ms"] for r in unknown if r["recorded_duration_ms"] is not None]
    incomplete = {r["session_id"] for r in rows if r["cost_incomplete"]}
    cost, seconds = aggregate.delivered_medians(entries, github.get("issues", {}))
    left_out = [(name, stage.left_out) for name, stage in aggregate.stage_days(rows, github)]
    left_out += [("median cost", cost.left_out), ("median time", seconds.left_out)]
    return (
        "<ul>"
        + line("Unclassified", [row for row in rows if row["phase"] == UNCLASSIFIED])
        + line("No issue", [row for row in rows if row["issue"] is None])
        + f"<li>Unknown cost: {_count(len(unknown), 'row')}, "
        f"{_time(aggregate.total(unknown).seconds)} of active time, "
        f"{_time(sum(lasted) / 1000 if lasted else None)} of recorded duration</li>"
        f"<li>Unknown active time: {_count(aggregate.total(rows).unknown_seconds, 'row')}</li>"
        f"<li>Sessions with usage after their last cost record, so too low: "
        f"{len(incomplete)}</li>"
        "<li>Issues left out of a bar or median: "
        + ", ".join(f"{name} {count}" for name, count in left_out)
        + "</li></ul>"
    )


def _caveats(rows):
    classified = [row for row in rows if row["phase"] != UNCLASSIFIED]
    alone = [row for row in classified if row["by_skill"]]
    total = aggregate.total(alone)
    return (
        "<ul><li>Cost is an API equivalent, not a bill. No price table estimates an unknown "
        "cost.</li>"
        "<li>The apportionment of a session's cost to its segments is approximate; the total "
        "of a session is the recorded one.</li>"
        f"<li>Classified by skill alone: {len(alone)} of {len(classified)} classified rows "
        f"({_money(total.cost)}, {_time(total.seconds)}). With no ready date for an issue, the "
        "skill or factory task alone decided upstream or downstream.</li></ul>"
    )


def render(rows, github, collected_at):
    """The page for the whole stored history.

    Args:
        rows: Every stored segment row, in any order.
        github: The stored ``issues``, ``pulls`` and ``runs``.
        collected_at: When the data was collected, or None.

    Returns:
        A complete HTML document as a string.
    """
    rows = classify(rows, github)
    issues = github.get("issues", {})
    entries = aggregate.by_issue(rows, issues)
    if rows:
        sections = (
            ("Totals", _totals(rows)),
            ("Money and active agent time per phase", _phases(rows)),
            ("Review against fix after review", _review(rows)),
            ("Calendar time per stage", _calendar(rows, github)),
            ("Most expensive issues", _ranking(entries, issues, "cost", _money)),
            ("Slowest issues", _ranking(entries, issues, "seconds", _time)),
            ("Delivered issues", _delivered(entries, issues)),
            ("Waste signals", _waste(rows, github)),
            ("What is missing", _missing(rows, github, entries)),
        )
        body = _caveats(rows) + "".join(f"<h2>{title}</h2>{part}" for title, part in sections)
    else:
        body = "<p>There is no data to show.</p>"
    when = collected_at.strftime("%Y-%m-%d %H:%M UTC") if collected_at else "never"
    return (
        "<!DOCTYPE html>\n<html lang='en'><head><meta charset='utf-8'>"
        "<meta http-equiv='Content-Security-Policy' "
        "content=\"default-src 'none'; style-src 'unsafe-inline'\">"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>Assayer cost and time</title><style>{_STYLE}</style></head><body>"
        "<h1>Cost and time of developing Assayer</h1>"
        f"<p class='note'>Private: do not publish or share. Collected: {when}.</p>"
        f"{body}</body></html>\n"
    )
