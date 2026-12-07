"""Paths and health for this machine.

Everything external — interpreters, ComfyUI, models, the artifact root — lives in
one JSON file so no module hardcodes a literal. `health()` reports what is missing
instead of raising, which is what lets the UI say "not installed".
"""
from __future__ import annotations

import json
import os
from pathlib import Path

APP_NAME = "Opsis"
DEFAULT_PART_SIZE = 13

# The defaults below that live in the user's profile are built from it rather than
# spelled with one machine's user name.
_HOME = Path.home()

DEFAULT_PATHS = {
    "faraday_root": r"C:\Apps\FaradayFilm",
    # comfy_root is the directory (main.py is in it or in ComfyUI/ under it);
    # config.json may spell it comfy_dir instead - both are accepted.
    "comfy_root": r"C:\Apps\FaradayFilm\comfy",
    "comfy_url": "http://127.0.0.1:8189",
    "comfy_python": r"C:\Apps\FaradayFilm\comfy\.venv\Scripts\python.exe",
    "klein_python": str(
        _HOME / r"AppData\Local\Temp\opencode\klein-spike\.venv\Scripts\python.exe"
    ),
    "chatter_python": str(
        _HOME / r"AppData\Local\Temp\opencode\chatterbox-spike\.venv\Scripts\python.exe"
    ),
    "llama_server": r"C:\Apps\Llama Fork\llama-server.exe",
    "klein_gguf": r"C:\Apps\FaradayFilm\models\klein\flux-2-klein-4b-Q4_K_M.gguf",
    "lane_model": str(
        _HOME / (
            r".cache\huggingface\hub\models--lmstudio-community--Qwen3-4B-"
            r"Instruct-2507-GGUF\snapshots\4edb920b6f14e3b9284d4502a6485103d72cde05"
            r"\Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
        )
    ),
}

# Motion defaults for this box: Q3_K_M fits beside a 5-6 GB co-tenant, where
# Q4_K_M does not. A job may override any of these.
DEFAULT_MOTION = {
    "quant": "Q3_K_M",
    "steps": 4,
    "blocks_to_swap": 30,   # 20 fitted on paper and died at sampling start twice;
                            # 30 peaks near 13.5 GB and has rendered four beats running
    "frames": 0,          # 0 = derive the length from the beat
    # ComfyUI is not started below this much free VRAM: a motion beat reserved
    # 10.06 GB on this card, so anything less means something else is resident.
    "min_free_mb": 10240,
}

EXE_KEYS = {"comfy_python", "klein_python", "chatter_python", "llama_server"}


def default_data_dir() -> Path:
    env = os.environ.get("OPSIS_DATA_DIR")
    if env:
        return Path(env)
    local = os.environ.get("LOCALAPPDATA")
    return Path(local) / APP_NAME if local else Path.home() / "AppData" / "Local" / APP_NAME


def _as_path_value(value):
    """A URL stays a string; everything else is a filesystem path.

    `paths` holds both (services are configured by URL, interpreters by path), so
    the distinction has to survive the coercion to Path.
    """
    if isinstance(value, str) and "://" in value:
        return value
    return Path(value)


class Config:
    def __init__(self, data_dir: Path, paths: dict, part_size: int = DEFAULT_PART_SIZE,
                 config_path: Path | None = None, motion: dict | None = None,
                 hotswap: bool = True):
        self.data_dir = Path(data_dir)
        self.paths = {k: _as_path_value(v) for k, v in paths.items()}
        self.part_size = int(part_size)
        self.motion = {**DEFAULT_MOTION, **(motion or {})}
        # Only the model a job needs stays on the card; see opsis/hotswap.py.
        self.hotswap = bool(hotswap)
        self.config_path = Path(config_path) if config_path else self.data_dir / "config.json"

    # -- locations ---------------------------------------------------------
    @property
    def projects_dir(self) -> Path:
        return self.data_dir / "projects"

    @property
    def runtime_dir(self) -> Path:
        return self.data_dir / "runtime"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.projects_dir.mkdir(parents=True, exist_ok=True)

    # -- persistence -------------------------------------------------------
    def save(self) -> Path:
        self.ensure_dirs()
        payload = {
            "part_size": self.part_size,
            "hotswap": self.hotswap,
            "motion": self.motion,
            "paths": {k: str(v) for k, v in self.paths.items()},
        }
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.config_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=1), encoding="utf-8")
        os.replace(tmp, self.config_path)
        return self.config_path

    # -- health ------------------------------------------------------------
    def health(self) -> dict:
        report = {}
        for key, path in self.paths.items():
            if isinstance(path, str):      # a service URL, not a file to look for
                report[key] = {"ok": True, "path": path, "detail": ""}
                continue
            try:
                ok = path.exists()
                detail = "" if ok else f"missing: {path}"
            except OSError as exc:  # e.g. invalid path characters
                ok, detail = False, str(exc)
            report[key] = {"ok": ok, "path": str(path), "detail": detail}
        return report

    def missing(self) -> list[str]:
        return [k for k, v in self.health().items() if not v["ok"]]

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Config(data_dir={self.data_dir!r}, part_size={self.part_size})"


def load(config_path: Path | None = None, data_dir: Path | None = None,
         paths: dict | None = None, part_size: int | None = None,
         motion: dict | None = None) -> Config:
    """Load config, merging file values, explicit overrides and defaults.

    Precedence: explicit arguments, then the file, then DEFAULT_PATHS.
    """
    data_dir = Path(data_dir) if data_dir else default_data_dir()
    config_path = Path(config_path) if config_path else data_dir / "config.json"

    merged = dict(DEFAULT_PATHS)
    stored_part = None
    stored_motion: dict = {}
    stored_hotswap = True
    if config_path.exists():
        try:
            raw = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        for key, value in (raw.get("paths") or {}).items():
            if value:
                merged[key] = value
        stored_part = raw.get("part_size")
        stored_motion = raw.get("motion") or {}
        if "hotswap" in raw:
            stored_hotswap = bool(raw.get("hotswap"))

    if paths:
        for key, value in paths.items():
            if value is None:
                merged.pop(key, None)
            else:
                merged[key] = str(value)

    size = part_size if part_size is not None else (stored_part or DEFAULT_PART_SIZE)
    motion_settings = {**stored_motion, **(motion or {})}
    return Config(data_dir=data_dir, paths=merged, part_size=size,
                  config_path=config_path, motion=motion_settings,
                  hotswap=stored_hotswap)
