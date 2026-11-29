---
type: Reference
title: Metric contract and Registry
description: The public Metric dataclass, its MetricOutcome result and the Registry that holds built-in and custom metrics alike.
resource: assayer/metrics/metric.py
tags: [metrics, contract, registry]
status: draft
generated: { by: claude-code/pre-commit, at: 2026-10-18T00:30:00Z }
sources:
  - id: metric
    resource: assayer/metrics/metric.py
    title: Metric and MetricOutcome
  - id: registry
    resource: assayer/registries/registry.py
    title: Registry
  - id: contract-tests
    resource: tests/metrics/test_metric.py
    title: Metric contract tests
  - id: registry-tests
    resource: tests/registries/test_registry.py
    title: Registry tests
  - id: glossary
    resource: GLOSSARY.md
    title: Domain language
---

# Overview

A `Metric` is a named way of computing Scores for a Step, a Trajectory or an
Experiment. Built-in and custom metrics share this one shape, so they run, skip
and fail the same way (#25).[^metric] It replaced the legacy `MetricRegistry`
and `EvaluatorRegistry`, removed in the clean break (#39).[^glossary]

# Metric fields

| Field | Description |
|---|---|
| `name` | Name of the metric; becomes the name of its Scores. |
| `level` | What it scores: `step`, `trajectory` or `experiment`. |
| `fn` | Called as `fn(subject, case)`, plus keyword parameters given for a Field; returns a number in [0, 1] or a boolean, a `Detailed(value, details)` that adds finer-grained Scores after its own, or `None` when the metric does not apply to the subject (no Score, no failure). |
| `requires` | Names of Case, Trajectory or Step fields the metric needs (for example `expected_output`, `final_state`). Default empty. |
| `kind` | `deterministic` (default), or `judge` when a Judge scores the output. |

`Metric` raises `ValueError` for a blank `name`, an unknown `level` or `kind`, or
a `requires` entry that names a field of no Case, Trajectory or Step. It raises
`TypeError` when `fn` is not callable.[^metric]

# Evaluating

`Metric.evaluate(subject, case=None, field=None, params=None)` applies the metric once and returns a
`MetricOutcome` (`scores`, `failures`). It never raises.[^metric]

* `field` is the dotted path of the output Field the subject and case were cut down to; it is recorded on the Score or `EvaluationFailure`. `params` are passed to `fn` as keyword arguments. See [Per-Field measurement](../architecture/field-measurement.md).

* Each `requires` name is looked up on the Case first, then on the subject. If any is `None`, no Score is emitted and one `EvaluationFailure` ("missing required input: ...") is returned. A missing input is never scored as 0.
* For an `experiment` metric the subject is an Experiment holding many Cases and Trajectories, so the input must be present on all of them (Case fields on `Experiment.cases`, the others on its Trajectories); an Experiment with none is missing it. See [Corpus and consistency metrics](corpus-and-consistency.md).
* A missing answer is different: the metric itself scores it 0 (an empty `final_output` against an expected one).
* `Detailed` (exported from `assayer.metrics`) carries `value` and a list of further `Score`s; `evaluate` returns the metric's own Score first, then the details. A `None` result returns an empty `MetricOutcome`.[^contract-tests]
* If `fn` raises, the exception message becomes an `EvaluationFailure`.
* Resolving the `target_id` and checking `requires` run inside the same guard as `fn`, so a wrong subject (for example `None` for a `step` metric) becomes an `EvaluationFailure` instead of an exception.[^contract-tests]
* The Score's `target_id` is the Step `id` for `step` metrics, the Trajectory `case_id` for `trajectory` metrics, and `None` for `experiment` metrics. A `trajectory` Score or failure also carries the Trajectory's `repetition`, and so does a `Detailed.details` trajectory Score with the subject's `case_id` and no `repetition`. A `step` Score or failure gets the `case_id` and `repetition` of its Step's Trajectory from the Runner, which applies step metrics and keeps values the metric set; a trajectory Score of that Case from a step metric gets the `repetition` only, and Experiment Scores get neither.[^contract-tests]

# Registry

`Registry` (`assayer.registries.Registry`) stores `Metric` objects by name. Each
instance keeps its own metrics, with no shared state.[^registry]

* `register(metric)` raises `TypeError` for a non-Metric and `KeyError` for a duplicate name.
* `get(name)` raises `KeyError` for an unknown name.
* `list_metrics()` returns the names sorted.[^registry-tests]

The first metric on the contract is [step efficiency](step-efficiency.md),
registered with `register_agent_metrics(registry)`, which also registers the
[tool and end-state metrics](tool-and-state-metrics.md).

[^metric]: Metric and MetricOutcome
[^registry]: Registry
[^contract-tests]: Metric contract tests
[^registry-tests]: Registry tests
[^glossary]: Domain language
