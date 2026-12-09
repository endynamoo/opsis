"""Turn unittest failures in a log into GitHub check annotations.

The job log of a public repository is readable only when signed in; the check's
annotations are not. Naming each failing test there means a red check says why.

    python tools/ci_failures.py suite.log
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

HEADER = re.compile(r"^(FAIL|ERROR): (\S+) \(([^)]+)\)")
RULE = "-" * 70


def failures(text: str) -> list[tuple[str, str, str]]:
    found, lines = [], text.splitlines()
    for index, line in enumerate(lines):
        match = HEADER.match(line)
        if not match:
            continue
        body = []
        for follow in lines[index + 1:]:
            if HEADER.match(follow) or follow.startswith("=" * 70) or follow.startswith("Ran "):
                break
            if follow.strip() != RULE:
                body.append(follow)
        found.append((match.group(1), match.group(3), "\n".join(body).strip()))
    return found


def escape(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "").replace("\n", "%0A")


def main(argv: list[str]) -> int:
    text = Path(argv[1]).read_text(encoding="utf-8", errors="replace")
    found = failures(text)
    for kind, test, body in found[:10]:
        print(f"::error title={kind} {escape(test)}::{escape(body[-1800:])}")
    if not found:
        print("::error title=suite failed::" + escape(text[-1800:]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
