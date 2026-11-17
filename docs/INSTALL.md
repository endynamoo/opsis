# Installing and running Opsis

The rules an agent must not break live in [`AGENTS.md`](../AGENTS.md); the review loop is
in [`CONTRIBUTING.md`](../CONTRIBUTING.md). This page is only how to get it running on
this machine.

## Support status

| platform | status |
|---|---|
| Windows 11 x64, this box (RX 9070 XT, ROCm) | the target |
| any other machine | not supported yet |

There is **no packaged installer** yet (M7). Interpreter paths are config, but nothing has
been provisioned for a second machine.

## 1. Environment

```powershell
cd C:\Apps\Opsis
& "$env:USERPROFILE\.local\bin\uv.exe" venv --python 3.12
& ".venv\Scripts\python.exe" -m pip install -r requirements.txt
& ".venv\Scripts\python.exe" -m pip install -r requirements-test.txt
```

`requirements.txt` is the app (adds `pywebview` and `winsdk`); `requirements-test.txt` is
what the suite imports and what CI installs.

```powershell
& ".venv\Scripts\python.exe" -m unittest discover -s tests -t . -v
```

Expected: 190 tests, OK. Four OCR tests skip where `winsdk` is absent.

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
- Logs: `%LOCALAPPDATA%\Opsis\worker.log`, plus one `<workspace>\jobs\<id>.log` per job.

Manual runs, useful while developing:

```powershell
& ".venv\Scripts\python.exe" -m opsis.worker_main --once
& ".venv\Scripts\python.exe" -m opsis.worker_main --jobs 3 --poll 1
```

## 4. Paths

`%LOCALAPPDATA%\Opsis\config.json` holds every external path:

| key | points at |
|---|---|
| `faraday_root` | the artifact root (workspaces, ComfyUI, models) |
| `comfy_root`, `comfy_python` | ComfyUI and its interpreter |
| `klein_python` | interpreter for keyframes (FLUX.2 klein) |
| `chatter_python` | interpreter for narration (Chatterbox) |
| `llama_server` | the storyboard lane's `llama-server.exe` |

`/api/health` reports each one; the cockpit shows anything missing as "not installed"
instead of failing a job. `OPSIS_DATA_DIR` moves the whole data directory.

Two of those interpreters currently live under `%TEMP%\opencode\…`; M7 re-homes them.

## 5. First run, end to end

1. `.\launch.ps1`, drop a book, keep the part size at 13.
2. Open the project, attach an existing workspace to a part (for example
   `C:\Apps\FaradayFilm\batch\ch01_1-13`), click **open**.
3. The cockpit loads the timeline. Play the film, click a beat, look at its takes.
4. Start the worker, select a few beats, press **Assemble** — its state paints onto the
   beats and the film is rewritten when it finishes.

Rendering (keyframes / motion / voice) needs the card; see
[`STATUS.md`](STATUS.md) for what is still unproven.
