"""HTTP API and the served UI.

Thin by design: all the work is in `ingest`, `segment` and `store`, so the tests
can drive either the API or the modules directly.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from contextlib import contextmanager
from pathlib import Path

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import (__version__, beats as beats_mod, config as config_mod, continuity, thumbs,
               engine, guard, ingest, jobs, ocr, review, segment, store, takes, worker, workspace)

WEB_DIR = Path(__file__).resolve().parents[1] / "web"
MAX_UPLOAD = 64 * 1024 * 1024
MAX_HEADING_REGEX = 200
SOURCE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def _safe_name(name: str) -> str:
    cleaned = SOURCE_NAME.sub("_", Path(name or "upload").name)
    return cleaned[:120] or "upload"


def _part_previews(chapters: list[dict], parts: list[dict], limit: int = 120) -> dict:
    """The opening line of each part, so a bundle can show what is inside it.

    A part is a range of paragraphs ("¶105–117"); the editor needs to recognise it, and
    eleven numerals do not do that. The first paragraph's opening words do.
    """
    text_by_chapter: dict[str, dict[int, str]] = {}
    for chapter in chapters:
        table: dict[int, str] = {}
        for paragraph in chapter.get("paragraphs", []):
            number = paragraph.get("n")
            text = paragraph.get("text") or ""
            if isinstance(number, int) and text:
                table[number] = " ".join(text.split())
        text_by_chapter[chapter.get("id")] = table
    previews: dict[str, str] = {}
    for part in parts:
        table = text_by_chapter.get(part.get("chapter"), {})
        opening = table.get(part.get("from"))
        if opening:
            # Gutenberg carries italics as _x_; the card is a page, not markup.
            opening = opening.replace("_", "").replace("*", "")
            previews[part.get("id")] = opening[:limit]
    return previews


def _project_payload(cfg, project: store.Project) -> dict:
    chapters = segment.load_chapters(project)
    parts = project.data.get("parts", [])
    return {
        "id": project.id,
        "title": project.title,
        "author": project.data.get("author", ""),
        "created": project.data.get("created"),
        "part_size": project.data.get("part_size", cfg.part_size),
        "source": project.data.get("source", {}),
        "look": project.data.get("look", {}),
        "prompts": project.data.get("prompts", {}),
        "chapters": project.data.get("chapters", []),
        "parts": parts,
        "previews": _part_previews(chapters, parts),
        "workspaces": project.data.get("workspaces", {}),
        "chapter_count": len(project.data.get("chapters", [])),
        "paragraph_count": sum(c.get("paragraphs", 0) for c in project.data.get("chapters", [])),
        "has_text": (project.source_dir / "extracted.txt").exists(),
        "chapter_ids": [c.get("id") for c in chapters],
    }


def create_app(cfg: config_mod.Config | None = None) -> FastAPI:
    cfg = cfg or config_mod.load()
    cfg.ensure_dirs()

    app = FastAPI(title="Opsis", version=__version__)

    @app.middleware("http")
    async def browser_guard(request: Request, call_next):
        client = request.client.host if request.client else ""
        reason = guard.refusal(request.method, request.headers, client)
        if reason:
            return JSONResponse({"detail": reason}, status_code=403)
        return await call_next(request)

    # ------------------------------------------------------------ health
    @app.get("/api/health")
    def health():
        return {
            "ok": True,
            "version": __version__,
            "data_dir": str(cfg.data_dir),
            "projects_dir": str(cfg.projects_dir),
            "part_size": cfg.part_size,
            "ocr": ocr.backend_name(),
            "paths": cfg.health(),
        }

    @app.get("/api/engine")
    def engine_status():
        """What the render engine is doing, for the status pill.

        Measured, not inferred: worker heartbeat, listening ports, the job record.
        """
        return engine.status(cfg)

    # ---------------------------------------------------------- projects
    @app.get("/api/projects")
    def list_projects():
        return [_project_payload(cfg, p) for p in store.list_all(cfg.projects_dir)]

    @app.post("/api/projects", status_code=201)
    async def create_project(
        title: str = Form(...),
        author: str = Form(""),
        part_size: int = Form(0),
        text: str = Form(""),
        url: str = Form(""),
        file: UploadFile | None = File(None),
    ):
        title = (title or "").strip()
        if not title:
            raise HTTPException(422, "a title is required")
        size = part_size or cfg.part_size

        source_kind, source_name, extracted = "none", "", ""
        if file is not None and file.filename:
            raw = await file.read(MAX_UPLOAD + 1)
            if len(raw) > MAX_UPLOAD:
                raise HTTPException(413, "that file is larger than 64 MB")
            source_name = _safe_name(file.filename)
            source_kind = "file"
            try:
                extracted = await run_in_threadpool(_extract_bytes, source_name, raw)
            except ingest.NeedsOcr as exc:
                raise HTTPException(415, str(exc)) from exc
            except ingest.ExtractError as exc:
                raise HTTPException(415, str(exc)) from exc
        elif text.strip():
            source_kind, source_name, extracted = "text", "pasted.txt", text
        elif url.strip():
            source_kind, source_name = "url", url.strip()
            try:
                extracted = await run_in_threadpool(ingest.extract_url, url.strip())
            except ingest.ExtractError as exc:
                raise HTTPException(502, str(exc)) from exc
        else:
            raise HTTPException(422, "give a file, some text, or a link")
        extracted = ingest.strip_gutenberg(extracted)

        try:
            project = store.create(cfg.projects_dir, title, author=author, part_size=size,
                                   source={"kind": source_kind, "name": source_name,
                                           "sha256": hashlib.sha256(extracted.encode("utf-8")).hexdigest()})
        except FileExistsError as exc:
            raise HTTPException(409, f"a project called that already exists ({exc})") from exc

        project.source_dir.mkdir(parents=True, exist_ok=True)
        if file is not None and file.filename:
            (project.source_dir / source_name).write_bytes(raw)
        (project.source_dir / "extracted.txt").write_text(extracted, encoding="utf-8")

        chapters = segment.segment_text(extracted)
        segment.write_chapters(project, chapters, per_part=size)
        return _project_payload(cfg, project)

    @app.get("/api/projects/{pid}")
    def get_project(pid: str):
        return _project_payload(cfg, _load(pid))

    @app.patch("/api/projects/{pid}/look")
    def update_look(pid: str, style: str | None = Form(None),
                    subject: str | None = Form(None),
                    identity: str | None = Form(None),
                    image: str | None = Form(None),
                    voice: str | None = Form(None),
                    director: str | None = Form(None)):
        with _editing(pid) as project:
            look = project.data.setdefault("look", {})
            for key, value in (("style", style), ("subject", subject),
                               ("identity", identity), ("image", image), ("voice", voice)):
                if value is not None:
                    look[key] = value
            if director is not None:
                project.data.setdefault("prompts", {})["director"] = director
            project.save()
            return _project_payload(cfg, project)

    @app.get("/api/projects/{pid}/text")
    def get_text(pid: str):
        project = _load(pid)
        path = project.source_dir / "extracted.txt"
        if not path.exists():
            raise HTTPException(404, "no extracted text yet")
        return JSONResponse({"text": path.read_text(encoding="utf-8")})

    @app.post("/api/projects/{pid}/segment")
    def resegment(pid: str, heading_regex: str = Form(""), part_size: int = Form(0),
                  force: bool = Form(False)):
        with _editing(pid) as project:
            _refuse_if_attached(project, force, "re-segment")
            path = project.source_dir / "extracted.txt"
            if not path.exists():
                raise HTTPException(422, "this project has no text to segment")
            raw = path.read_text(encoding="utf-8")
            size = part_size or project.data.get("part_size", cfg.part_size)
            if len(heading_regex) > MAX_HEADING_REGEX:
                raise HTTPException(422, f"a heading pattern is at most {MAX_HEADING_REGEX} characters")
            try:
                chapters = segment.segment_text(raw, heading_regex or None)
            except re.error as exc:
                raise HTTPException(422, f"that heading pattern is not a valid regex: {exc}") from exc
            segment.write_chapters(project, chapters, per_part=size)
            return _project_payload(cfg, project)

    @app.post("/api/projects/{pid}/parts")
    def replan_parts(pid: str, part_size: int = Form(...), force: bool = Form(False)):
        with _editing(pid) as project:
            chapters = segment.load_chapters(project)
            if not chapters:
                raise HTTPException(422, "segment the book first")
            if part_size < 1:
                raise HTTPException(422, "part size must be at least 1 paragraph")
            _refuse_if_attached(project, force, "re-plan")
            segment.write_chapters(project, chapters, per_part=part_size)
            return _project_payload(cfg, project)

    @app.delete("/api/projects/{pid}", status_code=204)
    def delete_project(pid: str):
        try:
            with _editing(pid):
                store.delete(cfg.projects_dir, pid)
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(404, "no such project") from exc
        return Response(status_code=204)

    # ------------------------------------------------------- workspaces
    @app.post("/api/projects/{pid}/workspaces")
    def attach_workspace(pid: str, part_id: str = Form(...), path: str = Form(...),
                         copy_in: bool = Form(False)):
        if copy_in:
            return _copy_in(pid, part_id, Path(path))
        with _editing(pid) as project:
            parts = {p["id"]: p for p in project.data.get("parts", [])}
            if part_id not in parts:
                raise HTTPException(422, "no such part in this project")
            target = Path(path).expanduser()
            if not target.is_dir():
                raise HTTPException(422, "that path is not a folder")
            if not (target / "shots.json").exists():
                raise HTTPException(422, "that folder has no shots.json — not a workspace")
            project.data.setdefault("workspaces", {})[part_id] = str(target.resolve())
            project.save()
            return _project_payload(cfg, project)

    @app.post("/api/projects/{pid}/parts/{part_id}/import")
    def import_workspace(pid: str, part_id: str):
        """Copy a part's attached workspace into the project; the original stays put."""
        project = _load(pid)
        raw = (project.data.get("workspaces") or {}).get(part_id)
        if not raw:
            raise HTTPException(404, "no workspace attached to this part")
        source = workspace.resolve(project.dir, raw)
        if not source.exists():
            raise HTTPException(422, f"the attached folder is missing: {source}; "
                                     "attach it again from where it is now")
        return _copy_in(pid, part_id, source)

    def _copy_in(pid: str, part_id: str, source: Path):
        """Copy a workspace into the project and point the part at the copy.

        The copy runs outside the project lock (it can take a while) and is refused
        while a job for the part is queued or running, before and after, so no render
        lands in the old folder while the part moves.
        """
        project = _load(pid)
        if part_id not in {p["id"] for p in project.data.get("parts", [])}:
            raise HTTPException(422, "no such part in this project")
        _refuse_if_busy(project, part_id)
        try:
            stored = workspace.import_into(project.dir, part_id, source)
        except workspace.ImportRefused as exc:
            raise HTTPException(422, str(exc)) from exc
        with _editing(pid) as project:
            try:
                _refuse_if_busy(project, part_id)
            except HTTPException:
                shutil.rmtree(workspace.resolve(project.dir, stored), ignore_errors=True)
                raise
            project.data.setdefault("workspaces", {})[part_id] = stored
            project.save()
            return _project_payload(cfg, project)

    def _refuse_if_busy(project: store.Project, part_id: str) -> None:
        if any(job.get("part") == part_id for job in jobs.active_for(project.dir)):
            raise HTTPException(409, "a job for this part is queued or running; "
                                     "let it finish or cancel it first")

    @app.get("/api/projects/{pid}/parts/{part_id}/timeline")
    def part_timeline(pid: str, part_id: str):
        project = _load(pid)
        part = next((p for p in project.data.get("parts", []) if p["id"] == part_id), None)
        if part is None:
            raise HTTPException(404, "no such part")
        folder = workspace.workspace_for(project, part_id)
        if folder is None:
            raise HTTPException(404, "no workspace attached to this part")
        try:
            return workspace.read_timeline(folder, part)
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.get("/api/projects/{pid}/parts/{part_id}/thumb")
    def part_thumb(pid: str, part_id: str):
        """A 320x180 still for a part tile. CPU only: the keyframe already on disk, or a
        frame of the first take. Cached in the project until the source changes."""
        project = _load(pid)
        folder = workspace.workspace_for(project, part_id)
        if folder is None:
            raise HTTPException(404, "no workspace attached to this part")
        out = project.dir / "thumbs" / f"{part_id}.jpg"
        try:
            made = thumbs.thumb_for(folder, out, ffmpeg=str((cfg.paths or {}).get("ffmpeg") or "ffmpeg"))
        except Exception as exc:  # noqa: BLE001 - a missing still must not break the board
            raise HTTPException(404, f"no still for this part: {exc}") from exc
        if made is None:
            raise HTTPException(404, "no still for this part")
        return FileResponse(made, media_type="image/jpeg",
                            headers={"Cache-Control": "max-age=60"})

    @app.get("/api/projects/{pid}/progress")
    def project_progress(pid: str):
        """How much of each part is filmed, for the board of tiles.

        Only parts with a workspace are read; anything else is reported as untouched rather
        than guessed at.
        """
        project = _load(pid)
        workspaces = project.data.get("workspaces", {})
        parts = {part["id"]: part for part in project.data.get("parts", [])}
        out: dict[str, dict] = {}
        for part_id in workspaces:
            part = parts.get(part_id)
            folder = workspace.workspace_for(project, part_id)
            if folder is None:
                continue
            try:
                out[part_id] = workspace.part_progress(folder, part)
            except Exception as exc:  # noqa: BLE001 - one bad workspace must not blank the board
                out[part_id] = {"state": "error", "scenes": 0, "filmed": 0,
                                "detail": str(exc)[:200]}
        return {"parts": out, "attached": len(workspaces)}

    @app.get("/review")
    def review_view(pid: str = "", part_id: str = ""):
        """Every take of every beat on one screen, playable, with a switch."""
        if not pid or not part_id:
            raise HTTPException(422, "give pid and part_id")
        project = _load(pid)
        part = next((p for p in project.data.get("parts", []) if p["id"] == part_id), None)
        if part is None:
            raise HTTPException(404, "no such part")
        folder = workspace.workspace_for(project, part_id)
        if folder is None:
            return HTMLResponse(review.page(
                project, part,
                note="No workspace attached to this part — attach one from the project view."))
        try:
            timeline = workspace.read_timeline(folder, part)
        except FileNotFoundError:
            return HTMLResponse(review.page(
                project, part,
                note="This workspace has no shots.json — it is not a part workspace."))
        return HTMLResponse(review.page(project, part, timeline))

    @app.post("/api/projects/{pid}/parts/{part_id}/takes/current")
    def set_current_take(pid: str, part_id: str, shot: int = Form(...),
                         beat: int = Form(...), index: int = Form(...)):
        project = _load(pid)
        folder = workspace.workspace_for(project, part_id)
        if folder is None:
            raise HTTPException(404, "no workspace attached to this part")
        try:
            takes.set_current(folder, shot, beat, index)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        view = takes.beat_view(takes.load(folder), folder / "motion", shot, beat)
        return view

    # -------------------------------------------------------- continuity
    @app.get("/api/projects/{pid}/continuity")
    def continuity_summary(pid: str):
        """What the project has established, and what the checker has found."""
        project = _load(pid)
        return continuity.summary(project.dir)

    @app.get("/api/projects/{pid}/parts/{part_id}/continuity")
    def part_continuity(pid: str, part_id: str):
        """Findings for one part, whole and by beat target."""
        project = _load(pid)
        part = next((p for p in project.data.get("parts", []) if p["id"] == part_id), None)
        if part is None:
            raise HTTPException(404, "no such part")
        report = continuity.part_report(project.dir, part_id)
        report["part"] = part
        return report

    # -------------------------------------------------------- manual beats
    @app.post("/api/projects/{pid}/parts/{part_id}/shots/{shot}/beats")
    def save_beats(pid: str, part_id: str, shot: int, beats: list[str] = Body(...)):
        """Write a shot's beats by hand - no Director, no model.

        The old `shots.json` is archived first, exactly as a Director run would,
        and the reply says which frames and clips this change just made stale.
        """
        project = _load(pid)
        folder = workspace.workspace_for(project, part_id)
        if folder is None:
            raise HTTPException(404, "no workspace attached to this part")
        try:
            return beats_mod.save(folder, shot, beats)
        except beats_mod.BeatError as exc:
            raise HTTPException(422, str(exc)) from exc

    # ------------------------------------------------------------- jobs
    @app.get("/api/worker")
    def worker_status():
        beat = worker.read_heartbeat(cfg.data_dir)
        return {"alive": worker.alive(cfg.data_dir), "heartbeat": beat,
                "stop_requested": worker.stop_requested(cfg)}

    @app.post("/api/worker/stop")
    def worker_stop():
        worker.request_stop(cfg)
        return {"stop_requested": True}

    @app.get("/api/projects/{pid}/jobs")
    def list_jobs(pid: str):
        project = _load(pid)
        return jobs.list_for(project.dir)

    @app.post("/api/projects/{pid}/parts/{part_id}/jobs", status_code=201)
    def create_job(pid: str, part_id: str, kind: str = Form(...),
                   targets: str = Form(...), params: str = Form("")):
        project = _load(pid)
        if part_id not in {p["id"] for p in project.data.get("parts", [])}:
            raise HTTPException(422, "no such part in this project")
        beat_targets = [t.strip() for t in targets.split(",") if t.strip()]
        try:
            settings = json.loads(params) if params.strip() else {}
        except ValueError as exc:
            raise HTTPException(422, f"params is not valid JSON: {exc}") from exc
        if kind == "storyboard":
            _home_for_storyboard(pid, part_id)
        try:
            return jobs.create(project.dir, kind, beat_targets,
                               part_id=part_id, params=settings)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    def _home_for_storyboard(pid: str, part_id: str) -> None:
        """A part being storyboarded for the first time gets its workspace inside the
        project. Recorded here, by the one process that writes project.json; the worker
        creates the folder when it writes the shots."""
        with _editing(pid) as project:
            homes = project.data.setdefault("workspaces", {})
            if not homes.get(part_id):
                homes[part_id] = f"{workspace.PARTS_DIR}/{workspace.folder_name(part_id)}"
                project.save()

    @app.post("/api/projects/{pid}/jobs/{job_id}/cancel")
    def cancel_job(pid: str, job_id: str):
        project = _load(pid)
        try:
            return jobs.cancel(project.dir, job_id)
        except FileNotFoundError as exc:
            raise HTTPException(404, "no such job") from exc

    @app.get("/api/media")
    def media(pid: str, part_id: str, rel: str):
        """Serve a file from the part's workspace — nothing outside it."""
        project = _load(pid)
        folder = workspace.workspace_for(project, part_id)
        if folder is None:
            raise HTTPException(404, "no workspace attached to this part")
        root = folder.resolve()
        candidate = (root / rel).resolve()
        if not candidate.is_relative_to(root) or not candidate.is_file():
            raise HTTPException(404, "no such media")
        return FileResponse(candidate)

    if WEB_DIR.exists():
        class _FreshStatic(StaticFiles):
            """No caching for the app's own assets.

            A local app updates when its files change; a cached index.html or app.js
            is how you end up looking at last night's UI after a restart.
            """

            async def get_response(self, path, scope):
                response = await super().get_response(path, scope)
                response.headers["cache-control"] = "no-store"
                return response

        app.mount("/web", _FreshStatic(directory=str(WEB_DIR)), name="web")

        @app.get("/")
        def index():
            response = FileResponse(WEB_DIR / "index.html")
            response.headers["cache-control"] = "no-store"
            return response

    @contextmanager
    def _editing(pid: str):
        """The project, loaded under its lock, for a load-change-save."""
        try:
            lock = store.lock_for(cfg.projects_dir, pid)
        except ValueError as exc:
            raise HTTPException(404, "no such project") from exc
        with lock:
            yield _load(pid)

    def _load(pid: str) -> store.Project:
        try:
            return store.load(cfg.projects_dir, pid)
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(404, "no such project") from exc

    return app


def _refuse_if_attached(project: store.Project, force: bool, what: str) -> None:
    """Refuse to re-split a book while parts have work attached, unless forced.

    A forced re-split keeps each workspace on the part that covers the same text and
    detaches the rest (see `segment.carry_workspaces`); folders are never touched.
    """
    attached = sorted((project.data.get("workspaces") or {}).keys())
    if attached and not force:
        raise HTTPException(
            409,
            "these parts have work attached: " + ", ".join(attached)
            + f" — pass force=true to {what} anyway; a part whose paragraphs change"
            " loses its workspace (the folder is kept)")


def _extract_bytes(name: str, raw: bytes) -> str:
    """Extract from an in-memory upload by giving `ingest` a real temp file."""
    import tempfile

    suffix = Path(name).suffix or ".txt"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as handle:
        handle.write(raw)
        temp_path = Path(handle.name)
    try:
        return ingest.extract(temp_path)
    finally:
        temp_path.unlink(missing_ok=True)


def app_factory() -> FastAPI:
    """Entry point for `uvicorn --factory` and for the desktop window."""
    return create_app()
