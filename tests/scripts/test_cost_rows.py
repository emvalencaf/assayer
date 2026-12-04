"""Turning session transcripts into one row per segment. All fixtures are synthetic."""

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))

from cost_rows import session_rows

ROOT = "/work/proj"
START = datetime(2030, 1, 1, tzinfo=UTC)


def at(seconds):
    return (START + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


class Transcript:
    """Builds the records of a synthetic transcript."""

    def __init__(self):
        self.records = []
        self.count = 0

    def add(self, kind, seconds, **fields):
        record = {"type": kind, "timestamp": at(seconds), "cwd": ROOT, "gitBranch": "main"}
        self.records.append(record | fields)
        return self

    def prompt(self, seconds, text="please do the secret thing", **fields):
        return self.add(
            "user", seconds, message={"content": text}, origin={"kind": "human"}, **fields
        )

    def command(self, seconds, name, args=""):
        return self.prompt(
            seconds,
            f"<command-name>/{name}</command-name>\n<command-args>{args}</command-args>",
        )

    def reply(self, seconds, output=100, tools=(), model="model-a", **fields):
        self.count += 1
        content = [{"type": "text", "text": "secret answer"}]
        content += [
            {"type": "tool_use", "id": use_id, "name": name, "input": given}
            for use_id, name, given in tools
        ]
        usage = {"input_tokens": 10, "output_tokens": output}
        message = {"id": f"msg-{id(self)}-{self.count}", "model": model, "content": content}
        return self.add("assistant", seconds, message=message | {"usage": usage}, **fields)

    def result(self, seconds, use_id):
        content = [{"type": "tool_result", "tool_use_id": use_id, "content": "secret output"}]
        return self.add("user", seconds, message={"content": content}, toolUseResult={})

    def cost(self, usd, start=1, output=1000, duration=5000, model="model-a"):
        usage = {"inputTokens": 40, "outputTokens": output, "costUSD": usd}
        self.records.append(
            {
                "type": "cost-state",
                "startTime": start,
                "totalCostUSD": usd,
                "totalDuration": duration,
                "modelUsage": {model: usage},
            }
        )
        return self


def rows_of(transcript, subagents=(), **given):
    return session_rows("s1", transcript.records, subagents=list(subagents), roots=[ROOT], **given)


def two_skills():
    return (
        Transcript()
        .command(0, "implement", "#12")
        .reply(10, output=300)
        .reply(20, tools=[("t1", "Skill", {"skill": "tdd", "args": "secret words"})])
        .reply(30, output=100)
    )


def test_a_segment_is_the_stretch_between_two_skills():
    rows = rows_of(two_skills())

    assert [(r["segment"], r["skill"], r["trigger"], r["command"]) for r in rows] == [
        (0, "implement", "user", "implement"),
        (1, "tdd", "model", "implement"),
    ]
    assert rows[0]["skill_issues"] == [12]
    assert rows[1]["tokens"]["model-a"]["output"] == 100
    assert (rows[0]["started_at"], rows[0]["ended_at"]) == (at(0), at(20))


def test_builtin_commands_open_no_segment():
    rows = rows_of(Transcript().command(0, "clear").prompt(1).reply(2))

    assert [(r["skill"], r["trigger"]) for r in rows] == [(None, None)]


def test_rows_hold_no_conversation_text():
    assert "secret" not in json.dumps(rows_of(two_skills()))


def test_branches_issues_pull_requests_and_edited_paths_are_kept():
    transcript = (
        Transcript()
        .prompt(0, "look at #7")
        .reply(
            1,
            gitBranch="feat/x-7",
            tools=[
                ("a", "Bash", {"command": "gh issue view 8 --json body && gh pr diff 9"}),
                ("b", "Edit", {"file_path": f"{ROOT}/src/a.py"}),
                ("c", "Write", {"file_path": f"{ROOT}/.claude/worktrees/w1/scripts/b.py"}),
                ("d", "Edit", {"file_path": "/home/someone/private.txt"}),
            ],
        )
    )
    transcript.records.append({"type": "pr-link", "prNumber": 11, "prRepository": "o/r"})

    (row,) = rows_of(transcript, repository="o/r")

    assert row["branches"] == ["main", "feat/x-7"]
    assert row["issues"] == [7, 8]
    assert row["prs"] == [9, 11]
    assert row["edited"] == ["scripts/b.py", "src/a.py"]


def test_active_time_drops_long_pauses_and_waits_for_the_maintainer():
    transcript = (
        Transcript()
        .prompt(0)
        .reply(60)
        .reply(1000)  # a pause over 5 minutes
        .prompt(1100)  # waiting for the maintainer
        .reply(1110, tools=[("q", "AskUserQuestion", {})])
        .result(1200, "q")  # waiting too
        .reply(1220)
    )

    (row,) = rows_of(transcript)

    assert row["active_seconds"] == 60 + 10 + 20


def test_the_cost_is_apportioned_by_weight_and_adds_up_exactly():
    (first, second) = rows_of(two_skills().cost(1.0000000001, output=1000))

    assert first["cost_nanousd"] + second["cost_nanousd"] == 1_000_000_000
    assert first["cost_nanousd"] > second["cost_nanousd"] > 0
    assert first["tokens"]["model-a"]["output"] + second["tokens"]["model-a"]["output"] == 1000
    assert (first["recorded_duration_ms"], second["recorded_duration_ms"]) == (5000, None)
    assert first["cost_incomplete"] is False


def test_records_of_one_start_time_are_cumulative_and_other_start_times_add_up():
    transcript = two_skills().cost(0.4, start=1).cost(3.0, start=2).cost(6.0, start=1)

    rows = rows_of(transcript)

    assert sum(r["cost_nanousd"] for r in rows) == 9_000_000_000
    assert rows[0]["recorded_duration_ms"] == 10000


def test_a_cost_of_a_model_with_no_message_is_still_apportioned():
    rows = rows_of(two_skills().cost(0.5, model="model-hidden"))

    assert sum(r["cost_nanousd"] for r in rows) == 500_000_000


def test_activity_after_the_last_record_is_flagged():
    rows = rows_of(two_skills().cost(1.0).reply(40))

    assert all(r["cost_incomplete"] for r in rows)


def test_a_session_without_cost_state_has_unknown_cost_and_its_own_tokens():
    rows = rows_of(two_skills())

    assert [r["cost_nanousd"] for r in rows] == [None, None]
    assert rows[0]["tokens"]["model-a"]["output"] == 400


def test_subagent_usage_stays_in_the_segment_that_started_it_once():
    transcript = (
        Transcript()
        .command(0, "implement")
        .reply(1, tools=[("agent-1", "Agent", {"prompt": "secret"})])
        .reply(2, tools=[("t", "Skill", {"skill": "tdd"})])
        .reply(3)
    )
    child = Transcript().reply(
        50, output=7000, tools=[("agent-2", "Agent", {}), ("e", "Edit", {"file_path": "x.py"})]
    )
    grandchild = Transcript().reply(60, output=500)
    # each message is written once per content block
    child.records.append(child.records[-1])

    rows = rows_of(
        transcript,
        subagents=[("agent-2", grandchild.records), ("agent-1", child.records)],
    )

    assert [r["tokens"]["model-a"]["output"] for r in rows] == [100 + 100 + 7500, 100]
    assert rows[0]["edited"] == ["x.py"]
    assert rows[0]["active_seconds"] == 2


def test_a_session_with_no_activity_makes_no_row():
    assert rows_of(Transcript().cost(0.0)) == []


def test_the_next_maintainer_message_ends_the_command():
    transcript = (
        Transcript()
        .command(0, "implement", "#12")
        .reply(1, tools=[("a", "Agent", {})])
        .result(2, "a")
        # a hook or the system writes these, not the maintainer
        .add("user", 3, message={"content": "injected"}, isMeta=True)
        .add("user", 4, message={"content": "injected"}, origin={"kind": "task-notification"})
        .reply(5, tools=[("t", "Skill", {"skill": "tdd"})])
        .prompt(6, "now something unrelated")
        .reply(7, tools=[("u", "Skill", {"skill": "code-review"})])
        .reply(8)
    )

    rows = rows_of(transcript)

    assert [(r["skill"], r["command"]) for r in rows] == [
        ("implement", "implement"),
        ("tdd", "implement"),
        ("code-review", None),
    ]
