"""The storyboard stage: one brief for any model; code copies narration and checks structure."""
import json
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient

from opsis import (config, executors, jobs, lane as lane_mod, server, shotfile, store,
                   storyboard_writers as writers, workspace)
from opsis.pipeline import storyboard

SUBJECT = "Michael Faraday"
BEATS = ["Michael Faraday lifts the welded iron ring, dull grey in the window light.",
         "He turns it in both hands, studying the copper coils wound on one side."]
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


def one_shot(conversation):
    """A valid storyboard: every sentence in one shot (the test passage is short)."""
    count = int(re.search(r"The passage, (\d+) sentences", conversation[0]["content"]).group(1))
    return json.dumps({"shots": [{"first": 1, "last": count, "scene": "The laboratory.",
                                  "camera": "static", "beats": BEATS}]})


class FakeWriter:
    name = "fake"

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def write(self, system, conversation, schema):
        self.calls.append({"system": system, "conversation": conversation, "schema": schema})
        reply = self.replies.pop(0)
        return reply(conversation) if callable(reply) else reply


class FakeLane:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []
        self.stopped = 0

    def chat(self, messages, **kwargs):
        self.calls.append({"messages": messages, **kwargs})
        reply = self.replies.pop(0)
        return reply(messages[1:]) if callable(reply) else reply

    def ensure(self):
        return self

    def stop(self):
        self.stopped += 1


def _sents(*words):
    return [{"id": i, "para": 1, "text": "w " * w, "words": w} for i, w in enumerate(words, 1)]


def _shot(first, last, beats=2):
    return {"first": first, "last": last, "scene": "s", "camera": "static",
            "beats": BEATS[:1] * beats}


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
        self.assertIn("as described in Phil. Trans. 1832.", sents[3]["text"])
        self.assertEqual([s["id"] for s in sents], list(range(1, len(sents) + 1)))
        self.assertEqual({s["para"] for s in sents}, {2, 3})


class CheckTest(unittest.TestCase):
    def test_a_storyboard_that_follows_the_brief_passes(self):
        reply = {"shots": [_shot(1, 2), _shot(3, 3, beats=3)]}
        self.assertEqual(storyboard.check(reply, _sents(30, 30, 50)), [])

    def test_a_skipped_sentence_is_named(self):
        problems = storyboard.check({"shots": [_shot(1, 1), _shot(3, 3)]}, _sents(50, 50, 50))
        self.assertTrue(any("next unused sentence is 2" in p for p in problems))

    def test_a_shot_over_budget_is_named_unless_it_is_one_sentence(self):
        self.assertTrue(storyboard.check({"shots": [_shot(1, 2)]}, _sents(60, 60)))
        self.assertEqual(storyboard.check({"shots": [_shot(1, 1), _shot(2, 2)]},
                                          _sents(120, 60)), [])

    def test_a_short_shot_is_allowed_only_at_the_end(self):
        self.assertTrue(storyboard.check({"shots": [_shot(1, 1), _shot(2, 2)]}, _sents(20, 60)))
        self.assertEqual(storyboard.check({"shots": [_shot(1, 1), _shot(2, 2)]},
                                          _sents(60, 20)), [])

    def test_a_short_shot_is_allowed_when_the_next_sentence_cannot_join_it(self):
        # 25 + 76 > 90: the 25-word sentence has nowhere else to go.
        self.assertEqual(storyboard.check({"shots": [_shot(1, 1), _shot(2, 2)]},
                                          _sents(25, 76)), [])

    def test_beats_must_be_two_or_three(self):
        problems = storyboard.check({"shots": [_shot(1, 1, beats=1)]}, _sents(50))
        self.assertTrue(any("needs 2 or 3" in p for p in problems))

    def test_unused_sentences_at_the_end_are_named(self):
        problems = storyboard.check({"shots": [_shot(1, 1)]}, _sents(50, 50))
        self.assertTrue(any("sentences 2-2 are in no shot" in p for p in problems))


class StoryboardTest(unittest.TestCase):
    def test_narration_is_copied_from_the_sentences_the_model_chose(self):
        writer = FakeWriter([one_shot])
        shots, report = storyboard.storyboard(PARAS, [1, 2, 3, 4], writer=writer,
                                              subject=SUBJECT, style="1940s cel")
        spoken = " ".join(storyboard.speakable(PARAS[n]) for n in (2, 3))
        self.assertEqual(shots[0]["narration"], spoken)
        self.assertEqual(shots[0]["paras"], [2, 3])
        self.assertEqual(shots[0]["beats"], BEATS)
        self.assertFalse(report["corrected"])
        self.assertEqual(writer.calls[0]["schema"], storyboard.SCHEMA)
        self.assertIn("storyboard artist", writer.calls[0]["system"])

    def test_one_correction_turn_carries_the_specific_errors(self):
        bad = json.dumps({"shots": [_shot(1, 1)]})
        writer = FakeWriter([bad, one_shot])
        shots, report = storyboard.storyboard(PARAS, [2, 3], writer=writer,
                                              subject=SUBJECT, style="s")
        self.assertTrue(report["corrected"])
        retry = writer.calls[1]["conversation"]
        self.assertEqual(retry[-2], {"role": "assistant", "content": bad})
        self.assertIn("are in no shot", retry[-1]["content"])

    def test_a_writer_that_cannot_follow_the_brief_fails_the_stage(self):
        writer = FakeWriter(["not json", "still not json"])
        with self.assertRaisesRegex(storyboard.StoryboardError,
                                    "fake could not follow the brief"):
            storyboard.storyboard(PARAS, [2, 3], writer=writer, subject=SUBJECT, style="s")

    def test_a_project_brief_replaces_the_default_and_may_contain_braces(self):
        writer = FakeWriter([one_shot])
        storyboard.storyboard(PARAS, [2, 3], writer=writer, subject=SUBJECT, style="s",
                              brief_text='Our brief {"like": "json"}: {low}-{high} words.')
        self.assertEqual(writer.calls[0]["system"],
                         'Our brief {"like": "json"}: 40-90 words.')

    def test_nothing_to_read_is_an_error_before_the_model_is_asked(self):
        writer = FakeWriter([])
        with self.assertRaises(storyboard.StoryboardError):
            storyboard.storyboard(PARAS, [1, 4], writer=writer, subject=SUBJECT, style="s")
        self.assertEqual(writer.calls, [])


class LaneWriterTest(unittest.TestCase):
    def test_the_schema_reaches_llama_server(self):
        sent = {}

        def post(url, payload):
            sent.update(payload)
            return {"choices": [{"message": {"content": "{}"}}]}

        writer = writers.LaneWriter(lane_mod.Lane(post_json=post), "C:/m/Qwen3-4B-Q4.gguf")
        writer.write("brief", [{"role": "user", "content": "x"}], storyboard.SCHEMA)
        self.assertEqual(sent["messages"][0], {"role": "system", "content": "brief"})
        self.assertEqual(sent["response_format"]["json_schema"]["schema"], storyboard.SCHEMA)
        self.assertEqual(writer.name, "local (Qwen3-4B-Q4)")


class FakeClaude:
    def __init__(self, response=None, error=None):
        self.sent = None
        self.response, self.error = response, error
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.sent = kwargs
        if self.error:
            raise self.error
        return self.response


def _response(text="{}", stop="end_turn", category=None):
    return SimpleNamespace(
        content=[SimpleNamespace(type="thinking", thinking=""),
                 SimpleNamespace(type="text", text=text)],
        stop_reason=stop, model="claude-opus-5-5",
        stop_details=SimpleNamespace(category=category) if category else None,
        usage=SimpleNamespace(input_tokens=10, output_tokens=20, cache_read_input_tokens=5))


class ClaudeWriterTest(unittest.TestCase):
    def test_the_request_carries_the_brief_schema_and_fallback(self):
        client = FakeClaude(_response('{"shots": []}'))
        writer = writers.ClaudeWriter(client=client)
        text = writer.write("brief", [{"role": "user", "content": "x"}], storyboard.SCHEMA)
        self.assertEqual(text, '{"shots": []}')
        sent = client.sent
        self.assertEqual(sent["model"], "claude-opus-5-5")
        self.assertEqual(sent["system"], "brief")
        self.assertEqual(sent["output_config"]["format"],
                         {"type": "json_schema", "schema": storyboard.SCHEMA})
        self.assertEqual(sent["output_config"]["effort"], "medium")
        self.assertEqual(sent["fallbacks"], "default")
        self.assertNotIn("temperature", sent)
        self.assertEqual(writer.usage[0]["output_tokens"], 20)

    def test_a_refusal_is_an_error_not_a_storyboard(self):
        writer = writers.ClaudeWriter(client=FakeClaude(_response(stop="refusal", category="x")))
        with self.assertRaisesRegex(writers.WriterError, "declined"):
            writer.write("b", [], {})

    def test_missing_credentials_say_how_to_sign_in(self):
        error = type("AuthenticationError", (Exception,), {})("401")
        writer = writers.ClaudeWriter(client=FakeClaude(error=error))
        with self.assertRaisesRegex(writers.WriterError, "ant auth login"):
            writer.write("b", [], {})

    def test_an_unknown_writer_is_refused(self):
        with self.assertRaises(writers.WriterError):
            writers.choose("gpt")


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
        lane = FakeLane([one_shot])
        detail = self.run_job(job, lane)
        self.assertIn("storyboard by local", detail)
        shots = shotfile.load(self.project_dir / "parts" / "ch01-p1" / "shots.json")
        self.assertEqual(shots[0]["beats"], BEATS)
        self.assertEqual(lane.stopped, 1)
        project = store.load(self.cfg.projects_dir, self.pid)
        self.assertIsNotNone(workspace.workspace_for(project, "ch01-p1"))

    def test_the_claude_writer_needs_no_lane_and_leaves_comfy_alone(self):
        job = self.queue({"writer": "claude"})
        listing = storyboard.request(storyboard.sentences(PARAS, [1, 2, 3, 4]),
                                     subject=SUBJECT, style="s")
        claude = writers.ClaudeWriter(client=FakeClaude(_response(one_shot([{"content": listing}]))))
        with mock.patch("opsis.executors.writers.ClaudeWriter", return_value=claude), \
                mock.patch("opsis.executors.hotswap.make_room") as room, \
                mock.patch("opsis.executors.lane_service.client") as lane_client:
            detail = executors.storyboard(self.project_dir, job, self.cfg)
        self.assertIn("storyboard by claude", detail)
        room.assert_not_called()
        lane_client.assert_not_called()

    def test_existing_shots_are_kept_unless_forced_and_then_backed_up(self):
        folder = self.project_dir / "parts" / "ch01-p1"
        shotfile.create(folder / "shots.json", [{"i": 1, "beats": ["hand-made"]}])
        job = self.queue({"hotswap": False})
        with self.assertRaisesRegex(executors.ExecutorUnavailable, "already has shots"):
            self.run_job(job, FakeLane([]))
        self.assertEqual(shotfile.load(folder / "shots.json")[0]["beats"], ["hand-made"])

        forced = self.queue({"hotswap": False, "force": True})
        self.run_job(forced, FakeLane([one_shot]))
        self.assertEqual(shotfile.load(folder / "shots.json")[0]["beats"], BEATS)
        backups = list((folder / "archive").glob("shots-*.json"))
        self.assertEqual(len(backups), 1, "the replaced shots.json was not backed up")
        self.assertEqual(json.loads(backups[0].read_text(encoding="utf-8"))[0]["beats"],
                         ["hand-made"])

    def test_a_writer_that_cannot_follow_the_brief_fails_the_job_and_writes_nothing(self):
        job = self.queue({"hotswap": False})
        with self.assertRaisesRegex(executors.ExecutorUnavailable, "could not follow the brief"):
            self.run_job(job, FakeLane(["{}", "{}"]))
        self.assertFalse((self.project_dir / "parts" / "ch01-p1" / "shots.json").exists())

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
