"""Projects on disk: one folder per book, `project.json` inside it."""
from __future__ import annotations

import json
import os
import re
import threading
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

PROJECT_FILE = "project.json"


def slugify(title: str, limit: int = 48) -> str:
    text = unicodedata.normalize("NFKD", title or "")
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    text = text[:limit].rstrip("-")
    return text or "untitled"


def now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


@dataclass
class Project:
    dir: Path
    data: dict = field(default_factory=dict)

    @property
    def id(self) -> str:
        return self.dir.name

    @property
    def title(self) -> str:
        return self.data.get("title", self.id)

    @property
    def file(self) -> Path:
        return self.dir / PROJECT_FILE

    @property
    def source_dir(self) -> Path:
        return self.dir / "source"

    @property
    def chapters_file(self) -> Path:
        return self.dir / "chapters.json"

    def save(self) -> Path:
        self.dir.mkdir(parents=True, exist_ok=True)
        self.data["updated"] = now()
        _write(self.data, self.file)
        return self.file


def _write(data: dict, path: Path) -> None:
    # One temp name per writer: two saves sharing `.json.tmp` could interleave.
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def lock_for(root: Path, pid: str) -> threading.Lock:
    """One lock per project, for a load-change-save of project.json.

    The API serves requests on a thread pool, so two edits to one project (the
    look and a workspace attach) could each load the old file and the second
    save would undo the first. Only this process writes project.json.
    """
    key = str(project_dir(root, pid).resolve()).lower()
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.Lock())


def create(root: Path, title: str, author: str | None = None,
           part_size: int = 13, source: dict | None = None) -> Project:
    root = Path(root)
    slug = slugify(title)
    target = root / slug
    if target.exists():
        raise FileExistsError(f"project already exists: {target}")
    target.mkdir(parents=True)
    data = {
        "id": slug,
        "title": title.strip() or slug,
        "author": (author or "").strip(),
        "created": now(),
        "part_size": int(part_size),
        "source": source or {"kind": "none"},
        "look": {"image": None, "voice": None, "style": "", "subject": ""},
        "prompts": {"storyboard": "", "beats": "", "action": ""},
        "chapters": [],
        "parts": [],
    }
    project = Project(dir=target, data=data)
    project.save()
    return project


def project_dir(root: Path, pid: str) -> Path:
    """The folder for a project id, refusing any id that could leave `root`.

    An id names one folder directly inside `root`. On Windows a URL segment may
    carry a backslash or a drive (`..\\x`, `C:x`), which `Path` would happily walk.
    """
    if (not isinstance(pid, str) or not pid or pid in {".", ".."}
            or any(ch in pid for ch in '/\\:\0') or pid != pid.strip()):
        raise ValueError(f"not a project id: {pid!r}")
    return Path(root) / pid


def load(root: Path, pid: str) -> Project:
    target = project_dir(root, pid)
    path = target / PROJECT_FILE
    if not path.exists():
        raise FileNotFoundError(f"no project at {target}")
    return Project(dir=target, data=json.loads(path.read_text(encoding="utf-8")))


def list_all(root: Path) -> list[Project]:
    root = Path(root)
    if not root.exists():
        return []
    projects = []
    for entry in sorted(p for p in root.iterdir() if p.is_dir()):
        path = entry / PROJECT_FILE
        if not path.exists():
            continue
        try:
            projects.append(Project(dir=entry, data=json.loads(path.read_text(encoding="utf-8"))))
        except (OSError, ValueError):
            continue
    return projects


def delete(root: Path, pid: str) -> None:
    import shutil

    target = project_dir(root, pid)
    if not (target / PROJECT_FILE).exists():
        raise FileNotFoundError(pid)
    shutil.rmtree(target)
