"""The Alignment record: how an Alignment of a list Field is stored in Scores.

A list Field gets three Scores (`list_precision`, `list_recall`, `list_f1`), each
carrying the Alignment in its metadata. This module is the only one that writes or
reads that shape. The name `list_f1` also belongs to the metric over scalar lists,
so a Score is a record by its origin (a `ListSpec` entry), never by its name.
"""

import dataclasses
from typing import Any

from assayer.alignment import Alignment
from assayer.models import Experiment, Score, Trajectory

SIMILARITY_NAME = "list_f1"
"""Name of the record Score that stands for a list when the items of its parent are compared."""

_NAMES = ("list_precision", "list_recall", SIMILARITY_NAME)

Index = dict[tuple, dict]


def create(
    alignment: Alignment, n_expected: int, n_predicted: int, field: str, trajectory: Trajectory
) -> list[Score]:
    """The three list Scores of a list Field, each carrying the Alignment.

    Args:
        alignment: The Alignment of the list.
        n_expected: Length of the expected list.
        n_predicted: Length of the predicted list.
        field: Dotted path of the list Field.
        trajectory: The Trajectory scored.
    """
    matched = len(alignment.pairs)
    precision = matched / n_predicted if n_predicted else 1.0
    recall = matched / n_expected if n_expected else 1.0
    if not n_expected and not n_predicted:
        f1 = 1.0
    elif precision + recall:
        f1 = 2 * precision * recall / (precision + recall)
    else:
        f1 = 0.0
    return [
        Score(
            name=name,
            value=value,
            field=field,
            target_id=trajectory.case_id,
            repetition=trajectory.repetition,
            metadata={"alignment": alignment.as_dict()},
            comment=f"{matched} paired, {len(alignment.unmatched_expected)} missing, "
            f"{len(alignment.unmatched_predicted)} extra",
        )
        for name, value in zip(_NAMES, (precision, recall, f1), strict=True)
    ]


def nest(record: Score, pair: list[int]) -> Score:
    """Tag the record of an inner list with the pair of the outer list it was computed in."""
    alignments = _alignments(record)
    tagged = [{**a, "within": [pair, *a.get("within", [])]} for a in alignments]
    return dataclasses.replace(record, metadata={"alignments": tagged})


def merge(records: list[Score], trajectory: Trajectory) -> Score:
    """One record for the same inner list over every pair of the outer list."""
    first = records[0]
    return Score(
        name=first.name,
        value=sum(s.value for s in records) / len(records),
        field=first.field,
        target=first.target,
        target_id=trajectory.case_id,
        repetition=trajectory.repetition,
        metadata={"alignments": [a for s in records for a in _alignments(s)]},
    )


def read(experiment: Experiment) -> Index:
    """Each recorded Alignment, by (case, repetition, list field, enclosing pairs)."""
    index: Index = {}
    for score in experiment.scores:
        if score.name != SIMILARITY_NAME or not score.metadata:
            continue
        for alignment in _alignments(score):
            within = tuple(tuple(pair) for pair in alignment.get("within", []))
            index[score.target_id, score.repetition, score.field, within] = alignment
    return index


def _alignments(record: Score) -> list[dict[str, Any]]:
    found = record.metadata.get("alignments") or [record.metadata.get("alignment")]
    return [a for a in found if a is not None]
