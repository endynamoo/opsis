"""Keyframes: the two loading routes, and the command line that picks one."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from opsis import config, executors, jobs, store
from opsis.pipeline import keyframes


class PipelineRouteTest(unittest.TestCase):
    def test_bf16_is_the_default(self):
        plan = keyframes.pipeline_kwargs(None)
        self.assertEqual(plan["base"], keyframes.BASE_MODEL)
        self.assertIsNone(plan["gguf"])

    def test_a_gguf_path_is_passed_through(self):
        path = Path(tempfile.mkdtemp()) / "klein.gguf"
        path.write_bytes(b"x")
        plan = keyframes.pipeline_kwargs(path)
        self.assertEqual(plan["gguf"], str(path))

    def test_a_missing_gguf_is_an_error_not_a_silent_fallback(self):
        with self.assertRaises(FileNotFoundError):
            keyframes.pipeline_kwargs(Path(tempfile.mkdtemp()) / "nope.gguf")

    def test_the_base_model_is_klein_not_the_gated_dev_repo(self):
        # the GGUF metadata names FLUX.2-dev, which is gated; klein is not
        self.assertIn("klein", keyframes.pipeline_kwargs(None)["base"])


class ArchiveTest(unittest.TestCase):
    def test_rerender_archives_the_previous_frame(self):
        root = Path(tempfile.mkdtemp())
        frame = root / "shot01_b0.png"
        frame.write_bytes(b"old")
        archived = keyframes.archive_previous(frame, root / "archive")
        self.assertIsNotNone(archived)
        self.assertFalse(frame.exists())
        self.assertTrue(archived.exists())

    def test_archive_is_a_no_op_without_a_frame(self):
        root = Path(tempfile.mkdtemp())
        self.assertIsNone(keyframes.archive_previous(root / "nope.png", root / "x"))


class KeyframeCommandTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.cfg = config.load(self.root / "data" / "config.json",
                               data_dir=self.root / "data")
        self.cfg.ensure_dirs()
        self.folder = self.root / "ws"
        (self.folder / "frames").mkdir(parents=True)
        (self.folder / "shots.json").write_text("[]", encoding="utf-8")

    def test_the_gguf_route_is_used_when_the_file_exists(self):
        gguf = self.root / "klein.gguf"
        gguf.write_bytes(b"x")
        self.cfg.paths["klein_gguf"] = gguf
        args = executors._keyframe_args(self.folder, {"style": "cel"}, [1, 3],
                                        {}, self.cfg)
        self.assertIn("--gguf", args)
        self.assertEqual(args[args.index("--gguf") + 1], str(gguf))

    def test_a_job_can_choose_the_gguf_explicitly(self):
        gguf = self.root / "other.gguf"
        gguf.write_bytes(b"x")
        args = executors._keyframe_args(self.folder, {}, [1], {"gguf": str(gguf)},
                                        self.cfg)
        self.assertEqual(args[args.index("--gguf") + 1], str(gguf))

    def test_without_a_gguf_the_bf16_route_is_used(self):
        self.cfg.paths["klein_gguf"] = self.root / "missing.gguf"
        args = executors._keyframe_args(self.folder, {}, [1], {}, self.cfg)
        self.assertNotIn("--gguf", args)

    def test_a_job_without_seeds_gets_a_fresh_one_each_time(self):
        with mock.patch.object(executors.secrets, "randbelow", side_effect=[7, 8]):
            first = executors._keyframe_args(self.folder, {}, [1], {}, self.cfg)
            second = executors._keyframe_args(self.folder, {}, [1], {}, self.cfg)
        self.assertEqual(first[first.index("--seeds") + 1], "7")
        self.assertEqual(second[second.index("--seeds") + 1], "8")

    def test_a_job_that_names_its_seeds_keeps_them(self):
        args = executors._keyframe_args(self.folder, {}, [1], {"seeds": "42,17"}, self.cfg)
        self.assertEqual(args.count("--seeds"), 1)
        self.assertEqual(args[args.index("--seeds") + 1], "42,17")

    def test_only_and_force_are_always_passed(self):
        args = executors._keyframe_args(self.folder, {}, [2, 4], {}, self.cfg)
        self.assertEqual(args[args.index("--only") + 1], "2,4")
        self.assertIn("--force", args)


class KeyframeExecutorTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.cfg = config.load(self.root / "data" / "config.json",
                               data_dir=self.root / "data")
        self.cfg.ensure_dirs()
        self.cfg.hotswap = False          # no real model clients in these tests
        project = store.create(self.cfg.projects_dir, "Keyframe Book")
        self.project_dir = project.dir
        folder = self.root / "ws"
        (folder / "frames").mkdir(parents=True)
        (folder / "shots.json").write_text("[]", encoding="utf-8")
        project.data["parts"] = [{"id": "ch01-p1", "chapter": "ch01", "from": 1, "to": 3}]
        project.data["workspaces"] = {"ch01-p1": str(folder)}
        project.save()

    def test_the_detail_names_the_route(self):
        python = self.root / "fake.exe"
        python.write_bytes(b"")
        self.cfg.paths["klein_python"] = python
        self.cfg.paths["klein_gguf"] = self.root / "not-downloaded.gguf"   # pin the route
        calls = []
        job = jobs.create(self.project_dir, "keyframes", ["1"], part_id="ch01-p1")
        with mock.patch("opsis.executors.proc.run",
                        side_effect=lambda cmd, **kw: calls.append(cmd)):
            detail = executors.keyframes(self.project_dir, job, self.cfg)
        self.assertIn("bf16", detail)
        self.assertIn("opsis.pipeline.keyframes", calls[0])

    def test_the_detail_names_the_gguf_route_when_it_is_configured(self):
        self.cfg.paths["klein_python"] = self.root / "fake.exe"
        self.cfg.paths["klein_python"].write_bytes(b"")
        gguf = self.root / "klein.gguf"
        gguf.write_bytes(b"x")
        self.cfg.paths["klein_gguf"] = gguf
        job = jobs.create(self.project_dir, "keyframes", ["1"], part_id="ch01-p1")
        with mock.patch("opsis.executors.proc.run", return_value=None):
            detail = executors.keyframes(self.project_dir, job, self.cfg)
        self.assertIn("q4 GGUF", detail)

    def test_a_missing_interpreter_is_explained(self):
        self.cfg.paths["klein_python"] = self.root / "nope.exe"
        job = jobs.create(self.project_dir, "keyframes", ["1"], part_id="ch01-p1")
        with self.assertRaises(executors.ExecutorUnavailable) as ctx:
            executors.keyframes(self.project_dir, job, self.cfg)
        self.assertIn("klein_python", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
