# Changelog

Notable changes to Opsis, newest first. Versions follow the git tags
(`v0.1.1`); `known-good-*` tags are checkpoints of the `stable` branch and do not
get a heading here.

The format follows Keep a Changelog. Add an entry under `## [Unreleased]` in the
same commit as the change, then run `python tools/changelog_render.py` to refresh
the copy at the bottom of [README.md](README.md) — `tests/test_changelog.py` fails
when that copy is stale.

## [Unreleased]

### Security
- **Other websites can no longer drive Opsis.** The server only listens on this machine,
  but any page open in a browser could still send it a form post (stop the worker, queue
  renders, re-plan parts), and a page on a DNS name rebound to 127.0.0.1 could read the
  answers. Writes from another site and requests addressed to any name but this machine
  are now refused.
- **A project or job id can no longer point outside its folder.** On Windows a backslash or
  drive in the id (`..%5C..%5Cx`) walked out of `projects/`, so a delete could remove a
  folder elsewhere. Such ids are now "no such project"/"no such job", and deleting a
  missing project answers 404 instead of a server error.
- **Importing a link can no longer be bounced onto this machine.** Redirects are followed
  one hop at a time and each hop is checked before it is requested, and the download stops
  at 20 MB instead of after it.
  The request goes to the address that was checked, so a DNS name cannot answer
  "public" to the check and "this machine" to the download.
- **An EPUB can no longer inflate without limit.** Members are capped at 32 MB and a book at
  256 MB inflated, checked before reading. Uploads stop reading at 64 MB, and extraction
  no longer stalls the server while it runs.
- A heading pattern that is not a valid regex is now a 422 with the reason, not a server
  error, and patterns are capped at 200 characters. Part and chapter labels are escaped
  in the project view.

### Fixed
- **The last beat of a shot no longer takes the time of two.** Cutting a shot into beats
  asked for one cut too many and threw the last away, so the extra cut fell mid-line and
  the final beat ran long: a 30 s shot with three beats split 10 / 5 / 15.6 s instead of
  about 10 / 10 / 10.6 s, and the long last beat was slowed or ping-ponged to fit. The
  timeline shows the corrected lengths at once; clips rendered before this fix were made
  for the old lengths, so re-render a beat to get a clip of the right length.
- **A shot whose narration has not been rendered yet plans without ffmpeg.** A missing
  WAV now means "no pauses, no length" straight away instead of running ffmpeg on a file
  that is not there.
- **A short beat no longer shortens every beat rendered after it in the same job.** Each
  beat's clip length was capped at the length of the beat before it, so a region whose
  first beat wanted 3 s rendered every following beat at 3 s too (49 frames instead of up
  to 97). Each beat is now sized against the model's own limit. Regions rendered in one
  job before this fix may hold clips that are too short; re-render them.
- **Regenerate now draws something new.** Without a seed named in the job, every motion
  render of a beat used the same seed (42 plus the beat number) and every keyframe render
  used 42, so regenerating with the same keyframe and wording redrew the same picture.
  Each render now gets a fresh seed. A motion take records its seed so it can be repeated;
  a keyframe job's seed is in its log. A seed of 0 is now honoured instead of being
  treated as "none".
- **The timeline's "fits / slowed / ping-pong" note now describes the clip the film will
  use.** It was worked out from the first render of a beat even after you chose another
  take, and it ignored `edits.json`. It now follows the current take (or the original clip
  when that take's file is gone, as assembling does), applies a trim first, and shows a
  handling set in `edits.json`, including "holds its last frame" for a freeze.
- **Cancelling a job can no longer be lost to the worker picking it up.** A cancel that
  landed in the instant the worker was starting the job was overwritten with "running",
  and the job ran anyway. A cancel now leaves a mark nothing overwrites: the worker checks
  it before starting, while running and when finishing, so a cancelled job stays cancelled.
- **Jobs from different films now run oldest first.** The worker took the first queued job
  of the first film in alphabetical order, so a busy film whose name sorted early could
  keep every other film waiting. It now always takes the job that was queued earliest.
- **A finished render can no longer be dropped, or wipe a beat's other takes, because
  Windows briefly held `takes.json`.** While the app was reading the file, the worker
  recording a new take could fail outright. If the read inside an update was the one
  blocked, the file was treated as empty and every take of the part was overwritten.
  Saving now waits out a short hold, and an update that cannot read the file stops
  instead of saving over it. Two updates arriving at the same moment also no longer
  crash on the lock between them.
- **Editing a shot's beats while the Director or narration works on the same part no
  longer loses one of the changes.** The beat editor, the Director and narration each
  loaded, changed and saved the whole shot list on their own, so whichever saved last
  undid the others. The Director held its copy through minutes of model calls, so a beat
  you fixed by hand in that time was silently replaced. All three now change the shot
  list one at a time on its latest contents. A shot you edit while the Director works
  keeps your edit, and the Director reports it as skipped.
- **Re-splitting a book can no longer point a part's work at different text.** Parts are
  numbered by position, so after a re-plan or re-segment the same part number could cover
  other paragraphs, and an attached workspace went with the number. The safety check
  looked in a folder Opsis never creates, so it never stopped anything. Re-plan and
  re-segment now refuse while any part has a workspace attached. Forced, they keep each
  workspace on the part that covers the same paragraphs and detach the rest; detached
  folders are listed in the project and left untouched on disk.
- **A Project Gutenberg book now starts at the book.** The header, licence and footer
  around the text were imported as paragraphs, so the first part of the film was the
  licence. Only the text between Gutenberg's START and END markers is kept now; other
  books are unchanged. Projects already imported keep their text: import the book again
  to drop the boilerplate.
- **A busy worker no longer flickers to "offline".** The worker rewrites its
  heartbeat every few seconds, and on Windows reading it at that exact moment failed, so
  the status briefly said no worker was running. The read is now retried.
- **Two changes at once no longer undo each other.** Edits to one project (its look, a
  workspace, re-segmenting) now take turns instead of the second save overwriting the
  first, and the worker adding a take while you switch takes keeps both changes.
  `project.json`, `takes.json` and `shots.json` are written through per-writer temp files.
- **An interrupted re-voice no longer leaves the timeline wrong.** Each shot's new length
  is written to `shots.json` as soon as its narration is saved, instead of once at the end,
  so a run that dies halfway no longer leaves new audio beside old timings for good.
- **Crossfades no longer shorten a shot's picture.** Each beat boundary used to eat three
  frames, so later beats started early and the picture ended before the narration; beats
  now overlap by the crossfade instead.
- **Cancel now stops the work, not just the queue entry.** Cancelling a keyframe, voice or
  assemble job kills its process (and anything it started) within a second; cancelling a
  motion job takes the render out of ComfyUI and no longer makes the finished beat the
  current take. A child process that hangs is stopped after six hours (`params.timeout`
  overrides it) instead of holding the worker forever, and a Comfy render that times out
  is interrupted rather than left on the GPU.
- **A first-person novel is no longer split at every "I know."** Short lines beginning
  with "I" and a lowercase word were taken for roman-numeral chapter headings, which cut
  the book into chapters titled by sentences and dropped those lines from the text.
- **EPUB chapters with spaces or `../` in their links are no longer skipped**, and RTF
  files no longer carry font names and formatting numbers into the text.
- **A director reply that is empty or not a list of strings is retried, not a crash**, and
  a blank subject no longer raises an error.
- Subtitle times round to the millisecond instead of truncating, and a cue can no longer
  end before it starts. An empty `--seeds` is refused before the image model loads.
- **A crashed or killed worker no longer leaves a job "working" forever.** A job still
  marked running when the worker starts is now marked failed with the reason, Ctrl-C
  mid-job records the job as failed, and a stale stop request no longer makes a freshly
  started worker exit at once.
- **One failed file write no longer stops the worker or strands a job.** The app and the
  worker each write job records through their own temp file; a failed write while claiming
  gives the claim back instead of leaving the job queued but unclaimable; a cancel that
  lands just as the worker picks a job up now wins; and a bad loop iteration is logged and
  retried instead of ending the worker.
- **A storyboard lane that fails to start is stopped, not left holding the GPU.** If
  llama-server never answers it is killed, and if it exits early the error says so at once.
- **A half-written shot clip is never mistaken for a finished one.** Assemble writes every
  clip and the film to a `.part` file and moves it into place only when ffmpeg succeeds, so
  a failed or killed run cannot leave a truncated clip that the next run keeps as fresh.
- **Assemble works when the data folder has an apostrophe or accents in it** (a Windows
  user name such as O'Brien or José). The concat lists are escaped and written as UTF-8.
- **Ping-pong extension works.** The ffmpeg command was always refused, so a short take
  played short; a take longer than its beat is now cut to the beat instead of pushing the
  shot's later beats off their narration pauses; and re-rendering a keyframe re-cuts the
  shot that shows it.
- **A take whose file is missing no longer breaks the timeline.** If `takes.json` pointed
  a beat at a take whose clip was deleted or never written, reading the part's timeline
  failed with a `TypeError`. That beat now shows its take with no duration.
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
- **The README is rebuilt.** It now says what works today and what is not done yet
  (narration has never run on the GPU, storyboarding a part is new), how a book moves
  through storyboard, keyframes, motion, narration and assembly, and how Opsis is built
  with Claude Code, tests and CI.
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
- **Documentation rewritten for a public repository.** The README is now a landing page:
  what Opsis does, the pipeline with each model's licence, measured status, install from
  source, known limits and related projects. `docs/INSTALL.md` installs from a clone with
  `uv` (a `uv` venv has no `pip`, so the old `python -m pip` lines failed), lists every
  `config.json` path key and says the defaults are the author's layout. Job logs are
  documented where they really are (`<project>\jobs\`), the architecture diagram shows
  port 8189, `docs/models.md` records the `blocks_to_swap` default of 30 and the missing
  Chatterbox licence record, and `CONTRIBUTING.md` says how outside issues and pull
  requests are handled.
- **Opsis runs ComfyUI on port 8189, not 8188.** Something else on this machine kills
  whatever holds 8188 (the FaradayFilm scripts do it by design, to free a stale
  listener), which killed two of our renders mid-flight with `TerminateProcess` and no
  traceback. The port is `paths.comfy_url` in `config.json` if you want it elsewhere.

### Removed
- **The Wan 2.2 TI2V-5B motion route.** It was measured on the 16 GB card and rejected
  (about 62 s per step against A14B's 15, and a higher memory peak), and nothing used it.
  A job that still asks for `model: ti2v5b` now fails with a clear message instead of
  rendering; A14B is the one motion model.
- **The action word on a bundle.** `attach` sat on every card and said what the whole card
  already does; the tooltip names it, an attached part is marked by an accent edge, and
  clicking a bare bundle opens Setup with the workspace field waiting.
- **Duplicated counts in the project header** — the topbar already carries chapters,
  paragraphs and parts.

### Added
- **Storyboard a part.** A part with no shots now has a "Storyboard this part" button.
  The storyboard model gets a plain brief and the passage as numbered sentences; it
  decides where each shot starts and ends and writes its scene, camera move and beats.
  The narration is copied exactly from the book (paragraph numbers, references and
  footnotes are not read out), and each shot is checked: every sentence once, in order,
  40 to 90 spoken words, two or three beats. A storyboard that breaks the brief gets one
  correction; if it still breaks it, the job fails and says so rather than writing it.
  The writer is the local lane by default, or Claude for a project that opts in
  (`"storyboard": {"writer": "claude"}`; the passage is sent to Anthropic, and the
  `anthropic` package from `requirements-claude.txt` is needed). Claude needs no
  graphics card, so it does not stop a render. A first storyboard puts the part's
  workspace inside the project; a part that already has shots is left alone unless the
  job is forced, and then the old file is backed up.
- **A part's workspace can live inside the project.** Attaching a workspace now offers
  "Copy into the project" (on by default): the folder is copied to
  `<project>/parts/<part>/` and the part points at the copy, so moving or deleting the
  original no longer breaks the film. The original is only read, never changed. A part
  already attached from elsewhere can be copied in later the same way. Both are refused
  while a job for that part is queued or running. Deleting the project deletes its copies.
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

- **Stale facts in the docs are corrected.** The version the app reports is 0.1.1, the tag it
  shipped as (it still said 0.1.0); INSTALL, ARCHITECTURE and STATUS give today's 610 tests
  instead of 428; and the measurement line in models.md no longer names a ROCm version that
  could not be confirmed ("7.14" was the 7.14 GB peak from the same table).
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
