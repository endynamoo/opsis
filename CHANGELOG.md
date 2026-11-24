# Changelog

Notable changes to Opsis, newest first. Versions follow the git tags
(`v0.1.1`); `known-good-*` tags are checkpoints of the `stable` branch and do not
get a heading here.

The format follows Keep a Changelog. Add an entry under `## [Unreleased]` in the
same commit as the change, then run `python tools/changelog_render.py` to refresh
the copy at the bottom of [README.md](README.md) — `tests/test_changelog.py` fails
when that copy is stale.

## [Unreleased]

### Fixed
- **Renders could die with no explanation, and the cause was ours.** ComfyUI was being
  terminated by cleanup code whose filter matched the shell that ran it, and by a
  supervisor that counted one server twice (a virtualenv's `python.exe` restarts the base
  interpreter with the same command line) and so reaped the parent of the server it meant
  to keep. Kills are now aimed: never this process or its parents, and a reap keeps the
  whole family of the pid it is told to keep. A death is reported with the exit code and
  the last log lines in the job.
- **Opening `web/index.html` from disk now explains itself.** That page has no server
  behind it, so nothing loads and no clip plays - which reads as a broken app. It says
  so, gives the address that works, and names the scheduled task that serves it.
- **One click to open the app.** `scripts/install_shortcut.ps1` puts *Opsis* on the
  desktop and in the start menu; it starts the server task if needed, then opens the
  app. Double-clicking `index.html` was the natural thing to try, and it was the wrong
  thing to try.

### Changed
- **The front door is one thing.** Opening Opsis is now a single drop target — "Drop a book ·
  PDF · EPUB · DOCX · a scan · text · a link" — with the name, part size, paste and link fields
  folded away underneath and the films moved to the rail, where they already were. Nothing to
  fill in before the first book.
- **Reviewing takes walks the part.** Pictures has `‹ beat 2 of 59 · shot 1 ›` and arrow / J K
  keys, so you can go through all 59 beats instead of opening one and closing it again.
- **The rail can be put away**, with `«` in its header or `[`, and comes back with `»` in
  the topbar; the choice is remembered. Its scrollbar is gone too: the rail still scrolls,
  but a panel that shows a scrollbar and one that does not looked like two different controls.
- **One chapter at a time.** 191 page bundles in one scroll was a wall; the stage now carries
  a strip of the six chapters and shows only the chosen chapter's bundles (28 instead of 191),
  and the rail lists chapters with counts, expanding just the open one. Both follow you: open
  a part and its chapter is selected everywhere.
- **The Takes tab is part of the app now.** It used to be the review page embedded in the
  cockpit, so the window showed a second header, a second stylesheet and a second
  scrollbar - it read as a different application. The tab now has the shot rail and one row
  per beat with that beat's takes as tiles: the current one is ringed, clicking a tile makes
  it current, and a tile with no duration shows a dash rather than nothing. The review
  screen still exists on its own URL for a wall of the whole part.
- **Opsis runs ComfyUI on port 8189, not 8188.** Something else on this machine kills
  whatever holds 8188 (the FaradayFilm scripts do it by design, to free a stale
  listener), which killed two of our renders mid-flight with `TerminateProcess` and no
  traceback. The port is `paths.comfy_url` in `config.json` if you want it elsewhere.

### Removed
- **The action word on a bundle.** `attach` sat on every card and said what the whole card
  already does; the tooltip names it, an attached part is marked by an accent edge, and
  clicking a bare bundle opens Setup with the workspace field waiting.
- **Duplicated counts in the project header** — the topbar already carries chapters,
  paragraphs and parts.

### Added
- **The board carries pictures.** Each part tile leads with a 320×180 still of the frame
  that part opens on (its first keyframe, or a frame of its first take), made on the CPU and
  cached until the source changes. A tile also carries its take count and a progress bar
  along the bottom of the frame. Parts with nothing filmed show ruled paper instead of a
  broken image, so an empty part reads as a page waiting, not an error.
- **A simple mode: the board.** Opening a film now lands on a board of part tiles — the page
  number, how many pages sit behind it, the line you would read, and how much of it is filmed
  (`54/59 shots`, with a coloured edge). Six chapter tiles above it carry their own progress,
  and only twelve parts show at a time, so 191 parts never appear as a wall. Clicking a tile
  opens **Words → Pictures → Film** for that part, with the takes you can click to swap. A
  "fix something" door opens the full cockpit on that part, because a board is a front door,
  not a repair shop.
- **A part is a bundle of pages, not a range of numerals.** `¶105–117` told you nothing
  about what was inside it; each part now draws as a stack of sheets whose front page shows
  the paragraph you would actually read and whose `+12` says how many pages sit behind it.
  The page number is the one you land on. Same card in the rail and in the project view,
  which is now chapters as shelves instead of a table.
- **Scene transport.** Above the picture: `Prev scene`, `Play`, `Stop`, `Next scene`.
  Moving to the next scene jumps to that shot's first beat and starts playing it, so
  watching the cut no longer means clicking beat by beat. Keyboard: `n` next scene,
  `b` previous, `s` stop, space play/pause.
- **Play and stop on the Film tab**, next to the assembled film.
- **Engine status in the window.** One pill answers "is it doing anything?": *Working*
  (with the job kind, how many targets, elapsed minutes and the queue depth), *Idle ·
  loaded*, *Idle · unloaded*, *Error* with the failure's own message, or *Worker
  offline*. Everything behind it is measured - the worker heartbeat, the ports the
  model servers actually listen on, and the job record - never inferred from a clock.
  Clicking the pill opens the detail sheet: worker process, each model and its port,
  queue depth, the job in hand.
- **The heartbeat ticks during a job.** It used to be written only when a job was
  claimed and when it finished, so a healthy worker rendering for ten minutes read as
  *offline* for ten minutes - the one thing you cannot learn to trust in a long batch.
- **Focus tabs.** The cockpit is Story / Timeline / Takes / Film, one job per
  screen, instead of a timeline, a player, a take sheet, a job strip and an editable
  beat list arguing for the same space.
- **One worker per machine.** A second worker is refused by an OS-held lock: with
  hotswap on, two workers used to fight over the card, and one job's "make room"
  stopped the server another job was rendering on.
- **Manual directing.** Any shot's beats can now be typed by hand in the details
  pane, with the previous shots.json archived exactly as an automatic rewrite
  would leave it. No model is loaded, so it works on a machine that cannot hold
  a second one.
- **Hotswap.** Only the model a job needs stays on the card: text jobs get the
  storyboard lane alone, motion gets ComfyUI alone, and keyframes and voice clear
  both. The storyboard lane is also stopped when a text job ends - measured, it
  holds 4.9 GB, not the 1.5 GB the code assumed.
- **Drag to mark a region.** Press on a beat and drag across the timeline to mark a
  range; the Regenerate button says how many beats it will cover. Clicking still
  selects one beat, and `,` / `.` still step.

### Changed
- **A quieter cockpit at the desktop window size.** The header is one line (back, title,
  what this part is) and the separate worker pill is gone because the engine pill
  already answers that. The Timeline toolbar is one Regenerate control with a kind
  selector; rewriting beats moved to Story, where the words are, and assembling stays
  on Film. Six identical job chips became one line: the last job, how long ago it
  ended, and how many beats still have no clip.
- **The timeline is always on screen.** A tall player used to squeeze the beat lane to
  two pixels at 568x574. The lane keeps its height now, shot boundaries are drawn on
  it, and the player takes only the room left over.
- **Numbers say what they mean.** "6.1 s clip for 8.8 s; slowed to fit" instead of
  "x1.44 slow", "6:53" instead of "412.8s", and an engine failure reads
  "motion failed 17 min ago" instead of a job id.
- **The take sheet is on demand.** Landing on Timeline used to open it every time and
  scrim the stage; a beat's `takes` button opens it now, and Esc closes it.
- **One type scale.** 11.5 / 12.5 / 14 / 18 replaces ten ad-hoc sizes. Continuity
  findings no longer colour every beat in the timeline - they are a count on the Story
  button and the selected beat's detail.

### Fixed
- **An old failed render no longer keeps the engine red.** Job records are finished
  with "ended", but the engine read "finished" and "updated", so a failure never aged
  out and the pill read *Error* for hours. It now expires after 30 minutes like the
  rest of the state.
- **A part that will not open says so.** A failed timeline fetch used to leave the
  launcher or the previous cockpit on screen; the window now shows the part, the
  error, and no tabs.


- **A review screen for the clips you just rendered.** The cockpit's *Review takes*
  link opens `/review` for that part: every beat grouped by shot, every take that
  exists in `takes.json` or `motion/`, a player for each, and one click to make a
  take the one the film uses. No filesystem paths in the page; a part with no clips
  says so instead of showing an empty screen.
- **Continuity checking.** *Check continuity* reads a part's beats, pulls out what earlier
  chapters established — who is present, how they look, what they wear or carry, where a
  prop is, time of day, what someone knows — and flags the beats that contradict it. Each
  finding names the conflict, its severity and the earlier beat it came from; clicking the
  source selects that beat in the timeline. Findings never block an assemble or a render.
  The fact ledger lives in the project (`continuity/facts.json`), so re-running a part
  costs one model pass over its beats and never duplicates what it already knows.
- The first clip rendered end to end through Opsis's own path: one beat, Q3_K_M,
  49 frames, 4 steps, 7.1 GB peak, 4.2 minutes, and a take recorded with the settings
  that produced it.
- **A Director that rewrites beats.** Select shots, press *Rewrite beats*, and a local
  model rewrites them so each beat names the character and the action is his — no more
  camera directions on a lone body part. The previous `shots.json` is archived first, a
  shot it cannot fix keeps the beats it had, and the job says which shots it refused.
- **Keyframes on a 2.4 GB quantised model.** The keyframe pass now loads the klein q4
  GGUF (2.43 GB on disk, ~5 GB peak, ~8 s per frame at 832x464 on four steps)
  instead of the 14.9 GB bf16 weights that hung this machine; --gguf picks the
  route and the job record says which one ran.
- **A second motion model: Wan 2.2 TI2V-5B.** One transformer instead of a
  high/low pair, loaded from a 3.2 GB GGUF through Comfy's own nodes; a job asks
  for it with model: ti2v5b. The graph checks the node classes it needs before
  submitting, so a missing custom node reads as a sentence.
- **The look is editable in the app.** Who is in the film, the identity paragraph and the
  style live on the project and are used by keyframes, motion and the Director; the
  panel says so where you type.

### Removed

- Wan 2.2 TI2V-5B is **not** the default and is not recommended: measured at 62 s per
  step against ~15 s for A14B at the same size on this card, and 9.8 GB peak against
  7.1. The code path stays for a card where its kernels are faster.

### Changed

- A job cancelled while it is running now stays cancelled, instead of being recorded as
  done or failed when the executor returns.

- The motion prompt is composed so the action belongs to the character rather than to the scene.
- The Director keeps the beats inside the film's palette and keeps his face visible.
- Motion defaults to the Q3_K_M quant, the one the render path was proven on.

### Fixed

- **ComfyUI no longer disappears in the middle of a render without a word.** A motion
  job used to die with "Comfy stopped answering" and nothing to explain it. The worker
  now keeps exactly one ComfyUI: it takes over the one already running, clears away any
  leftover copies, waits for the server to actually answer before submitting, and writes
  the exit code and the last log lines into the job when it goes. If something else
  (the storyboard lane, a keyframe render) is holding the card, the job stops at once
  and names what is holding it instead of starting a render that cannot fit.
- A render whose ComfyUI disappears now says "Comfy stopped answering" instead of
  surfacing a raw connection error.
- Comfy starts without blocking the request, its checkout is found, and the heartbeat is retried.
- Starting the worker no longer leaves stale copies running: an old worker keeps the
  modules it loaded, so Comfy reports every node as cached and "renders" in 0.01 s.

### Tests

- Motion tests run against their own fake Comfy checkout; the test client moved to httpx2.

## [0.1.1] - 2026-11-17

### Changed

- Dependency refresh: fastapi, pillow, pypdfium2 and python-multipart.

## [0.1.0] - 2026-11-17

### Added

- Ingest for PDF, EPUB, DOCX, RTF, HTML and URLs, with Windows OCR and a text-layer fallback.
- Segmentation and parts, the HTTP API, the launcher UI and the window entry point.
- Project store, config and health endpoints, and the subprocess guard.
- Workspace adoption, a read-only timeline, and the cockpit UI with its details pane.
- Take store: `takes.json` honoured by assemble, with the take sheet in the pane.
- Job model and a worker outside the app, region jobs from the timeline, worker liveness in the cockpit.
- M4 renderers: parameterised A14B graph, Comfy lifecycle, keyframe and narration scripts, and a motion executor that registers takes.
- Model stack, quant ladder, machine sizing and licence provenance in the docs.
- Branch ladder (`main`, `testing`, `stable`) with known-good tags and CI on all three.
- Issue templates, CONTRIBUTING, agent rules and dependabot.

### Fixed

- Job writes are serialised and the atomic replace is retried — concurrent claims hit WinError 5 on Windows.
- Ingest keeps a short text layer when no OCR backend exists.
