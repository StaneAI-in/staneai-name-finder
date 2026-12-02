"""Browser sign-in for the single-worker hosted workspace."""
import hmac
import os
import secrets
import threading
import time
from collections import deque
from http.cookies import CookieError, SimpleCookie
from urllib.parse import parse_qs

from backend.config import ROOT


EMAIL = "divyanshu@staneai.in"
COOKIE = "__Host-staneai"
LIFETIME = 8 * 3600


def redirect(location, cookie=None):
    headers = [("Location", location), ("Cache-Control", "no-store"), ("Content-Length", "0")]
    if cookie is not None:
        age = LIFETIME if cookie else 0
        headers.append(("Set-Cookie", f"{COOKIE}={cookie}; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age={age}"))
    return 303, headers, b""


class BrowserLogin:
    def __init__(self, passwords):
        self.passwords = dict(zip(("founder", "cofounder"), passwords))
        self.passwords[EMAIL] = os.environ.get("STANEAI_WEB_PASSWORD") or self.passwords["founder"]
        self.sessions = {}
        self.attempts = deque()
        self.lock = threading.Lock()
        self.page = (ROOT / "dist" / "login.html").read_bytes()

    def session(self, environ):
        cookie = SimpleCookie()
        try:
            cookie.load(environ.get("HTTP_COOKIE", ""))
        except CookieError:
            return ""
        item = cookie.get(COOKIE)
        if item:
            with self.lock:
                if self.sessions.get(item.value, 0) > time.monotonic():
                    return item.value
        return ""

    def logout(self, token):
        with self.lock:
            self.sessions.pop(token, None)
        return redirect("/login", "")

    def submit(self, environ, response):
        try:
            size = int(environ.get("CONTENT_LENGTH") or 0)
        except ValueError:
            size = 0
        if not 0 < size <= 4096 or environ.get("CONTENT_TYPE", "").split(";")[0] != "application/x-www-form-urlencoded":
            return response({"error": "Invalid login form."}, 400)
        form = parse_qs(environ["wsgi.input"].read(size).decode("utf-8", "replace"), max_num_fields=4096)
        account = form.get("account", [""])[0].strip().lower()
        password = form.get("password", [""])[0].encode()
        now = time.monotonic()
        with self.lock:
            while self.attempts and self.attempts[0] <= now - 60:
                self.attempts.popleft()
            if len(self.attempts) >= 12:
                return self.error(response, 429, b"Too many attempts. Try again in one minute.")
            valid = account in self.passwords and hmac.compare_digest(password, self.passwords[account].encode())
            if not valid:
                self.attempts.append(now)
                return self.error(response, 401, b"Check your email or username and password.")
            self.sessions = {key: expiry for key, expiry in self.sessions.items() if expiry > now}
            if len(self.sessions) >= 128:
                del self.sessions[next(iter(self.sessions))]
            token = secrets.token_urlsafe(32)
            self.sessions[token] = now + LIFETIME
        return redirect("/", token)

    def error(self, response, status, message):
        page = self.page.replace(b"<!-- login-message -->", b'<p role="alert">' + message + b"</p>")
        return response(page, status, "text/html; charset=utf-8")
