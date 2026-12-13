"""Turn the records of one session into one row per segment, with no conversation text.

A segment is the stretch of a session between two skills. Phase and issue links are not
decided here: a row holds the raw signals they are computed from.

Several ``cost-state`` records of a session are read as one counter per ``startTime``: the
records of one start time are cumulative, so only the largest counts, and the counters of
different start times do not overlap, so they are added.
"""

import re
from datetime import datetime

PAUSE_SECONDS = 5 * 60
NANO = 1_000_000_000
REPOSITORY = "emvalencaf/assayer"
TOKEN_KINDS = ("input", "output", "cache_read", "cache_write_5m", "cache_write_1h")
# relative to an input token: they only divide a recorded amount, they never price one
WEIGHTS = dict(zip(TOKEN_KINDS, (1.0, 5.0, 0.1, 1.25, 2.0), strict=True))
RECORDED_KINDS = {
    "input": "inputTokens",
    "output": "outputTokens",
    "cache_read": "cacheReadInputTokens",
    "cache_write_5m": "cacheCreationEphemeral5mInputTokens",
    "cache_write_1h": "cacheCreationEphemeral1hInputTokens",
}
BUILTIN_COMMANDS = frozenset(
    "add-dir agents bashes bug clear compact config context cost doctor effort exit export "
    "fast help hooks ide init login logout mcp memory model permissions plugin quit "
    "release-notes rename resume rewind skills status statusline tasks theme upgrade usage "
    "vim".split()
)
# the answer to these tools is the maintainer's, so the wait for it is not agent time
ASKING_TOOLS = ("AskUserQuestion", "ExitPlanMode")
NAME = re.compile(r"[\w.:-]{1,80}")
COMMAND_NAME = re.compile(r"<command-name>/?([^<]*)</command-name>")
COMMAND_ARGS = re.compile(r"<command-args>(.*?)</command-args>", re.DOTALL)
GH_COMMAND = re.compile(r"\bgh\s+(issue|pr)\s+[a-z-]+\s+#?(\d+)")


def parse_moment(stamp):
    """The moment of an ISO 8601 stamp, as transcripts and GitHub write it; None for none."""
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")) if stamp else None


def skill_name(skill):
    """The name of a skill without its plugin; empty for no skill."""
    return (skill or "").split(":")[-1]


def new_row(**signals):
    """A row of the stored schema; a signal not given is left empty."""
    empty = dict.fromkeys(
        "source session_id task run_id skill trigger command started_at ended_at "
        "active_seconds cost_nanousd recorded_duration_ms".split()
    )
    lists = {name: [] for name in ("branches", "skill_issues", "issues", "prs", "edited")}
    return empty | lists | {"segment": 0, "tokens": {}, "cost_incomplete": False} | signals


def session_rows(
    session_id,
    records,
    *,
    subagents=(),
    roots=(),
    repository=REPOSITORY,
    source="local",
    task=None,
    run_id=None,
):
    """The rows of one session.

    Args:
        session_id: Id of the session, the key of its rows.
        records: Parsed records of the main transcript, in file order.
        subagents: ``(tool_use_id, records)`` of every subagent transcript, nested included.
        roots: Checkout folders of the project; edited paths are made relative to them.
        repository: ``owner/name`` whose issue and pull request links are counted.
        source: ``local`` or ``factory``.
        task: Factory task, the folder of the saved run.
        run_id: Actions run id of a factory session.

    Returns:
        A list of dicts, one per segment, in order. Empty when nothing happened.
    """
    reader = _Reader(sorted(roots, key=len, reverse=True), repository)
    reader.read_main(records)
    reader.read_subagents(subagents)
    segments = [s for s in reader.segments if s.start is not None]
    if not segments:
        return []
    rows = [
        new_row(
            source=source,
            session_id=session_id,
            segment=number,
            task=task,
            run_id=run_id,
            skill=s.skill,
            trigger=s.trigger,
            command=s.command,
            started_at=s.start,
            ended_at=s.end,
            active_seconds=round(s.active, 3),
            branches=s.branches,
            skill_issues=sorted(s.skill_issues),
            issues=sorted(s.issues),
            prs=sorted(s.prs),
            edited=sorted(s.edited),
        )
        for number, s in enumerate(segments)
    ]
    usage = [reader.usage_of(s) for s in segments]
    for row, models in zip(rows, usage, strict=True):
        row["tokens"] = {model: dict(kinds) for model, kinds in models.items()}
    recorded = _recorded(records)
    if recorded:
        _apportion(rows, usage, recorded)
        for row in rows:
            row["cost_incomplete"] = reader.unrecorded
    return rows


def _model(name):
    return re.sub(r"(\[\w+\]|-\d{8})+$", "", name)


def _weight(kinds):
    return sum(WEIGHTS[kind] * kinds.get(kind, 0) for kind in TOKEN_KINDS)


def _split_integer(total, shares):
    """Split an integer by shares so that the parts add up to it (largest remainder)."""
    whole = sum(shares)
    if not whole:
        return [total] + [0] * (len(shares) - 1)
    exact = [total * share / whole for share in shares]
    parts = [int(value) for value in exact]
    order = sorted(range(len(parts)), key=lambda i: exact[i] - parts[i], reverse=True)
    for index in order[: total - sum(parts)]:
        parts[index] += 1
    return parts


def _recorded(records):
    """The totals of the cost-state records, or None when there is none."""
    latest = {}
    for record in records:
        if record.get("type") != "cost-state":
            continue
        start = record.get("startTime")
        if start not in latest or record["totalCostUSD"] >= latest[start]["totalCostUSD"]:
            latest[start] = record
    if not latest:
        return None
    models = {}
    for record in latest.values():
        for name, used in record.get("modelUsage", {}).items():
            model = models.setdefault(_model(name), dict.fromkeys((*TOKEN_KINDS, "cost"), 0))
            for kind, field in RECORDED_KINDS.items():
                model[kind] += used.get(field, 0)
            if "cacheCreationEphemeral5mInputTokens" not in used:
                model["cache_write_5m"] += used.get("cacheCreationInputTokens", 0)
            model["cost"] += used.get("costUSD", 0)
    return {
        "cost": sum(round(r["totalCostUSD"] * NANO) for r in latest.values()),
        "duration": sum(r.get("totalDuration", 0) for r in latest.values()),
        "models": models,
    }


def _apportion(rows, usage, recorded):
    """Divide the recorded totals of a session among its rows."""
    overall = [sum(_weight(kinds) for kinds in models.values()) for models in usage]
    amounts = [0.0] * len(rows)
    for model, totals in recorded["models"].items():
        mine = [models.get(model, {}) for models in usage]
        weights = [_weight(kinds) for kinds in mine]
        if not sum(weights):
            weights = overall
        for index, part in enumerate(weights):
            if sum(weights):
                amounts[index] += totals["cost"] * part / sum(weights)
        for kind in TOKEN_KINDS:
            counts = [kinds.get(kind, 0) for kinds in mine]
            parts = _split_integer(totals[kind], counts if sum(counts) else weights)
            for row, part in zip(rows, parts, strict=True):
                tokens = row["tokens"].setdefault(model, dict.fromkeys(TOKEN_KINDS, 0))
                tokens[kind] = part
    if not sum(amounts):
        amounts = overall
    for row, cost in zip(rows, _split_integer(recorded["cost"], amounts), strict=True):
        row["cost_nanousd"] = cost
    rows[0]["recorded_duration_ms"] = recorded["duration"]


class _Segment:
    def __init__(self, skill=None, trigger=None, command=None):
        self.skill, self.trigger, self.command = skill, trigger, command
        self.start = self.end = None
        self.active = 0.0
        self.branches = []
        self.skill_issues, self.issues, self.prs, self.edited = set(), set(), set(), set()


class _Reader:
    def __init__(self, roots, repository):
        self.roots = roots
        self.repository = repository
        self.link = re.compile(rf"github\.com/{re.escape(repository)}/(issues|pull)/(\d+)")
        self.segments = [_Segment()]
        # the command the maintainer typed, until their next message
        self.command = None
        self.messages = {}
        self.tool_segment = {}
        self.unrecorded = False

    def open(self, skill, trigger, command, args):
        segment = _Segment(skill, trigger, command)
        args = str(args or "")
        numbers = re.findall(
            r"(?:#|/issues/|\b(?:issue|spec|ticket)s?\s+#?|^\s*)(\d+)\b", args, re.IGNORECASE
        )
        segment.skill_issues.update(map(int, numbers))
        self.segments.append(segment)
        return segment

    def read_main(self, records):
        previous = None
        asked = set()
        for record in records:
            segment = self.segments[-1]
            kind = record.get("type")
            if kind == "cost-state":
                self.unrecorded = False
            if kind == "pr-link" and record.get("prRepository") == self.repository:
                segment.prs.add(int(record["prNumber"]))
            if kind not in ("user", "assistant"):
                continue
            content = (record.get("message") or {}).get("content")
            blocks = content if isinstance(content, list) else []
            waiting = False
            if kind == "user":
                text = content if isinstance(content, str) else _text(blocks)
                meta = record.get("isMeta") or "toolUseResult" in record
                named = None if meta else COMMAND_NAME.search(text)
                human = not meta and _from_maintainer(record)
                if human:
                    self.command = None
                if named and text.lstrip().startswith("<command-"):
                    name = named.group(1).strip()
                    if name not in BUILTIN_COMMANDS and NAME.fullmatch(name):
                        args = COMMAND_ARGS.search(text)
                        self.command = name
                        segment = self.open(name, "user", name, args and args.group(1))
                if human and not named:
                    self.mentions(segment, text)
                    segment.issues.update(map(int, re.findall(r"(?<![\w&])#(\d+)\b", text)))
                waiting = human or any(b.get("tool_use_id") in asked for b in blocks)
            stamp = record.get("timestamp")
            if stamp:
                moment = parse_moment(stamp)
                segment.start = segment.start or stamp
                segment.end = stamp
                if previous and not waiting:
                    gap = (moment - previous).total_seconds()
                    if 0 < gap <= PAUSE_SECONDS:
                        segment.active += gap
                previous = moment
            self.signals(segment, record)
            if kind == "assistant":
                if self.message(segment, record):
                    self.unrecorded = True
                for block in blocks:
                    if block.get("type") != "tool_use":
                        continue
                    self.tool_segment[block.get("id")] = self.segments[-1]
                    if block.get("name") in ASKING_TOOLS:
                        asked.add(block.get("id"))
                    given = block.get("input") or {}
                    skill = str(given.get("skill", "")).lstrip("/")
                    if block.get("name") == "Skill" and NAME.fullmatch(skill):
                        self.open(skill, "model", self.command, given.get("args"))

    def read_subagents(self, subagents):
        """Give each subagent's usage and signals to the segment that started it."""
        waiting = list(subagents)
        while waiting:
            ready = [s for s in waiting if s[0] in self.tool_segment]
            if not ready:
                ready = waiting[:1]
            for item in ready:
                waiting.remove(item)
                use_id, records = item
                segment = self.tool_segment.get(use_id) or self.at(records)
                for record in records:
                    if record.get("type") != "assistant":
                        continue
                    self.signals(segment, record)
                    self.message(segment, record)
                    for block in record["message"].get("content") or []:
                        if block.get("type") == "tool_use":
                            self.tool_segment[block.get("id")] = segment

    def at(self, records):
        """The segment running when these records began."""
        first = next((r["timestamp"] for r in records if r.get("timestamp")), "")
        begun = [s for s in self.segments if s.start and s.start <= first]
        return begun[-1] if begun else self.segments[-1]

    def message(self, segment, record):
        """Count the usage of a message once, though it is written once per content block."""
        message = record.get("message") or {}
        usage = message.get("usage")
        model = message.get("model")
        if not usage or not model or model.startswith("<"):
            return False
        key = message.get("id") or record.get("uuid") or len(self.messages)
        _, _, kinds = self.messages.setdefault(
            key, (segment, _model(model), dict.fromkeys(TOKEN_KINDS, 0))
        )
        written = usage.get("cache_creation") or {}
        found = {
            "input": usage.get("input_tokens", 0),
            "output": usage.get("output_tokens", 0),
            "cache_read": usage.get("cache_read_input_tokens", 0),
            "cache_write_5m": written.get(
                "ephemeral_5m_input_tokens",
                0 if written else usage.get("cache_creation_input_tokens", 0),
            ),
            "cache_write_1h": written.get("ephemeral_1h_input_tokens", 0),
        }
        for kind, count in found.items():
            kinds[kind] = max(kinds[kind], count or 0)
        return True

    def usage_of(self, segment):
        models = {}
        for owner, model, kinds in self.messages.values():
            # a segment with no record of its own is dropped, its usage goes to the first
            if owner.start is None:
                owner = next(s for s in self.segments if s.start is not None)
            if owner is segment:
                total = models.setdefault(model, dict.fromkeys(TOKEN_KINDS, 0))
                for kind in TOKEN_KINDS:
                    total[kind] += kinds[kind]
        return models

    def signals(self, segment, record):
        branch = record.get("gitBranch")
        if branch and branch != "HEAD" and branch not in segment.branches:
            segment.branches.append(branch)
        if record.get("type") != "assistant":
            return
        for block in record["message"].get("content") or []:
            if block.get("type") != "tool_use":
                continue
            given = block.get("input") or {}
            if block.get("name") == "Bash":
                command = str(given.get("command", ""))
                for kind, number in GH_COMMAND.findall(command):
                    (segment.issues if kind == "issue" else segment.prs).add(int(number))
                self.mentions(segment, command)
            elif block.get("name") in ("Edit", "Write", "NotebookEdit", "MultiEdit"):
                path = self.relative(given.get("file_path") or given.get("notebook_path"))
                if path:
                    segment.edited.add(path)

    def mentions(self, segment, text):
        for kind, number in self.link.findall(text):
            (segment.issues if kind == "issues" else segment.prs).add(int(number))

    def relative(self, path):
        """A path inside a checkout of the project, relative to it; None for any other."""
        if not isinstance(path, str):
            return None
        if path.startswith("/"):
            for root in self.roots:
                # a sibling folder such as <root>-12 is a worktree of the same project
                inside = re.match(rf"{re.escape(root)}(?:-[^/]+)?/(.+)", path)
                if inside:
                    path = inside.group(1)
                    break
            else:
                return None
        if ".." in path.split("/"):
            return None
        return re.sub(r"^(?:\./|\.claude/worktrees/[^/]+/)+", "", path)


def _text(blocks):
    return " ".join(b.get("text", "") for b in blocks if b.get("type") == "text")


def _from_maintainer(record):
    origin = record.get("origin") or {}
    return origin.get("kind") == "human" or (
        not origin and record.get("promptSource") in ("typed", "queued", "suggestion_accepted")
    )
