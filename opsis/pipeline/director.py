"""The Director: rewrite a shot's beats so the action belongs to the character.

The old beat generator asked for "different framings … close-up of hands", and the
motion model, told to show a hand and given no person, grew one in from off-frame.
This rewrite asks for something a camera can actually do with one character in the
room: every beat names him or refers to him once established, the action is his,
the setting does not change, and no beat is a lone body part.

    python -m opsis.pipeline.director shots.json --base http://127.0.0.1:8091 \
        --subject "Faraday" --style "1940s cel animation" [--only 3,7] [--force]

Writing is safe: the previous `shots.json` is copied into `archive/` first, and a
shot whose beats cannot be rewritten keeps the beats it had.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import time
from pathlib import Path

from .. import shotfile

BODY_ONLY = re.compile(
    r"^(?:a|the)?\s*(?:close[- ]?up\s+(?:of|on)\s+)?(?:a|the)?\s*"
    r"(hand|hands|arm|arms|fingers?|face|foot|feet|leg|legs)\b", re.I)
ESTABLISHED = re.compile(r"\b(he|his|him|she|her)\b", re.I)
TURNED_AWAY = re.compile(
    r"\b(back to (?:the )?(?:viewer|camera)|from behind|face (?:hidden|obscured|away))\b",
    re.I)
MIN_BEATS, MAX_BEATS = 2, 3

SYSTEM = (
    "You are the director of a hand-painted 1940s animated film. You are given one "
    "shot's narration, the book text it comes from, what happens either side of it, "
    "the scene, and the film's style.\n"
    "Write {low} or {high} visual beats for that shot.\n"
    "Hard rules:\n"
    "- {subject} is the only person in the film. Every beat shows him, or shows his "
    "action while he is in frame. The first beat must name him.\n"
    "- A beat must never consist of a lone body part (no 'a hand', no 'close-up of "
    "hands'): if a hand is doing something, it is his hand, attached to him.\n"
    "- Both of his arms stay attached and inside the frame. No limb may enter from the "
    "edge of the frame; nothing is done to him by someone off-screen.\n"
    "- One action per beat: one object touched, moved or observed, one gesture. Never "
    "two hand actions at once.\n"
    "- Dramatise the text. Each beat must trace to a specific phrase of the book text "
    "and use its concrete nouns and actions, in the order the text gives them.\n"
    "- Invent nothing: no people, objects, rooms, weather, machines or events that the "
    "text does not contain.\n"
    "- The camera may move; the figure stays in frame, and the setting stays identical "
    "across beats. Change the framing, not the place.\n"
    "- Stay inside the palette named in the style. Do not invent colours the style "
    "does not contain: no blue sparks in a warm amber film.\n"
    "- The viewer must see his face in at least {low_minus_one} of the beats; only one "
    "beat may turn him away or hide his face.\n"
    "- No other people, no text, no captions.\n"
    "Reply ONLY with a JSON array of {low} to {high} strings, each under 40 words."
)

STOPWORDS = frozenset("""a about above after again against all along also although among an and
another any are around as at away back be because been before being below between both but by
can cannot could did do does doing down during each either else even ever every few for from
further get gets had has have having he her here hers him his how however if in into is it its
itself just like made make many may me might more most much must my near neither no nor not now
of off often on once one only or other others our out over own perhaps quite rather same she
should since so some such than that the their them then there these they this those though
through thus to too toward towards under until up upon us very was we well were what when where
whether which while who whom whose why will with within without would yet you your""".split())


def content_words(text: str) -> set[str]:
    """The words that carry the text's meaning, for grounding checks."""
    words = re.findall(r"[a-z]{4,}", (text or "").lower())
    return {w for w in words if w not in STOPWORDS}


def system_prompt(subject: str) -> str:
    return SYSTEM.format(subject=subject or "the man", low=MIN_BEATS, high=MAX_BEATS,
                         low_minus_one=max(1, MIN_BEATS - 1))


def user_prompt(shot: dict, subject: str, style: str, *,
                source: str = "", before: str = "", after: str = "") -> str:
    """Everything the lane needs to write beats that stay inside the book."""
    text = (source or shot.get("narration") or "").strip()
    lines = [f"Subject: {subject}", f"Style: {style}",
             f"Scene: {shot.get('scene', '')}",
             f"Book text (what the beats must dramatise): {text}"]
    if shot.get("narration") and shot.get("narration", "").strip() != text:
        lines.append(f"Paraphrase of the same passage: {shot.get('narration', '')}")
    if before.strip():
        lines.append(f"Shortly before this passage: {before.strip()[:600]}")
    if after.strip():
        lines.append(f"Shortly after this passage: {after.strip()[:600]}")
    lines.append("\nBeats JSON now.")
    return "\n".join(lines)


def parse_beats(text: str) -> list[str]:
    """Pull the JSON array out of whatever the model wrapped it in.

    A model can answer with null content or an array of anything; only strings are
    beats, and a reply with none is an empty list (the caller retries), not a crash.
    """
    if not isinstance(text, str):
        return []
    cleaned = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    start, end = cleaned.find("["), cleaned.rfind("]")
    if start == -1 or end == -1 or end < start:
        return []
    try:
        values = json.loads(cleaned[start:end + 1])
    except ValueError:
        return []
    if not isinstance(values, list):
        return []
    beats = [v.strip() for v in values if isinstance(v, str) and v.strip()]
    return beats[:MAX_BEATS]


def body_only(beat: str, subject: str) -> bool:
    """True when a beat shows a body part and never mentions its owner."""
    if subject and subject.strip() and subject.split()[0].lower() in beat.lower():
        return False
    if ESTABLISHED.search(beat) and not BODY_ONLY.match(beat):
        return False
    return bool(BODY_ONLY.match(beat))


def vet(beats: list[str], subject: str) -> list[str]:
    """The problems that make a beat unacceptable, phrased as a correction."""
    problems = []
    if len(beats) < MIN_BEATS:
        problems.append(f"give at least {MIN_BEATS} beats")
    if beats and subject and subject.strip() and subject.split()[0].lower() not in beats[0].lower():
        problems.append(f"the first beat must name {subject}")
    for beat in beats:
        if body_only(beat, subject):
            problems.append(f"'{beat[:60]}…' shows only a body part; make it his, in frame")
    turned = [b for b in beats if TURNED_AWAY.search(b)]
    if len(turned) > 1:
        problems.append("only one beat may turn him away or hide his face")
    return problems


def grounded_count(beats: list[str], source: str) -> tuple[int, int]:
    """How many beats share a content word with the book text, out of how many.

    Reported, never enforced: the source text is often abstract ("induction",
    "electrical tension") while a beat has to name objects to be filmable, so a
    low overlap is a hint to look, not proof that a beat is wrong.
    """
    words = content_words(source)
    if not words or not beats:
        return (0, len(beats))
    return (sum(1 for b in beats if content_words(b) & words), len(beats))


def rewrite_shot(shot: dict, *, lane, subject: str, style: str,
                 source: str = "", before: str = "", after: str = "",
                 retries: int = 1) -> tuple[list[str], list[str]]:
    """Ask the lane for beats; one correction round; returns (beats, problems)."""
    messages = [{"role": "system", "content": system_prompt(subject)},
                {"role": "user", "content": user_prompt(shot, subject, style,
                                                        source=source, before=before,
                                                        after=after)}]
    problems: list[str] = []
    for attempt in range(retries + 1):
        text = lane.chat(messages)
        beats = parse_beats(text)
        problems = vet(beats, subject)
        if not problems:
            return beats, []
        if attempt == retries:
            break
        messages += [
            {"role": "assistant", "content": text},
            {"role": "user", "content": "Fix these and reply again with only the JSON "
                                        "array: " + "; ".join(problems)},
        ]
    return [], problems


def backup(shots_path: Path) -> Path:
    folder = Path(shots_path).parent / "archive"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = folder / f"shots-{stamp}.json"
    index = 2
    while target.exists():
        target = folder / f"shots-{stamp}-{index}.json"
        index += 1
    shutil.copyfile(shots_path, target)
    return target


def paragraphs_near(paragraphs: dict[int, str] | None,
                    nums) -> tuple[str, str, str]:
    """(source, before, after) for a shot's paragraph numbers, from the book."""
    if not paragraphs:
        return "", "", ""
    nums = [n for n in (nums or []) if n in paragraphs]
    if not nums:
        return "", "", ""
    lo, hi = min(nums), max(nums)
    source = "\n".join(paragraphs[n] for n in sorted(nums))
    return source, paragraphs.get(lo - 1, ""), paragraphs.get(hi + 1, "")


def rewrite(shots_path: Path, *, lane, subject: str, style: str,
            only: set[int] | None = None, force: bool = False,
            paragraphs: dict[int, str] | None = None) -> dict:
    """Rewrite beats in place, with a backup. Returns a per-shot report."""
    shots_path = Path(shots_path)
    shots = shotfile.load(shots_path)
    targets = [s for s in shots if (not only or s["i"] in only)
               and (force or s.get("beats"))]
    if not targets:
        return {"changed": 0, "skipped": 0, "problems": {}, "backup": None,
                "grounding": {}}
    if paragraphs is None:
        paragraphs = load_paragraphs(shots_path.parent)

    saved = backup(shots_path)
    # What each shot's beats were when the rewrite started: minutes of model calls
    # follow, and a hand edit made meanwhile must not be overwritten.
    started = {shot["i"]: list(shot.get("beats") or []) for shot in targets}
    rewritten: dict[int, list[str]] = {}
    changed, problems, grounding = 0, {}, {}
    for shot in targets:
        index = shots.index(shot)
        source, before, after = paragraphs_near(paragraphs, shot.get("paras"))
        if not source:
            before = (shots[index - 1].get("narration") or "") if index > 0 else ""
            after = (shots[index + 1].get("narration") or "") if index + 1 < len(shots) else ""
        beats, issues = rewrite_shot(shot, lane=lane, subject=subject, style=style,
                                     source=source, before=before, after=after)
        if beats:
            rewritten[shot["i"]] = beats
            hit, total = grounded_count(beats, source or shot.get("narration") or "")
            grounding[shot["i"]] = f"{hit}/{total}"
        else:
            problems[shot["i"]] = issues

    def commit(current: list[dict]) -> int:
        applied = 0
        for shot in current:
            beats = rewritten.get(shot.get("i"))
            if beats is None:
                continue
            if list(shot.get("beats") or []) != started[shot["i"]]:
                problems[shot["i"]] = ["its beats were edited while the Director worked; "
                                       "the edit was kept"]
                grounding.pop(shot["i"], None)
                continue
            shot["beats"] = beats
            applied += 1
        return applied

    if rewritten:
        changed = shotfile.update(shots_path, commit)
    return {"changed": changed, "skipped": len(shots) - len(targets),
            "problems": problems, "backup": str(saved), "grounding": grounding}


def load_paragraphs(project_dir: Path) -> dict[int, str]:
    """The book's paragraphs by number, from the project's chapters.json."""
    path = Path(project_dir) / "chapters.json"
    try:
        chapters = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: dict[int, str] = {}
    for chapter in chapters:
        for para in chapter.get("paragraphs") or []:
            if isinstance(para, dict) and "n" in para:
                out[int(para["n"])] = str(para.get("text") or "")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="rewrite a shot's beats")
    parser.add_argument("shots")
    parser.add_argument("--base", default="http://127.0.0.1:8091")
    parser.add_argument("--subject", default="the man")
    parser.add_argument("--style", default="hand-painted cel animation")
    parser.add_argument("--only", default=None, help="comma list of shot numbers")
    parser.add_argument("--force", action="store_true",
                        help="rewrite shots even when they have no beats yet")
    args = parser.parse_args(argv)

    from ..lane import Lane

    only = {int(x) for x in args.only.split(",")} if args.only else None
    report = rewrite(Path(args.shots), lane=Lane(args.base), subject=args.subject,
                     style=args.style, only=only, force=args.force)
    print(json.dumps(report, indent=1, default=str))
    return 0 if not report["problems"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
