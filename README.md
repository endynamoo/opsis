# Opsis

Opsis is a Windows desktop studio that turns a book into a short film. You drop in a
book; Opsis splits it into chapters and parts, storyboards each part into shots and
beats, paints a keyframe for every beat, sets it in motion, reads the narration, and cuts
the film. Every render is kept as a take, and the timeline lets you choose which take the
film uses.

<p>
  <img src="docs/mockups/assets/shot03_b0.jpg" width="32%" alt="Keyframe: Faraday holds a copper dish as a spark leaps from it">
  <img src="docs/mockups/assets/shot03_b1.jpg" width="32%" alt="Keyframe from the same shot, second beat">
  <img src="docs/mockups/assets/shot03_b2.jpg" width="32%" alt="Keyframe from the same shot, third beat">
</p>

*Three keyframes from shot 3 of the first rendered part: chapter one of Michael Faraday's*
Researches *(Project Gutenberg text), painted by FLUX.2 klein 4B. These are reduced
copies kept with the design mockups in [`docs/mockups/`](docs/mockups/).*

**ὄψις** (*opsis*) is "the spectacle", the visual element in Aristotle's list of what a
play is made of. Opsis is the sibling of [Rhapsode](https://github.com/endynamoo/rhapsode):
Rhapsode reads a book aloud, Opsis stages it.

## Status

**Pre-alpha.** The latest tag is `v0.1.1` (2026-11-17); everything merged since then is
listed under *Unreleased* in [CHANGELOG.md](CHANGELOG.md). Opsis runs on one machine:
Windows 11 with an AMD RX 9070 XT (16 GB) on ROCm. There is no installer, and no other
machine is supported yet. [docs/STATUS.md](docs/STATUS.md) is the live board.

What works today:

- **Ingest and parts.** Books come in as PDF (text layer, or scanned pages through
  Windows' built-in OCR), EPUB, DOCX, RTF, Markdown, HTML, plain text, images, pasted text
  or a link. Links to private or loopback addresses are refused. Chapters appear at once,
  split into parts of a chosen number of paragraphs (13 by default).
- **The cockpit.** Story, Timeline, Takes and Film tabs for one part. A simpler board of
  part tiles opens each part as Words, Pictures and Film.
- **Takes, jobs and the worker.** Re-renders become jobs; the worker runs them outside
  the app, and each new motion clip is recorded as a take.
- **Motion.** Wan 2.2 I2V A14B has rendered beats through Opsis's own worker on the
  16 GB card.
- **Keyframes.** FLUX.2 klein 4B has re-rendered keyframes from the q4 GGUF.
- **Assembly.** ffmpeg cuts the film as a job, using the chosen takes and re-encoding
  only the shots whose inputs changed.
- **Director and continuity.** A shot's beats can be rewritten by hand or by the Director
  job. A continuity check compares a part's beats with facts from earlier in the book; its
  findings are advice and never block a render.

What is not done:

- **Narration has never run on the GPU.** `opsis/pipeline/narration.py` is written and
  unit-tested, but it has not produced a voice track yet. It is the last unproven
  renderer.
- **Storyboarding a part from the book is new.** The "Storyboard this part" job was added
  after the last status update and is covered by tests. The part shown above was
  storyboarded by the earlier FaradayFilm scripts and attached as a workspace.
- **Clips are capped at 97 frames.** Beats longer than a clip are slowed down or
  ping-ponged to fill their time. Longer clips need a change to the motion graph.
- **No packaging (M7).** No `Opsis.exe`, no installer, and two of the render
  interpreters still live in temporary folders on the author's machine.
- **Assembly has no per-shot progress (M6).** The Film tab plays the result when the job
  ends.

## How it works

A book becomes a project. A project has chapters, a chapter has parts, and a part is the
unit that gets rendered. Each part has a workspace folder that holds its storyboard,
renders and film.

| stage | what happens | done by |
|---|---|---|
| ingest | text out of the file or link | pypdfium2, python-docx, trafilatura, BeautifulSoup, Windows.Media.Ocr |
| segment | chapters by heading detection, then parts of *N* paragraphs | `opsis/segment.py` |
| storyboard | shots, each with a scene, a camera move, narration copied from the book and two or three beats | `storyboard` job; Qwen3-4B-Instruct-2507 through `llama-server`, or Claude for a project that opts in |
| keyframes | one still per beat | FLUX.2 klein 4B |
| motion | one clip per beat, from its keyframe | Wan 2.2 I2V A14B (GGUF) with the Wan2.2-Lightning 4-step LoRA, run in ComfyUI |
| narration | one voice track per shot | Chatterbox Turbo |
| assemble | the film, from the current takes | ffmpeg |

Keyframes, motion and narration render on the local GPU. The storyboard is written by
the local model unless a project sets `"storyboard": {"writer": "claude"}`; then the
part's text is sent to Anthropic, and the optional `anthropic` package from
[`requirements-claude.txt`](requirements-claude.txt) is needed. Sources and licences of
every model are in [docs/models.md](docs/models.md).

**Shots and beats.** A part's storyboard is `shots.json`. Narration is rendered per shot,
and each shot is cut into beats at the pauses in its narration, so every beat has a
*wanted* length: the time it fills on screen.

**Takes never overwrite.** A re-render of beat `03_2` writes `m03_2_t1.mp4` next to the
original. `takes.json` records which take the film uses, so switching takes moves a
pointer, not a file.

**The timeline.** Picture, narration and script share one clock. Each beat is a block as
wide as its wanted length, hatched where it has no clip yet. Its handling says how the
clip fills that time: it fits, it is slowed, it is ping-ponged, or a still frame stands in.
`edits.json` overrides the handling per beat (slow, ping-pong, freeze) and can trim a
take. Select a span of beats and ask for new keyframes, motion or voice; each request
becomes a job.

**The worker lives outside the app.** The app never touches the GPU. It writes job files
under the project's `jobs/` folder; a separate worker, started as a scheduled task, claims
them oldest first, across every project, and runs them. Closing the window cannot kill a
render. Only the model a job needs is kept on the card. A cancel stops the job's process,
or takes the render out of ComfyUI.

The full design is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Requirements

For the app, ingest, the timeline and the tests:

- Windows 11 (the OCR, the scheduled-task worker and the process handling are
  Windows-specific)
- Python 3.12, and [uv](https://docs.astral.sh/uv/) or another way to make a virtual
  environment
- ffmpeg and ffprobe on `PATH`

For rendering, in addition:

- a 16 GB GPU (only an AMD RX 9070 XT on ROCm has been tried)
- ComfyUI, from its own checkout
- the model weights and interpreters listed in [docs/models.md](docs/models.md) and
  [docs/INSTALL.md](docs/INSTALL.md)

## Install and run

```powershell
git clone https://github.com/endynamoo/opsis.git
cd opsis
uv venv --python 3.12
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
.\launch.ps1
```

`launch.ps1` starts the server on the first free port from 8765 to 8769 and opens the
window. The same UI is served at `http://127.0.0.1:<port>/`. Drop a book on the front
page to create a project.

Renders need the worker, registered as a scheduled task:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_worker_task.ps1
```

For a one-click start, `scripts\install_server_task.ps1` registers and starts the server
as the `OpsisServer` scheduled task on port 8792, and `scripts\install_shortcut.ps1` puts
an *Opsis* shortcut on the desktop and in the Start menu. The shortcut starts that task
if it is not running, then opens the app.

Every external path (ComfyUI, the model interpreters, `llama-server`, the model files) is
a key in `%LOCALAPPDATA%\Opsis\config.json`. The defaults are the author's layout, so on
any other machine you set them yourself; `/api/health` and the window list anything
missing. Full steps: [docs/INSTALL.md](docs/INSTALL.md).

## Tests

```powershell
uv pip install --python .venv\Scripts\python.exe -r requirements-test.txt
.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
```

The suite uses stdlib `unittest` and needs no GPU, ComfyUI or models. CI runs it on
`windows-latest` for every pull request and every push to `main`, `testing` and
`stable`. OCR tests skip without the Windows OCR package, and timeline tests skip without
ffmpeg.

## Known limits

- **One machine.** Interpreter and model paths default to the author's layout, and
  nothing sets up a second machine.
- **One model on the card at a time.** On 16 GB, motion, keyframes, narration and the
  storyboard model take turns; the worker unloads one before loading the next.
- **Slow.** Motion takes minutes per beat, and a part has dozens of beats.
- **Chapter mapping can be wrong.** On the Faraday text, heading detection did not find
  the book's real chapters, so the rendered workspace was attached to a part by hand.
- **Two licence gaps are open.** The text encoder and VAE conversions used for motion
  declare no licence, and Chatterbox Turbo's licence is not yet recorded. Both are
  written up in [docs/models.md](docs/models.md).

## How it is built

Opsis is software I wanted to exist, and I built it end to end with Claude and Claude
Code. I decide what Opsis should be, what ships and when a build is promoted. Claude Code
sessions write the code, the tests and the docs.

The rules that keep that honest live in the repository:

- [AGENTS.md](AGENTS.md) holds the standing rules every session reads first: the app
  never talks to the GPU, continuity findings never block a render, user data is never
  deleted, and a change without a test run is not done.
- Each session works on its own branch, and in its own git worktree when other sessions
  are active, so parallel sessions cannot overwrite each other
  ([docs/CONCURRENCY.md](docs/CONCURRENCY.md)).
- Changes land on `main` through pull requests, and CI runs the full suite on Windows for
  every pull request.
- `main` moves to `testing` and `stable` only by fast-forward, through
  `scripts/promote.ps1`, and only by my decision ([docs/BRANCHING.md](docs/BRANCHING.md)).
- [CHANGELOG.md](CHANGELOG.md) is updated in the same commit as the change it describes.

Tests and CI decide whether a change works. Read the code before relying on it,
especially the parts that fetch links, run subprocesses or stop processes.

## Repository layout

```
app.py                 desktop window (pywebview): starts the server, opens the UI
opsis/                 the app: config, ingest, segment, store, takes, jobs, worker,
                       ComfyUI lifecycle, storyboard writers, continuity
opsis/pipeline/        render code: storyboard, director, keyframes, a14b, narration,
                       segment, segcut, subs, assemble
web/                   the UI (plain HTML, CSS and JavaScript, served by FastAPI)
tests/                 stdlib unittest; no GPU, no ComfyUI, no models
scripts/               launcher, worker and server scheduled tasks, shortcut, promotion
tools/                 licence and model audits, VRAM probe, smoke render, changelog renderer
docs/                  install, usage, architecture, status, models, licences, design
%LOCALAPPDATA%\Opsis\  config.json, projects\<slug>\, worker.json, worker.log
```

## Documentation

| | |
|---|---|
| [docs/INSTALL.md](docs/INSTALL.md) | environment, running the app and the worker, every config path |
| [docs/USAGE.md](docs/USAGE.md) | projects, workspaces, the cockpit, jobs and takes |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | modules, data model, worker, security boundaries |
| [docs/STATUS.md](docs/STATUS.md) | milestones, what has been measured, what is open |
| [docs/models.md](docs/models.md) | model stack, quantisation, measurements, licence provenance |
| [docs/licenses.md](docs/licenses.md) | Python dependency licences and the policy |
| [docs/comfy-reliability.md](docs/comfy-reliability.md) | why renders died, and how ComfyUI is supervised now |
| [docs/BRANCHING.md](docs/BRANCHING.md) | the `main` → `testing` → `stable` ladder |
| [docs/superpowers/specs/](docs/superpowers/specs/) | the original design document |
| [THIRD_PARTY.md](THIRD_PARTY.md) | third-party code and assets |

## Contributing and bugs

Bug reports are welcome. Say which branch or tag you ran, what you did, what you
expected, and paste the end of the log (`%LOCALAPPDATA%\Opsis\worker.log`, the job's
`jobs\<id>.log`, or `crash.log`). The issue templates ask for the same. Pull requests
are read; small fixes with a test have the best chance. Rendering only runs end to end on
one machine, so a rendering change may wait until it can be tried there. Details:
[CONTRIBUTING.md](CONTRIBUTING.md).

## Related projects

- [Rhapsode](https://github.com/endynamoo/rhapsode) reads PDF, EPUB and scanned pages
  aloud. Opsis's ingest, OCR and process handling were adapted from it.
- [Poiesis](https://github.com/endynamoo/poiesis) is the author's portfolio site, live at
  <https://endynamoo.github.io/poiesis/>.

## Licence

MIT, see [LICENSE](LICENSE). Model weights are not part of this repository and keep their
own licences.

<!-- CHANGELOG:BEGIN -->
## Changelog

Newest first. The full history is in [CHANGELOG.md](CHANGELOG.md); this block is generated from it by `tools/changelog_render.py`, so edit the changelog, not this copy.

### Unreleased

**Security**

- **Other websites can no longer drive Opsis.** The server only listens on this machine, but any page open in a browser could still send it a form post (stop the worker, queue renders, re-plan parts), and a page on a DNS name rebound to 127.0.0.1 could read the answers. Writes from another site and requests addressed to any name but this machine are now refused.
- **A project or job id can no longer point outside its folder.** On Windows a backslash or drive in the id (`..%5C..%5Cx`) walked out of `projects/`, so a delete could remove a folder elsewhere. Such ids are now "no such project"/"no such job", and deleting a missing project answers 404 instead of a server error.
- **Importing a link can no longer be bounced onto this machine.** Redirects are followed one hop at a time and each hop is checked before it is requested, and the download stops at 20 MB instead of after it. The request goes to the address that was checked, so a DNS name cannot answer "public" to the check and "this machine" to the download.
- **An EPUB can no longer inflate without limit.** Members are capped at 32 MB and a book at 256 MB inflated, checked before reading. Uploads stop reading at 64 MB, and extraction no longer stalls the server while it runs.
- A heading pattern that is not a valid regex is now a 422 with the reason, not a server error, and patterns are capped at 200 characters. Part and chapter labels are escaped in the project view.

### 0.1.1 - 2026-11-17

**Changed**

- Dependency refresh: fastapi, pillow, pypdfium2 and python-multipart.

*...and 92 more entries in [CHANGELOG.md](CHANGELOG.md).*

<!-- CHANGELOG:END -->
