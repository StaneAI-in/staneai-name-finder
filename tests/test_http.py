import json
import threading
import unittest
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from unittest.mock import patch
from http.server import ThreadingHTTPServer
import app


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=ThreadingHTTPServer(("127.0.0.1",0),app.Handler)
        threading.Thread(target=cls.server.serve_forever,daemon=True).start()
        cls.base=f"http://127.0.0.1:{cls.server.server_port}/"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_settings_no_secrets(self):
        with patch.dict("os.environ",{"OPENROUTER_API_KEY":"never-expose-this","GEMINI_API_KEY":"never-expose-this",
                                      "FREE_ONLY":"true","HARD_CAPPED_FREE_PROVIDERS":""}), \
             patch.object(app.policy,"confirmed_accounts",return_value=set()):
            with urlopen(self.base+"api/settings") as r: body=r.read()
            self.assertNotIn(b"never-expose-this",body)
            settings=json.loads(body)
            self.assertTrue(settings["integrations"]["openrouter"] and settings["integrations"]["gemini"])
            self.assertIn("openrouter",settings["eligible_models"])
            self.assertNotIn("gemini",settings["eligible_models"])

    def test_origin_and_secret_file(self):
        with self.assertRaises(HTTPError) as e:urlopen(Request(self.base+"api/settings",headers={"Origin":"https://example.com"}))
        self.assertEqual(403,e.exception.code)
        with self.assertRaises(HTTPError) as e:urlopen(self.base+".env")
        self.assertEqual(404,e.exception.code)

    def test_rate_limit(self):
        import time
        with patch.object(app,"starts",app.deque([time.monotonic()]*12)), self.assertRaises(OverflowError):
            app.start({"engine":"local"})

    def test_analyze_api(self):
        req=Request(self.base+"api/brand/analyze",data=json.dumps({"brief":"clothing for kids"}).encode(),headers={"Content-Type":"application/json"})
        with urlopen(req) as r: self.assertEqual("Textiles",json.load(r)["industry"])

    def test_reject_bad_inputs(self):
        for payload,status in [(b"{}",400),(b" "*33000,413)]:
            req=Request(self.base+"api/research/start",data=payload,headers={"Content-Type":"application/json"})
            with self.assertRaises(HTTPError) as e:urlopen(req)
            self.assertEqual(status,e.exception.code)
