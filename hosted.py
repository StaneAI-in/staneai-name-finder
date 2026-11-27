"""Private two-founder WSGI entry point. The desktop launcher uses app.Handler."""
import base64
import hashlib
import hmac
import os
from http import HTTPStatus
from urllib.parse import SplitResult, urlsplit

from app import get_response, post_response, response
from backend import policy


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

    def application(environ, start_response):
        origin_header = environ.get("HTTP_ORIGIN")
        scheme, _, token = environ.get("HTTP_AUTHORIZATION", "").partition(" ")
        digest = hashlib.sha256(token.encode("latin-1")).digest()
        if environ["wsgi.url_scheme"] != "https" or environ.get("HTTP_HOST", "").lower().removesuffix(":443") != host:
            result = response({"error": "Use the configured HTTPS address."}, 403)
        elif scheme.lower() != "basic" or not any(hmac.compare_digest(digest, expected) for expected in credentials):
            result = response({"error": "Sign in to the founders' workspace."}, 401)
            result[1].append(("WWW-Authenticate", 'Basic realm="StaneAI founders", charset="UTF-8"'))
        elif origin_header is not None and origin_header != origin:
            result = response({"error": "Invalid request origin."}, 403)
        elif environ["REQUEST_METHOD"] == "GET":
            route = SplitResult("", "", environ["PATH_INFO"], environ.get("QUERY_STRING", ""), "")
            result = get_response(route)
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
