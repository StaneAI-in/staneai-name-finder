"""Regression tests for issues found in the code review."""
import http.client
import io
import json
import os
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from unittest.mock import patch

import app
from backend import integrations as api, policy, providers, studio, workflow

NAMES = [{"name": "Loom Lantern", "category": "Metaphor", "meaning": "Light from the loom."}]
GOOD = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps({"candidates": NAMES})}}]}


class ReviewFixTests(unittest.TestCase):
    def setUp(self):
        temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(policy, "USAGE", temp / "quota.sqlite"))
        self.enterContext(patch.object(providers, "CACHE", temp / "cache.sqlite"))
        self.enterContext(patch.object(studio, "DB", temp / "picks.sqlite"))
        self.enterContext(patch.object(policy, "cooldowns", {}))
        self.enterContext(patch.dict(os.environ, {
            "FREE_ONLY": "true", "HARD_CAPPED_FREE_PROVIDERS": "groq,serper", "GROQ_MODEL": "",
            "GROQ_API_KEY": "key-one", "GROQ_KEY_2_API_KEY": "key-two",
            "GROQ_KEY_1_QUOTA_GROUP": "a", "GROQ_KEY_2_QUOTA_GROUP": "b",
            "SERPER_API_KEY": "search-one", "SERPER_KEY_2_API_KEY": "search-two"}))

    def by_key(self, first, second):
        def send(url, params=None, headers=None, **kwargs):
            token = (headers or {}).get("Authorization", "") + (headers or {}).get("X-API-KEY", "")
            outcome = first if token.endswith("-one") else second
            if isinstance(outcome, Exception): raise outcome
            return outcome
        return patch.object(providers, "get_json", side_effect=send)

    def test_data_folder_can_move_to_a_persistent_disk(self):
        from backend import config
        with patch.dict(os.environ, {"STANEAI_DATA_DIR": "/data"}):
            self.assertEqual(config.data_dir(), Path("/data"))
        with patch.dict(os.environ, {"STANEAI_DATA_DIR": ""}):
            self.assertEqual(config.data_dir(), config.ROOT / ".local")
        for path in (policy.USAGE, providers.CACHE, studio.DB):
            self.assertTrue(path.name.endswith(".sqlite"))

    def test_second_server_cannot_share_a_port(self):
        first = app.Server(("127.0.0.1", 0), app.Handler)
        self.addCleanup(first.server_close)
        with self.assertRaises(OSError):
            app.Server(("127.0.0.1", first.server_port), app.Handler).server_close()

    def test_account_specific_http_error_on_key_one_tries_key_two(self):
        policy.cooldowns.clear()
        error = HTTPError("https://api.groq.com", 403, "no", {}, io.BytesIO(b"{}"))
        trace = {}
        with self.by_key(error, GOOD):
            api.generate("groq", "names", "brief", 3, trace=trace)
        self.assertEqual(trace["key_slot"], 2)

    def test_request_errors_no_key_can_fix_stop_without_spending_other_keys(self):
        # 400, 404 and 413 describe the request itself; retrying with key 2 only burns its daily quota.
        for code in (400, 404, 413):
            with self.subTest(code=code):
                policy.cooldowns.clear()
                error = HTTPError("https://api.groq.com", code, "no", {}, io.BytesIO(b"{}"))
                with self.by_key(error, GOOD) as sent, self.assertRaises(api.ModelFailure):
                    api.generate("groq", "names", "brief", 3, trace={})
                self.assertEqual(sent.call_count, 1)

    def test_local_database_and_broken_connection_errors_try_the_next_key(self):
        for error in (sqlite3.OperationalError("database is locked"), http.client.IncompleteRead(b"")):
            with self.subTest(error=type(error).__name__):
                trace = {}
                with self.by_key(error, GOOD):
                    api.generate("groq", "names", "brief", 3, trace=trace)
                self.assertEqual(trace["key_slot"], 2)

    def test_search_survives_a_broken_connection_on_key_one(self):
        found = {"organic": [{"link": "https://example.org", "title": "Result", "snippet": ""}]}
        with self.by_key(http.client.IncompleteRead(b""), found):
            self.assertEqual(api.search("serper", "query")["key_slot"], 2)

    def test_router_moves_on_after_a_database_error(self):
        def send(code):
            if code == "first": raise sqlite3.OperationalError("disk I/O error")
            return {"ok": True}
        self.assertEqual(workflow.Router(threading.Event()).run(["first", "second"], send, bool)[0], "second")

    def test_selection_list_errors_return_json(self):
        with patch.object(studio, "selections", side_effect=sqlite3.OperationalError("locked")):
            status, _, body = app.get_response(urlsplit("/api/studio/selections"))
        self.assertEqual(status, 503)
        self.assertIn("error", json.loads(body))

    def test_clearing_history_keeps_running_jobs_counted(self):
        running = {f"job{i}": dict(state="running", stages=[], start=0, stop=threading.Event()) for i in range(2)}
        done = dict(state="complete", stages=[], start=0, stop=threading.Event())
        with patch.dict(app.jobs, {**running, "old": done}, clear=True):
            body = b"{}"
            status, _, _ = app.post_response("/api/history/clear", "application/json", str(len(body)), io.BytesIO(body))
            self.assertEqual(status, 200)
            self.assertEqual(set(app.jobs), set(running))
            self.assertTrue(all(job["stop"].is_set() for job in running.values()))



class SecondReviewFixTests(unittest.TestCase):
    """Regressions from the review of the hosted-deployment change."""
    setUp = ReviewFixTests.setUp
    by_key = ReviewFixTests.by_key
    PROFILE = {"keywords": ["coffee"], "industry": "cafe", "market": "India"}

    def test_searxng_outage_falls_back_to_the_next_search_service(self):
        found = providers.evidence("Results returned", "Mwmbl", "1 result", "First page.", "https://mwmbl.org",
                                   links=[{"url": "https://example.org", "title": "Bean Co", "summary": ""}])
        offline = dict.fromkeys(("serper", "tavily", "searchapi", "reader"), False)
        with patch.object(api, "configured", return_value=offline), \
                patch.object(workflow, "search_order", return_value=["searxng", "mwmbl"]), \
                patch.object(workflow, "searx_search", side_effect=OSError("connection refused")), \
                patch.object(studio, "p_search", return_value=found):
            cues, evidence = studio.context_for("discovery", {}, self.PROFILE)
        self.assertEqual(cues, ["Bean Co"])
        self.assertEqual([e["status"] for e in evidence], ["Provider unavailable", "Results returned"])

    def test_server_reuses_time_wait_ports_where_exclusive_binding_is_missing(self):
        import socket, types
        without = types.SimpleNamespace(**{k: getattr(socket, k) for k in dir(socket) if k != "SO_EXCLUSIVEADDRUSE"})
        with patch.object(app, "socket", without):
            server = app.Server(("127.0.0.1", 0), app.Handler)
        self.addCleanup(server.server_close)
        self.assertNotEqual(server.socket.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR), 0)

    def test_truncated_model_answer_tries_the_next_key(self):
        content = "```json\n" + json.dumps({"candidates": NAMES}) + "\n```"
        cut = {"choices": [{"finish_reason": "length", "message": {"content": content}}]}
        trace = {}
        with self.by_key(cut, GOOD):
            api.generate("groq", "names", "brief", 3, trace=trace)
        self.assertEqual(trace["key_slot"], 2)

    def test_public_origin_with_default_https_port_matches_browser_host(self):
        import base64, hosted
        password = "first-fixture-password-for-tests"
        with patch.dict(os.environ, {"STANEAI_PUBLIC_ORIGIN": "https://Names.Example.test:443",
                                     "STANEAI_FOUNDER_PASSWORD": password,
                                     "STANEAI_COFOUNDER_PASSWORD": "second-fixture-password-for-tests"}):
            application = hosted.create_app()
        token = base64.b64encode(f"founder:{password}".encode()).decode()
        captured = []
        application({"wsgi.url_scheme": "https", "HTTP_HOST": "names.example.test", "PATH_INFO": "/",
                     "REQUEST_METHOD": "GET", "HTTP_ORIGIN": "https://names.example.test",
                     "HTTP_AUTHORIZATION": "Basic " + token}, lambda status, headers: captured.append(status))
        self.assertTrue(captured[0].startswith("200"), captured)

    def test_nested_data_folder_is_created_on_first_use(self):
        from backend import config
        root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "disk" / "staneai"
        with patch.dict(os.environ, {"STANEAI_DATA_DIR": "relative-data"}):
            self.assertTrue(config.data_dir().is_absolute())
        with patch.object(studio, "DB", root / "a" / "picks.sqlite"), \
                patch.object(policy, "USAGE", root / "b" / "quota.sqlite"), \
                patch.object(policy, "ACCOUNT_SETTINGS", root / "c" / "accounts.sqlite"), \
                patch.object(providers, "CACHE", root / "d" / "cache.sqlite"):
            studio.selection_db().close()
            policy.reserve("groq")
            policy.set_confirmation(next(iter(policy.STUDIO_ACCOUNTS)), True)
            with providers.database(): pass


if __name__ == "__main__":
    unittest.main()
