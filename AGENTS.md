# Opsis — agent guide

Written for an automated agent (or a careful person) setting up and working on Opsis.
Read it before running commands. Repository root = the folder containing this file.

## 0. What this is, and what it is not

Opsis is the sibling of Rhapsode: a book-to-film studio. A book is ingested, segmented
into chapters and parts, storyboarded into shots and beats, rendered, and then worked on
a timeline.

Two rules that shape everything:

1. **The app never holds a GPU context.** The web server writes job files; a separate
   worker process runs them. Never import torch into the server, never call ComfyUI from
   a request handler.
2. **Tests never need a GPU or ComfyUI.** They use synthetic `shots.json` files, ffmpeg
   `lavfi` sources, and fake Comfy/ffmpeg callables. Keep it that way.

## 1. Support status

| platform | status |
|---|---|
| Windows 11 x64, this box (RX 9070 XT, ROCm) | the target. Ingest, cockpit, takes, jobs and assemble run; rendering is written and awaiting a free card. |
| any other machine | not supported yet. Interpreter paths are config, so a second box is possible, but nothing has been provisioned for it. |

Do **not** claim a packaged installer exists. It doesn't yet.

## 2. Install (Windows, PowerShell)

```powershell
cd C:\Apps\Opsis
& "$env:USERPROFILE\.local\bin\uv.exe" venv --python 3.12
& ".venv\Scripts\python.exe" -m pip install -r requirements.txt
& ".venv\Scripts\python.exe" -m pip install -r requirements-test.txt
```

`requirements.txt` is the app (adds pywebview and winsdk); `requirements-test.txt` is
what the suite imports, and what CI installs.

Verify:

```powershell
& ".venv\Scripts\python.exe" -m unittest discover -s tests -t . -v
```

Expected: 190 tests, OK, 4 skipped if winsdk is absent.

## 3. Run

```powershell
.\launch.ps1
```

That starts the FastAPI server on the first free port in 8765–8769 and opens a pywebview
window. Browser-only:

```powershell
& ".venv\Scripts\python.exe" -m uvicorn opsis.server:app_factory --factory --port 8765
```

Check: `Invoke-RestMethod http://127.0.0.1:8765/api/health` → `ok: true`, and `ocr`
should read `windows`.

### Renders, in the background

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_worker_task.ps1
```

This registers `OpsisWorker` as a scheduled task (`/IT /RL LIMITED`) and starts it. That
lane is deliberate: a detached child of an editor's shell gets killed with the session on
this machine, which is how two overnight batches died silently. Check it with
`Invoke-RestMethod http://127.0.0.1:8765/api/worker` or the `worker:` pill in the cockpit.

Stop it cleanly: `New-Item "$env:LOCALAPPDATA\Opsis\worker.stop"` (the worker exits
between jobs; it does not kill a render in flight).

## 4. Paths and config

`%LOCALAPPDATA%\Opsis\config.json` holds every external path: `faraday_root`,
`comfy_root`, `comfy_python`, `klein_python`, `chatter_python`, `llama_server`. Health is
reported per path by `/api/health`, and the cockpit shows anything missing rather than
failing a job. Override the data directory with `OPSIS_DATA_DIR`.

Projects: `%LOCALAPPDATA%\Opsis\projects\<slug>\` — `project.json`, `source/`,
`chapters.json`, `jobs/`, and one workspace per part.

## 5. Repository rules

1. **Every subprocess goes through `opsis/proc.py`.** `tests/test_spawn_guard.py` fails
   the suite otherwise. The vendored `opsis/pipeline/` is exempt (it is pipeline code).
2. **`.ps1` files stay ASCII.** PowerShell 5.1 reads BOM-less UTF-8 as ANSI and dies on
   an em dash.
3. **Windowed builds need the stdio guard.** `app.py` replaces `None` stdout/stderr
   before any third-party import, or a server thread dies silently.
4. **Don't put weights, films or workspaces in git.** `.mp4`, `.wav`, `projects/` and
   `*_audit.txt` are ignored.
5. **Licences are part of the product.** New dependencies must be MIT/Apache-2.0/BSD
   (`tools/license_audit.py`); new weights need a declared permissive licence
   (`tools/model_audit.py`, recorded in `docs/models.md`).
6. **Branch ladder.** Work on `feat/*`, fast-forward into `main`; `main → testing →
   stable` promotions are fast-forward only with a `known-good-YYYY.MM.DD` tag. See
   `docs/BRANCHING.md`; `scripts/promote.ps1 -DryRun` previews.

## 6. Where to read more

- `docs/ARCHITECTURE.md` — modules, data model, API, worker model, security.
- `docs/STATUS.md` — the live milestone board and what is blocked.
- `docs/USAGE.md` — the cockpit from a user's seat.
- `docs/models.md` — models, quantisation, sizing per machine, licence provenance.
- `docs/superpowers/specs/2026-11-17-opsis-design.md` — the design this is built from.
