"""The storyboard stage: code cuts the shots, the lane paints them."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from opsis import config, executors, jobs, lane as lane_mod, server, shotfile, store, workspace
from opsis.pipeline import storyboard

SUBJECT = "Michael Faraday"
GOOD_BEATS = [
    "Michael Faraday lifts the welded iron ring from the bench, the bar-iron dull and grey "
    "in the window light, its copper helices wound tight on one side.",
    "Faraday turns the ring slowly in both hands, studying where the two coils of copper "
    "wire sit apart on the soft iron, a candle flickering beside him.",
]
PARAS = {
    1: "\u00a7 2. _Evolution of Electricity from Magnetism._",
    2: ("27. A welded ring was made of soft round bar-iron, the metal being seven-eighths "
        "of an inch in thickness (Pl. I. fig. 1.). Three helices were put round one part "
        "of this ring (10.). They could be used separately or conjointly."),
    3: ("28. The helix B was connected by copper wires with a galvanometer three feet from "
        "the ring, as described in Phil. Trans. 1832. The helices of A were connected end "
        "to end so as to form one common helix."),
    4: "[A] Philosophical Transactions, 1834, p. 213.",
}


class FakeLane:
    """Answers each chat with the next reply; records what it was asked."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []
        self.stopped = 0

    def chat(self, messages, **kwargs):
        self.calls.append({"messages": messages, **kwargs})
        reply = self.replies.pop(0)
        return reply(kwargs) if callable(reply) else reply

    def ensure(self):
        return self

    def stop(self):
        self.stopped += 1


def painted(count, beats=None):
    """A reply that paints `count` shots, sized from the schema it was sent."""
    def reply(kwargs):
        n = count or kwargs["response_format"]["json_schema"]["schema"]["properties"][
            "shots"]["minItems"]
        return json.dumps({"shots": [{"scene": "The Royal Institution laboratory.",
                                      "camera": "static", "beats": beats or GOOD_BEATS}
                                     for _ in range(n)]})
    return reply


class SpeakableTest(unittest.TestCase):
    def test_numbers_references_and_markup_are_not_read(self):
        text = storyboard.speakable(PARAS[2])
        self.assertTrue(text.startswith("A welded ring was made"))
        for unspoken in ("27.", "(Pl.", "fig. 1", "(10.)", "_"):
            self.assertNotIn(unspoken, text)

    def test_headings_and_footnotes_are_not_read_at_all(self):
        self.assertEqual(storyboard.speakable(PARAS[1]), "")
        self.assertEqual(storyboard.speakable(PARAS[4]), "")


class SentencesTest(unittest.TestCase):
    def test_an_abbreviation_does_not_end_a_sentence(self):
        sents = storyboard.sentences(PARAS, [1, 2, 3, 4])
        texts = [s["text"] for s in sents]
        self.assertIn("as described in Phil. Trans. 1832.", texts[3])
        self.assertEqual([s["id"] for s in sents], list(range(1, len(sents) + 1)))
        self.assertEqual({s["para"] for s in sents}, {2, 3})


def _sents(*words_and_paras):
    return [{"id": i, "para": p, "text": " ".join(["w"] * w) + ".", "words": w}
            for i, (w, p) in enumerate(words_and_paras, 1)]


class PackTest(unittest.TestCase):
    def test_every_sentence_once_in_order(self):
        sents = _sents(*[(17, n // 3) for n in range(30)])
        shots = storyboard.pack(sents)
        self.assertEqual([s["id"] for shot in shots for s in shot], list(range(1, 31)))

    def test_shots_stay_inside_the_budget(self):
        sents = _sents(*[(17, n // 3) for n in range(30)])
        for shot in storyboard.pack(sents)[:-1]:
            self.assertTrue(40 <= sum(s["words"] for s in shot) <= 90)

    def test_a_long_sentence_is_a_shot_of_its_own(self):
        shots = storyboard.pack(_sents((50, 1), (120, 1), (50, 2)))
        self.assertEqual([[s["words"] for s in shot] for shot in shots], [[50], [120], [50]])

    def test_a_shot_closes_at_a_paragraph_end_once_it_is_long_enough(self):
        shots = storyboard.pack(_sents((45, 1), (30, 2), (30, 2)))
        self.assertEqual([[s["para"] for s in shot] for shot in shots], [[1], [2, 2]])

    def test_a_short_tail_joins_the_shot_before(self):
        shots = storyboard.pack(_sents((60, 1), (10, 2)))
        self.assertEqual(len(shots), 1)


class VetTest(unittest.TestCase):
    def test_good_beats_pass(self):
        self.assertEqual(storyboard.vet(GOOD_BEATS, SUBJECT), [])

    def test_electric_light_is_out_of_period(self):
        beats = [GOOD_BEATS[0], GOOD_BEATS[1] + " A light bulb hums overhead."]
        self.assertTrue(any("does not exist in this period" in p
                            for p in storyboard.vet(beats, SUBJECT)))

    def test_a_later_beat_may_close_in_on_the_apparatus(self):
        beats = [GOOD_BEATS[0], "The galvanometer needle swings across the brass dial "
                                "and settles, the glass face catching the window light."]
        self.assertEqual(storyboard.vet(beats, SUBJECT), [])

    def test_the_first_beat_must_name_him(self):
        beats = [GOOD_BEATS[1].replace("Faraday", "The scientist"), GOOD_BEATS[0]]
        self.assertTrue(storyboard.vet(beats, SUBJECT))


class StoryboardTest(unittest.TestCase):
    def test_narration_is_the_books_words_and_the_schema_fixes_the_count(self):
        lane = FakeLane([painted(0)])
        shots, report = storyboard.storyboard(PARAS, [1, 2, 3, 4], lane=lane,
                                              subject=SUBJECT, style="1940s cel")
        spoken = " ".join(storyboard.speakable(PARAS[n]) for n in (2, 3))
        self.assertEqual(" ".join(s["narration"] for s in shots), spoken)
        sent = lane.calls[0]["response_format"]["json_schema"]["schema"]
        self.assertEqual(sent["properties"]["shots"]["minItems"], len(shots))
        self.assertEqual(sent["properties"]["shots"]["maxItems"], len(shots))
        self.assertEqual(shots[0]["beats"], GOOD_BEATS)
        self.assertTrue(all(s["verbatim"] for s in shots))
        self.assertEqual(report["problems"], {})

    def test_only_the_shots_that_broke_a_rule_are_repainted(self):
        bad = [GOOD_BEATS[0], GOOD_BEATS[1] + " A light bulb hums."]
        lane = FakeLane([painted(0, bad), painted(0)])
        shots, report = storyboard.storyboard(PARAS, [1, 2, 3, 4], lane=lane,
                                              subject=SUBJECT, style="s")
        self.assertEqual(len(lane.calls), 2)
        self.assertEqual(report["repainted"], len(shots))
        self.assertEqual(report["problems"], {})

    def test_beats_still_wrong_after_the_retry_are_kept_and_reported(self):
        bad = [GOOD_BEATS[0], GOOD_BEATS[1] + " A light bulb hums."]
        lane = FakeLane([painted(0, bad), painted(0, bad)])
        shots, report = storyboard.storyboard(PARAS, [1, 2, 3, 4], lane=lane,
                                              subject=SUBJECT, style="s")
        self.assertEqual(shots[0]["beats"], bad)
        self.assertEqual(sorted(report["problems"]), [s["i"] for s in shots])

    def test_a_reply_that_is_not_shots_is_an_error(self):
        with self.assertRaises(storyboard.StoryboardError):
            storyboard.storyboard(PARAS, [2, 3], lane=FakeLane(["not json"]),
                                  subject=SUBJECT, style="s")

    def test_nothing_to_read_is_an_error_before_the_lane_is_asked(self):
        lane = FakeLane([])
        with self.assertRaises(storyboard.StoryboardError):
            storyboard.storyboard(PARAS, [1, 4], lane=lane, subject=SUBJECT, style="s")
        self.assertEqual(lane.calls, [])


class LaneSchemaTest(unittest.TestCase):
    def test_a_schema_reaches_llama_server(self):
        sent = {}

        def post(url, payload):
            sent.update(payload)
            return {"choices": [{"message": {"content": "{}"}}]}

        lane = lane_mod.Lane(post_json=post)
        lane.chat([{"role": "user", "content": "x"}], response_format={"type": "json_schema"})
        self.assertEqual(sent["response_format"], {"type": "json_schema"})
        lane.chat([{"role": "user", "content": "x"}])
        self.assertNotIn("response_format", {k: v for k, v in sent.items()
                                             if k != "response_format"})


class ShotfileCreateTest(unittest.TestCase):
    def test_create_refuses_an_existing_file(self):
        path = Path(tempfile.mkdtemp()) / "ws" / "shots.json"
        shotfile.create(path, [{"i": 1}])
        self.assertEqual(shotfile.load(path), [{"i": 1}])
        with self.assertRaises(FileExistsError):
            shotfile.create(path, [])


class StoryboardJobTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.cfg = config.load(self.root / "data" / "config.json", data_dir=self.root / "data")
        self.cfg.ensure_dirs()
        project = store.create(self.cfg.projects_dir, "Storyboard Book")
        self.project_dir = project.dir
        (project.dir / "chapters.json").write_text(json.dumps([{
            "id": "ch01", "title": "One",
            "paragraphs": [{"n": n, "text": t} for n, t in PARAS.items()]}]), encoding="utf-8")
        project.data["parts"] = [{"id": "ch01-p1", "chapter": "ch01", "from": 1, "to": 4}]
        project.data["look"] = {"style": "1940s cel", "subject": SUBJECT}
        project.save()
        self.client = TestClient(server.create_app(self.cfg))
        self.pid = project.id

    def queue(self, params=None):
        data = {"kind": "storyboard", "targets": "all"}
        if params:
            data["params"] = json.dumps(params)
        response = self.client.post(f"/api/projects/{self.pid}/parts/ch01-p1/jobs", data=data)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def run_job(self, job, lane):
        with mock.patch("opsis.executors.lane_service.client", return_value=lane):
            return executors.storyboard(self.project_dir, job, self.cfg)

    def test_a_new_part_gets_its_shots_inside_the_project(self):
        job = self.queue({"hotswap": False})
        stored = store.load(self.cfg.projects_dir, self.pid).data["workspaces"]["ch01-p1"]
        self.assertEqual(stored, "parts/ch01-p1")
        lane = FakeLane([painted(0)])
        detail = self.run_job(job, lane)
        self.assertIn("storyboard:", detail)
        shots = shotfile.load(self.project_dir / "parts" / "ch01-p1" / "shots.json")
        self.assertTrue(shots and shots[0]["beats"] == GOOD_BEATS)
        self.assertEqual(lane.stopped, 1)
        project = store.load(self.cfg.projects_dir, self.pid)
        self.assertIsNotNone(workspace.workspace_for(project, "ch01-p1"))

    def test_existing_shots_are_kept_unless_forced_and_then_backed_up(self):
        folder = self.project_dir / "parts" / "ch01-p1"
        shotfile.create(folder / "shots.json", [{"i": 1, "beats": ["hand-made"]}])
        job = self.queue({"hotswap": False})
        with self.assertRaisesRegex(executors.ExecutorUnavailable, "already has shots"):
            self.run_job(job, FakeLane([]))
        self.assertEqual(shotfile.load(folder / "shots.json")[0]["beats"], ["hand-made"])

        forced = self.queue({"hotswap": False, "force": True})
        self.run_job(forced, FakeLane([painted(0)]))
        self.assertEqual(shotfile.load(folder / "shots.json")[0]["beats"], GOOD_BEATS)
        backups = list((folder / "archive").glob("shots-*.json"))
        self.assertEqual(len(backups), 1, "the replaced shots.json was not backed up")
        self.assertEqual(json.loads(backups[0].read_text(encoding="utf-8"))[0]["beats"],
                         ["hand-made"])

    def test_a_missing_outside_folder_is_not_recreated(self):
        gone = self.root / "moved-away" / "ch01_1-13"
        project = store.load(self.cfg.projects_dir, self.pid)
        project.data["workspaces"] = {"ch01-p1": str(gone)}
        project.save()
        job = jobs.create(self.project_dir, "storyboard", ["all"], part_id="ch01-p1",
                          params={"hotswap": False})
        with self.assertRaisesRegex(executors.ExecutorUnavailable, "attach it again"):
            self.run_job(job, FakeLane([]))
        self.assertFalse(gone.exists())


if __name__ == "__main__":
    unittest.main()
