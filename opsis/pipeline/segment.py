# Opsis pipeline — stage 1: segment a book into chapters + numbered paragraphs.
#
# Vendored from FaradayFilm's pipeline (Apache/MIT project code, same author) and
# owned here from now on. Kept behaviour-identical: generic mode splits on blank
# lines into a single chapter; heading_regex mode splits on paragraphs that ARE
# headings (Gutenberg-era books put chapter/series titles in the body).
#
# CLI: python segment.py <txt file> <chapters.json out> [--heading-regex PATTERN]
import argparse
import json
import re
from pathlib import Path


def segment_text(raw: str, heading_regex: str | None = None) -> list[dict]:
    """Paragraphs are blank-line separated; ¶ numbers are 1-based document-wide."""
    paras = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n", raw)]
    paras = [p for p in paras if len(p) > 3]

    if heading_regex is None:
        return [{"id": "text", "title": "Text", "paragraphs":
                 [{"n": i + 1, "start": 0, "text": p} for i, p in enumerate(paras)]}]

    # Gutenberg mode: paragraphs that ARE the heading start a new chapter.
    hp = re.compile(heading_regex)
    chapters, cur, n = [], None, 0
    for p in paras:
        n += 1
        m = hp.match(p)
        if m:
            if cur:
                chapters.append(cur)
            cur = {"id": f"ch{len(chapters) + 1:02d}", "title": p[:100], "paragraphs": []}
            continue  # heading line itself is not body text
        if cur is None:
            cur = {"id": "ch00", "title": "Front matter", "paragraphs": []}
        cur["paragraphs"].append({"n": n, "start": 0, "text": p})
    if cur:
        chapters.append(cur)
    return chapters


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("--heading-regex", default=None)
    a = ap.parse_args()
    raw = Path(a.src).read_text(encoding="utf-8", errors="replace")
    chapters = segment_text(raw, a.heading_regex)
    Path(a.out).write_text(json.dumps(chapters, ensure_ascii=False, indent=1),
                           encoding="utf-8")
    total = sum(len(c["paragraphs"]) for c in chapters)
    print(f"{len(chapters)} chapter(s), {total} paragraphs -> {a.out}")
    print("SEGMENT DONE", flush=True)


if __name__ == "__main__":
    main()
