"""Consistency metrics: how stable a target's answers are across repetitions of a Case.

Run the Runner with `repetitions=k` and these Experiment-level metrics: each Case's
k Trajectories are measured on their own and the Score is the mean over Cases, so
one Case with erratic answers lowers it. Run per Field, they see that Field only.
"""

import math
import statistics
from collections import Counter
from collections.abc import Callable
from typing import Any

from assayer.metrics.metric import Metric
from assayer.models import Experiment


def _item_view(metric: Metric, view: str) -> Metric:
    """Tell the properties of list items how to build the Experiment this metric reads.

    "groups": one Case per (Case, expected item), whose repetitions are that item's
    predictions. "scores": the Cases and Trajectories as they are, for a metric that reads
    the Scores already computed. A metric without it is read as a corpus metric.
    """
    metric.item_view = view  # type: ignore[attr-defined]  # not a field: the Metric contract stays
    return metric


def _groups(experiment: Experiment) -> list[tuple[list[Any], Any]]:
    """The outputs of each Case's repetitions, with the Case's reference."""
    outputs: dict[str, list[Any]] = {}
    for trajectory in experiment.trajectories:
        outputs.setdefault(trajectory.case_id, []).append(trajectory.final_output)
    return [(outputs[c.id], c.expected_output) for c in experiment.cases if c.id in outputs]


def _mean_over_cases(
    per_case: Callable[[list[Any], Any], float],
) -> Callable[[Experiment, None], float]:
    def mean_over_cases(experiment: Experiment, case=None) -> float:
        groups = _groups(experiment)
        if not groups:
            raise ValueError("no Trajectories to measure")
        return statistics.mean(per_case(*group) for group in groups)

    return mean_over_cases


def _is_multilabel(outputs: list[Any]) -> bool:
    return any(isinstance(o, (list, set)) for o in outputs)


def _number_text(value: Any) -> str:
    """Text of a value, with a whole float written as an integer (`1.0` is `1`)."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _agreement_rate(outputs: list[Any], reference: Any) -> float:
    """Share of the repetitions that gave the most frequent answer."""
    return Counter(map(str, outputs)).most_common(1)[0][1] / len(outputs)


def _entropy(outputs: list[Any], reference: Any) -> float:
    """Shannon entropy of the answers, as a share of the most `len(outputs)` allow."""
    counts = Counter(map(str, outputs))
    if len(outputs) <= 1 or len(counts) == 1:
        return 0.0
    bits = -sum(c / len(outputs) * math.log2(c / len(outputs)) for c in counts.values())
    return bits / math.log2(len(outputs))


def _correct_rate(outputs: list[Any], reference: Any) -> float:
    """Share of the repetitions that equal the reference (as sets for multi-label)."""
    if _is_multilabel(outputs):
        wanted = _as_set(reference)
        if wanted is None:
            return 0.0
        return sum(_as_set(o) == wanted for o in outputs) / len(outputs)
    return sum(_number_text(o) == _number_text(reference) for o in outputs) / len(outputs)


def _as_set(output: Any) -> set | None:
    """The labels of a multi-label output, or None when it is not a collection."""
    try:
        return set(output)
    except TypeError:
        return None


def _pass_at_k(outputs: list[Any], reference: Any) -> float:
    """1 if at least one repetition equals the reference, else 0."""
    return float(_correct_rate(outputs, reference) > 0)


def _recall_at_k(outputs: list[Any], reference: Any) -> float:
    """Share of the reference labels covered by the union of the repetitions."""
    if _is_multilabel(outputs):
        wanted = _as_set(reference)
        if not wanted:  # no reference labels, or not a collection of labels
            return 0.0
        covered = set().union(*(_as_set(o) or set() for o in outputs))
        return len(covered & wanted) / len(wanted)
    return float(str(reference) in {str(o) for o in outputs})


def _scores_by_case(experiment: Experiment, of: str | None, caller: str) -> dict[str, list[float]]:
    """The trajectory-level Scores of a metric, per Case; `of` defaults to the only one."""
    scores = [s for s in experiment.scores if s.target == "trajectory"]
    name = of
    if name is None:
        names = sorted({s.name for s in scores})
        if len(names) != 1:
            raise ValueError(
                f"{caller} needs the metric to measure: {caller}(of=...); "
                f"trajectory-level Scores so far: {names}"
            )
        name = names[0]
    by_case: dict[str, list[float]] = {}
    for score in scores:
        if score.name == name:
            by_case.setdefault(score.target_id, []).append(score.value)
    if not by_case:
        raise ValueError(f"no Scores of metric {name!r} to measure")
    return by_case


def make_score_std(of: str | None = None) -> Metric:
    """Create the metric for how much a metric's Scores vary across a Case's repetitions.

    The sample standard deviation of the Scores that metric `of` gave the k
    Trajectories of a Case, averaged over Cases; 0 for a Case with fewer than two.
    The metric `of` must run before this one.

    Args:
        of: Name of the trajectory-level metric whose Scores are measured. Without
            it, the only trajectory-level metric that scored the output is used.

    Returns:
        The Experiment-level Metric.
    """

    def score_std(experiment: Experiment, case=None) -> float:
        by_case = _scores_by_case(experiment, of, "score_std")
        return statistics.mean(
            statistics.stdev(values) if len(values) > 1 else 0.0 for values in by_case.values()
        )

    return _item_view(Metric(name="score_std", level="experiment", fn=score_std), "scores")


def make_pass_hat_k(
    of: str | None = None, threshold: float = 0.5, name: str = "pass_hat_k"
) -> Metric:
    """Create the pass^k metric: the share of Cases a target solves in all k repetitions.

    A repetition succeeds when its Score for metric `of` is at least `threshold`, and a
    Case counts only when all its k repetitions do; the Score is the share of such
    Cases. It is stricter than `pass_at_k`, which needs one repetition only. The metric
    `of` must run before this one, and every repetition must have its Score: a Case
    with a repetition whose metric failed makes this an evaluation failure, not a miss.

    Args:
        of: Name of the trajectory-level metric whose Scores decide success. Without
            it, the only trajectory-level metric that scored the output is used.
        threshold: Lowest Score that counts as a success. The default 0.5 is the
            midpoint, so it splits a binary metric such as `goal_success` at 1 and
            suits a normalised scale; raise it to be stricter.
        name: Name of the metric; becomes the name of its Score.

    Returns:
        The Experiment-level Metric.

    Raises:
        ValueError: If threshold is outside [0, 1].
    """
    if not 0.0 <= threshold <= 1.0:
        raise ValueError("threshold must be between 0 and 1")

    def pass_hat_k(experiment: Experiment, case=None) -> float:
        by_case = _scores_by_case(experiment, of, "make_pass_hat_k")
        repetitions = Counter(t.case_id for t in experiment.trajectories)
        for case_id, count in repetitions.items():
            if len(by_case.get(case_id, [])) != count:
                raise ValueError(
                    f"Case {case_id!r} has {len(by_case.get(case_id, []))} Scores for "
                    f"{count} repetitions: a repetition was not scored"
                )
        return statistics.mean(
            all(value >= threshold for value in values) for values in by_case.values()
        )

    return _item_view(Metric(name=name, level="experiment", fn=pass_hat_k), "scores")


def register_consistency_metrics(registry) -> None:
    """Register the consistency metrics into a registry.

    Registers agreement_rate, entropy (in bits over `log2(k)`, so within [0, 1]),
    correct_rate, pass_at_k, recall_at_k and score_std (of the only metric that
    scored the output; use `make_score_std` to name one).

    Args:
        registry: The Registry to fill.

    Raises:
        KeyError: If one of the names is already registered.
    """
    without_reference = {"agreement_rate": _agreement_rate, "entropy": _entropy}
    with_reference = {
        "correct_rate": _correct_rate,
        "pass_at_k": _pass_at_k,
        "recall_at_k": _recall_at_k,
    }
    for per_case_fns, requires in ((without_reference, ()), (with_reference, ("expected_output",))):
        for name, per_case in per_case_fns.items():
            metric = Metric(
                name=name, level="experiment", fn=_mean_over_cases(per_case), requires=requires
            )
            registry.register(_item_view(metric, "groups"))
    registry.register(make_score_std())
