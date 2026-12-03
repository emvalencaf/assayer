"""The aligned pairs of the items of a list Field, read back from recorded Alignments."""

import dataclasses
from typing import Any

from assayer.models import Case, Experiment, Trajectory
from assayer.path import resolve
from assayer.runner.field_map.list_field import ListSpec

Key = tuple[int, ...]
Index = dict[tuple, dict]


class LackingError(Exception):
    """An expected list is absent from a Case, or from one of its expected items."""

    def __init__(self, path: str, within_item: bool) -> None:
        owner = "an expected item" if within_item else "a Case"
        super().__init__(f"{owner} has no list at {path!r}")


class UnrecordedError(Exception):
    """The Experiment holds no Alignment for a list of a Trajectory."""


@dataclasses.dataclass
class Pairing:
    """What one Trajectory's Alignments pair at the last level of a chain of lists."""

    paired: dict[Key, tuple[Any, Any]] = dataclasses.field(default_factory=dict)
    missing: int = 0
    extra: int = 0


@dataclasses.dataclass(frozen=True)
class ListChain:
    """A top-level list Field and the lists nested in it down to the one being scored.

    Args:
        specs: The ListSpec of each level, outermost first.
        fields: The dotted Field of each level, as in the `field` of its Scores.
        index: The recorded Alignments, see `alignment_index`.
    """

    specs: tuple[ListSpec, ...]
    fields: tuple[str, ...]
    index: Index

    def nested(self, spec: ListSpec) -> "ListChain":
        """The chain extended with a list nested in the last level."""
        return ListChain(
            (*self.specs, spec), (*self.fields, f"{self.fields[-1]}.{spec.path}"), self.index
        )

    @property
    def last(self) -> ListSpec:
        """The list whose items are scored."""
        return self.specs[-1]

    @property
    def last_field(self) -> str:
        """The dotted Field of the list whose items are scored."""
        return self.fields[-1]


def alignment_index(experiment: Experiment) -> Index:
    """Each recorded Alignment, by (case, repetition, list field, enclosing pairs)."""
    index: Index = {}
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


def expected_items(container: Any, chain: ListChain, key: Key = (), level: int = 0):
    """Every expected item at the last level of the chain, keyed by its indexes."""
    value = resolve(container, chain.specs[level].path)
    if not isinstance(value, list):
        raise LackingError(chain.specs[level].path, within_item=bool(key))
    if level == len(chain.specs) - 1:
        return [((*key, n), item) for n, item in enumerate(value)]
    return [
        found
        for n, item in enumerate(value)
        for found in expected_items(item, chain, (*key, n), level + 1)
    ]


def pair_items(trajectory: Trajectory, case: Case, chain: ListChain) -> Pairing:
    """Pair the items of a Trajectory at the last level of the chain.

    Raises:
        UnrecordedError: If an Alignment the pairing needs was not recorded.
    """
    pairing = Pairing()
    _descend(trajectory, case.expected_output, trajectory.final_output, chain, 0, (), (), pairing)
    return pairing


def _descend(trajectory, expected, predicted, chain, level, within, key, pairing) -> None:
    path = chain.specs[level].path
    field = chain.fields[level]
    expected_list = resolve(expected, path)
    predicted_list = resolve(predicted, path)
    if not isinstance(expected_list, list):
        expected_list = []
    if not isinstance(predicted_list, list):
        predicted_list = []
    found = chain.index.get((trajectory.case_id, trajectory.repetition, field, within))
    if found is None:
        raise UnrecordedError(f"no Alignment of {field!r} was recorded")
    last = level == len(chain.specs) - 1
    for expected_at, predicted_at in found["pairs"]:
        if last:
            pairing.paired[(*key, expected_at)] = (
                expected_list[expected_at],
                predicted_list[predicted_at],
            )
        else:
            _descend(
                trajectory,
                expected_list[expected_at],
                predicted_list[predicted_at],
                chain,
                level + 1,
                (*within, (expected_at, predicted_at)),
                (*key, expected_at),
                pairing,
            )
    if last:
        pairing.missing += len(found["unmatched_expected"])
        pairing.extra += len(found["unmatched_predicted"])
