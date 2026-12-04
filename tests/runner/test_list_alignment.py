"""Tests for the Alignment of list Fields through the Runner's field map."""

from typing import ClassVar

import pytest

from assayer.metrics import Metric, register_field_metrics
from assayer.models import Case, Dataset
from assayer.registries import Registry
from assayer.runner import ListField, Runner
from assayer.runner.field_map.loader import parse_field_map
from assayer.runner.field_map.schema import schema_to_field_map


def _exact(trajectory, case):
    return trajectory.final_output == case.expected_output


EXACT = Metric(name="exact", level="trajectory", fn=_exact, requires=("expected_output",))


def _score(expected, predicted, **list_field):
    list_field.setdefault("properties", {"name": [EXACT], "qty": [EXACT]})
    runner = Runner(field_metrics={"items": ListField(**list_field)})
    case = Case(input="x", id="c1", expected_output={"items": expected})
    experiment = runner.score(Dataset("d", [case]), [{"items": predicted}])
    return experiment


def _by_name(experiment):
    return {(s.field, s.name): s for s in experiment.scores}


class TestBestMatch:
    def test_items_are_paired_by_similarity_and_scored_property_by_property(self):
        expected = [{"name": "a", "qty": 1}, {"name": "b", "qty": 2}]
        predicted = [{"name": "b", "qty": 9}, {"name": "a", "qty": 1}]

        scores = _by_name(_score(expected, predicted))

        assert scores["items.name", "exact"].value == 1.0
        assert scores["items.qty", "exact"].value == 0.5
        assert scores["items", "list_precision"].value == 1.0
        assert scores["items", "list_recall"].value == 1.0
        assert scores["items", "list_f1"].value == 1.0
        assert scores["items", "list_f1"].metadata["alignment"] == {
            "pairs": [[0, 1], [1, 0]],
            "unmatched_expected": [],
            "unmatched_predicted": [],
        }

    def test_pairs_below_the_threshold_stay_unmatched(self):
        expected = [{"name": "a", "qty": 1}]
        predicted = [{"name": "z", "qty": 9}, {"name": "a", "qty": 1}]

        scores = _by_name(_score(expected, predicted))

        assert scores["items", "list_precision"].value == 0.5
        assert scores["items", "list_recall"].value == 1.0
        assert scores["items", "list_f1"].value == pytest.approx(2 / 3)
        assert scores["items", "list_f1"].metadata["alignment"]["unmatched_predicted"] == [0]

    def test_ties_go_to_the_earlier_position(self):
        expected = [{"name": "a", "qty": 1}]
        predicted = [{"name": "a", "qty": 1}, {"name": "a", "qty": 1}]

        scores = _by_name(_score(expected, predicted))

        assert scores["items", "list_f1"].metadata["alignment"]["pairs"] == [[0, 0]]

    def test_a_custom_threshold_is_honoured(self):
        expected = [{"name": "a", "qty": 1}]
        predicted = [{"name": "a", "qty": 9}]

        loose = _by_name(_score(expected, predicted))
        strict = _by_name(_score(expected, predicted, threshold=0.9))

        assert loose["items", "list_recall"].value == 1.0
        assert strict["items", "list_recall"].value == 0.0
        assert ("items.name", "exact") not in strict


class TestOtherStrategies:
    def test_key_pairs_items_with_the_same_key(self):
        expected = [{"id": 1, "name": "a"}, {"id": 2, "name": "b"}]
        predicted = [{"id": 2, "name": "x"}, {"id": 1, "name": "a"}]

        scores = _by_name(
            _score(expected, predicted, align="key", key="id", properties={"name": [EXACT]})
        )

        assert scores["items.name", "exact"].value == 0.5
        assert scores["items", "list_f1"].metadata["alignment"]["pairs"] == [[0, 1], [1, 0]]

    def test_positional_pairs_by_index_whatever_the_similarity(self):
        expected = [{"name": "a", "qty": 1}, {"name": "b", "qty": 2}]
        predicted = [{"name": "b", "qty": 2}, {"name": "a", "qty": 1}]

        scores = _by_name(_score(expected, predicted, align="positional"))

        assert scores["items.name", "exact"].value == 0.0
        assert scores["items", "list_f1"].value == 1.0


class TestEdgeCases:
    @pytest.mark.parametrize(
        ("expected", "predicted", "precision", "recall", "f1"),
        [
            ([], [], 1.0, 1.0, 1.0),
            ([], [{"name": "a", "qty": 1}], 0.0, 1.0, 0.0),
            ([{"name": "a", "qty": 1}], [], 1.0, 0.0, 0.0),
            ([{"name": "a", "qty": 1}], None, 1.0, 0.0, 0.0),
        ],
    )
    def test_empty_lists(self, expected, predicted, precision, recall, f1):
        scores = _by_name(_score(expected, predicted))

        assert scores["items", "list_precision"].value == precision
        assert scores["items", "list_recall"].value == recall
        assert scores["items", "list_f1"].value == f1
        assert not any(field == "items.name" for field, _ in scores)

    def test_an_expected_value_that_is_not_a_list_is_an_evaluation_failure(self):
        experiment = _score("nope", [])

        assert experiment.scores == []
        (failure,) = experiment.failures
        assert failure.field == "items"


class TestNestedLists:
    def test_nested_arrays_align_recursively_without_extra_options(self):
        inner = ListField(properties={"v": [EXACT]})
        expected = [{"name": "a", "tags": [{"v": 1}, {"v": 2}]}]
        predicted = [{"name": "a", "tags": [{"v": 2}]}]

        scores = _by_name(_score(expected, predicted, properties={"name": [EXACT], "tags": inner}))

        assert scores["items.tags.v", "exact"].value == 1.0
        assert scores["items.tags", "list_recall"].value == 0.5
        assert scores["items.tags", "list_precision"].value == 1.0
        assert scores["items", "list_f1"].value == 1.0


class TestInvalidListField:
    def test_key_alignment_needs_a_key(self):
        with pytest.raises(ValueError, match="key"):
            Runner(field_metrics={"a": ListField({"n": [EXACT]}, align="key")})

    def test_unknown_alignment_is_rejected(self):
        with pytest.raises(ValueError, match="align"):
            Runner(field_metrics={"a": ListField({"n": [EXACT]}, align="magic")})

    def test_best_match_needs_a_property_to_compare(self):
        with pytest.raises(ValueError, match="propert"):
            Runner(field_metrics={"a": ListField({})})

    def test_threshold_must_be_a_fraction(self):
        with pytest.raises(ValueError, match="threshold"):
            Runner(field_metrics={"a": ListField({"n": [EXACT]}, threshold=1.5)})

    def test_property_metrics_are_validated_like_field_metrics(self):
        with pytest.raises(TypeError, match="Metric"):
            Runner(field_metrics={"a": ListField({"n": ["exact"]})})


class TestRepetition:
    def test_field_and_list_scores_and_failures_carry_the_repetition(self):
        case = Case(input="x", id="c1", expected_output={"label": "a", "items": [{"name": "a"}]})
        runner = Runner(
            lambda _: {"label": "a", "items": [{"name": "a"}]},
            repetitions=2,
            field_metrics={
                "label": [EXACT],
                "items": ListField(properties={"name": [EXACT]}),
            },
        )

        experiment = runner.run(Dataset("d", [case]))

        assert {s.repetition for s in experiment.scores if s.field == "label"} == {0, 1}
        for name in ("exact", "list_precision", "list_recall", "list_f1"):
            repetitions = [s.repetition for s in experiment.scores if s.name == name]
            assert set(repetitions) == {0, 1}
        assert {s.target_id for s in experiment.scores} == {"c1"}

    def test_the_list_alignment_failure_carries_the_repetition(self):
        case = Case(input="x", id="c1")
        runner = Runner(
            lambda _: {"items": []},
            repetitions=2,
            field_metrics={"items": ListField(properties={"name": [EXACT]})},
        )

        experiment = runner.run(Dataset("d", [case]))

        failures = [f for f in experiment.failures if f.metric == "list_alignment"]
        assert sorted(f.repetition for f in failures) == [0, 1]


def _list_f1_metric():
    registry = Registry()
    register_field_metrics(registry)
    return registry.get("list_f1")


class TestListF1OnAnItemProperty:
    """The built-in `list_f1` metric and the Alignment summary Score share a name."""

    EXPECTED: ClassVar[list] = [{"tags": ["a", "b"]}, {"tags": ["c"]}]
    PREDICTED: ClassVar[list] = [{"tags": ["a"]}, {"tags": ["c"]}]

    def test_a_hand_built_map_scores_the_metric_as_the_mean_over_the_pairs(self):
        scores = _by_name(
            _score(
                self.EXPECTED,
                self.PREDICTED,
                properties={"tags": [_list_f1_metric()]},
            )
        )

        assert scores["items.tags", "list_f1"].value == pytest.approx((2 / 3 + 1) / 2)
        assert scores["items.tags", "list_f1"].metadata == {"aligned_pairs": 2}
        assert scores["items", "list_f1"].value == 1.0
        assert scores["items", "list_f1"].metadata["alignment"]["pairs"] == [[0, 0], [1, 1]]

    def test_a_drafted_map_scores_the_same(self):
        schema = {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"tags": {"type": "array", "items": {"type": "string"}}},
                    },
                }
            },
        }
        field_map = parse_field_map(schema_to_field_map(schema).spec)
        case = Case(input="x", id="c1", expected_output={"items": [{"tags": ["a"]}]})

        experiment = Runner(field_metrics=field_map).score(
            Dataset("d", [case]), [{"items": [{"tags": ["a"]}]}]
        )

        scores = _by_name(experiment)
        assert experiment.failures == []
        assert scores["items.tags", "list_f1"].value == 1.0
        assert scores["items", "list_f1"].metadata["alignment"]["pairs"] == [[0, 0]]

    def test_under_a_nested_list_the_metric_is_the_mean_and_the_summary_is_nested(self):
        inner = ListField(properties={"tags": [_list_f1_metric()]})
        expected = [{"groups": [{"tags": ["a", "b"]}, {"tags": ["c"]}]}]
        predicted = [{"groups": [{"tags": ["a"]}, {"tags": ["c"]}]}]

        scores = _by_name(_score(expected, predicted, properties={"groups": inner}))

        tags = scores["items.groups.tags", "list_f1"]
        assert tags.value == pytest.approx((2 / 3 + 1) / 2)
        assert tags.metadata == {"aligned_pairs": 1}
        groups = scores["items.groups", "list_f1"]
        assert groups.metadata["alignments"] == [
            {
                "pairs": [[0, 0], [1, 1]],
                "unmatched_expected": [],
                "unmatched_predicted": [],
                "within": [[0, 0]],
            }
        ]

    def test_the_list_of_a_field_only_receives_the_scores_of_that_list(self):
        scores = _score(
            self.EXPECTED, self.PREDICTED, properties={"tags": [_list_f1_metric()]}
        ).scores

        assert [s.name for s in scores if s.field == "items"] == [
            "list_precision",
            "list_recall",
            "list_f1",
        ]
