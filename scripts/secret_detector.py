"""Find secrets in what an agent run reads or produces, and take them out.

A secret is found by the format of a credential, whether or not it is one of ours, or by
its exact value when the step that runs the detector already holds it. A value encoded or
split to disguise it is not found.
"""

import json
import re

KEY_END = r"END [A-Z ]*PRIVATE KEY(?:-----)?"
FORMATS = {
    "subscription token format": r"sk-ant-[A-Za-z0-9_-]{20,}",
    "GitHub token format": r"gh[a-z]_[A-Za-z0-9_.-]{30,}",
    # up to the end marker within the same JSON string; without one, what looks like the body
    "private key format": (
        r"(?:-----)?BEGIN [A-Z ]*PRIVATE KEY(?:-----)?"
        rf'(?:[^"]{{0,20000}}?{KEY_END}|(?:[A-Za-z0-9+/=\s-]|\\+[nrt/])*)'
    ),
}
# shorter lines of a multi-line value are too common to be told apart from other text
LINE_LENGTH = 16


def forms(value):
    """A value as it appears in text, in JSON, and in JSON inside a JSON string."""
    found = {value}
    for ensure_ascii in (True, False):
        once = json.dumps(value, ensure_ascii=ensure_ascii)[1:-1]
        found |= {once, json.dumps(once, ensure_ascii=ensure_ascii)[1:-1]}
    return found


def needles(values):
    """Every text to look for with the name of its secret, the longest first."""
    found = {}
    for name, value in values.items():
        value = value.strip()
        if not value:
            continue
        texts = forms(value)
        if "\n" in value:
            for part in value.splitlines():
                if len(part) >= LINE_LENGTH and "-----" not in part:
                    texts |= forms(part.strip())
        found |= dict.fromkeys(texts, f"{name} value")
    return sorted(found.items(), key=lambda item: len(item[0]), reverse=True)


def redact(text, values=None):
    """Replace every secret in the text.

    Args:
        text: What to examine.
        values: The exact values to compare, by the name of each secret.

    Returns:
        The text with each secret replaced by ``[REDACTED: <name or format>]``, and the
        sorted names of what was found.
    """
    found = set()
    for needle, name in needles(values or {}):
        if needle in text:
            text = text.replace(needle, f"[REDACTED: {name}]")
            found.add(name)
    for name, pattern in FORMATS.items():
        text, count = re.subn(pattern, f"[REDACTED: {name}]", text)
        if count:
            found.add(name)
    return text, sorted(found)
