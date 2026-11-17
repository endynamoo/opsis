# Opsis M0–M1 implementation plan (skeleton + ingest)

> Plan for the first two milestones of `docs/superpowers/specs/2026-11-17-opsis-design.md`.
> M0 and M1 are CPU-only: no model load, no ComfyUI, no GPU. Everything here can be
> built and tested while a render owns the card.

**Goal:** a runnable Opsis skeleton — FastAPI server, web shell, pywebview window,
config/health, project store — plus ingest: drop a PDF/EPUB/DOCX/RTF/MD/HTML/TXT,
paste text, or give a URL, and get a project folder with `project.json`,
`source/extracted.txt` and `chapters.json`.

**Architecture:** one Python package `opsis/` behind a FastAPI app served to a
pywebview window; no framework in the UI; all subprocesses through `opsis/proc.py`;
config and paths in `%LOCALAPPDATA%\Opsis\config.json`; projects under
`%LOCALAPPDATA%\Opsis\projects\<slug>\`.

**Tech stack:** Python 3.12 (`uv`), FastAPI + uvicorn, python-multipart, pypdfium2,
trafilatura, beautifulsoup4, python-docx, httpx, pywebview; stdlib `unittest`.

**Conventions carried from Rhapsode:** ASCII-only `.ps1`; devnull stdio guard before
third-party imports; every subprocess through `proc.py`; tests import only the test
subset in `requirements-test.txt`; CI on windows-latest.

---

## Task 1: Project skeleton and dependency files

**Objective:** repo has a package, a venv recipe and pinned requirements.

**Files:**
- Create: `requirements.txt`, `requirements-test.txt`, `opsis/__init__.py`, `run.ps1`

**Step 1:** `requirements.txt`

```
fastapi>=0.115
uvicorn[standard]>=0.34
python-multipart>=0.0.20
httpx>=0.28
pypdfium2>=4.30
python-docx>=1.1
trafilatura>=2.0
beautifulsoup4>=4.12
pywebview>=5.3
winsdk>=1.0.0b10; sys_platform == "win32"
```

**Step 2:** `requirements-test.txt` — the same list minus `pywebview` and `winsdk`.

**Step 3:** `opsis/__init__.py` with `__version__ = "0.1.0"`.

**Step 4:** create the venv and install, from `C:\Apps\Opsis`:

```powershell
& "$env:USERPROFILE\.local\bin\uv.exe" venv --python 3.12
& ".venv\Scripts\python.exe" -m pip install -r requirements.txt
& ".venv\Scripts\python.exe" -m pip install -r requirements-test.txt
```

Expected: `python -c "import fastapi, pypdfium2, trafilatura, docx, webview"` exits 0.

**Step 5:** commit — `chore: package skeleton and requirements`.

---

## Task 2: `opsis/proc.py` — the only place that spawns

**Objective:** one subprocess wrapper with hidden windows, and a test that fails if
any other module spawns directly.

**Files:**
- Create: `opsis/proc.py`, `tests/test_spawn_guard.py`

**Step 1:** failing test `tests/test_spawn_guard.py`

```python
import pathlib, re, unittest

ROOT = pathlib.Path(__file__).resolve().parents[1] / "opsis"
ALLOWED = {ROOT / "proc.py"}
PAT = re.compile(r"\b(subprocess\.(run|Popen|call|check_output|check_call)|os\.system|os\.popen)\b")

class SpawnGuard(unittest.TestCase):
    def test_no_direct_spawn_outside_proc(self):
        offenders = []
        for py in ROOT.rglob("*.py"):
            if py in ALLOWED or "pipeline" in py.parts:
                continue
            if PAT.search(py.read_text(encoding="utf-8")):
                offenders.append(str(py))
        self.assertEqual(offenders, [], f"spawn outside proc.py: {offenders}")
```

**Step 2:** run `python -m unittest tests.test_spawn_guard -v` → PASS trivially (no files yet).

**Step 3:** `opsis/proc.py`

```python
"""The only module allowed to spawn processes (guarded by tests/test_spawn_guard.py)."""
from __future__ import annotations
import subprocess, sys
from pathlib import Path

IS_WIN = sys.platform == "win32"
CREATE_NO_WINDOW = 0x08000000

def run(cmd, *, cwd=None, log_path=None, timeout=None, check=True, env=None):
    """Run a command with no console window; append stdout+stderr to log_path."""
    cmd = [str(c) for c in cmd]
    kwargs = dict(cwd=str(cwd) if cwd else None, env=env, timeout=timeout, check=False)
    if log_path:
        Path(log_path).parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"\n=== {' '.join(cmd)} ===\n"); f.flush()
            r = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT,
                               creationflags=CREATE_NO_WINDOW if IS_WIN else 0, **kwargs)
    else:
        r = subprocess.run(cmd, capture_output=True, text=True,
                           creationflags=CREATE_NO_WINDOW if IS_WIN else 0, **kwargs)
    if check and r.returncode:
        raise RuntimeError(f"command failed ({r.returncode}): {' '.join(cmd)}")
    return r
```

**Step 4:** add `def which(exe: str) -> str | None` returning a resolved path for
health checks (uses `shutil.which`, no spawn).

**Step 5:** run the guard test again → PASS. Commit `feat: proc.py spawn wrapper + guard test`.

---

## Task 3: `opsis/config.py` — paths, health, "not installed"

**Objective:** one config file decides every external path; a health call reports
what is missing without raising.

**Files:**
- Create: `opsis/config.py`, `tests/test_config.py`

**Step 1:** failing test `tests/test_config.py`

```python
import json, os, tempfile, unittest
from pathlib import Path
from opsis import config

class ConfigTest(unittest.TestCase):
    def test_defaults_point_at_this_box(self):
        cfg = config.load(Path(tempfile.mkdtemp()) / "config.json")
        self.assertIn("faraday_root", cfg.paths)
        self.assertTrue(cfg.paths["faraday_root"].endswith("FaradayFilm"))

    def test_missing_paths_reported_not_raised(self):
        d = Path(tempfile.mkdtemp())
        cfg = config.load(d / "config.json", paths={"comfy_root": d / "nope"})
        health = cfg.health()
        self.assertFalse(health["comfy"]["ok"])
        self.assertTrue(health["comfy"]["detail"])

    def test_config_file_roundtrip(self):
        p = Path(tempfile.mkdtemp()) / "config.json"
        config.load(p).save()
        self.assertTrue(json.loads(p.read_text(encoding="utf-8"))["paths"])
```

**Step 2:** run → FAIL (`ImportError: cannot import name 'config'`).

**Step 3:** implement:

```python
DATA_DIR = Path(os.environ.get("OPSIS_DATA_DIR") or Path.home() / "AppData/Local/Opsis")

DEFAULT_PATHS = {
    "faraday_root":  r"C:\Apps\FaradayFilm",
    "comfy_root":    r"C:\Apps\FaradayFilm\comfy",
    "comfy_python":  r"C:\Apps\FaradayFilm\comfy\.venv\Scripts\python.exe",
    "klein_python":  r"...\klein-spike\.venv\Scripts\python.exe",
    "chatter_python": r"...\chatterbox-spike\.venv\Scripts\python.exe",
    "llama_server":  r"C:\Apps\Llama Fork\llama-server.exe",
}
```

with `class Config: paths: dict[str, Path]; projects_dir: Path; load(path, paths=None);
save(); health() -> {name: {"ok": bool, "detail": str}}`. `health()` checks
`Path.exists()` for directories and files, and `which()` for bare exes.

**Step 4:** run → PASS. Commit `feat: config + health`.

---

## Task 4: `opsis/store.py` — projects on disk

**Objective:** create/list/open a project folder; atomic `project.json` writes.

**Files:** Create `opsis/store.py`, `tests/test_store.py`

**Step 1:** failing tests — `test_slugify`, `test_create_project_writes_json`,
`test_create_project_refuses_duplicate_slug`, `test_list_projects_reads_all`.

```python
def test_create_project_writes_json(self):
    root = Path(tempfile.mkdtemp()) / "projects"
    p = store.create(root, title="Faraday's Researches", author="Michael Faraday")
    data = json.loads((p.dir / "project.json").read_text(encoding="utf-8"))
    self.assertEqual(data["title"], "Faraday's Researches")
    self.assertEqual(data["parts"], [])
    self.assertEqual(data["id"], p.dir.name)
```

**Step 2:** run → FAIL.

**Step 3:** implement `slugify(title) -> str` (lowercase, ASCII, `-`, max 48, suffix
`-2`, `-3` on collision), `create(root, title, author=None) -> Project`,
`load(root, pid) -> Project`, `list_all(root) -> list[Project]`, `save(p)` writing via
`project.json.tmp` then `os.replace`.

Project JSON shape:

```json
{"id":"faradays-researches","title":"…","author":"…","created":"2026-11-17T10:00:00",
 "source":{"kind":"file|text|url","name":"x.epub","sha256":"…"},
 "look":{"image":null,"voice":null,"style":"","subject":""},
 "prompts":{"storyboard":"","beats":"","action":""},
 "parts":[], "chapters":[]}
```

**Step 4:** run → PASS. Commit `feat: project store`.

---

## Task 5: `opsis/ingest.py` — text out of anything

**Objective:** `extract(path) -> str` and `extract_url(url) -> str` for the supported
set, with an explicit `Unsupported` error.

**Files:** Create `opsis/ingest.py`, `tests/test_ingest.py`, `tests/fixtures/`

**Step 1:** generate fixtures once, in the test module (`setUpModule`) rather than
committing binaries: a `.txt`, a `.md`, a one-page `.pdf` built with pypdfium2-free
approach is not possible — instead commit a 2 KB `tests/fixtures/tiny.pdf` produced
by hand once, and build `.docx` in the test with `python-docx`, `.epub` with
`zipfile` (mimetype + `OEBPS/content.xhtml` + container.xml), `.html` and `.rtf`
as string literals.

**Step 2:** failing tests:

```python
def test_txt_passthrough(self): ...
def test_markdown_keeps_paragraphs(self): ...
def test_html_via_trafilatura(self): ...
def test_docx(self): ...
def test_epub(self): ...
def test_pdf_text_layer(self): ...
def test_url_blocks_localhost(self): ...
def test_unsupported_suffix_raises(self): ...
```

`test_url_blocks_localhost` asserts `ExtractError` for `http://127.0.0.1:8188/` and
`http://169.254.169.254/` — the SSRF check Rhapsode already carries.

**Step 3:** run → FAIL.

**Step 4:** implement `extract(path)` dispatch:

| suffix | path |
|---|---|
| `.txt` `.md` | read + `_tidy` |
| `.html` `.htm` | `trafilatura.extract` then `_tidy` |
| `.pdf` | `pypdfium2` text layer per page; if the extracted text is < 40 chars/page, raise `NeedsOcr` (M1b hook) |
| `.epub` | `zipfile` → spine order from `content.opf` → `bs4` text |
| `.docx` | `python-docx` paragraphs |
| `.rtf` | strip control words with a small regex (`\\par` → `\n`) |
| images | raise `NeedsOcr` |

`extract_url(url)` — scheme check, resolve host, reject private/loopback/link-local
addresses (`ipaddress.ip_address(...).is_private` etc.), fetch with `httpx` (10 s,
20 MB cap), run through trafilatura.

`_tidy` and `_paragraphs` copied from Rhapsode `extract.py` (same behaviour).

**Step 5:** run → PASS. Commit `feat: ingest text from files and urls`.

---

## Task 6: `opsis/segment.py` — book → chapters + parts

**Objective:** wrap the pipeline's segmentation so a project gains chapters and a
default part.

**Files:** Create `opsis/segment.py`, `tests/test_segment.py`
**Depends on:** vendored `opsis/pipeline/segment.py` (copy from
`C:\Apps\FaradayFilm\pipeline\segment.py` unchanged in M1).

**Step 1:** failing tests:

```python
def test_generic_text_single_chapter(...)      # no heading regex → 1 chapter "text"
def test_gutenberg_headings_split(...)         # "--heading-regex" on 3 fake headings
def test_default_part_covers_whole_short_chapter(...)   # 3 paras → one part 1-3
def test_default_part_caps_long_chapter(...)   # 200 paras → parts of 13
def test_chapters_json_shape(...)              # list of {id,title,paragraphs[{n,text}]}
```

**Step 2:** run → FAIL.

**Step 3:** implement `segment_text(raw, heading_regex=None)` by calling
`opsis.pipeline.segment.segment_text` (import, not subprocess — it is pure), plus
`plan_parts(chapter, per_part)` and `write_chapters(project, chapters)` writing
`chapters.json` in the project root.

`plan_parts` rule: a chapter with ≤ 20 paragraphs is one part when `per_part` is
unset; otherwise consecutive runs of `per_part` paragraphs, where `per_part` comes
from the project (`project["part_size"]`, default 13) and is passed in by the API.

**Step 4:** run → PASS. Commit `feat: segmentation + parts`.

---

## Task 7: `opsis/server.py` — health, projects, ingest endpoints

**Objective:** a FastAPI app the window can talk to.

**Files:** Create `opsis/server.py`, `tests/test_server.py`

**Step 1:** failing tests with `fastapi.testclient.TestClient`:

```python
def test_health_reports_paths(client):        # 200, body has "paths"
def test_create_project_from_text(client):    # POST /api/projects {"text": "...", "title": "..."}
def test_create_project_from_upload(client):  # multipart file, tiny .txt
def test_reject_unsupported_upload(client):   # 415
def test_list_and_get_project(client)         # GET /api/projects, /api/projects/{id}
def test_segment_endpoint_writes_chapters(client)
```

**Step 2:** run → FAIL.

**Step 3:** implement with an app factory `create_app(cfg)`:

```
GET  /api/health
GET  /api/projects
POST /api/projects            (multipart file | form text | form url, + title, + part_size)
GET  /api/projects/{pid}
POST /api/projects/{pid}/segment
POST /api/projects/{pid}/parts (per_part, force) -> re-plan parts
GET  /                          -> web/index.html
```

Errors: 415 unsupported, 409 duplicate title, 422 empty text, 502 url fetch failed.
File cap: 64 MB (`UploadFile` read in chunks to disk).

**Step 4:** run → PASS. Commit `feat: http api for health, projects, ingest`.

---

## Task 8: web shell — launcher screen

**Objective:** a screen that can create a project and list existing ones, in the
Rhapsode style (no framework).

**Files:** Create `web/index.html`, `web/app.js`, `web/style.css`, `tests/test_web_assets.py`

**Step 1:** failing test — every `src`/`href` in `index.html` exists on disk, and
`app.js` contains no `http://` other than the API base.

**Step 2:** build the launcher: drop zone, "or paste text", "or a link", title field,
a **paragraphs-per-part** field (default 13) that travels with the create request,
project list (title, author, chapters, part count), and a status strip fed by
`/api/health` showing "keyframes: installed / not installed" per path.

**Step 3:** the project view lists chapters and their parts and carries the same
**paragraphs-per-part** control; changing it calls `POST /api/projects/{pid}/parts`
and re-plans, refusing (409) when a part already has a workspace with rendered
artifacts unless `force=true` is passed.

**Step 3:** run `python -m unittest tests.test_web_assets -v` → PASS.

**Step 4:** visual check — `python -m opsis.server` then `tools.browser` preview at
`http://127.0.0.1:8765/`, screenshot, fix obvious layout problems.

**Step 5:** commit `feat: launcher screen`.

---

## Task 9: `app.py` — the window

**Objective:** double-clickable desktop app: devnull stdio guard, embedded server
thread with visible crashes, pywebview window, own port.

**Files:** Create `app.py`, `launch.ps1`

**Step 1:** failing test `tests/test_entry.py` — `app.py` contains the stdio guard and
imports `opsis.server`, and `launch.ps1` is ASCII-only:

```python
def test_launch_ps1_is_ascii(self):
    data = pathlib.Path("launch.ps1").read_bytes()
    self.assertTrue(all(b < 128 for b in data))
```

**Step 2:** implement `app.py`: guard `sys.stdin/stdout/stderr` if `None`; pick a free
port from 8765..8769; run uvicorn in a daemon thread wrapped in try/except that writes
`%LOCALAPPDATA%\Opsis\crash.log`; wait for the port; `webview.create_window("Opsis", …)`.

**Step 3:** `launch.ps1` (ASCII): create/activate `.venv`, run `app.py`, show the log
tail on crash (pattern from Rhapsode `run.ps1`).

**Step 4:** run it: `powershell -ExecutionPolicy Bypass -File launch.ps1` → window
opens on the launcher screen; close it; process exits.

**Step 5:** commit `feat: desktop entry`.

---

## Task 10: CI

**Objective:** the suite runs on a clean Windows box.

**Files:** Create `.github/workflows/windows.yml`

**Step 1:** workflow: `windows-latest`, Python 3.12, `pip install -r requirements-test.txt`,
`python -m unittest discover -s tests -v`.

**Step 2:** push; check `gh run list --limit 1` → success.

**Step 3:** commit `ci: windows workflow`.

---

## Task 11: OCR fallback (required in M1)

**Objective:** scanned PDFs and images work, or say "OCR not installed".

**Files:** Create `opsis/ocr.py`, `tests/test_ocr.py` (skipped when `winsdk` is absent)

Port Rhapsode `murmur/ocr.py`'s Windows backend: `Windows.Media.Ocr` through `winsdk`,
page rasterised by `pypdfium2`. `ingest.extract` calls `ocr.page_text(img)` when a PDF
page yields < 40 characters. Tests: `@unittest.skipUnless(has_ocr())` render a PNG of
"TEST 123" with Pillow and assert the text comes back.

Commit `feat: on-device ocr fallback`.

---

## Validation

```powershell
cd C:\Apps\Opsis
& ".venv\Scripts\python.exe" -m unittest discover -s tests -v      # all green
& ".venv\Scripts\python.exe" -c "import opsis.server"              # imports
powershell -ExecutionPolicy Bypass -File launch.ps1                # window opens
```

Smoke by hand, GPU untouched: create a project from a Gutenberg `.txt`, segment it,
check `project.json` + `chapters.json` + a part of 13 paragraphs, then create one from
a PDF and one from a URL.

## Files likely to change

```
app.py  launch.ps1  requirements.txt  requirements-test.txt
opsis/{__init__,config,proc,store,ingest,segment,server,ocr}.py
opsis/pipeline/segment.py            (copied in M1, extended in M3)
web/{index.html,app.js,style.css}
tests/{test_config,test_store,test_ingest,test_segment,test_server,test_web_assets,test_entry,test_spawn_guard}.py
.github/workflows/windows.yml
```

## Risks

- **trafilatura is heavy** (~lxml + justext). It is already proven in Rhapsode; if it
  drags on Windows, fall back to `bs4.get_text()` for HTML and keep trafilatura for URLs.
- **EPUB spine parsing** is the fiddliest part; test with a fixture that has 2 spine
  items in non-alphabetical order so filename sorting can't accidentally pass.
- **PDF text layer detection** must not silently return a nearly empty string — hence
  the `< 40 chars/page` → `NeedsOcr` rule.
- **Port collisions** with Rhapsode (8765) are why the window scans 8765–8769.
- **Upload cap**: 64 MB in memory-averse chunks; a 300-page PDF is ~5 MB, so this is
  generous without being a hazard.

## Open questions for the human

1. Should ingest ask for the part size (paragraphs per part) or always default to 13?
2. Do you want OCR in M1 or is "text-layer PDFs + EPUB/TXT/DOCX" enough for the first
   end-to-end run?
