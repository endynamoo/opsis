import json
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from opsis import config, jobs, server, takes, workspace
from tests.test_workspace import HAS_FFMPEG, _make_workspace

BOOK = (
    "CHAPTER I\n\nInduction is the power which electricity of tension possesses of "
    "causing an opposite electrical state in its vicinity.\n\n"
    "CHAPTER II\n\nThe current of a voltaic battery was passed through a wire.\n\n"
    "CHAPTER III\n\nFaraday repeated the experiment with a galvanometer.\n"
)


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.cfg = config.load(self.tmp / "config.json", data_dir=self.tmp / "data")
        self.cfg.ensure_dirs()
        self.client = TestClient(server.create_app(self.cfg))

    # -- health ------------------------------------------------------
    def test_health_reports_paths_and_ocr(self):
        body = self.client.get("/api/health").json()
        self.assertTrue(body["ok"])
        self.assertIn("paths", body)
        self.assertIn("faraday_root", body["paths"])
        self.assertIn(body["ocr"], ("windows", "none"))

    def test_the_cockpit_is_four_tabs_that_cannot_overflow(self):
        """One job per tab, and the window never scrolls as a page.

        The second assertion is the regression that cost an hour: an author `display`
        rule beats the UA [hidden] rule, so hidden views kept their height and pushed
        the cockpit off the bottom of the window.
        """
        page = self.client.get("/").text
        for tab in ("tab-story", "tab-timeline", "tab-takes", "tab-film"):
            self.assertIn(tab, page)
        css = self.client.get("/web/style.css").text
        self.assertIn("[hidden]{display:none", css.replace(" ", ""))
        self.assertIn("overflow:hidden", css.replace(" ", ""))

    def test_the_app_assets_are_never_cached(self):
        """A local app must not show last night's UI after a restart."""
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("no-store", page.headers.get("cache-control", ""))
        script = self.client.get("/web/app.js")
        self.assertEqual(script.status_code, 200)
        self.assertIn("no-store", script.headers.get("cache-control", ""))

    # -- manual beats -------------------------------------------------
    def _workspace(self, title="Faraday"):
        body = self.client.post("/api/projects", data={
            "title": title, "text": BOOK, "part_size": 2}).json()
        folder = self.tmp / "ws-manual"
        (folder / "frames").mkdir(parents=True, exist_ok=True)
        (folder / "motion").mkdir(exist_ok=True)
        (folder / "audio").mkdir(exist_ok=True)
        (folder / "shots.json").write_text(json.dumps([
            {"i": 1, "paras": [1], "beats": ["Faraday lifts the plate."]}],
            ensure_ascii=False), encoding="utf-8")
        part_id = body["parts"][0]["id"]
        response = self.client.post(f"/api/projects/{body['id']}/workspaces",
                                    data={"part_id": part_id, "path": str(folder)})
        self.assertEqual(response.status_code, 200, response.text)
        return body["id"], part_id, folder

    def test_beats_can_be_written_by_hand(self):
        pid, part_id, folder = self._workspace()
        response = self.client.post(
            f"/api/projects/{pid}/parts/{part_id}/shots/1/beats",
            json=["Faraday turns the copper disc.", "He watches the sparks."])
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["beats"], ["Faraday turns the copper disc.",
                                         "He watches the sparks."])
        shots = json.loads((folder / "shots.json").read_text(encoding="utf-8"))
        self.assertEqual(shots[0]["beats"], body["beats"])

    def test_an_empty_beat_list_is_refused(self):
        pid, part_id, _ = self._workspace()
        response = self.client.post(
            f"/api/projects/{pid}/parts/{part_id}/shots/1/beats", json=[])
        self.assertEqual(response.status_code, 422)

    def test_a_long_beat_is_refused_with_the_limit_in_the_message(self):
        pid, part_id, _ = self._workspace()
        response = self.client.post(
            f"/api/projects/{pid}/parts/{part_id}/shots/1/beats",
            json=["word " * 60])
        self.assertEqual(response.status_code, 422)
        self.assertIn("40 words", response.text)

    def test_beats_for_a_part_with_no_workspace_are_a_404(self):
        body = self.client.post("/api/projects", data={
            "title": "No workspace", "text": BOOK, "part_size": 2}).json()
        response = self.client.post(
            f"/api/projects/{body['id']}/parts/{body['parts'][0]['id']}"
            f"/shots/1/beats", json=["a beat"])
        self.assertEqual(response.status_code, 404)


        response = self.client.post("/api/projects", data={
            "title": "Faraday", "text": BOOK, "part_size": 2})
        self.assertEqual(response.status_code, 201, response.text)
        body = response.json()
        self.assertEqual(body["title"], "Faraday")
        self.assertEqual(body["chapter_count"], 3)
        self.assertTrue(body["has_text"])
        self.assertEqual(len(body["parts"]), 3)

    def test_create_from_upload(self):
        response = self.client.post(
            "/api/projects",
            data={"title": "Uploaded", "part_size": 13},
            files={"file": ("book.txt", BOOK.encode("utf-8"), "text/plain")},
        )
        self.assertEqual(response.status_code, 201, response.text)
        body = response.json()
        self.assertEqual(body["source"]["kind"], "file")
        self.assertEqual(body["chapter_count"], 3)

    def test_upload_of_unsupported_type_is_415(self):
        response = self.client.post(
            "/api/projects",
            data={"title": "Bad"},
            files={"file": ("book.xyz", b"data", "application/octet-stream")},
        )
        self.assertEqual(response.status_code, 415)

    def test_empty_request_is_422(self):
        self.assertEqual(self.client.post("/api/projects", data={"title": "X"}).status_code, 422)

    def test_missing_title_is_422(self):
        self.assertEqual(
            self.client.post("/api/projects", data={"text": BOOK}).status_code, 422)

    def test_duplicate_title_is_409(self):
        self.client.post("/api/projects", data={"title": "Same", "text": BOOK})
        self.assertEqual(
            self.client.post("/api/projects", data={"title": "Same", "text": BOOK}).status_code, 409)

    def test_list_and_get(self):
        created = self.client.post("/api/projects", data={"title": "One", "text": BOOK}).json()
        listed = self.client.get("/api/projects").json()
        self.assertEqual([p["id"] for p in listed], [created["id"]])
        fetched = self.client.get(f'/api/projects/{created["id"]}').json()
        self.assertEqual(fetched["id"], created["id"])

    def test_get_missing_project_is_404(self):
        self.assertEqual(self.client.get("/api/projects/nope").status_code, 404)

    def test_text_endpoint_returns_source(self):
        created = self.client.post("/api/projects", data={"title": "T", "text": BOOK}).json()
        body = self.client.get(f'/api/projects/{created["id"]}/text').json()
        self.assertIn("Induction", body["text"])

    # -- parts -------------------------------------------------------
    def test_replan_parts(self):
        created = self.client.post("/api/projects", data={
            "title": "Parts", "text": BOOK, "part_size": 13}).json()
        response = self.client.post(f'/api/projects/{created["id"]}/parts',
                                    data={"part_size": 1})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(response.json()["parts"]), 3)

    def test_replan_refuses_tiny_part_size(self):
        created = self.client.post("/api/projects", data={"title": "T2", "text": BOOK}).json()
        response = self.client.post(f'/api/projects/{created["id"]}/parts',
                                    data={"part_size": 0})
        self.assertEqual(response.status_code, 422)

    def _attach(self, created, part):
        folder = Path(tempfile.mkdtemp()) / "ws"
        folder.mkdir()
        (folder / "shots.json").write_text("[]", encoding="utf-8")
        reply = self.client.post(f'/api/projects/{created["id"]}/workspaces',
                                 data={"part_id": part["id"], "path": str(folder)})
        self.assertEqual(reply.status_code, 200, reply.text)
        return str(folder.resolve())

    def test_replan_refuses_when_a_part_has_a_workspace(self):
        created = self.client.post("/api/projects", data={
            "title": "Busy", "text": BOOK, "part_size": 1}).json()
        part = created["parts"][0]
        folder = self._attach(created, part)

        blocked = self.client.post(f'/api/projects/{created["id"]}/parts',
                                   data={"part_size": 2})
        self.assertEqual(blocked.status_code, 409)
        self.assertIn(part["id"], blocked.json()["detail"])

        forced = self.client.post(f'/api/projects/{created["id"]}/parts',
                                  data={"part_size": 2, "force": "true"})
        self.assertEqual(forced.status_code, 200, forced.text)
        same = next(p for p in forced.json()["parts"]
                    if (p["chapter"], p["from"], p["to"])
                    == (part["chapter"], part["from"], part["to"]))
        self.assertEqual(forced.json()["workspaces"], {same["id"]: folder})

    def test_resegment_refuses_when_a_part_has_a_workspace(self):
        created = self.client.post("/api/projects", data={"title": "Busy2", "text": BOOK}).json()
        self._attach(created, created["parts"][0])
        blocked = self.client.post(f'/api/projects/{created["id"]}/segment',
                                   data={"heading_regex": ""})
        self.assertEqual(blocked.status_code, 409)
        forced = self.client.post(f'/api/projects/{created["id"]}/segment',
                                  data={"heading_regex": "", "force": "true"})
        self.assertEqual(forced.status_code, 200, forced.text)

    # -- segment -----------------------------------------------------
    def test_resegment_endpoint(self):
        created = self.client.post("/api/projects", data={"title": "Seg", "text": BOOK}).json()
        response = self.client.post(f'/api/projects/{created["id"]}/segment',
                                    data={"heading_regex": "", "part_size": 2})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["chapter_count"], 3)

    def test_a_gutenberg_book_starts_at_the_book_not_the_licence(self):
        from tests.test_ingest import GUTENBERG
        created = self.client.post("/api/projects", data={
            "title": "Faraday", "text": GUTENBERG}).json()
        text = self.client.get(f'/api/projects/{created["id"]}/text').json()["text"]
        self.assertTrue(text.startswith("Produced by a volunteer."))
        self.assertNotIn("anyone anywhere", text)

    # -- delete ------------------------------------------------------
    def test_delete_then_404(self):
        created = self.client.post("/api/projects", data={"title": "Gone", "text": BOOK}).json()
        self.assertEqual(self.client.delete(f'/api/projects/{created["id"]}').status_code, 204)
        self.assertEqual(self.client.get(f'/api/projects/{created["id"]}').status_code, 404)


@unittest.skipUnless(HAS_FFMPEG, "needs ffmpeg and ffprobe")
class WorkspaceEndpointTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.cfg = config.load(self.tmp / "config.json", data_dir=self.tmp / "data")
        self.cfg.ensure_dirs()
        self.client = TestClient(server.create_app(self.cfg))
        self.project = self.client.post("/api/projects", data={
            "title": "Timeline", "text": BOOK, "part_size": 1}).json()
        self.part_id = self.project["parts"][0]["id"]
        self.folder = _make_workspace(self.tmp / "ws" / "ch01_1-13")

    def attach(self, path=None, part_id=None):
        return self.client.post(
            f'/api/projects/{self.project["id"]}/workspaces',
            data={"part_id": part_id or self.part_id,
                  "path": str(path if path is not None else self.folder)})

    def test_attach_records_the_workspace(self):
        response = self.attach()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["workspaces"][self.part_id],
                         str(self.folder.resolve()))

    def test_attach_rejects_a_folder_without_shots(self):
        empty = Path(tempfile.mkdtemp())
        self.assertEqual(self.attach(path=empty).status_code, 422)

    def test_attach_rejects_unknown_part(self):
        self.assertEqual(self.attach(part_id="nope-p1").status_code, 422)

    def test_timeline_before_attach_is_404(self):
        self.assertEqual(
            self.client.get(f'/api/projects/{self.project["id"]}/parts/{self.part_id}/timeline')
            .status_code, 404)

    def test_timeline_after_attach(self):
        self.attach()
        response = self.client.get(
            f'/api/projects/{self.project["id"]}/parts/{self.part_id}/timeline')
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["beat_count"], 2)
        self.assertEqual(body["part"]["id"], self.part_id)
        self.assertEqual(body["shots"][0]["beats"][0]["clip"], "m01_0.mp4")

    def test_media_serves_a_clip(self):
        self.attach()
        response = self.client.get(
            f'/api/media?pid={self.project["id"]}&part_id={self.part_id}&rel=motion/m01_0.mp4')
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.content), 100)

    def test_media_refuses_traversal(self):
        self.attach()
        response = self.client.get(
            f'/api/media?pid={self.project["id"]}&part_id={self.part_id}&rel=../../config.json')
        self.assertEqual(response.status_code, 404)

    def test_media_refuses_an_absolute_path(self):
        self.attach()
        response = self.client.get(
            f'/api/media?pid={self.project["id"]}&part_id={self.part_id}'
            f'&rel=C:/Windows/win.ini')
        self.assertEqual(response.status_code, 404)

    def test_take_sheet_shows_the_bare_clip_as_one_take(self):
        self.attach()
        timeline = self.client.get(
            f'/api/projects/{self.project["id"]}/parts/{self.part_id}/timeline').json()
        beat = timeline["shots"][0]["beats"][0]
        self.assertEqual(beat["current_take"], 0)
        self.assertEqual(beat["takes"][0]["file"], "m01_0.mp4")
        self.assertTrue(beat["takes"][0]["implicit"])

    def test_setting_a_take_without_recorded_takes_is_422(self):
        self.attach()
        response = self.client.post(
            f'/api/projects/{self.project["id"]}/parts/{self.part_id}/takes/current',
            data={"shot": 1, "beat": 0, "index": 0})
        self.assertEqual(response.status_code, 422)

    def test_setting_a_take_moves_the_pointer(self):
        self.attach()
        takes.add(self.folder, 1, 0, "m01_0.mp4", secs=5.0)
        takes.add(self.folder, 1, 0, "m01_1.mp4", secs=2.0)
        response = self.client.post(
            f'/api/projects/{self.project["id"]}/parts/{self.part_id}/takes/current',
            data={"shot": 1, "beat": 0, "index": 1})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["current"], 1)
        self.assertEqual(takes.load(self.folder)["01_0"]["current"], 1)

    def test_setting_a_take_out_of_range_is_422(self):
        self.attach()
        takes.add(self.folder, 1, 0, "m01_0.mp4")
        response = self.client.post(
            f'/api/projects/{self.project["id"]}/parts/{self.part_id}/takes/current',
            data={"shot": 1, "beat": 0, "index": 7})
        self.assertEqual(response.status_code, 422)

    def test_setting_a_take_without_a_workspace_is_404(self):
        response = self.client.post(
            f'/api/projects/{self.project["id"]}/parts/{self.part_id}/takes/current',
            data={"shot": 1, "beat": 0, "index": 0})
        self.assertEqual(response.status_code, 404)

    # -- jobs --------------------------------------------------------
    def test_worker_status_when_nothing_is_running(self):
        body = self.client.get("/api/worker").json()
        self.assertFalse(body["alive"])
        self.assertFalse(body["stop_requested"])

    def test_job_can_be_queued_for_a_region(self):
        response = self.client.post(
            f'/api/projects/{self.project["id"]}/parts/{self.part_id}/jobs',
            data={"kind": "motion", "targets": "01_0, 01_1",
                  "params": json.dumps({"tier": "fast", "frames": 97})})
        self.assertEqual(response.status_code, 201, response.text)
        job = response.json()
        self.assertEqual(job["kind"], "motion")
        self.assertEqual(job["targets"], ["01_0", "01_1"])
        self.assertEqual(job["params"]["frames"], 97)
        self.assertEqual(job["state"], "queued")
        self.assertEqual(job["part"], self.part_id)

    def test_job_kind_is_validated(self):
        response = self.client.post(
            f'/api/projects/{self.project["id"]}/parts/{self.part_id}/jobs',
            data={"kind": "motion-blur", "targets": "01_0"})
        self.assertEqual(response.status_code, 422)

    def test_job_needs_a_real_part(self):
        response = self.client.post(
            f'/api/projects/{self.project["id"]}/parts/nope-p1/jobs',
            data={"kind": "motion", "targets": "01_0"})
        self.assertEqual(response.status_code, 422)

    def test_job_listing_and_cancel(self):
        created = self.client.post(
            f'/api/projects/{self.project["id"]}/parts/{self.part_id}/jobs',
            data={"kind": "motion", "targets": "01_0"}).json()
        listed = self.client.get(f'/api/projects/{self.project["id"]}/jobs').json()
        self.assertEqual([j["id"] for j in listed], [created["id"]])
        cancelled = self.client.post(
            f'/api/projects/{self.project["id"]}/jobs/{created["id"]}/cancel').json()
        self.assertEqual(cancelled["state"], "cancelled")

    def test_cancel_of_unknown_job_is_404(self):
        response = self.client.post(
            f'/api/projects/{self.project["id"]}/jobs/nope/cancel')
        self.assertEqual(response.status_code, 404)

    def test_stop_request_reaches_the_worker(self):
        self.assertEqual(self.client.post("/api/worker/stop").status_code, 200)
        self.assertTrue(self.client.get("/api/worker").json()["stop_requested"])

    def test_look_can_be_edited(self):
        created = self.client.post("/api/projects", data={"title": "Look", "text": BOOK}).json()
        response = self.client.patch(f'/api/projects/{created["id"]}/look', data={
            "subject": "Faraday",
            "style": "1940s cel animation",
            "identity": "a man in a black tailcoat",
        })
        self.assertEqual(response.status_code, 200, response.text)
        look = response.json()["look"]
        self.assertEqual(look["subject"], "Faraday")
        self.assertEqual(look["identity"], "a man in a black tailcoat")
        fetched = self.client.get(f'/api/projects/{created["id"]}').json()["look"]
        self.assertEqual(fetched["style"], "1940s cel animation")

    def test_a_director_job_can_be_queued(self):
        created = self.client.post("/api/projects", data={"title": "Dir", "text": BOOK}).json()
        response = self.client.post(
            f'/api/projects/{created["id"]}/parts/{created["parts"][0]["id"]}/jobs',
            data={"kind": "director", "targets": "1,2"})
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["kind"], "director")


def _plain_workspace(folder: Path) -> Path:
    """A workspace with no media tools needed: shots, a take record and one clip."""
    (folder / "motion").mkdir(parents=True)
    (folder / "shots.json").write_text(json.dumps([{"i": 1, "beats": ["a", "b"]}]),
                                       encoding="utf-8")
    (folder / "takes.json").write_text("{}", encoding="utf-8")
    (folder / "motion" / "m01_0.mp4").write_bytes(b"clip bytes")
    return folder


def _snapshot(folder: Path) -> dict:
    return {str(p.relative_to(folder)): p.read_bytes()
            for p in sorted(folder.rglob("*")) if p.is_file()}


class CopyInTest(unittest.TestCase):
    """A workspace copied into the project: the part points at the copy, the original
    folder is read and never changed."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.cfg = config.load(self.tmp / "config.json", data_dir=self.tmp / "data")
        self.cfg.ensure_dirs()
        self.client = TestClient(server.create_app(self.cfg))
        self.project = self.client.post("/api/projects", data={
            "title": "Copy", "text": BOOK, "part_size": 1}).json()
        self.pid = self.project["id"]
        self.part_id = self.project["parts"][0]["id"]
        self.project_dir = self.cfg.projects_dir / self.pid
        self.original = _plain_workspace(self.tmp / "elsewhere" / "ch01_1-13")
        self.before = _snapshot(self.original)

    def attach(self, copy):
        return self.client.post(f"/api/projects/{self.pid}/workspaces", data={
            "part_id": self.part_id, "path": str(self.original),
            "copy_in": "true" if copy else "false"})

    def test_attach_with_copy_points_the_part_inside_the_project(self):
        response = self.attach(copy=True)
        self.assertEqual(response.status_code, 200, response.text)
        stored = response.json()["workspaces"][self.part_id]
        self.assertEqual(stored, f"parts/{workspace.folder_name(self.part_id)}")
        copy = self.project_dir / stored
        self.assertEqual(_snapshot(copy), self.before)
        self.assertEqual(_snapshot(self.original), self.before)

        served = self.client.get(f"/api/media?pid={self.pid}&part_id={self.part_id}"
                                 f"&rel=motion/m01_0.mp4")
        self.assertEqual(served.status_code, 200)
        # The part now reads the copy: a change to the original no longer shows.
        (self.original / "motion" / "m01_0.mp4").write_bytes(b"changed later")
        served = self.client.get(f"/api/media?pid={self.pid}&part_id={self.part_id}"
                                 f"&rel=motion/m01_0.mp4")
        self.assertEqual(served.content, b"clip bytes")

    def test_an_attached_workspace_can_be_copied_in_later(self):
        self.assertEqual(self.attach(copy=False).status_code, 200)
        response = self.client.post(f"/api/projects/{self.pid}/parts/{self.part_id}/import")
        self.assertEqual(response.status_code, 200, response.text)
        stored = response.json()["workspaces"][self.part_id]
        self.assertFalse(Path(stored).is_absolute())
        self.assertTrue((self.project_dir / stored / "shots.json").exists())
        self.assertEqual(_snapshot(self.original), self.before)

        again = self.client.post(f"/api/projects/{self.pid}/parts/{self.part_id}/import")
        self.assertEqual(again.status_code, 422)
        self.assertIn("already inside this project", again.json()["detail"])

    def test_a_missing_original_says_so(self):
        self.assertEqual(self.attach(copy=False).status_code, 200)
        self.original.rename(self.tmp / "moved")
        response = self.client.post(f"/api/projects/{self.pid}/parts/{self.part_id}/import")
        self.assertEqual(response.status_code, 422)
        self.assertIn("attach it again", response.json()["detail"])

    def test_refused_while_a_job_for_the_part_is_active(self):
        jobs.create(self.project_dir, "motion", ["01_0"], part_id=self.part_id)
        response = self.attach(copy=True)
        self.assertEqual(response.status_code, 409)
        self.assertFalse((self.project_dir / workspace.PARTS_DIR).exists())
        self.assertNotIn(self.part_id, self.client.get(
            f"/api/projects/{self.pid}").json().get("workspaces", {}))


class ImportIntoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.project_dir = self.tmp / "project"
        self.project_dir.mkdir()
        self.original = _plain_workspace(self.tmp / "ws")

    def test_a_failed_copy_leaves_nothing_behind(self):
        from unittest import mock

        def half_copy(src, dst):
            Path(dst).mkdir(parents=True)
            (Path(dst) / "shots.json").write_text("[]", encoding="utf-8")
            raise OSError("disk full")

        with mock.patch.object(workspace.shutil, "copytree", side_effect=half_copy):
            with self.assertRaises(OSError):
                workspace.import_into(self.project_dir, "ch01-p1", self.original)
        self.assertEqual(list((self.project_dir / "parts").iterdir()), [])

    def test_a_relative_path_resolves_against_the_project_wherever_it_is(self):
        stored = workspace.import_into(self.project_dir, "ch01-p1", self.original)
        moved = self.tmp / "backup" / "project"
        moved.parent.mkdir()
        self.project_dir.rename(moved)
        self.assertTrue((workspace.resolve(moved, stored) / "shots.json").exists())
        self.assertEqual(workspace.resolve(moved, str(self.original)), self.original)

    def test_a_part_id_cannot_name_a_folder_outside_parts(self):
        self.assertEqual(workspace.folder_name("../../x"), "x")
        self.assertEqual(workspace.folder_name(".."), "part")
        stored = workspace.import_into(self.project_dir, "..\\..\\evil", self.original)
        self.assertTrue((self.project_dir / stored).resolve().is_relative_to(
            (self.project_dir / "parts").resolve()))


if __name__ == "__main__":
    unittest.main()