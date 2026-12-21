"""The render executors, exercised without a GPU.

Comfy is a fake client, ffmpeg is a no-op writer, and the vendored scripts are
checked by what they would be asked to run. The real renders are a manual check
on the card; what CI can prove is the wiring.
"""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from opsis import comfy, config, executors, jobs, store, takes
from opsis.pipeline import a14b

REPO = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------ a14b

class GraphTest(unittest.TestCase):
    def test_graph_wires_both_halves_and_the_writer(self):
        graph = a14b.build(a14b.MotionConfig(), image="frame.png",
                           prompt="a hand moves", seed=7, prefix="p")
        self.assertEqual(graph["9"]["inputs"]["image"], "frame.png")
        self.assertEqual(graph["8"]["inputs"]["positive_prompt"], "a hand moves")
        self.assertEqual(graph["16"]["inputs"]["filename_prefix"], "p")
        self.assertEqual(graph["13"]["inputs"]["seed"], 7)
        self.assertEqual(graph["14"]["inputs"]["seed"], 7)
        self.assertEqual(graph["10"]["inputs"]["num_frames"], 97)

    def test_four_steps_split_two_and_two(self):
        graph = a14b.build(a14b.MotionConfig(steps=4), image="i.png",
                           prompt="p", seed=1, prefix="x")
        self.assertEqual((graph["13"]["inputs"]["start_step"],
                          graph["13"]["inputs"]["end_step"]), (0, 2))
        self.assertEqual((graph["14"]["inputs"]["start_step"],
                          graph["14"]["inputs"]["end_step"]), (2, 4))
        self.assertEqual(graph["13"]["inputs"]["steps"], 4)

    def test_six_steps_split_three_and_three(self):
        graph = a14b.build(a14b.MotionConfig(steps=6), image="i.png",
                           prompt="p", seed=1, prefix="x")
        self.assertEqual(graph["13"]["inputs"]["end_step"], 3)
        self.assertEqual(graph["14"]["inputs"]["start_step"], 3)

    def test_loras_can_be_switched_off(self):
        graph = a14b.build(a14b.MotionConfig(use_lora=False), image="i.png",
                           prompt="p", seed=1, prefix="x")
        self.assertNotIn("17", graph)
        self.assertEqual(graph["13"]["inputs"]["model"], ["4", 0])

    def test_block_swap_is_shared_by_both_halves(self):
        graph = a14b.build(a14b.MotionConfig(blocks_to_swap=12), image="i.png",
                           prompt="p", seed=1, prefix="x")
        self.assertEqual(graph["3"]["inputs"]["blocks_to_swap"], 12)
        self.assertEqual(graph["4"]["inputs"]["block_swap_args"], ["3", 0])
        self.assertEqual(graph["5"]["inputs"]["block_swap_args"], ["3", 0])

    def test_prompt_is_style_plus_action(self):
        prompt = a14b.motion_prompt("1940s cel", "Faraday at the bench", "hands turn")
        self.assertIn("1940s cel", prompt)
        self.assertIn("hands turn", prompt)

    def test_prompt_keeps_the_action_with_the_one_character(self):
        """A beat that names a body part must not invite a stranger's hand."""
        prompt = a14b.motion_prompt("1940s cel", "Faraday at the bench",
                                    "A hand adjusts a copper loop",
                                    identity="A distinguished man in a black tailcoat.")
        self.assertIn("black tailcoat", prompt)
        self.assertIn("only person in frame", prompt)
        self.assertIn("his own hands", prompt)
        self.assertIn("A hand adjusts a copper loop", prompt)

    def test_negative_forbids_extra_limbs(self):
        graph = a14b.build(a14b.MotionConfig(), image="i.png", prompt="p", seed=1,
                           prefix="x")
        negative = graph["8"]["inputs"]["negative_prompt"]
        for phrase in ("extra hands", "disembodied hand", "a second person"):
            self.assertIn(phrase, negative)

    def test_frames_cover_the_beat_and_respect_the_cap(self):
        self.assertEqual(a14b.frames_for(6.0) % 4, 1)
        self.assertLessEqual(a14b.frames_for(31.0), 97)
        self.assertGreaterEqual(a14b.frames_for(0.1), 5)


# ----------------------------------------------------------------- comfy

class FakeComfy:
    def __init__(self, produced: Path | None = None):
        self.submitted = []
        self.produced = produced
        self.stopped = 0

    def ensure(self):
        return self

    def stop(self):
        self.stopped += 1
        return True

    def submit(self, graph):
        self.submitted.append(graph)
        return "prompt-1"

    def wait(self, prompt_id, **_):
        return self.produced


class FakeLane:
    def __init__(self):
        self.stopped = 0
        self.started = 0

    def ensure(self):
        self.started += 1
        return self

    def stop(self):
        self.stopped += 1


class ComfyClientTest(unittest.TestCase):
    def test_up_is_false_when_the_server_is_silent(self):
        client = comfy.Comfy(get_json=lambda *a, **k: (_ for _ in ()).throw(OSError()))
        self.assertFalse(client.up())

    def test_up_is_true_when_system_stats_answers(self):
        client = comfy.Comfy(get_json=lambda *a, **k: {"system": {}})
        self.assertTrue(client.up())

    def test_ensure_refuses_without_main_py(self):
        client = comfy.Comfy(
            comfy_root=Path(tempfile.mkdtemp()), python=Path("python"),
            get_json=lambda *a, **k: (_ for _ in ()).throw(OSError()))  # never "up"
        with self.assertRaises(comfy.ComfyError) as ctx:
            client.ensure(timeout=1)
        self.assertIn("main.py", str(ctx.exception))

    def test_main_py_is_found_one_level_down(self):
        root = Path(tempfile.mkdtemp())
        (root / "ComfyUI").mkdir()
        (root / "ComfyUI" / "main.py").write_text("", encoding="utf-8")
        client = comfy.Comfy(comfy_root=root)
        self.assertEqual(client.app_dir, root / "ComfyUI")

    def test_main_py_is_found_at_the_root(self):
        root = Path(tempfile.mkdtemp())
        (root / "main.py").write_text("", encoding="utf-8")
        self.assertEqual(comfy.Comfy(comfy_root=root).app_dir, root)

    def test_ensure_starts_comfy_with_dynamic_vram_disabled(self):
        root = Path(tempfile.mkdtemp())
        (root / "main.py").write_text("", encoding="utf-8")
        python = root / "python.exe"
        python.write_bytes(b"")
        started = []
        client = comfy.Comfy(
            comfy_root=root, python=python,
            get_json=lambda *a, **k: (_ for _ in ()).throw(OSError()),
        )
        with mock.patch("opsis.comfy.proc.spawn", side_effect=lambda cmd, **kw: started.append(cmd)), \
             mock.patch.object(comfy.Comfy, "up", side_effect=[False, True]):
            client.ensure(timeout=5)
        self.assertTrue(started)
        self.assertIn("--disable-dynamic-vram", started[0])
        self.assertIn("main.py", started[0])

    def test_ensure_does_not_wait_for_the_server_to_exit(self):
        """ComfyUI never exits: starting it must use spawn, not the blocking run."""
        root = Path(tempfile.mkdtemp())
        (root / "main.py").write_text("", encoding="utf-8")
        python = root / "python.exe"
        python.write_bytes(b"")
        client = comfy.Comfy(comfy_root=root, python=python,
                             get_json=lambda *a, **k: (_ for _ in ()).throw(OSError()))
        with mock.patch("opsis.comfy.proc.spawn") as spawn, \
             mock.patch("opsis.comfy.proc.run") as blocking, \
             mock.patch.object(comfy.Comfy, "up", side_effect=[False, True]):
            client.ensure(timeout=5)
        self.assertTrue(spawn.called)
        self.assertFalse(blocking.called, "ensure() blocked on a server that never exits")

    def test_output_for_prefers_the_subpath(self):
        root = Path(tempfile.mkdtemp())
        (root / "main.py").write_text("", encoding="utf-8")
        out = root / "output" / "sub"
        out.mkdir(parents=True)
        (out / "clip.mp4").write_bytes(b"x")
        client = comfy.Comfy(comfy_root=root)
        entry = {"outputs": {"16": {"gifs": [{"subpath": "sub/clip.mp4",
                                             "filename": "clip.mp4"}]}}}
        self.assertEqual(client.output_for(entry), out / "clip.mp4")

    def test_wait_gives_up(self):
        client = comfy.Comfy(get_json=lambda *a, **k: {})
        with self.assertRaises(comfy.ComfyError):
            client.wait("p", timeout=0.05, poll=0.01)

    def test_wait_surfaces_a_comfy_side_error(self):
        client = comfy.Comfy(get_json=lambda *a, **k: {"p": {"status": {"status_str": "error"}}})
        with self.assertRaises(comfy.ComfyError):
            client.wait("p", timeout=1, poll=0.01)

    def test_wait_says_so_when_comfy_stops_answering(self):
        """The message should name what happened, not raise a raw URLError."""
        client = comfy.Comfy(
            get_json=lambda *a, **k: (_ for _ in ()).throw(OSError("refused")))
        with self.assertRaises(comfy.ComfyError) as ctx:
            client.wait("p", timeout=5, poll=0.01)
        self.assertIn("stopped answering", str(ctx.exception))


# ------------------------------------------------------------- executors

def _workspace_with_shots(root: Path) -> tuple[config.Config, Path]:
    cfg = config.load(root / "data" / "config.json", data_dir=root / "data")
    # A fake Comfy checkout: the tests must not depend on the machine's install,
    # and they must never write into a real one.
    comfy_root = root / "comfy"
    (comfy_root / "ComfyUI" / "input").mkdir(parents=True)
    (comfy_root / "ComfyUI" / "main.py").write_text("", encoding="utf-8")
    cfg.paths["comfy_root"] = comfy_root
    cfg.ensure_dirs()
    project = store.create(cfg.projects_dir, "Render Book")
    project.data["parts"] = [{"id": "ch01-p1", "chapter": "ch01", "from": 1, "to": 3}]
    project.data["workspaces"] = {"ch01-p1": str(root / "ws")}
    project.data["look"] = {"image": None, "voice": None,
                            "style": "1940s cel", "subject": "Faraday"}
    project.save()

    folder = root / "ws"
    for name in ("frames", "audio", "motion"):
        (folder / name).mkdir(parents=True)
    shots = [{"i": 1, "narration": "Induction is power.",
              "camera": "static", "scene": "bench",
              "beats": ["hands turn", "plate glows"], "dur": 4.0}]
    (folder / "shots.json").write_text(json.dumps(shots), encoding="utf-8")
    (folder / "frames" / "shot01_b0.png").write_bytes(b"png")
    (folder / "frames" / "shot01_b1.png").write_bytes(b"png")
    shutil.copyfile(folder / "frames" / "shot01_b0.png", root / "portrait.png")
    return cfg, folder


class MotionExecutorTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.cfg, self.folder = _workspace_with_shots(self.root)
        self.project_dir = store.list_all(self.cfg.projects_dir)[0].dir

    def test_a_beat_renders_into_a_new_current_take(self):
        produced = self.root / "produced.mp4"
        produced.write_bytes(b"video")
        fake = FakeComfy(produced)

        def transcode(src, dst):
            Path(dst).write_bytes(b"encoded")

        job = jobs.create(self.project_dir, "motion", ["01_1"], part_id="ch01-p1")
        detail = executors.motion(self.project_dir, job, self.cfg,
                                  client=fake, transcode=transcode)
        self.assertIn("m01_1_t0.mp4", detail)
        self.assertTrue((self.folder / "motion" / "m01_1_t0.mp4").exists())
        data = takes.load(self.folder)
        self.assertEqual(data["01_1"]["current"], 0)
        self.assertEqual(data["01_1"]["takes"][0]["file"], "m01_1_t0.mp4")
        self.assertEqual(len(fake.submitted), 1)
        # the keyframe went into the fake checkout, not into a real install
        staged = self.root / "comfy" / "ComfyUI" / "input"
        self.assertEqual(len(list(staged.glob("opsis_*.png"))), 1)

    def test_the_bare_clip_becomes_take_zero_before_the_new_one(self):
        (self.folder / "motion" / "m01_0.mp4").write_bytes(b"old")
        produced = self.root / "produced.mp4"
        produced.write_bytes(b"video")
        job = jobs.create(self.project_dir, "motion", ["01_0"], part_id="ch01-p1")
        executors.motion(self.project_dir, job, self.cfg,
                         client=FakeComfy(produced),
                         transcode=lambda s, d: Path(d).write_bytes(b"x"))
        data = takes.load(self.folder)
        self.assertEqual([t["file"] for t in data["01_0"]["takes"]],
                         ["m01_0.mp4", "m01_0_t1.mp4"])
        self.assertEqual(data["01_0"]["current"], 1)

    def test_graph_carries_the_project_look_and_the_beat_text(self):
        produced = self.root / "produced.mp4"
        produced.write_bytes(b"video")
        fake = FakeComfy(produced)
        job = jobs.create(self.project_dir, "motion", ["01_1"], part_id="ch01-p1",
                          params={"steps": 4, "frames": 97})
        executors.motion(self.project_dir, job, self.cfg, client=fake,
                         transcode=lambda s, d: Path(d).write_bytes(b"x"))
        graph = fake.submitted[0]
        prompt = graph["8"]["inputs"]["positive_prompt"]
        self.assertIn("1940s cel", prompt)
        self.assertIn("plate glows", prompt)

    def test_a_missing_keyframe_fails_with_advice(self):
        (self.folder / "frames" / "shot01_b1.png").unlink()
        job = jobs.create(self.project_dir, "motion", ["01_1"], part_id="ch01-p1")
        with self.assertRaises(executors.ExecutorUnavailable) as ctx:
            executors.motion(self.project_dir, job, self.cfg, client=FakeComfy())
        self.assertIn("keyframes first", str(ctx.exception))

    def test_kernel_params_reach_the_graph(self):
        produced = self.root / "produced.mp4"
        produced.write_bytes(b"x")
        fake = FakeComfy(produced)
        job = jobs.create(self.project_dir, "motion", ["01_0"], part_id="ch01-p1",
                          params={"blocks_to_swap": 12, "steps": 4})
        executors.motion(self.project_dir, job, self.cfg, client=fake,
                         transcode=lambda s, d: Path(d).write_bytes(b"x"))
        self.assertEqual(fake.submitted[0]["3"]["inputs"]["blocks_to_swap"], 12)

    def test_each_beat_is_sized_against_the_model_cap_not_the_beat_before(self):
        """A short beat first must not cap the longer beats after it.

        The cap used to ratchet: beats wanting 3 s then 6 s rendered 49 frames each.
        """
        produced = self.root / "produced.mp4"
        produced.write_bytes(b"x")
        fake = FakeComfy(produced)
        job = jobs.create(self.project_dir, "motion", ["01_0", "01_1"], part_id="ch01-p1")
        wanted = {"01_0": 3.0, "01_1": 6.0}
        with mock.patch.object(executors, "_wanted_seconds", return_value=wanted):
            executors.motion(self.project_dir, job, self.cfg, client=fake,
                             transcode=lambda s, d: Path(d).write_bytes(b"x"))
        frames = [g["10"]["inputs"]["num_frames"] for g in fake.submitted]
        self.assertEqual(frames, [a14b.frames_for(3.0), a14b.frames_for(6.0)])
        self.assertEqual(frames, [49, 97])

    def test_regenerating_a_beat_draws_a_new_seed(self):
        """A fixed default seed made Regenerate redraw the same clip."""
        produced = self.root / "produced.mp4"
        produced.write_bytes(b"x")
        fake = FakeComfy(produced)
        with mock.patch.object(executors.secrets, "randbelow", side_effect=[111, 222]):
            for _ in range(2):
                job = jobs.create(self.project_dir, "motion", ["01_0"], part_id="ch01-p1")
                executors.motion(self.project_dir, job, self.cfg, client=fake,
                                 transcode=lambda s, d: Path(d).write_bytes(b"x"))
        self.assertEqual([t["seed"] for t in takes.load(self.folder)["01_0"]["takes"]],
                         [111, 222])

    def test_a_job_that_names_its_seed_keeps_it_even_zero(self):
        produced = self.root / "produced.mp4"
        produced.write_bytes(b"x")
        job = jobs.create(self.project_dir, "motion", ["01_0"], part_id="ch01-p1",
                          params={"seed": 0})
        executors.motion(self.project_dir, job, self.cfg, client=FakeComfy(produced),
                         transcode=lambda s, d: Path(d).write_bytes(b"x"))
        self.assertEqual(takes.load(self.folder)["01_0"]["takes"][-1]["seed"], 0)

    def test_a_removed_motion_model_is_refused_before_anything_renders(self):
        """TI2V-5B is gone; a job naming it must fail, not quietly render A14B."""
        fake = FakeComfy(self.root / "produced.mp4")
        job = jobs.create(self.project_dir, "motion", ["01_0"], part_id="ch01-p1",
                          params={"model": "ti2v5b"})
        with self.assertRaisesRegex(executors.ExecutorUnavailable, "ti2v5b"):
            executors.motion(self.project_dir, job, self.cfg, client=fake,
                             transcode=lambda s, d: Path(d).write_bytes(b"x"))
        self.assertEqual(fake.submitted, [])

    def test_a_quant_swaps_both_model_files(self):
        produced = self.root / "produced.mp4"
        produced.write_bytes(b"x")
        fake = FakeComfy(produced)
        job = jobs.create(self.project_dir, "motion", ["01_0"], part_id="ch01-p1",
                          params={"quant": "Q3_K_M"})
        executors.motion(self.project_dir, job, self.cfg, client=fake,
                         transcode=lambda s, d: Path(d).write_bytes(b"x"))
        graph = fake.submitted[0]
        self.assertIn("Q3_K_M", graph["1"]["inputs"]["model"])
        self.assertIn("Q3_K_M", graph["2"]["inputs"]["model"])
        self.assertIn("HighNoise", graph["1"]["inputs"]["model"])
        self.assertIn("LowNoise", graph["2"]["inputs"]["model"])

    def test_a_job_with_no_params_uses_the_box_defaults(self):
        """Pressing Regenerate must not default to the quant that does not fit."""
        produced = self.root / "produced.mp4"
        produced.write_bytes(b"x")
        fake = FakeComfy(produced)
        job = jobs.create(self.project_dir, "motion", ["01_0"], part_id="ch01-p1")
        executors.motion(self.project_dir, job, self.cfg, client=fake,
                         transcode=lambda s, d: Path(d).write_bytes(b"x"))
        graph = fake.submitted[0]
        self.assertIn("Q3_K_M", graph["1"]["inputs"]["model"])
        self.assertEqual(graph["3"]["inputs"]["blocks_to_swap"], 30)
        self.assertEqual(graph["13"]["inputs"]["steps"], 4)


class PipelineExecutorTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.cfg, self.folder = _workspace_with_shots(self.root)
        self.project_dir = store.list_all(self.cfg.projects_dir)[0].dir

    def test_keyframes_missing_interpreter_is_explained(self):
        self.cfg.paths["klein_python"] = self.root / "nope.exe"
        job = jobs.create(self.project_dir, "keyframes", ["01_1"], part_id="ch01-p1")
        with self.assertRaises(executors.ExecutorUnavailable) as ctx:
            executors.keyframes(self.project_dir, job, self.cfg)
        self.assertIn("klein_python", str(ctx.exception))

    def test_keyframes_asks_for_only_the_touched_shots(self):
        python = self.root / "fake_python.exe"
        python.write_bytes(b"")
        self.cfg.paths["klein_python"] = python
        calls = []
        job = jobs.create(self.project_dir, "keyframes", ["01_1"], part_id="ch01-p1")
        with mock.patch("opsis.executors.proc.run",
                        side_effect=lambda cmd, **kw: calls.append(cmd)):
            executors.keyframes(self.project_dir, job, self.cfg, lane=FakeLane(),
                                comfy=FakeComfy())
        command = calls[0]
        self.assertIn("opsis.pipeline.keyframes", command)
        self.assertIn("--only", command)
        self.assertEqual(command[command.index("--only") + 1], "1")
        self.assertIn("--force", command)

    def test_voice_passes_the_project_reference(self):
        python = self.root / "fake_python.exe"
        python.write_bytes(b"")
        self.cfg.paths["chatter_python"] = python
        project = store.list_all(self.cfg.projects_dir)[0]
        project.data["look"]["voice"] = str(self.root / "voice.wav")
        project.save()
        calls = []
        job = jobs.create(self.project_dir, "voice", ["01_1"], part_id="ch01-p1")
        with mock.patch("opsis.executors.proc.run",
                        side_effect=lambda cmd, **kw: calls.append(cmd)):
            executors.voice(self.project_dir, job, self.cfg, lane=FakeLane(),
                            comfy=FakeComfy())
        command = calls[0]
        self.assertIn("opsis.pipeline.narration", command)
        self.assertIn("--ref", command)
        self.assertTrue(command[command.index("--ref") + 1].endswith("voice.wav"))

    def test_keyframes_clears_the_card_before_starting(self):
        python = self.root / "fake_python.exe"
        python.write_bytes(b"")
        self.cfg.paths["klein_python"] = python
        lane, comfy = FakeLane(), FakeComfy()
        job = jobs.create(self.project_dir, "keyframes", ["01_1"], part_id="ch01-p1")
        with mock.patch("opsis.executors.proc.run", return_value=None):
            executors.keyframes(self.project_dir, job, self.cfg, lane=lane, comfy=comfy)
        self.assertEqual((lane.stopped, comfy.stopped), (1, 1))

    def test_a_job_without_a_part_fails_clearly(self):
        job = jobs.create(self.project_dir, "assemble", ["ch01-p1"], part_id="ghost-p1")
        with self.assertRaises(executors.ExecutorUnavailable):
            executors.assemble(self.project_dir, job, self.cfg)


class KeyframeArchiveTest(unittest.TestCase):
    def test_rerender_archives_the_previous_frame(self):
        from opsis.pipeline import keyframes

        root = Path(tempfile.mkdtemp())
        frame = root / "shot01_b0.png"
        frame.write_bytes(b"old")
        archived = keyframes.archive_previous(frame, root / "archive")
        self.assertIsNotNone(archived)
        self.assertFalse(frame.exists())
        self.assertTrue(archived.exists())
        self.assertEqual(archived.parent.name, "archive")

    def test_archive_is_a_no_op_without_a_frame(self):
        from opsis.pipeline import keyframes

        root = Path(tempfile.mkdtemp())
        self.assertIsNone(keyframes.archive_previous(root / "nope.png", root / "archive"))


if __name__ == "__main__":
    unittest.main()
