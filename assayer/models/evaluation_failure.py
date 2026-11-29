from dataclasses import dataclass


@dataclass
class EvaluationFailure:
    """A metric that could not be computed, kept as data instead of raised.

    Args:
        metric: Name of the metric that failed.
        error: Error message.
        target_id: Id of the Step or Trajectory being scored, if any.
        field: Dotted path of the output Field being scored, if any.
        repetition: Repetition of the Trajectory being scored (trajectory or step level).
        case_id: `case_id` of the Trajectory of the Step being scored, for a step-level failure.
    """

    metric: str
    error: str
    target_id: str | None = None
    field: str | None = None
    repetition: int | None = None
    case_id: str | None = None
