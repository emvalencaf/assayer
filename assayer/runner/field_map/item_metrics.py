"""Experiment-level metrics on the properties of the items of a list Field.

An item has no corpus of its own, so the corpus is made of the aligned pairs of the
Alignments already computed for the Trajectories (read back from their `list_f1`
Scores), see docs/adr/0007. What each metric reads is its `item_view`, see docs/adr/0008.
"""

import dataclasses

from assayer.metrics import MetricOutcome
from assayer.models import Case, EvaluationFailure, Experiment, Score, Trajectory
from assayer.path import resolve
from assayer.runner.field_map import alignment_record
from assayer.runner.field_map.field_metric import FieldMetric, is_experiment_level
from assayer.runner.field_map.item_walk import (
    LackingError,
    ListChain,
    Pairing,
    UnrecordedError,
    expected_items,
    pair_items,
)
from assayer.runner.field_map.list_field import ListSpec

_NOTHING = {"pairs": "no aligned pair", "groups": "no expected item"}


def score_experiment_items(spec: ListSpec, experiment: Experiment) -> list[MetricOutcome]:
    """Score the Experiment-level properties of a list Field, nested lists included.

    Args:
        spec: A top-level list Field of the field map.
        experiment: Holds the Trajectories, the Cases and the Scores of the list
            Field, whose Alignments are read.

    Returns:
        One outcome per Experiment-level property, in map order.
    """
    chain = ListChain((spec,), (spec.path,), alignment_record.read(experiment))
    return _visit(chain, experiment)


def _visit(chain: ListChain, experiment: Experiment) -> list[MetricOutcome]:
    outcomes: list[MetricOutcome] = []
    for child in chain.last.properties:
        if isinstance(child, ListSpec):
            outcomes.extend(_visit(chain.nested(child), experiment))
        elif is_experiment_level(child):
            outcomes.append(_score_property(chain, child, experiment))
    return outcomes


def _score_property(chain: ListChain, entry: FieldMetric, experiment: Experiment) -> MetricOutcome:
    field = f"{chain.last_field}.{entry.path}"
    metric = entry.metric

    def failure(error: str) -> MetricOutcome:
        return MetricOutcome(failures=[EvaluationFailure(metric.name, error, None, field)])

    cases = {c.id: c for c in experiment.cases}
    try:
        expected = {c.id: expected_items(c.expected_output, chain) for c in experiment.cases}
    except LackingError as lacking:
        return failure(f"missing required input: expected_output ({lacking})")
    try:
        pairings = [
            (t, pair_items(t, cases[t.case_id], chain))
            for t in experiment.trajectories
            if t.case_id in cases
        ]
    except UnrecordedError as unrecorded:
        return failure(str(unrecorded))
    totals = {
        "aligned_pairs": sum(len(p.paired) for _, p in pairings),
        "missing": sum(p.missing for _, p in pairings),
        "extra": sum(p.extra for _, p in pairings),
    }
    view_name = metric.item_view
    if view_name == "pairs":
        view = _pairs_view(experiment, pairings, entry.path, field)
        empty = not view.trajectories
    elif view_name == "groups":
        needs_reference = "expected_output" in metric.requires
        view = _groups_view(experiment, expected, pairings, entry.path, field, needs_reference)
        empty = not view.cases
    else:
        view = dataclasses.replace(experiment, scores=_field_scores(experiment, field))
        empty = not view.scores
    if empty:
        what = _NOTHING.get(view_name, f"no Score of {field!r}")
        return failure(f"nothing to measure: {what} in {chain.last_field!r}")
    outcome = metric.evaluate(view, field=field, params=entry.params)
    outcome.scores = [_with_totals(s, metric.name, totals) for s in outcome.scores]
    return outcome


def _field_scores(experiment: Experiment, field: str) -> list[Score]:
    return [s for s in experiment.scores if s.field == field]


def _pairs_view(experiment, pairings, path, field) -> Experiment:
    cases, trajectories = [], []
    for trajectory, pairing in pairings:
        for key, (expected_item, predicted_item) in pairing.paired.items():
            pair_id = f"{trajectory.case_id}/{trajectory.repetition}/{'.'.join(map(str, key))}"
            cases.append(Case(input=None, id=pair_id, expected_output=resolve(expected_item, path)))
            trajectories.append(
                Trajectory(case_id=pair_id, final_output=resolve(predicted_item, path))
            )
    return dataclasses.replace(
        experiment, cases=cases, trajectories=trajectories, scores=_field_scores(experiment, field)
    )


def _groups_view(experiment, expected, pairings, path, field, needs_reference) -> Experiment:
    cases, trajectories = [], []
    by_case: dict[str, list[tuple[Trajectory, Pairing]]] = {}
    for trajectory, pairing in pairings:
        by_case.setdefault(trajectory.case_id, []).append((trajectory, pairing))
    for case in experiment.cases:
        if case.id not in by_case:
            continue
        for key, item in expected[case.id]:
            group_id = f"{case.id}/{'.'.join(map(str, key))}"
            reference = resolve(item, path)
            never_paired = not any(key in pairing.paired for _, pairing in by_case[case.id])
            if needs_reference and reference is None and never_paired:
                continue  # only a paired item lacking the property fails the metric
            cases.append(Case(input=None, id=group_id, expected_output=reference))
            for trajectory, pairing in by_case[case.id]:
                pair = pairing.paired.get(key)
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
