---
type: Reference
title: Getting started
description: Install llm-assayer-eval, run a first Experiment and find the examples.
tags: [getting-started]
status: stable
generated: { by: claude-code/claude-sonnet-5-5, at: '2026-11-29T12:00:00Z' }
sources:
  - id: readme
    resource: README.md
    title: README
---

# Install

The distribution is `llm-assayer-eval` and the import name is `assayer`; Python
3.11 or later.[^readme]

```bash
pip install llm-assayer-eval            # or 'llm-assayer-eval[all]' for every extra
```

The core needs only `numpy` and `scikit-learn`; other features come from extras,
and using one whose extra is missing raises an `ImportError` that names it. To
work on the library, clone the repository, `pip install -e '.[all]'` and run
`scripts/setup.sh` to enable the git hooks.[^readme]

# First Experiment

A `Runner` runs a target, any callable, over a `Dataset` of `Case`s and returns
an `Experiment` with its Trajectories and Scores:[^readme]

```python
from assayer.metrics import corpus_metric, make_f1
from assayer.models import Case, Dataset
from assayer.runner import Runner

dataset = Dataset(
    "tickets", [Case(input="My invoice is wrong", id="c1", expected_output="billing")]
)
runner = Runner(lambda text: "billing", [corpus_metric("f1", make_f1())])
experiment = runner.run(dataset)
```

# Next

* [Runner](architecture/runner.md) and [domain models](architecture/domain-models.md).
* [Metric contract](metrics/metric-contract.md).
* [Examples](architecture/examples-and-live-evaluation.md).

[^readme]: README
