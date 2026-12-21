# Simple mode F — four walls

`mockup.html`, 1280×720, self-contained. Click dives; the address or Esc comes back.

## The four levels and why they are all tiles

- **Book** — eight tiles: the last film (6:53 · 111 MB · five beats as stills), the six
  chapters with part and filmed counts, and the part on the GPU now.
- **Chapter** — part tiles: page (`p.82`), `+12`, the first line, `22/22 scenes filmed`, and
  a 22-tick strip of its scenes.
- **Part** — 22 scene tiles in film order: still, takes badge, duration, state; then the back
  tile and one bulk tile, "Render the rest · about 72 min".
- **Scene** — one 16:9 still, four take tiles that swap it, the beat text, one button:
  "Render this scene · about 6 minutes".

Dive, back and act are one click on one kind of object; only what a tile means changes.
The tile carries its own state — edge fill, takes badge, hatching when empty — so the wall is
the status report: no job list, no legend, no pill.

## Why this beats a breadcrumb

A breadcrumb is chrome about chrome: one segment per level, each a link, each a skip. It grows,
crowds the header, and says nothing about the work. Round 1 died there — A's index
was a 4,600 px scroll, B's `‹ 1 of 191 ›` moved one part per press, C had only Back.

Here the way up is the first slot of the wall: same size, material and corner as the way down.
The address is one line, one button, one level — never a skip — holding three frames at most.

## Next unfinished

The first tile in book order with no take, at any depth. Today: part 150, scene 11 — 149 parts
filmed, 150 has 9 of 22 scenes, 151–191 untouched. One press from any level, destination
printed on the button, arrival scene ringed; the scene already rendering is skipped. That
answers part 150 of 191 without a filter, search field or scroll.

## What breaks

- **A wall is not a path.** Chapter V is 154 tiles; part 122 is a scroll away. The fast route
  only reaches the next unfinished thing.
- **The top has no way up.** Book is the bottom of the stack, so the back-tile idiom starts at
  chapter level.
- **Four takes.** No compare, no scrub, no re-time; "several" is still four slots.
- **Nothing is editable.** A bad OCR line is readable in the beats and cannot be fixed.
- **No look, style, re-plan or workspace.** A badly segmented chapter cannot be split.
- **A stalled render looks like a slow one.** One hue and a percentage; no log, no retry.
- **The queue is a number.** "12 queued" in the footer, no order, no cancel.

## What to keep from the current build

The part model (chapter → 13-paragraph part, page + `+N`), the real preview line, the takes
store and current take, the per-part film at 6:53 / 111 MB with its five stills, the worker
boundary (the app writes jobs; the amber edge is the queue), missing clip as a still with a
camera move, the palette and accent `#e8ad63`, Georgia for prose, and the 1280×720 pywebview
shell.
