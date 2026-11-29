import dataclasses

from assayer.adapters import InMemoryAdapter, plan_export, score_ids
from assayer.metrics.metric import Detailed, Metric
from assayer.models import Case, Dataset, Experiment, Score, Trajectory
from assayer.runner import Runner

_ALWAYS = Metric(name="m", level="trajectory", fn=lambda t, c: 1.0)


def _run(metrics, repetitions=3, cases=("c1",)):
    runner = Runner(lambda v: v, metrics, repetitions=repetitions)
    return runner.run(Dataset("d", [Case(input="a", id=c) for c in cases]))


def _linked(experiment):
    """Map each exported Score (in order) to the repetition of the Trajectory it is linked to."""
    plan = plan_export(experiment)
    repetition = {
        p.item.target_id: p.payload["repetition"]
        for p in plan.items
        if p.item.target_kind == "trajectory"
    }
    scores = [p.payload for p in plan.items if p.item.target_kind == "score"]
    return [repetition.get(s["target_id"]) for s in scores], plan.notes


def _hand_built(repetitions, scores):
    trajectories = [Trajectory(case_id="c1", repetition=r) for r in range(repetitions)]
    return Experiment(name="e", trajectories=trajectories, scores=scores)


def test_ids_of_a_complete_multi_repetition_experiment_are_unchanged():
    experiment = _run([_ALWAYS])

    assert score_ids(experiment) == [
        "81f98b01402b52758b4b50bed90b2b2a",
        "367bf26778515413bc4eb58f50b41cd4",
        "f978609307e254258bb7760d271ebf60",
    ]


def test_reversed_scores_keep_their_repetition_and_id():
    experiment = _run([_ALWAYS])
    by_repetition = dict(zip((s.repetition for s in experiment.scores), score_ids(experiment)))
    experiment.scores.reverse()

    linked, notes = _linked(experiment)

    assert linked == [2, 1, 0]
    assert notes == []
    assert dict(zip([s.repetition for s in experiment.scores], score_ids(experiment))) == (
        by_repetition
    )


def test_filtered_scores_keep_their_id():
    experiment = _run([_ALWAYS])
    ids = dict(zip((s.repetition for s in experiment.scores), score_ids(experiment)))
    experiment.scores = [s for s in experiment.scores if s.repetition != 0]

    assert dict(zip([s.repetition for s in experiment.scores], score_ids(experiment))) == {
        1: ids[1],
        2: ids[2],
    }
    assert _linked(experiment) == ([1, 2], [])


def test_a_failure_on_repetition_zero_does_not_shift_the_others():
    calls = []

    def fn(trajectory, case):
        calls.append(trajectory.repetition)
        if trajectory.repetition == 0:
            raise RuntimeError("boom")
        return 1.0

    experiment = _run([Metric(name="m", level="trajectory", fn=fn)])

    assert [f.repetition for f in experiment.failures] == [0]
    assert _linked(experiment) == ([1, 2], [])


def test_scores_and_failures_carry_the_repetition():
    experiment = _run([_ALWAYS], cases=("c1", "c2"))

    assert [(s.target_id, s.repetition) for s in experiment.scores] == [
        ("c1", 0),
        ("c1", 1),
        ("c1", 2),
        ("c2", 0),
        ("c2", 1),
        ("c2", 2),
    ]


def test_detailed_trajectory_scores_get_the_subject_repetition():
    def fn(trajectory, case):
        extra = Score(name="x", value=1.0, target_id=trajectory.case_id)
        return Detailed(1.0, [extra])

    experiment = _run([Metric(name="m", level="trajectory", fn=fn)], repetitions=2)

    extras = [s for s in experiment.scores if s.name == "x"]
    assert [s.repetition for s in extras] == [0, 1]
    assert _linked(experiment) == ([0, 0, 1, 1], [])


def test_a_hand_built_score_without_repetition_links_when_the_case_has_one_trajectory():
    experiment = _hand_built(1, [Score(name="m", value=1.0, target_id="c1")])

    assert _linked(experiment) == ([0], [])


def test_a_hand_built_score_without_repetition_is_noted_when_the_case_has_several():
    experiment = _hand_built(2, [Score(name="m", value=1.0, target_id="c1")])

    linked, notes = _linked(experiment)

    assert linked == [None]
    assert len(notes) == 1


def test_a_repetition_without_a_trajectory_is_noted_not_guessed():
    experiment = _hand_built(2, [Score(name="m", value=1.0, target_id="c1", repetition=5)])

    linked, notes = _linked(experiment)

    assert linked == [None]
    assert len(notes) == 1


def test_a_repetition_matching_several_trajectories_is_noted():
    trajectories = [Trajectory(case_id="c1", repetition=0), Trajectory(case_id="c1", repetition=0)]
    experiment = Experiment(
        name="e",
        trajectories=trajectories,
        scores=[Score(name="m", value=1.0, target_id="c1", repetition=0)],
    )

    linked, notes = _linked(experiment)

    assert linked == [None]
    assert len(notes) == 1


def test_scores_sharing_a_key_in_one_repetition_get_distinct_ids():
    scores = [
        Score(name="m", value=1.0, target_id="c1", repetition=0),
        Score(name="m", value=0.0, target_id="c1", repetition=0),
        Score(name="m", value=0.5, target_id="c1", repetition=1),
    ]

    ids = score_ids(_hand_built(2, scores))

    assert len(set(ids)) == 3
    assert ids[0] == score_ids(_hand_built(2, scores[:1]))[0]


def test_a_mix_with_and_without_repetition_gets_distinct_ids():
    scores = [
        Score(name="m", value=1.0, target_id="c1", repetition=1),
        Score(name="m", value=1.0, target_id="c1"),
        Score(name="m", value=1.0, target_id="c1", repetition=0),
        Score(name="m", value=1.0, target_id="c1"),
    ]
    experiment = _hand_built(2, scores)

    ids = score_ids(experiment)
    experiment.scores.reverse()

    assert len(set(ids)) == 4
    assert set(score_ids(experiment)) == set(ids)


def test_step_and_experiment_score_ids_do_not_change_with_repetitions_present():
    steps = [
        Score(name="s", value=1.0, target="step", target_id="a"),
        Score(name="s", value=1.0, target="step", target_id="a"),
    ]
    experiment = Experiment(
        name="e", scores=[*steps, Score(name="x", value=1.0, target="experiment")]
    )
    with_trajectory = dataclasses.replace(
        experiment,
        scores=[Score(name="m", value=1.0, target_id="c1", repetition=0), *experiment.scores],
    )

    assert score_ids(with_trajectory)[1:] == score_ids(experiment)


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
