"""The committed pages of the factory tour are what docs/factory-tour/build.py generates."""

import importlib.util
from pathlib import Path

TOUR = Path(__file__).resolve().parents[2] / "docs" / "factory-tour"


def load_builder():
    spec = importlib.util.spec_from_file_location("factory_tour_build", TOUR / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def pages(folder):
    found = [folder / "index.html", *(folder / "diagrams").glob("*.html")]
    return {str(p.relative_to(folder)): p.read_text(encoding="utf-8") for p in found}


def test_the_committed_pages_match_the_builder(tmp_path):
    load_builder().main(tmp_path)

    built, committed = pages(tmp_path), pages(TOUR)

    assert sorted(committed) == sorted(built)
    stale = [name for name in built if built[name] != committed[name]]
    assert not stale, f"run: uv run docs/factory-tour/build.py (stale: {stale})"
