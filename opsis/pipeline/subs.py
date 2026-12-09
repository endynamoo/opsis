# Opsis pipeline - subtitle cue writing (vendored from FaradayFilm).
# 2-line cues, semicolon-aware sentence splitting.
import re


def ts(x):
    """SRT time. Rounded to the millisecond on the whole value, so 1.9996 s is
    00:00:02,000 (never ,1000) and 1.001 s is ,001 rather than a float's ,000."""
    total = max(0, int(round(float(x) * 1000)))
    sec, ms = divmod(total, 1000)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def wrap_lines(text, width=42):
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width and cur:
            lines.append(cur); cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return "\n".join(lines)


def split_units(txt):
    """Hard splits after . ? ! ; : followed by space — Faraday's prose is mostly
    semicolon-chains, so semicolons are the main cut points."""
    parts, cur = [], ""
    for m in re.finditer(r".*?(?:[.?!;:]\s+|\Z)", txt, re.S):
        seg = m.group(0)
        if not seg.strip():
            continue
        if cur and len(cur) + len(seg) > 84:
            parts.append(cur.strip()); cur = seg
        else:
            cur = (cur + " " + seg).strip() if cur else seg
    if cur:
        parts.append(cur.strip())
    return [p for p in parts if p]


def hard_wrap_long(part, width=78):
    out = []
    while len(part) > width:
        cut = part.rfind(" ", 0, width)
        if cut < width // 2:
            cut = width
        out.append(part[:cut].strip())
        part = part[cut:].strip()
    if part:
        out.append(part)
    return out


def comma_split(part, width=72):
    """Split a punctuation-free long run at commas nearest the width budget."""
    parts = re.split(r"(?<=,)\s+", part)
    out, cur = [], ""
    for p in parts:
        if cur and len(cur) + len(p) + 1 > width:
            out.append(cur); cur = p
        else:
            cur = f"{cur} {p}".strip() if cur else p
    if cur:
        out.append(cur)
    return out


def enforce_min_dur(chunks, span, floor=1.2):
    """Merge any cue whose char-share time is < floor into its longer neighbour."""
    chunks = list(chunks)
    while len(chunks) > 1:
        total = sum(len(x) + 1 for x in chunks)
        durs = [span * (len(x) + 1) / total for x in chunks]
        short = [i for i, d in enumerate(durs) if d < floor]
        if not short:
            return chunks
        i = min(short, key=lambda k: durs[k])
        if i == 0:
            j = 1
        elif i == len(chunks) - 1:
            j = i - 1
        else:
            j = i - 1 if durs[i - 1] >= durs[i + 1] else i + 1
        lo, hi = min(i, j), max(i, j)
        chunks[lo:hi + 1] = [chunks[lo] + " " + chunks[hi]]
    return chunks


def _too_long(c, max_lines):
    return len(wrap_lines(c).splitlines()) > max_lines


def _resplit(c):
    """Cut one oversized cue: commas first, then hard spaces; each piece < 70 chars."""
    parts = comma_split(c, width=70) if "," in c else hard_wrap_long(c, width=70)
    out = []
    for p in parts:
        out += _resplit(p) if _too_long(p, 2) and ("," in p or len(p) > 70) else [p]
    return out


def layout(txt, span, floor=1.2):
    """Final cue list: every cue <= 2 wrapped lines and >= floor seconds."""
    units = [c for p in split_units(txt) for c in hard_wrap_long(p)]
    chunks = [c for u in units for c in (_resplit(u) if _too_long(u, 2) else [u])]
    chunks = [c for c in chunks if c]
    for _ in range(10):
        merged = enforce_min_dur(chunks, span, floor)
        fixed = [c for u in merged for c in (_resplit(u) if _too_long(u, 2) else [u])]
        if fixed == chunks:
            return fixed
        chunks = fixed
    return chunks


def write_srt(cues, path):
    """cues: list of (start, end, text). Time-proportional sub-cues, max 2 lines."""
    n = 0
    with open(path, "w", encoding="utf-8") as f:
        for a, b, txt in cues:
            chunks = layout(txt, b - a)
            span = b - a
            total = sum(len(x) + 1 for x in chunks)
            c0 = 0.0
            for j, ch in enumerate(chunks):
                c1 = span * sum(len(x) + 1 for x in chunks[:j + 1]) / total
                n += 1
                start = a + c0
                # The small gap keeps cues from touching, but never past the start.
                end = max(start, a + c1 - 0.02)
                f.write(f"{n}\n{ts(start)} --> {ts(end)}\n{wrap_lines(ch)}\n\n")
                c0 = c1
    return n
