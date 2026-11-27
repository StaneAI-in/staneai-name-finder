"""Run the real browser and HTTP app with isolated storage and simulated provider responses."""
import argparse
import json
import os
import random
import secrets
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from socketserver import ThreadingMixIn
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlsplit
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app
import hosted
from backend import integrations, policy, providers, studio


def response(payload):
    return BytesIO(json.dumps(payload).encode())


class Providers:
    def __init__(self):
        self.lock = threading.Lock()
        self.batch = 0
        self.hosts = set()

    def open(self, request, timeout):
        url = urlsplit(request.full_url)
        with self.lock:
            self.hosts.add(url.hostname)
        if url.path.endswith("/chat/completions"):
            return self.chat(request)
        if url.hostname == "serpapi.com":
            if url.path == "/account.json":
                return response({"plan_id": "free", "total_searches_left": 100})
            return response({"search_metadata": {"status": "Success"}, "organic_results": []})
        if url.hostname == "rdap.verisign.com":
            raise HTTPError(request.full_url, 404, "No fixture registration", {}, BytesIO())
        payloads = {
            "api.datamuse.com": [{"word": "roast"}],
            "api.dictionaryapi.dev": [{"meanings": [{"definitions": [{"definition": "A blend."}]}]}],
            "en.wikipedia.org": {"query": {"search": [{"title": "Coffee", "pageid": 1}]}},
            "r.jina.ai": {"data": {"content": "Coffee is a drink."}},
            "google.serper.dev": {"organic": []},
            "api.tavily.com": {"results": []},
            "www.searchapi.io": {"organic_results": []},
            "api.mwmbl.org": [],
        }
        return response(payloads[url.hostname])

    def chat(self, request):
        messages = json.loads(request.data)["messages"]
        if "e2e provider outage" in messages[-1]["content"].lower():
            raise HTTPError(request.full_url, 503, "Fixture outage", {}, BytesIO())
        if request.get_header("Authorization", "").endswith("-1"):
            raise HTTPError(request.full_url, 429, "Fixture quota", {"Retry-After": "600"}, BytesIO())
        if "JSON object with industry" in messages[0]["content"]:
            result = {"industry": "Food", "audience": "Commuters", "positioning": "Convenient", "keywords": ["coffee"]}
        else:
            with self.lock:
                self.batch += 1
                rng = random.Random(self.batch)
            syllables = "ra ze da lu sin kol bra vin mu fer nel re so ha mir bai fen tar dai om".split()
            result = {"candidates": [
                {"name": "".join(rng.choices(syllables, k=4)).title(), "meaning": "A test suggestion.", "category": "Coined"}
                for _ in range(40)
            ]}
        return response({"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(result)}}]})


class TLSHandler(WSGIRequestHandler):
    def get_environ(self):
        env = super().get_environ()
        env["HTTPS"] = "on"
        return env

    def log_message(self, *args):
        pass


class ThreadedWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


def private_server(stack, directory, browser_env, openssl):
    if not openssl:
        raise SystemExit("The private HTTPS test needs OpenSSL. Set OPENSSL to its executable.")
    cert, key = Path(directory)/"test.crt", Path(directory)/"test.key"
    subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1",
                    "-keyout", str(key), "-out", str(cert)], env=browser_env, check=True, capture_output=True)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    server = stack.enter_context(ThreadedWSGIServer(("127.0.0.1", 0), TLSHandler))
    server.socket = context.wrap_socket(server.socket, server_side=True)
    origin = f"https://127.0.0.1:{server.server_port}"
    passwords = {f"STANEAI_{role}_PASSWORD": secrets.token_urlsafe(32) for role in ("FOUNDER", "COFOUNDER")}
    stack.enter_context(patch.dict(os.environ, {**passwords, "STANEAI_PUBLIC_ORIGIN": origin}))
    server.set_app(hosted.create_app())
    browser_env.update(passwords, APP_URL=origin, STANEAI_E2E_PRIVATE="1")
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private", action="store_true", help="Test both founder logins over loopback HTTPS.")
    args = parser.parse_args()
    upstream = Providers()
    node = shutil.which("node")
    if not node:
        raise SystemExit("Node.js is required for the browser tests.")
    openssl = os.getenv("OPENSSL") or shutil.which("openssl")
    browser_env = {k: v for k, v in os.environ.items() if "API_KEY" not in k and not k.startswith("STANEAI_")}
    accounts = ("gemini", "groq", "serper", "tavily", "searchapi", "jina")
    settings = {"FREE_ONLY": "true", "ALLOW_PAID_APIS": "false", "HARD_CAPPED_FREE_PROVIDERS": ",".join(accounts),
                "DEEP_QUERY_LIMIT": "2", "SERPAPI_API_KEY": "fixture"}
    for provider in ("gemini", "groq", "openrouter"):
        prefix = provider.upper()
        for slot in range(1, 5):
            variable = f"{prefix}_API_KEY" if slot == 1 else f"{prefix}_KEY_{slot}_API_KEY"
            settings[variable] = f"fixture-{provider}-{slot}"
            settings[f"{prefix}_KEY_{slot}_QUOTA_GROUP"] = str(slot)
    for provider in ("serper", "tavily", "searchapi", "jina"):
        settings[f"{provider.upper()}_API_KEY"] = "fixture"

    with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
        stack.enter_context(patch.dict(os.environ, settings, clear=True))
        for module, attribute in ((policy, "USAGE"), (policy, "ACCOUNT_SETTINGS"), (providers, "CACHE"), (studio, "DB")):
            stack.enter_context(patch.object(module, attribute, Path(directory) / f"{attribute}.sqlite"))
        stack.enter_context(patch.object(providers, "build_opener", return_value=upstream))
        stack.enter_context(patch.object(integrations, "public_article", return_value=True))
        if args.private:
            server = private_server(stack, directory, browser_env, openssl)
        else:
            server = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), app.Handler))
            browser_env["APP_URL"] = f"http://127.0.0.1:{server.server_port}"
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser_env["STANEAI_E2E_FIXTURE"] = "1"
        try:
            subprocess.run([node, "tests/browser.cjs"], cwd=ROOT, env=browser_env, check=True, timeout=240)
        finally:
            server.shutdown()
            studio.workers.shutdown(wait=True)
    required = {"generativelanguage.googleapis.com", "api.groq.com", "openrouter.ai", "google.serper.dev",
                "api.tavily.com", "www.searchapi.io", "r.jina.ai", "serpapi.com", "api.datamuse.com",
                "api.dictionaryapi.dev", "en.wikipedia.org", "rdap.verisign.com"}
    if missing := required - upstream.hosts:
        raise AssertionError(f"Untested provider endpoints: {sorted(missing)}")
    print(f"Browser E2E passed with {len(upstream.hosts)} simulated provider hosts and isolated databases.")


if __name__ == "__main__":
    main()
