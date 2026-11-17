# Opsis — book-to-film studio (design)

2026-11-17 · status: draft for review

## Intent

Opsis turns a book into a watchable film. You hand it a digital file — PDF, EPUB,
DOCX/RTF/MD/HTML/TXT, an OCR'd scan, or text you paste or fetch from a link — and
it segments the book into chapters, storyboards each chapter into shots and
beats, renders those beats, and then lets you work the film on a timeline:
scrub, judge a beat, keep the take you like, mark a region and re-render *that*,
then assemble.

It is the sibling of Rhapsode. Rhapsode speaks a book aloud; Opsis stages it.
They share patterns — Python 3.12, FastAPI, a plain web UI in a pywebview window,
Inno Setup packaging, stdlib `unittest`, a spawn guard, CI on windows-latest — and
no code, so each stays small enough to hold in your head.

The reason Opsis exists: the FaradayFilm pipeline already produces good artifacts
(shots.json, keyframe PNGs, narration WAVs, 6-second motion clips, an assembled
mp4), but the only way to judge and fix them is a file browser plus a log tail.
Two facts from this week make that concrete: a night batch died twice silently
because nothing was watching it, and 9 of 61 beats are shorter than the beat they
sit in, so assemble stretches or ping-pongs them and you have to know that to
judge whether it looks right.

## Goals

1. **Ingest anything readable.** One drop target for file, folder-of-images (OCR),
   pasted text, or a URL. Text out, chapters in, no manual conversion.
2. **A chapter cockpit.** Timeline with picture, voice and script on one clock;
   a details pane with the takes for the selected beat and their real numbers
   (length vs. what the beat wants, handling, seed, tier).
3. **Region-scoped regeneration.** Mark a range, ask for keyframes / motion /
   voice / re-cut. Old takes are kept, never overwritten.
4. **Watching is a screen, not a log.** Job queue with per-region state, worker
   liveness, and "GPU busy" visible in the app.
5. **Survive the window closing.** Renders live in a worker outside the app.

## Non-goals (v1)

- A general NLE. No arbitrary clip rearranging, no free-form trim in v1; the beat
  is the editing unit, marks snap to beats.
- A new effect engine. Effects are the ones the pipeline already has: camera
  zoompan fallback, slow-motion, ping-pong extension, cross-fade, subtitle burn.
- A voice/translation studio beyond re-running narration per shot.
- Multi-user, cloud, accounts, sharing.
- macOS/Linux. Windows first, same as Rhapsode.

## Anti-goals (would make this a failure even if it runs)

- The app becomes a second place where GPU jobs can die unseen.
- A take you rejected reappears in the film because assemble read a stale file.
- Judging a beat requires opening the file system or a terminal.
- The design puts the GPU in the UI process, so a hung render freezes the window.

## How it works

### 1. Ingest → project

A project is a folder: `%LOCALAPPDATA%\Opsis\projects\<slug>\`

```
project.json        id, title, author, source, created, chapters[]
source/             original file, extracted.txt, drop of images for OCR
chapters/ch01/      workspace in the pipeline's own layout
```

Chapter workspaces keep the pipeline layout exactly as it is today, because every
existing CLI must keep working on them:

```
shots.json   frames/shotNN_bK.png   audio/shotNN.wav
motion/mNN_K.mp4 or mNN_K_tN.mp4   takes.json   edits.json
jobs/        *.json job specs + status
ch01.mp4     the assembled film
```

Text extraction reuses Rhapsode's proven Windows path rather than being rewritten:
`murmur/extract.py` (PDF/EPUB/DOCX/RTF/MD/HTML/TXT) and `murmur/ocr.py` (Apple
Vision → Windows.Media.Ocr via `winsdk` → Tesseract), adapted into
`opsis/ingest.py` + `opsis/ocr.py`. All subprocess spawning goes through one
`opsis/proc.py` guard, mirroring Rhapsode's, so a windowed build never flashes a
console.

Segmentation is `pipeline/segment.py` as a subprocess: Gutenberg heading regex
when the source looks like Project Gutenberg, a heading heuristic ("Chapter N",
all-caps, short standalone lines) otherwise, single chapter as the fallback. The
result is `chapters.json` — the same file the pipeline already consumes.

Ingest then asks **how many paragraphs make a part**, defaulting to 13 (the only
size that has produced a finished chapter: 13 paragraphs → 22 shots → ~12 minutes).
The answer is stored on the project and is a control in the UI, not a one-off: the
project view shows every part, and changing the number re-plans the split
immediately, with a warning only for parts that already have rendered artifacts.

Scans and images go through on-device OCR in v1 — the Windows `Windows.Media.Ocr`
path through `winsdk` that Rhapsode already uses, so no models are downloaded and
no GPU is involved.

### 2. Chapter cockpit

Left rail: chapters, then shots with their beat counts. Centre: player, then the
timeline. Right: a collapsible details pane.

Timeline lanes, one clock:

- **motion** — one block per beat, thumbnail from the clip, amber outline when the
  beat is selected, red when the clip is shorter than the beat wants.
- **voice** — narration waveform for the shot.
- **text** — the script band, one segment per shot, so a mark can be read.

The details pane holds what was chosen in the mockups: the take sheet (grid of
takes for the selected beat, current one ringed, duration and handling under each),
then the selected take's numbers, then the beat's prompt and camera, then the file.
It collapses to a 46 px rail that keeps the beat's essentials visible, and it
remembers per-selection state.

Marking: drag on the ruler or on a lane; the mark snaps to beat edges. The action
bar above the timeline offers Regenerate (keyframes / motion / voice), re-cut, and
Set take. Keyboard: `1`–`9` set the current take, space plays, `,`/`.` step frames,
`R` re-renders the selection.

### 3. Takes

A beat can have several rendered candidates. Naming follows what
`run_chapter.py --takes N` already does: `mNN_K_t0.mp4`, `mNN_K_t1.mp4`, …

`takes.json` (new, per chapter) records the set and the choice:

```json
{ "03_2": { "current": 1,
            "takes": [ {"file":"m03_2_t0.mp4","seed":42,"secs":6.08,"created":"2026-11-17T13:12:00","params":{"tier":"fast","frames":97}},
                       {"file":"m03_2_t1.mp4","seed":61,"secs":7.71,"created":"2026-11-17T09:41:00","params":{"tier":"fast","frames":97}} ] } }
```

Rules: `takes.json` wins over `mNN_K.mp4`; a bare `mNN_K.mp4` is treated as take 0
when no `takes.json` exists (so today's Faraday chapter opens unchanged); deleting a
take never deletes the current one silently — the pane makes you pick first.

`edits.json` holds per-beat editorial overrides that `assemble.py` honours:
`{"03_2": {"handling": "auto|slow|pingpong|freeze", "trim": [0.4, 5.9]}}`. Default is
`auto` — today's behaviour (≤1.9× slow-mo, otherwise ping-pong).

### 4. Jobs and the worker

The app never initialises a model, never touches Comfy, never holds a GPU context.

`jobs/<id>.json` is written by the server; `worker.py` executes it:

```json
{ "id":"k3f9", "kind":"motion", "target":{"chapter":"ch01","shot":3,"beat":2},
  "params":{"tier":"fast","frames":97,"seed":61}, "state":"queued",
  "log":"jobs/k3f9.log", "created":"…", "started":null, "ended":null }
```

The worker runs one job at a time, starts Comfy on 8188 only while it needs it
(`--disable-dynamic-vram`, as the pipeline requires), stops the Qwen lane when the
vision models need the VRAM, and writes state transitions into the job file. The app
polls `/api/jobs`, and each region on the timeline shows queued / rendering / done.

Launch channel: the worker is started through a scheduled task (`schtasks /Create
/IT`), which is the only launch we have proven survives the editor closing or the
session being torn down. If the worker is not alive the cockpit says so and offers
Start worker; it never fails silently.

### 5. Assemble

Assemble stays `assemble.py`, driven from the cockpit with the chapter's motion
directory plus `takes.json` and `edits.json`. Re-cutting after a single region
change re-encodes only the affected shot; the eventual full rebuild is still one
subprocess and one pass.

## Constraints carried over

- Windowed Python (pywebview/pyinstaller `console=False`) leaves `stdout`/`stderr`
  as `None`; the entry point installs a devnull stdio guard before third-party
  imports, or the server thread dies silently.
- `.ps1` files are ASCII-only (PowerShell 5.1 reads BOM-less UTF-8 as ANSI).
- Tests are stdlib `unittest`, plus a guard test that fails if anything outside
  `opsis/proc.py` spawns a subprocess.
- No test may require a GPU or a running Comfy. Fixtures use ffmpeg `lavfi`
  sources and synthetic `shots.json`.
- Large artifacts stay out of git; `.mp4`/`.wav`/`projects/` are ignored.

## Reuse map

| Need | Reuse |
|---|---|
| text extraction, OCR | Rhapsode `murmur/extract.py`, `murmur/ocr.py` (adapt) |
| segmentation | vendored `opsis/pipeline/segment.py` |
| storyboard, beats | vendored `shots_verbatim.py`, `beats.py` (Qwen3 lane on 8091) |
| narration | vendored `render_narration.py` (Chatterbox) |
| keyframes | vendored `render_keyframes_id.py` (klein, identity-locked) |
| motion | vendored `a14b_wrapper.py`; the worker replaces `run_chapter.py`'s loop |
| timing truth | `segcut.plan()` — the wanted length per beat |
| film | vendored `assemble.py` (+ `subs.py`) |
| packaging, CI, guards | Rhapsode `packaging/`, `.github/workflows/windows.yml`, `proc.py` |

## Pipeline ownership

**Decided: Opsis vendors the pipeline.** `opsis/pipeline/` will hold working copies
of `segment.py`, `shots_verbatim.py`, `beats.py`, `render_narration.py`,
`render_keyframes_id.py`, `a14b_wrapper.py`, `segcut.py`, `subs.py` and
`assemble.py`, adapted in three ways:

- `BASE`, the workspace layout and every interpreter path come from Opsis config
  instead of literals — the hardcoded `%TEMP%\opencode\…` venvs,
  `faraday_portrait.png` and `voices\faraday_ref.wav` all go.
- prompts, portrait and voice reference are parameters of a job, not constants.
- `assemble.py` learns `takes.json`, `edits.json` and skip-if-exists, so a re-cut
  re-encodes only the shots that changed.

`run_chapter.py` is not vendored: the worker replaces it, and the behaviour worth
keeping (hero list, 97-frame cap, skip-safe motion, 25-minute wait) is written into
the plan so nothing it knows is lost. `C:\Apps\FaradayFilm` is treated as an
artifact root that will be cleaned up, so no Opsis code may hardcode it — the
default config points there for 0.1.

## Provisioning

Every stage runs from an interpreter that already exists on this box, and two of
them live under `%TEMP%\opencode\…`:

| stage | interpreter / asset |
|---|---|
| keyframes (klein) | `%TEMP%\opencode\klein-spike\.venv` |
| narration (Chatterbox) | `%TEMP%\opencode\chatterbox-spike\.venv` |
| motion (Comfy A14B) | `C:\Apps\FaradayFilm\comfy\.venv` + ComfyUI |
| storyboard lane (Qwen3) | `C:\Apps\Llama Fork\llama-server.exe` |
| Faraday assets | `FaradayFilm\faraday_portrait.png`, `FaradayFilm\voices\…` |

**Decided: box-only for 0.1.** All of the above lives in one `paths.json` beside
the app config, every entry is health-checked, and a missing piece shows as
"not installed" in the cockpit instead of failing a job. Because two venvs are in
`%TEMP%`, M7 re-homes them under `%LOCALAPPDATA%\Opsis\runtime\` and the installer
wraps this machine's setup rather than building it. A `setup.ps1` that provisions
from scratch is explicitly out of scope until someone wants Opsis on another box.

## Look and voice

`render_keyframes_id.py` hardcodes the Faraday identity paragraph,
`render_narration.py` hardcodes `voices\faraday_ref.wav`, and `shots_verbatim.py` +
`beats.py` hardcode the 1940s-cel style and a Faraday system prompt. Ingest promises
any book, so the look has to be data.

**Decided: per project, and editable in the app.** Each project carries a reference
image, a reference voice, a style sentence and a subject line. Beyond those, the
prompts themselves are fields: the storyboard system prompt, the beat-expansion
prompt and the per-shot action template are stored in the project, edited in a
**Director** panel, and copied into every job spec, so a job always records the exact
text that produced it. Re-running a part after editing a prompt is a job like any
other, which is what makes prompt work an in-app loop rather than a code edit.

## Milestones

**M0 Skeleton (CPU only).** Repo layout, `opsis/` package, config + `paths.json`,
health check, FastAPI server with one `/api/health`, web shell, pywebview entry,
`proc.py` guard, unittest bootstrap, CI. No pipeline, no models.

**M1 Ingest → project (CPU only).** Drop a PDF/EPUB/TXT/MD/HTML, paste text, or
fetch a URL; `project.json` + `source/extracted.txt` + `chapters.json` + parts. The
project also records look and voice: reference image, reference voice, style
sentence, subject line. Tests: extraction fixtures, segmentation, project creation.
No GPU, no Comfy.

**M2 Cockpit, read-only.** Open a project (including the existing
`FaradayFilm\batch\ch01_1-13` as an adopted workspace), list chapters → parts →
shots, render the timeline from `shots.json` + `segcut.plan()` + `ffprobe`, show the
details pane for the selected beat, play the film or the clip under the playhead.
No rendering yet.

**M3 Takes.** Vendored `assemble.py` learns `takes.json`/`edits.json` and
skip-if-exists; take sheet in the pane; set current. Test that an assembled film
uses the chosen take (synthetic clips, CPU).

**M4 Jobs + worker.** Mark a region → job file → worker runs keyframes/motion/voice
→ state appears on the timeline. Worker survives app close (scheduled task). Test the
job state machine and a fake job end-to-end with a stub runner.

**M5 Director panel.** Prompts and look are fields in the app; editing them and
re-running a part (storyboard, beats, keyframes) is a job. Job specs record the exact
prompt text. This is the in-app prompt loop.

**M6 Assemble from the cockpit.** Build the film, see progress, open the result,
re-cut only affected shots.

**M7 Packaging.** `Opsis.exe` (pywebview), `Opsis-0.1.0-Setup.exe` (Inno Setup,
per-user, no UAC), version info, icon, CI green, runtime venvs re-homed out of
`%TEMP%`.

## My calls (check these)

- **Project root is `%LOCALAPPDATA%\Opsis`**, artifacts included. FaradayFilm's
  existing batch directory is adopted in place for the first project rather than
  copied, so nothing 150 MB-sized gets duplicated.
- **The beat is the editing unit** in v1. Free-form cuts come later, if at all.
- **`takes.json` beats `mNN_K.mp4`** and a missing `takes.json` means "one take",
  so today's chapter works without migration.
- **The worker is a separate process started by a scheduled task**, not a thread
  in the server, not a detached child of the window.
- **Effects are only the pipeline's existing ones**, exposed as per-beat handling
  in `edits.json`.
- **Rhapsode's extract/ocr are adapted rather than imported** as a dependency;
  the two repos stay independent.
- **The UI is plain HTML/CSS/JS** served by FastAPI, no framework, matching
  Rhapsode's `web/`.
- **The pipeline is vendored into `opsis/pipeline/`** and `C:\Apps\FaradayFilm` is
  only the artifact root for 0.1 (workspaces, ComfyUI, models) — slated for cleanup,
  so every path to it is config, never a literal in code.

## Settled at review (builder check, 2026-11-17)

- **Takes append, never renumber.** A new candidate is `mNN_K_tN.mp4` with the next
  free `N`; `takes.json.current` is the only pointer that moves. Nothing is renamed
  when you switch takes, so a file name always means the same render.
- **Keyframes are versioned too.** A re-render writes `shotNN_bK_vN.png` and the
  beat's motion is flagged *stale* (a visible badge on the timeline, never an
  automatic delete). A keyframe without a version suffix is version 0, so existing
  workspaces open unchanged.
- **Voice is shot-scoped.** `shotNN.wav` is per shot and `segcut.plan()` derives that
  shot's beat cuts from it, so re-rendering voice re-times the shot and everything
  after it. The cockpit accepts that: the timeline is always recomputed from the WAV,
  the affected shot is marked *re-planned*, and the film is marked *stale* until
  re-assembled. No attempt to pin a synthesis duration in v1.
- **A job may cover a region.** `job.target.beats` is a list (`["03_2","03_3"]`), not
  a single beat; the worker runs one subprocess per kind over the whole list where
  the CLI allows it, so marking 30 beats is not 30 model loads. Keeping an interpreter
  warm across jobs is a later optimisation, not a v1 requirement.
- **`edits.json` semantics.** `trim` is an in/out on the *take's content* before
  stretching; the beat's on-screen length always comes from the narration cut, so a
  trim can never desync audio. `freeze` holds the last frame for the full narration
  cut.
- **Assemble is a job kind**, not an HTTP request, so a long re-cut cannot time out a
  web call and its progress is visible like any other job.
- **The player plays the film, or the clip, or says why not.** If an assembled mp4
  exists and is newer than every take and edit, the playhead scrubs it. Otherwise the
  player shows the clip under the playhead and the film is badged *stale*. A light
  preview proxy is a later milestone, not M2.
- **The rendered unit is a part, not a book chapter.** `project.json` stores parts
  (paragraph ranges) — the pipeline has only ever rendered ranges (the existing
  workspace is paragraphs 1–13 of a 139-paragraph chapter). A part defaults to the
  whole chapter when the chapter is short. The left rail is chapters → parts.

## Decisions (2026-11-17)

1. **Opsis owns its pipeline.** A copy of the render scripts lives in
   `opsis/pipeline/` and evolves there. `C:\Apps\FaradayFilm` becomes the artifact
   root only — workspaces, ComfyUI and models — and is expected to be cleaned up
   later, so nothing in Opsis may assume it is permanent.
2. **Box-only for 0.1.** Paths to interpreters, ComfyUI, models and weights live in
   one config file, are health-checked, and a missing piece shows as "not
   installed" rather than a failed job.
3. **Per-project look and voice, editable in the app.** Ingest captures a reference
   image, a reference voice, a style sentence and a subject line per project; the
   prompts behind storyboard, beats and keyframes are fields you edit in the app and
   re-run from, not constants in a script.
