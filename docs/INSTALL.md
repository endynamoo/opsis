# Installing and running Opsis

The rules an agent must not break live in [`AGENTS.md`](../AGENTS.md); the review loop is
in [`CONTRIBUTING.md`](../CONTRIBUTING.md). This page is only how to get it running from
source.

## Support status

| platform | status |
|---|---|
| Windows 11 x64, AMD RX 9070 XT (16 GB) on ROCm, the author's machine | the target |
| any other machine | not supported yet |

There is **no packaged installer** yet (M7). Interpreter and model paths are config, but
the defaults are the author's layout and nothing provisions a second machine.

Needed for the app and the tests: Python 3.12, [uv](https://docs.astral.sh/uv/) (or any
other way to make a virtual environment), and ffmpeg/ffprobe on `PATH` for the timeline.
Needed only for rendering: a 16 GB GPU, ComfyUI, the model weights in
[`models.md`](models.md), and the interpreters listed under [Paths](#4-paths).

## 1. Environment

```powershell
git clone https://github.com/endynamoo/opsis.git
cd opsis
uv venv --python 3.12
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
uv pip install --python .venv\Scripts\python.exe -r requirements-test.txt
```

`requirements.txt` is the app (adds `pywebview` and `winsdk`); `requirements-test.txt` is
what the suite imports and what CI installs.

```powershell
& ".venv\Scripts\python.exe" -m unittest discover -s tests -t . -v
```

Expected: `OK` (428 tests when this page was last updated). Four OCR tests skip where
`winsdk` or a Windows OCR language pack is absent, and the timeline tests skip without
ffmpeg.

## 2. Run

```powershell
.\launch.ps1
```

Starts the server on the first free port in 8765–8769 and opens a pywebview window.
Browser-only equivalent:

```powershell
& ".venv\Scripts\python.exe" -m uvicorn opsis.server:app_factory --factory --port 8765
```

Health: `Invoke-RestMethod http://127.0.0.1:8765/api/health` → `ok: true`, `ocr: windows`.

The UI is the same either way: `http://127.0.0.1:<port>/`.

## 3. The worker (renders)

The app writes jobs; nothing renders until the worker runs.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_worker_task.ps1
```

That registers `OpsisWorker` as a scheduled task (`/IT /RL LIMITED`) and starts it. The
scheduled-task lane is deliberate: a detached child of an editor shell is killed with the
session on this machine.

- Liveness: `Invoke-RestMethod http://127.0.0.1:8765/api/worker`, or the `worker:` pill.
- Stop cleanly: `New-Item "$env:LOCALAPPDATA\Opsis\worker.stop"` — it exits between jobs
  and does not kill a render in flight.
- Logs: `%LOCALAPPDATA%\Opsis\worker.log`, plus one `<project>\jobs\<id>.log` per job (under
  `%LOCALAPPDATA%\Opsis\projects\`).

Manual runs, useful while developing:

```powershell
& ".venv\Scripts\python.exe" -m opsis.worker_main --once
& ".venv\Scripts\python.exe" -m opsis.worker_main --jobs 3 --poll 1
```

## 4. Paths

`%LOCALAPPDATA%\Opsis\config.json` holds every external path, under `"paths"`:

| key | points at |
|---|---|
| `faraday_root` | the artifact root (workspaces, ComfyUI, models) |
| `comfy_root`, `comfy_python` | ComfyUI and its interpreter |
| `comfy_url` | where Opsis runs ComfyUI (default `http://127.0.0.1:8189`) |
| `klein_python` | interpreter for keyframes (FLUX.2 klein) |
| `klein_gguf` | the q4 GGUF of FLUX.2 klein 4B |
| `chatter_python` | interpreter for narration (Chatterbox) |
| `llama_server` | the storyboard lane's `llama-server.exe` |
| `lane_model` | the Qwen3-4B-Instruct GGUF that `llama-server` loads |

The defaults in `opsis/config.py` are the author's layout (`C:\Apps\FaradayFilm\…` and
folders in the user profile); on any other machine, set each key in `config.json`.
`/api/health` reports each one; the cockpit shows anything missing as "not installed"
instead of failing a job. `OPSIS_DATA_DIR` moves the whole data directory.

The same file holds `"motion"` (quant, steps, `blocks_to_swap`, frames, `min_free_mb`) and
`"hotswap"`; see [`models.md`](models.md) for what those numbers cost on a 16 GB card.

Two of those interpreters currently live under `%TEMP%\opencode\…`; M7 re-homes them.

## 5. First run, end to end

1. `.\launch.ps1`, drop a book, keep the part size at 13.
2. Open the project, attach an existing workspace (a folder with a `shots.json`) to a
   part, and click **open**. On the author's machine that is
   `C:\Apps\FaradayFilm\batch\ch01_1-13`; no workspace ships with the repository.
3. The cockpit loads the timeline. Play the film, click a beat, look at its takes.
4. Start the worker, select a few beats, press **Assemble** — its state paints onto the
   beats and the film is rewritten when it finishes.

Rendering (keyframes / motion / voice) needs the card; see
[`STATUS.md`](STATUS.md) for what is still unproven.
