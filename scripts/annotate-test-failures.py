#!/usr/bin/env python3
"""Print each unittest failure in a log as a GitHub Actions error annotation.

Annotations can be read through GitHub's public API; job logs can't without signing in.
Usage: python scripts/annotate-test-failures.py <unittest output file>
"""

from __future__ import annotations

import re
import sys

_HEADER = re.compile(r"^(FAIL|ERROR): (.+)$")
_RULE = re.compile(r"^(=+|-+)$")


def _escape(text: str) -> str:
    # GitHub's workflow-command encoding: %, then line breaks.
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def annotations(output: str) -> list[str]:
    found = []
    lines = output.splitlines()
    for i, line in enumerate(lines):
        match = _HEADER.match(line)
        if not match or i + 1 >= len(lines) or not lines[i + 1].startswith("---"):
            continue
        body = []
        for following in lines[i + 2:]:
            if _RULE.match(following):
                break
            body.append(following)
        text = "\n".join(body).strip()[-4000:]
        found.append(f"::error title={match.group(1)} {_escape(match.group(2))}::{_escape(text)}")
    return found


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8", errors="replace") as log:
        print("\n".join(annotations(log.read())))
