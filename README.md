# Opsis

A Windows desktop studio that turns a book into a short animated film, with every model
running locally on one consumer GPU.

![licence](https://img.shields.io/badge/licence-MIT-green)
![status](https://img.shields.io/badge/version-0.1.0--pre--alpha-orange)
![platform](https://img.shields.io/badge/platform-Windows%2011%20%C2%B7%20ROCm-6f6a5f)
[![windows](https://github.com/endynamoo/opsis/actions/workflows/windows.yml/badge.svg)](https://github.com/endynamoo/opsis/actions/workflows/windows.yml)

<p>
  <img src="docs/mockups/assets/shot03_b0.jpg" width="32%" alt="Keyframe: Faraday holds a copper dish as a spark leaps from it">
  <img src="docs/mockups/assets/shot03_b1.jpg" width="32%" alt="Keyframe from the same shot, second beat">
  <img src="docs/mockups/assets/shot03_b2.jpg" width="32%" alt="Keyframe from the same shot, third beat">
</p>

*Three keyframes from shot 3 of the first rendered part, Michael Faraday's* Researches
*(Project Gutenberg text), painted by FLUX.2 klein 4B. They are reduced copies kept with
the design mockups in [`docs/mockups/`](docs/mockups/).*

**ὄψις** (*opsis*) is "the spectacle", the visual element in Aristotle's list of what a
play is made of. It is the sibling of [Rhapsode](https://github.com/endynamoo/rhapsode):
Rhapsode speaks a book, Opsis stages it.

## What it does

- **Ingests the files people have.** PDF (text layer, or scanned pages through Windows'
  built-in OCR), EPUB in spine order, DOCX, RTF, Markdown, HTML, images, pasted text or a
  link. Links to private or loopback addresses are refused.
- **Finds chapters and sizes the work.** Heading detection splits the book into chapters;
  you choose how many paragraphs make a *part*, and a part is the unit that gets rendered.
- **Plans, paints, moves and speaks.** A director model writes the beats and prompts for
  each shot, FLUX.2 klein paints a keyframe per beat, Wan 2.2 A14B turns keyframes into
  motion, and Chatterbox Turbo reads the narration.
- **A timeline, not a log.** Picture, narration and script on one clock. Every beat is a
  block as wide as the beat really is, hatched where there is no clip yet, and flagged
  when its clip is too short.
- **Takes are kept.** A re-render never overwrites: `m03_2_t1.mp4` sits beside the
  original, `takes.json` records which one the film uses, and switching takes moves a
  pointer, not a file.
- **Re-renders only what changed.** Select a span of beats and ask for keyframes, motion
  or voice; each request becomes a job. Assembly with ffmpeg honours the chosen takes and
  per-beat handling (slow motion, ping-pong, freeze, trim) and re-encodes only the shots
  whose inputs changed.
- **The window never holds the GPU.** The app writes job files; a separate worker,
  started as a scheduled task, runs them. Closing the window cannot kill a render.

Everything is local: models, workspaces, films and the job queue are files on the
machine. Nothing is uploaded.

## Pipeline

| stage | what happens | model or tool | licence (as recorded in [docs/models.md](docs/models.md) and [THIRD_PARTY.md](THIRD_PARTY.md)) |
|---|---|---|---|
| ingest | text out of the source file or link | pypdfium2, python-docx, trafilatura, BeautifulSoup, Windows.Media.Ocr | permissive; see [docs/licenses.md](docs/licenses.md) |
| segment | chapters, then parts of *N* paragraphs | vendored segmenter (`opsis/pipeline/segment.py`) | MIT (this repo) |
| direct | beats and prompts for each shot | Qwen3-4B-Instruct-2507 GGUF through `llama-server` | Apache-2.0 |
| keyframes | one still per beat | FLUX.2 klein 4B (bf16, or a Q4 GGUF) | Apache-2.0 |
| motion | a clip per beat from its keyframe | Wan 2.2 I2V A14B GGUF + Wan2.2-Lightning 4-step LoRA, run in ComfyUI | Apache-2.0 (weights); ComfyUI is GPL-3.0, run from its own checkout and not bundled |
| motion: text encoder, VAE | | `Kijai/WanVideo_comfy` conversions | not declared by that repo (the upstream models are Apache-2.0); see the known gap in docs/models.md |
| narration | speech for each shot | Chatterbox Turbo | not yet recorded in the repo's licence docs |
| assemble | the film, re-cutting only changed shots | ffmpeg (external program) | GPL/LGPL depending on the build; invoked, not linked or redistributed |

Model weights are downloaded, never committed. Policy: every asset must carry a declared
licence that permits redistribution and commercial use;
[docs/models.md](docs/models.md) lists sources, quantisations and the hashes that were
verified.

## Status

**v0.1.0, pre-alpha.** It runs on one machine: Windows 11, an AMD RX 9070 XT (16 GB) on
ROCm, with the model interpreters already installed. There is no installer and no support
for other machines yet.

What has been done with it, from [docs/STATUS.md](docs/STATUS.md):

- **Chapter one, paragraphs 1–13, of Faraday's *Researches*** (one part, workspace
  `ch01_1-13`), opened in the cockpit: 22 shots, 52 beats, 412.8 s on the timeline, and a 100 MB
  assembled film.
- **Motion** rendered by Opsis's own worker: Wan 2.2 A14B at Q3_K_M, 4 steps, a 49-frame
  clip at 7.14 GB peak VRAM in 4.2 minutes.
- **Keyframes** re-rendered on the q4 GGUF of FLUX.2 klein (2.43 GB, about 7 s a frame).

| area | state |
|---|---|
| ingest, segmentation, parts | works, tested |
| project store, config, health | works, tested |
| cockpit: timeline, takes, details, media | works, tested |
| jobs and the worker outside the app | works, tested |
| assemble as a job | works, tested |
| motion (Wan 2.2 A14B) | proven on the GPU, one clip at a time |
| keyframes (FLUX.2 klein) | proven on the q4 GGUF |
| narration from Opsis's own `narration.py` | written and unit-tested, not yet run on the GPU |

The test suite (stdlib `unittest`, no GPU, no models) runs on `windows-latest` in CI.

## Install and run from source

Requirements: Windows 11, Python 3.12, ffmpeg on `PATH`. Rendering additionally needs a
16 GB GPU, ComfyUI and the model weights listed in [docs/models.md](docs/models.md);
the app itself, ingest, the timeline and the tests run without any of them (OCR tests
skip without the Windows OCR package, timeline tests without ffmpeg).

```powershell
git clone https://github.com/endynamoo/opsis.git
cd opsis
uv venv --python 3.12
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
.\launch.ps1
```

The window opens on the launcher. Create a project by dropping a book, then open a part.
The UI is also served at `http://127.0.0.1:8765/` (or the next free port up to 8769).

Run the tests:

```powershell
uv pip install --python .venv\Scripts\python.exe -r requirements-test.txt
.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
```

Renders need the worker, registered as a scheduled task:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_worker_task.ps1
```

Every external path (ComfyUI, the model interpreters, `llama-server`, the GGUF files) is
a key in `%LOCALAPPDATA%\Opsis\config.json`. The defaults match the author's machine, so
on any other machine you set them yourself; `/api/health` and the window list anything
missing. Full steps: [docs/INSTALL.md](docs/INSTALL.md).

## Known limits

- **One machine.** Interpreter and model paths default to the author's layout, the
  keyframe and narration interpreters live in throwaway virtual environments, and nothing
  provisions a second machine (milestone M7 in [docs/STATUS.md](docs/STATUS.md)).
- **One model on the card at a time.** On 16 GB, motion, keyframes, narration and the
  director model take turns; the worker unloads one before loading the next.
- **Slow.** Motion is minutes per beat (4.2 minutes for the measured 49-frame clip), and
  the part above has 52 beats.
- **Chapter mapping is manual.** Automatic segmentation of the Gutenberg text did not match
  the book's real chapters, so the rendered workspace was attached to a part by hand.
- **One house style.** The look and voice come from the project's settings; there is no
  director panel in the UI yet (M5).
- **Two licence gaps** are open: the text encoder and VAE conversions declare no licence,
  and Chatterbox Turbo's licence is not yet recorded in the repo.
- **Windows only.** The OCR, the scheduled-task worker and the process handling are
  Windows-specific.

## Where things live

```
app.py                 desktop window (pywebview): starts the server, opens the UI
opsis/                 the app: config, ingest, segment, store, takes, jobs, worker, comfy
opsis/pipeline/        render code: director, keyframes, a14b, ti2v, narration,
                       segment, segcut, subs, assemble
web/                   the UI (plain HTML/CSS/JS, served by FastAPI)
tests/                 stdlib unittest; no GPU, no ComfyUI, no models
scripts/               launcher, worker and server scheduled tasks, branch promotion
tools/                 licence and model audits, VRAM probe, changelog renderer
docs/                  install, architecture, status, usage, models, licences, design
%LOCALAPPDATA%\Opsis\  config.json, projects/<slug>/, worker.json, worker.stop
```

## Documentation

| | |
|---|---|
| [docs/INSTALL.md](docs/INSTALL.md) | environment, running the app and the worker, paths |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | modules, data model, API, worker, GPU policy |
| [docs/STATUS.md](docs/STATUS.md) | what works now, what is blocked, what is next |
| [docs/USAGE.md](docs/USAGE.md) | the cockpit, keyboard, jobs, takes |
| [docs/models.md](docs/models.md) | model stack, quantisation ladder, measurements, licence provenance |
| [docs/licenses.md](docs/licenses.md) | Python dependency licences and the policy |
| [docs/comfy-reliability.md](docs/comfy-reliability.md) | why renders died, and how ComfyUI is supervised now |
| [docs/BRANCHING.md](docs/BRANCHING.md) | the `main → testing → stable` ladder |
| [docs/superpowers/specs/](docs/superpowers/specs/) | the design document |
| [CONTRIBUTING.md](CONTRIBUTING.md) · [AGENTS.md](AGENTS.md) | how changes are reviewed · rules for coding agents |

## Related projects

- [Rhapsode](https://github.com/endynamoo/rhapsode): local text-to-speech reader for PDF,
  EPUB and scanned pages. Opsis's ingest, OCR and process handling were adapted from it.
- [Poiesis](https://github.com/endynamoo/poiesis): the author's portfolio site, live at
  <https://endynamoo.github.io/poiesis/>.

## How it's built

Opsis is AI-written software with a human director. One person set the architecture, the
rules in [AGENTS.md](AGENTS.md) and [CONTRIBUTING.md](CONTRIBUTING.md), and every decision
about what ships; AI coding agents wrote most of the code in supervised sessions, on
branches, through pull requests. The tests, CI and the docs above are there so the claims
in this README can be checked. Read the code before relying on it, especially the parts
that fetch links, run subprocesses or stop processes.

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

*...and 64 more entries in [CHANGELOG.md](CHANGELOG.md).*

<!-- CHANGELOG:END -->
