import dataclasses

from assayer.adapters import InMemoryAdapter, score_ids, trajectory_id
from assayer.metrics.metric import Metric
from assayer.models import Case, Dataset, Experiment, Score, Step, Trajectory
from assayer.runner import Runner

_STEP = Metric(name="sm", level="step", fn=lambda s, c: 1.0)
_ALWAYS = Metric(name="m", level="trajectory", fn=lambda t, c: 1.0)


def test_trajectory_id_is_stable_and_distinguishes_repetitions():
    assert trajectory_id("e", "c1", 0) == trajectory_id("e", "c1", 0)
    assert trajectory_id("e", "c1", 0) != trajectory_id("e", "c1", 1)
    assert trajectory_id("e", "c1", 0) != trajectory_id("other", "c1", 0)


def test_scores_of_the_same_metric_on_repetitions_get_distinct_ids():
    metric = Metric(name="m", level="trajectory", fn=lambda t, c: 1.0)
    experiment = Runner(lambda v: v, [metric], repetitions=3).run(
        Dataset("d", [Case(input="a", id="c1")])
    )

    ids = score_ids(experiment)

    assert len(set(ids)) == 3
    assert ids == score_ids(experiment)


def test_trajectory_scores_attach_to_the_repetition_they_came_from():
    metric = Metric(name="m", level="trajectory", fn=lambda t, c: 1.0)
    runner = Runner(lambda v: v, [metric], repetitions=2, adapter=InMemoryAdapter())
    experiment = runner.run(Dataset("d", [Case(input="a", id="c1")]))
    runner.export(experiment)

    scores = [p for i, p in runner.adapter.items.items() if i.target_kind == "score"]
    trajectories = {
        p["id"]: p["repetition"]
        for i, p in runner.adapter.items.items()
        if i.target_kind == "trajectory"
    }

    assert sorted(trajectories[s["target_id"]] for s in scores) == [0, 1]


def _step_scored(step_id="s1", repetitions=3, cases=("c1", "c2")):
    target = lambda v: Trajectory(steps=[Step(kind="tool", id=step_id, name="t")])
    runner = Runner(target, [_STEP], repetitions=repetitions)
    return runner.run(Dataset("d", [Case(input="a", id=c) for c in cases]))


def _scored(metrics, repetitions=3, cases=("c1",)):
    runner = Runner(lambda v: v, metrics, repetitions=repetitions)
    return runner.run(Dataset("d", [Case(input="a", id=c) for c in cases]))


def _trajectory_experiment(repetitions, scores):
    trajectories = [Trajectory(case_id="c1", repetition=r) for r in range(repetitions)]
    return Experiment(name="e", trajectories=trajectories, scores=scores)


def test_ids_of_a_complete_multi_repetition_experiment_are_unchanged():
    experiment = _scored([_ALWAYS])

    assert score_ids(experiment) == [
        "81f98b01402b52758b4b50bed90b2b2a",
        "367bf26778515413bc4eb58f50b41cd4",
        "f978609307e254258bb7760d271ebf60",
    ]


def test_filtered_scores_keep_their_id():
    experiment = _scored([_ALWAYS])
    ids = dict(zip((s.repetition for s in experiment.scores), score_ids(experiment)))
    experiment.scores = [s for s in experiment.scores if s.repetition != 0]

    assert dict(zip([s.repetition for s in experiment.scores], score_ids(experiment))) == {
        1: ids[1],
        2: ids[2],
    }


def test_scores_sharing_a_key_in_one_repetition_get_distinct_ids():
    scores = [
        Score(name="m", value=1.0, target_id="c1", repetition=0),
        Score(name="m", value=0.0, target_id="c1", repetition=0),
        Score(name="m", value=0.5, target_id="c1", repetition=1),
    ]

    ids = score_ids(_trajectory_experiment(2, scores))

    assert len(set(ids)) == 3
    assert ids[0] == score_ids(_trajectory_experiment(2, scores[:1]))[0]


def test_a_mix_with_and_without_repetition_gets_distinct_ids():
    scores = [
        Score(name="m", value=1.0, target_id="c1", repetition=1),
        Score(name="m", value=1.0, target_id="c1"),
        Score(name="m", value=1.0, target_id="c1", repetition=0),
        Score(name="m", value=1.0, target_id="c1"),
    ]
    experiment = _trajectory_experiment(2, scores)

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


def test_repeated_step_score_ids_are_distinct_and_independent_of_order():
    experiment = _step_scored()
    ids = dict(zip([(s.case_id, s.repetition) for s in experiment.scores], score_ids(experiment)))
    assert len(set(ids.values())) == 6

    experiment.scores.reverse()
    again = dict(zip([(s.case_id, s.repetition) for s in experiment.scores], score_ids(experiment)))
    assert again == ids


def test_step_score_ids_are_unchanged_where_step_ids_are_unique():
    target = lambda v: Trajectory(steps=[Step(kind="tool", name="t")])
    experiment = Runner(target, [_STEP], repetitions=2).run(Dataset("d", [Case(input="a", id="c")]))

    assert score_ids(experiment) == [
        "5fae9e40fcf259a493d8bb28cf59c45d",
        "92e735a16b345efc95f084bb4879a451",
    ]


def test_step_score_ids_are_unchanged_where_the_target_sets_unique_step_ids():
    experiment = _step_scored(repetitions=1, cases=("c",))

    assert score_ids(experiment) == ["6ff2948d284d5a94abf588bde09e4629"]


def test_a_mix_of_step_scores_with_and_without_origin_has_ids_independent_of_order():
    experiment = _step_scored(repetitions=2, cases=("c1",))
    experiment.scores.append(
        dataclasses.replace(experiment.scores[0], case_id=None, repetition=None)
    )
    ids = {(s.case_id, s.repetition): i for s, i in zip(experiment.scores, score_ids(experiment))}
    experiment.scores.reverse()

    again = {(s.case_id, s.repetition): i for s, i in zip(experiment.scores, score_ids(experiment))}

    assert len(set(ids.values())) == 3
    assert again == ids
