"""Print the licence of every installed distribution, and flag anything that is
not in the permissive allow-list.

Usage:  .venv\\Scripts\\python.exe tools\\license_audit.py [--json]

Policy (see docs/licenses.md): direct dependencies must be MIT, Apache-2.0 or BSD.
MPL-2.0 transitives are tolerated (they are file-level copyleft and we ship them
unmodified), GPL/AGPL/SSPL/proprietary are not.
"""
from __future__ import annotations

import argparse
import importlib.metadata as md
import json
import re
import sys

ALLOWED = ("MIT", "APACHE", "BSD", "ISC", "PYTHON SOFTWARE FOUNDATION", "PSF",
           "UNLICENSE", "CC0", "ZLIB")
TOLERATED = ("MPL",)


def classify(meta: md.PackageMetadata) -> str:
    expression = (meta.get("License-Expression") or "").strip()
    if expression:
        return expression
    classifiers = [c.split("::")[-1].strip()
                   for c in meta.get_all("Classifier") or []
                   if c.startswith("License ::")]
    if classifiers:
        return "; ".join(classifiers)
    raw = (meta.get("License") or "").strip()
    return re.sub(r"\s+", " ", raw)[:80]


def verdict(licence: str) -> str:
    upper = licence.upper()
    if any(token in upper for token in TOLERATED):
        return "tolerated"
    if any(token in upper for token in ALLOWED):
        return "ok"
    if not licence:
        return "unknown"
    return "CHECK"


def audit() -> list[dict]:
    rows = []
    for dist in md.distributions():
        meta = dist.metadata
        name = meta.get("Name") or "?"
        licence = classify(meta)
        rows.append({
            "name": name,
            "version": dist.version,
            "licence": licence,
            "verdict": verdict(licence),
        })
    return sorted(rows, key=lambda r: r["name"].lower())


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    rows = audit()
    if args.json:
        print(json.dumps(rows, indent=1))
    else:
        for row in rows:
            print(f"{row['verdict']:9} {row['name']:24} {row['version']:12} {row['licence']}")
    flagged = [r for r in rows if r["verdict"] in ("CHECK", "unknown")]
    if flagged:
        print("\nneeds a human look:", ", ".join(r["name"] for r in flagged), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
