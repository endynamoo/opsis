"""The storyboard lane as a client, without starting a server."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from opsis import config, lane


class LaneTest(unittest.TestCase):
    def test_up_is_false_when_silent(self):
        client = lane.Lane(get_json=lambda url: (_ for _ in ()).throw(OSError()))
        self.assertFalse(client.up())

    def test_up_is_true_when_health_answers(self):
        self.assertTrue(lane.Lane(get_json=lambda url: {"status": "ok"}).up())

    def test_ensure_refuses_without_the_binary(self):
        client = lane.Lane(exe=Path("nope.exe"), model=Path("nope.gguf"),
                           get_json=lambda url: (_ for _ in ()).throw(OSError()))
        with self.assertRaises(lane.LaneError) as ctx:
            client.ensure(timeout=1)
        self.assertIn("llama-server", str(ctx.exception))

    def test_ensure_spawns_with_the_proven_flags(self):
        root = Path(tempfile.mkdtemp())
        exe = root / "llama-server.exe"
        exe.write_bytes(b"")
        model = root / "model.gguf"
        model.write_bytes(b"")
        started = []
        client = lane.Lane(exe=exe, model=model,
                           get_json=lambda url: (_ for _ in ()).throw(OSError()))
        with mock.patch("opsis.lane.proc.spawn",
                        side_effect=lambda cmd, **kw: started.append(cmd)), \
             mock.patch.object(lane.Lane, "up", side_effect=[False, True]):
            client.ensure(timeout=5)
        command = started[0]
        self.assertIn("--device", command)
        self.assertIn("ROCm0", command)
        self.assertIn("--jinja", command)
        self.assertIn("--no-warmup", command)
        self.assertIn("8091", command)

    def test_chat_returns_the_message(self):
        client = lane.Lane(post_json=lambda url, payload: {
            "choices": [{"message": {"content": "hello"}}]})
        self.assertEqual(client.chat([{"role": "user", "content": "hi"}]), "hello")

    def test_chat_reports_a_broken_response(self):
        client = lane.Lane(post_json=lambda url, payload: {"unexpected": True})
        with self.assertRaises(lane.LaneError):
            client.chat([{"role": "user", "content": "hi"}])

    def test_client_uses_the_configured_paths(self):
        cfg = config.load(Path(tempfile.mkdtemp()) / "config.json")
        client = lane.client(cfg)
        self.assertIn("8091", client.base_url)
        self.assertTrue(str(client.model).endswith("Qwen3-4B-Instruct-2507-Q4_K_M.gguf"))


if __name__ == "__main__":
    unittest.main()
