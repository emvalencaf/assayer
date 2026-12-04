"""A Field that is a list of objects: how to score it, and its validated form."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal, get_args

from assayer.metrics import Metric
from assayer.runner.field_map import alignment_record
from assayer.runner.field_map.field_metric import FieldMetric

Align = Literal["key", "best_match", "positional"]
ALIGNMENTS = get_args(Align)


@dataclass(frozen=True)
class ListField:
    """How to score a Field that is a list of objects.

    Each predicted item is paired with an expected one (the Alignment), the pairs
    are scored property by property, and the items left without a pair are
    penalised by `list_precision`, `list_recall` and `list_f1` Scores.

    Corpus and consistency (Experiment-level) metrics are accepted on a property and
    give one Score for the whole Experiment, with the full dotted `field` (such as
    `items.name`), nested lists included. They use the Alignments already computed
    for the Trajectories, with no second alignment and no extra Judge calls, and
    take no part in the similarity of "best_match" (a "best_match" list needs a
    trajectory-level property or a nested list). Read these Scores next to `list_f1`,
    which accounts for the unmatched items.

    - *Corpus metrics*: the corpus is every aligned pair of every Trajectory of the
      Experiment, one prediction and reference per pair (a Case run k times counts k
      times; nested lists pool the pairs of every level). Unmatched items, missing or
      extra, are not part of the value and are not turned into `None` predictions; the
      Score's `metadata` has the totals `aligned_pairs`, `missing` and `extra`.
    - *Consistency metrics*: the repetitions' predicted items are grouped by (Case,
      expected item), and the Score is the mean over the groups. An expected item with
      no pair in a repetition counts as `None` for it, so one missing in every
      repetition has `agreement_rate` 1.0; extra items belong to no group. `score_std`
      measures how the mean Score over the paired items of each Trajectory varies
      between repetitions, not each item on its own.
    - *Evaluation failures* (no Score): a Case of the Experiment lacks the expected
      list (also for metrics that need no reference, as the grouping depends on it);
      the metric requires `expected_output` and an expected item lacks the property; or
      there is nothing to measure (no aligned pair, no expected item). An empty
      expected list is valid and only adds no pairs.

    Args:
        properties: Maps the dotted path of a property, relative to an item, to a
            list of metrics as in the field map, or to a nested `ListField` for
            an array inside the item (aligned the same way, recursively).
        align: How items are paired: "best_match" (greedy by descending
            similarity, the mean of the pair's property Scores, ties by
            position), "key" (items with equal `key`) or "positional" (same index).
        key: Property whose value identifies an item; required by "key".
        threshold: Lowest similarity for "best_match" to pair two items.
    """

    properties: Mapping[str, Any]
    align: Align = "best_match"
    key: str | None = None
    threshold: float = 0.5


@dataclass(frozen=True)
class ListSpec:
    """A validated `ListField`, with its properties built into pairs."""

    path: str
    align: Align
    key: str | None
    threshold: float
    properties: list["FieldMetric | ListSpec"]

    @property
    def similarity_name(self) -> str:
        """Name of the Score that stands for this entry when items are compared."""
        return alignment_record.SIMILARITY_NAME

    def metrics(self) -> list[Metric]:
        """The metrics this entry applies, nested properties included."""
        return [metric for entry in self.properties for metric in entry.metrics()]
