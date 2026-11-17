"""ComfyUI's lifecycle, as a client.

The worker owns Comfy: it starts it only when a render needs it, waits for it to
answer, submits a graph, polls for the result, and can stop it again to give the
VRAM back. The server flag matters — `--disable-dynamic-vram`, or renders wedge.

HTTP goes through two injected callables (`get_json`, `post_json`) so tests can
drive it without a server, and so no module here needs to know about httpx.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import proc

DEFAULT_URL = "http://127.0.0.1:8188"
STARTUP_SECONDS = 180


def _http_json(url: str, timeout: float = 15.0, payload: dict | None = None):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = response.read().decode("utf-8", errors="replace")
    return json.loads(body) if body.strip() else {}


class ComfyError(RuntimeError):
    pass


class Comfy:
    def __init__(self, base_url: str = DEFAULT_URL, *, comfy_root: Path | None = None,
                 python: Path | None = None, log_path: Path | None = None,
                 get_json=None, post_json=None):
        self.base_url = base_url.rstrip("/")
        self.comfy_root = Path(comfy_root) if comfy_root else None
        self.python = Path(python) if python else None
        self.log_path = Path(log_path) if log_path else None
        self.get_json = get_json or (lambda url, timeout=15.0: _http_json(url, timeout))
        self.post_json = post_json or (lambda url, payload, timeout=15.0:
                                       _http_json(url, timeout, payload))

    # -- lifecycle -----------------------------------------------------
    @property
    def app_dir(self) -> Path | None:
        """Where main.py lives: either <comfy_root>/main.py or <comfy_root>/ComfyUI/."""
        if not self.comfy_root:
            return None
        for candidate in (self.comfy_root, self.comfy_root / "ComfyUI"):
            if (candidate / "main.py").exists():
                return candidate
        return None

    def up(self) -> bool:
        try:
            self.get_json(f"{self.base_url}/system_stats", timeout=3.0)
            return True
        except Exception:
            return False

    def ensure(self, timeout: float = STARTUP_SECONDS) -> "Comfy":
        if self.up():
            return self
        app_dir = self.app_dir
        if app_dir is None:
            raise ComfyError(
                f"ComfyUI is not running, and main.py is in neither "
                f"{self.comfy_root} nor {self.comfy_root}\\ComfyUI")
        if not self.python or not Path(self.python).exists():
            raise ComfyError(f"ComfyUI's python is missing: {self.python}")
        proc.spawn([str(self.python), "main.py", "--port",
                    self.base_url.rsplit(":", 1)[-1], "--disable-dynamic-vram"],
                   cwd=app_dir, log_path=self.log_path)
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.up():
                return self
            time.sleep(3)
        raise ComfyError(f"ComfyUI did not answer on {self.base_url} within {timeout:.0f}s")

    # -- work ----------------------------------------------------------
    def has_nodes(self, names: list[str]) -> list[str]:
        """Node classes Comfy does not have. Empty when it cannot tell."""
        try:
            info = self.get_json(f"{self.base_url}/object_info", timeout=30.0)
        except Exception:
            return []
        if not isinstance(info, dict) or not info:
            return []
        return [name for name in names if name not in info]

    def submit(self, graph: dict) -> str:
        try:
            response = self.post_json(f"{self.base_url}/prompt", {"prompt": graph})
        except urllib.error.HTTPError as exc:  # comfy answers 400 with the reason
            detail = exc.read().decode("utf-8", errors="replace")[:600]
            raise ComfyError(f"Comfy rejected the graph: {detail}") from exc
        prompt_id = (response or {}).get("prompt_id")
        if not prompt_id:
            raise ComfyError(f"Comfy accepted nothing: {response}")
        return prompt_id

    def history(self, prompt_id: str) -> dict | None:
        data = self.get_json(f"{self.base_url}/history/{prompt_id}", timeout=20.0)
        return data.get(prompt_id)

    def output_for(self, entry: dict, node: str = "16") -> Path | None:
        """Newest saved file produced by the graph's writer node."""
        outputs = (entry or {}).get("outputs") or {}
        base = self.app_dir / "output" if self.app_dir else None
        if base is None:
            return None
        for item in outputs.get(node, {}).get("gifs", []) or []:
            name = item.get("subpath") or item.get("filename")
            if not name:
                continue
            candidate = base / name
            if candidate.exists():
                return candidate
            plain = base / Path(name).name
            if plain.exists():
                return plain
        return None

    def wait(self, prompt_id: str, *, timeout: float = 1800.0,
             poll: float = 5.0) -> Path:
        deadline = time.time() + timeout
        missed = 0
        while time.time() < deadline:
            try:
                entry = self.history(prompt_id)
            except Exception as exc:  # noqa: BLE001 - connection refused lands here
                missed += 1
                if missed >= 3:
                    raise ComfyError(
                        f"Comfy stopped answering while {prompt_id} was rendering "
                        f"({exc})") from exc
                time.sleep(poll)
                continue
            missed = 0
            if entry:
                status = (entry.get("status") or {}).get("status_str")
                if status == "error":
                    raise ComfyError(f"Comfy reported an error for {prompt_id}")
                found = self.output_for(entry)
                if found:
                    return found
                raise ComfyError(f"Comfy finished {prompt_id} with no output file")
            time.sleep(poll)
        raise ComfyError(f"Comfy did not finish {prompt_id} within {timeout:.0f}s")

    def stop(self) -> None:
        """Ask Comfy to shut down by ending the process that listens on its port."""
        port = self.base_url.rsplit(":", 1)[-1]
        proc.run(["powershell", "-NoProfile", "-Command",
                  f"(Get-NetTCPConnection -LocalPort {port} -State Listen "
                  f"-EA SilentlyContinue).OwningProcess | ForEach-Object "
                  f"{{ Stop-Process -Id $_ -Force }}"], check=False)


def client(cfg, log_path: Path | None = None) -> Comfy:
    """Build the client from config paths, without starting anything."""
    import os

    port = os.environ.get("OPSIS_COMFY_PORT", "8188")
    return Comfy(f"http://127.0.0.1:{port}",
                 comfy_root=cfg.paths.get("comfy_root"),
                 python=cfg.paths.get("comfy_python"),
                 log_path=log_path)
