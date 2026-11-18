"""The ComfyUI supervisor: one server, no strays, and a death you can read.

No GPU, no ComfyUI, no Windows: every look at the machine is an injected callable
(a fake process list, a fake port owner, a scripted HTTP endpoint), and the child
process is a fake handle. That is the point of the design - the rules that were
missing (adopt, reap, preflight, real readiness, record the exit code) are rules,
not syscalls, so they are all testable on a runner with no card.
"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from opsis import comfy

DEFAULT_PORT = int(comfy.DEFAULT_URL.rsplit(":", 1)[-1])


class FakeChild:
    """The bits of subprocess.Popen the supervisor is allowed to use."""

    def __init__(self, pid: int = 4242, exit_code: int | None = None):
        self.pid = pid
        self.exit_code = exit_code

    def poll(self):
        return self.exit_code


def answering(*replies):
    """A get_json that hands out its script: a dict answers, an exception raises."""
    queue = list(replies)

    def get_json(url, timeout=15.0):
        if not queue:
            raise OSError("no answer scripted for " + url)
        item = queue.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    return get_json


def comfy_process(port: int | None = None, exe: str = r"C:\comfy\.venv\Scripts\python.exe"):
    # Follow the client's default rather than restating it: when Opsis moved off 8188
    # (FaradayFilm's scripts kill whatever holds 8188) these fixtures silently stopped
    # speaking the same port as the code under test.
    port = DEFAULT_PORT if port is None else port
    return f'"{exe}" main.py --port {port} --disable-dynamic-vram'


STATS = {"system": {"os": "nt"}, "devices": [{"name": "AMD Radeon RX 9070 XT"}]}


class SupervisorTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "comfy"
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "main.py").write_text("", encoding="utf-8")
        self.python = self.root / "python.exe"
        self.python.write_bytes(b"")
        self.log = Path(self.tmp.name) / "job.log"
        self.log.write_text("=== motion 1234 targets=01_0\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def build(self, *, replies, processes=None, port_owner=None, kill=None,
              vram_probe=None, min_free_mb=comfy.MIN_FREE_MB, log_path=None):
        return comfy.Comfy(
            comfy.DEFAULT_URL, comfy_root=self.root, python=self.python,
            log_path=log_path, get_json=answering(*replies),
            processes=processes, port_owner=port_owner, kill=kill,
            vram_probe=vram_probe, min_free_mb=min_free_mb,
            sleep=lambda seconds: None)

    def logged(self) -> str:
        return self.log.read_text(encoding="utf-8")


class AdoptAndReapTest(SupervisorTestCase):
    def test_adopts_the_server_that_is_already_answering(self):
        spawned = mock.Mock()
        client = self.build(replies=[STATS], processes=lambda: [],
                            port_owner=lambda port: 111, kill=lambda pid: True,
                            log_path=self.log)
        with mock.patch("opsis.comfy.proc.spawn", spawned):
            self.assertIs(client.ensure(timeout=1), client)
        self.assertFalse(spawned.called, "a second ComfyUI was started beside a live one")
        self.assertTrue(client.supervisor.adopted)
        self.assertIn("adopted", self.logged())

    def test_reaps_a_stray_it_did_not_start(self):
        killed = []
        client = self.build(
            replies=[STATS],
            processes=lambda: [(111, comfy_process()), (222, comfy_process()),
                               (333, r"C:\Windows\explorer.exe")],
            port_owner=lambda port: 111, kill=killed.append, log_path=self.log)
        client.ensure(timeout=1)
        self.assertEqual(killed, [222], "the listener was killed, or the stray was left")
        self.assertIn("reaped stray ComfyUI pid 222", self.logged())

    def test_leaves_another_port_alone(self):
        killed = []
        client = self.build(
            replies=[STATS],
            processes=lambda: [(111, comfy_process()), (444, comfy_process(port=DEFAULT_PORT + 1))],
            port_owner=lambda port: 111, kill=killed.append)
        client.ensure(timeout=1)
        self.assertEqual(killed, [])

    def test_a_bound_port_without_stats_is_not_ready(self):
        """A socket that accepts is not ComfyUI: it is a leftover to be cleared."""
        killed = []
        spawned = FakeChild(pid=901)
        client = self.build(
            replies=[OSError("404 /system_stats"), STATS],
            processes=lambda: [(900, comfy_process())],
            port_owner=lambda port: 900, kill=killed.append,
            log_path=self.log)
        with mock.patch("opsis.comfy.proc.spawn", return_value=spawned) as spawn:
            client.ensure(timeout=5)
        self.assertTrue(spawn.called, "a bound-but-silent port was taken for readiness")
        self.assertEqual(killed, [900], "the silent holder was left on the port")
        self.assertFalse(client.supervisor.adopted)

    def test_a_second_ensure_keeps_the_handle_of_the_server_it_started(self):
        """Adopting on every ensure() must not throw away the handle that explains
        a death - a motion job calls ensure() twice before it renders anything."""
        child = FakeChild(pid=930)
        client = self.build(replies=[OSError("refused"), STATS, STATS],
                            processes=lambda: [(930, comfy_process())],
                            port_owner=lambda port: 930, kill=lambda pid: True)
        with mock.patch("opsis.comfy.proc.spawn", return_value=child) as spawn:
            client.ensure(timeout=5)
            client.ensure(timeout=5)
        self.assertEqual(spawn.call_count, 1, "ensure() started a second server")
        self.assertIs(client.supervisor.handle, child)
        self.assertEqual(client.supervisor.pid, 930)
        self.assertFalse(client.supervisor.adopted)


class PreflightTest(SupervisorTestCase):
    def test_refuses_to_start_while_the_card_is_held(self):
        consumed = {"spawned": False}
        client = self.build(
            replies=[OSError("refused")],
            processes=lambda: [
                (900, r'"C:\Apps\Llama Fork\llama-server.exe" -m lane.gguf --port 8091'),
                (901, r'"C:\klein\python.exe" -u -m opsis.pipeline.keyframes shots.json'),
            ],
            port_owner=lambda port: None, kill=lambda pid: True,
            vram_probe=lambda: (4200, 16304), log_path=self.log)
        with mock.patch("opsis.comfy.proc.spawn",
                        side_effect=lambda *a, **k: consumed.update(spawned=True)):
            with self.assertRaises(comfy.ComfyError) as ctx:
                client.ensure(timeout=1)
        message = str(ctx.exception)
        self.assertIn("storyboard lane", message)
        self.assertIn("pid 900", message)
        self.assertIn("4200", message)
        self.assertIn("16304", message)
        self.assertFalse(consumed["spawned"], "ComfyUI was started on a full card")
        self.assertIn("refusing to start", self.logged())

    def test_starts_when_the_card_is_free(self):
        spawned = FakeChild(pid=910)
        client = self.build(replies=[OSError("refused"), STATS],
                            processes=lambda: [], port_owner=lambda port: None,
                            kill=lambda pid: True, vram_probe=lambda: (16000, 16304))
        with mock.patch("opsis.comfy.proc.spawn", return_value=spawned) as spawn:
            client.ensure(timeout=5)
        self.assertTrue(spawn.called)
        command = spawn.call_args.args[0]
        self.assertIn("main.py", command)
        self.assertIn("--disable-dynamic-vram", command)
        self.assertIn(str(DEFAULT_PORT), command)

    def test_a_probe_that_cannot_run_does_not_block_the_render(self):
        spawned = FakeChild(pid=911)
        client = self.build(replies=[OSError("refused"), STATS],
                            processes=lambda: [], port_owner=lambda port: None,
                            kill=lambda pid: True, vram_probe=lambda: None)
        with mock.patch("opsis.comfy.proc.spawn", return_value=spawned) as spawn:
            client.ensure(timeout=5)
        self.assertTrue(spawn.called)


class ReadinessTest(SupervisorTestCase):
    def test_readiness_needs_the_stats_endpoint(self):
        """Three attempts: the port answers nothing, then something, then Comfy."""
        spawned = FakeChild(pid=920)
        client = self.build(replies=[OSError("refused"), {"pong": True}, STATS],
                            processes=lambda: [], port_owner=lambda port: None,
                            kill=lambda pid: True)
        with mock.patch("opsis.comfy.proc.spawn", return_value=spawned) as spawn:
            client.ensure(timeout=30)
        self.assertEqual(spawn.call_count, 1)
        self.assertEqual(client.supervisor.pid, 920)

    def test_a_child_that_dies_before_ready_fails_at_once(self):
        self.log.write_text("T5Encoder: 100%|##########| 24/24\n"
                            "[INFO] Using GGUF to load and assign model weights "
                            "to device...\n", encoding="utf-8")
        client = self.build(replies=[OSError("refused")] * 4, processes=lambda: [],
                            port_owner=lambda port: None, kill=lambda pid: True,
                            log_path=self.log)
        with mock.patch("opsis.comfy.proc.spawn",
                        return_value=FakeChild(pid=77, exit_code=4294967295)):
            with self.assertRaises(comfy.ComfyError) as ctx:
                client.ensure(timeout=180)
        message = str(ctx.exception)
        self.assertIn("exited with code 4294967295", message)
        self.assertIn("TerminateProcess", message)
        self.assertIn("Using GGUF", message)
        self.assertIn("comfy supervisor", self.logged())

    def test_an_exit_code_1_is_named_as_a_port_collision(self):
        client = self.build(replies=[OSError("refused")], processes=lambda: [],
                            port_owner=lambda port: None, kill=lambda pid: True)
        with mock.patch("opsis.comfy.proc.spawn",
                        return_value=FakeChild(pid=78, exit_code=1)):
            with self.assertRaises(comfy.ComfyError) as ctx:
                client.ensure(timeout=60)
        self.assertIn("already in use", str(ctx.exception))

    def test_a_native_crash_is_not_reported_as_a_clean_exit(self):
        client = self.build(replies=[OSError("refused")], processes=lambda: [],
                            port_owner=lambda port: None, kill=lambda pid: True)
        with mock.patch("opsis.comfy.proc.spawn",
                        return_value=FakeChild(pid=79, exit_code=-1073741819)):
            with self.assertRaises(comfy.ComfyError) as ctx:
                client.ensure(timeout=60)
        self.assertIn("native crash", str(ctx.exception))


class WaitTest(SupervisorTestCase):
    def test_wait_reports_why_comfy_died(self):
        client = self.build(replies=[], log_path=self.log)
        client.supervisor.handle = FakeChild(pid=5, exit_code=3)
        client.supervisor.pid = 5
        with self.assertRaises(comfy.ComfyError) as ctx:
            client.wait("prompt-1", timeout=5, poll=0.01)
        message = str(ctx.exception)
        self.assertIn("stopped answering", message)
        self.assertIn("exited with code 3", message)

    def test_wait_still_says_so_when_it_never_owned_the_server(self):
        client = self.build(replies=[], log_path=self.log)
        client.supervisor.adopted = True
        client.get_json = answering(*[OSError("refused")] * 3)
        with self.assertRaises(comfy.ComfyError) as ctx:
            client.wait("prompt-2", timeout=5, poll=0.01)
        self.assertIn("stopped answering", str(ctx.exception))
        self.assertIn("adopted", str(ctx.exception))


class UpTest(SupervisorTestCase):
    def test_a_stats_payload_is_readiness(self):
        self.assertTrue(self.build(replies=[STATS]).up())

    def test_something_else_on_the_port_is_not_readiness(self):
        self.assertFalse(self.build(replies=[{"pong": True}]).up())

    def test_nothing_listening_is_not_readiness(self):
        self.assertFalse(self.build(replies=[OSError("refused")]).up())


class StopTest(SupervisorTestCase):
    def test_stop_reports_whether_anything_was_there(self):
        killed = []
        client = self.build(replies=[], port_owner=lambda port: 900, kill=killed.append,
                            log_path=self.log)
        self.assertTrue(client.stop())
        self.assertEqual(killed, [900])
        self.assertIn("stopped ComfyUI pid 900", self.logged())

    def test_stop_on_a_free_port_says_so(self):
        client = self.build(replies=[], port_owner=lambda port: None,
                            kill=lambda pid: True)
        self.assertFalse(client.stop())


if __name__ == "__main__":
    unittest.main()
