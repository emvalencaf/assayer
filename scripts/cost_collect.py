# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Collect the cost and time of developing Assayer and keep it in the private runs repository.

Run by hand, from a checkout of the project: ``uv run scripts/cost_collect.py``. It reads the
local transcripts of the project, the factory transcripts saved in the runs repository and
the issues, pull requests and Actions runs of the project, then pushes to ``metrics/``:

- ``rows.jsonl``: one row per segment of a session, and one per Actions run of an agent
  workflow that saved no transcript. No conversation text.
- ``github.json``: ``issues``, ``pulls`` and ``runs``, each keyed by number or id.
- ``collected.json``: when the last collection was pushed.

``load`` reads the three back from a clone. The push is refused unless the destination
repository is private.

Then it renders the dashboard of everything kept to ``.claude/usage/cost-dashboard.html``,
which git ignores. With ``--dry-run`` it renders and pushes nothing.
"""

import argparse
import json
import re
import subprocess
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).parent))

from cost_dashboard import render
from cost_rows import REPOSITORY, new_row, parse_moment, session_rows

# fixed, with no option to change it: the page holds costs and must stay out of git
OUTPUT = Path(__file__).resolve().parents[1] / ".claude" / "usage" / "cost-dashboard.html"
RUNS_REPOSITORY = "emvalencaf/assayer-runs"
# workflow file of each factory task that runs an agent, named like its folder of transcripts
TASKS = ("implement", "review", "prompt-review", "fix-review", "document")
SAVED = re.compile(r"\d{4}-\d{2}-\d{2}-(\d+)-([0-9a-f-]{36})")
RETENTION_DAYS = 30
PUSH_ATTEMPTS = 5
LINKS = re.compile(
    r"\b(close[sd]?|fix(?:es|ed)?|resolve[sd]?|refs?)\b((?:[\s,:]+(?:and\s+)?#\d+)+)",
    re.IGNORECASE,
)

# arguments and selection of each list nested in an issue or a pull request
NESTED = {
    "issues": {
        "labels": ("", "nodes { name }"),
        "timelineItems": (
            ", itemTypes: [LABELED_EVENT, UNLABELED_EVENT, CROSS_REFERENCED_EVENT]",
            """nodes {
              __typename
              ... on LabeledEvent { createdAt label { name } }
              ... on UnlabeledEvent { createdAt label { name } }
              ... on CrossReferencedEvent {
                createdAt
                source { __typename ... on Issue { number } ... on PullRequest { number } }
              }
            }""",
        ),
    },
    "pullRequests": {
        "files": ("", "totalCount nodes { path }"),
        "reviews": ("", "nodes { submittedAt state author { __typename login } }"),
        "comments": ("", "nodes { createdAt author { __typename login } }"),
    },
}
_TYPES = {"issues": "Issue", "pullRequests": "PullRequest"}
_FIELDS = {
    "issues": "number title state stateReason createdAt closedAt parent { number }",
    "pullRequests": "number headRefName baseRefName state isDraft createdAt mergedAt closedAt "
    "body author { __typename login }",
}


def _connection(kind, field, after=""):
    arguments, selection = NESTED[kind][field]
    return (
        f"{field}(first: 100{after}{arguments}) "
        f"{{ pageInfo {{ hasNextPage endCursor }} {selection} }}"
    )


def _query(kind):
    nested = " ".join(_connection(kind, field) for field in NESTED[kind])
    return f"""
query($owner: String!, $name: String!, $endCursor: String) {{
  repository(owner: $owner, name: $name) {{
    {kind}(first: 50, after: $endCursor) {{
      pageInfo {{ hasNextPage endCursor }}
      nodes {{ id {_FIELDS[kind]} {nested} }}
    }}
  }}
}}
"""


_ISSUES = _query("issues")
_PULLS = _query("pullRequests")


class Data(NamedTuple):
    """What the runs repository keeps under ``metrics/``."""

    rows: list
    github: dict
    collected_at: datetime | None


def read_records(path, corrupt=None):
    """The records of a transcript; a line still being written is left out.

    Args:
        path: The transcript.
        corrupt: Dict that gets ``{path: lines}`` for the lines that hold no record.
    """
    records, broken = [], 0
    # only a newline ends a line: a record may hold other line separators as they are
    *lines, unfinished = path.read_text(encoding="utf-8", errors="replace").split("\n")
    for line in (*lines, unfinished):
        try:
            record = json.loads(line)
        except ValueError:
            record = None
        if isinstance(record, dict):
            records.append(record)
        elif line.strip() and (record is not None or line is not unfinished):
            broken += 1
    if broken and corrupt is not None:
        corrupt[path] = broken
    return records


def read_subagents(transcript, corrupt=None):
    found = []
    for path in sorted((transcript.with_suffix("") / "subagents").rglob("agent-*.jsonl")):
        meta = path.with_suffix(".meta.json")
        use_id = json.loads(meta.read_text()).get("toolUseId") if meta.is_file() else None
        found.append((use_id, read_records(path, corrupt)))
    return found


def _first_cwd(records):
    return next((r["cwd"] for r in records if r.get("cwd")), "")


def _belongs(cwd, roots):
    for root in roots:
        encoded = re.sub(r"[^A-Za-z0-9]", "-", root)
        # the checkout, a worktree beside or inside it, or a scratchpad of one of its sessions
        if re.match(rf"{re.escape(root)}(?:$|[/-])", cwd) or re.search(
            rf"/claude-\d+/{re.escape(encoded)}/", cwd
        ):
            return True
    return False


def local_rows(projects, roots, repository=REPOSITORY, corrupt=None):
    """Rows of the local sessions whose first folder is one of the project's."""
    largest = {}
    for path in Path(projects).glob("*/*.jsonl"):
        kept = largest.get(path.stem)
        if not kept or path.stat().st_size > kept.stat().st_size:
            largest[path.stem] = path
    rows = []
    for session_id, path in sorted(largest.items()):
        broken = {}
        records = read_records(path, broken)
        if _belongs(_first_cwd(records), roots):
            rows += session_rows(
                session_id,
                records,
                subagents=read_subagents(path, broken),
                roots=roots,
                repository=repository,
            )
            if corrupt is not None:
                corrupt.update(broken)
    return rows


def _saved_sessions(runs_clone):
    """``(task, path, run id, session id)`` of every transcript saved in the runs repository."""
    for task in TASKS:
        for path in sorted((Path(runs_clone) / task).glob("*.jsonl")):
            saved = SAVED.fullmatch(path.stem)
            # the repository is written by agent runs: a link could point anywhere
            if saved and not path.is_symlink() and not path.with_suffix("").is_symlink():
                yield task, path, *saved.groups()


def factory_rows(runs_clone, repository=REPOSITORY, corrupt=None):
    """Rows of the sessions saved in the runs repository; the largest copy of each one."""
    largest = {}
    for saved in _saved_sessions(runs_clone):
        _, path, _, session_id = saved
        kept = largest.get(session_id)
        if not kept or path.stat().st_size > kept[1].stat().st_size:
            largest[session_id] = saved
    rows = []
    for task, path, run_id, session_id in largest.values():
        records = read_records(path, corrupt)
        rows += session_rows(
            session_id,
            records,
            subagents=read_subagents(path, corrupt),
            roots=[_first_cwd(records)] if _first_cwd(records) else [],
            repository=repository,
            source="factory",
            task=task,
            run_id=run_id,
        )
    return rows


def covered_runs(runs_clone, rows):
    """Ids of the runs whose session has rows, under whichever run it was read from."""
    read = {row["session_id"] for row in rows}
    return {run for _, _, run, session in _saved_sessions(runs_clone) if session in read}


def _seconds(start, end):
    if not start or not end:
        return None
    return (parse_moment(end) - parse_moment(start)).total_seconds()


def run_rows(runs, covered):
    """A row of unknown cost for each agent run that has no transcript."""
    rows = []
    for run in runs:
        task = Path(run.get("path", "")).stem
        run_id = str(run["id"])
        if (
            task not in TASKS
            or run_id in covered
            or run.get("status") != "completed"
            or run.get("conclusion") == "skipped"
        ):
            continue
        lasted = _seconds(run.get("run_started_at"), run.get("updated_at"))
        rows.append(
            new_row(
                source="factory",
                task=task,
                run_id=run_id,
                started_at=run.get("run_started_at"),
                ended_at=run.get("updated_at"),
                recorded_duration_ms=None if lasted is None else round(lasted * 1000),
                branches=[run["head_branch"]] if run.get("head_branch") else [],
            )
        )
    return rows


def merge(kept, found):
    """The rows to keep: a session found again replaces its rows, any other row stays."""
    replaced = {row["session_id"] for row in found if row["session_id"]}
    runs_found = {row["run_id"] for row in found if not row["session_id"]}
    rows = [
        row
        for row in kept
        if (
            row["session_id"] not in replaced
            if row["session_id"]
            else row["run_id"] not in runs_found
        )
    ] + found
    saved = {row["run_id"] for row in rows if row["session_id"] and row["run_id"]}
    return sorted(
        (row for row in rows if row["session_id"] or row["run_id"] not in saved),
        key=lambda r: (r["session_id"] or "", r["run_id"] or "", r["segment"]),
    )


def _pull_record(node):
    closes, refs = set(), set()
    for keyword, numbers in LINKS.findall(node.get("body") or ""):
        target = refs if keyword.lower().startswith("ref") else closes
        target.update(map(int, re.findall(r"\d+", numbers)))

    def who(item, at):
        author = item.get("author") or {}
        return {
            "author": author.get("login"),
            "author_type": author.get("__typename"),
            at: item[at],
        }

    fields = ("headRefName", "baseRefName", "state", "isDraft")
    fields += ("createdAt", "mergedAt", "closedAt")
    return {
        **{name: node.get(name) for name in fields},
        "author": (node.get("author") or {}).get("login"),
        "closes": sorted(closes),
        "refs": sorted(refs),
        "files": [f["path"] for f in (node.get("files") or {}).get("nodes", [])],
        "files_total": (node.get("files") or {}).get("totalCount"),
        "reviews": [
            who(r, "submittedAt") | {"state": r.get("state")}
            for r in (node.get("reviews") or {}).get("nodes", [])
        ],
        "comments": [who(c, "createdAt") for c in (node.get("comments") or {}).get("nodes", [])],
    }


def _issue_record(node):
    events = (node.get("timelineItems") or {}).get("nodes", [])
    return {
        **{n: node.get(n) for n in ("title", "state", "stateReason", "createdAt", "closedAt")},
        "parent": (node.get("parent") or {}).get("number"),
        "labels": [label["name"] for label in node["labels"]["nodes"]],
        "labelled": [
            {
                "label": e["label"]["name"],
                "added": e["__typename"] == "LabeledEvent",
                "at": e["createdAt"],
            }
            for e in events
            if e["__typename"] != "CrossReferencedEvent"
        ],
        "referenced_by": [
            {
                "number": e["source"]["number"],
                "kind": e["source"]["__typename"],
                "at": e["createdAt"],
            }
            for e in events
            if e["__typename"] == "CrossReferencedEvent" and e["source"].get("number")
        ],
    }


def github_data(fetch, runs):
    """What is kept of GitHub: dates, numbers, states and paths.

    Args:
        fetch: Returns the GraphQL nodes of ``issues`` or ``pullRequests``.
        runs: Actions runs as the REST API returns them.
    """
    fields = ("name", "path", "event", "status", "conclusion", "head_branch", "run_attempt")
    fields += ("display_title",)
    fields += ("created_at", "run_started_at", "updated_at")
    return {
        "issues": {str(n["number"]): _issue_record(n) for n in fetch("issues")},
        "pulls": {str(n["number"]): _pull_record(n) for n in fetch("pullRequests")},
        "runs": {str(r["id"]): {name: r.get(name) for name in fields} for r in runs},
    }


def load(clone):
    """Read ``metrics/`` of a clone of the runs repository; empty when never collected."""
    folder = Path(clone) / "metrics"

    def read(name, empty):
        path = folder / name
        return path.read_text() if path.is_file() else empty

    collected = json.loads(read("collected.json", "{}")).get("at")
    return Data(
        [json.loads(line) for line in read("rows.jsonl", "").splitlines()],
        json.loads(read("github.json", "{}")),
        datetime.fromisoformat(collected) if collected else None,
    )


def keep(clone, rows, github, now):
    """Merge what was collected into ``metrics/`` of the clone."""
    kept = load(clone)
    folder = Path(clone) / "metrics"
    folder.mkdir(exist_ok=True)
    lines = [json.dumps(row, sort_keys=True) + "\n" for row in merge(kept.rows, rows)]
    (folder / "rows.jsonl").write_text("".join(lines))
    merged = dict(kept.github)
    for kind, found in github.items():
        merged[kind] = merged.get(kind, {}) | found
    (folder / "github.json").write_text(json.dumps(merged, indent=1, sort_keys=True) + "\n")
    (folder / "collected.json").write_text(json.dumps({"at": now.isoformat()}) + "\n")


def loss_warning(last, now, retention_days):
    """A warning when transcripts may have been deleted before they were collected."""
    if last is None or now - last <= timedelta(days=retention_days):
        return None
    return (
        f"warning: the last collection was {(now - last).days} days ago and Claude Code "
        f"deletes transcripts after {retention_days}: some sessions may be lost"
    )


def _output(*command, cwd=None):
    done = subprocess.run(command, cwd=cwd, capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"cost_collect: {' '.join(command[:3])} failed: {done.stderr.strip()}")
    return done.stdout


def repository_is_private(repository):
    return json.loads(_output("gh", "api", f"repos/{repository}", "--jq", ".private"))


def push(clone, repository, is_private=repository_is_private):
    """Commit ``metrics/`` and push it, only to a repository that is private."""
    if is_private(repository) is not True:
        sys.exit(f"cost_collect: push refused, {repository} is not private")
    _output("git", "add", "--all", "metrics", cwd=clone)
    if not _output("git", "status", "--porcelain", "metrics", cwd=clone):
        return
    _output("git", "commit", "-q", "-m", "metrics: collect cost and time rows", cwd=clone)
    helper = ("-c", "credential.helper=!gh auth git-credential")
    for attempt in range(1, PUSH_ATTEMPTS + 1):
        done = subprocess.run(
            ["git", *helper, "push", "-q", "origin", "HEAD"], cwd=clone, capture_output=True
        )
        if not done.returncode:
            return
        if attempt == PUSH_ATTEMPTS:
            sys.exit(f"cost_collect: git push failed: {done.stderr.decode().strip()}")
        # factory runs push transcripts to the same repository
        _output("git", *helper, "pull", "-q", "--rebase", cwd=clone)


def _lines(*command):
    return [json.loads(line) for line in _output(*command).splitlines()]


def complete_node(node, kind, follow):
    """Read the following pages of every list nested in an issue or a pull request.

    Args:
        node: The GraphQL node, with the first page of each list.
        kind: ``issues`` or ``pullRequests``.
        follow: Returns the page of ``(kind, node id, field, cursor)``.
    """
    for field in NESTED[kind]:
        found = node.get(field)
        while found and (found.get("pageInfo") or {}).get("hasNextPage"):
            page = follow(kind, node["id"], field, found["pageInfo"]["endCursor"])
            found["nodes"] += page["nodes"]
            found["pageInfo"] = page["pageInfo"]
    return node


def _follow(kind, node_id, field, after):
    query = (
        "query($id: ID!, $after: String) { node(id: $id) { "
        f"... on {_TYPES[kind]} {{ {_connection(kind, field, ', after: $after')} }} }} }}"
    )
    command = ["gh", "api", "graphql", "-f", f"query={query}", "-f", f"id={node_id}"]
    command += ["-f", f"after={after}", "--jq", f".data.node.{field}"]
    return json.loads(_output(*command))


def _fetch(repository):
    owner, name = repository.split("/")

    def fetch(kind):
        query = _ISSUES if kind == "issues" else _PULLS
        nodes = _lines(
            "gh", "api", "graphql", "--paginate", "-f", f"query={query}",
            "-f", f"owner={owner}", "-f", f"name={name}",
            "--jq", f".data.repository.{kind}.nodes[]",
        )  # fmt: skip
        return [complete_node(node, kind, _follow) for node in nodes]

    return fetch


def project_roots():
    """The main checkout of the project and its worktrees."""
    here = Path(__file__).parent
    listed = _output("git", "worktree", "list", "--porcelain", cwd=here).splitlines()
    return [line.removeprefix("worktree ") for line in listed if line.startswith("worktree ")]


def retention_days(settings):
    """The days Claude Code keeps transcripts; warns when the settings cannot say."""
    if not settings.exists():
        return RETENTION_DAYS
    try:
        found = json.loads(settings.read_text())
        if not isinstance(found, dict):
            raise ValueError("not a JSON object")
        return int(found.get("cleanupPeriodDays", RETENTION_DAYS))
    except (OSError, ValueError, TypeError) as error:
        print(
            f"warning: cannot read the retention from {settings} ({error}): "
            f"assuming {RETENTION_DAYS} days",
            file=sys.stderr,
        )
        return RETENTION_DAYS


def write_dashboard(data):
    """Write the page of what is kept to the git-ignored ``OUTPUT``."""
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(render(data.rows, data.github, data.collected_at))
    print(f"cost_collect: dashboard written to {OUTPUT}")


def main():
    claude = Path.home() / ".claude"
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--projects", type=Path, default=claude / "projects")
    parser.add_argument("--repository", default=REPOSITORY)
    parser.add_argument("--runs-repository", default=RUNS_REPOSITORY)
    parser.add_argument(
        "--dry-run", action="store_true", help="collect and render the dashboard, push nothing"
    )
    args = parser.parse_args()

    now = datetime.now(UTC)
    with tempfile.TemporaryDirectory() as temporary:
        clone = Path(temporary) / "runs"
        _output("gh", "repo", "clone", args.runs_repository, str(clone), "--", "--depth=1")
        warning = loss_warning(
            load(clone).collected_at, now, retention_days(claude / "settings.json")
        )
        if warning:
            print(warning, file=sys.stderr)
        corrupt = {}
        local = local_rows(args.projects, project_roots(), args.repository, corrupt)
        factory = factory_rows(clone, args.repository, corrupt)
        if corrupt:
            print(
                f"warning: {sum(corrupt.values())} corrupt transcript lines in "
                f"{len(corrupt)} files were left out",
                file=sys.stderr,
            )
        runs = _lines(
            "gh", "api", f"repos/{args.repository}/actions/runs?per_page=100",
            "--paginate", "--jq", ".workflow_runs[]",
        )  # fmt: skip
        unknown = run_rows(runs, covered_runs(clone, factory))
        github = github_data(_fetch(args.repository), runs)
        keep(clone, local + factory + unknown, github, now)
        print(
            f"cost_collect: {len(local)} local, {len(factory)} factory and "
            f"{len(unknown)} run-only rows collected; {len(load(clone).rows)} kept"
        )
        if args.dry_run:
            print("cost_collect: dry run, nothing pushed")
        else:
            # before rendering, so that a failure of the page never loses the history
            push(clone, args.runs_repository)
            print(f"cost_collect: pushed metrics/ to {args.runs_repository}")
        write_dashboard(load(clone))


if __name__ == "__main__":
    main()
