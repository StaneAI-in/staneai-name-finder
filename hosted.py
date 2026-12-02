"""Private two-founder WSGI entry point. The desktop launcher uses app.Handler."""
import base64
import hashlib
import hmac
import os
from http import HTTPStatus
from urllib.parse import SplitResult, urlsplit

from app import get_response, post_response, response
from backend import policy
from backend.config import ROOT
from backend.web_login import BrowserLogin, redirect


def create_app():
    origin = os.environ.get("STANEAI_PUBLIC_ORIGIN", "").rstrip("/")
    external = urlsplit(origin)
    if (external.scheme != "https" or not external.hostname or external.username is not None
            or external.password is not None or external.path or external.query or external.fragment):
        raise ValueError("Set STANEAI_PUBLIC_ORIGIN to the private app's HTTPS origin.")
    # Browsers omit the default port from Host and Origin, so https://host:443 must compare as https://host.
    host = external.netloc.lower().removesuffix(":443")
    origin = "https://" + host
    if not policy.free_only():
        raise ValueError("Hosted naming requires free-only provider settings.")

    passwords = [os.environ.get(f"STANEAI_{user}_PASSWORD", "") for user in ("FOUNDER", "COFOUNDER")]
    if any(len(p) < 20 for p in passwords) or passwords[0] == passwords[1]:
        raise ValueError("Set distinct founder and cofounder passwords, each at least 20 characters long.")
    credentials = []
    for username, password in zip(("founder", "cofounder"), passwords):
        token = base64.b64encode(f"{username}:{password}".encode())
        credentials.append(hashlib.sha256(token).digest())

    browser = BrowserLogin(passwords)
    def application(environ, start_response):
        origin_header = environ.get("HTTP_ORIGIN")
        scheme, _, token = environ.get("HTTP_AUTHORIZATION", "").partition(" ")
        digest = hashlib.sha256(token.encode("latin-1")).digest()
        path = environ["PATH_INFO"]
        method = environ["REQUEST_METHOD"]
        session = browser.session(environ)
        if environ["wsgi.url_scheme"] != "https" or environ.get("HTTP_HOST", "").lower().removesuffix(":443") != host:
            result = response({"error": "Use the configured HTTPS address."}, 403)
        elif origin_header is not None and origin_header != origin:
            result = response({"error": "Invalid request origin."}, 403)
        elif path == "/login" and method == "GET":
            result = redirect("/") if session else response(browser.page, kind="text/html; charset=utf-8")
        elif path in ("/login", "/logout") and method == "POST":
            if origin_header != origin:
                result = response({"error": "Invalid request origin."}, 403)
            else:
                result = browser.submit(environ, response) if path == "/login" else browser.logout(session)
        elif method == "GET" and path in ("/login.css", "/staneai.webp"):
            kind = "text/css" if path.endswith(".css") else "image/webp"
            result = response((ROOT / "dist" / path[1:]).read_bytes(), kind=kind)
        elif not session and (scheme.lower() != "basic" or not any(hmac.compare_digest(digest, expected) for expected in credentials)):
            result = redirect("/login") if method == "GET" and path in ("/", "/index.html") and not scheme else response({"error": "Sign in required."}, 401)
        elif environ["REQUEST_METHOD"] == "GET":
            route = SplitResult("", "", environ["PATH_INFO"], environ.get("QUERY_STRING", ""), "")
            result = get_response(route)
            if session and path in ("/", "/index.html") and result[0] == 200:
                logout = b'<form action="/logout" method="post"><button type="submit">Sign out</button></form>'
                result = response(result[2].replace(b"</nav>", logout + b"</nav>", 1), kind="text/html; charset=utf-8")
        elif environ["REQUEST_METHOD"] == "POST":
            kind = environ.get("CONTENT_TYPE", "").split(";", 1)[0].strip().lower()
            result = post_response(environ["PATH_INFO"], kind, environ.get("CONTENT_LENGTH"), environ["wsgi.input"])
        else:
            result = response({"error": "Method unavailable."}, 405)
            result[1].append(("Allow", "GET, POST"))
        status, headers, body = result
        start_response(f"{status} {HTTPStatus(status).phrase}", headers)
        return [body]

    return application
