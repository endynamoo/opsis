"""The loopback server refuses other sites, rebound DNS names and escaping ids."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import httpx
from fastapi.testclient import TestClient

from opsis import config, guard, ingest, server, store


class GuardRulesTest(unittest.TestCase):
    def test_same_origin_posts_pass(self):
        headers = {"host": "127.0.0.1:8765", "origin": "http://127.0.0.1:8765",
                   "sec-fetch-site": "same-origin"}
        self.assertIsNone(guard.refusal("POST", headers, "127.0.0.1"))

    def test_clients_without_browser_headers_pass(self):
        self.assertIsNone(guard.refusal("POST", {"host": "127.0.0.1:8765"}, "127.0.0.1"))

    def test_cross_site_post_is_refused(self):
        for headers in ({"host": "127.0.0.1:8765", "origin": "https://evil.example"},
                        {"host": "127.0.0.1:8765", "sec-fetch-site": "cross-site"},
                        {"host": "127.0.0.1:8765", "origin": "null"},
                        {"host": "127.0.0.1:8765", "origin": "http://127.0.0.1:9999"}):
            with self.subTest(headers=headers):
                self.assertIsNotNone(guard.refusal("POST", headers, "127.0.0.1"))

    def test_cross_site_reads_are_not_writes(self):
        headers = {"host": "127.0.0.1:8765", "sec-fetch-site": "cross-site"}
        self.assertIsNone(guard.refusal("GET", headers, "127.0.0.1"))

    def test_rebound_dns_name_is_refused_even_for_reads(self):
        headers = {"host": "rebind.evil.example:8765"}
        self.assertIsNotNone(guard.refusal("GET", headers, "127.0.0.1"))

    def test_loopback_names_pass(self):
        for host in ("localhost:8765", "127.0.0.1", "[::1]:8765", "127.0.0.2:1"):
            with self.subTest(host=host):
                self.assertIsNone(guard.refusal("GET", {"host": host}, "127.0.0.1"))

    def test_garbage_host_is_refused(self):
        self.assertIsNotNone(guard.refusal("GET", {"host": "[::1"}, "127.0.0.1"))


class GuardRouteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.cfg = config.load(self.tmp / "config.json", data_dir=self.tmp / "data")
        self.cfg.ensure_dirs()
        self.client = TestClient(server.create_app(self.cfg))
        self.client.post("/api/projects", data={"title": "Kept", "text": "Hello there.\n"})

    def test_a_page_on_another_site_cannot_delete_a_project(self):
        reply = self.client.delete("/api/projects/kept",
                                   headers={"origin": "https://evil.example"})
        self.assertEqual(reply.status_code, 403)
        self.assertTrue((self.cfg.projects_dir / "kept" / "project.json").exists())

    def test_a_page_on_another_site_cannot_create_a_job(self):
        reply = self.client.post("/api/worker/stop",
                                 headers={"sec-fetch-site": "cross-site"})
        self.assertEqual(reply.status_code, 403)

    def test_the_app_itself_still_works(self):
        reply = self.client.get("/api/projects/kept")
        self.assertEqual(reply.status_code, 200)

    def test_deleting_a_missing_project_is_404_not_500(self):
        self.assertEqual(self.client.delete("/api/projects/nope").status_code, 404)

    def test_backslash_ids_cannot_leave_the_projects_folder(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "project.json").write_text('{"title": "outside"}', encoding="utf-8")
        rel = "..%5C..%5Coutside"
        self.assertEqual(self.client.get(f"/api/projects/{rel}").status_code, 404)
        self.assertEqual(self.client.delete(f"/api/projects/{rel}").status_code, 404)
        self.assertTrue((outside / "project.json").exists())


class ProjectIdTest(unittest.TestCase):
    def test_ids_that_escape_are_refused(self):
        root = Path(tempfile.mkdtemp())
        for pid in ("..", ".", "", "a/b", "a\\b", "..\\x", "C:x", "x\0"):
            with self.subTest(pid=pid):
                with self.assertRaises(ValueError):
                    store.project_dir(root, pid)

    def test_ordinary_ids_pass(self):
        root = Path(tempfile.mkdtemp())
        for pid in ("my-book", "Old_Folder", "a.b"):
            self.assertEqual(store.project_dir(root, pid), root / pid)


def _resolver(table):
    def fake(host, *_args, **_kwargs):
        return [(None, None, None, "", (table.get(host, host), 0))]
    return fake


class UrlRedirectTest(unittest.TestCase):
    """A public page must not be able to bounce the fetch onto this machine."""

    def _fetch(self, handler, url="http://public.example/book"):
        seen, connected = [], []
        self.connected = connected

        def recording(request):
            # What the request means (Host + path) and where it really went (url.host).
            seen.append(f"http://{request.headers['host']}{request.url.raw_path.decode()}")
            connected.append(request.url.host)
            return handler(request)

        real_client = httpx.Client

        def client(**kwargs):
            return real_client(transport=httpx.MockTransport(recording), **kwargs)

        table = {"public.example": "93.184.216.34", "inside.example": "127.0.0.1"}
        with mock.patch.object(ingest.socket, "getaddrinfo", _resolver(table)), \
                mock.patch.object(httpx, "Client", client):
            try:
                return ingest.extract_url(url), seen
            except ingest.ExtractError as exc:
                return exc, seen

    def test_redirect_to_loopback_is_never_requested(self):
        def handler(request):
            if request.headers["host"] == "public.example":
                return httpx.Response(302, headers={"location": "http://127.0.0.1:8188/x"})
            return httpx.Response(200, text="secret")

        result, seen = self._fetch(handler)
        self.assertIsInstance(result, ingest.ExtractError)
        self.assertEqual(seen, ["http://public.example/book"])

    def test_redirect_to_a_name_that_resolves_inside_is_never_requested(self):
        def handler(request):
            if request.headers["host"] == "public.example":
                return httpx.Response(301, headers={"location": "http://inside.example/"})
            return httpx.Response(200, text="secret")

        result, seen = self._fetch(handler)
        self.assertIsInstance(result, ingest.ExtractError)
        self.assertEqual(len(seen), 1)

    def test_public_redirects_are_followed(self):
        def handler(request):
            if request.url.path == "/book":
                return httpx.Response(302, headers={"location": "/real"})
            return httpx.Response(200, text="Call me Ishmael.",
                                  headers={"content-type": "text/plain"})

        result, seen = self._fetch(handler)
        self.assertEqual(result, "Call me Ishmael.")
        self.assertEqual(seen[-1], "http://public.example/real")

    def test_redirect_loops_stop(self):
        def handler(request):
            return httpx.Response(302, headers={"location": "/again"})

        result, seen = self._fetch(handler)
        self.assertIsInstance(result, ingest.ExtractError)
        self.assertLessEqual(len(seen), ingest.MAX_REDIRECTS + 1)

    def test_the_request_goes_to_the_address_that_was_checked(self):
        """DNS rebinding: the name must not be resolved again at connect time."""
        def handler(request):
            return httpx.Response(200, text="Call me Ishmael.",
                                  headers={"content-type": "text/plain"})

        result, seen = self._fetch(handler)
        self.assertEqual(result, "Call me Ishmael.")
        self.assertEqual(self.connected, ["93.184.216.34"])
        self.assertEqual(seen, ["http://public.example/book"])

    def test_https_keeps_the_real_name_for_tls(self):
        client = httpx.Client()
        request = ingest._pinned_request(client, "https://public.example:8443/x?y=1",
                                         "93.184.216.34")
        client.close()
        self.assertEqual(request.url.host, "93.184.216.34")
        self.assertEqual(request.url.port, 8443)
        self.assertEqual(request.headers["host"], "public.example:8443")
        self.assertEqual(request.extensions["sni_hostname"], "public.example")

    def test_oversized_bodies_are_refused_while_streaming(self):
        def handler(request):
            return httpx.Response(200, content=b"x" * 64,
                                  headers={"content-type": "text/plain"})

        with mock.patch.object(ingest, "MAX_DOWNLOAD", 32):
            result, _seen = self._fetch(handler)
        self.assertIsInstance(result, ingest.ExtractError)
        self.assertIn("too large", str(result))


class EpubBombTest(unittest.TestCase):
    def _epub(self, body: bytes) -> Path:
        import zipfile
        path = Path(tempfile.mkdtemp()) / "bomb.epub"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("META-INF/container.xml",
                             '<container><rootfiles><rootfile full-path="c.opf"/></rootfiles></container>')
            archive.writestr("c.opf", '<package><manifest><item id="a" href="a.html"/></manifest>'
                                      '<spine><itemref idref="a"/></spine></package>')
            archive.writestr("a.html", body)
        return path

    def test_a_member_that_inflates_past_the_cap_is_refused(self):
        path = self._epub(b"<p>" + b"a" * 4096 + b"</p>")
        with mock.patch.object(ingest, "EPUB_MEMBER_MAX", 1024):
            with self.assertRaises(ingest.ExtractError):
                ingest.extract(path)

    def test_the_total_is_capped_too(self):
        path = self._epub(b"<p>" + b"a" * 600 + b"</p>")
        with mock.patch.object(ingest, "EPUB_TOTAL_MAX", 400):
            with self.assertRaises(ingest.ExtractError):
                ingest.extract(path)

    def test_an_ordinary_epub_still_reads(self):
        path = self._epub(b"<p>Call me Ishmael.</p>")
        self.assertIn("Call me Ishmael.", ingest.extract(path))


class InputLimitsTest(GuardRouteTest):
    def test_job_ids_cannot_name_files_outside_the_jobs_folder(self):
        elsewhere = self.tmp / "loot.json"
        elsewhere.write_text('{"id": "x", "state": "done", "secret": 1}', encoding="utf-8")
        for job_id in ("..%5C..%5C..%5Cloot", "C%3A%5Cloot", "deadbeefx"):
            with self.subTest(job_id=job_id):
                reply = self.client.post(f"/api/projects/kept/jobs/{job_id}/cancel")
                self.assertEqual(reply.status_code, 404)

    def test_a_broken_heading_pattern_is_422_not_500(self):
        reply = self.client.post("/api/projects/kept/segment", data={"heading_regex": "(unclosed"})
        self.assertEqual(reply.status_code, 422)

    def test_an_overlong_heading_pattern_is_refused(self):
        reply = self.client.post("/api/projects/kept/segment", data={"heading_regex": "a" * 500})
        self.assertEqual(reply.status_code, 422)

    def test_an_oversized_upload_is_413(self):
        with mock.patch.object(server, "MAX_UPLOAD", 16):
            reply = self.client.post("/api/projects", data={"title": "Big"},
                                     files={"file": ("big.txt", b"x" * 64, "text/plain")})
        self.assertEqual(reply.status_code, 413)
        self.assertFalse((self.cfg.projects_dir / "big").exists())


class EscapingTest(unittest.TestCase):
    def test_part_and_chapter_fields_are_escaped_in_the_ui(self):
        source = (Path(__file__).resolve().parents[1] / "web" / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("Could not list projects: ${err.message}", source)
        for raw in ("${part.id}", "${part.label}", "${chapter.id}"):
            self.assertNotIn(raw, source)
        self.assertIn(""" "'": "&#39;" """.strip(), source)


if __name__ == "__main__":
    unittest.main()
