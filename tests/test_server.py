import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from opsis import config, server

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

    # -- projects ----------------------------------------------------
    def test_create_from_text_segments_immediately(self):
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

    def test_replan_refuses_when_part_has_artifacts(self):
        created = self.client.post("/api/projects", data={
            "title": "Busy", "text": BOOK, "part_size": 1}).json()
        part = created["parts"][0]
        workspace = (self.cfg.projects_dir / created["id"] / "chapters"
                     / f'{part["chapter"]}_{part["from"]}-{part["to"]}')
        (workspace / "frames").mkdir(parents=True)
        (workspace / "frames" / "shot01_b0.png").write_bytes(b"x")

        blocked = self.client.post(f'/api/projects/{created["id"]}/parts',
                                   data={"part_size": 2})
        self.assertEqual(blocked.status_code, 409)

        forced = self.client.post(f'/api/projects/{created["id"]}/parts',
                                  data={"part_size": 2, "force": "true"})
        self.assertEqual(forced.status_code, 200, forced.text)

    # -- segment -----------------------------------------------------
    def test_resegment_endpoint(self):
        created = self.client.post("/api/projects", data={"title": "Seg", "text": BOOK}).json()
        response = self.client.post(f'/api/projects/{created["id"]}/segment',
                                    data={"heading_regex": "", "part_size": 2})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["chapter_count"], 3)

    # -- delete ------------------------------------------------------
    def test_delete_then_404(self):
        created = self.client.post("/api/projects", data={"title": "Gone", "text": BOOK}).json()
        self.assertEqual(self.client.delete(f'/api/projects/{created["id"]}').status_code, 204)
        self.assertEqual(self.client.get(f'/api/projects/{created["id"]}').status_code, 404)


if __name__ == "__main__":
    unittest.main()
