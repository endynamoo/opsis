"""Storyboard a part: the book's paragraphs in, the pipeline's shots out.

The work is split by what each side is good at. Code cuts the shots: it turns the
paragraphs into speakable sentences, packs them into shots of LOW..HIGH words, and
copies the narration verbatim, so narration can never be paraphrased and every shot
fits its time. The lane only paints: for each shot a scene, a camera move and two or
three beats, returned under a JSON schema that also holds the beat length.

Measured on the Faraday book with Qwen3-4B (21 Dec 2026): every shot's narration
verbatim and in budget except single sentences longer than HIGH; beats a median of
22-26 words; 20-60 s a part.
"""
from __future__ import annotations

import json
import re

from . import director

LOW, HIGH = 40, 90                 # narration words per shot
BEAT_MIN_CHARS, BEAT_MAX_CHARS = 120, 260   # about 20..40 words
CAMERAS = ("static", "push-in", "pull-out", "pan-left", "pan-right", "tilt-up", "tilt-down")

# What a narrator must not read out: paragraph numbers, cross-references, figure
# references, footnote markers, footnotes and section headings.
_FOOTNOTE = re.compile(r"^\s*\[(?:\w{1,3})\]")
_HEADING = re.compile(r"^\s*(?:§|\?)\s*\d+\.\s")
_LEAD_NUMBER = re.compile(r"^\s*\d{1,4}\.\s+")
_INLINE_REF = re.compile(r"\s*\((?:\d{1,4}\.?(?:,\s*)?)+\)|\s*\[\w{1,3}\]"
                         r"|\s*\((?:Pl|Plate|fig|Fig)\.[^)]*\)")
_ABBREV = re.compile(r"\b(?:Phil|Trans|Mag|vol|p|pp|fig|figs|Pl|Mr|Mrs|Dr|Sir|St|i\.e|e\.g|"
                     r"viz|cf|ib|ibid|No|Ann|Chim|Phys|Ed|[ivxlc]{1,5})\.$", re.I)
_SENTENCE_END = re.compile(r"[.!?][\"')\]]?$")

# The film is set before electric light and modern materials.
ANACHRONISM = re.compile(r"\b(?:light ?bulbs?|bulbs?|electric (?:lamp|light)s?|fluorescent|"
                         r"neon|plastic|computer|screen|monitor|phone|digital|LED)\b", re.I)


class StoryboardError(RuntimeError):
    pass


def speakable(paragraph: str) -> str:
    """The paragraph as a narrator would read it; '' when it is not read at all."""
    if not paragraph or _FOOTNOTE.match(paragraph) or _HEADING.match(paragraph):
        return ""
    text = _LEAD_NUMBER.sub("", paragraph)
    text = _INLINE_REF.sub("", text)
    text = re.sub(r"[_*]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def sentences(paragraphs: dict[int, str], numbers) -> list[dict]:
    """Numbered sentences of the given paragraphs: id, para, text, words."""
    out: list[dict] = []
    for number in sorted(numbers):
        text = speakable(paragraphs.get(number, ""))
        if len(text.split()) < 4:
            continue
        parts, current = [], ""
        for piece in re.split(r"(?<=[.!?])\s+", text):
            current = f"{current} {piece}".strip()
            words = current.split()
            if (words and _ABBREV.search(words[-1])) or not _SENTENCE_END.search(current):
                continue
            parts.append(current)
            current = ""
        if current:
            parts.append(current)
        for sentence in parts:
            out.append({"id": len(out) + 1, "para": number, "text": sentence,
                        "words": len(sentence.split())})
    return out


def pack(sents: list[dict], low: int = LOW, high: int = HIGH) -> list[list[dict]]:
    """Consecutive sentences grouped into shots of low..high words.

    A shot closes at a paragraph end once it has `low` words, or before a sentence that
    would take it past `high`. A sentence longer than `high` is a shot on its own; a
    short tail joins the shot before it when that stays near the budget.
    """
    shots: list[list[dict]] = []
    current: list[dict] = []
    words = 0
    for i, sentence in enumerate(sents):
        if current and words + sentence["words"] > high:
            shots.append(current)
            current, words = [], 0
        current.append(sentence)
        words += sentence["words"]
        following = sents[i + 1] if i + 1 < len(sents) else None
        paragraph_ends = following is None or following["para"] != sentence["para"]
        too_full = following is not None and words + following["words"] > high
        if words >= low and (paragraph_ends or too_full):
            shots.append(current)
            current, words = [], 0
    if current:
        last_words = sum(s["words"] for s in shots[-1]) if shots else 0
        if shots and words < low and last_words + words <= high * 1.3:
            shots[-1] += current
        else:
            shots.append(current)
    return shots


SYSTEM = (
    "You are the storyboard artist for {film}. You are given the film's shots in order, "
    "each with the narration spoken over it. For each shot write the picture.\n"
    "- \"scene\": one sentence: where we are and what is in view, using only things the "
    "narration names or the place needs. Keep the place the same from shot to shot.\n"
    "- \"camera\": one of " + ", ".join(CAMERAS) + ".\n"
    "- \"beats\": 2 or 3 beats, each one or two sentences a painter could paint: "
    "{subject} doing one action, the object it acts on, and one concrete detail of light, "
    "material or framing. The first beat shows {subject} and names him in full; later "
    "beats may show him or close in on what he is working with. No lone body parts, no "
    "other people, no text or captions.\n"
    "- Invent nothing the narration does not contain. Stay in the style's palette.\n"
    "- {period}\n"
    "Reply with JSON only: one entry per shot, in the same order."
)
PERIOD = ("The story is set before electric light: daylight, candles, oil lamps and the "
          "fire are the only light; no bulbs, screens or plastic.")


def schema(count: int) -> dict:
    return {"type": "object", "required": ["shots"], "properties": {"shots": {
        "type": "array", "minItems": count, "maxItems": count, "items": {
            "type": "object", "required": ["scene", "camera", "beats"],
            "properties": {
                "scene": {"type": "string"},
                "camera": {"type": "string", "enum": list(CAMERAS)},
                "beats": {"type": "array", "minItems": 2, "maxItems": 3, "items": {
                    "type": "string", "minLength": BEAT_MIN_CHARS,
                    "maxLength": BEAT_MAX_CHARS}},
            }}}}}


def messages(groups: list[list[dict]], *, subject: str, style: str,
             film: str = "a hand-painted 1940s animated film of a book",
             period: str = PERIOD) -> list[dict]:
    listing = "\n\n".join(f"Shot {i}: " + " ".join(s["text"] for s in group)
                          for i, group in enumerate(groups, 1))
    return [
        {"role": "system", "content": SYSTEM.format(film=film, subject=subject,
                                                    period=period)},
        {"role": "user", "content": f"Character: {subject}\nStyle: {style}\n"
                                    f"{len(groups)} shots:\n\n{listing}\n\n"
                                    f"JSON for all {len(groups)} shots now."},
    ]


def vet(beats: list[str], subject: str) -> list[str]:
    """What is wrong with a shot's beats, phrased as a correction."""
    # Later beats may be inserts of the apparatus: a cut to the needle or the bubbles is
    # film grammar, and the 4B lane writes them unprompted. Measured: requiring him in
    # every beat made it repaint nearly every shot and still miss, at twice the time.
    problems = list(director.vet(beats, subject))
    for beat in beats:
        found = ANACHRONISM.search(beat)
        if found:
            problems.append(f"'{found.group(0)}' does not exist in this period")
    return problems


def _paint(lane, groups, *, subject, style) -> list[dict]:
    text = lane.chat(messages(groups, subject=subject, style=style),
                     max_tokens=min(8000, 300 * len(groups) + 400),
                     response_format={"type": "json_schema",
                                      "json_schema": {"name": "shots",
                                                      "schema": schema(len(groups))}})
    try:
        painted = json.loads(text)["shots"]
    except (ValueError, KeyError, TypeError) as exc:
        raise StoryboardError(f"the lane did not return shots JSON: {str(text)[:200]}") from exc
    if len(painted) != len(groups):
        raise StoryboardError(f"asked for {len(groups)} shots, got {len(painted)}")
    return painted


def storyboard(paragraphs: dict[int, str], numbers, *, lane, subject: str,
               style: str) -> tuple[list[dict], dict]:
    """Shots for the given paragraphs, in the pipeline's shots.json format, and a report.

    One correction round repaints only the shots whose beats broke a rule; a shot that
    is still wrong keeps its beats and is listed in the report, never dropped.
    """
    groups = pack(sentences(paragraphs, numbers))
    if not groups:
        raise StoryboardError("these paragraphs have nothing a narrator would read")
    painted = _paint(lane, groups, subject=subject, style=style)

    bad = [i for i, shot in enumerate(painted) if vet(shot.get("beats") or [], subject)]
    if bad:
        try:
            retry = _paint(lane, [groups[i] for i in bad], subject=subject, style=style)
        except StoryboardError:
            retry = []          # the first answer stands; its problems are reported
        for i, shot in zip(bad, retry):
            if len(vet(shot.get("beats") or [], subject)) < len(
                    vet(painted[i].get("beats") or [], subject)):
                painted[i] = shot

    shots, problems = [], {}
    for i, (group, shot) in enumerate(zip(groups, painted), 1):
        narration = " ".join(s["text"] for s in group)
        beats = [b.strip() for b in shot.get("beats") or [] if isinstance(b, str) and b.strip()]
        issues = vet(beats, subject)
        if issues:
            problems[i] = issues
        shots.append({"i": i, "paras": sorted({s["para"] for s in group}),
                      "narration": narration, "narration_en": narration, "lang": "en",
                      "verbatim": True, "camera": shot.get("camera") or "static",
                      "scene": shot.get("scene") or "", "beats": beats})
    words = [len(s["narration"].split()) for s in shots]
    return shots, {"shots": len(shots), "repainted": len(bad), "problems": problems,
                   "narration_words": [min(words), max(words)]}
