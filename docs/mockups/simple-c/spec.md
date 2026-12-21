# Simple mode #C — one question per screen

`mockup.html` (1280×720, self-contained). Enter presses the primary button; Esc goes back. Only tiles are clickable; the answer is already chosen.

## The five steps

1. **Drop the book.** The whole window is the drop target; the only button is "Choose a file…". Formats sit in one dim line. No title, author, part-size, paste or link fields.
2. **Which chapter?** Six tiles: name and part count (Front matter 28 … V. Animal Electricity 154). V is preselected because the book is there.
3. **Which part?** Four per row, eight on screen: part number, page, "13 more", first line. Part 60 is preselected with its real preview ("Whilst the wire is subject to either volta-electric…").
4. **What should happen to this part?** Three tiles — Render the words (about 18 minutes), Render the pictures (about 3 hours), Build the film (about 4 minutes). The button repeats the chosen tile.
5. **Watch.** One progress line (62%, scene 4 of 22), a strip with four finished thumbnails and two queued. "Watch" opens the film: 6:53, 111 MB, five beats with no clip. "Watch again" replays.

## What is deleted from the current app

The rail, Films/Parts tabs, Story/Timeline/Takes/Film toggle, engine pill, project list, the New-film form (title, author, paragraphs-per-part, paste text, fetch link), Setup details, workspace attach, director fields, part re-planning, takes rail, shot list, beat editor, timeline, queue table, model and log readouts.

## Why one question at a time is faster for a non-expert

The user never has to learn the app's structure. Each screen holds one decision, already answered, and one safe place to press. Nothing needs configuring before the first film, and no number needs interpreting beyond the cost of a click, so the honest path — Enter five times — finishes a part. Choices look like the book (chapter names, page numbers, first lines), not internal units such as shots and beats.

## What breaks if we ship only this

A power user loses every correction. They cannot re-render one bad shot, choose between takes, rewrite a beat, drop a shot or reorder anything; a five-beat gap only appears once the film is built. They cannot render one part while editing another, or queue several, because there is no queue. They cannot jump from part 60 to part 150 — back is the only move, so the book is walked linearly and the 154-part chapter becomes 154 identical screens. They cannot change the 13-paragraph part size, re-plan a badly segmented chapter, attach an existing workspace, tune the look, or read engine state when a render stalls.

## What to keep from the current build

The part model (chapter → part → 13 paragraphs, one page number plus a bundle), the real preview text, the per-part film with its true duration and size, the GPU worker's queue and progress events, the missing-clip handling that holds the last frame, the dark palette and single accent, and the 1280×720 pywebview shell.
