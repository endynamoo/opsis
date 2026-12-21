# Simple mode E — the contact sheet of scenes

The home is a sheet of shots, not a shelf of parts.

## Why scenes and not parts

Round one failed in the same place three times: 191 parts, and every screen asked you
to walk them. A part is a bundle of 13 paragraphs — a unit of the file, not of the
work. The work is a shot: 22 to a part, 6–41 s, one to five takes. What happens daily
is judging shots and filling the holes, not opening parts 1 to 191 in order. So the
sheet is shots, five across, 44 at a time; a cut that runs across two parts is two
tiles away, not a page away.

## How you still see the book's structure

Three levels, none a walk:

- A chapter strip of six with part counts (Front matter 28 … V. Animal Electricity.
  154). One press changes chapter.
- Sticky dividers inside the grid — `part 60 · page 60 · 22 scenes · 6:52 · 5 without
  a take` — so the boundary stays on screen and a part is a scroll, never a screen.
- One search row: a line search, and four words you would say — all, needs a take, has
  a take, rendering — with live counts. Filtering keeps the dividers, so "the holes in
  part 61" is one click.

The bottom-left book link is the escape hatch: six chapters with filmed counts, then
"Drop another book…" to the first run. A chapter not yet storyboarded says so.

## The one action rule

A tile is a state map before it is a button: green edge, a take exists; corner badge,
how many; dimmed with "no take", a hole; a filling bottom edge and a percentage,
rendering; amber "4%", stopped.

Ticking squares selects. The footer then holds one sentence and one button: "4 scenes
selected · 0:57 of film · about 24 minutes" and **Render 4 scenes · about 24 minutes**.
With nothing selected, ⏎ picks the next four holes in film order — visibly, undoably.

Clicking a tile inspects instead of selecting: one still, the beats as a single
paragraph, the take row from B, one button — "Render another take · about 6 minutes".
Esc closes. There is no second verb on the sheet.

## What breaks

- The film has no home: 6:53 · 111 MB is text, no Play, no Build.
- Scale is loaded, not paged: part 150 costs a scroll; no jump-to-part.
- No text repair: a bad OCR read means re-ingest; beats stay read-only.
- A stopped render is "4%" with no reason, no retry, no log.
- No queue view: two tiles render anonymously; nothing says what is next.
- Small targets: a 16 px square per tile; no touch.
- No look, style, re-plan, workspace attach or continuity — as in round 1.

## What to keep from the current build

Ingest and OCR; chapter → part → 13-paragraph bundle (number plus how many more); 22
shots, 59 beats, 412 s per part; the takes store, "in film" marking, skip-if-exists;
the job queue and the worker outside the app — the sheet writes jobs and reads state;
"no clip" as a still with a move; the missing-clip count; the palette, 8 px radius,
accent #8fb7ff; 1280×720 pywebview, where only the sheet scrolls.
