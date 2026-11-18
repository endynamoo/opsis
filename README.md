# Opsis

**ὄψις** — the spectacle. The visual half of drama in Aristotle's list of what a play
is made of, and the sibling of [Rhapsode](https://github.com/endynamoo/rhapsode):
Rhapsode speaks a book, Opsis stages it.

A desktop studio that turns a book into a film. Drop in a PDF, EPUB, DOCX, an OCR'd
scan or pasted text; it segments the book, splits it into parts, and then you work the
film on a timeline — scrub it, judge a take, mark a region, re-render just that
region, assemble.

![licence](https://img.shields.io/badge/licence-MIT-green)
![status](https://img.shields.io/badge/version-0.1.0--pre--alpha-orange)
![platform](https://img.shields.io/badge/platform-Windows%2011%20%C2%B7%20ROCm-6f6a5f)
[![windows](https://github.com/endynamoo/opsis/actions/workflows/windows.yml/badge.svg)](https://github.com/endynamoo/opsis/actions/workflows/windows.yml)

## What it does

- **Ingests what people actually have** — PDF (text layer *and* scanned, via Windows'
  own OCR), EPUB in spine order, DOCX, RTF, Markdown, HTML, images, pasted text, or a
  link. No conversion step, no cloud.
- **Segments and sizes the work** — heading detection finds chapters; you choose how
  many paragraphs make a *part*, and a part is the unit that gets rendered. 13 is the
  size that has produced a finished chapter (22 shots, ~12 minutes).
- **A timeline, not a log** — picture, narration waveform and script on one clock.
  Every beat is a block as wide as the beat really is, hatched where there is no clip,
  and flagged when the clip is too short for its beat.
- **Takes, kept** — a re-render never overwrites. `m03_2_t1.mp4` sits beside the
  original, `takes.json` names which one the film uses, and switching takes moves a
  pointer, not a file.
- **Region regeneration** — select a span of beats, ask for keyframes, motion or voice;
  each becomes a job. The worker runs it outside the window, and the timeline shows
  queued / running / done on the beats themselves.
- **Honest about the film** — assemble honours the chosen takes and per-beat handling
  (auto slow-mo, ping-pong, freeze, trim) and re-encodes only the shots whose inputs
  changed.
- **The GPU lives behind one door** — the app never holds a GPU context. It writes job
  files; a worker started through a scheduled task runs them, so closing the window
  cannot kill a render.

Everything is local: models, workspaces, films and the job queue are files on this
machine.

## Status

Pre-alpha, and deliberately narrow: **one Windows box, this box**, with the models and
interpreters already installed. See [docs/STATUS.md](docs/STATUS.md) for exactly what
runs today and what is waiting for the card to be free.

| area | state |
|---|---|
| ingest, segmentation, parts | works, tested |
| project store, config, health | works, tested |
| cockpit: timeline, take sheet, details pane, media | works, tested |
| takes: store, switch, assemble honours them | works, tested |
| jobs + worker outside the app, liveness | works, tested |
| assemble as a job | works, tested |
| **keyframes / motion / voice rendering** | **written, not yet run on the GPU** |

## Quick start (this machine)

```powershell
cd C:\Apps\Opsis
uv venv --python 3.12
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
.\launch.ps1
```

The window opens on the launcher. Create a project (drop a book), attach an existing
workspace to a part, and open it — the cockpit is at
`http://127.0.0.1:8765/#/p/<project>/c/<part>`.

Send renders into the background:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_worker_task.ps1
```

Stop them with `New-Item "$env:LOCALAPPDATA\Opsis\worker.stop"`.

## Where things live

```
app.py                 desktop window (pywebview); starts the server, opens the UI
opsis/                 the app: config, ingest, segment, store, takes, jobs, worker, comfy
opsis/pipeline/        vendored render code: segment, segcut, assemble, subs, a14b,
                       keyframes, narration
web/                   the UI (plain HTML/CSS/JS, served by FastAPI)
tests/                 stdlib unittest; no GPU, no Comfy
scripts/               worker launcher + scheduled-task registration
docs/                  architecture, status, usage, branching, models, licences, design
%LOCALAPPDATA%\Opsis\  config.json, projects/<slug>/, worker.json, worker.stop
```

A chapter workspace keeps the pipeline's own layout — `shots.json`, `frames/`,
`audio/`, `motion/`, `takes.json`, `edits.json`, `jobs/` — so the existing scripts and
any older workspace keep working untouched.

## Docs

| | |
|---|---|
| [docs/INSTALL.md](docs/INSTALL.md) | environment, running the app, the worker, paths |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | modules, data model, API, worker, GPU policy |
| [docs/STATUS.md](docs/STATUS.md) | what works now, what is blocked, what is next |
| [docs/USAGE.md](docs/USAGE.md) | the cockpit, keyboard, jobs, takes |
| [docs/BRANCHING.md](docs/BRANCHING.md) | the `main → testing → stable` ladder and the promote script |
| [docs/models.md](docs/models.md) | model stack, quant ladder, machine sizing, licence provenance |
| [docs/licenses.md](docs/licenses.md) | dependency licences and the policy |
| [docs/superpowers/specs/](docs/superpowers/specs/) | the design document |
| [docs/superpowers/plans/](docs/superpowers/plans/) | the implementation plan |
| [AGENTS.md](AGENTS.md) · [CONTRIBUTING.md](CONTRIBUTING.md) | agent rules · how work gets reviewed and merged |

## Licence

MIT — see [LICENSE](LICENSE). Model weights are downloaded, not bundled; every asset
must carry a declared permissive licence, tracked in
[docs/models.md](docs/models.md).

<!-- CHANGELOG:BEGIN -->
## Changelog

Newest first. The full history is in [CHANGELOG.md](CHANGELOG.md); this block is generated from it by `tools/changelog_render.py`, so edit the changelog, not this copy.

### Unreleased

**Fixed**

- **Renders could die with no explanation, and the cause was ours.** ComfyUI was being terminated by cleanup code whose filter matched the shell that ran it, and by a supervisor that counted one server twice (a virtualenv's `python.exe` restarts the base interpreter with the same command line) and so reaped the parent of the server it meant to keep. Kills are now aimed: never this process or its parents, and a reap keeps the whole family of the pid it is told to keep. A death is reported with the exit code and the last log lines in the job.
- **Opening `web/index.html` from disk now explains itself.** That page has no server behind it, so nothing loads and no clip plays - which reads as a broken app. It says so, gives the address that works, and names the scheduled task that serves it.
- **One click to open the app.** `scripts/install_shortcut.ps1` puts *Opsis* on the desktop and in the start menu; it starts the server task if needed, then opens the app. Double-clicking `index.html` was the natural thing to try, and it was the wrong thing to try.

**Changed**

- **Opsis runs ComfyUI on port 8189, not 8188.** Something else on this machine kills whatever holds 8188 (the FaradayFilm scripts do it by design, to free a stale listener), which killed two of our renders mid-flight with `TerminateProcess` and no traceback. The port is `paths.comfy_url` in `config.json` if you want it elsewhere.

### 0.1.1 - 2026-11-17

**Changed**

- Dependency refresh: fastapi, pillow, pypdfium2 and python-multipart.

### 0.1.0 - 2026-11-17

**Added**

- Ingest for PDF, EPUB, DOCX, RTF, HTML and URLs, with Windows OCR and a text-layer fallback.

*...and 44 more entries in [CHANGELOG.md](CHANGELOG.md).*

<!-- CHANGELOG:END -->
