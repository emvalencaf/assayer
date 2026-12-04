"""Scores one Field of a Trajectory: a plain Field, or a list Field after Alignment."""

import dataclasses
from collections import defaultdict
from typing import Any

from assayer.alignment import (
    Alignment,
    align_best_match,
    align_by_key,
    align_positional,
)
from assayer.metrics import MetricOutcome
from assayer.models import Case, EvaluationFailure, Experiment, Score, Trajectory
from assayer.path import resolve
from assayer.runner.field_map import alignment_record
from assayer.runner.field_map.field_metric import FieldMetric, is_experiment_level
from assayer.runner.field_map.list_field import ListSpec


@dataclasses.dataclass
class _Scored:
    """An outcome, with the Scores of it that are Alignment records told apart."""

    outcome: MetricOutcome
    records: list[Score] = dataclasses.field(default_factory=list)

    @property
    def others(self) -> list[Score]:
        return [s for s in self.outcome.scores if not any(s is r for r in self.records)]


def score_field(
    entry: FieldMetric | ListSpec, trajectory: Trajectory, case: Case, prefix: str = ""
) -> MetricOutcome:
    """Score one entry of the field map against a Trajectory and its Case.

    Args:
        entry: A metric for a Field, or a list Field.
        trajectory: Its `final_output` holds the Field, relative to `prefix`.
        case: Its `expected_output` holds the expected Field.
        prefix: Dotted path of the container the paths of `entry` are relative to.

    Returns:
        The Scores and evaluation failures, with their `field` set to the full path.
    """
    return _score_entry(entry, trajectory, case, prefix).outcome


def _score_entry(
    entry: FieldMetric | ListSpec, trajectory: Trajectory, case: Case, prefix: str = ""
) -> _Scored:
    """Score an entry, and say which of its Scores are Alignment records.

    A Score is an Alignment record when it came from a `ListSpec`: the name
    `list_f1` alone does not tell, a metric of that name scores a scalar list.
    """
    field = f"{prefix}.{entry.path}" if prefix else entry.path
    predicted = resolve(trajectory.final_output, entry.path)
    expected = resolve(case.expected_output, entry.path)
    if isinstance(entry, ListSpec):
        return _score_list(entry, trajectory, case, field, predicted, expected)
    item_trajectory, item_case = _cut(trajectory, case, predicted, expected)
    outcome = entry.metric.evaluate(
        item_trajectory,
        item_case,
        field=field,
        params=entry.params,
    )
    return _Scored(outcome)


def score_experiment_field(entry: FieldMetric, experiment: Experiment) -> MetricOutcome:
    """Score one Field over a whole Experiment with an Experiment-level metric.

    The metric sees an Experiment cut down to the Field: each Trajectory's
    `final_output` and each Case's `expected_output` are the Field's values, and
    only the Scores already computed for that Field remain.

    Args:
        entry: An Experiment-level metric for a Field.
        experiment: The Experiment holding the Trajectories, Cases and Scores.

    Returns:
        The Score or evaluation failure, with `field` set to the path.
    """
    view = dataclasses.replace(
        experiment,
        trajectories=[
            dataclasses.replace(t, final_output=resolve(t.final_output, entry.path))
            for t in experiment.trajectories
        ],
        cases=[
            dataclasses.replace(c, expected_output=resolve(c.expected_output, entry.path))
            for c in experiment.cases
        ],
        scores=[s for s in experiment.scores if s.field == entry.path],
    )
    return entry.metric.evaluate(view, field=entry.path, params=entry.params)


def _cut(
    trajectory: Trajectory, case: Case, predicted: Any, expected: Any
) -> tuple[Trajectory, Case]:
    """Narrow a Trajectory and its Case down to one Field's (or item's) values."""
    return (
        dataclasses.replace(trajectory, final_output=predicted),
        dataclasses.replace(case, expected_output=expected),
    )


def _score_list(
    spec: ListSpec,
    trajectory: Trajectory,
    case: Case,
    field: str,
    predicted: Any,
    expected: Any,
) -> _Scored:
    if not isinstance(expected, list):
        error = (
            "missing required input: expected_output"
            if expected is None
            else (f"expected_output must be a list, got {type(expected).__name__}")
        )
        failure = EvaluationFailure(
            "list_alignment", error, trajectory.case_id, field, repetition=trajectory.repetition
        )
        return _Scored(MetricOutcome(failures=[failure]))
    if not isinstance(predicted, list):
        predicted = []  # no answer, or not a list: nothing was predicted

    cache: dict[tuple[int, int], _Scored] = {}

    def outcome_of(e: int, p: int) -> _Scored:
        if (e, p) not in cache:
            cache[e, p] = _score_item(
                spec.properties, trajectory, case, field, predicted[p], expected[e]
            )
        return cache[e, p]

    def similarity(e: int, p: int) -> float:
        return _similarity(outcome_of(e, p).outcome, spec, field)

    alignment = _align(spec, expected, predicted, similarity)

    outcome = MetricOutcome()
    for scored in cache.values():  # every pair tried to align costs, paired or not
        outcome.add_judge(scored.outcome)
    others: dict[tuple[str | None, str], list[Score]] = defaultdict(list)
    nested: dict[tuple[str | None, str], list[Score]] = defaultdict(list)
    for e, p in alignment.pairs:
        scored = outcome_of(e, p)
        outcome.failures.extend(scored.outcome.failures)
        for score in scored.others:
            others[score.field, score.name].append(score)
        for score in scored.records:
            nested[score.field, score.name].append(alignment_record.nest(score, [e, p]))
    records = [alignment_record.merge(g, trajectory) for g in nested.values()]
    records.extend(
        alignment_record.create(alignment, len(expected), len(predicted), field, trajectory)
    )
    outcome.scores.extend(_mean(g, trajectory) for g in others.values())
    outcome.scores.extend(records)
    return _Scored(outcome, records)


def _align(spec: ListSpec, expected: list, predicted: list, similarity) -> Alignment:
    if spec.align == "key":
        return align_by_key(expected, predicted, spec.key)
    if spec.align == "positional":
        return align_positional(len(expected), len(predicted))
    return align_best_match(len(expected), len(predicted), similarity, spec.threshold)


def _score_item(
    properties: list[FieldMetric | ListSpec],
    trajectory: Trajectory,
    case: Case,
    field: str,
    predicted: Any,
    expected: Any,
) -> _Scored:
    item_trajectory, item_case = _cut(trajectory, case, predicted, expected)
    outcome = MetricOutcome()
    records: list[Score] = []
    for child in properties:
        if is_experiment_level(child):
            continue  # an item has no corpus: the Runner scores it over the aligned pairs
        result = _score_entry(child, item_trajectory, item_case, prefix=field)
        outcome.scores.extend(result.outcome.scores)
        outcome.failures.extend(result.outcome.failures)
        outcome.add_judge(result.outcome)
        records.extend(result.records)
    return _Scored(outcome, records)


def _similarity(item: MetricOutcome, spec: ListSpec, field: str) -> float:
    """Mean of the item's property Scores; a nested list counts as its `list_f1`."""
    values = []
    for child in spec.properties:
        child_field = f"{field}.{child.path}"
        if is_experiment_level(child):
            continue
        wanted = child.similarity_name
        values.extend(s.value for s in item.scores if s.field == child_field and s.name == wanted)
    return sum(values) / len(values) if values else 0.0


def _mean(scores: list[Score], trajectory: Trajectory) -> Score:
    first = scores[0]
    return Score(
        name=first.name,
        value=sum(s.value for s in scores) / len(scores),
        field=first.field,
        target=first.target,
        target_id=trajectory.case_id,
        repetition=trajectory.repetition,
        metadata={"aligned_pairs": len(scores)},
    )
