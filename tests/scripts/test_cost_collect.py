"""Collecting the sources and keeping the rows. Synthetic data, local repositories only."""

import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))

import cost_collect

NOW = datetime(2030, 3, 1, tzinfo=UTC)


def write_session(path, cwd, replies=1, cost=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    records = [
        {
            "type": "assistant",
            "timestamp": f"2030-01-01T00:00:{n:02d}Z",
            "cwd": cwd,
            "message": {"id": f"{path.stem}-{n}", "model": "m", "usage": {"output_tokens": 5}},
        }
        for n in range(replies)
    ]
    if cost is not None:
        usage = {"outputTokens": 5, "costUSD": cost}
        records.append(
            {"type": "cost-state", "startTime": 1, "totalCostUSD": cost, "modelUsage": {"m": usage}}
        )
    path.write_text("".join(json.dumps(r) + "\n" for r in records))


def run(run_id, workflow="review.yml", conclusion="success"):
    return {
        "id": run_id,
        "name": "Review",
        "path": f".github/workflows/{workflow}",
        "status": "completed",
        "conclusion": conclusion,
        "head_branch": "feat/factory-spec-3",
        "created_at": "2030-01-02T00:00:00Z",
        "run_started_at": "2030-01-02T00:00:00Z",
        "updated_at": "2030-01-02T00:02:00Z",
    }


def test_sessions_of_the_project_its_worktrees_and_scratchpads_are_found(tmp_path):
    projects = tmp_path / "projects"
    write_session(projects / "-w-proj" / "main.jsonl", "/w/proj/src")
    write_session(projects / "-w-proj-9" / "sibling.jsonl", "/w/proj-9")
    write_session(projects / "x" / "listed.jsonl", "/elsewhere/tree")
    write_session(projects / "y" / "scratch.jsonl", "/tmp/claude-1/-w-proj/abc/scratchpad")
    write_session(projects / "z" / "other.jsonl", "/w/project-other")
    write_session(projects / "-w-proj" / "main" / "subagents" / "agent-a.jsonl", "/w/proj")

    rows = cost_collect.local_rows(projects, ["/w/proj", "/elsewhere/tree"])

    assert sorted(r["session_id"] for r in rows) == ["listed", "main", "scratch", "sibling"]
    main = next(r for r in rows if r["session_id"] == "main")
    assert main["tokens"]["m"]["output"] == 10


def test_factory_runs_take_task_and_run_id_from_the_saved_layout(tmp_path):
    session = "11111111-2222-3333-4444-555555555555"
    write_session(
        tmp_path / "review" / f"2030-01-02-42-{session}.jsonl",
        "/home/runner/work/p/p",
        cost=0.25,
    )
    write_session(
        tmp_path / "review" / f"2030-01-02-42-{session}" / "subagents" / "agent-a.jsonl",
        "/home/runner/work/p/p",
    )
    (tmp_path / "review" / "2030-01-02-42-rtk-gain-abc.json").write_text("{}")

    (row,) = cost_collect.factory_rows(tmp_path)

    assert (row["source"], row["task"], row["run_id"]) == ("factory", "review", "42")
    assert (row["session_id"], row["cost_nanousd"]) == (session, 250_000_000)
    assert row["tokens"]["m"]["output"] == 5


def test_an_actions_run_without_a_transcript_is_kept_with_unknown_cost():
    runs = [run(1), run(2), run(3, conclusion="skipped"), run(4, workflow="ci.yml")]

    (row,) = cost_collect.run_rows(runs, covered={"2"})

    assert (row["run_id"], row["task"], row["source"]) == ("1", "review", "factory")
    assert (row["session_id"], row["cost_nanousd"], row["tokens"]) == (None, None, {})
    assert row["recorded_duration_ms"] == 120_000


def row(session, segment, run_id=None, tokens=1):
    return {"session_id": session, "segment": segment, "run_id": run_id, "tokens": tokens}


def test_collecting_again_replaces_a_grown_session_and_keeps_vanished_ones():
    kept = [row("gone", 0), row("grown", 0), row(None, 0, run_id="7")]
    found = [row("grown", 0, tokens=2), row("grown", 1), row("late", 0, run_id="7")]

    once = cost_collect.merge(kept, found)

    assert cost_collect.merge(once, found) == once
    assert sorted((r["session_id"], r["segment"], r["tokens"]) for r in once) == [
        ("gone", 0, 1),
        ("grown", 0, 2),
        ("grown", 1, 1),
        ("late", 0, 1),
    ]


def test_a_run_row_does_not_come_back_once_its_transcript_was_kept():
    kept = [row("s", 0, run_id="7")]

    assert cost_collect.merge(kept, [row(None, 0, run_id="7")]) == kept


def git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def remote(tmp_path):
    """An empty bare repository standing for assayer-runs."""
    bare = tmp_path / "remote.git"
    git("init", "-q", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    seed = tmp_path / "seed"
    git("clone", "-q", str(bare), str(seed), cwd=tmp_path)
    git("config", "user.name", "t", cwd=seed)
    git("config", "user.email", "t@invalid", cwd=seed)
    git("commit", "-q", "--allow-empty", "-m", "seed", cwd=seed)
    git("push", "-q", "origin", "HEAD:main", cwd=seed)
    return bare


def clone_of(remote, folder):
    git("clone", "-q", str(remote), str(folder), cwd=folder.parent)
    git("config", "user.name", "t", cwd=folder)
    git("config", "user.email", "t@invalid", cwd=folder)
    return folder


@pytest.mark.parametrize("private", [False, None, "true"])
def test_the_push_is_refused_unless_the_destination_is_private(tmp_path, remote, private):
    clone = clone_of(remote, tmp_path / "clone")
    cost_collect.keep(clone, [row("s", 0)], {}, NOW)

    with pytest.raises(SystemExit, match="not private"):
        cost_collect.push(clone, "o/r", is_private=lambda repository: private)

    assert not (clone_of(remote, tmp_path / "check") / "metrics").exists()


def test_rows_github_data_and_the_collection_time_are_pushed_and_loaded(tmp_path, remote):
    clone = clone_of(remote, tmp_path / "clone")
    cost_collect.keep(clone, [row("s", 0)], {"issues": {"1": {"state": "OPEN"}}}, NOW)
    cost_collect.keep(clone, [row("t", 0)], {"issues": {"2": {"state": "CLOSED"}}}, NOW)

    cost_collect.push(clone, "o/r", is_private=lambda repository: True)

    data = cost_collect.load(clone_of(remote, tmp_path / "check"))
    assert [r["session_id"] for r in data.rows] == ["s", "t"]
    assert sorted(data.github["issues"]) == ["1", "2"]
    assert data.collected_at == NOW


def test_it_warns_when_sessions_may_have_been_lost():
    assert cost_collect.loss_warning(None, NOW, 30) is None
    assert cost_collect.loss_warning(NOW - timedelta(days=29), NOW, 30) is None
    assert "31 days" in cost_collect.loss_warning(NOW - timedelta(days=31), NOW, 30)


def test_github_data_keeps_dates_and_numbers_and_no_text_of_pull_requests():
    pages = {
        "issues": [
            {
                "number": 5,
                "title": "A title",
                "state": "CLOSED",
                "stateReason": "COMPLETED",
                "createdAt": "c",
                "closedAt": "d",
                "parent": {"number": 4},
                "labels": {"nodes": [{"name": "bug"}]},
                "timelineItems": {
                    "nodes": [
                        {"__typename": "LabeledEvent", "createdAt": "e", "label": {"name": "bug"}},
                        {
                            "__typename": "CrossReferencedEvent",
                            "createdAt": "f",
                            "source": {"__typename": "PullRequest", "number": 6},
                        },
                    ]
                },
            }
        ],
        "pullRequests": [
            {
                "number": 6,
                "headRefName": "feat/x",
                "body": "secret prose. Closes #5, refs #4 and #3.",
                "author": {"__typename": "User", "login": "me"},
                "files": {"nodes": [{"path": "src/a.py"}]},
                "reviews": {"nodes": []},
                "comments": {"nodes": []},
            }
        ],
    }

    data = cost_collect.github_data(lambda kind: pages[kind], [run(1)])

    assert data["issues"]["5"]["parent"] == 4
    assert data["issues"]["5"]["labelled"] == [{"label": "bug", "added": True, "at": "e"}]
    assert data["issues"]["5"]["referenced_by"] == [{"number": 6, "kind": "PullRequest", "at": "f"}]
    pull = data["pulls"]["6"]
    assert (pull["closes"], pull["refs"], pull["files"]) == ([5], [3, 4], ["src/a.py"])
    assert "secret" not in json.dumps(data)
    assert data["runs"]["1"]["run_started_at"] == "2030-01-02T00:00:00Z"


def test_a_session_saved_under_two_runs_is_read_once(tmp_path):
    session = "11111111-2222-3333-4444-555555555555"
    write_session(tmp_path / "review" / f"2030-01-02-42-{session}.jsonl", "/r")
    write_session(tmp_path / "review" / f"2030-01-03-43-{session}.jsonl", "/r", replies=2)

    (row,) = cost_collect.factory_rows(tmp_path)

    assert (row["run_id"], row["tokens"]["m"]["output"]) == ("43", 10)
    assert cost_collect.covered_runs(tmp_path, [row]) == {"42", "43"}


def test_corrupt_transcript_lines_are_counted_but_not_one_still_being_written(tmp_path):
    path = tmp_path / "t.jsonl"
    path.write_text('{"a": "x\u2028y"}\nbroken\n[1]\n\n{"b": 1}\n{"half', encoding="utf-8")
    corrupt = {}

    records = cost_collect.read_records(path, corrupt)

    assert records == [{"a": "x\u2028y"}, {"b": 1}]
    assert corrupt == {path: 2}


def test_only_the_corrupt_lines_of_the_project_are_reported(tmp_path):
    for name, cwd in (("mine", "/w/proj"), ("other", "/w/else")):
        path = tmp_path / "p" / f"{name}.jsonl"
        write_session(path, cwd)
        path.write_text(path.read_text() + "broken\n")
    corrupt = {}

    cost_collect.local_rows(tmp_path, ["/w/proj"], corrupt=corrupt)

    assert corrupt == {tmp_path / "p" / "mine.jsonl": 1}


@pytest.mark.parametrize("content", ["{broken", "[]", '{"cleanupPeriodDays": "soon"}'])
def test_a_corrupt_settings_file_is_warned_about(tmp_path, capsys, content):
    settings = tmp_path / "settings.json"
    settings.write_text(content)

    assert cost_collect.retention_days(settings) == 30
    assert "warning" in capsys.readouterr().err


def test_no_settings_file_or_no_retention_in_it_is_silent(tmp_path, capsys):
    settings = tmp_path / "settings.json"
    assert cost_collect.retention_days(settings) == 30
    settings.write_text("{}")
    assert cost_collect.retention_days(settings) == 30
    settings.write_text('{"cleanupPeriodDays": 9}')
    assert cost_collect.retention_days(settings) == 9
    assert capsys.readouterr().err == ""


def test_nested_lists_are_read_to_their_last_page():
    def page(names, cursor=None):
        info = {"hasNextPage": cursor is not None, "endCursor": cursor}
        return {"pageInfo": info, "nodes": [{"name": name} for name in names]}

    node = {"id": "I1", "labels": page(["a"], "c1"), "timelineItems": page([])}
    pages = {"c1": page(["b"], "c2"), "c2": page(["c"])}
    asked = []

    def follow(kind, node_id, field, after):
        asked.append((kind, node_id, field, after))
        return pages[after]

    found = cost_collect.complete_node(node, "issues", follow)

    assert [item["name"] for item in found["labels"]["nodes"]] == ["a", "b", "c"]
    assert asked == [("issues", "I1", "labels", "c1"), ("issues", "I1", "labels", "c2")]


def test_every_nested_list_asks_for_its_page_information():
    for kind, query in (("issues", cost_collect._ISSUES), ("pullRequests", cost_collect._PULLS)):
        # gh paginates on the first page information of the answer: the outer one
        assert query.count("pageInfo") == 1 + len(cost_collect.NESTED[kind])


def test_the_title_of_a_run_is_kept():
    runs = [run(1) | {"display_title": "Add a thing"}]

    data = cost_collect.github_data(lambda kind: [], runs)

    assert data["runs"]["1"]["display_title"] == "Add a thing"
