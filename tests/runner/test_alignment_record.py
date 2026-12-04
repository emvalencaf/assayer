"""Round trips of the Alignment record at the interface of its module."""

import pytest

from assayer.alignment import Alignment
from assayer.models import Experiment, Trajectory
from assayer.runner.field_map import alignment_record

TRAJECTORY = Trajectory(case_id="c1", repetition=2, final_output=None)


def _create(pairs, n_expected, n_predicted, field="items"):
    alignment = Alignment(
        pairs,
        [i for i in range(n_expected) if i not in {e for e, _ in pairs}],
        [i for i in range(n_predicted) if i not in {p for _, p in pairs}],
    )
    return alignment_record.create(alignment, n_expected, n_predicted, field, TRAJECTORY)


def _experiment(scores):
    return Experiment(name="e", scores=scores)


def test_create_makes_the_three_list_scores_with_the_alignment():
    scores = _create([(0, 0)], 2, 1)

    assert [s.name for s in scores] == ["list_precision", "list_recall", "list_f1"]
    assert [s.value for s in scores] == [1.0, 0.5, pytest.approx(2 / 3)]
    assert scores[0].metadata == {
        "alignment": {"pairs": [[0, 0]], "unmatched_expected": [1], "unmatched_predicted": []}
    }
    assert (scores[0].target_id, scores[0].repetition) == ("c1", 2)


def test_read_gives_back_what_create_wrote():
    experiment = _experiment(_create([(0, 1)], 1, 2))

    index = alignment_record.read(experiment)

    assert index == {
        ("c1", 2, "items", ()): {
            "pairs": [[0, 1]],
            "unmatched_expected": [],
            "unmatched_predicted": [0],
        }
    }


def test_nest_and_merge_keep_each_inner_alignment_under_its_outer_pair():
    first = alignment_record.nest(_create([(0, 0)], 1, 1, "items.tags")[2], [0, 0])
    second = alignment_record.nest(_create([], 1, 0, "items.tags")[2], [1, 2])

    merged = alignment_record.merge([first, second], TRAJECTORY)
    index = alignment_record.read(_experiment([merged]))

    assert merged.value == 0.5
    assert sorted(index) == [
        ("c1", 2, "items.tags", ((0, 0),)),
        ("c1", 2, "items.tags", ((1, 2),)),
    ]


def test_a_score_without_metadata_is_not_read_as_a_record():
    plain = _create([(0, 0)], 1, 1)[2]
    plain = type(plain)(name="list_f1", value=1.0, field="items.tags", target_id="c1")

    assert alignment_record.read(_experiment([plain])) == {}
