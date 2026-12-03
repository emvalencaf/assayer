# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Build the factory tour: index.html and one standalone file per diagram in diagrams/.

Run from the repository root: uv run docs/factory-tour/build.py
The playback script is copied from the diagram-design motion template, verbatim.
thesis.png, used by the README, is a screenshot of the thesis diagram with reduced motion.
"""

# ruff: noqa: E501, RUF001  # inline HTML and CSS, and typographic quotes in page text
import json
import math
import re
from html import escape
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parent.parent
ICONS = json.loads((HERE / "icons.json").read_text(encoding="utf-8"))
TEMPLATE = ROOT / ".agents/skills/diagram-design/assets/template-motion.html"
REPO = "https://github.com/emvalencaf/assayer"
LOOP_X, LOOP_Y = 520, 340
REFERENCE = "4e9f723"
DATE = "2026-11-29"

BG, PANEL, HI = "#1a1b26", "#1f2335", "#292e42"
FG, MUTED, SOFT, RULE = "#c0caf5", "#a9b1d6", "#828bb8", "#414868"
SANS = "Geist, system-ui, sans-serif"
MONO = "'JetBrains Mono', ui-monospace, monospace"
ROLES = {
    "human": ("#ff9e64", "HUMAN", "user", "Human-directed"),
    "agent": ("#bb9af7", "AI AGENT", "robot", "AI-executed"),
    "evidence": ("#9ece6a", "EVIDENCE", "checks", "Evidence-verified: deterministic checks"),
    "record": (SOFT, "ARTIFACT", "file-description", "Artifact: a record"),
}


def icon(name, x, y, color):
    paths = "".join(f'<path d="{d}"/>' for d in ICONS[name])
    return (
        f'<g aria-hidden="true" transform="translate({x},{y})" fill="none" stroke="{color}" '
        f'stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">{paths}</g>'
    )


def text(x, y, value, color=FG, size=12, font=MONO, weight=400, anchor="start", extra=""):
    return (
        f'<text x="{x}" y="{y}" fill="{color}" font-family="{font}" font-size="{size}" '
        f'font-weight="{weight}" text-anchor="{anchor}"{extra}>{escape(value)}</text>'
    )


def item(step, label, body):
    return f'<g data-motion-item data-step="{step}" aria-label="Step {step}: {escape(label)}">{body}</g>'


def node(x, y, name, sub, role, ic, step, w=160, h=72):
    color, role_label = ROLES[role][:2]
    body = (
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{PANEL}" '
        f'stroke="{color}" stroke-width="1.5"/>'
        + icon(ic, x + 8, y + 12, color)
        + text(x + 40, y + 29, name, FG, 13, SANS, 600)
        + text(x + 12, y + 49, sub, MUTED, 10)
        + text(x + 12, y + 64, role_label, color, 9, weight=600, extra=' letter-spacing="1.5"')
    )
    return item(step, f"{name}, {role_label.lower()}", body)


def arrow(slug, d, label="", at=None, dashed=False):
    dash = ' stroke-dasharray="5,4"' if dashed else ""
    out = (
        f'<path d="{d}" fill="none" stroke="{MUTED}" stroke-width="1.2"{dash} '
        f'marker-end="url(#{slug}-arrow)"/>'
    )
    if label:
        x, y = at
        width = len(label) * 6 + 8
        out += f'<rect x="{x - width / 2}" y="{y - 10}" width="{width}" height="14" fill="{BG}"/>'
        out += text(x, y, label, MUTED, 10, anchor="middle")
    return out


def legend(width, y, body):
    used = [r for r, (_, label, *_) in ROLES.items() if f">{label}</text>" in body]
    sizes = [32 + len(ROLES[r][3]) * 7.4 for r in used]
    out = f'<line x1="24" y1="{y}" x2="{width - 24}" y2="{y}" stroke="{RULE}"/>'
    x = (width - sum(sizes) - 36 * (len(used) - 1)) / 2
    for role, size in zip(used, sizes, strict=True):
        color, _, ic, name = ROLES[role]
        out += icon(ic, round(x), y + 16, color)
        out += text(round(x) + 32, y + 33, name, color, 12, weight=600)
        x += size + 36
    return out


def svg(slug, title, desc, height, body):
    return f"""<svg class="diagram" viewBox="0 0 1040 {height + 64}" xmlns="http://www.w3.org/2000/svg" role="img" aria-labelledby="{slug}-title {slug}-desc">
<title id="{slug}-title">{escape(title)}</title>
<desc id="{slug}-desc">{escape(desc)}</desc>
<defs><marker id="{slug}-arrow" markerWidth="8" markerHeight="6" refX="7" refY="3" orient="auto"><polygon points="0 0, 8 3, 0 6" fill="{MUTED}"/></marker></defs>
<rect width="1040" height="{height + 64}" fill="{BG}"/>
{body}
{legend(1040, height, body)}
</svg>"""


def thesis():
    slug = "00-thesis"
    cx, cy = LOOP_X, LOOP_Y
    r, w, h, hub_w, hub_h = 240, 184, 72, 200, 104
    stations = [
        ("Specify", "spec issue", "human", "file-description"),
        ("Authorize", "ai-sdlc:implement", "human", "tag"),
        ("Implement", "draft pull request", "agent", "robot"),
        ("Check", "CI on the branch", "evidence", "checks"),
        ("Review", "advisory comments", "agent", "eye-code"),
        ("Merge", "maintainer decides", "human", "git-merge"),
    ]

    def center(k):
        t = math.radians(-90 + 60 * k)
        return cx + r * math.cos(t), cy + r * math.sin(t), (math.cos(t), math.sin(t))

    def rect(k):
        x, y, _ = center(k)
        return 4 * round((x - w / 2) / 4), 4 * round((y - h / 2) / 4)

    def angle(p):
        return math.atan2(p[1] - cy, p[0] - cx)

    def crossings(k):
        x, y = rect(k)
        found = []
        for edge in (x, x + w):
            d = r * r - (edge - cx) ** 2
            if d >= 0:
                found += [(edge, cy + s * math.sqrt(d)) for s in (1, -1)]
        for edge in (y, y + h):
            d = r * r - (edge - cy) ** 2
            if d >= 0:
                found += [(cx + s * math.sqrt(d), edge) for s in (1, -1)]
        found = [p for p in found if x - 0.01 <= p[0] <= x + w + 0.01]
        found = [p for p in found if y - 0.01 <= p[1] <= y + h + 0.01]
        t = math.radians(-90 + 60 * k)

        def offset(p):
            return (angle(p) - t + math.pi) % (2 * math.pi) - math.pi

        return min(found, key=offset), max(found, key=offset)

    def reach(v, half_w, half_h):
        return min(
            half_w / abs(v[0]) if abs(v[0]) > 1e-9 else 1e9,
            half_h / abs(v[1]) if abs(v[1]) > 1e-9 else 1e9,
        )

    ring, spokes, nodes = "", "", ""
    for k, (name, sub, role, ic) in enumerate(stations):
        start = crossings(k)[1]
        end_angle = angle(crossings((k + 1) % 6)[0]) - 1.2 / r
        end = (cx + r * math.cos(end_angle), cy + r * math.sin(end_angle))
        ring += arrow(
            slug,
            f"M{start[0]:.3f} {start[1]:.3f} A{r} {r} 0 0 1 {end[0]:.3f} {end[1]:.3f}",
        )
        px, py, u = center(k)
        out, hub = reach(u, w / 2, h / 2), reach(u, hub_w / 2, hub_h / 2) + 6
        spokes += (
            f'<line class="spoke" x1="{px - out * u[0]:.1f}" y1="{py - out * u[1]:.1f}" '
            f'x2="{cx + hub * u[0]:.1f}" y2="{cy + hub * u[1]:.1f}" stroke="{SOFT}" '
            f'stroke-dasharray="5,4" marker-end="url(#{slug}-arrow)"/>'
        )
        color, role_label = ROLES[role][:2]
        x, y = rect(k)
        nodes += item(
            k + 1,
            f"{name}, {role_label.lower()}",
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{PANEL}" '
            f'stroke="{color}" stroke-width="1.5"/>'
            + icon(ic, x + 12, y + 24, color)
            + text(x + 48, y + 24, name, FG, 16, SANS, 600)
            + text(x + 48, y + 43, sub, MUTED, 11)
            + text(
                x + 48, y + 61, role_label, color, 10, weight=600, extra=' letter-spacing="1.5"'
            ),
        )
    grey = ROLES["record"][0]
    token = (
        '<g class="token" data-motion-item data-step="1" data-motion-decorative aria-hidden="true" '
        f'focusable="false"><circle cx="{cx}" cy="{cy - r}" r="7" fill="{FG}"/></g>'
    )
    hub = (
        f'<rect x="{cx - hub_w // 2}" y="{cy - hub_h // 2}" width="{hub_w}" height="{hub_h}" '
        f'rx="8" fill="{HI}" stroke="{grey}" stroke-width="1.5"/>'
        + icon("database", cx - 12, cy - 44, grey)
        + text(cx, cy + 8, "Repository record", FG, 16, SANS, 600, "middle")
        + text(cx, cy + 27, "issues · PRs · checks", MUTED, 11, anchor="middle")
        + text(cx, cy + 44, "ARTIFACT", grey, 10, weight=600, anchor="middle")
    )
    return svg(
        slug,
        "Who does what in the factory?",
        "A loop in which a human specifies and authorizes, an agent implements, CI checks, an "
        "agent reviews and a human merges, each step writing to the repository record.",
        640,
        ring + spokes + token + nodes + hub,
    )


def lifecycle():
    s = "01-lifecycle"
    body = ""
    for i, phase in enumerate(["DISCOVER", "IMPLEMENT", "VERIFY", "RELEASE"]):
        body += text(242 + 228 * i, 24, phase, FG, 12, weight=600, anchor="middle")
    for i, role in enumerate(["human", "agent", "evidence"]):
        y = 40 + 128 * i
        color = ROLES[role][0]
        body += f'<line x1="24" y1="{y}" x2="1016" y2="{y}" stroke="{RULE}"/>'
        body += text(24, y + 20, ROLES[role][1], color, 10, weight=600)
    body += arrow(s, "M322 104 H390")
    body += arrow(s, "M470 140 V196")
    body += arrow(s, "M470 268 V360 H618")
    body += arrow(s, "M698 324 V268")
    body += arrow(s, "M698 196 V140")
    body += arrow(s, "M778 104 H800 V232 H846", dashed=True)
    body += arrow(s, "M926 196 V140", dashed=True)
    body += arrow(s, "M1006 104 H1024 V360 H1006")
    body += arrow(s, "M926 396 V440 H138 V104 H162", "MANUAL RETRO", (532, 431), True)
    body += node(162, 68, "Shape spec", "grill or triage", "human", "messages", 1)
    body += node(390, 68, "Apply label", "ai-sdlc:implement", "human", "tag", 2)
    body += node(390, 196, "Build tickets", "factory branch", "agent", "robot", 3)
    body += node(618, 324, "Run CI", "on the pull request", "evidence", "checks", 4)
    body += node(618, 196, "Review diff", "advisory comments", "agent", "eye-code", 5)
    body += node(618, 68, "Merge", "maintainer decides", "human", "git-merge", 6)
    body += node(846, 196, "Update docs", "on a release PR", "agent", "book", 7)
    body += node(846, 68, "Approve upload", "pypi environment", "human", "user", 7)
    body += node(846, 324, "Tag + release", "after PyPI accepts", "evidence", "package", 8)
    return svg(
        s,
        "How does an idea reach a release?",
        "Three lanes, human, agent and evidence, across discover, implement, verify and release, "
        "with a manual retrospective feeding the next discovery.",
        464,
        body,
    )


def conversation():
    s = "02b-conversation"
    turns = [
        ("human", "/triage #92", "Let’s grill it."),
        (
            "agent",
            "Should the agent fix every review finding, except those you refuse?",
            "Recommended: yes. The label means “act on the review”.",
        ),
        ("human", "Yes. And if I ask for more, or give an instruction,", "it does that too."),
        (
            "agent",
            "After fixing: back to draft, then ready, so a new review starts?",
            "Recommended: yes.",
        ),
        (
            "human",
            "No, that would never end. Finished is finished.",
            "If I want another review, I ask for it.",
        ),
        (
            "agent",
            "Understood. A fix run keeps the pull request’s state",
            "and only pushes.",
        ),
        ("human", "Confirmed.", ""),
        ("record", "Issue #92: the agreed behaviour,", "written down as an agent brief."),
    ]
    body = ""
    for i, (role, first, second) in enumerate(turns):
        color, role_label, ic = ROLES[role][:3]
        x = {"human": 40, "agent": 400, "record": 220}[role]
        y = 16 + 92 * i
        bubble = (
            f'<rect x="{x}" y="{y}" width="600" height="76" rx="10" fill="{PANEL}" '
            f'stroke="{color}" stroke-width="1.5"/>'
            + icon(ic, x + 16, y + 14, color)
            + text(x + 52, y + 26, role_label, color, 10, weight=600, extra=' letter-spacing="1.5"')
            + text(x + 52, y + 46, first, FG, 13, SANS)
            + text(x + 52, y + 64, second, MUTED, 13, SANS)
        )
        body += item(i + 1, f"{role_label.lower()}: {first} {second}", bubble)
    return svg(
        s,
        "How is a decision made before any code?",
        "A condensed interview in which the agent asks with a recommendation and the human "
        "decides, once rejecting the recommendation, ending in an issue.",
        760,
        body,
    )


def discovery():
    s = "02a-discovery"
    body = arrow(s, "M188 60 H300", "ONE SESSION", (244, 51))
    body += arrow(s, "M106 96 V220 H300", "TOO BIG", (230, 211))
    body += arrow(s, "M188 380 H300")
    body += arrow(s, "M382 344 V256", "TOO BIG", (420, 304))
    body += arrow(s, "M464 60 H576", "NEW TERMS", (520, 51))
    body += arrow(s, "M464 80 H520 V204 H576")
    body += arrow(s, "M464 236 H576", "MAP IS CLEAR", (520, 254))
    body += arrow(s, "M740 220 H800 V60 H852")
    body += arrow(s, "M464 380 H934 V96", "AGENT BRIEF", (700, 371))
    rows = [
        (24, 24, "New idea", "not in the backlog", "human", "bulb", 1),
        (24, 344, "Backlog issue", "not ready yet", "human", "logs", 1),
        (300, 344, "Triage", "/triage, may grill", "human", "inbox", 2),
        (300, 184, "Wayfinder", "/wayfinder: a map", "human", "map", 3),
        (300, 24, "Grill with docs", "/grill-with-docs", "human", "messages", 4),
        (576, 24, "Glossary + ADRs", "shared language", "record", "book", 5),
        (576, 184, "Spec + tickets", "/to-spec /to-tickets", "agent", "ticket", 6),
        (852, 24, "Authorize", "ai-sdlc:implement", "human", "tag", 7),
    ]
    for x, y, name, sub, role, ic, step in rows:
        body += node(x, y, name, sub, role, ic, step, w=164)
    return svg(
        s,
        "Where does a piece of work start?",
        "A new idea goes to a grilling session, or to a wayfinder map when it is too big; a "
        "backlog issue goes to triage; work handed to the factory takes the maintainer's label.",
        440,
        body,
    )


def sequence():
    s = "03-implement"
    lanes = [
        (130, "Maintainer", "decides", "human", "user"),
        (390, "Workflow", "admits, publishes", "evidence", "settings-automation"),
        (650, "Agent", "read-only token", "agent", "robot"),
        (910, "Repository", "branch, PR, checks", "record", "database"),
    ]
    body = "".join(
        f'<line x1="{x}" y1="88" x2="{x}" y2="500" stroke="{RULE}" stroke-dasharray="3,4"/>'
        for x, *_ in lanes
    )
    for x, name, sub, role, ic in lanes:
        color, role_label = ROLES[role][:2]
        body += (
            f'<rect x="{x - 90}" y="16" width="180" height="72" rx="8" fill="{PANEL}" '
            f'stroke="{color}" stroke-width="1.5"/>'
            + icon(ic, x - 82, 28, color)
            + text(x - 50, 45, name, FG, 13, SANS, 600)
            + text(x - 78, 65, sub, MUTED, 10)
            + text(x - 78, 80, role_label, color, 9, weight=600)
        )
    messages = [
        (130, 390, "APPLY LABEL", 260),
        (390, 650, "START RUN", 520),
        (650, 390, "COMMITS", 520),
        (390, 910, "DRAFT PR", 520),
        (910, 390, "CI GREEN", 780),
        (390, 910, "MARK READY", 520),
        (390, 130, "REPORT", 260),
    ]
    for i, (a, b, label, mid) in enumerate(messages):
        y = 136 + 56 * i
        body += item(i + 1, label.lower(), arrow(s, f"M{a} {y} H{b}", label, (mid, y - 9)))
    return svg(
        s,
        "What happens after the label?",
        "The maintainer applies the label, a workflow starts the agent with a read-only token, "
        "publishes its commits as a draft pull request, waits for CI, marks it ready and reports.",
        520,
        body,
    )


def states():
    s = "04-verify"
    body = arrow(s, "M188 60 H300")
    body += arrow(s, "M464 60 H576", "GREEN", (520, 51))
    body += arrow(s, "M740 60 H852", "AGENT REVIEW", (796, 51))
    body += arrow(s, "M934 96 V200")
    body += arrow(s, "M852 220 H740", "FIX LABEL", (796, 211))
    body += arrow(s, "M740 252 H852", "PUSH + REPORT", (796, 270))
    body += arrow(s, "M880 272 V336 H106 V96", "BACK TO DRAFT", (340, 327))
    body += arrow(s, "M960 272 V376", "SATISFIED", (998, 328))
    rows = [
        (24, 24, "Draft", "not up for review", "record", "git-pull-request-draft", 1),
        (300, 24, "CI checks", "required to merge", "evidence", "checks", 2),
        (576, 24, "Ready", "up for review", "record", "git-pull-request", 3),
        (852, 24, "Reviewed", "agents comment", "agent", "eye-code", 4),
        (852, 200, "Human decides", "reads, comments", "human", "user", 5),
        (576, 200, "Fix run", "does what is asked", "agent", "tool", 6),
        (852, 376, "Merged", "maintainer merges", "human", "git-merge", 7),
    ]
    for x, y, name, sub, role, ic, step in rows:
        body += node(x, y, name, sub, role, ic, step, w=164)
    return svg(
        s,
        "Who decides when the work is done?",
        "A pull request passes CI, is marked ready and reviewed by agents; the human then may "
        "start a fix run or send it back to draft, as often as needed, before merging.",
        472,
        body,
    )


def release():
    s = "05-release"
    body = arrow(s, "M240 60 H420") + arrow(s, "M620 60 H800")
    body += arrow(s, "M900 96 V176") + arrow(s, "M800 212 H620") + arrow(s, "M420 212 H240")
    body += arrow(s, "M140 248 V328") + arrow(s, "M240 364 H420", "APPROVED", (330, 355))
    body += arrow(s, "M620 364 H800")
    rows = [
        (40, 24, "Release PR", "chore/release-X.Y.Z", "human", "git-branch", 1),
        (420, 24, "Update docs", "may commit nothing", "agent", "book", 2),
        (800, 24, "Read + merge", "into development", "human", "git-merge", 3),
        (800, 176, "Release check", "PR into master", "evidence", "checks", 4),
        (420, 176, "Merge", "into master", "human", "git-merge", 5),
        (40, 176, "Test + build", "installs the wheel", "evidence", "package", 6),
        (40, 328, "Approve", "pypi environment", "human", "user", 7),
        (420, 328, "Publish", "trusted publishing", "evidence", "rocket", 8),
        (800, 328, "Tag + release", "GitHub Release", "evidence", "tag", 8),
    ]
    for x, y, name, sub, role, ic, step in rows:
        body += node(x, y, name, sub, role, ic, step, w=200)
    return svg(
        s,
        "Who can ship?",
        "A release preparation gets documentation from an agent, is checked and merged to master, "
        "tested and built, and is published to PyPI only after the maintainer approves.",
        432,
        body,
    )


def trust():
    s = "06-trust"
    body = ""
    for x, label in ((284, "RUNNER 1"), (560, "RUNNER 2")):
        body += (
            f'<rect x="{x}" y="88" width="192" height="120" rx="10" fill="none" stroke="{RULE}" '
            'stroke-dasharray="6,4"/>' + text(x + 12, 108, label, SOFT, 10)
        )
    body += arrow(s, "M184 156 H300", "LABEL", (242, 147))
    body += arrow(s, "M460 156 H576", "ARTIFACT", (518, 147))
    body += arrow(s, "M736 156 H852", "PUSH AND PR", (794, 147))
    body += arrow(s, "M380 192 V296", "TRANSCRIPT", (418, 250))
    body += arrow(s, "M460 332 H576", "ON FINDING", (518, 323))
    body += arrow(s, "M932 120 V40 H104 V120", "FOR REVIEW", (518, 31))
    body += node(24, 120, "Maintainer", "starts and merges", "human", "user", 1)
    body += node(300, 120, "Agent job", "read-only token", "agent", "robot", 2)
    body += node(576, 120, "Publish job", "checks again", "evidence", "shield-lock", 3)
    body += node(852, 120, "Repository", "public history", "record", "database", 4)
    body += node(300, 296, "Transcripts", "private repository", "record", "logs", 5)
    body += node(576, 296, "Secret alert", "to the maintainer", "evidence", "bell", 6)
    return svg(
        s,
        "Why can the output be trusted?",
        "The agent job and the publishing job run on separate runners, the publishing job checks "
        "again, and transcripts are kept in a private repository that raises secret alerts.",
        400,
        body,
    )


def link(path, label):
    return f'<a href="{REPO}/{path}">{label}</a>'


CHAPTERS = [
    {
        "slug": "00-thesis",
        "eyebrow": "00 · Thesis",
        "title": "Who does what in the factory?",
        "lede": "A human directs the work, agents execute it, and code verifies it. "
        "Every pass leaves a record in the repository.",
        "figure": thesis,
        "steps": 6,
        "mode": "loop",
        "details": "The label <code>ai-sdlc:implement</code> is applied by the maintainer. The "
        "pull request is marked ready only when the agent finished, no ticket is left and CI is "
        "green; that starts the agent reviews. Evidence means what code decides: the same input "
        "gives the same result. An agent review is a model's opinion: it informs the maintainer "
        "and is not a required check.",
        "example": "",
    },
    {
        "slug": "01-lifecycle",
        "eyebrow": "01 · Lifecycle",
        "title": "How does an idea reach a release?",
        "lede": "Four phases. The human opens and closes the important ones; agents do the work "
        "in between.",
        "figure": lifecycle,
        "steps": 8,
        "details": "Manual work is the default: the factory runs only on the maintainer's actions. "
        "Dashed arrows are steps taken later by the maintainer: a release starts with a release "
        "preparation pull request, which gets the documentation task, and goes through a merge "
        "into master, tests and a build before the approval. The retrospective is a manual "
        "session. Assayer is a library, so the cycle ends at the release.",
        "example": f"Follow one real spec: {link('issues/52', '#52')} → "
        f"{link('pull/103', 'pull request #103')} → {link('releases/tag/v0.2.0', 'v0.2.0')}.",
    },
    {
        "slug": "02a-discovery",
        "eyebrow": "02 · Discover",
        "title": "Where does a piece of work start?",
        "lede": "Discovery is engineering work: the developer makes the technical decisions and, "
        "assisted by AI, finds the project's ubiquitous language, so that everyone means the "
        "same thing when it is built.",
        "figure": discovery,
        "steps": 7,
        "details": "Proactive work, a feature not yet in the backlog, starts with "
        "<code>/grill-with-docs</code>, or with <code>/wayfinder</code> when the way there is not "
        "visible: its map holds grilling, research, prototype and manual tickets, and is done when "
        "nothing is left to decide. An issue already in the backlog goes through "
        "<code>/triage</code>, which may grill it or write the agent brief; the maintainer may "
        "decide it needs a map instead. Manual work is the default. The factory takes only an "
        "issue labelled <code>ready-for-agent</code> to which the maintainer adds "
        "<code>ai-sdlc:implement</code>, and refuses a sub-issue or an issue labelled "
        "<code>local-only</code>. Spec and tickets are not always needed. These skills come from <code>mattpocock/skills</code>.",
        "example": f"{link('issues/52', '#52')} came in through triage and was split into "
        f"{link('issues/99', '#99')} and {link('issues/100', '#100')}.",
    },
    {
        "slug": "02b-conversation",
        "eyebrow": "02 · Discover",
        "title": "How is a decision made before any code?",
        "lede": "The agent interviews. Each question carries a recommendation; the human accepts "
        "it, changes it or refuses it.",
        "figure": conversation,
        "steps": 8,
        "details": "Translated and condensed from a local session about the fix review task. The "
        "full interview had more rounds. The session itself is not public; the resulting issue is.",
        "example": f"Result: {link('issues/92', 'issue #92')}.",
    },
    {
        "slug": "03-implement",
        "eyebrow": "03 · Implement",
        "title": "What happens after the label?",
        "lede": "The agent writes code. A separate job publishes it.",
        "figure": sequence,
        "steps": 7,
        "details": "A spec with sub-issues runs <code>factory-implement-spec</code>, one without "
        "runs <code>factory-implement</code>. The branch is "
        "<code>feat/factory-spec-&lt;number&gt;</code>. The pull request stays a draft until the "
        "spec is done and CI is green, and the report goes on the spec.",
        "example": f"For #52, the first run left {link('issues/100', '#100')} out because it was "
        f"not marked ready; the second completed {link('pull/103', '#103')}.",
    },
    {
        "slug": "04-verify",
        "eyebrow": "04 · Verify",
        "title": "Who decides when the work is done?",
        "lede": "CI is required and agent reviews advise. The human steers the loop, as many "
        "rounds as it takes, and ends it by merging.",
        "figure": states,
        "steps": 7,
        "details": "The factory marks the pull request ready when the agent finished, no ticket is left "
        "and CI is green; with a red CI it stays a draft and cannot be merged. After sending it "
        "back to draft, the maintainer marks it ready again. The maintainer comments to ask for "
        "changes or to refuse a finding, then applies <code>ai-sdlc:fix-review</code>, or fixes "
        "by hand or in a local session. A fix run starts CI but no review.",
        "example": f"On {link('pull/103', '#103')} the findings were fixed in a local session, not by a fix run.",
    },
    {
        "slug": "05-release",
        "eyebrow": "05 · Release",
        "title": "Who can ship?",
        "lede": "A merge into master releases only a version that has no tag yet, and the "
        "maintainer's approval publishes it.",
        "figure": release,
        "steps": 8,
        "details": "The documentation agent has no shell and writes only <code>.wiki/</code> and "
        "<code>README.md</code>. Publishing uses PyPI trusted publishing, so no token is stored. "
        "The tag is created after PyPI accepts the upload. A rejected approval publishes nothing.",
        "example": f"Example: {link('pull/115', 'release preparation #115')} and "
        f"{link('releases/tag/v0.2.0', 'v0.2.0')}.",
    },
    {
        "slug": "06-trust",
        "eyebrow": "06 · Trust and evidence",
        "title": "Why can the output be trusted?",
        "lede": "The agent never shares a job with the maintainer's token.",
        "figure": trust,
        "steps": 6,
        "details": "Both jobs look for credential formats before anything is published. Review and "
        "documentation agents have no shell. Every agent run saves its transcript to a private "
        "repository.",
        "example": f"Design: {link('blob/development/docs/software-factory.md', 'software factory')}"
        f" and {link('tree/development/docs/adr', 'decision records')}.",
    },
]

CREDITS = f"""<section id="credits">
<p class="eyebrow">Credits</p>
<h2>Built here, and built with</h2>
<h3>Built here</h3>
<ul>
<li>The factory's GitHub Actions workflows and prompts</li>
<li>The separation of jobs and tokens, the secret detector and the transcript archive</li>
<li>The <code>factory-implement</code>, <code>factory-implement-spec</code> and <code>prompt-review</code> skills</li>
<li>The scripts behind admission, publishing and release, with their tests</li>
</ul>
<p>Source: <a href="{REPO}">emvalencaf/assayer</a></p>
<h3>Built with</h3>
<ul>
<li><a href="https://github.com/mattpocock/skills">mattpocock/skills</a> by Matt Pocock (MIT): discovery, review and delivery skills</li>
<li><a href="https://github.com/scaccogatto/okf-skills">okf-skills</a> by scaccogatto (MIT): the project wiki</li>
<li><a href="https://github.com/cathrynlavery/diagram-design">diagram-design</a> by Cathryn Lavery (MIT): these diagrams</li>
<li><a href="https://github.com/tabler/tabler-icons">Tabler Icons</a> by Paweł Kuna (MIT)</li>
<li><a href="https://github.com/enkia/tokyo-night-vscode-theme">Tokyo Night</a> by enkia (MIT): the palette</li>
<li><a href="https://github.com/vercel/geist-font">Geist</a> by Vercel and <a href="https://github.com/JetBrains/JetBrainsMono">JetBrains Mono</a> by JetBrains (OFL-1.1)</li>
<li><a href="https://www.anthropic.com/claude-code">Claude Code</a> by Anthropic: the agent</li>
</ul>
</section>"""

STYLE = f"""
*, *::before, *::after {{ box-sizing: border-box; }}
body {{ margin: 0; padding: 48px 24px; background: {BG}; color: {FG}; font-family: {SANS}; }}
.wrap {{ max-width: 1040px; margin: 0 auto; }}
section {{ min-width: 0; margin: 0 0 96px; }}
a {{ color: #7aa2f7; }}
header {{ margin: 0 0 72px; }}
header h1 {{ margin: 0 0 12px; font: 600 32px/1.25 {MONO}; }}
.eyebrow {{ margin: 0 0 8px; color: {SOFT}; font: 500 12px/1.4 {MONO}; letter-spacing: .18em; text-transform: uppercase; }}
h2 {{ margin: 0 0 8px; font: 600 24px/1.3 {MONO}; }}
h3 {{ font: 600 15px/1.4 {MONO}; }}
p, li {{ color: {MUTED}; line-height: 1.7; }}
.diagram-container {{ overflow-x: auto; }}
svg.diagram {{ display: block; width: 100%; min-width: 1040px; }}
.motion-ready [data-motion-item] {{ opacity: .12; transition: opacity 480ms cubic-bezier(.2,.8,.2,1); }}
.motion-ready [data-motion-item].is-visible,
.motion-ready[data-frame="end"] [data-motion-item],
.motion-ready[data-frame="start"] [data-motion-item],
.motion-ready[data-frame="static"] [data-motion-item] {{ opacity: 1; }}
.token {{ transform-origin: {LOOP_X}px {LOOP_Y}px; animation: orbit 12s linear infinite; }}
@keyframes orbit {{ to {{ transform: rotate(360deg); }} }}
[data-motion-controls] {{ display: none; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 12px; }}
.motion-ready [data-motion-controls] {{ display: flex; }}
[data-motion-controls][hidden] {{ display: none !important; }}
[data-motion-controls] button {{ min-width: 44px; min-height: 44px; padding: 8px 14px; border: 1px solid {RULE}; border-radius: 6px; background: {PANEL}; color: {FG}; font: 500 12px/1 {MONO}; cursor: pointer; }}
[data-motion-controls] button:disabled {{ opacity: .45; cursor: not-allowed; }}
.keyboard-help, [data-motion-status-visible] {{ color: {SOFT}; font: 500 11px/1.4 {MONO}; }}
[data-motion-status-visible] {{ margin-left: auto; }}
.sr-only {{ position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0,0,0,0); white-space: nowrap; }}
.pause {{ display: inline-flex; align-items: center; gap: 8px; min-height: 44px; color: {MUTED}; font: 500 12px/1 {MONO}; cursor: pointer; }}
section:has(.pause input:checked) .token {{ animation-play-state: paused; }}
details {{ margin-top: 16px; padding: 12px 16px; border: 1px solid {RULE}; border-radius: 8px; color: {MUTED}; font-size: 14px; line-height: 1.7; }}
summary {{ cursor: pointer; color: {FG}; font: 500 13px/1.6 {MONO}; }}
footer {{ color: {SOFT}; font: 500 12px/1.7 {MONO}; }}
:focus-visible {{ outline: 2px solid #7aa2f7; outline-offset: 2px; }}
html[data-motion="static"] [data-motion-controls], html[data-motion="static"] [data-motion-decorative],
html[data-motion="static"] .pause {{ display: none !important; }}
html[data-motion="static"] [data-motion-item] {{ opacity: 1 !important; transition: none !important; }}
@media (prefers-reduced-motion: reduce) {{
  *, *::before, *::after {{ transition-duration: .001ms !important; }}
  [data-motion-item] {{ opacity: 1 !important; }}
  [data-motion-decorative], [data-motion-controls], .pause {{ display: none !important; }}
  .token {{ animation: none; }}
}}
@media print {{
  [data-motion-decorative], [data-motion-controls], .pause {{ display: none !important; }}
  [data-motion-item] {{ opacity: 1 !important; }}
  .diagram-container {{ overflow: visible; }}
  svg.diagram {{ min-width: 0; }}
}}
"""

CONTROLS = """<div data-motion-controls role="group" aria-label="Diagram playback controls">
<button type="button" data-motion-action="prev">Previous</button>
<button type="button" data-motion-action="play" aria-pressed="false">Play</button>
<button type="button" data-motion-action="pause" aria-pressed="true">Pause</button>
<button type="button" data-motion-action="next">Next</button>
<button type="button" data-motion-action="replay">Replay</button>
<span class="keyboard-help">←/→ step · Space play/pause · R replay</span>
<span data-motion-status-visible aria-hidden="true">Step <span data-motion-step-label>{n}</span> of {n}</span>
</div>
<p class="sr-only" data-motion-status role="status" aria-live="polite" aria-atomic="true"></p>
<noscript><p>Playback needs JavaScript. The complete diagram is shown above.</p></noscript>"""


def section(chapter, standalone):
    mode = chapter.get("mode", "step")
    count = chapter["steps"]
    # The controller fails on a root without controls, so the CSS-only loop is
    # marked as a motion root only in its own file, which carries no script.
    attrs = ""
    if mode == "step" or standalone:
        attrs = (
            f' data-motion-root data-motion-mode="{mode}" data-step-count="{count}"'
            f' data-step-current="{count}" data-frame="static"'
        )
    playback = (
        CONTROLS.format(n=count)
        if mode == "step"
        else '<label class="pause"><input type="checkbox"> Pause motion</label>'
    )
    heading = "h1" if standalone else "h2"
    example = f"<p>{chapter['example']}</p>" if chapter["example"] and not standalone else ""
    return f"""<section id="{chapter["slug"]}"{attrs}>
<p class="eyebrow">{chapter["eyebrow"]}</p>
<{heading}>{chapter["title"]}</{heading}>
<p>{chapter["lede"]}</p>
<div class="diagram-container">
{chapter["figure"]()}
</div>
{playback}
<details><summary>Details</summary>{chapter["details"]}</details>
{example}
</section>"""


def page(title, body, scripted):
    script = ""
    if scripted:
        template = TEMPLATE.read_text(encoding="utf-8")
        found = re.search(r"<script data-diagram-controls>.*?</script>", template, re.S)
        if not found:
            raise SystemExit(f"no <script data-diagram-controls> in {TEMPLATE}")
        script = found.group(0)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title}</title>
<!-- Icons: Tabler Icons v3.54.0, MIT License, Copyright (c) 2020-2026 Paweł Kuna -->
<link href="https://fonts.googleapis.com/css2?family=Geist:wght@400;500;600&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">
<style>{STYLE}</style>
</head>
<body>
<main class="wrap">
{body}
</main>
{script}
</body>
</html>
"""


def main(out=HERE):
    diagrams = out / "diagrams"
    diagrams.mkdir(exist_ok=True)
    for chapter in CHAPTERS:
        scripted = chapter.get("mode", "step") == "step"
        html = page(chapter["title"], section(chapter, True), scripted)
        (diagrams / f"{chapter['slug']}.html").write_text(html, encoding="utf-8")
    header = """<header>
<p class="eyebrow">Assayer · Factory tour</p>
<h1>Human-directed, AI-executed, evidence-verified</h1>
<p>A software factory on GitHub Actions: how an idea becomes a release, and who decides what.</p>
</header>"""
    footer = (
        f"<footer>Written on {DATE}, against commit "
        f'<a href="{REPO}/commit/{REFERENCE}">{REFERENCE}</a>.</footer>'
    )
    body = "\n".join([header, *(section(c, False) for c in CHAPTERS), CREDITS, footer])
    (out / "index.html").write_text(page("Assayer factory tour", body, True), encoding="utf-8")


if __name__ == "__main__":
    main()
