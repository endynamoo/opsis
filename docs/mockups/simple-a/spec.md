# Simple mode A — the board

The board is the app. One drop target, one wall of part posters, one three-step view
inside a part. No rail, no tabs, no timeline.

## What the user sees, in order

1. **Drop.** A dashed frame the size of the window: "Drop a book", the formats it takes,
   "or click to choose". Nothing else. Dropping runs one progress line ("reading page 264
   of 412") and lands on the board.
2. **Board.** Four across, twelve part posters: the paragraph you land on ("60"), "+12"
   behind it, its opening line, a 3 px left edge, "22/22 shots". The edge is the whole
   state model: grey not started, pulsing amber rendering, green ready. The header carries
   the film, the author and "111 of 191 parts filmed".
3. **Words.** 59 beats as read-only cards, four across; one button, Pictures.
4. **Pictures.** Four takes of one shot in a 2×2: the one in the film ringed, one
   alternate, two empty. The single button says what it will do and how long: "Render 2
   takes · about 12 minutes". Pressing it turns the empty tiles amber and the button
   becomes Film.
5. **Film.** One 16:9 frame, one Play, "6:53 · 111 MB · five beats play as stills". Esc
   backs out a step; Enter is the one button.

## What is deleted

Rail, side tabs, chapter strip, projects list, view toggle, transport bar, inspector,
timeline, scrubber, job line, engine pill, Setup (look, identity, style), re-plan,
workspace attach, director rewrite, continuity. Also the launcher form: title, author,
paragraphs per part, paste-text, URL. Every per-beat control: delete, keep, regenerate,
reorder. Nothing on the path asks a question.

## The three verbs

**Drop. Choose. Render.** Choose is the only navigation, Render the only job; playing the
result is not a fourth verb. A part with no clips is not an error — its beats play as
stills and the film says so.

## What breaks if we ship only this

- 191 tiles is a 4,600 px scroll with no chapter jump. Sticky chapter labels and opening
  at the first unfinished part help; reaching chapter III is still a scroll.
- No look, identity or style: every film looks the same, and a bad OCR pass has no repair.
- Rendering is per part, so a whole book is 191 decisions. The first "render all" request
  turns the board into a queue monitor.
- Four takes is not "several": no browsing across a beat, no compare view.
- The five silent beats have nowhere to be fixed; the warning is honest but terminal.

## What to keep

- Ingestion, segmentation, the preview line: the bundle (paragraph number, "+12", the line
  you would read) is the tile.
- The take model, the assembled cut, 111 MB / 6:53, the missing-clip warning.
- The worker boundary: the app writes jobs; the amber edge is the queue.
- The palette, type, radius and accent `#8fb7ff`, so this is the same product.
