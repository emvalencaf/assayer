# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Claude Code PreToolUse hook: deny ``gh pr create`` without ``--draft``.

Reads the hook input on stdin and prints a deny decision on stdout; printing nothing lets
the tool call through. Does nothing in CI, where agent tasks open ready pull requests.
Input it cannot read is reported with exit status 1, which does not block the call.
"""

import json
import os
import re
import sys

REASON = (
    "Open pull requests as draft: add --draft to this command. Once the work is complete "
    "(for a spec: all tickets merged and the review findings fixed), run `gh pr ready`, "
    "because that is what starts the automated review."
)

# Words that may stand before a command without changing which command runs.
PREFIXES = {
    "!", "{", "if", "then", "elif", "else", "while", "until", "do",
    "command", "env", "exec", "nohup", "sudo", "time", "rtk", "proxy", "bypass",
}  # fmt: skip

ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\+?=")
HEREDOC = re.compile(r"<<(-?)[ \t]*\\?(['\"]?)([A-Za-z_][A-Za-z0-9_.-]*)\2")
# The & and | of 2>&1, &>log and >|log belong to the redirection and end no command.
REDIRECTION = re.compile(r"&?[<>]+[&|]?")
DURATION = re.compile(r"\d+(\.\d+)?[smhd]?")


class CommandLine:
    """Just enough of the shell grammar to list the commands a command line runs."""

    def __init__(self, text):
        self.text = text.replace("\\\n", "")
        self.pos = 0
        self.commands = []

    def parse(self, closer=None):
        words, word, heredocs = [], None, []

        def end_word():
            nonlocal word
            if word is not None:
                words.append(word)
                word = None

        def end_command():
            end_word()
            if words:
                self.commands.append(list(words))
                words.clear()

        while self.pos < len(self.text):
            char = self.text[self.pos]
            if char == closer:
                self.pos += 1
                break
            heredoc = HEREDOC.match(self.text, self.pos)
            if heredoc and not self.text.startswith("<<<", self.pos - 1):
                end_word()
                heredocs.append((heredoc[3], bool(heredoc[1])))
                self.pos = heredoc.end()
            elif redirection := REDIRECTION.match(self.text, self.pos):
                end_word()
                self.pos = redirection.end()
            elif char == "#" and word is None:
                self.pos = self.find_or_end("\n")
            elif char in " \t":
                end_word()
                self.pos += 1
            elif char == "\n":
                end_command()
                self.pos += 1
                self.skip_bodies(heredocs)
            elif char == "(":
                end_command()
                self.pos += 1
                self.parse(")")
            elif char in ";&|)":
                end_command()
                self.pos += 1
            else:
                word = (word or "") + self.read_part(char)
        end_command()

    def find_or_end(self, char):
        found = self.text.find(char, self.pos)
        return len(self.text) if found < 0 else found

    def read_part(self, char):
        """Consume one quoted string, escape, substitution or character of a word."""
        self.pos += 1
        if char == "\\":
            self.pos += 1
            return self.text[self.pos - 1 : self.pos]
        if char == "'":
            end = self.find_or_end("'")
            quoted, self.pos = self.text[self.pos : end], end + 1
            return quoted
        if char == '"':
            quoted = ""
            while self.pos < len(self.text) and self.text[self.pos] != '"':
                inner = self.text[self.pos]
                if inner in "\\`" or self.text.startswith("$(", self.pos):
                    quoted += self.read_part(inner)
                else:
                    quoted += inner
                    self.pos += 1
            self.pos += 1
            return quoted
        if char == "`":
            self.parse("`")
            return "$"
        if char == "$" and self.text.startswith("(", self.pos):
            self.pos += 1
            self.parse(")")
            return "$"
        return char

    def skip_bodies(self, heredocs):
        """Step over the bodies of the heredocs opened on the line that just ended."""
        for delimiter, indented in heredocs:
            while self.pos < len(self.text):
                end = self.find_or_end("\n")
                line, self.pos = self.text[self.pos : end], end + 1
                if (line.lstrip("\t") if indented else line) == delimiter:
                    break
        heredocs.clear()


def opens_ready_pull_request(words):
    words = list(words)
    while words:
        if words[0] == "timeout":
            while words and not DURATION.fullmatch(words.pop(0)):
                pass
        elif words[0] in PREFIXES or ASSIGNMENT.match(words[0]):
            words.pop(0)
        else:
            break
    if not words or words.pop(0).rsplit("/", 1)[-1] != "gh":
        return False
    for expected in (("pr",), ("create", "new")):
        while words and words[0].startswith("-"):
            flag = words.pop(0)
            if flag in ("-R", "--repo") and words:
                words.pop(0)
        if not words or words.pop(0) not in expected:
            return False
    return not any(is_draft_or_help(word) for word in words)


def is_draft_or_help(word):
    if word in ("--draft", "--draft=true", "--help"):
        return True
    # Short flags that take no value may precede -d in a bundle (-fd); anything may follow.
    return word == "-h" or bool(re.match(r"-[efw]*d", word))


def main():
    if os.environ.get("GITHUB_ACTIONS") == "true":
        return
    try:
        command = json.load(sys.stdin)["tool_input"]["command"]
        line = CommandLine(command)
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        sys.exit(f"require_draft_pr: unreadable hook input, command not checked: {error!r}")
    line.parse()
    if any(opens_ready_pull_request(words) for words in line.commands):
        decision = {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": REASON,
        }
        print(json.dumps({"hookSpecificOutput": decision}))


if __name__ == "__main__":
    main()
