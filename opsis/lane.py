"""The storyboard lane: a small local model on 8091.

Qwen3-4B through `llama-server`, the same lane the old pipeline used for
storyboards and beats. Measured 4.9 GB of VRAM on this box (the context is most of it), which is a
third of the card - so a text job stops it when it finishes instead of leaving
it resident while motion renders.

HTTP goes through injected callables so tests never start a server.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import proc

DEFAULT_URL = "http://127.0.0.1:8091"
STARTUP_SECONDS = 180
ALIAS = "opsida-director"


def _http_json(url: str, payload: dict | None = None, timeout: float = 30.0):
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json"} if data else {}
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8", errors="replace"))


class LaneError(RuntimeError):
    pass


class Lane:
    def __init__(self, base_url: str = DEFAULT_URL, *, exe: Path | None = None,
                 model: Path | None = None, log_path: Path | None = None,
                 get_json=None, post_json=None, context: int = 16384):
        self.base_url = base_url.rstrip("/")
        self.exe = Path(exe) if exe else None
        self.model = Path(model) if model else None
        self.log_path = Path(log_path) if log_path else None
        self.context = context
        self.get_json = get_json or (lambda url: _http_json(url, None, 5.0))
        self.post_json = post_json or (lambda url, payload: _http_json(url, payload, 300.0))

    # -- lifecycle -----------------------------------------------------
    def up(self) -> bool:
        try:
            self.get_json(f"{self.base_url}/health")
            return True
        except Exception:
            return False

    def ensure(self, timeout: float = STARTUP_SECONDS) -> "Lane":
        if self.up():
            return self
        if not self.exe or not Path(self.exe).exists():
            raise LaneError(f"llama-server is missing: {self.exe}")
        if not self.model or not Path(self.model).exists():
            raise LaneError(f"the storyboard model is missing: {self.model}")
        child = proc.spawn([str(self.exe), "-m", str(self.model), "--device", "ROCm0",
                    "--host", "127.0.0.1", "--port",
                    self.base_url.rsplit(":", 1)[-1], "-c", str(self.context),
                    "--jinja", "--no-warmup", "--alias", ALIAS],
                   log_path=self.log_path)
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.up():
                return self
            if child.poll() is not None:
                raise LaneError(f"llama-server exited with code {child.returncode} before "
                                f"answering on {self.base_url}")
            time.sleep(3)
        # Left running, it would keep its VRAM and hold the port for the next try.
        child.kill()
        try:
            child.wait(timeout=10)
        except Exception:  # noqa: BLE001 - best effort; the error below is the news
            pass
        raise LaneError(f"the storyboard lane did not answer on {self.base_url}")

    def stop(self) -> None:
        port = self.base_url.rsplit(":", 1)[-1]
        proc.run(["powershell", "-NoProfile", "-Command",
                  f"(Get-NetTCPConnection -LocalPort {port} -State Listen "
                  f"-EA SilentlyContinue).OwningProcess | ForEach-Object "
                  f"{{ Stop-Process -Id $_ -Force }}"], check=False, timeout=60)

    # -- work ----------------------------------------------------------
    def chat(self, messages: list[dict], *, temperature: float = 0.6,
             max_tokens: int = 900, response_format: dict | None = None) -> str:
        """The reply text. `response_format` (a JSON schema) makes llama-server hold the
        reply to that shape while it generates."""
        payload = {"model": ALIAS, "temperature": temperature, "max_tokens": max_tokens,
                   "stream": False, "messages": messages}
        if response_format is not None:
            payload["response_format"] = response_format
        try:
            response = self.post_json(f"{self.base_url}/v1/chat/completions", payload)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:400]
            raise LaneError(f"the lane rejected the request: {detail}") from exc
        except Exception as exc:  # noqa: BLE001 - connection refused lands here
            raise LaneError(f"the lane did not answer: {exc}") from exc
        try:
            return response["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LaneError(f"unexpected lane response: {str(response)[:300]}") from exc


def client(cfg, log_path: Path | None = None) -> Lane:
    port = 8091
    return Lane(f"http://127.0.0.1:{port}",
                exe=cfg.paths.get("llama_server"),
                model=cfg.paths.get("lane_model"),
                log_path=log_path)
