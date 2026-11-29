"""Deterministic ids, so exporting an Experiment again updates what is there."""

import uuid
from collections import Counter

from assayer.models import Experiment, Score, Trajectory

_NAMESPACE = uuid.UUID("5f0f2b6e-3c1d-4a57-9c1e-7a1d6f0b2e11")


def _derive(*parts: object) -> str:
    return uuid.uuid5(_NAMESPACE, "\x1f".join(str(p) for p in parts)).hex


def case_export_id(experiment_name: str, case_id: str) -> str:
    """The id of a Case in a backend."""
    return _derive("case", experiment_name, case_id)


def trajectory_id(experiment_name: str, case_id: str | None, repetition: int) -> str:
    """The id of a Trajectory: stable for the same Experiment name, Case and repetition."""
    return _derive("trajectory", experiment_name, case_id, repetition)


def step_key(trajectory: Trajectory, index: int) -> str:
    """The Step's own id, or its position when it has none."""
    own = trajectory.steps[index].id
    return own if own is not None else f"{trajectory.case_id}/{trajectory.repetition}/{index}"


def step_id(trajectory_export_id: str, key: str) -> str:
    """The id of a Step inside the exported Trajectory `trajectory_export_id`."""
    return _derive("step", trajectory_export_id, key)


def score_ids(experiment: Experiment) -> list[str]:
    """One id per Score of the Experiment, in order.

    A Score is identified by its target, metric and Field. A trajectory Score also by its
    repetition (and a step Score its Case, when the Step id repeats in the Experiment), so its
    id does not depend on the order or on the other Scores. Other Scores sharing those are
    told apart by their order among them.
    """
    step_keys = Counter(
        step_key(t, i) for t in experiment.trajectories for i in range(len(t.steps))
    )

    def scoped(score: Score) -> tuple | None:
        """What tells a Score apart from others of its key: its repetition, and for a step
        whose id repeats in the Experiment, its Case too; None if it has nothing."""
        if score.target == "trajectory" and score.repetition is not None:
            return (score.repetition,)
        if (
            score.target == "step"
            and score.case_id is not None
            and score.repetition is not None
            and step_keys[score.target_id] > 1
        ):
            return (score.case_id, score.repetition)
        return None

    repeated = {_score_key(s) for s in experiment.scores if scoped(s) is not None}
    seen: dict[tuple, int] = {}
    ids = []
    for score in experiment.scores:
        key = _score_key(score)
        scope = scoped(score)
        if scope is not None:
            slot: tuple = (*key, *scope)
            number = seen.get(slot, 0)
            tail = scope if number == 0 else (*scope, "again", number)
        else:
            slot = (*key, None)
            number = seen.get(slot, 0)
            marker = ("unrepeated",) if key in repeated else ()
            tail = (*marker, number)
        seen[slot] = number + 1
        ids.append(_derive("score", experiment.name, *key, *tail))
    return ids


def _score_key(score: Score) -> tuple:
    return (score.target, score.target_id, score.name, score.field)
