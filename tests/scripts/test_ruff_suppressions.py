"""Code-less suppressions are rejected by the repository's ruff configuration."""

import subprocess
from pathlib import Path

import pytest

CONFIG = Path(__file__).parents[2] / "pyproject.toml"


@pytest.mark.parametrize(
    ("source", "code"),
    [
        ('x: int = "a"  # type: ignore\n', "PGH003"),
        ("import os  # noqa\n", "PGH004"),
        ("# ruff: noqa\nimport os\n", "PGH004"),
    ],
)
def test_code_less_suppression_fails_ruff(tmp_path, source, code):
    sample = tmp_path / "sample.py"
    sample.write_text(source, encoding="utf-8")

    result = subprocess.run(
        ["uvx", "ruff", "check", "--no-cache", "--config", str(CONFIG), str(sample)],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 1
    assert code in result.stdout
