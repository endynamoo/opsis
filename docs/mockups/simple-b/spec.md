# Simple mode B — one reel

## What the user sees, in order

1. A drop screen: **Drop the book**, one line of formats, one quiet link for pasted text or a URL.
   No title, author, part size or path — the file is the whole input.
2. While it reads: one line and a two-pixel bar, "191 parts · 22 scenes in this part". Nothing to
   click.
3. The reel: 22 scene cards in film order, one per shot — a 16:9 still, its first line, its length,
   one action. **Play** if a take exists, **Render** if none does, a percentage while rendering. The
   active card carries the amber edge.
4. Takes live in the card: "4 takes" opens a row of stills; click one to swap the big frame.
5. The footer: the film's state (6:53 · 111 MB · 5 beats without a clip) and one button, **Build the
   film**. Drop, scroll, play or render, build.

## What is deleted from the current app

The Films/Parts rail and projects list; the Story / Timeline / Takes / Film tabs; the timeline, beat
blocks and playhead; the details pane; the continuity sheet; the engine pill; every Setup field
(title, author, part size, workspace attach, look); the nowbar transport; the takes grid; the review
screen; the job list. Nothing that enumerates parts survives.

## How you get around with 22 scenes and 191 parts

The reel is the map: 22 rows, scroll, `J`/`K`; the visible card is already active. Parts exist only in
the breadcrumb — `‹ Front matter · 1 of 191 ›` — one press per part, `Shift`+arrow per chapter.
Reopening returns to the last card in the last part. A part is 13 paragraphs; nobody browses parts.

## What breaks if we ship only this

- **One bad beat is unreachable.** A beat cannot be seen, scrubbed, re-timed or rendered alone — the
  daily job today.
- **No text edit, no failure detail.** A render that dies leaves a card stopped at 4% saying nothing.
- **Bulk work is one click per scene**; the 41-second and 9-second shots cost the same.
- **Pre-rendered workspaces vanish with Setup**, so the Faraday batch on disk is unreachable.
- **Narration, keyframes, region re-render and continuity have no surface.**
- **A bad OCR read or wrong title cannot be repaired** — dropping a file is the only project
  creation, and it accepts everything silently.
- **One film at a time**, by design.

## What to keep from the current build

Ingest and OCR; the chapter/part model and this part's 22 shots and 59 beats; the takes store and an
assemble that honours the current take; the job queue and the worker outside the app (the reel only
shows its state); skip-if-exists; "no clip" as a still with a camera move; the film player behind
Build; engine state as one dim word in the footer.
