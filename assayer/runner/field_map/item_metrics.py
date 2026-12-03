"""Experiment-level metrics on the properties of the items of a list Field.

An item has no corpus of its own, so the corpus is made of the aligned pairs of the
Alignments already computed for the Trajectories (read back from their `list_f1`
Scores), see docs/adr/0007. What each metric reads is its `item_view`, see docs/adr/0008.
"""

import dataclasses
from typing import Any

from assayer.metrics import MetricOutcome
from assayer.models import Case, EvaluationFailure, Experiment, Score, Trajectory
from assayer.path import resolve
from assayer.runner.field_map.field_metric import FieldMetric
from assayer.runner.field_map.list_field import ListSpec

Key = tuple[int, ...]


class _LackingError(Exception):
    """An expected list is absent from a Case, or from one of its expected items."""

    def __init__(self, path: str, within_item: bool) -> None:
        owner = "an expected item" if within_item else "a Case"
        super().__init__(f"{owner} has no list at {path!r}")


class _UnrecordedError(Exception):
    """The Experiment holds no Alignment for a list of a Trajectory."""


@dataclasses.dataclass
class _Walk:
    """What one Trajectory's Alignments pair at the level of a list."""

    paired: dict[Key, tuple[Any, Any]]
    missing: int = 0
    extra: int = 0


def score_experiment_items(spec: ListSpec, experiment: Experiment) -> list[MetricOutcome]:
    """Score the Experiment-level properties of a list Field, nested lists included.

    Args:
        spec: A top-level list Field of the field map.
        experiment: Holds the Trajectories, the Cases and the Scores of the list
            Field, whose Alignments are read.

    Returns:
        One outcome per Experiment-level property, in map order.
    """
    index = _alignment_index(experiment)
    outcomes: list[MetricOutcome] = []
    _visit((spec,), (spec.path,), experiment, index, outcomes)
    return outcomes


def _visit(chain, fields, experiment, index, outcomes) -> None:
    for child in chain[-1].properties:
        if isinstance(child, ListSpec):
            _visit(
                (*chain, child),
                (*fields, f"{fields[-1]}.{child.path}"),
                experiment,
                index,
                outcomes,
            )
        elif child.metric.level == "experiment":
            outcomes.append(_score_property(chain, fields, child, experiment, index))


def _alignment_index(experiment: Experiment) -> dict[tuple, dict]:
    """Each recorded Alignment, by (case, repetition, list field, enclosing pairs)."""
    index: dict[tuple, dict] = {}
    for score in experiment.scores:
        if score.name != "list_f1" or not score.metadata:
            continue
        found = score.metadata.get("alignments") or [score.metadata.get("alignment")]
        for alignment in found:
            if alignment is None:
                continue
            within = tuple(tuple(pair) for pair in alignment.get("within", []))
            index[score.target_id, score.repetition, score.field, within] = alignment
    return index


def _expected_items(container: Any, chain, key: Key = ()) -> list[tuple[Key, Any]]:
    """Every expected item at the last level of the chain, keyed by its indexes."""
    value = resolve(container, chain[0].path)
    if not isinstance(value, list):
        raise _LackingError(chain[0].path, within_item=bool(key))
    if len(chain) == 1:
        return [((*key, e), item) for e, item in enumerate(value)]
    return [
        found
        for e, item in enumerate(value)
        for found in _expected_items(item, chain[1:], (*key, e))
    ]


def _walk(trajectory, case, chain, fields, index) -> _Walk:
    walk = _Walk({})
    _descend(
        trajectory,
        case.expected_output,
        trajectory.final_output,
        chain,
        fields,
        index,
        (),
        (),
        walk,
    )
    return walk


def _descend(trajectory, expected, predicted, chain, fields, index, within, key, walk) -> None:
    spec = chain[0]
    expected_list = resolve(expected, spec.path)
    predicted_list = resolve(predicted, spec.path)
    if not isinstance(predicted_list, list):
        predicted_list = []
    found = index.get((trajectory.case_id, trajectory.repetition, fields[-len(chain)], within))
    if found is None:
        raise _UnrecordedError(f"no Alignment of {fields[-len(chain)]!r} was recorded")
    if len(chain) == 1:
        for e, p in found["pairs"]:
            walk.paired[(*key, e)] = (expected_list[e], predicted_list[p])
        walk.missing += len(found["unmatched_expected"])
        walk.extra += len(found["unmatched_predicted"])
        return
    for e, p in found["pairs"]:
        _descend(
            trajectory,
            expected_list[e],
            predicted_list[p],
            chain[1:],
            fields,
            index,
            (*within, (e, p)),
            (*key, e),
            walk,
        )


def _score_property(chain, fields, entry: FieldMetric, experiment, index) -> MetricOutcome:
    field = f"{fields[-1]}.{entry.path}"
    metric = entry.metric

    def failure(error: str) -> MetricOutcome:
        return MetricOutcome(failures=[EvaluationFailure(metric.name, error, None, field)])

    cases = {c.id: c for c in experiment.cases}
    try:
        expected = {c.id: _expected_items(c.expected_output, chain) for c in experiment.cases}
    except _LackingError as lacking:
        return failure(f"missing required input: expected_output ({lacking})")
    try:
        walks = [
            (t, _walk(t, cases[t.case_id], chain, fields, index))
            for t in experiment.trajectories
            if t.case_id in cases
        ]
    except _UnrecordedError as unrecorded:
        return failure(str(unrecorded))
    totals = {
        "aligned_pairs": sum(len(w.paired) for _, w in walks),
        "missing": sum(w.missing for _, w in walks),
        "extra": sum(w.extra for _, w in walks),
    }
    kind = metric.item_view
    if kind == "pairs":
        view = _pairs_view(experiment, walks, entry.path, field)
        empty = not view.trajectories
    elif kind == "groups":
        needs_reference = "expected_output" in metric.requires
        view = _groups_view(experiment, expected, walks, entry.path, field, needs_reference)
        empty = not view.cases
    else:
        view = dataclasses.replace(experiment, scores=_field_scores(experiment, field))
        empty = False
    if empty:
        return failure(
            "nothing to measure: "
            + ("no aligned pair" if kind == "pairs" else "no expected item")
            + f" in {fields[-1]!r}"
        )
    outcome = metric.evaluate(view, field=field, params=entry.params)
    outcome.scores = [_with_totals(s, metric.name, totals) for s in outcome.scores]
    return outcome


def _field_scores(experiment: Experiment, field: str) -> list[Score]:
    return [s for s in experiment.scores if s.field == field]


def _pairs_view(experiment, walks, path, field) -> Experiment:
    cases, trajectories = [], []
    for trajectory, walk in walks:
        for key, (expected_item, predicted_item) in walk.paired.items():
            pair_id = f"{trajectory.case_id}/{trajectory.repetition}/{'.'.join(map(str, key))}"
            cases.append(Case(input=None, id=pair_id, expected_output=resolve(expected_item, path)))
            trajectories.append(
                Trajectory(case_id=pair_id, final_output=resolve(predicted_item, path))
            )
    return dataclasses.replace(
        experiment, cases=cases, trajectories=trajectories, scores=_field_scores(experiment, field)
    )


def _groups_view(experiment, expected, walks, path, field, needs_reference) -> Experiment:
    cases, trajectories = [], []
    by_case: dict[str, list[tuple[Trajectory, _Walk]]] = {}
    for trajectory, walk in walks:
        by_case.setdefault(trajectory.case_id, []).append((trajectory, walk))
    for case in experiment.cases:
        if case.id not in by_case:
            continue
        for key, item in expected[case.id]:
            group_id = f"{case.id}/{'.'.join(map(str, key))}"
            reference = resolve(item, path)
            never_paired = not any(key in walk.paired for _, walk in by_case[case.id])
            if needs_reference and reference is None and never_paired:
                continue  # only a paired item lacking the property fails the metric
            cases.append(Case(input=None, id=group_id, expected_output=reference))
            for trajectory, walk in by_case[case.id]:
                pair = walk.paired.get(key)
                value = resolve(pair[1], path) if pair else None
                trajectories.append(
                    Trajectory(
                        case_id=group_id, repetition=trajectory.repetition, final_output=value
                    )
                )
    return dataclasses.replace(
        experiment, cases=cases, trajectories=trajectories, scores=_field_scores(experiment, field)
    )


def _with_totals(score: Score, name: str, totals: dict[str, int]) -> Score:
    if score.name != name or score.target != "experiment":
        return score
    comment = (
        f"{totals['aligned_pairs']} paired, {totals['missing']} missing, {totals['extra']} extra"
    )
    return dataclasses.replace(
        score,
        metadata={**score.metadata, **totals},
        comment=f"{score.comment} ({comment})" if score.comment else comment,
    )
