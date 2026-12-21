# Simple mode D — the refined board

`mockup.html`, 1280×720, self-contained. Enter = primary, Esc = back. The page never scrolls; its inner areas do.

## The refinement, in one paragraph

D is A's board with round 1 folded in. A full-window drop leads to three questions —
which chapter, which range, go — then a board of part tiles under a six-chapter strip: name,
count, filmed count, the open chapter underlined. 191 parts are never on screen at once; the
strip moves between Front matter (28) and V (154), and the board opens at the first part here
with no film. A tile keeps the state model on its left edge — grey untouched, amber partial,
pulsing amber rendering, green filmed — plus "9/22 shots" and the page; the partial edge
fills to shots/22. A tile opens Words → Pictures → Film, and Pictures keeps B's take row
inside the card. A fixed "fix something · part 60" link sits bottom-left, opening one repair
screen.

## What changed from round 1 and why

- "The board is the app" became "the board is home": A's 4,600 px board and missing chapter
  jump are answered by the strip and a 12-part window, no rail.
- B's breadcrumb cost 190 presses to part 150; the strip replaces it, and B's per-scene
  interaction survives in Pictures and Repair.
- C's pacing survives as three questions, not five: what should happen to a part is on the
  board.
- The take row moved into the shot card: one click, no lost context.
- The repair door is new: all three specs admitted a bad shot had nowhere to happen.

## Where the fix door leads and why it is not a tab

One screen for the part you are on: 22 scene rows (number, first line, length, takes,
Render, Play) beside the selected scene's takes and beats, the worker line in the corner. Not
a tab: a tab is a place the app is, and leaving it needs a tab bar — the chrome the brief
deletes. The door is an exit bound to what is in front of you: its label is the part
number, and Esc returns you to the screen you left. A tab advertises a mode; a door answers
"this one is wrong".

## What still breaks

- One film is one part; nothing assembles the six chapters into one cut.
- The strip shows 78 of 154 but not where the gaps are; paging and "first unfilmed"
  help.
- Repair is per part; work queued elsewhere is a line, not a queue you can cancel.
- Look, identity, style, part size and re-planning stay deleted, so a bad OCR pass has no
  repair.
- Costs are flat three hours a part; nothing reads the worker.
- Words is read-only: a wrong beat can be seen, not rewritten.
- 154 parts page thirteen times.

## What to keep from the current build

The part model — chapter, part, 13 paragraphs, one page plus the bundle — and the real
previews; 22 shots, 59 beats, 412 s; the takes store with the film's take marked; assembling
from that take, missing clips held as stills; the worker outside the app with its progress
events; skip-if-exists; the palette, the accent `#8fb7ff`, 1280×720.
