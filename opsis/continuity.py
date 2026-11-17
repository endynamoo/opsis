"""Continuity: the facts a part establishes, and where a later beat breaks them.

The pipeline already writes the artifact this reads: `shots.json` in a part's
workspace, with each shot's narration, scene and beats. From that text this module
mines durable, checkable facts — who is present, what someone looks like, what they
wear or carry, where a prop is, where the scene happens, time of day, what someone
knows — and keeps a pointer back to the exact shot, beat and sentence each fact came
from.

Nothing here is a model call except `judge`, which compares one beat with a handful
of retrieved facts through the existing Qwen lane. Extraction and retrieval are
deterministic, local and cheap, so a re-run produces the same ledger and the tests
need no network.

Storage is project-local, mirroring `takes.json` and `edits.json` conventions:

    <project>/continuity/facts.json      what each part established
    <project>/continuity/findings.json   what the checker reported, per beat

Re-extracting a part replaces that part's slice of `facts.json`; fact ids are a
digest of their content, so re-running never duplicates a fact. Findings are
replaced per beat, and a beat already checked is skipped unless the job asks for
`force`. Nothing in this module is read by `assemble.py`: a finding is advice to a
person, never a gate on a render.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from collections import Counter, defaultdict
from pathlib import Path

FOLDER = "continuity"
FACTS_NAME = "facts.json"
FINDINGS_NAME = "findings.json"
VERSION = 1

SEVERITIES = ("high", "medium", "low")
MAX_FINDINGS_PER_BEAT = 4
DEFAULT_RETRIEVAL = 8
MAX_VALUE = 160

# -- extraction vocabulary -------------------------------------------------
# Deliberately small and visible: every rule is auditable, and a fact this misses
# is a fact the judge never sees. The lexicon covers the durable things a reader
# notices when they change, not every noun in the prose.

ATTRIBUTES = {
    "hair": "hair", "eyes": "eyes", "eye": "eyes", "beard": "beard",
    "moustache": "moustache", "mustache": "moustache", "face": "face",
    "build": "build", "frame": "build", "height": "height", "age": "age",
    "voice": "voice", "skin": "skin", "hands": "hands", "hand": "hands",
}

CLOTHING = {
    "coat", "tailcoat", "jacket", "waistcoat", "shirt", "dress", "gown", "cloak",
    "hat", "cap", "boots", "boot", "shoes", "gloves", "glove", "scarf",
    "trousers", "breeches", "apron", "uniform",
}

INJURY = {
    "wound", "scar", "bandage", "bruise", "limp", "cut", "burn", "injury",
    "sling", "crutch", "stitches",
}

OBJECTS = {
    "watch", "ring", "notebook", "journal", "letter", "lantern", "candle", "coin",
    "key", "pipe", "cane", "umbrella", "bottle", "book", "knife", "hammer", "wire",
    "disc", "coil", "plate", "galvanometer", "battery", "lamp", "glass", "rod",
    "magnet", "flask", "instrument", "telescope", "map", "photograph",
}

PLACES = {
    "laboratory", "lab", "bench", "study", "library", "workshop", "office",
    "kitchen", "cellar", "attic", "hall", "parlour", "parlor", "garden", "street",
    "church", "river", "window", "doorway", "door", "staircase", "stairs",
    "fireside", "hearth", "table", "shelf", "counter",
}

TIMES = {
    "dawn", "morning", "noon", "midday", "afternoon", "dusk", "evening", "night",
    "midnight",
}

COLOURS = {
    "black", "white", "grey", "gray", "brown", "red", "blue", "green", "amber",
    "gold", "golden", "silver", "dark", "pale", "thin", "gaunt", "tall", "short",
    "broad", "stooped", "young", "old", "grey-haired", "white-haired",
}

COLOURED_NOUN = re.compile(
    r"\b(?P<adj>" + "|".join(sorted(COLOURS)) + r")\s+(?P<noun>"
    r"hair|eyes|eye|beard|moustache|mustache|coat|tailcoat|jacket|waistcoat|"
    r"shirt|dress|gown|cloak|hat|cap|boots|boot|shoes|gloves|scarf|trousers|"
    r"breeches|scar|bandage)\b", re.I)

DECADES = ("teens", "twenties", "thirties", "forties", "fifties", "sixties",
           "seventies", "eighties", "nineties")

# -- lexical retrieval -----------------------------------------------------

STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "if", "of", "to", "in", "on", "at",
    "by", "for", "with", "from", "as", "is", "was", "were", "are", "be", "been",
    "being", "it", "its", "this", "that", "these", "those", "he", "she", "his",
    "her", "him", "hers", "they", "them", "their", "we", "our", "you", "your",
    "i", "me", "my", "not", "no", "so", "then", "than", "into", "over", "under",
    "up", "down", "out", "off", "again", "still", "very", "just", "there", "here",
    "which", "who", "whom", "what", "when", "where", "while", "had", "has",
    "have", "do", "does", "did", "will", "would", "can", "could", "should",
}

TOKEN = re.compile(r"[a-z0-9][a-z0-9'-]*")
SENTENCE = re.compile(r"[^.!?]+[.!?]*")
PRONOUN = re.compile(r"\b(?:he|his|him|she|her|hers)\b", re.I)
KNOWLEDGE = re.compile(
    r"\b(knew|knows|known|learned|learns|learnt|realised|realized|understood|"
    r"believes|believed|suspects|suspected|was unaware|did not know|didn't know)\b",
    re.I)

POSSESSIVE = re.compile(
    r"\b(?:his|her|the man's|the woman's|[A-Z][a-z]+'s)\s+"
    r"(?P<adj>[A-Za-z][A-Za-z-]*)\s+"
    r"(?P<noun>hair|eyes|eye|beard|moustache|mustache|face|build|frame|skin|"
    r"voice|hands|hand|coat|tailcoat|jacket|waistcoat|shirt|dress|gown|cloak|"
    r"hat|cap|boots|boot|shoes|gloves|glove|scarf|trousers|breeches|apron|"
    r"wound|scar|bandage|bruise|limp|injury|sling|crutch)\b", re.I)

POSSESSIVE_IS = re.compile(
    r"\b(?:his|her|[A-Z][a-z]+'s)\s+"
    r"(?P<noun>hair|eyes|eye|beard|moustache|mustache|face|build|frame|skin|"
    r"voice|hands|hand|coat|tailcoat|jacket|waistcoat|shirt|dress|gown|cloak|"
    r"hat|cap|boots|boot|shoes|gloves|scarf|trousers|breeches|wound|scar|"
    r"bandage|injury)\s+(?:is|was|are|were|looked|looks|seemed|seems)\s+"
    r"(?P<value>[^.;,]+)", re.I)

HAVE = re.compile(
    r"\b(?:has|had|wears|wore|wearing|carries|carried|holding|holds|held|"
    r"dressed in)\s+(?P<value>[^.;]+?)(?=\s+(?:and|but|then)\b|\s*[.;]|$)", re.I)

INJURY_NOUN = re.compile(
    r"\b(?:his|her|a|an|[A-Z][a-z]+'s)\s+"
    r"(?P<noun>scar|wound|bandage|bruise|limp|injury|sling|crutch|stitches)\b",
    re.I)

POSSESSED_OBJECT = re.compile(
    r"\b(?:his|her)\s+(?P<noun>" + "|".join(sorted(OBJECTS)) + r")\b", re.I)

BUILD = re.compile(
    r"\b(?P<adj>tall|short|broad|thin|gaunt|stooped|heavy|slight)\s+"
    r"(?:man|woman|figure|build|frame)\b", re.I)

DECADE = re.compile(rf"\bin (?:his|her) ({'|'.join(DECADES)})\b", re.I)
TIME_WORD = re.compile(r"\b(" + "|".join(sorted(TIMES)) + r")\b", re.I)
PLACE = re.compile(
    r"\b(?:in|at|inside|outside|near|towards?|into|through|across)\s+the\s+"
    r"(?P<place>" + "|".join(sorted(PLACES)) + r")\b", re.I)
PROP = re.compile(
    r"\bthe\s+(?P<obj>[a-z][a-z-]*)\s+"
    r"(?:is|was|lies|lay|sits|sat|stands|stood)\s+"
    r"(?P<prep>on|in|at|beside|under|next to)\s+the\s+(?P<place>[a-z][a-z-]*)\b",
    re.I)


# -- small helpers ---------------------------------------------------------

def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _digest(*parts: str) -> str:
    raw = "|".join(str(p) for p in parts).encode("utf-8", errors="replace")
    return hashlib.sha1(raw).hexdigest()[:12]


def _clean(text: str, limit: int = MAX_VALUE) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip(" \t\r\n.,;:—-")[:limit]


def _cap(text: str) -> str:
    text = str(text or "")
    return text[:1].upper() + text[1:]


def _sentences(text: str):
    """(sentence, start, end) triples. Splitting is naive on purpose: abbreviations
    cost a split, never a missed sentence."""
    for match in SENTENCE.finditer(text or ""):
        raw = match.group(0)
        lead = len(raw) - len(raw.lstrip())
        body = raw.strip()
        if len(body) >= 3:
            yield body, match.start() + lead, match.start() + lead + len(body)


def _group_for(phrase: str) -> tuple[str, str] | None:
    """(kind, attribute) for a noun phrase, or None if it names nothing durable."""
    words = [w.lower() for w in TOKEN.findall(phrase or "")]
    for word in words:
        if word in ATTRIBUTES:
            return "attribute", ATTRIBUTES[word]
        if word in CLOTHING:
            return "attribute", "clothing"
        if word in INJURY:
            return "attribute", "injury"
        if word in OBJECTS:
            return "possession", "possession"
    return None


def _facts_in_sentence(sentence: str, characters: list[str],
                       default_subject: str) -> list[dict]:
    """Every rule that fires on one sentence. Provenance is added by `extract`."""
    text = (sentence or "").strip()
    if len(text) < 3:
        return []

    named = [c for c in characters if re.search(rf"\b{re.escape(c)}\b", text, re.I)]
    subject = named[0] if named else (default_subject if PRONOUN.search(text) else None)
    facts: list[dict] = []

    def add(kind: str, who: str, attribute: str, value: str, statement: str) -> None:
        value = _clean(value)
        if not value:
            return
        facts.append({"kind": kind, "subject": who, "attribute": attribute,
                      "value": value, "statement": _cap(_clean(statement, 200))})

    # Who is in the scene.
    for name in named:
        add("presence", name, "presence", "present", f"{name} is present.")

    # Time of day belongs to the scene, whoever is in it.
    for match in TIME_WORD.finditer(text):
        word = match.group(1).lower()
        add("time", "scene", "time", word, f"The scene is at {word}.")

    # Where a prop is: also a scene fact, not a person's.
    for match in PROP.finditer(text):
        obj = match.group("obj").lower()
        if obj not in OBJECTS:
            continue
        prep = match.group("prep").lower()
        place = match.group("place").lower()
        add("prop", f"the {obj}", "location", f"{prep} the {place}",
            f"The {obj} is {prep} the {place}.")

    if subject is None:
        # Scene-only facts still matter; they just have no person to attach to.
        for match in PLACE.finditer(text):
            place = match.group("place").lower()
            preposition = match.group(0).split()[0].lower()
            add("location", "scene", "location", f"{preposition} the {place}",
                f"The scene is {preposition} the {place}.")
        return facts

    # Age stated the way books state it.
    for match in DECADE.finditer(text):
        decade = match.group(1).lower()
        add("attribute", subject, "age", f"in his {decade}",
            f"{subject} — age: in his {decade}.")

    # "a tall man", "a slight figure".
    for match in BUILD.finditer(text):
        adjective = match.group("adj").lower()
        add("attribute", subject, "build", adjective,
            f"{subject} — build: {adjective}.")

    # "a scar", "a limp": an injury the character carries.
    for match in INJURY_NOUN.finditer(text):
        noun = match.group("noun").lower()
        add("attribute", subject, "injury", noun, f"{subject} — injury: {noun}.")

    # "his watch", "her lantern": a possession without a description.
    for match in POSSESSED_OBJECT.finditer(text):
        phrase = match.group(0).lower()
        add("possession", subject, "possession", phrase,
            f"{subject} — possession: {phrase}.")

    # "his black hair", "Faraday's grey coat".
    for match in POSSESSIVE.finditer(text):
        adjective = match.group("adj").lower()
        noun = match.group("noun").lower()
        if noun in ATTRIBUTES:
            attribute = ATTRIBUTES[noun]
        elif noun in CLOTHING:
            attribute = "clothing"
        elif noun in INJURY:
            attribute = "injury"
        else:
            continue
        add("attribute", subject, attribute, adjective,
            f"{subject} — {attribute}: {adjective}.")

    # "his coat was black", "Faraday's hair is grey".
    for match in POSSESSIVE_IS.finditer(text):
        noun = match.group("noun").lower()
        value = match.group("value")
        if noun in ATTRIBUTES:
            attribute = ATTRIBUTES[noun]
        elif noun in CLOTHING:
            attribute = "clothing"
        elif noun in INJURY:
            attribute = "injury"
        else:
            continue
        add("attribute", subject, attribute, value,
            f"{subject} — {attribute}: {_clean(value)}.")

    # "wears a black tailcoat", "carries a brass watch", "has a scar".
    for match in HAVE.finditer(text):
        phrase = match.group("value")
        group = _group_for(phrase)
        if group is None:
            continue
        kind, attribute = group
        add(kind, subject, attribute, phrase, f"{subject} — {attribute}: {_clean(phrase)}.")

    # A bare colour on a durable noun: "black hair", but only with a known owner.
    for match in COLOURED_NOUN.finditer(text):
        adjective = match.group("adj").lower()
        noun = match.group("noun").lower()
        if noun in ATTRIBUTES:
            attribute = ATTRIBUTES[noun]
        elif noun in CLOTHING:
            attribute = "clothing"
        else:
            attribute = "injury"
        add("attribute", subject, attribute, adjective,
            f"{subject} — {attribute}: {adjective}.")

    # Where the scene happens.
    for match in PLACE.finditer(text):
        place = match.group("place").lower()
        preposition = match.group(0).split()[0].lower()
        add("location", subject, "location", f"{preposition} the {place}",
            f"{subject} is {preposition} the {place}.")

    # What someone knows.
    for match in KNOWLEDGE.finditer(text):
        clause = _clean(text[match.end():], 120)
        if clause:
            add("knowledge", subject, "knowledge", clause, text)

    return facts


def extract(shots: list[dict], *, chapter: str, part: str = "",
            characters: list[str] | None = None,
            default_subject: str = "the character") -> list[dict]:
    """Durable facts from one part's shots, with provenance and stable ids.

    Units are read in order — narration, scene, then each beat — so a fact first
    stated in the prose keeps the prose as its source and later restatements do not
    move it. Within a part a fact appears once; the id is a digest of its content,
    so re-extraction over unchanged shots is byte-identical.
    """
    characters = [c.strip() for c in (characters or []) if str(c).strip()]
    default_subject = characters[0] if characters else default_subject
    found: dict[str, dict] = {}

    for shot in sorted(shots, key=lambda s: int(s.get("i", 0))):
        try:
            shot_i = int(shot.get("i", 0))
        except (TypeError, ValueError):
            continue
        units: list[tuple[str, int, str]] = []
        narration = str(shot.get("narration") or "").strip()
        scene = str(shot.get("scene") or "").strip()
        if narration:
            units.append(("narration", 0, narration))
        if scene:
            units.append(("scene", 0, scene))
        for k, beat in enumerate(shot.get("beats") or []):
            text = str(beat or "").strip()
            if text:
                units.append(("beat", k, text))

        for field, beat_index, text in units:
            for sentence, start, end in _sentences(text):
                for fact in _facts_in_sentence(sentence, characters, default_subject):
                    key = _digest(chapter, fact["kind"], fact["subject"],
                                  fact["attribute"], fact["value"])
                    if key in found:
                        continue
                    fact["id"] = key
                    fact["provenance"] = {
                        "chapter": chapter, "part": part, "shot": shot_i,
                        "beat": beat_index, "field": field,
                        "span": sentence, "start": start, "end": end,
                    }
                    found[key] = fact

    return sorted(found.values(), key=lambda f: (
        f["provenance"]["shot"], f["provenance"]["beat"], f["provenance"]["start"],
        f["kind"], f["subject"]))


# -- lexical retrieval (BM25, no model, no dependency) ----------------------

K1, B = 1.5, 0.75


def tokens(text: str) -> list[str]:
    return [t for t in TOKEN.findall(str(text or "").lower())
            if t not in STOPWORDS and len(t) > 1]


def _searchable(fact: dict) -> str:
    return " ".join(str(fact.get(k, "")) for k in
                    ("kind", "subject", "attribute", "value", "statement"))


class Index:
    """A BM25 index over fact texts. Rebuilt from the ledger; no state on disk."""

    def __init__(self, facts: list[dict]):
        self.facts = list(facts)
        self.docs = [tokens(_searchable(f)) for f in self.facts]
        self.length = sum(len(doc) for doc in self.docs) / max(1, len(self.docs))
        self.frequency: Counter = Counter()
        for doc in self.docs:
            self.frequency.update(set(doc))

    def search(self, query: str, limit: int = DEFAULT_RETRIEVAL) -> list[tuple[float, dict]]:
        if not self.facts:
            return []
        terms = tokens(query)
        scores: dict[int, float] = defaultdict(float)
        total = len(self.docs)
        for term in terms:
            seen = self.frequency.get(term)
            if not seen:
                continue
            idf = math.log(1 + (total - seen + 0.5) / (seen + 0.5))
            for index, doc in enumerate(self.docs):
                count = doc.count(term)
                if not count:
                    continue
                length = len(doc) or 1
                denominator = count + K1 * (1 - B + B * length / (self.length or 1))
                scores[index] += idf * count * (K1 + 1) / denominator
        ranked = sorted(scores.items(), key=lambda kv: (-kv[1], self.facts[kv[0]]["id"]))
        return [(score, self.facts[index]) for index, score in ranked[:limit]]


def order_key(parts: list[dict]) -> dict[str, tuple[int, int]]:
    """part id -> (chapter position, first paragraph). `parts` is project order."""
    chapters: dict[str, int] = {}
    order: dict[str, tuple[int, int]] = {}
    for part in parts or []:
        chapter = str(part.get("chapter") or "")
        if chapter not in chapters:
            chapters[chapter] = len(chapters)
        try:
            first = int(part.get("from", 0))
        except (TypeError, ValueError):
            first = 0
        order[str(part.get("id") or "")] = (chapters[chapter], first)
    return order


def _position(fact: dict, order: dict[str, tuple[int, int]]) -> tuple[int, int, int, int]:
    provenance = fact.get("provenance") or {}
    chapter_pos, first = order.get(str(provenance.get("part") or ""), (10 ** 6, 0))
    try:
        shot = int(provenance.get("shot", 0))
    except (TypeError, ValueError):
        shot = 0
    try:
        beat = int(provenance.get("beat", 0))
    except (TypeError, ValueError):
        beat = 0
    return (chapter_pos, first, shot, beat)


DURABLE_KINDS = ("attribute", "possession", "knowledge")


def retrieve(beat_text: str, facts: list[dict], *,
             position: tuple[int, int, int, int],
             order: dict[str, tuple[int, int]],
             limit: int = DEFAULT_RETRIEVAL) -> list[tuple[float, dict]]:
    """The most relevant facts established strictly before this beat.

    Only earlier parts, or earlier beats of this part, are candidates: a beat can
    contradict what came before it, never itself. BM25 alone ranks a bare "Faraday is
    present" above "Faraday — hair: black" whenever the beat merely names him, so a
    character's durable facts (attributes, possessions, injuries, knowledge) are
    admitted first when the beat names that character, and BM25 fills the rest of the
    window. Deterministic: the durable block is ordered by fact id.
    """
    prior = [f for f in facts if _position(f, order) < position]
    if not prior:
        return []
    terms = set(tokens(beat_text))
    durable_ids = {f.get("id") for f in prior
                   if f.get("kind") in DURABLE_KINDS
                   and set(tokens(f.get("subject", ""))) & terms}
    ranked = Index(prior).search(beat_text, limit=len(prior))
    durable = [pair for pair in ranked if pair[1].get("id") in durable_ids]
    others = [pair for pair in ranked if pair[1].get("id") not in durable_ids]
    keep = min(len(durable), max(1, limit // 2))
    return (durable[:keep] + others[:limit - keep])[:limit]


# -- judgement through the existing Qwen lane -------------------------------

SYSTEM = (
    "You are the continuity editor on a film adapted from a book. You are given one "
    "beat of the film (the words that will be drawn) and a numbered list of facts "
    "already established in earlier chapters or earlier beats, each with its source.\n"
    "Report only a real contradiction: something in the beat that cannot be true at "
    "the same time as the established fact. A new detail, a refinement, a change the "
    "story itself shows happening, or something merely left unsaid is NOT a "
    "contradiction — do not report it.\n"
    "For each contradiction reply with an object:\n"
    '  {"fact": <number of the contradicted fact>, "severity": "high|medium|low", '
    '"span": "<the words in the beat that conflict>", '
    '"explanation": "<one sentence a person can act on>"}\n'
    "Severity: high when a viewer would see the error on screen (hair, clothing, a "
    "prop in the wrong place, a person present who cannot be), medium when it is a "
    "detail that needs attention, low when it is ambiguous.\n"
    "Reply ONLY with a JSON array. Reply [] when nothing contradicts."
)


def fact_line(number: int, fact: dict) -> str:
    provenance = fact.get("provenance") or {}
    shot = int(provenance.get("shot", 0) or 0)
    beat = int(provenance.get("beat", 0) or 0)
    return (f'{number}. [{provenance.get("chapter", "?")} s{shot:02d} b{beat}] '
            f'{fact.get("statement", "")}')


def messages(beat_text: str, facts: list[dict]) -> list[dict]:
    listing = "\n".join(fact_line(i + 1, fact) for i, fact in enumerate(facts))
    return [{"role": "system", "content": SYSTEM},
            {"role": "user", "content":
             f"Established facts:\n{listing}\n\nNew beat:\n{beat_text}\n\nFindings JSON now."}]


def _resolve_fact(item: dict, facts: list[dict]) -> dict | None:
    raw = item.get("fact", item.get("fact_id", item.get("id")))
    if isinstance(raw, dict):
        raw = raw.get("id")
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int) or (isinstance(raw, str) and raw.strip().isdigit()):
        index = int(raw) - 1
        return facts[index] if 0 <= index < len(facts) else None
    if isinstance(raw, str):
        return next((f for f in facts if f.get("id") == raw.strip()), None)
    return None


def parse_findings(text: str, facts: list[dict]) -> list[dict]:
    """Model output -> findings, or [] for anything malformed.

    Every failure mode lands on the empty list: no array, broken JSON, an object
    instead of an array, an unknown fact number, a missing explanation. A checker
    that crashes the job because the model rambled is worse than one that stays
    quiet, and the raw reply stays in the job log.
    """
    if not isinstance(text, str) or not text.strip():
        return []
    cleaned = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    start, end = cleaned.find("["), cleaned.rfind("]")
    if start == -1 or end < start:
        start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end < start:
        return []
    try:
        payload = json.loads(cleaned[start:end + 1])
    except ValueError:
        return []
    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list):
        return []

    findings, seen = [], set()
    for item in payload:
        if not isinstance(item, dict):
            continue
        fact = _resolve_fact(item, facts)
        if fact is None:
            continue
        span = _clean(item.get("span") or item.get("beat") or item.get("text") or "", 300)
        explanation = _clean(
            item.get("explanation") or item.get("reason") or item.get("detail") or "", 400)
        if not span and not explanation:
            continue
        severity = str(item.get("severity") or "").strip().lower()
        if severity not in SEVERITIES:
            severity = "medium"
        key = (fact.get("id"), span, explanation)
        if key in seen:
            continue
        seen.add(key)
        findings.append({"severity": severity, "span": span,
                         "explanation": explanation or span, "fact": fact})

    rank = {name: index for index, name in enumerate(SEVERITIES)}
    findings.sort(key=lambda f: (rank[f["severity"]], f["fact"].get("id", ""), f["span"]))
    return findings[:MAX_FINDINGS_PER_BEAT]


def judge(beat_text: str, facts: list[dict], lane, *,
          temperature: float = 0.1) -> list[dict]:
    """Ask the lane; parse defensively. `lane.chat` may raise LaneError."""
    if not facts:
        return []
    reply = lane.chat(messages(beat_text, facts), temperature=temperature, max_tokens=500)
    return parse_findings(reply, facts)


def make_findings(parsed: list[dict], *, chapter: str, part: str, shot: int,
                  beat: int, target: str) -> list[dict]:
    """Give parsed contradictions their place in the timeline and a stable id."""
    made = []
    for finding in parsed:
        fact = finding["fact"]
        provenance = fact.get("provenance") or {}
        made.append({
            "id": _digest(target, fact.get("id", ""), finding["span"],
                          finding["explanation"]),
            "severity": finding["severity"],
            "chapter": chapter, "part": part, "shot": int(shot), "beat": int(beat),
            "target": target,
            "span": finding["span"],
            "explanation": finding["explanation"],
            "fact": {
                "id": fact.get("id", ""), "kind": fact.get("kind", ""),
                "subject": fact.get("subject", ""),
                "attribute": fact.get("attribute", ""),
                "value": fact.get("value", ""),
                "statement": fact.get("statement", ""),
                "provenance": {
                    "chapter": provenance.get("chapter", ""),
                    "part": provenance.get("part", ""),
                    "shot": provenance.get("shot", 0),
                    "beat": provenance.get("beat", 0),
                    "field": provenance.get("field", ""),
                    "span": provenance.get("span", ""),
                },
            },
        })
    return made


# -- project storage -------------------------------------------------------

def folder(project_dir: Path) -> Path:
    return Path(project_dir) / FOLDER


def _read(path: Path, default: dict) -> dict:
    if not path.exists():
        return default
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    return data if isinstance(data, dict) else default


def _write(path: Path, data: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    text = json.dumps(data, indent=1, ensure_ascii=False)
    for attempt in range(6):
        try:
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, path)
            return path
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(0.02 * (attempt + 1))
    return path


def load_facts(project_dir: Path) -> dict:
    path = folder(project_dir) / FACTS_NAME
    data = _read(path, {"version": VERSION, "chapters": {}})
    data.setdefault("version", VERSION)
    data.setdefault("chapters", {})
    return data


def save_facts(project_dir: Path, data: dict) -> Path:
    data["version"] = VERSION
    return _write(folder(project_dir) / FACTS_NAME, data)


def replace_part_facts(project_dir: Path, *, chapter: str, part: str,
                       facts: list[dict], workspace: str = "") -> dict:
    """Replace one part's slice of the ledger. Facts are keyed by content, so this
    never duplicates; a part re-extracted from unchanged shots produces the same
    list."""
    data = load_facts(project_dir)
    chapters = data.setdefault("chapters", {})
    entry = chapters.setdefault(chapter, {"parts": {}})
    entry.setdefault("parts", {})[part] = {
        "workspace": str(workspace or ""),
        "extracted": _now(),
        "facts": list(facts),
    }
    save_facts(project_dir, data)
    return entry["parts"][part]


def all_facts(project_dir: Path) -> list[dict]:
    facts = []
    for entry in (load_facts(project_dir).get("chapters") or {}).values():
        for part in (entry.get("parts") or {}).values():
            facts.extend(part.get("facts") or [])
    return facts


def facts_by_chapter(project_dir: Path) -> dict[str, int]:
    counts = {}
    for chapter, entry in (load_facts(project_dir).get("chapters") or {}).items():
        counts[chapter] = sum(len(p.get("facts") or [])
                              for p in (entry.get("parts") or {}).values())
    return counts


def load_findings(project_dir: Path) -> dict:
    path = folder(project_dir) / FINDINGS_NAME
    data = _read(path, {"version": VERSION, "parts": {}})
    data.setdefault("version", VERSION)
    data.setdefault("parts", {})
    return data


def save_findings(project_dir: Path, data: dict) -> Path:
    data["version"] = VERSION
    data["updated"] = _now()
    return _write(folder(project_dir) / FINDINGS_NAME, data)


def ensure_part(project_dir: Path, part_id: str, *, chapter: str,
                workspace: str = "") -> dict:
    """The part's findings entry, created without overwriting existing beats."""
    data = load_findings(project_dir)
    entry = data.setdefault("parts", {}).setdefault(part_id, {"beats": {}})
    entry.setdefault("beats", {})
    entry["chapter"] = chapter
    if workspace:
        entry["workspace"] = str(workspace)
    entry.setdefault("started", _now())
    save_findings(project_dir, data)
    return entry


def record_beat(project_dir: Path, part_id: str, target: str,
                findings: list[dict], *, error: str = "") -> dict:
    """Replace one beat's result and save immediately: a job killed mid-part loses
    at most the beat it was judging."""
    data = load_findings(project_dir)
    entry = data.setdefault("parts", {}).setdefault(part_id, {"beats": {}})
    entry.setdefault("beats", {})[target] = {
        "state": "error" if error else ("found" if findings else "clean"),
        "at": _now(),
        "error": str(error)[:400],
        "findings": list(findings),
    }
    entry["updated"] = _now()
    save_findings(project_dir, data)
    return entry["beats"][target]


def part_report(project_dir: Path, part_id: str) -> dict:
    entry = (load_findings(project_dir).get("parts") or {}).get(part_id) or {}
    beats = entry.get("beats") or {}
    findings, by_beat = [], {}
    for target in sorted(beats):
        items = beats[target].get("findings") or []
        if items:
            by_beat[target] = items
        findings.extend(items)
    rank = {name: index for index, name in enumerate(SEVERITIES)}
    findings.sort(key=lambda f: (rank.get(f.get("severity"), len(SEVERITIES)),
                                 f.get("shot", 0), f.get("beat", 0), f.get("id", "")))
    return {
        "chapter": entry.get("chapter", ""),
        "checked": len(beats),
        "errors": sum(1 for beat in beats.values() if beat.get("error")),
        "findings": findings,
        "by_beat": by_beat,
        "beats": {target: {k: v for k, v in beat.items() if k != "findings"}
                  for target, beat in beats.items()},
        "updated": entry.get("updated") or max(
            (beat.get("at", "") for beat in beats.values()), default=""),
    }


def summary(project_dir: Path) -> dict:
    facts = facts_by_chapter(project_dir)
    data = load_findings(project_dir)
    per_chapter: dict[str, int] = {}
    parts = []
    for part_id, entry in (data.get("parts") or {}).items():
        beats = entry.get("beats") or {}
        items = [f for beat in beats.values() for f in (beat.get("findings") or [])]
        chapter = entry.get("chapter", "")
        per_chapter[chapter] = per_chapter.get(chapter, 0) + len(items)
        parts.append({
            "id": part_id, "chapter": chapter, "checked": len(beats),
            "errors": sum(1 for beat in beats.values() if beat.get("error")),
            "findings": len(items), "updated": entry.get("updated", ""),
        })
    return {
        "version": VERSION,
        "facts": facts,
        "fact_total": sum(facts.values()),
        "findings": per_chapter,
        "finding_total": sum(per_chapter.values()),
        "parts": sorted(parts, key=lambda part: part["id"]),
        "updated": data.get("updated", ""),
    }
