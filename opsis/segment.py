"""Book text → chapters → parts.

Chapters come from the vendored `pipeline.segment` (behaviour-identical to the
FaradayFilm script). A **part** is the unit that actually gets rendered: a run of
consecutive paragraphs — 13 of them made the one chapter that has ever shipped.
The part size is the project's, asked at ingest and adjustable later.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import store
from .config import DEFAULT_PART_SIZE
from .pipeline.segment import segment_text as _segment_text

# A chapter shorter than this is rendered as one part whatever the part size says.
WHOLE_CHAPTER_THRESHOLD = 20

HEADING_HINT = re.compile(r"^(?:chapter|part|book|series|canto)\s+[0-9ivxlc]+", re.I)
# "I know." is a sentence, not chapter I: a lone I followed by a lowercase word is
# first-person prose, and a first-person novel has hundreds of those short lines.
ROMAN_PATTERN = r"^(?!I\s+[a-z])[IVXLC]{1,6}\.?(?:\s+\S.{0,70})?$"
ROMAN_LINE = re.compile(ROMAN_PATTERN)


def guess_heading_regex(raw: str, minimum: int = 3) -> str | None:
    """A regex for this book's in-body headings, or None for a single chapter.

    Cheap heuristics only: three or more paragraphs that look like
    "CHAPTER IV" / "SERIES II", else three or more roman-numeral title lines.
    """
    paras = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n", raw)]
    paras = [p for p in paras if len(p) > 3]
    if sum(1 for p in paras if HEADING_HINT.match(p)) >= minimum:
        return r"(?i)^(?:chapter|part|book|series|canto)\s+[0-9ivxlc]+"
    romans = [p for p in paras if len(p) <= 80 and ROMAN_LINE.match(p)]
    if len(romans) >= minimum:
        return ROMAN_PATTERN
    return None


def segment_text(raw: str, heading_regex: str | None = None,
                 auto: bool = True) -> list[dict]:
    """Chapters for `raw`. `auto` guesses the heading pattern when none is given."""
    if heading_regex is None and auto:
        heading_regex = guess_heading_regex(raw)
    return _segment_text(raw, heading_regex)


def _even_chunks(numbers: list[int], per_part: int) -> list[list[int]]:
    per_part = max(1, int(per_part))
    if len(numbers) <= per_part:
        return [numbers]
    count = -(-len(numbers) // per_part)  # ceil
    base, extra = divmod(len(numbers), count)
    chunks, cursor = [], 0
    for index in range(count):
        size = base + (1 if index < extra else 0)
        chunks.append(numbers[cursor:cursor + size])
        cursor += size
    return [c for c in chunks if c]


def plan_parts(chapter: dict, per_part: int = DEFAULT_PART_SIZE,
               whole_threshold: int = WHOLE_CHAPTER_THRESHOLD) -> list[dict]:
    """Split one chapter into parts of at most `per_part` paragraphs."""
    numbers = [p["n"] for p in chapter.get("paragraphs", [])]
    if not numbers:
        return []
    if per_part <= 0 or len(numbers) <= whole_threshold:
        return [{
            "id": f'{chapter["id"]}-p1',
            "chapter": chapter["id"],
            "from": numbers[0],
            "to": numbers[-1],
            "count": len(numbers),
            "label": f'¶{numbers[0]}–{numbers[-1]}',
        }]
    parts = []
    for index, chunk in enumerate(_even_chunks(numbers, per_part), start=1):
        parts.append({
            "id": f'{chapter["id"]}-p{index}',
            "chapter": chapter["id"],
            "from": chunk[0],
            "to": chunk[-1],
            "count": len(chunk),
            "label": f'¶{chunk[0]}–{chunk[-1]}',
        })
    return parts


def plan_all_parts(chapters: list[dict], per_part: int = DEFAULT_PART_SIZE) -> list[dict]:
    parts: list[dict] = []
    for chapter in chapters:
        parts.extend(plan_parts(chapter, per_part))
    return parts


def write_chapters(project: store.Project, chapters: list[dict],
                   per_part: int = DEFAULT_PART_SIZE) -> Path:
    """Write `chapters.json` in the pipeline's own shape and record parts."""
    path = project.chapters_file
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(chapters, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)

    project.data["part_size"] = int(per_part)
    project.data["chapters"] = [
        {"id": c["id"], "title": c.get("title") or c["id"],
         "paragraphs": len(c.get("paragraphs", []))}
        for c in chapters
    ]
    old_parts = project.data.get("parts") or []
    project.data["parts"] = plan_all_parts(chapters, per_part)
    project.data["workspaces"], detached = carry_workspaces(
        old_parts, project.data["parts"], project.data.get("workspaces") or {})
    if detached:
        project.data["detached_workspaces"] = {
            **(project.data.get("detached_workspaces") or {}), **detached}
    project.save()
    return path


def carry_workspaces(old_parts: list[dict], new_parts: list[dict],
                     workspaces: dict[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    """Re-key attached workspaces onto the new parts that cover the same text.

    A part id is only a position (`ch01-p2`), so after a re-split the same id can
    name different paragraphs. A workspace follows the part with the same chapter
    and paragraph range; one whose range no longer exists is detached (its folder
    is untouched) rather than left pointing at text it was never made from.
    Returns (kept, detached), each part id -> folder.
    """
    span = {p["id"]: (p["chapter"], p["from"], p["to"]) for p in old_parts}
    by_span = {(p["chapter"], p["from"], p["to"]): p["id"] for p in new_parts}
    kept, detached = {}, {}
    for part_id, folder in workspaces.items():
        new_id = by_span.get(span.get(part_id))
        if new_id is None:
            detached[part_id] = folder
        else:
            kept[new_id] = folder
    return kept, detached


def load_chapters(project: store.Project) -> list[dict]:
    path = project.chapters_file
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))
