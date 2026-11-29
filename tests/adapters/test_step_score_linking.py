import dataclasses

from assayer.adapters import plan_export, score_ids
from assayer.metrics import register_agent_metrics
from assayer.metrics.metric import Metric
from assayer.models import Case, Dataset, Experiment, Score, Step, Trajectory
from assayer.registries import Registry
from assayer.runner import Runner

_STEP = Metric(name="sm", level="step", fn=lambda s, c: 1.0)


def _run(metric=_STEP, step_id="s1", repetitions=3, cases=("c1", "c2")):
    target = lambda v: Trajectory(steps=[Step(kind="tool", id=step_id, name="t")])
    runner = Runner(target, [metric], repetitions=repetitions)
    return runner.run(Dataset("d", [Case(input="a", id=c) for c in cases]))


def _owners(experiment):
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


def test_runner_step_scores_and_failures_carry_case_and_repetition():
    def fn(step, case):
        raise RuntimeError("boom")

    experiment = _run()
    failing = _run(Metric(name="bad", level="step", fn=fn))

    assert {(s.target_id, s.case_id, s.repetition) for s in experiment.scores} == {
        ("s1", c, r) for c in ("c1", "c2") for r in range(3)
    }
    assert {(f.target_id, f.case_id, f.repetition) for f in failing.failures} == {
        ("s1", c, r) for c in ("c1", "c2") for r in range(3)
    }


def test_tool_argument_match_step_scores_carry_case_and_repetition():
    registry = Registry()
    register_agent_metrics(registry)
    case = Case(input="q", expected_tool_calls=[{"name": "t", "arguments": {"a": 1}}])
    trajectory = Trajectory(
        steps=[Step(kind="tool", id="s0", name="t", input={"a": 1})], case_id="c1", repetition=2
    )

    scores = registry.get("tool_argument_match").evaluate(trajectory, case).scores

    step = [s for s in scores if s.target == "step"]
    assert [(s.target_id, s.case_id, s.repetition) for s in step] == [("s0", "c1", 2)]
    assert [s.case_id for s in scores if s.target == "trajectory"] == [None]


def test_repeated_step_ids_link_each_score_to_its_own_step():
    experiment = _run()
    expected = [(c, r) for c in ("c1", "c2") for r in range(3)]

    assert _owners(experiment) == (expected, [])

    experiment.scores.reverse()
    assert _owners(experiment) == (expected[::-1], [])

    experiment.scores = [s for s in experiment.scores if s.repetition != 1]
    assert _owners(experiment)[0] == [x for x in expected[::-1] if x[1] != 1]


def test_repeated_step_score_ids_are_distinct_and_independent_of_order():
    experiment = _run()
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


def _hand_built(scores):
    trajectories = [
        Trajectory(case_id=c, repetition=0, steps=[Step(kind="tool", id=i)])
        for c, i in (("c1", "a"), ("c2", "a"), ("c2", "b"))
    ]
    return Experiment(name="e", trajectories=trajectories, scores=scores)


def test_hand_built_step_score_links_when_its_step_id_is_unique():
    score = Score(name="x", value=1, target="step", target_id="b")

    assert _owners(_hand_built([score])) == ([("c2", 0)], [])


def test_hand_built_step_score_is_noted_when_its_step_id_is_not_unique():
    score = Score(name="x", value=1, target="step", target_id="a")

    owners, notes = _owners(_hand_built([score]))

    assert owners == [None]
    assert len(notes) == 1


def test_step_score_matching_no_step_is_noted():
    scores = [
        Score(name="x", value=1, target="step", target_id="a", case_id="c1", repetition=5),
        Score(name="x", value=1, target="step", target_id="zz"),
    ]

    owners, notes = _owners(_hand_built(scores))

    assert owners == [None, None]
    assert len(notes) == 2


def test_step_score_matching_several_steps_is_noted():
    trajectories = [Trajectory(case_id="c1", repetition=0, steps=[Step(kind="tool", id="a")] * 2)]
    score = Score(name="x", value=1, target="step", target_id="a", case_id="c1", repetition=0)

    owners, notes = _owners(Experiment(name="e", trajectories=trajectories, scores=[score]))

    assert owners == [None]
    assert len(notes) == 1


def test_scoped_step_scores_with_repeated_ids_do_not_collide_with_hand_built_ones():
    experiment = _run(cases=("c1",), repetitions=2)
    extra = dataclasses.replace(experiment.scores[0], case_id=None, repetition=None)
    experiment.scores.append(extra)

    assert len(set(score_ids(experiment))) == 3
