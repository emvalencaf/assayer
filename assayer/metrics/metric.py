"""The public metric contract.

A `Metric` declares what it scores (`level`), what it needs (`requires`) and
whether it needs a Judge (`kind`). Built-in and custom metrics share this one
shape, so they run, skip and fail the same way.
"""

import dataclasses
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, fields
from typing import Any, Literal, get_args

from assayer.judges import track_judge
from assayer.models import (
    Case,
    EvaluationFailure,
    Experiment,
    Score,
    Step,
    TokenUsage,
    Trajectory,
    add_usage,
)

MetricLevel = Literal["step", "trajectory", "experiment"]
METRIC_LEVELS = get_args(MetricLevel)
MetricKind = Literal["deterministic", "judge"]
METRIC_KINDS = get_args(MetricKind)
ItemView = Literal["pairs", "groups", "scores"]
ITEM_VIEWS = get_args(ItemView)

_CASE_FIELDS = {f.name for f in fields(Case)}
_REQUIRABLE = {f.name for cls in (Case, Trajectory, Step) for f in fields(cls)}


@dataclass
class Detailed:
    """A metric's value together with the finer-grained Scores behind it.

    Args:
        value: The number in [0, 1] (or boolean) that is the metric's own Score.
        details: Further Scores, such as one per leaf of a state or per tool call;
            emitted after the metric's own Score, which is the mean of them.
        comment: Explanation recorded on the metric's own Score, such as a Judge's reason.
        metadata: Extra data recorded on the metric's own Score.
    """

    value: float | bool
    details: list[Score] = field(default_factory=list)
    comment: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class MetricOutcome:
    """What applying a metric once produced.

    Args:
        scores: The Scores computed; empty when the metric could not be computed.
        failures: Evaluation failures; empty when a Score was computed.
        judge_usage: Tokens the Judge consumed, failed attempts included; None when
            it reported none.
        judge_calls: How many Judge calls were made.
    """

    scores: list[Score] = field(default_factory=list)
    failures: list[EvaluationFailure] = field(default_factory=list)
    judge_usage: TokenUsage | None = None
    judge_calls: int = 0

    def add_judge(self, other: "MetricOutcome") -> None:
        """Add the Judge calls and tokens of another outcome to this one.

        Args:
            other: The outcome whose Judge accounting is added.
        """
        self.judge_calls += other.judge_calls
        self.judge_usage = add_usage(self.judge_usage, other.judge_usage)


@dataclass
class Metric:
    """A named way of scoring a Step, a Trajectory or an Experiment.

    Args:
        name: Name of the metric; becomes the name of its Scores.
        level: What the metric scores: "step", "trajectory" or "experiment".
        fn: Called as `fn(subject, case)`, where subject is a Step, Trajectory or
            Experiment according to `level`, plus the keyword parameters given
            for a Field (see `evaluate`). Returns a number in [0, 1] or a
            boolean; a `Detailed` to add finer-grained Scores to its own; or
            None when the metric does not apply to this subject, which emits
            neither a Score nor an evaluation failure. A missing answer is scored 0
            by the metric itself; an input the metric cannot work without is declared in `requires`.
        requires: Names of the Case fields (such as "expected_output") and of
            the subject fields (such as "final_state") the metric needs. An
            input that is None makes the metric emit no Score and an
            evaluation failure instead. For an Experiment-level metric, every
            Case (or Trajectory) of the Experiment must have it.
        kind: "deterministic", or "judge" when a Judge scores the output.
        item_view: What an Experiment-level metric reads when it scores a property of
            the items of a list Field: "pairs" (one Case per aligned pair, as a corpus),
            "groups" (one Case per (Case, expected item), whose repetitions are that
            item's predictions, for consistency) or "scores" (the Experiment's own Cases
            and Trajectories, for a metric that reads the Scores already computed). See
            docs/adr/0008. Ignored anywhere else.

    Raises:
        ValueError: If name is blank, level, kind or item_view is unknown, or requires
            names a field of no Case, Trajectory or Step.
        TypeError: If fn is not callable.
    """

    name: str
    level: MetricLevel
    fn: Callable[[Any, Case | None], float | bool | Detailed | None]
    requires: tuple[str, ...] = ()
    kind: MetricKind = "deterministic"
    item_view: ItemView = "pairs"

    def __post_init__(self) -> None:
        """Validate the declaration.

        Raises:
            ValueError: If name is blank, level, kind or item_view is unknown, or
                requires names an unknown field.
            TypeError: If fn is not callable.
        """
        if not self.name or not self.name.strip():
            raise ValueError("Metric name cannot be empty or contain only whitespace")
        if self.level not in METRIC_LEVELS:
            raise ValueError(f"level must be one of {METRIC_LEVELS}")
        if self.kind not in METRIC_KINDS:
            raise ValueError(f"kind must be one of {METRIC_KINDS}")
        if self.item_view not in ITEM_VIEWS:
            raise ValueError(f"item_view must be one of {ITEM_VIEWS}")
        if not callable(self.fn):
            raise TypeError("Metric function must be callable")
        unknown = set(self.requires) - _REQUIRABLE
        if unknown:
            raise ValueError(f"requires names unknown fields: {sorted(unknown)}")

    def evaluate(
        self,
        subject: Any,
        case: Case | None = None,
        field: str | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> MetricOutcome:
        """Apply the metric once.

        Args:
            subject: The Step, Trajectory or Experiment, according to `level`.
            case: The Case the subject was produced for, if any.
            field: Dotted path of the output Field the subject and case were cut
                down to; recorded on the Score or failure.
            params: Keyword parameters passed on to `fn`.

        Returns:
            One Score (and the `Detailed` ones, if any), nothing when the metric
            does not apply (`fn` returned None), or one evaluation failure when a
            required input is missing or the metric raised. Never raises and never scores a
            missing input as 0.
        """
        with track_judge() as ledger:
            outcome = self._apply(subject, case, field, params)
        outcome.judge_calls = ledger.calls
        outcome.judge_usage = ledger.usage
        return outcome

    def _apply(
        self,
        subject: Any,
        case: Case | None,
        field: str | None,
        params: Mapping[str, Any] | None,
    ) -> MetricOutcome:
        target_id = repetition = None
        try:
            target_id = self._target_id(subject)
            repetition = self._repetition(subject)
            missing = [name for name in self.requires if _is_missing(name, case, subject)]
            if missing:
                error = f"missing required input: {', '.join(missing)}"
                return MetricOutcome(
                    failures=[
                        EvaluationFailure(self.name, error, target_id, field, repetition=repetition)
                    ]
                )
            result = self.fn(subject, case, **(params or {}))
            if result is None:
                return MetricOutcome()
            detailed = result if isinstance(result, Detailed) else Detailed(value=result)
            score = Score(
                name=self.name,
                value=detailed.value,
                field=field,
                target=self.level,
                target_id=target_id,
                repetition=repetition,
                comment=detailed.comment,
                metadata=detailed.metadata,
            )
        except Exception as exc:
            return MetricOutcome(
                failures=[
                    EvaluationFailure(self.name, str(exc), target_id, field, repetition=repetition)
                ]
            )
        details = [self._with_repetition(d, target_id, repetition) for d in detailed.details]
        return MetricOutcome(scores=[score, *details])

    def _with_repetition(
        self, score: Score, target_id: str | None, repetition: int | None
    ) -> Score:
        """Give a trajectory Score of the subject's Case, without a repetition, the subject's."""
        if (
            score.target == "trajectory"
            and score.repetition is None
            and score.target_id == target_id
        ):
            return dataclasses.replace(score, repetition=repetition)
        return score

    def _repetition(self, subject: Any) -> int | None:
        return subject.repetition if self.level == "trajectory" else None

    def _target_id(self, subject: Any) -> str | None:
        if self.level == "step":
            return subject.id
        if self.level == "trajectory":
            return subject.case_id
        return None


def _is_missing(name: str, case: Case | None, subject: Any) -> bool:
    """Whether a required input is absent from the Case and the subject.

    An Experiment holds many Cases and Trajectories: the input must be on all of them.
    """
    if isinstance(subject, Experiment):
        holders = subject.cases if name in _CASE_FIELDS else subject.trajectories
        return not holders or any(getattr(h, name, None) is None for h in holders)
    return all(getattr(source, name, None) is None for source in (case, subject))
