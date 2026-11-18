"""The Director rewrite, exercised without a model."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from opsis import config, executors, jobs, store
from opsis.pipeline import director


GOOD = [
    "Faraday stands at the bench and lifts the brass disc toward the window.",
    "He sets the disc down and his fingers steady the coil as the lamp catches it.",
]


def _shot(i=1, beats=None):
    return {"i": i, "narration": "Induction is the power of causing an opposite state.",
            "scene": "Faraday at the bench.", "camera": "static",
            "beats": beats or ["A hand adjusts a copper loop above a glowing plate."]}


class FakeLane:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []
        self.stopped = 0

    def chat(self, messages, **kwargs):
        self.calls.append(messages)
        return self.replies.pop(0) if self.replies else "[]"

    def ensure(self):
        return self

    def stop(self):
        self.stopped += 1


class PromptTest(unittest.TestCase):
    def test_system_prompt_names_the_subject_and_bans_body_parts(self):
        prompt = director.system_prompt("Faraday")
        self.assertIn("Faraday", prompt)
        self.assertIn("lone body part", prompt)
        self.assertIn("first beat must name him", prompt)

    def test_system_prompt_pins_the_palette_and_the_face(self):
        prompt = director.system_prompt("Faraday")
        self.assertIn("Stay inside the palette", prompt)
        self.assertIn("see his face", prompt)

    def test_more_than_one_beat_turned_away_is_flagged(self):
        beats = ["Faraday works at the bench.", "He turns his back to the viewer.",
                 "From behind, he reaches for the coil."]
        problems = director.vet(beats, "Faraday")
        self.assertTrue(any("only one beat may turn him away" in p for p in problems))

    def test_user_prompt_carries_scene_style_and_narration(self):
        text = director.user_prompt(_shot(), "Faraday", "1940s cel")
        self.assertIn("Faraday at the bench", text)
        self.assertIn("1940s cel", text)
        self.assertIn("Induction", text)


class GroundingTest(unittest.TestCase):
    def test_paragraphs_come_from_the_project_book(self):
        root = Path(tempfile.mkdtemp())
        (root / "chapters.json").write_text(json.dumps([
            {"id": "ch00", "title": "Front matter",
             "paragraphs": [{"n": 1, "text": "The coil spins."},
                            {"n": 2, "text": "A current flows through the wire."},
                            {"n": 3, "text": "The plate shimmers."}]}
        ]), encoding="utf-8")
        paragraphs = director.load_paragraphs(root)
        self.assertEqual(paragraphs[2], "A current flows through the wire.")
        source, before, after = director.paragraphs_near(paragraphs, [2])
        self.assertIn("current", source)
        self.assertIn("coil spins", before)
        self.assertIn("shimmers", after)

    def test_a_missing_chapters_file_is_empty_not_an_error(self):
        self.assertEqual(director.load_paragraphs(Path(tempfile.mkdtemp())), {})

    def test_the_prompt_carries_the_book_text_and_its_neighbours(self):
        text = director.user_prompt(_shot(), "Faraday", "cel", source="BOOK TEXT HERE",
                                    before="BEFORE IT", after="AFTER IT")
        self.assertIn("BOOK TEXT HERE", text)
        self.assertIn("BEFORE IT", text)
        self.assertIn("AFTER IT", text)

    def test_grounding_counts_beats_that_share_the_book_wording(self):
        beats = ["Faraday turns the copper disc.", "He smiles at the camera."]
        hit, total = director.grounded_count(beats, "the copper disc rotates near the coil")
        self.assertEqual((hit, total), (1, 2))

    def test_grounding_is_reported_not_enforced(self):
        beats = ["Faraday lifts the brass lever.", "He watches the gauge."]
        self.assertEqual(director.vet(beats, "Faraday"), [])

    def test_rewrite_uses_the_book_and_reports_grounding(self):
        root = Path(tempfile.mkdtemp())
        (root / "chapters.json").write_text(json.dumps([
            {"id": "ch00", "paragraphs": [{"n": 1, "text": "A copper disc spins."}]}
        ]), encoding="utf-8")
        shots_path = root / "shots.json"
        shots_path.write_text(json.dumps([
            {"i": 1, "paras": [1], "narration": "A disc spins.",
             "beats": ["A hand turns a disc."]}]), encoding="utf-8")
        lane = FakeLane([json.dumps(["Faraday turns the copper disc.",
                                     "He watches the disc spin near the coil."])])
        report = director.rewrite(shots_path, lane=lane, subject="Faraday",
                                  style="cel", force=True)
        self.assertEqual(report["changed"], 1)
        self.assertEqual(report["grounding"][1], "2/2")
        self.assertIn("A copper disc spins.", lane.calls[0][1]["content"])


class ParseTest(unittest.TestCase):
    def test_plain_array(self):
        self.assertEqual(director.parse_beats('["a", "b"]'), ["a", "b"])

    def test_code_fences_and_chatter(self):
        raw = 'Sure!\n```json\n["one", "two"]\n```\nHope that helps.'
        self.assertEqual(director.parse_beats(raw), ["one", "two"])

    def test_caps_at_three(self):
        self.assertEqual(len(director.parse_beats('["a","b","c","d"]')), 3)

    def test_garbage_is_empty(self):
        self.assertEqual(director.parse_beats("no array here"), [])


class VetTest(unittest.TestCase):
    def test_body_part_beat_is_flagged(self):
        self.assertTrue(director.body_only("A hand adjusts a copper loop", "Faraday"))
        self.assertTrue(director.body_only("Close-up of hands on the wire", "Faraday"))

    def test_his_hand_is_fine(self):
        self.assertFalse(director.body_only("His hand adjusts the loop", "Faraday"))
        self.assertFalse(director.body_only("Faraday's hands adjust the loop", "Faraday"))

    def test_vet_needs_the_first_beat_to_name_him(self):
        problems = director.vet(["A man works at a bench.", "He turns."], "Faraday")
        self.assertTrue(any("first beat must name Faraday" in p for p in problems))

    def test_vet_passes_a_good_shot(self):
        self.assertEqual(director.vet(GOOD, "Faraday"), [])

    def test_vet_wants_at_least_two(self):
        self.assertTrue(any("at least" in p for p in director.vet(["Faraday lifts it"], "Faraday")))


class RewriteShotTest(unittest.TestCase):
    def test_good_answer_is_taken_first_time(self):
        lane = FakeLane([json.dumps(GOOD)])
        beats, problems = director.rewrite_shot(_shot(), lane=lane, subject="Faraday",
                                                style="cel")
        self.assertEqual(beats, GOOD)
        self.assertEqual(problems, [])
        self.assertEqual(len(lane.calls), 1)

    def test_a_body_part_answer_gets_one_correction(self):
        lane = FakeLane(['["A hand adjusts the loop", "He turns."]', json.dumps(GOOD)])
        beats, problems = director.rewrite_shot(_shot(), lane=lane, subject="Faraday",
                                                style="cel")
        self.assertEqual(beats, GOOD)
        self.assertEqual(len(lane.calls), 2)
        correction = lane.calls[1][-1]["content"]
        self.assertIn("body part", correction)

    def test_a_second_bad_answer_gives_up_and_says_why(self):
        lane = FakeLane(['["A hand adjusts the loop", "He turns."]',
                         '["Close-up of hands", "He turns."]'])
        beats, problems = director.rewrite_shot(_shot(), lane=lane, subject="Faraday",
                                                style="cel")
        self.assertEqual(beats, [])
        self.assertTrue(problems)


class RewriteTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.shots = self.dir / "shots.json"
        self.shots.write_text(json.dumps([_shot(1), _shot(2)]), encoding="utf-8")

    def test_backs_up_and_writes(self):
        lane = FakeLane([json.dumps(GOOD), json.dumps(GOOD)])
        report = director.rewrite(self.shots, lane=lane, subject="Faraday", style="cel")
        self.assertEqual(report["changed"], 2)
        self.assertTrue(Path(report["backup"]).exists())
        written = json.loads(self.shots.read_text(encoding="utf-8"))
        self.assertEqual(written[0]["beats"], GOOD)

    def test_a_failed_shot_keeps_its_beats(self):
        lane = FakeLane(['["A hand adjusts the loop"]', '["A hand adjusts the loop"]'])
        report = director.rewrite(self.shots, lane=lane, subject="Faraday", style="cel",
                                  only={1})
        self.assertEqual(report["changed"], 0)
        self.assertIn(1, report["problems"])
        written = json.loads(self.shots.read_text(encoding="utf-8"))
        self.assertIn("A hand adjusts", written[0]["beats"][0])

    def test_only_filters_shots(self):
        lane = FakeLane([json.dumps(GOOD)])
        report = director.rewrite(self.shots, lane=lane, subject="Faraday", style="cel",
                                  only={2})
        self.assertEqual(report["changed"], 1)
        self.assertEqual(len(lane.calls), 1)
        written = json.loads(self.shots.read_text(encoding="utf-8"))
        self.assertIn("A hand adjusts", written[0]["beats"][0])


class DirectorExecutorTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.cfg = config.load(self.root / "data" / "config.json",
                               data_dir=self.root / "data")
        self.cfg.ensure_dirs()
        project = store.create(self.cfg.projects_dir, "Director Book")
        self.project_dir = project.dir
        folder = self.root / "ws"
        (folder / "frames").mkdir(parents=True)
        (folder / "audio").mkdir()
        (folder / "motion").mkdir()
        (folder / "shots.json").write_text(json.dumps([_shot(1)]), encoding="utf-8")
        project.data["parts"] = [{"id": "ch01-p1", "chapter": "ch01", "from": 1, "to": 3}]
        project.data["workspaces"] = {"ch01-p1": str(folder)}
        project.data["look"] = {"style": "1940s cel", "subject": "Faraday",
                                "identity": "a man in a tailcoat"}
        project.save()
        self.folder = folder

    def test_the_lane_is_stopped_when_the_text_job_ends(self):
        lane = FakeLane([json.dumps(GOOD)])
        job = jobs.create(self.project_dir, "director", ["1"], part_id="ch01-p1")
        with mock.patch("opsis.executors.lane_service.client", return_value=lane):
            executors.director(self.project_dir, job, self.cfg)
        self.assertEqual(lane.stopped, 1)

    def test_it_rewrites_and_reports(self):
        lane = FakeLane([json.dumps(GOOD)])
        job = jobs.create(self.project_dir, "director", ["1"], part_id="ch01-p1")
        with mock.patch("opsis.executors.lane_service.client", return_value=lane):
            detail = executors.director(self.project_dir, job, self.cfg)
        self.assertIn("1 shot", detail)
        written = json.loads((self.folder / "shots.json").read_text(encoding="utf-8"))
        self.assertEqual(written[0]["beats"], GOOD)

    def test_it_fails_loudly_when_the_director_cannot_fix_a_shot(self):
        lane = FakeLane(['["A hand adjusts the loop"]', '["A hand adjusts the loop"]'])
        job = jobs.create(self.project_dir, "director", ["1"], part_id="ch01-p1")
        with mock.patch("opsis.executors.lane_service.client", return_value=lane):
            with self.assertRaises(executors.ExecutorUnavailable) as ctx:
                executors.director(self.project_dir, job, self.cfg)
        self.assertIn("could not fix", str(ctx.exception))

    def test_no_workspace_is_explained(self):
        job = jobs.create(self.project_dir, "director", ["1"], part_id="ghost-p1")
        with self.assertRaises(executors.ExecutorUnavailable):
            executors.director(self.project_dir, job, self.cfg, lane=FakeLane([]))


if __name__ == "__main__":
    unittest.main()
