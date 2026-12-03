"""Tests for corpus and consistency metrics on the properties of list Field items."""

import dataclasses

import pytest

from assayer.metrics import (
    Detailed,
    Metric,
    corpus_metric,
    make_pass_hat_k,
    make_score_std,
    register_consistency_metrics,
)
from assayer.models import Case, Dataset
from assayer.registries import Registry
from assayer.runner import ListField, Runner


def _exact(trajectory, case):
    return trajectory.final_output == case.expected_output


EXACT = Metric(name="exact", level="trajectory", fn=_exact, requires=("expected_output",))
SEEN: list = []


def _share_equal(predictions, references):
    SEEN.append((list(predictions), list(references)))
    return sum(p == r for p, r in zip(predictions, references, strict=True)) / len(predictions)


SHARE = corpus_metric("share", _share_equal)


def _consistency(name):
    registry = Registry()
    register_consistency_metrics(registry)
    return registry.get(name)


def _scores(experiment, field):
    return {s.name: s for s in experiment.scores if s.field == field}


def _run(items_field, cases, outputs_by_case, repetitions=1):
    """Run a target that answers each Case from `outputs_by_case`, one answer per repetition."""
    calls: dict = {}

    def target(case_input):
        n = calls.get(case_input, 0)
        calls[case_input] = n + 1
        return outputs_by_case[case_input][n]

    runner = Runner(target, field_metrics={"items": items_field}, repetitions=repetitions)
    return runner.run(Dataset("d", cases))


def _case(id, expected):
    return Case(input=id, id=id, expected_output=expected)


class TestCorpus:
    def setup_method(self):
        SEEN.clear()

    def test_the_corpus_is_every_aligned_pair_of_every_trajectory(self):
        cases = [
            _case("c1", {"items": [{"n": "a"}, {"n": "b"}]}),
            _case("c2", {"items": [{"n": "c"}]}),
        ]
        outputs = {
            "c1": [{"items": [{"n": "a"}, {"n": "x"}]}],
            "c2": [{"items": [{"n": "c"}]}],
        }
        field = ListField(properties={"n": [SHARE]}, align="positional")

        experiment = _run(field, cases, outputs)

        score = _scores(experiment, "items.n")["share"]
        assert (score.target, score.target_id) == ("experiment", None)
        assert SEEN == [(["a", "x", "c"], ["a", "b", "c"])]
        assert score.value == pytest.approx(2 / 3)

    def test_a_case_run_k_times_counts_k_times(self):
        cases = [_case("c1", {"items": [{"n": "a"}]})]
        outputs = {"c1": [{"items": [{"n": "a"}]}, {"items": [{"n": "z"}]}]}

        experiment = _run(
            ListField(properties={"n": [SHARE]}, align="positional"), cases, outputs, repetitions=2
        )

        assert SEEN == [(["a", "z"], ["a", "a"])]
        assert _scores(experiment, "items.n")["share"].value == 0.5

    def test_unmatched_items_are_reported_and_leave_the_value_alone(self):
        cases = [_case("c1", {"items": [{"n": "a"}, {"n": "b"}]})]
        outputs = {"c1": [{"items": [{"n": "a"}, {"n": "q"}, {"n": "extra"}]}]}
        field = ListField(properties={"n": [SHARE]}, align="key", key="n")

        experiment = _run(field, cases, outputs)

        score = _scores(experiment, "items.n")["share"]
        assert SEEN == [(["a"], ["a"])]
        assert score.value == 1.0
        assert score.metadata["aligned_pairs"] == 1
        assert score.metadata["missing"] == 1
        assert score.metadata["extra"] == 2
        assert "1 paired" in score.comment and "1 missing" in score.comment

    def test_params_apply_to_that_property_only(self):
        def fn(experiment, case=None, bonus=0.0):
            return min(1.0, 0.25 + bonus)

        metric = Metric(name="m", level="experiment", fn=fn)
        cases = [_case("c1", {"items": [{"n": "a", "k": "a"}]})]
        outputs = {"c1": [{"items": [{"n": "a", "k": "a"}]}]}
        field = ListField(
            properties={"n": [(metric, {"bonus": 0.5})], "k": [metric]}, align="positional"
        )

        experiment = _run(field, cases, outputs)

        assert _scores(experiment, "items.n")["m"].value == 0.75
        assert _scores(experiment, "items.k")["m"].value == 0.25

    def test_nested_lists_pool_the_pairs_through_every_level(self):
        inner = ListField(properties={"v": [SHARE]}, align="positional")
        cases = [
            _case("c1", {"items": [{"tags": [{"v": 1}, {"v": 2}]}, {"tags": [{"v": 3}]}]}),
        ]
        outputs = {
            "c1": [{"items": [{"tags": [{"v": 1}, {"v": 0}]}, {"tags": [{"v": 3}, {"v": 9}]}]}]
        }
        field = ListField(properties={"tags": inner}, align="positional")

        experiment = _run(field, cases, outputs)

        score = _scores(experiment, "items.tags.v")["share"]
        assert SEEN == [([1, 0, 3], [1, 2, 3])]
        assert score.value == pytest.approx(2 / 3)
        assert score.metadata["extra"] == 1

    def test_an_experiment_level_metric_scores_alongside_a_trajectory_one(self):
        cases = [_case("c1", {"items": [{"n": "a"}]})]
        outputs = {"c1": [{"items": [{"n": "a"}]}]}
        field = ListField(properties={"n": [EXACT, SHARE]}, align="positional")

        experiment = _run(field, cases, outputs)

        by_name = _scores(experiment, "items.n")
        assert by_name["exact"].target == "trajectory"
        assert by_name["share"].target == "experiment"
        assert "list_f1" in _scores(experiment, "items")

    def test_parity_with_the_metric_computed_by_hand(self):
        from assayer.metrics import bleu

        cases = [
            _case("c1", {"items": [{"n": "the cat sat"}, {"n": "a dog"}]}),
            _case("c2", {"items": [{"n": "hello world"}]}),
        ]
        outputs = {
            "c1": [{"items": [{"n": "the cat sat"}, {"n": "a dog ran"}]}],
            "c2": [{"items": [{"n": "hello there world"}]}],
        }
        field = ListField(properties={"n": [corpus_metric("bleu", bleu)]}, align="positional")

        experiment = _run(field, cases, outputs)

        by_hand = bleu(
            ["the cat sat", "a dog ran", "hello there world"],
            ["the cat sat", "a dog", "hello world"],
        )
        assert _scores(experiment, "items.n")["bleu"].value == pytest.approx(by_hand)


class TestFailures:
    def _failures(self, experiment):
        return [(f.metric, f.field, f.error) for f in experiment.failures]

    def test_a_case_without_the_expected_list_is_a_failure_not_a_score(self):
        cases = [_case("c1", {"items": [{"n": "a"}]}), _case("c2", {})]
        outputs = {"c1": [{"items": [{"n": "a"}]}], "c2": [{"items": []}]}

        experiment = _run(ListField(properties={"n": [SHARE]}, align="positional"), cases, outputs)

        assert "share" not in _scores(experiment, "items.n")
        assert [(m, f) for m, f, _ in self._failures(experiment) if m == "share"] == [
            ("share", "items.n")
        ]

    def test_a_consistency_metric_without_reference_needs_the_expected_list_too(self):
        cases = [_case("c1", {"items": [{"n": "a"}]}), _case("c2", {})]
        outputs = {"c1": [{"items": [{"n": "a"}]}] * 2, "c2": [{"items": []}] * 2}
        field = ListField(properties={"n": [_consistency("agreement_rate")]}, align="positional")

        experiment = _run(field, cases, outputs, repetitions=2)

        assert "agreement_rate" not in _scores(experiment, "items.n")
        assert [m for m, f, _ in self._failures(experiment) if f == "items.n"] == ["agreement_rate"]

    def test_an_expected_item_without_the_property_fails_a_metric_that_needs_it(self):
        cases = [_case("c1", {"items": [{"n": "a"}, {}]})]
        outputs = {"c1": [{"items": [{"n": "a"}, {"n": "b"}]}]}

        experiment = _run(ListField(properties={"n": [SHARE]}, align="positional"), cases, outputs)

        assert "share" not in _scores(experiment, "items.n")
        assert [m for m, f, _ in self._failures(experiment) if f == "items.n"] == ["share"]

    def test_nothing_to_measure_fails_before_the_corpus_function_is_called(self):
        SEEN.clear()
        cases = [_case("c1", {"items": [{"n": "a"}]})]
        outputs = {"c1": [{"items": []}]}

        experiment = _run(ListField(properties={"n": [SHARE]}, align="positional"), cases, outputs)

        assert SEEN == []
        assert "share" not in _scores(experiment, "items.n")
        assert [m for m, f, _ in self._failures(experiment) if f == "items.n"] == ["share"]

    def test_an_empty_expected_list_is_valid_and_adds_no_pairs(self):
        SEEN.clear()
        cases = [_case("c1", {"items": []}), _case("c2", {"items": [{"n": "a"}]})]
        outputs = {"c1": [{"items": [{"n": "x"}]}], "c2": [{"items": [{"n": "a"}]}]}

        experiment = _run(ListField(properties={"n": [SHARE]}, align="positional"), cases, outputs)

        assert SEEN == [(["a"], ["a"])]
        assert _scores(experiment, "items.n")["share"].metadata["extra"] == 1
        assert not [f for f in experiment.failures if f.metric == "share"]


class TestConsistency:
    def test_repetitions_are_grouped_by_case_and_expected_item(self):
        cases = [_case("c1", {"items": [{"n": "a"}, {"n": "b"}]})]
        outputs = {
            "c1": [
                {"items": [{"n": "a"}, {"n": "b"}]},
                {"items": [{"n": "a"}, {"n": "c"}]},
            ]
        }
        field = ListField(properties={"n": [_consistency("agreement_rate")]}, align="positional")

        experiment = _run(field, cases, outputs, repetitions=2)

        score = _scores(experiment, "items.n")["agreement_rate"]
        assert score.value == pytest.approx((1.0 + 0.5) / 2)

    def test_a_missing_item_counts_as_none_and_an_extra_one_is_left_out(self):
        cases = [_case("c1", {"items": [{"n": "a"}, {"n": "b"}]})]
        outputs = {
            "c1": [
                {"items": [{"n": "a"}, {"n": "b"}, {"n": "extra1"}]},
                {"items": [{"n": "a"}]},
            ]
        }
        field = ListField(properties={"n": [_consistency("agreement_rate")]}, align="key", key="n")

        experiment = _run(field, cases, outputs, repetitions=2)

        # "a" agrees (1.0); "b" is "b" then None (0.5); the extra belongs to no group
        assert _scores(experiment, "items.n")["agreement_rate"].value == pytest.approx(0.75)

    def test_an_item_missing_in_every_repetition_has_agreement_one(self):
        cases = [_case("c1", {"items": [{"n": "a"}]})]
        outputs = {"c1": [{"items": []}, {"items": []}]}
        field = ListField(properties={"n": [_consistency("agreement_rate")]}, align="positional")

        experiment = _run(field, cases, outputs, repetitions=2)

        assert _scores(experiment, "items.n")["agreement_rate"].value == 1.0

    def test_score_std_measures_the_mean_item_score_between_repetitions(self):
        cases = [_case("c1", {"items": [{"n": "a"}, {"n": "b"}]})]
        outputs = {
            "c1": [
                {"items": [{"n": "a"}, {"n": "b"}]},  # mean exact 1.0
                {"items": [{"n": "a"}, {"n": "x"}]},  # mean exact 0.5
            ]
        }
        field = ListField(properties={"n": [EXACT, make_score_std(of="exact")]}, align="positional")

        experiment = _run(field, cases, outputs, repetitions=2)

        # sample std of [1.0, 0.5]
        assert _scores(experiment, "items.n")["score_std"].value == pytest.approx(0.5 / 2**0.5)

    def test_no_expected_items_leaves_no_group_and_a_failure(self):
        cases = [_case("c1", {"items": []})]
        outputs = {"c1": [{"items": []}, {"items": []}]}
        field = ListField(properties={"n": [_consistency("agreement_rate")]}, align="positional")

        experiment = _run(field, cases, outputs, repetitions=2)

        assert "agreement_rate" not in _scores(experiment, "items.n")
        assert [f.metric for f in experiment.failures if f.field == "items.n"] == ["agreement_rate"]


class TestReferenceGaps:
    def _errors(self, experiment):
        return [f.error for f in experiment.failures if f.field and f.field.endswith(".n")]

    def test_a_paired_item_without_the_property_fails_a_consistency_metric_that_needs_it(self):
        cases = [_case("c1", {"items": [{"n": "a"}, {}]})]
        outputs = {"c1": [{"items": [{"n": "a"}, {"n": "b"}]}] * 2}
        field = ListField(properties={"n": [_consistency("correct_rate")]}, align="positional")

        experiment = _run(field, cases, outputs, repetitions=2)

        assert "correct_rate" not in _scores(experiment, "items.n")
        assert len(self._errors(experiment)) == 1

    def test_a_never_paired_item_without_the_property_does_not_fail_it(self):
        cases = [_case("c1", {"items": [{"n": "a"}, {}]})]
        outputs = {"c1": [{"items": [{"n": "a"}]}] * 2}
        field = ListField(properties={"n": [_consistency("correct_rate")]}, align="positional")

        experiment = _run(field, cases, outputs, repetitions=2)

        assert _scores(experiment, "items.n")["correct_rate"].value == 1.0

    def test_an_expected_item_without_the_nested_list_is_a_failure_naming_it(self):
        inner = ListField(properties={"n": [SHARE]}, align="positional")
        cases = [_case("c1", {"items": [{"tags": [{"n": 1}]}, {}]})]
        outputs = {"c1": [{"items": [{"tags": [{"n": 1}]}]}]}

        experiment = _run(ListField(properties={"tags": inner}, align="positional"), cases, outputs)

        assert "share" not in _scores(experiment, "items.tags.n")
        assert any("an expected item has no list at 'tags'" in e for e in self._errors(experiment))

    @pytest.mark.parametrize("metric", [_consistency("entropy"), make_score_std(of="exact")])
    def test_a_case_without_the_expected_list_fails_the_others_too(self, metric):
        cases = [_case("c1", {"items": [{"n": "a"}]}), _case("c2", {})]
        outputs = {"c1": [{"items": [{"n": "a"}]}] * 2, "c2": [{"items": []}] * 2}
        field = ListField(properties={"n": [EXACT, metric]}, align="positional")

        experiment = _run(field, cases, outputs, repetitions=2)

        assert metric.name not in _scores(experiment, "items.n")
        assert metric.name in [f.metric for f in experiment.failures]


class TestItemView:
    def test_a_metric_reading_scores_fails_when_the_items_have_none(self):
        cases = [_case("c1", {"items": []})]
        outputs = {"c1": [{"items": []}, {"items": []}]}
        field = ListField(properties={"n": [make_score_std(of="exact")]}, align="positional")

        experiment = _run(field, cases, outputs, repetitions=2)

        assert "score_std" not in _scores(experiment, "items.n")
        assert [f.metric for f in experiment.failures if f.field == "items.n"] == ["score_std"]

    def test_pass_hat_k_reads_the_scores_of_the_items(self):
        cases = [_case("c1", {"items": [{"n": "a"}]}), _case("c2", {"items": [{"n": "b"}]})]
        outputs = {
            "c1": [{"items": [{"n": "a"}]}] * 2,
            "c2": [{"items": [{"n": "b"}]}, {"items": [{"n": "x"}]}],
        }
        field = ListField(
            properties={"n": [EXACT, make_pass_hat_k(of="exact")]}, align="positional"
        )

        experiment = _run(field, cases, outputs, repetitions=2)

        assert _scores(experiment, "items.n")["pass_hat_k"].value == 0.5

    def test_best_match_groups_repetitions_whatever_their_order(self):
        cases = [_case("c1", {"items": [{"n": "a", "k": 1}, {"n": "b", "k": 2}]})]
        outputs = {
            "c1": [
                {"items": [{"n": "a", "k": 1}, {"n": "b", "k": 2}]},
                {"items": [{"n": "b", "k": 2}, {"n": "a", "k": 1}]},
            ]
        }
        field = ListField(properties={"k": [EXACT], "n": [_consistency("agreement_rate")]})

        experiment = _run(field, cases, outputs, repetitions=2)

        assert _scores(experiment, "items.n")["agreement_rate"].value == 1.0

    def test_a_copy_of_a_metric_keeps_its_view(self):
        renamed = dataclasses.replace(_consistency("agreement_rate"), name="stable")

        assert renamed.item_view == "groups"

    def test_an_unknown_view_is_refused(self):
        with pytest.raises(ValueError, match="item_view"):
            Metric(name="m", level="experiment", fn=lambda e, c: 1.0, item_view="items")

    def test_the_summary_is_added_to_a_comment_of_the_metric(self):
        metric = Metric(name="m", level="experiment", fn=lambda e, c: Detailed(1.0, comment="mine"))
        cases = [_case("c1", {"items": [{"n": "a"}]})]
        outputs = {"c1": [{"items": [{"n": "a"}]}]}

        experiment = _run(ListField(properties={"n": [metric]}, align="positional"), cases, outputs)

        assert _scores(experiment, "items.n")["m"].comment == "mine (1 paired, 0 missing, 0 extra)"


class TestBestMatchNeedsASimilarity:
    def test_only_experiment_level_properties_cannot_drive_a_best_match(self):
        with pytest.raises(ValueError, match="best_match"):
            Runner(field_metrics={"items": ListField(properties={"n": [SHARE]})})

    @pytest.mark.parametrize("align", ["key", "positional"])
    def test_key_and_positional_accept_them(self, align):
        Runner(field_metrics={"items": ListField(properties={"n": [SHARE]}, align=align, key="n")})

    def test_experiment_level_properties_take_no_part_in_the_similarity(self):
        cases = [_case("c1", {"items": [{"n": "a", "k": "x"}, {"n": "b", "k": "y"}]})]
        outputs = {"c1": [{"items": [{"n": "b", "k": "y"}, {"n": "a", "k": "x"}]}]}
        field = ListField(properties={"n": [EXACT], "k": [SHARE]})

        experiment = _run(field, cases, outputs)

        assert _scores(experiment, "items")["list_f1"].value == 1.0
        assert _scores(experiment, "items.k")["share"].value == 1.0
