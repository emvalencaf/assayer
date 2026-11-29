"""The environment stage of the PyPI wizard: who approves and what may deploy."""

import json
import re
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).parents[2] / "scripts" / "setup-pypi-publishing.sh"
API = "repos/owner/repo/environments/pypi"

FAKE_GH = """#!{python}
import json, sys
from pathlib import Path

home = Path({home!r})
args = sys.argv[1:]
method = args[args.index("-X") + 1] if "-X" in args else "GET"
(path,) = [a for a in args if a.startswith(("repos/", "users/"))]
fields = [args[i + 1] for i, a in enumerate(args) if a == "-f"]
body = json.load(sys.stdin) if "--input" in args else None
with (home / "calls.jsonl").open("a") as calls:
    calls.write(json.dumps([method, path, body or fields]) + "\\n")
if path.startswith("users/"):
    print(7)
elif method == "GET":
    for line in json.loads((home / "policies.json").read_text()):
        print(line)
"""


def configure(home, *policies):
    """Run configure_environment against a stand-in gh; return the calls that write."""
    # the heredoc has a closing brace of its own, so the function ends before run_wizard
    pattern = r"^configure_environment\(\) \{\n.*?^\}\n(?=\nrun_wizard)"
    function = re.search(pattern, SCRIPT.read_text(), re.MULTILINE | re.DOTALL)[0]
    gh = home / "gh"
    gh.write_text(FAKE_GH.format(python=sys.executable, home=str(home)))
    gh.chmod(0o755)
    (home / "policies.json").write_text(json.dumps(policies))
    (home / "calls.jsonl").write_text("")
    head = "set -euo pipefail\nREPO_SLUG=owner/repo REPO_OWNER=owner ENVIRONMENT=pypi\n"
    subprocess.run(
        ["bash", "-c", head + function + "configure_environment"],
        env={"PATH": f"{home}:/usr/bin:/bin"},
        check=True,
    )
    calls = [json.loads(line) for line in (home / "calls.jsonl").read_text().splitlines()]
    return [call for call in calls if call[0] != "GET"]


def added(kind, name):
    return ["POST", f"{API}/deployment-branch-policies", [f"type={kind}", f"name={name}"]]


def test_the_owner_approves_and_only_master_and_version_tags_deploy(tmp_path):
    environment, *rules = configure(tmp_path)

    assert environment[:2] == ["PUT", API]
    assert environment[2]["reviewers"] == [{"type": "User", "id": 7}]
    assert environment[2]["prevent_self_review"] is False
    assert environment[2]["deployment_branch_policy"]["custom_branch_policies"] is True
    assert rules == [added("branch", "master"), added("tag", "v*")]


def test_rules_already_there_are_not_added_again(tmp_path):
    _, *rules = configure(tmp_path, "1 branch master", "2 tag v*")

    assert rules == []


def test_any_other_rule_is_removed(tmp_path):
    _, *rules = configure(tmp_path, "1 branch master", "2 branch development", "3 tag *")

    assert rules == [
        ["DELETE", f"{API}/deployment-branch-policies/2", []],
        ["DELETE", f"{API}/deployment-branch-policies/3", []],
        added("tag", "v*"),
    ]
