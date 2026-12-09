"""ComfyUI's lifecycle, as a client.

The worker owns Comfy: it starts it only when a render needs it, waits for it to
answer, submits a graph, polls for the result, and can stop it again to give the
VRAM back. The server flag matters - `--disable-dynamic-vram`, or renders wedge.

`Supervisor` is what makes "one ComfyUI, and no mystery deaths" true:

- it adopts the server that is already answering instead of starting a second one;
- it reaps every other ComfyUI aimed at this port (the ones nothing ever collected,
  which is how three copies once loaded the same 10 GB model at the same time);
- it refuses to start when the card is already held, and names the holder;
- it treats a bound socket as nothing - readiness is `/system_stats`, not accept();
- it remembers the exit code and the last log lines when the child dies, and writes
  them into the job log, so the next failure is diagnosable from the job alone.

HTTP goes through two injected callables (`get_json`, `post_json`) and every look at
the machine goes through an injected callable too, so tests drive all of this with a
fake HTTP endpoint and a fake process list: no GPU, no server, no Windows.

Why there is no automatic retry after a death: see `docs/comfy-reliability.md`. A
death here is either an external kill (a second actor on the port) or a native abort
while weights are being assigned to the card. Neither is proven to be cheap to retry,
and retrying blind is what multiplied the instances in the first place.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import proc

DEFAULT_URL = "http://127.0.0.1:8189"
STARTUP_SECONDS = 180
POLL_SECONDS = 3.0
# A motion beat reserved 10.06 GB of the card ("Max reserved memory" in a healthy
# render log), so less free than this means a co-tenant and the render will not fit.
MIN_FREE_MB = 10240
DEATH_TAIL_LINES = 20

# Things that hold the card, most specific first. Used to name the holder in the
# message a person reads in the job detail.
HEAVY = (
    ("llama-server", "the storyboard lane (llama-server)"),
    ("opsis.pipeline.keyframes", "the keyframe renderer"),
    ("klein-spike", "the keyframe renderer"),
    ("opsis.pipeline.narration", "the voice renderer"),
    ("chatterbox", "the voice renderer"),
    ("main.py", "another ComfyUI"),
)

VRAM_CODE = ("import torch\n"
             "free, total = torch.cuda.mem_get_info()\n"
             "print(int(free // (1024 * 1024)), int(total // (1024 * 1024)))\n")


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


class Interrupted(ComfyError):
    """The caller asked to stop; the prompt was taken out of Comfy's queue."""


# ----------------------------------------------------------------- helpers

def _tail(path: Path | None, lines: int = DEATH_TAIL_LINES) -> list[str]:
    """The last non-blank lines of a log, tolerating a file that is still open."""
    if not path:
        return []
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return [line for line in text.splitlines() if line.strip()][-lines:]


def _aimed_at(command: str, port: str) -> bool:
    """Is this command line a ComfyUI main.py listening on `port`?"""
    command = (command or "").lower()
    if "main.py" not in command:
        return False
    return f"--port {port}" in command or f"--port={port}" in command


def _describe(command: str) -> str:
    low = (command or "").lower()
    for needle, label in HEAVY:
        if needle in low:
            return label
    return "another program"


def _explain(code: int) -> str:
    """Turn an exit code into the sentence that saves the next investigation."""
    if code in (-1, 4294967295, 0xFFFFFFFF):
        return ("that is TerminateProcess: something outside Comfy killed it "
                "(Stop-Process, a task, or another job's hotswap), so there is no "
                "traceback to find")
    if code == 1:
        return ("code 1 is ComfyUI's own SystemExit, usually 'Port ... already in "
                "use' because a second instance tried to bind the same port")
    if code < 0:
        return f"that is a native crash (0x{code & 0xFFFFFFFF:X}), not a Python error"
    return "ComfyUI exited on its own; its own last lines are above"


def vram_free_mb(python: Path | None):
    """A callable that reports (free_mb, total_mb) through the Comfy interpreter.

    torch is installed only in Comfy's virtualenv, so the probe borrows that
    interpreter instead of importing torch into the worker. Returns None when no
    interpreter is configured; the probe itself returns None when it cannot tell,
    and a probe that cannot tell never blocks a render.
    """
    if not python:
        return None

    def probe():
        try:
            result = proc.run([str(python), "-c", VRAM_CODE], check=False, timeout=300)
        except Exception:  # noqa: BLE001 - a missing interpreter is not a refusal
            return None
        for line in (result.stdout or "").splitlines():
            bits = line.split()
            if len(bits) == 2 and bits[0].isdigit() and bits[1].isdigit():
                return int(bits[0]), int(bits[1])
        return None

    return probe


# ------------------------------------------------------------- supervisor

class Supervisor:
    """Exactly one ComfyUI on a port, and an account of how one died."""

    def __init__(self, owner: "Comfy", *, processes=None, port_owner=None, kill=None,
                 ancestors=None, parents=None,
                 vram_probe=None, log_path: Path | None = None,
                 min_free_mb: int = MIN_FREE_MB, clock=time.time, sleep=time.sleep,
                 poll_interval: float = POLL_SECONDS):
        self.owner = owner                  # the client: base_url, app_dir, python
        self.processes = processes          # () -> [(pid, command)]
        self.port_owner = port_owner        # (port) -> pid | None
        self.kill = kill                    # (pid) -> bool
        self.ancestors = ancestors          # (pid) -> set[int], injected for tests
        self.parents = parents              # () -> {pid: parent}, injected for tests
        self.vram_probe = vram_probe        # () -> (free_mb, total_mb) | None
        self.log_path = Path(log_path) if log_path else None
        self.min_free_mb = int(min_free_mb)
        self.clock = clock
        self.sleep = sleep
        self.poll_interval = poll_interval
        self.handle = None                  # the child this worker started, if any
        self.pid: int | None = None
        self.adopted = False
        self.adopted_pid: int | None = None
        self.notes: list[str] = []
        self.reaped: list[int] = []
        self._death = ""

    # -- writing it down ------------------------------------------------
    @property
    def port(self) -> str:
        return self.owner.base_url.rsplit(":", 1)[-1]

    def note(self, text: str) -> None:
        """One line for the job log and for the message a person reads."""
        line = f"comfy supervisor: {text}"
        self.notes.append(line)
        if not self.log_path:
            return
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.log_path, "a", encoding="utf-8", errors="replace") as handle:
                handle.write("=== " + line + "\n")
        except OSError:
            pass

    # -- looking at the machine ----------------------------------------
    def matches(self) -> list[tuple[int, str]]:
        """Every live ComfyUI pointed at this port."""
        if self.processes is None:
            return []
        try:
            found = list(self.processes())
        except Exception:  # noqa: BLE001 - a failed query must not stop a render
            return []
        return [(pid, command) for pid, command in found
                if _aimed_at(command, self.port)]

    def consumers(self) -> list[tuple[int, str]]:
        """Processes that plausibly hold the card, excluding our own child."""
        if self.processes is None:
            return []
        try:
            found = list(self.processes())
        except Exception:  # noqa: BLE001
            return []
        held = []
        for pid, command in found:
            if self.pid is not None and pid == self.pid:
                continue
            low = (command or "").lower()
            if any(needle in low for needle in (n for n, _ in HEAVY)):
                held.append((pid, command))
        return held

    def listener(self) -> int | None:
        """The pid that owns the listening socket, when that can be known."""
        if self.port_owner is None:
            return None
        try:
            pid = self.port_owner(int(self.port))
        except Exception:  # noqa: BLE001
            return None
        return pid or None

    # -- the four jobs --------------------------------------------------
    def adopt(self) -> None:
        """Take over the server that already answers; kill every other copy."""
        pid = self.listener()
        if self.handle is not None and self.poll() is None:
            # The answering server is the child this worker started: there is
            # nothing to take over, and its handle must be kept - it is what can
            # explain a death later.
            if pid is not None:
                self.reap(keep=pid)
            return
        self.adopted = True
        self.adopted_pid = pid
        self.handle = None
        self.pid = None
        self.note("adopted the ComfyUI already answering on " + self.owner.base_url
                  + (f" (pid {pid})" if pid else " (its pid could not be read)"))
        if pid is not None:
            self.reap(keep=pid)

    def reap(self, keep: int | None = None) -> list[int]:
        """Kill every ComfyUI on this port except `keep` and `keep`'s own family.

        A uv venv's python.exe is a trampoline: it starts the base interpreter with the
        same command line, so the one server appears twice in a command-line match. Killing
        "the other copy" then kills the parent of the instance that was meant to be kept,
        and the server dies with it - TerminateProcess, exit code 4294967295, no traceback
        in Comfy's own log, which is exactly the fingerprint of four lost renders. So the
        whole family of the kept pid is left alone, not just the pid itself.
        """
        killed: list[int] = []
        if self.kill is None:
            return killed
        family = self.parents() if self.parents else {}
        protected: set[int] = set()

        def add_family(root: int) -> None:
            """root, its ancestors and its descendants: one server, both ends.

            Ancestors are added by name, descendants by walking down from root only.
            Walking down from an ancestor would pull in every sibling process on the
            machine, because everything's parent is an ancestor of the anchor.
            """
            ancestors_of_root = self.ancestors(root) if self.ancestors else set()
            protected.add(root)
            protected.update(ancestors_of_root)
            below = {root}
            grew = True
            while grew:
                grew = False
                for pid, parent in family.items():
                    if parent in below and pid not in below:
                        below.add(pid)
                        grew = True
            protected.update(below)

        for anchor in (keep, self.pid):
            if anchor is not None:
                add_family(int(anchor))
        # Never reap the tree that is running us: the worker and its shell are family.
        add_family(os.getpid())
        for pid, command in self.matches():
            if pid in protected:
                continue
            try:
                self.kill(pid)
            except Exception:  # noqa: BLE001
                continue
            killed.append(pid)
            self.note(f"reaped stray ComfyUI pid {pid} on port {self.port}")
        self.reaped.extend(killed)
        return killed

    def preflight(self) -> None:
        """Refuse to start on a taken card, naming who took it."""
        if self.vram_probe is None:
            return
        try:
            reading = self.vram_probe()
        except Exception:  # noqa: BLE001
            return
        if not reading:
            return
        try:
            free_mb, total_mb = reading
        except (TypeError, ValueError):
            return
        if free_mb is None or int(free_mb) >= self.min_free_mb:
            return
        holders = self.consumers()
        who = ", ".join(f"{_describe(command)} pid {pid}" for pid, command in holders[:3])
        who = who or "another program"
        self.note(f"refusing to start: {who} is holding the card")
        raise ComfyError(
            f"not starting ComfyUI: only {free_mb} MB of {total_mb} MB VRAM is free "
            f"and {who} is holding the card. A motion beat needs about "
            f"{self.min_free_mb} MB. Stop it (with hotswap on, a motion job stops the "
            f"lane for you), or finish that job first, then re-queue this one.")

    def start(self, app_dir: Path) -> None:
        """Spawn the one server, remembering the handle that can explain a death."""
        self.handle = proc.spawn(
            [str(self.owner.python), "main.py", "--port", self.port,
             "--disable-dynamic-vram"],
            cwd=app_dir, log_path=self.log_path)
        pid = getattr(self.handle, "pid", None)
        self.pid = pid if isinstance(pid, int) else None
        self.adopted = False
        self._death = ""
        self.note(f"started ComfyUI pid {self.pid} on port {self.port}")

    def poll(self) -> int | None:
        """The child's exit code once it has exited, else None."""
        if self.handle is None:
            return None
        try:
            code = self.handle.poll()
        except Exception:  # noqa: BLE001
            return None
        return code if isinstance(code, int) else None

    def death_report(self) -> str:
        """Why the server is gone, in words that name the next step."""
        code = self.poll()
        if code is None:
            head = ("ComfyUI stopped answering; it was adopted, not started by this "
                    "worker, so there is no exit code to report" if self.adopted
                    else "ComfyUI stopped answering")
            return self._remember(head)
        bits = [f"ComfyUI (pid {self.pid}) exited with code {code}", _explain(code)]
        tail = _tail(self.log_path)
        if tail:
            bits.append("last log lines: " + " / ".join(tail[-6:]))
        else:
            bits.append(f"no log to read at {self.log_path}")
        return self._remember(". ".join(bits))

    def _remember(self, text: str) -> str:
        self._death = text
        self.note(text)
        return text

    def forget(self) -> None:
        self.handle = None
        self.pid = None
        self.adopted = False
        self.adopted_pid = None

    # -- the sequence ---------------------------------------------------
    def ensure(self, timeout: float = STARTUP_SECONDS) -> None:
        """One ComfyUI, really answering, or a ComfyError that says why not."""
        owner = self.owner
        if owner.up():
            self.adopt()
            return
        app_dir = owner.app_dir
        if app_dir is None:
            raise ComfyError(
                f"ComfyUI is not running, and main.py is in neither "
                f"{owner.comfy_root} nor {owner.comfy_root}\\ComfyUI")
        if not owner.python or not Path(owner.python).exists():
            raise ComfyError(f"ComfyUI's python is missing: {owner.python}")
        self.preflight()
        # Nothing may hold the port: a leftover that is bound but never answered
        # would make the new instance exit with "port already in use".
        holder = self.listener()
        self.reap(keep=None)
        if holder is not None and holder not in self.reaped:
            raise ComfyError(
                f"port {self.port} is held by pid {holder}, which never answered "
                f"/system_stats and is not a ComfyUI this worker can vouch for. Stop "
                f"that process, or point paths.comfy_url at a free port.")
        self.start(app_dir)
        deadline = self.clock() + float(timeout)
        while self.clock() < deadline:
            if owner.up():                  # /system_stats, not a bare socket
                return
            if self.poll() is not None:
                raise ComfyError(self.death_report())
            self.sleep(self.poll_interval)
        raise ComfyError(
            f"ComfyUI did not answer on {owner.base_url} within {timeout:.0f}s"
            + (f"; {self.death_report()}" if self.poll() is not None else ""))


class Comfy:
    def __init__(self, base_url: str = DEFAULT_URL, *, comfy_root: Path | None = None,
                 python: Path | None = None, log_path: Path | None = None,
                 get_json=None, post_json=None, processes=None, port_owner=None,
                 kill=None, vram_probe=None, min_free_mb: int = MIN_FREE_MB,
                 clock=time.time, sleep=time.sleep):
        self.base_url = base_url.rstrip("/")
        self.comfy_root = Path(comfy_root) if comfy_root else None
        self.python = Path(python) if python else None
        self.log_path = Path(log_path) if log_path else None
        self.get_json = get_json or (lambda url, timeout=15.0: _http_json(url, timeout))
        self.post_json = post_json or (lambda url, payload, timeout=15.0:
                                       _http_json(url, timeout, payload))
        # No probes passed means an inert supervisor: the tests that build a client
        # directly never touch the machine, and `client(cfg)` wires the real ones.
        self.supervisor = Supervisor(
            self, processes=processes, port_owner=port_owner, kill=kill,
            vram_probe=vram_probe, log_path=self.log_path, min_free_mb=min_free_mb,
            clock=clock, sleep=sleep)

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
        """True only when /system_stats answers like ComfyUI.

        A socket that merely accepts is not Comfy: a stray or a half-booted copy
        must not be adopted, and a port held by something else must not pass for
        readiness (there is a test for each).
        """
        try:
            stats = self.get_json(f"{self.base_url}/system_stats", timeout=3.0)
        except Exception:
            return False
        return isinstance(stats, dict) and ("system" in stats or "devices" in stats)

    def ensure(self, timeout: float = STARTUP_SECONDS) -> "Comfy":
        self.supervisor.ensure(timeout)
        return self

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

    def interrupt(self, prompt_id: str) -> None:
        """Take a prompt out of Comfy's queue, and stop it if it is the one running.

        Without this a cancelled or timed-out render keeps the GPU busy until it
        finishes. Best effort: Comfy may already be gone.
        """
        for path, payload in (("/queue", {"delete": [prompt_id]}),
                              ("/interrupt", {"prompt_id": prompt_id})):
            try:
                self.post_json(f"{self.base_url}{path}", payload)
            except Exception:  # noqa: BLE001
                pass

    def wait(self, prompt_id: str, *, timeout: float = 1800.0,
             poll: float = 5.0, should_stop=None) -> Path:
        deadline = time.time() + timeout
        missed = 0
        while time.time() < deadline:
            if should_stop is not None and should_stop():
                self.interrupt(prompt_id)
                raise Interrupted(f"stopped while Comfy was rendering {prompt_id}")
            # A child we started is checked cheaply and fails at once: waiting out
            # three refused polls for a process that is provably gone helps nobody.
            if self.supervisor.poll() is not None:
                raise ComfyError(
                    f"Comfy stopped answering while {prompt_id} was rendering: "
                    f"{self.supervisor.death_report()}")
            try:
                entry = self.history(prompt_id)
            except Exception as exc:  # noqa: BLE001 - connection refused lands here
                missed += 1
                if missed >= 3:
                    raise ComfyError(
                        f"Comfy stopped answering while {prompt_id} was rendering "
                        f"({exc}): {self.supervisor.death_report()}") from exc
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
        self.interrupt(prompt_id)
        raise ComfyError(f"Comfy did not finish {prompt_id} within {timeout:.0f}s")

    def stop(self) -> bool:
        """Stop the server on this port, whoever started it.

        True when there was one to stop, which is what `hotswap` reports. Going
        by the port rather than by a remembered handle is deliberate: the whole
        problem was copies that nothing owned.
        """
        sup = self.supervisor
        pid = sup.listener()
        if pid is None and sup.pid is not None and sup.poll() is None:
            pid = sup.pid
        if pid is None:
            return False
        if sup.kill is not None:
            sup.kill(pid)
        sup.note(f"stopped ComfyUI pid {pid}")
        sup.forget()
        return True


def client(cfg, log_path: Path | None = None) -> Comfy:
    """Build the client from config paths, with the machine probes wired in."""
    root = cfg.paths.get("comfy_dir") or cfg.paths.get("comfy_root")
    url = str(cfg.paths.get("comfy_url") or DEFAULT_URL)
    port = os.environ.get("OPSIS_COMFY_PORT")
    if port:
        url = f"http://127.0.0.1:{port}"
    python = cfg.paths.get("comfy_python")
    motion = getattr(cfg, "motion", {}) or {}
    return Comfy(url,
                 comfy_root=root,
                 python=python,
                 log_path=log_path,
                 processes=proc.processes,
                 port_owner=proc.port_owner,
                 kill=proc.kill_pid,
                 vram_probe=vram_free_mb(python),
                 min_free_mb=int(motion.get("min_free_mb") or MIN_FREE_MB))
