"""The review screen: every take of every beat, playable.

Server-rendered on purpose. It is one read-only pass over a part workspace, so
the browser gets finished HTML with no second fetch and no filesystem path in
it. Switching a take posts to the same `/takes/current` endpoint the cockpit
uses; this module never writes to disk.

The take listing comes from `workspace.read_timeline`, so `takes.json`, the
bare `mNN_K.mp4` and the implicit "one take" case all behave exactly as they do
in the cockpit. Files in `motion/` that `takes.json` does not record are listed
too, because a clip that rendered is worth watching even before it is recorded.
"""
from __future__ import annotations

import html
import re
from pathlib import Path
from urllib.parse import urlencode

TAKE_FILE = re.compile(r"^m(?P<shot>\d{2})_(?P<beat>\d+)(?:_t(?P<n>\d+))?\.mp4$")


def _esc(value) -> str:
    return html.escape(str(value), quote=True)


def _secs(value) -> str:
    return f"{float(value):.2f} s"


def media_url(pid: str, part_id: str, rel: str) -> str:
    return "/api/media?" + urlencode({"pid": pid, "part_id": part_id, "rel": rel})


def _duration(take: dict, beat: dict) -> str:
    secs = take.get("secs")
    if isinstance(secs, (int, float)):
        return _secs(secs)
    if take.get("index") == beat.get("current_take") and beat.get("clip_secs") is not None:
        return _secs(beat["clip_secs"])
    return "duration not recorded"


def _unrecorded(shot: int, beat: int, motion_dir: Path,
                known: set[str]) -> list[dict]:
    """Clips in motion/ for this beat that takes.json does not name."""
    extras = []
    if not motion_dir.is_dir():
        return extras
    for path in sorted(motion_dir.iterdir()):
        match = TAKE_FILE.match(path.name)
        if not match or path.name in known:
            continue
        if int(match.group("shot")) != int(shot) or int(match.group("beat")) != int(beat):
            continue
        extras.append({
            "index": None,
            "file": path.name,
            "suffix": match.group("n"),
            "exists": path.is_file(),
            "unrecorded": True,
        })
    return extras


def takes_for(shot: int, beat: dict, motion_dir: Path) -> list[dict]:
    """Recorded takes first (their index is what the switch API takes), then
    any clip the renderer left in motion/ without a takes.json entry."""
    motion_dir = Path(motion_dir)
    listing = [dict(take) for take in beat.get("takes") or []]
    known = {take.get("file") for take in listing if take.get("file")}
    return listing + _unrecorded(shot, beat["k"], motion_dir, known)


def _take_label(take: dict) -> str:
    if take.get("unrecorded"):
        return f"take t{take['suffix']}" if take.get("suffix") else "take (original)"
    return f"take {take['index']}"


def _take_card(pid: str, part_id: str, shot: int, beat: dict, take: dict) -> str:
    current_index = beat.get("current_take", 0)
    current = take.get("index") == current_index and not take.get("unrecorded")
    missing = not take.get("exists", True)
    classes = ["rv-take"]
    if current:
        classes.append("on")
    if missing:
        classes.append("gone")
    if take.get("unrecorded"):
        classes.append("unrecorded")

    src = media_url(pid, part_id, f"motion/{take['file']}")
    flags = []
    if current:
        flags.append('<span class="pill good">current</span>')
    elif take.get("unrecorded"):
        flags.append('<span class="pill">not in takes.json</span>')
    elif missing:
        flags.append('<span class="pill bad">file missing</span>')
    else:
        flags.append(
            f'<button class="rv-use" data-take data-shot="{int(shot)}" '
            f'data-beat="{int(beat["k"])}" data-index="{int(take["index"])}">'
            f'Use this take</button>')
    if take.get("implicit"):
        flags.append('<span class="m">the only file</span>')

    return f"""
      <figure class="{' '.join(classes)}">
        <video src="{_esc(src)}" controls preload="metadata" playsinline></video>
        <figcaption>
          <span class="rv-take-name">{_esc(_take_label(take))}</span>
          <b>{_esc(_duration(take, beat))}</b>
          <span class="rv-actions">{''.join(flags)}
            <span class="rv-status"></span></span>
        </figcaption>
      </figure>"""


def _beat(pid: str, part_id: str, shot: int, beat: dict, motion_dir: Path) -> str:
    handling = beat.get("handling") or {}
    kind = "ok" if handling.get("kind") == "fits" else "warn"
    takes = takes_for(shot, beat, motion_dir)
    if takes:
        cards = "".join(_take_card(pid, part_id, shot, beat, take) for take in takes)
    else:
        cards = '<p class="empty">no takes yet — this beat has no clip in motion/</p>'
    return f"""
    <article class="rv-beat" id="s{int(shot):02d}b{int(beat['k'])}">
      <div class="rv-beat-head">
        <b>Beat {int(beat['k'])}</b>
        <span class="rv-key">s{int(shot):02d}b{int(beat['k'])}</span>
        <span class="m">wanted {_secs(beat['wanted_secs'])}</span>
        <span class="pill {kind}">{_esc(handling.get('label', '—'))}</span>
      </div>
      <p class="rv-text">{_esc(beat.get('text') or '')}</p>
      <div class="rv-takes">{cards}</div>
    </article>"""


def _shot(pid: str, part_id: str, shot: dict, motion_dir: Path) -> str:
    count = len(shot.get("beats") or [])
    beats = "".join(
        _beat(pid, part_id, shot["i"], beat, motion_dir) for beat in shot.get("beats") or [])
    return f"""
    <section class="rv-shot">
      <div class="rv-shot-head">
        <h3>Shot {int(shot['i']):02d}</h3>
        <span class="m">{_esc(shot.get('camera') or 'static')} · {count} beat{'' if count == 1 else 's'}</span>
      </div>
      {beats}
    </section>"""


def page(project, part: dict, timeline: dict | None = None, *,
         note: str | None = None) -> str:
    """The whole review page. `timeline` may be None when there is nothing to show."""
    pid = project.id
    part_id = part.get("id", "")
    chapter = part.get("chapter", "")
    title = f'{project.title} — {chapter} {part.get("label", "")}'.strip()

    if timeline is None:
        meta = "Nothing to review yet."
        shots_html = ""
        note = note or "No workspace attached to this part."
    else:
        motion_dir = Path(timeline["workspace"]) / "motion"
        shots_html = "".join(
            _shot(pid, part_id, shot, motion_dir) for shot in timeline["shots"])
        count = sum(len(takes_for(shot["i"], beat, motion_dir))
                    for shot in timeline["shots"] for beat in shot["beats"])
        meta = " · ".join([
            f'{len(timeline["shots"])} shot{"" if len(timeline["shots"]) == 1 else "s"}',
            f'{timeline["beat_count"]} beat{"" if timeline["beat_count"] == 1 else "s"}',
            f'{count} take{"" if count == 1 else "s"}',
            f'{timeline["total_secs"]:.1f} s',
        ])
        if count == 0:
            note = ("No clips yet — motion/ holds nothing for this part. "
                    "Render motion and the takes will appear here.")

    note_html = (f'<div class="rv-note">{_esc(note)}</div>' if note else "")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{_esc(title)} — review</title>
<link rel="stylesheet" href="/web/style.css">
</head>
<body>
<header class="bar">
  <div class="brand"><span class="mark">ὄ</span> Opsis <span class="rv-crumb">· review</span></div>
  <div class="health">
    <a class="pill" href="/#/p/{_esc(pid)}">project</a>
    <a class="pill" href="/#/p/{_esc(pid)}/c/{_esc(part_id)}">cockpit</a>
  </div>
</header>
<main class="single" id="review" data-pid="{_esc(pid)}" data-part="{_esc(part_id)}">
  <section class="panel wide">
    <div class="cockpit-head">
      <a class="ghost" href="/#/p/{_esc(pid)}">← project</a>
      <div>
        <h2>{_esc(title)}</h2>
        <p class="sub">{_esc(meta)}</p>
      </div>
    </div>
    {note_html}
    {shots_html}
  </section>
</main>
<script src="/web/review.js"></script>
</body>
</html>
"""
