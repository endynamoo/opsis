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
import sys
import time
from pathlib import Path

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
    "shot's narration, the scene it happens in, and the film's style.\n"
    "Write {low} or {high} visual beats for that shot.\n"
    "Hard rules:\n"
    "- {subject} is the only person in the film. Every beat shows him, or shows his "
    "action while he is in frame. The first beat must name him.\n"
    "- A beat must never consist of a lone body part (no 'a hand', no 'close-up of "
    "hands'): if a hand is doing something, it is his hand, attached to him.\n"
    "- The action is something he does in that room. The camera may move; the figure "
    "stays in frame.\n"
    "- Keep the setting identical across beats. Change the framing, not the place.\n"
    "- Stay inside the palette named in the style. Do not invent colours the style "
    "does not contain: no blue sparks in a warm amber film.\n"
    "- The viewer must see his face in at least {low_minus_one} of the beats; only one "
    "beat may turn him away or hide his face.\n"
    "- No other people, no text, no captions.\n"
    "Reply ONLY with a JSON array of {low} to {high} strings, each under 40 words."
)


def system_prompt(subject: str) -> str:
    return SYSTEM.format(subject=subject or "the man", low=MIN_BEATS, high=MAX_BEATS,
                         low_minus_one=max(1, MIN_BEATS - 1))


def user_prompt(shot: dict, subject: str, style: str) -> str:
    return (f"Subject: {subject}\nStyle: {style}\n"
            f"Scene: {shot.get('scene', '')}\n"
            f"Narration: {shot.get('narration', '')}\n\nBeats JSON now.")


def parse_beats(text: str) -> list[str]:
    """Pull the JSON array out of whatever the model wrapped it in."""
    cleaned = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    start, end = cleaned.find("["), cleaned.rfind("]")
    if start == -1 or end == -1 or end < start:
        return []
    try:
        values = json.loads(cleaned[start:end + 1])
    except ValueError:
        return []
    beats = [str(v).strip() for v in values if str(v).strip()]
    return beats[:MAX_BEATS]


def body_only(beat: str, subject: str) -> bool:
    """True when a beat shows a body part and never mentions its owner."""
    if subject and subject.split()[0].lower() in beat.lower():
        return False
    if ESTABLISHED.search(beat) and not BODY_ONLY.match(beat):
        return False
    return bool(BODY_ONLY.match(beat))


def vet(beats: list[str], subject: str) -> list[str]:
    """The problems that make a beat unacceptable, phrased as a correction."""
    problems = []
    if len(beats) < MIN_BEATS:
        problems.append(f"give at least {MIN_BEATS} beats")
    if beats and subject and subject.split()[0].lower() not in beats[0].lower():
        problems.append(f"the first beat must name {subject}")
    for beat in beats:
        if body_only(beat, subject):
            problems.append(f"'{beat[:60]}…' shows only a body part; make it his, in frame")
    turned = [b for b in beats if TURNED_AWAY.search(b)]
    if len(turned) > 1:
        problems.append("only one beat may turn him away or hide his face")
    return problems


def rewrite_shot(shot: dict, *, lane, subject: str, style: str,
                 retries: int = 1) -> tuple[list[str], list[str]]:
    """Ask the lane for beats; one correction round; returns (beats, problems)."""
    messages = [{"role": "system", "content": system_prompt(subject)},
                {"role": "user", "content": user_prompt(shot, subject, style)}]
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


def rewrite(shots_path: Path, *, lane, subject: str, style: str,
            only: set[int] | None = None, force: bool = False) -> dict:
    """Rewrite beats in place, with a backup. Returns a per-shot report."""
    shots_path = Path(shots_path)
    shots = json.loads(shots_path.read_text(encoding="utf-8"))
    targets = [s for s in shots if (not only or s["i"] in only)
               and (force or s.get("beats"))]
    if not targets:
        return {"changed": 0, "skipped": 0, "problems": {}, "backup": None}

    saved = backup(shots_path)
    changed, problems = 0, {}
    for shot in targets:
        beats, issues = rewrite_shot(shot, lane=lane, subject=subject, style=style)
        if beats:
            shot["beats"] = beats
            changed += 1
        else:
            problems[shot["i"]] = issues
    if changed:
        shots_path.write_text(json.dumps(shots, ensure_ascii=False, indent=1),
                              encoding="utf-8")
    return {"changed": changed, "skipped": len(shots) - len(targets),
            "problems": problems, "backup": str(saved)}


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
