"""A stand-in for gh and the runner, for the factory's scripts run from the command line."""

import json
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).parents[2] / "scripts"
REPO = "owner/repo"
ROOT_PATH = f"repos/{REPO}"

FAKE_GH = """#!{python}
import json, sys
from pathlib import Path

home = Path({home!r})
data = json.loads((home / "data.json").read_text())
args = sys.argv[1:]
fields, method, path, jq = {{}}, "GET", None, False
rest = iter(args[1:])
if args[0] == "api":
    for arg in rest:
        if arg in ("-X", "--method"):
            method = next(rest)
        elif arg in ("-f", "-F"):
            name, value = next(rest).split("=", 1)
            if arg == "-F" and value.startswith("@"):
                value = Path(value[1:]).read_text()
            fields[name] = value
            method = "POST" if method == "GET" else method
        elif arg == "--jq":
            next(rest)
            jq = True
        elif not arg.startswith("-"):
            path = arg
    call = [method, path, fields]
else:
    call = args
with (home / "calls.jsonl").open("a") as calls:
    calls.write(json.dumps(call) + "\\n")
if args[0] != "api":
    if data.get(" ".join(args[:2])) == "error":
        sys.exit("gh: Server Error (HTTP 502)")
    sys.exit()
key = path if method == "GET" else f"{{method}} {{path}}"
if key not in data:
    if method == "GET":
        sys.exit("gh: Not Found (HTTP 404)")
    print("{{}}")
elif data[key] == "error":
    sys.exit("gh: Server Error (HTTP 502)")
elif jq:
    for item in data[key]:
        print(json.dumps(item))
else:
    print(json.dumps(data[key]))
"""


class Runner:
    """Runs one factory script with a stand-in gh that serves ``data``."""

    def __init__(self, home):
        self.home = home
        self.data = {}
        tools = home / "bin"
        tools.mkdir()
        gh = tools / "gh"
        gh.write_text(FAKE_GH.format(python=sys.executable, home=str(home)))
        gh.chmod(0o755)
        self.output = home / "output"
        self.env = {
            "PATH": f"{tools}:/usr/bin:/bin",
            "HOME": str(home),
            "GITHUB_OUTPUT": str(self.output),
        }

    def __call__(self, script, *args, cwd=None, env=None, check=True):
        (self.home / "data.json").write_text(json.dumps(self.data))
        self.output.write_text("")
        (self.home / "calls.jsonl").write_text("")
        done = subprocess.run(
            [sys.executable, str(SCRIPTS / f"{script}.py"), *map(str, args)],
            cwd=cwd or self.home,
            env=self.env | (env or {}),
            capture_output=True,
            text=True,
        )
        if check:
            assert done.returncode == 0, done.stderr
        return done

    def calls(self):
        return [json.loads(line) for line in (self.home / "calls.jsonl").read_text().splitlines()]

    def writes(self):
        """Every call that changes something: api writes and other gh commands."""
        return [call for call in self.calls() if call[0] != "GET"]

    def comments(self, number):
        path = f"{ROOT_PATH}/issues/{number}/comments"
        return [call[2]["body"] for call in self.writes() if call[:2] == ["POST", path]]

    def outputs(self):
        return dict(line.split("=", 1) for line in self.output.read_text().splitlines())


def issue(number, labels=(), author="owner", state="open", title="A title", body=""):
    return {
        "number": number,
        "title": title,
        "body": body,
        "state": state,
        "user": {"login": author},
        "labels": [{"name": name} for name in labels],
        "repository_url": f"https://api.github.com/{ROOT_PATH}",
    }


def git(*args, cwd):
    identity = ["-c", "user.name=t", "-c", "user.email=t@invalid"]
    done = subprocess.run(
        ["git", *identity, *args], cwd=cwd, check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


def commit(repo, files, message="change"):
    for name, content in files.items():
        file = repo / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content)
    git("add", "--all", cwd=repo)
    git("commit", "-q", "--allow-empty", "-m", message, cwd=repo)
    return git("rev-parse", "HEAD", cwd=repo)
