"""Storyboard a part: the book's paragraphs in, the pipeline's shots out.

The model gets a plain brief, the way a storyboard artist would, and the passage as
numbered sentences. It decides where each shot begins and ends and paints it: a scene,
a camera move and its beats. Code does only what code does perfectly: it removes what
a narrator must not read, numbers the sentences, copies the narration verbatim from
the sentences the model chose, and checks the result against the brief's structure
(every sentence once, in order; each shot inside its word budget; two or three beats).

Nothing here bends the brief to fit a weak model. A reply that breaks the structure
gets one correction turn with the specific errors, as a tool error would; a second
failure fails the job and says so. If a model cannot follow the brief, use one that
can: see opsis/storyboard_writers.py.
"""
from __future__ import annotations

import json
import re

LOW, HIGH = 40, 90                 # narration words per shot
CAMERAS = ("static", "push-in", "pull-out", "pan-left", "pan-right", "tilt-up", "tilt-down")

# What a narrator must not read: paragraph numbers, cross-references, figure
# references, footnote markers, footnotes and section headings.
_FOOTNOTE = re.compile(r"^\s*\[(?:\w{1,3})\]")
_HEADING = re.compile(r"^\s*(?:§|\?)\s*\d+\.\s")
_LEAD_NUMBER = re.compile(r"^\s*\d{1,4}\.\s+")
_INLINE_REF = re.compile(r"\s*\((?:\d{1,4}\.?(?:,\s*)?)+\)|\s*\[\w{1,3}\]"
                         r"|\s*\((?:Pl|Plate|fig|Fig)\.[^)]*\)")
_ABBREV = re.compile(r"\b(?:Phil|Trans|Mag|vol|p|pp|fig|figs|Pl|Mr|Mrs|Dr|Sir|St|i\.e|e\.g|"
                     r"viz|cf|ib|ibid|No|Ann|Chim|Phys|Ed|[ivxlc]{1,5})\.$", re.I)
_SENTENCE_END = re.compile(r"[.!?][\"')\]]?$")


class StoryboardError(RuntimeError):
    pass


# ------------------------------------------------------------------ the text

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


# ----------------------------------------------------------------- the brief

BRIEF = """You are the storyboard artist for an animated film made from a book. The narrator reads the book's own words over the pictures, so the film follows the text closely: each shot is a stretch of the text, and its pictures show what those words describe.

You will get the main character, the film's visual style, and a passage of the book as numbered sentences, each with its word count.

Divide the passage into shots. A shot is a run of consecutive sentences, given as the first and last sentence number. The shots cover every sentence once, in order. Each shot's sentences add up to {low} to {high} words, which is about how long a viewer can hold one picture while the narrator speaks; one sentence longer than {high} words is a shot by itself, and a short sentence that cannot join its neighbour without passing {high} may stand alone. Break where the text turns: a new action, a new object, a new idea.

For each shot write:
- scene: one sentence on where we are and what is in view.
- camera: one of {cameras}.
- beats: two or three moments within the shot, in order. Each is one or two sentences a painter could work from: the character doing one thing to one object, and a concrete detail of light, material or framing. The character is in every beat. Name him in full in the first beat; after that "he" is fine. A beat may move in close on what he is handling, but his hand is always his, attached and in frame; never a hand or a face on its own.

Keep to the book's world. Show only people, objects and places the text gives you or that the setting plainly needs, and only what existed in the book's time: if the story is set before electric light, the light comes from windows, candles, lamps and fires. No other people unless the text puts them there, and no writing, captions or labels in the picture.

Answer with the JSON the schema describes and nothing else."""


def brief(text: str | None = None) -> str:
    """The system prompt: a project's own brief if it has one, else the default."""
    # Plain replacement, not str.format: a brief someone writes may contain braces.
    return ((text or BRIEF).replace("{low}", str(LOW)).replace("{high}", str(HIGH))
            .replace("{cameras}", ", ".join(CAMERAS)))


SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["shots"],
    "properties": {"shots": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["first", "last", "scene", "camera", "beats"],
        "properties": {
            "first": {"type": "integer"},
            "last": {"type": "integer"},
            "scene": {"type": "string"},
            "camera": {"type": "string", "enum": list(CAMERAS)},
            "beats": {"type": "array", "items": {"type": "string"}},
        }}}},
}


def request(sents: list[dict], *, subject: str, style: str) -> str:
    listing = "\n".join(f"[{s['id']}] ({s['words']} words) {s['text']}" for s in sents)
    return (f"Main character: {subject}\nVisual style: {style}\n\n"
            f"The passage, {len(sents)} sentences:\n\n{listing}")


# --------------------------------------------------------------- the checks

def check(reply: dict, sents: list[dict]) -> list[str]:
    """Where the reply breaks the brief's structure, as corrections. [] when it holds."""
    words = {s["id"]: s["words"] for s in sents}
    shots = reply.get("shots") if isinstance(reply, dict) else None
    if not isinstance(shots, list) or not shots:
        return ["the reply has no shots"]
    problems: list[str] = []
    expected = 1
    for number, shot in enumerate(shots, 1):
        first, last = shot.get("first"), shot.get("last")
        if not isinstance(first, int) or not isinstance(last, int) or first > last:
            problems.append(f"shot {number}: first and last must be sentence numbers, "
                            f"first <= last")
            continue
        if first != expected:
            problems.append(f"shot {number} starts at sentence {first}; the next unused "
                            f"sentence is {expected}")
        if last > len(sents):
            problems.append(f"shot {number} ends at sentence {last}; there are only "
                            f"{len(sents)}")
        total = sum(words.get(i, 0) for i in range(first, min(last, len(sents)) + 1))
        if total > HIGH and first != last:
            problems.append(f"shot {number} (sentences {first}-{last}) is {total} words; "
                            f"at most {HIGH} unless it is one sentence")
        # Short is fine at the end, or where the next sentence would not fit with it.
        fits_more = last < len(sents) and total + words.get(last + 1, 0) <= HIGH
        if total < LOW and fits_more:
            problems.append(f"shot {number} (sentences {first}-{last}) is {total} words; "
                            f"at least {LOW}")
        beats = [b for b in shot.get("beats") or [] if isinstance(b, str) and b.strip()]
        if not 2 <= len(beats) <= 3:
            problems.append(f"shot {number} has {len(beats)} beats; it needs 2 or 3")
        expected = last + 1
    if expected <= len(sents):
        problems.append(f"sentences {expected}-{len(sents)} are in no shot")
    return problems


# ---------------------------------------------------------------- the work

def storyboard(paragraphs: dict[int, str], numbers, *, writer, subject: str, style: str,
               brief_text: str | None = None) -> tuple[list[dict], dict]:
    """Shots for the given paragraphs, in the pipeline's shots.json format, and a report.

    `writer.write(system, conversation, schema) -> str` returns the model's JSON text;
    opsis/storyboard_writers.py has the local lane and Claude.
    """
    sents = sentences(paragraphs, numbers)
    if not sents:
        raise StoryboardError("these paragraphs have nothing a narrator would read")
    system = brief(brief_text)
    conversation = [{"role": "user", "content": request(sents, subject=subject, style=style)}]

    problems: list[str] = []
    for attempt in range(2):
        text = writer.write(system, conversation, SCHEMA)
        try:
            reply = json.loads(text)
        except ValueError:
            reply, problems = {}, ["the reply is not JSON"]
        else:
            problems = check(reply, sents)
        if not problems:
            break
        if attempt == 0:
            conversation = conversation + [
                {"role": "assistant", "content": text},
                {"role": "user", "content": "That breaks the brief: " + "; ".join(problems[:12])
                 + ". Answer again with the whole storyboard."}]
    if problems:
        raise StoryboardError(f"{writer.name} could not follow the brief: "
                              + "; ".join(problems[:5]))

    by_id = {s["id"]: s for s in sents}
    shots = []
    for i, shot in enumerate(reply["shots"], 1):
        chosen = [by_id[n] for n in range(shot["first"], shot["last"] + 1)]
        narration = " ".join(s["text"] for s in chosen)
        shots.append({"i": i, "paras": sorted({s["para"] for s in chosen}),
                      "narration": narration, "narration_en": narration, "lang": "en",
                      "verbatim": True, "camera": shot["camera"], "scene": shot["scene"],
                      "beats": [b.strip() for b in shot["beats"] if b.strip()]})
    words = [len(s["narration"].split()) for s in shots]
    return shots, {"shots": len(shots), "corrected": attempt == 1, "writer": writer.name,
                   "narration_words": [min(words), max(words)]}
