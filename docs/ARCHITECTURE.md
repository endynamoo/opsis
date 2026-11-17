# Architecture

Opsis is a FastAPI server, a thin browser UI inside a pywebview window, and a worker
process that owns the GPU. Nothing else.

```
┌──────────────┐   HTTP    ┌──────────────────────────────┐
│  web/ (JS)   │ ────────▶ │ opsis/server.py (FastAPI)    │
│  pywebview   │ ◀──────── │   config · store · segment   │
└──────────────┘           │   ingest · takes · jobs      │
                           └───────┬──────────────┬───────┘
                                   │ writes       │ reads
                                   ▼              ▼
                        %LOCALAPPDATA%\Opsis\projects\<slug>\
                        project.json · chapters.json · jobs/*.json
                        parts/<tag>/ shots.json frames/ audio/ motion/
                                     takes.json edits.json
                                   ▲
                                   │ claims jobs, writes state + heartbeat
                        ┌──────────┴───────────┐
                        │ opsis/worker.py      │   (scheduled task)
                        │  executors.py        │
                        └──────┬───────────────┘
                               │ HTTP 8188 / subprocess
                        ┌──────┴───────────┐
                        │ ComfyUI · klein  │
                        │ chatterbox · ffmpeg │
                        └──────────────────┘
```

## Modules

| module | responsibility |
|---|---|
| `opsis/config.py` | one JSON file for every external path; `health()` reports missing pieces instead of raising |
| `opsis/proc.py` | the only door to subprocesses: no console window, one log per command |
| `opsis/store.py` | projects on disk: `slugify`, `create/load/list_all/delete`, atomic `project.json` |
| `opsis/ingest.py` | text out of PDF (text layer + OCR), EPUB (spine order), DOCX, RTF, MD, HTML, TXT, images; URLs with an SSRF guard |
| `opsis/ocr.py` | Windows.Media.Ocr through `winsdk` — on-device, no models |
| `opsis/segment.py` | chapters from the vendored segmenter, then parts (paragraph ranges) with an even split under a cap |
| `opsis/workspace.py` | reads a part workspace into a timeline: wanted seconds per beat (from the narration's own pauses), clip length, handling |
| `opsis/takes.py` | `takes.json`: which candidate a beat plays; appends, never renumbers |
| `opsis/jobs.py` | job records and the state machine; atomic claiming across processes |
| `opsis/worker.py` | the loop: claim, run, record, heartbeat, stop file |
| `opsis/worker_main.py` | `python -m opsis.worker_main [--once] [--jobs N]` |
| `opsis/executors.py` | the four job kinds, and the reasons they can fail |
| `opsis/comfy.py` | ComfyUI lifecycle + client (start with `--disable-dynamic-vram`, submit, wait, stop) |
| `opsis/pipeline/` | vendored render code: `segment`, `segcut`, `assemble`, `subs`, `a14b`, `keyframes`, `narration` |

## Data model

**Project** (`project.json`)
```json
{ "id": "faraday-researches", "title": "…", "author": "…", "part_size": 13,
  "source": {"kind": "file|text|url", "name": "…", "sha256": "…"},
  "look":    {"image": null, "voice": null, "style": "", "subject": "", "identity": ""},
  "prompts": {"storyboard": "", "beats": "", "action": ""},
  "chapters": [{"id": "ch01", "title": "…", "paragraphs": 139}],
  "parts":    [{"id": "ch01-p1", "chapter": "ch01", "from": 1, "to": 13, "count": 13}],
  "workspaces": {"ch01-p1": "C:\\…\\batch\\ch01_1-13"} }
```

**Part workspace** (the pipeline's own layout, unchanged)
```
shots.json     storyboard: shots, beats, narration, camera, scene
frames/        shotNN_bK.png keyframes (+ archive/ for replaced ones)
audio/         shotNN.wav narration, one per shot
motion/        mNN_K.mp4 (bare) and mNN_K_tN.mp4 (takes)
takes.json     {"03_2": {"current": 1, "takes": [{"file": "m03_2_t1.mp4", …}]}}
edits.json     {"03_2": {"handling": "auto|slow|pingpong|freeze", "trim": [0.4, 5.9]}}
jobs/          <id>.json + <id>.log
<tag>.mp4      the assembled film
```

**Job**
```json
{ "id": "b9b6bbb0", "kind": "motion|keyframes|voice|assemble", "part": "ch01-p1",
  "targets": ["03_2", "03_3"], "params": {"steps": 4, "frames": 97},
  "state": "queued|running|done|failed|cancelled", "detail": "…",
  "log": "jobs/b9b6bbb0.log", "created": "…", "started": null, "ended": null }
```

Targets are beat keys for motion (`03_2`), and shot numbers for keyframes and voice —
narration is per shot because the beat cuts come from the WAV's pauses.

## Timeline semantics

`segcut.plan(shots, frames, audio, fps=24)` cuts each shot at the midpoints of the
pauses in its narration, so every beat's **wanted seconds** is what it must fill on
screen. The cockpit compares that with the clip it actually has and classifies the
handling:

| ratio | assemble does | shown as |
|---|---|---|
| ≤ 1.04 | plays the clip, trims the tail | fits |
| 1.04 – 1.9 | slow-motion to length | ×N slow |
| > 1.9 | ping-pong at natural speed | ×N ping-pong |
| no clip | still frame with a camera move | no clip |

`edits.json` overrides the automatic choice per beat, and a `trim` cuts the take's
content *before* handling, so the beat's on-screen length never moves and audio cannot
drift.

## Worker model

- One GPU, one queue: the worker claims the oldest queued job **across all projects**.
- Claiming is atomic. A job is taken by creating `<id>.claim` with `O_EXCL`; the loser
  moves on. Writes are serialised in-process and retried across processes (Windows
  refuses `os.replace` while a reader holds the destination open).
- The worker writes `<data_dir>/worker.json` (pid, host, current job, timestamp) on
  every transition; the cockpit treats a heartbeat older than 20 s as dead.
- A stop file (`worker.stop`) ends the loop between jobs. It never kills a render in
  flight: Comfy's teardown is a separate decision with a history of its own.
- Launch is a scheduled task in the logged-on session (`scripts/install_worker_task.ps1`),
  the only channel that has survived an editor session teardown here.

## Failures are data

Every executor raises `ExecutorUnavailable` with a sentence a person can act on —
`no keyframe for shot 3 beat 2; render keyframes first`, `klein_python is missing`,
`ComfyUI is not running and main.py is not at …`. The worker records it as the job's
`detail` and appends a traceback to the job log, then carries on with the queue. A
crash is never silent.

## Security boundaries

- **Media is contained.** `/api/media` resolves the requested path and refuses anything
  outside the part's workspace; `../..` and `C:/Windows/win.ini` both 404 in tests.
- **Links are checked.** URL ingest refuses loopback, link-local, private, reserved and
  multicast addresses before fetching, and re-checks after redirects.
- **Loopback only.** The server binds 127.0.0.1. There is no remote access feature and
  none should be added by default.

## Testing

`python -m unittest discover -s tests -t .` — 190 tests, no GPU, no Comfy, no models.
Media tests generate their own fixtures with ffmpeg `lavfi`; Comfy and ffmpeg are
injected as fakes where the real thing would be heavy. CI runs the same command on
`windows-latest` with ffmpeg installed.
