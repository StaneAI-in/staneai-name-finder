"""Key-by-key failover: key 1 first, then 2, 3, 4, before moving to another provider."""
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError, URLError
from unittest.mock import patch

from backend import integrations as api, policy, providers, studio, workflow

NAMES = [{"name": "Loom Lantern", "category": "Metaphor", "meaning": "Light from the loom."}]


def chat(content, finish="stop"):
    return {"choices": [{"finish_reason": finish, "message": {"content": content}}]}


def http_error(code, url="https://example.invalid"):
    return HTTPError(url, code, "error", {}, io.BytesIO(b"{}"))


class FailoverTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(policy, "USAGE", Path(temp) / "quota.sqlite"))
        self.enterContext(patch.object(policy, "ACCOUNT_SETTINGS", Path(temp) / "accounts.sqlite"))
        self.enterContext(patch.object(providers, "CACHE", Path(temp) / "cache.sqlite"))
        self.enterContext(patch.object(policy, "cooldowns", {}))
        self.enterContext(patch.dict(os.environ, {
            "FREE_ONLY": "true", "ALLOW_PAID_APIS": "false", "HARD_CAPPED_FREE_PROVIDERS": "gemini,serper,tavily,searchapi",
            "GEMINI_API_KEY": "key-one", "GEMINI_KEY_2_API_KEY": "key-two", "GEMINI_MODEL": "",
            "GEMINI_KEY_1_QUOTA_GROUP": "p1", "GEMINI_KEY_2_QUOTA_GROUP": "p2",
            "SERPER_API_KEY": "search-one", "SERPER_KEY_2_API_KEY": "search-two",
        }))

    def by_key(self, first, second):
        """Answer key 1 with `first` and key 2 with `second` (an exception is raised, a value returned)."""
        def send(url, params=None, headers=None, **kwargs):
            headers = headers or {}
            token = headers.get("Authorization", "") + headers.get("X-API-KEY", "")
            outcome = first if token.endswith("-one") else second
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        return patch.object(providers, "get_json", side_effect=send)

    def generate(self):
        trace = {}
        names = api.generate("gemini", "Name things", "brief", 5, trace=trace)
        return names, trace

    def test_server_error_on_key_one_switches_to_key_two(self):
        with self.by_key(http_error(503), chat(json.dumps({"candidates": NAMES}))):
            names, trace = self.generate()
        self.assertEqual(names[0]["name"], "Loom Lantern")
        self.assertEqual(trace["key_slot"], 2)
        self.assertEqual(trace["key_events"][0]["key_slot"], 1)

    def test_timeout_on_key_one_switches_to_key_two(self):
        with self.by_key(URLError(TimeoutError()), chat(json.dumps({"candidates": NAMES}))):
            _, trace = self.generate()
        self.assertEqual(trace["key_slot"], 2)

    def test_unusable_output_on_key_one_switches_to_key_two(self):
        with self.by_key(chat("Sorry, I cannot help."), chat(json.dumps({"candidates": NAMES}))):
            _, trace = self.generate()
        self.assertEqual(trace["key_slot"], 2)

    def test_rate_limit_on_key_one_switches_to_key_two(self):
        with self.by_key(http_error(429), chat(json.dumps({"candidates": NAMES}))):
            _, trace = self.generate()
        self.assertEqual(trace["key_slot"], 2)

    def test_gemini_invalid_key_body_switches_to_key_two(self):
        # Gemini's OpenAI-compatible endpoint wraps the error in a list and gives no reason code.
        body = b'[{"error": {"code": 400, "message": "Please pass a valid API key", "status": "INVALID_ARGUMENT"}}]'
        rejected = HTTPError("https://generativelanguage.googleapis.com", 400, "bad", {}, io.BytesIO(body))
        with self.by_key(rejected, chat(json.dumps({"candidates": NAMES}))):
            _, trace = self.generate()
        self.assertEqual(trace["key_slot"], 2)

    def test_all_keys_failing_reports_a_model_failure(self):
        with self.by_key(http_error(503), http_error(503)), self.assertRaises(api.ModelFailure):
            self.generate()

    def test_fenced_or_wrapped_json_is_accepted(self):
        wrapped = [
            "```json\n" + json.dumps({"candidates": NAMES}) + "\n```",
            "Here are the names:\n" + json.dumps({"candidates": NAMES}) + "\nEnjoy!",
            json.dumps({"names": NAMES}),
            json.dumps(NAMES),
        ]
        for content in wrapped:
            with self.subTest(content=content[:30]), self.by_key(chat(content, finish="STOP"), http_error(500)):
                names, trace = self.generate()
                self.assertEqual(names[0]["name"], "Loom Lantern")
                self.assertEqual(trace["key_slot"], 1)

    def test_timeout_cools_only_that_key(self):
        with patch.object(providers, "build_opener") as client:
            client.return_value.open.side_effect = URLError(TimeoutError())
            with self.assertRaises(OSError):
                providers.get_json("https://generativelanguage.googleapis.com/x", body={},
                                   slot="gemini/key/1", scope="gemini/quota/p1")
        self.assertIn("gemini/key/1", policy.cooldowns)
        self.assertNotIn("gemini", policy.cooldowns)

    def test_search_key_one_limit_switches_to_key_two(self):
        found = {"organic": [{"link": "https://example.org", "title": "Tiffin Co", "snippet": "Lunch"}]}
        with self.by_key(http_error(429), found):
            result = api.search("serper", "tiffin brands")
        self.assertEqual(result["status"], "Results returned")
        self.assertEqual(result["key_slot"], 2)

    def test_tab_research_falls_back_to_another_search_provider(self):
        brief = workflow.prepare({"brief": "Tiffin for office teams"})
        profile = {"industry": "Food", "market": "India", "keywords": ["tiffin"]}
        down = providers.evidence("Provider unavailable", "Serper", "down", "x", "https://example.org", links=[])
        backup = providers.evidence("Results returned", "Tavily", "ok", "x", "https://example.org",
                                    links=[{"url": "https://example.org", "title": "Dabba Express", "summary": ""}])
        with patch.object(api, "search", side_effect=lambda code, *a, **k: down if code == "serper" else backup):
            cues, evidence = studio.context_for("market", brief, profile)
        self.assertEqual(cues, ["Dabba Express"])
        self.assertEqual([e["source"] for e in evidence], ["Serper", "Tavily"])


if __name__ == "__main__":
    unittest.main()
