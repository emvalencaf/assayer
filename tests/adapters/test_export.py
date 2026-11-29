import pytest

from assayer.adapters import (
    AdapterCallError,
    InMemoryAdapter,
    plan_export,
    run_export,
    score_ids,
)
from assayer.metrics.metric import Metric
from assayer.models import Case, Dataset, Experiment, Score, Step, Trajectory
from assayer.runner import Runner

_STEP = Metric(name="sm", level="step", fn=lambda s, c: 1.0)
_ALWAYS = Metric(name="m", level="trajectory", fn=lambda t, c: 1.0)


def _plan():
    experiment = Runner(lambda v: v).run(Dataset("d", [Case(input="a", id="c1")]))
    return plan_export(experiment)


def test_plan_lists_cases_then_trajectories_with_their_steps():
    plan = _plan()

    assert [p.item.target_kind for p in plan.items] == ["case", "trajectory", "step"]
    assert plan.notes == []


def test_auth_failure_skips_every_item_after_it():
    plan = _plan()

    def send(entry):
        if entry.item.target_kind == "trajectory":
            raise AdapterCallError("auth", "no")

    report = run_export(plan, send)

    assert [i.target_kind for i in report.confirmed] == ["case"]
    assert [f.kind for f in report.failed] == ["auth"]
    assert [i.target_kind for i in report.skipped] == ["step"]


def test_an_unexpected_exception_becomes_an_unknown_failure():
    def send(entry):
        raise RuntimeError("boom")

    report = run_export(_plan(), send)

    assert {f.kind for f in report.failed} == {"unknown"}
    assert report.failed[0].message == "RuntimeError: boom"


def _step_scored(step_id="s1", repetitions=3, cases=("c1", "c2")):
    target = lambda v: Trajectory(steps=[Step(kind="tool", id=step_id, name="t")])
    runner = Runner(target, [_STEP], repetitions=repetitions)
    return runner.run(Dataset("d", [Case(input="a", id=c) for c in cases]))


def _scored(metrics, repetitions=3, cases=("c1",)):
    runner = Runner(lambda v: v, metrics, repetitions=repetitions)
    return runner.run(Dataset("d", [Case(input="a", id=c) for c in cases]))


def _linked_repetitions(experiment):
    """Map each exported Score (in order) to the repetition of the Trajectory it is linked to."""
    plan = plan_export(experiment)
    repetition = {
        p.item.target_id: p.payload["repetition"]
        for p in plan.items
        if p.item.target_kind == "trajectory"
    }
    scores = [p.payload for p in plan.items if p.item.target_kind == "score"]
    return [repetition.get(s["target_id"]) for s in scores], plan.notes


def _trajectory_experiment(repetitions, scores):
    trajectories = [Trajectory(case_id="c1", repetition=r) for r in range(repetitions)]
    return Experiment(name="e", trajectories=trajectories, scores=scores)


def _linked_steps(experiment):
    """For each exported Score in order, the (case_id, repetition) of the Step it is linked to."""
    plan = plan_export(experiment)
    trajectories = {
        p.item.target_id: (p.payload["case_id"], p.payload["repetition"])
        for p in plan.items
        if p.item.target_kind == "trajectory"
    }
    steps = {
        p.item.target_id: trajectories[p.payload["trajectory_id"]]
        for p in plan.items
        if p.item.target_kind == "step"
    }
    scores = [p.payload for p in plan.items if p.item.target_kind == "score"]
    return [steps.get(s["target_id"]) for s in scores], plan.notes


def _step_experiment(scores):
    trajectories = [
        Trajectory(case_id=c, repetition=0, steps=[Step(kind="tool", id=i)])
        for c, i in (("c1", "a"), ("c2", "a"), ("c2", "b"))
    ]
    return Experiment(name="e", trajectories=trajectories, scores=scores)


def test_reversed_scores_keep_their_repetition_and_id():
    experiment = _scored([_ALWAYS])
    by_repetition = dict(zip((s.repetition for s in experiment.scores), score_ids(experiment)))
    experiment.scores.reverse()

    linked, notes = _linked_repetitions(experiment)

    assert linked == [2, 1, 0]
    assert notes == []
    assert dict(zip([s.repetition for s in experiment.scores], score_ids(experiment))) == (
        by_repetition
    )


def test_a_failure_on_repetition_zero_does_not_shift_the_others():
    calls = []

    def fn(trajectory, case):
        calls.append(trajectory.repetition)
        if trajectory.repetition == 0:
            raise RuntimeError("boom")
        return 1.0

    experiment = _scored([Metric(name="m", level="trajectory", fn=fn)])

    assert [f.repetition for f in experiment.failures] == [0]
    assert _linked_repetitions(experiment) == ([1, 2], [])


def test_a_hand_built_score_without_repetition_links_when_the_case_has_one_trajectory():
    experiment = _trajectory_experiment(1, [Score(name="m", value=1.0, target_id="c1")])

    assert _linked_repetitions(experiment) == ([0], [])


def test_a_hand_built_score_without_repetition_is_noted_when_the_case_has_several():
    experiment = _trajectory_experiment(2, [Score(name="m", value=1.0, target_id="c1")])

    linked, notes = _linked_repetitions(experiment)

    assert linked == [None]
    assert len(notes) == 1


def test_a_repetition_without_a_trajectory_is_noted_not_guessed():
    experiment = _trajectory_experiment(
        2, [Score(name="m", value=1.0, target_id="c1", repetition=5)]
    )

    linked, notes = _linked_repetitions(experiment)

    assert linked == [None]
    assert len(notes) == 1


def test_a_repetition_matching_several_trajectories_is_noted():
    trajectories = [Trajectory(case_id="c1", repetition=0), Trajectory(case_id="c1", repetition=0)]
    experiment = Experiment(
        name="e",
        trajectories=trajectories,
        scores=[Score(name="m", value=1.0, target_id="c1", repetition=0)],
    )

    linked, notes = _linked_repetitions(experiment)

    assert linked == [None]
    assert len(notes) == 1


def test_exported_scores_land_on_their_trajectory_in_the_adapter():
    runner = Runner(lambda v: v, [_ALWAYS], repetitions=2, adapter=InMemoryAdapter())
    experiment = runner.run(Dataset("d", [Case(input="a", id="c1")]))
    experiment.scores.reverse()
    runner.export(experiment)

    scores = [p for i, p in runner.adapter.items.items() if i.target_kind == "score"]
    repetition = {
        p["id"]: p["repetition"]
        for i, p in runner.adapter.items.items()
        if i.target_kind == "trajectory"
    }
    assert sorted(repetition[s["target_id"]] for s in scores) == [0, 1]


def test_repeated_step_ids_link_each_score_to_its_own_step():
    experiment = _step_scored()
    expected = [(c, r) for c in ("c1", "c2") for r in range(3)]

    assert _linked_steps(experiment) == (expected, [])

    experiment.scores.reverse()
    assert _linked_steps(experiment) == (expected[::-1], [])

    experiment.scores = [s for s in experiment.scores if s.repetition != 1]
    assert _linked_steps(experiment)[0] == [x for x in expected[::-1] if x[1] != 1]


def test_hand_built_step_score_links_when_its_step_id_is_unique():
    score = Score(name="x", value=1, target="step", target_id="b")

    assert _linked_steps(_step_experiment([score])) == ([("c2", 0)], [])


def test_hand_built_step_score_is_noted_when_its_step_id_is_not_unique():
    score = Score(name="x", value=1, target="step", target_id="a")

    owners, notes = _linked_steps(_step_experiment([score]))

    assert owners == [None]
    assert len(notes) == 1


def test_step_score_matching_no_step_is_noted():
    scores = [
        Score(name="x", value=1, target="step", target_id="a", case_id="c1", repetition=5),
        Score(name="x", value=1, target="step", target_id="zz"),
    ]

    owners, notes = _linked_steps(_step_experiment(scores))

    assert owners == [None, None]
    assert len(notes) == 2


def test_step_score_matching_several_steps_is_noted():
    trajectories = [Trajectory(case_id="c1", repetition=0, steps=[Step(kind="tool", id="a")] * 2)]
    score = Score(name="x", value=1, target="step", target_id="a", case_id="c1", repetition=0)

    owners, notes = _linked_steps(Experiment(name="e", trajectories=trajectories, scores=[score]))

    assert owners == [None]
    assert len(notes) == 1


@pytest.mark.parametrize(
    ("target_id", "origin", "owner"),
    [
        ("a", {"case_id": "c1"}, ("c1", 0)),
        ("b", {"repetition": 0}, ("c2", 0)),
        ("a", {"repetition": 0}, None),  # two Steps match
        ("a", {"case_id": "c3"}, None),
    ],
)
def test_step_score_with_a_partial_origin_links_only_on_a_single_match(target_id, origin, owner):
    score = Score(name="x", value=1, target="step", target_id=target_id, **origin)

    owners, notes = _linked_steps(_step_experiment([score]))

    assert owners == [owner]
    assert len(notes) == (owner is None)


def test_filtered_scores_stay_on_their_repetition():
    experiment = _scored([_ALWAYS])
    experiment.scores = [s for s in experiment.scores if s.repetition != 0]

    assert _linked_repetitions(experiment) == ([1, 2], [])
