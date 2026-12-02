import base64
import json
import os
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

import hosted
from backend import studio


class HostedWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.origin = "https://names.example.test"
        self.passwords = {"founder": "first-fixture-password-for-tests", "cofounder": "second-fixture-password-for-tests"}
        settings = {f"STANEAI_{user.upper()}_PASSWORD": value for user, value in self.passwords.items()}
        self.enterContext(patch.dict(os.environ, {**settings, "STANEAI_PUBLIC_ORIGIN": self.origin, "FREE_ONLY": "true"}))
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(studio, "DB", Path(temp)/"picks.sqlite"))
        self.app = hosted.create_app()

    def call(self, path, user=None, password=None, data=None, **overrides):
        body = json.dumps(data).encode() if data is not None else b""
        env = {"wsgi.url_scheme": "https", "HTTP_HOST": "names.example.test", "PATH_INFO": path,
               "REQUEST_METHOD": "POST" if data is not None else "GET", "CONTENT_TYPE": "application/json",
               "CONTENT_LENGTH": str(len(body)), "wsgi.input": BytesIO(body)}
        if user:
            token = base64.b64encode(f"{user}:{password or self.passwords[user]}".encode()).decode()
            env["HTTP_AUTHORIZATION"] = "Basic " + token
        captured = []
        result = self.app({**env, **overrides}, lambda status, headers: captured.extend([int(status[:3]), dict(headers)]))
        return *captured, b"".join(result)

    def test_both_accounts_share_the_workspace(self):
        for user in self.passwords:
            self.assertEqual(self.call("/", user)[0], 200)
        board = {"shared-board": {"seen": {"beanlane": {"name": "Bean Lane", "name_source": "groq", "key_slot": 2}},
                                  "brief": {"brief": "Coffee to go"}}}
        with patch.object(studio, "boards", board):
            code, _, _ = self.call("/api/studio/selections", "founder", data={
                "board": "shared-board", "name": "Bean Lane", "stage": 1}, HTTP_ORIGIN=self.origin)
        self.assertEqual(code, 200)
        code, _, picks = self.call("/api/studio/selections", "cofounder")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(picks)[0]["key_slot"], 2)

    def test_page_assets_and_api_require_the_two_configured_logins(self):
        for path in ("/", "/app.js", "/api/settings", "/api/studio/selections"):
            status, headers, _ = self.call(path)
            self.assertEqual(status, 303 if path == "/" else 401)
            self.assertNotIn("WWW-Authenticate", headers)
            self.assertEqual(self.call(path, "another-user", self.passwords["founder"])[0], 401)
            self.assertEqual(self.call(path, "founder", self.passwords["cofounder"])[0], 401)
        self.assertEqual(self.call("/api/studio/start", data={"brief": "Coffee"})[0], 401)

    def test_form_session_and_logout(self):
        self.assertIn(b'autocomplete="current-password"', self.call("/login")[2])
        with patch.dict(os.environ, {"STANEAI_WEB_PASSWORD": "fixture-web-password"}):
            self.app = hosted.create_app()
        body = urlencode({"account": "divyanshu@staneai.in", "password": "fixture-web-password"}).encode()
        opts = {"CONTENT_TYPE": "application/x-www-form-urlencoded", "CONTENT_LENGTH": str(len(body)),
                "REQUEST_METHOD": "POST", "HTTP_ORIGIN": self.origin}
        self.assertEqual(self.call("/login", **{**opts, "HTTP_ORIGIN": "https://wrong.example", "wsgi.input": BytesIO(body)})[0], 403)
        status, headers, _ = self.call("/login", **opts, **{"wsgi.input": BytesIO(body)})
        self.assertEqual(status, 303)
        cookie = headers["Set-Cookie"].split(";")[0]
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        self.assertEqual(self.call("/api/settings", HTTP_COOKIE=cookie)[0], 200)
        self.assertIn(b"Sign out", self.call("/", HTTP_COOKIE=cookie)[2])
        self.assertEqual(self.call("/logout", HTTP_COOKIE=cookie, REQUEST_METHOD="POST", HTTP_ORIGIN=self.origin)[0], 303)
        self.assertEqual(self.call("/api/settings", HTTP_COOKIE=cookie)[0], 401)

    def test_requires_https_canonical_host_and_same_origin(self):
        for overrides in ({"wsgi.url_scheme": "http"}, {"HTTP_HOST": "different.example.test"},
                          {"HTTP_ORIGIN": "https://different.example.test"}):
            self.assertEqual(self.call("/api/brand/analyze", "founder", data={"brief": "Coffee"}, **overrides)[0], 403)
        self.assertEqual(self.call("/api/brand/analyze", "cofounder", data={"brief": "Coffee"}, HTTP_ORIGIN=self.origin)[0], 200)

    def test_private_deployment_requires_explicit_free_and_access_settings(self):
        for invalid in ({"STANEAI_PUBLIC_ORIGIN": "http://names.example.test"}, {"STANEAI_FOUNDER_PASSWORD": ""},
                        {"STANEAI_COFOUNDER_PASSWORD": self.passwords["founder"]},
                        {"FREE_ONLY": "false", "ALLOW_PAID_APIS": "true"}):
            with self.subTest(setting=next(iter(invalid))), patch.dict(os.environ, invalid), self.assertRaises(ValueError):
                hosted.create_app()
