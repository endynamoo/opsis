"""Continuity: extraction, the fact ledger, retrieval, judgement and the job.

Every model reply here is a string in a test; nothing starts llama-server, ComfyUI
or a render. The fixture is the pipeline's own artifact shape — `shots.json` with
narration, scene and beats — so the extractor is exercised on what the app really
reads.
"""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from opsis import config, continuity, executors, jobs, lane, server, store, worker

BOOK = (
    "CHAPTER I\n\nInduction is the power which electricity of tension possesses of "
    "causing an opposite electrical state in its vicinity.\n\n"
    "CHAPTER II\n\nFaraday's hair was grey now, and he walked with a limp.\n\n"
    "CHAPTER III\n\nHe lifted the galvanometer from the bench.\n"
)

SHOTS_CH01 = [
    {
        "i": 1,
        "paras": [1],
        "narration": ("Faraday was a tall man in his forties, with black hair. "
                      "He wore a grey tailcoat and carried a brass watch. "
                      "A scar crossed his left hand. "
                      "Faraday knew that the coil was still hot."),
        "camera": "static",
        "scene": "Faraday at the bench in the laboratory at night.",
        "beats": ["Faraday adjusts the copper coil on the bench.",
                  "He touches the scar on his left hand."],
    },
    {
        "i": 2,
        "paras": [2],
        "narration": "The galvanometer lay on the table beside the window.",
        "camera": "push-in",
        "scene": "Dawn in the laboratory.",
        "beats": ["Faraday lifts the galvanometer from the table."],
    },
]

SHOTS_CH02 = [
    {
        "i": 1,
        "paras": [3],
        "narration": "Faraday's hair was grey now, and he walked with a limp.",
        "camera": "static",
        "scene": "Faraday in the study at dusk.",
        "beats": ["Faraday's grey hair catches the lamp.",
                  "He crosses the study without his watch."],
    },
]


class FakeLane:
    """A lane whose replies are strings: no server, no model, no socket."""

    def __init__(self, replies=None, error=None, down=None, on_chat=None):
        self.replies = list(replies or [])
        self.calls = []
        self.error = error
        self.down = down
        self.on_chat = on_chat
        self.base_url = "http://127.0.0.1:8091"

    def ensure(self):
        if self.down is not None:
            raise self.down
        return self

    def chat(self, messages, **kwargs):
        self.calls.append(messages)
        if self.on_chat:
            self.on_chat(len(self.calls))
        if self.error:
            raise self.error
        return self.replies.pop(0) if self.replies else "[]"


def _workspace(root: Path, shots: list[dict]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "shots.json").write_text(json.dumps(shots), encoding="utf-8")
    return root


def _project(root: Path, parts: list[dict], workspaces: dict) -> config.Config:
    cfg = config.load(root / "data" / "config.json", data_dir=root / "data")
    cfg.ensure_dirs()
    project = store.create(cfg.projects_dir, "Continuity Book")
    project.data["parts"] = parts
    project.data["workspaces"] = {k: str(v) for k, v in workspaces.items()}
    project.data["look"] = {"subject": "Faraday", "style": "cel"}
    project.save()
    return cfg


TWO_PARTS = [
    {"id": "ch01-p1", "chapter": "ch01", "from": 1, "to": 2, "count": 2},
    {"id": "ch02-p1", "chapter": "ch02", "from": 3, "to": 3, "count": 1},
]


def _two_part_project(root: Path):
    first = _workspace(root / "ws" / "ch01", SHOTS_CH01)
    second = _workspace(root / "ws" / "ch02", SHOTS_CH02)
    cfg = _project(root, TWO_PARTS, {"ch01-p1": first, "ch02-p1": second})
    project = store.load(cfg.projects_dir, "continuity-book")
    return cfg, project, first, second


class ExtractionTest(unittest.TestCase):
    def setUp(self):
        self.facts = continuity.extract(SHOTS_CH01, chapter="ch01", part="ch01-p1",
                                        characters=["Faraday"])

    def by_kind(self, kind):
        return [f for f in self.facts if f["kind"] == kind]

    def find(self, subject, attribute):
        return next(f for f in self.facts
                    if f["subject"] == subject and f["attribute"] == attribute)

    def test_character_attributes_are_extracted(self):
        self.assertEqual(self.find("Faraday", "hair")["value"], "black")
        self.assertEqual(self.find("Faraday", "build")["value"], "tall")
        self.assertEqual(self.find("Faraday", "age")["value"], "in his forties")

    def test_clothing_and_possessions_are_extracted(self):
        clothing = self.find("Faraday", "clothing")["value"]
        self.assertIn("tailcoat", clothing)
        possession = self.find("Faraday", "possession")["value"]
        self.assertIn("watch", possession)

    def test_injury_presence_location_time_and_knowledge_are_extracted(self):
        self.assertEqual(self.find("Faraday", "injury")["value"], "scar")
        self.assertEqual(self.find("Faraday", "presence")["value"], "present")
        self.assertTrue(any(f["value"] == "night" for f in self.by_kind("time")))
        locations = " ".join(f["value"] for f in self.by_kind("location"))
        self.assertIn("laboratory", locations)
        knowledge = self.by_kind("knowledge")
        self.assertTrue(knowledge)
        self.assertIn("coil was still hot", knowledge[0]["value"])

    def test_prop_location_is_extracted(self):
        props = [f for f in self.facts if f["kind"] == "prop"]
        self.assertTrue(props)
        galvanometer = next(f for f in props if f["subject"] == "the galvanometer")
        self.assertIn("table", galvanometer["value"])

    def test_every_fact_carries_provenance_and_a_span(self):
        for fact in self.facts:
            self.assertTrue(fact["id"])
            self.assertTrue(fact["statement"])
            provenance = fact["provenance"]
            self.assertEqual(provenance["chapter"], "ch01")
            self.assertEqual(provenance["part"], "ch01-p1")
            self.assertIn(provenance["field"], ("narration", "scene", "beat"))
            self.assertTrue(provenance["span"])

    def test_the_span_points_at_the_real_sentence(self):
        hair = self.find("Faraday", "hair")
        provenance = hair["provenance"]
        narration = SHOTS_CH01[0]["narration"]
        self.assertEqual(provenance["field"], "narration")
        self.assertEqual(provenance["shot"], 1)
        self.assertEqual(provenance["beat"], 0)
        self.assertEqual(narration[provenance["start"]:provenance["end"]],
                         provenance["span"])
        self.assertIn("black hair", provenance["span"])

    def test_scene_and_beat_facts_point_at_their_own_unit(self):
        presence = self.find("Faraday", "presence")
        self.assertIn(presence["provenance"]["field"], ("narration", "scene", "beat"))
        scar = self.find("Faraday", "injury")
        self.assertEqual(scar["provenance"]["field"], "narration")

    def test_no_characters_means_only_scene_facts(self):
        shots = [{"i": 1, "paras": [1],
                  "narration": "In the laboratory at night, the galvanometer lay on the table.",
                  "scene": "", "beats": []}]
        facts = continuity.extract(shots, chapter="ch01", characters=[])
        self.assertTrue(facts)
        self.assertTrue(all(f["kind"] in ("time", "location", "prop") for f in facts),
                        facts)
        self.assertNotIn("Faraday", {f["subject"] for f in facts})

    def test_extraction_is_deterministic(self):
        again = continuity.extract(SHOTS_CH01, chapter="ch01", part="ch01-p1",
                                   characters=["Faraday"])
        self.assertEqual(self.facts, again)


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        cfg = _project(self.root, TWO_PARTS[:1], {})
        self.project_dir = cfg.projects_dir / "continuity-book"
        self.facts = continuity.extract(SHOTS_CH01, chapter="ch01", part="ch01-p1",
                                       characters=["Faraday"])

    def test_facts_live_in_the_project_folder(self):
        continuity.replace_part_facts(self.project_dir, chapter="ch01", part="ch01-p1",
                                      facts=self.facts)
        self.assertTrue((self.project_dir / "continuity" / "facts.json").exists())

    def test_re_extracting_a_part_replaces_and_never_duplicates(self):
        continuity.replace_part_facts(self.project_dir, chapter="ch01", part="ch01-p1",
                                      facts=self.facts)
        first = continuity.all_facts(self.project_dir)
        continuity.replace_part_facts(self.project_dir, chapter="ch01", part="ch01-p1",
                                      facts=continuity.extract(
                                          SHOTS_CH01, chapter="ch01", part="ch01-p1",
                                          characters=["Faraday"]))
        second = continuity.all_facts(self.project_dir)
        self.assertEqual(len(first), len(second))
        self.assertEqual([f["id"] for f in first], [f["id"] for f in second])

    def test_other_parts_of_a_chapter_survive_a_part_re_extract(self):
        other = continuity.extract(SHOTS_CH02, chapter="ch01", part="ch01-p2",
                                   characters=["Faraday"])
        continuity.replace_part_facts(self.project_dir, chapter="ch01", part="ch01-p1",
                                      facts=self.facts)
        continuity.replace_part_facts(self.project_dir, chapter="ch01", part="ch01-p2",
                                      facts=other)
        continuity.replace_part_facts(self.project_dir, chapter="ch01", part="ch01-p1",
                                      facts=self.facts)
        doc = continuity.load_facts(self.project_dir)
        parts = doc["chapters"]["ch01"]["parts"]
        self.assertEqual(sorted(parts), ["ch01-p1", "ch01-p2"])
        self.assertEqual(len(parts["ch01-p1"]["facts"]), len(self.facts))

    def test_findings_are_replaced_per_beat(self):
        continuity.ensure_part(self.project_dir, "ch01-p1", chapter="ch01")
        continuity.record_beat(self.project_dir, "ch01-p1", "01_0", [])
        report = continuity.part_report(self.project_dir, "ch01-p1")
        self.assertEqual(report["checked"], 1)
        self.assertEqual(report["findings"], [])


class RetrievalTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.order = continuity.order_key(TWO_PARTS)

    def _facts(self, shots, chapter, part):
        return continuity.extract(shots, chapter=chapter, part=part,
                                  characters=["Faraday"])

    def test_the_hair_fact_ranks_first_for_a_hair_beat(self):
        facts = self._facts(SHOTS_CH01, "ch01", "ch01-p1")
        hits = continuity.retrieve(
            "Faraday's grey hair catches the lamp.", facts,
            position=(1, 3, 1, 0), order=self.order)
        self.assertTrue(hits)
        self.assertEqual(hits[0][1]["attribute"], "hair")

    def test_facts_from_later_beats_are_not_retrieved(self):
        facts = self._facts(SHOTS_CH01, "ch01", "ch01-p1")
        # Shot 1 beat 0 may only see what came before it, never itself or shot 2.
        hits = continuity.retrieve(
            "black hair", facts, position=(0, 1, 1, 0), order=self.order)
        self.assertEqual(hits, [])

    def test_earlier_chapters_are_retrieved_for_a_new_chapter(self):
        facts = self._facts(SHOTS_CH01, "ch01", "ch01-p1")
        hits = continuity.retrieve(
            "Faraday's grey hair", facts, position=(1, 3, 1, 0), order=self.order)
        self.assertTrue(all(f["provenance"]["chapter"] == "ch01" for _s, f in hits))

    def test_a_characters_durable_facts_are_in_the_window_even_without_a_hair_word(self):
        facts = self._facts(SHOTS_CH01, "ch01", "ch01-p1")
        hits = continuity.retrieve(
            "Faraday raises the lantern.", facts, position=(1, 3, 1, 0),
            order=self.order, limit=8)
        # BM25 alone puts "Faraday is present" first; a durable fact must lead instead.
        self.assertNotEqual(hits[0][1]["kind"], "presence")
        self.assertTrue(any(f["kind"] in continuity.DURABLE_KINDS for _s, f in hits))

    def test_the_durable_block_is_capped_so_bm25_still_gets_a_slot(self):
        facts = self._facts(SHOTS_CH01, "ch01", "ch01-p1")
        hits = continuity.retrieve(
            "Faraday watch hair", facts, position=(1, 3, 1, 0), order=self.order,
            limit=3)
        self.assertLessEqual(len(hits), 3)
        self.assertLessEqual(
            sum(1 for _s, f in hits if f["kind"] in continuity.DURABLE_KINDS), 2)

    def test_retrieval_is_deterministic_and_capped(self):
        facts = self._facts(SHOTS_CH01, "ch01", "ch01-p1")
        first = continuity.retrieve("Faraday watch hair", facts,
                                    position=(1, 3, 1, 0), order=self.order, limit=3)
        second = continuity.retrieve("Faraday watch hair", facts,
                                     position=(1, 3, 1, 0), order=self.order, limit=3)
        self.assertEqual([f["id"] for _s, f in first], [f["id"] for _s, f in second])
        self.assertLessEqual(len(first), 3)


class ParseTest(unittest.TestCase):
    def setUp(self):
        self.facts = continuity.extract(SHOTS_CH01, chapter="ch01", part="ch01-p1",
                                       characters=["Faraday"])

    def test_a_valid_reply_becomes_findings(self):
        reply = json.dumps([{
            "fact": 1, "severity": "high", "span": "grey hair",
            "explanation": "Faraday's hair was black in chapter one."}])
        parsed = continuity.parse_findings(reply, self.facts)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["severity"], "high")
        self.assertEqual(parsed[0]["fact"]["id"], self.facts[0]["id"])

    def test_fences_and_chatter_are_tolerated(self):
        reply = ('Sure, here you go:\n```json\n[{"fact": 2, "severity": "low", '
                 '"span": "x", "explanation": "y"}]\n```')
        self.assertEqual(len(continuity.parse_findings(reply, self.facts)), 1)

    def test_a_single_object_is_accepted(self):
        reply = json.dumps({"fact": 1, "severity": "medium", "span": "x",
                            "explanation": "y"})
        self.assertEqual(len(continuity.parse_findings(reply, self.facts)), 1)

    def test_garbage_and_empty_degrade_to_no_findings(self):
        for reply in ("", "   ", "no array here", "[not json", None, 42,
                      '{"suddenly": "an object with no fact"}'):
            self.assertEqual(continuity.parse_findings(reply, self.facts), [])

    def test_an_unknown_fact_number_is_dropped(self):
        reply = json.dumps([{"fact": 99, "severity": "high", "span": "x",
                             "explanation": "y"}])
        self.assertEqual(continuity.parse_findings(reply, self.facts), [])

    def test_an_unknown_severity_becomes_medium(self):
        reply = json.dumps([{"fact": 1, "severity": "catastrophic", "span": "x",
                             "explanation": "y"}])
        self.assertEqual(continuity.parse_findings(reply, self.facts)[0]["severity"],
                         "medium")

    def test_duplicates_are_collapsed_and_the_list_is_capped(self):
        one = {"fact": 1, "severity": "high", "span": "same", "explanation": "same"}
        reply = json.dumps([one, one] + [
            {"fact": 1, "severity": "high", "span": f"s{i}", "explanation": f"e{i}"}
            for i in range(10)])
        parsed = continuity.parse_findings(reply, self.facts)
        self.assertLessEqual(len(parsed), continuity.MAX_FINDINGS_PER_BEAT)
        self.assertEqual(len({(f["fact"]["id"], f["span"]) for f in parsed}),
                         len(parsed))

    def test_the_prompt_lists_the_facts_with_their_sources(self):
        prior = self.facts[:3]
        messages = continuity.messages("a beat", prior)
        self.assertIn("continuity editor", messages[0]["content"])
        self.assertIn("Reply ONLY with a JSON array", messages[0]["content"])
        self.assertIn("ch01 s01 b0", messages[1]["content"])
        self.assertIn(prior[0]["statement"], messages[1]["content"])

    def test_judge_returns_nothing_without_facts(self):
        self.assertEqual(continuity.judge("a beat", [], FakeLane()), [])


class ContinuityJobTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.cfg, self.project, self.first, self.second = _two_part_project(self.root)
        self.execute = lambda project_dir, job, cfg: executors.continuity(
            project_dir, job, cfg, lane=self.lane)

    def _job(self, **params):
        settings = {"force": True}
        settings.update(params)
        return jobs.create(self.project.dir, "continuity", ["all"],
                           part_id="ch02-p1", params=settings)

    def _run(self, lane_obj):
        self.lane = lane_obj
        return worker.run_once(self.cfg, self.execute)

    def test_a_job_walks_queued_running_done_and_records_a_finding(self):
        reply = json.dumps([{
            "fact": 1, "severity": "high", "span": "grey hair",
            "explanation": "Chapter one gives Faraday black hair."}])
        job = self._job()
        finished = self._run(FakeLane([reply]))
        self.assertEqual(finished["state"], "done", finished["detail"])
        self.assertIn("1 finding", finished["detail"])
        stored = jobs.load(self.project.dir, job["id"])
        self.assertEqual(stored["state"], "done")

        report = continuity.part_report(self.project.dir, "ch02-p1")
        self.assertEqual(len(report["findings"]), 1)
        finding = report["findings"][0]
        self.assertEqual(finding["severity"], "high")
        self.assertEqual(finding["target"], "01_0")
        self.assertEqual(finding["fact"]["provenance"]["chapter"], "ch01")
        self.assertIn("hair", finding["fact"]["statement"])
        self.assertIn("black", finding["fact"]["statement"])
        self.assertEqual(report["by_beat"]["01_0"][0]["id"], finding["id"])

    def test_it_extracts_the_prior_chapter_before_judging(self):
        self._job()
        self._run(FakeLane([]))
        facts = continuity.facts_by_chapter(self.project.dir)
        self.assertGreater(facts["ch01"], 5)
        self.assertGreater(facts["ch02"], 0)

    def test_re_running_skips_checked_beats_unless_forced(self):
        first = FakeLane([json.dumps([{"fact": 1, "severity": "high", "span": "a",
                                       "explanation": "b"}])] * 2)
        self._job(force=False)
        self._run(first)
        calls_after_first = len(first.calls)
        self.assertEqual(calls_after_first, 2)

        second = FakeLane([])
        self._job(force=False)
        finished = self._run(second)
        self.assertEqual(len(second.calls), 0)
        self.assertIn("already checked", finished["detail"])

        third = FakeLane([])
        self._job(force=True)
        self._run(third)
        self.assertEqual(len(third.calls), 2)

    def test_facts_do_not_grow_when_the_job_runs_again(self):
        self._run(FakeLane([]))
        first = continuity.facts_by_chapter(self.project.dir)
        self._run(FakeLane([]))
        self.assertEqual(continuity.facts_by_chapter(self.project.dir), first)

    def test_malformed_model_output_is_no_findings_not_a_failure(self):
        self._job()
        finished = self._run(FakeLane(["I cannot help with that.", ""]))
        self.assertEqual(finished["state"], "done", finished["detail"])
        self.assertEqual(continuity.part_report(self.project.dir,
                                                "ch02-p1")["findings"], [])

    def test_a_lane_that_is_down_fails_with_an_actionable_reason(self):
        job = self._job()
        gone = FakeLane(down=lane.LaneError("connection refused"))
        finished = self._run(gone)
        self.assertEqual(finished["state"], "failed")
        self.assertIn("storyboard lane", finished["detail"])
        self.assertIn("connection refused", finished["detail"])
        self.assertEqual(jobs.load(self.project.dir, job["id"])["state"], "failed")

    def test_a_timeout_on_every_beat_fails_rather_than_claiming_success(self):
        self._job()
        finished = self._run(FakeLane(error=lane.LaneError("timed out")))
        # ensure() succeeds (the lane is up), then every judged beat times out.
        self.assertEqual(finished["state"], "failed")
        self.assertIn("answered none", finished["detail"])
        self.assertTrue((self.project.dir / "jobs" / f"{finished['id']}.log").exists())

    def test_a_per_beat_timeout_is_recorded_and_the_rest_finishes(self):
        class Flaky(FakeLane):
            def chat(self, messages, **kwargs):
                self.calls.append(messages)
                if len(self.calls) == 1:
                    raise lane.LaneError("timed out on this beat")
                return "[]"

        job = self._job()
        finished = self._run(Flaky())
        self.assertEqual(finished["state"], "done", finished["detail"])
        self.assertIn("1 beat(s) the lane did not answer", finished["detail"])
        report = continuity.part_report(self.project.dir, "ch02-p1")
        self.assertEqual(report["errors"], 1)
        self.assertEqual(jobs.load(self.project.dir, job["id"])["state"], "done")

        # A beat that timed out is retried; a beat already judged is not.
        retry = FakeLane([])
        self._job(force=False)
        self._run(retry)
        self.assertEqual(len(retry.calls), 1)

    def test_cancelling_mid_job_stops_it_and_keeps_the_cancelled_record(self):
        holder = {}

        def cancel_on_first(n):
            if n == 1:
                jobs.cancel(self.project.dir, holder["id"])

        job = self._job()
        holder["id"] = job["id"]
        finished = self._run(FakeLane([], on_chat=cancel_on_first))
        self.assertEqual(finished["state"], "cancelled")
        self.assertEqual(jobs.load(self.project.dir, job["id"])["state"], "cancelled")
        log = (self.project.dir / "jobs" / f"{job['id']}.log").read_text(encoding="utf-8")
        self.assertIn("cancelled", log)

    def test_a_job_without_a_workspace_says_so(self):
        job = jobs.create(self.project.dir, "continuity", ["all"], part_id="ghost-p1")
        with self.assertRaises(executors.ExecutorUnavailable):
            executors.continuity(self.project.dir, job, self.cfg, lane=FakeLane())

    def test_findings_never_touch_the_storyboard_or_the_render_inputs(self):
        takes = self.first / "takes.json"
        takes.write_text('{"01_0": {"current": 0, "takes": []}}', encoding="utf-8")
        edits = self.first / "edits.json"
        edits.write_text('{"01_0": {"handling": "freeze"}}', encoding="utf-8")
        before = {p.name: p.read_bytes() for p in
                  (self.first / "shots.json", self.second / "shots.json", takes, edits)}
        self._job()
        self._run(FakeLane([json.dumps([{"fact": 1, "severity": "high",
                                         "span": "a", "explanation": "b"}])]))
        after = {p.name: p.read_bytes() for p in
                 (self.first / "shots.json", self.second / "shots.json", takes, edits)}
        self.assertEqual(before, after)
        self.assertTrue((self.project.dir / "continuity" / "findings.json").exists())

    def test_the_render_path_does_not_read_continuity(self):
        repo = Path(__file__).resolve().parents[1]
        assemble = (repo / "opsis" / "pipeline" / "assemble.py").read_text(
            encoding="utf-8")
        self.assertNotIn("continuity", assemble.lower())
        source = (repo / "opsis" / "executors.py").read_text(encoding="utf-8")
        start = source.index("def assemble(")
        end = source.index("def continuity(")
        self.assertNotIn("continuity", source[start:end].lower())


class ContinuityApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.cfg = config.load(self.tmp / "config.json", data_dir=self.tmp / "data")
        self.cfg.ensure_dirs()
        self.client = TestClient(server.create_app(self.cfg))
        self.project = self.client.post("/api/projects", data={
            "title": "Continuity", "text": BOOK, "part_size": 1}).json()
        self.part_id = self.project["parts"][1]["id"]
        folder = _workspace(self.tmp / "ws" / "chapter-two", SHOTS_CH02)
        attached = self.client.post(
            f'/api/projects/{self.project["id"]}/workspaces',
            data={"part_id": self.part_id, "path": str(folder)})
        self.assertEqual(attached.status_code, 200, attached.text)
        self.project_dir = self.cfg.projects_dir / self.project["id"]

    def test_the_summary_starts_empty(self):
        body = self.client.get(f'/api/projects/{self.project["id"]}/continuity').json()
        self.assertEqual(body["fact_total"], 0)
        self.assertEqual(body["finding_total"], 0)
        self.assertEqual(body["parts"], [])

    def test_a_continuity_job_can_be_queued_through_the_api(self):
        response = self.client.post(
            f'/api/projects/{self.project["id"]}/parts/{self.part_id}/jobs',
            data={"kind": "continuity", "targets": "all",
                  "params": json.dumps({"force": True})})
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["kind"], "continuity")
        self.assertEqual(response.json()["params"]["force"], True)

    def test_the_part_report_carries_the_findings_and_their_source(self):
        facts = continuity.extract(SHOTS_CH01, chapter="ch01", part="ch01-p1",
                                   characters=["Faraday"])
        continuity.replace_part_facts(self.project_dir, chapter="ch01",
                                       part="ch01-p1", facts=facts)
        parsed = continuity.parse_findings(json.dumps([{
            "fact": 1, "severity": "high", "span": "grey hair",
            "explanation": "It was black."}]), facts)
        made = continuity.make_findings(parsed, chapter="ch02", part=self.part_id,
                                        shot=1, beat=0, target="01_0")
        continuity.ensure_part(self.project_dir, self.part_id, chapter="ch02")
        continuity.record_beat(self.project_dir, self.part_id, "01_0", made)

        body = self.client.get(
            f'/api/projects/{self.project["id"]}/parts/{self.part_id}/continuity').json()
        self.assertEqual(body["chapter"], "ch02")
        self.assertEqual(body["checked"], 1)
        self.assertEqual(len(body["findings"]), 1)
        self.assertIn("01_0", body["by_beat"])
        finding = body["by_beat"]["01_0"][0]
        self.assertEqual(finding["severity"], "high")
        self.assertEqual(finding["fact"]["provenance"]["chapter"], "ch01")
        self.assertTrue(finding["fact"]["statement"])

        summary = self.client.get(
            f'/api/projects/{self.project["id"]}/continuity').json()
        self.assertEqual(summary["facts"]["ch01"], len(facts))
        self.assertEqual(summary["findings"]["ch02"], 1)
        self.assertEqual(summary["parts"][0]["id"], self.part_id)

    def test_an_unknown_part_is_404(self):
        response = self.client.get(
            f'/api/projects/{self.project["id"]}/parts/nope-p1/continuity')
        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
