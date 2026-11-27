import json
import mimetypes
import os
import secrets
import socket
import sqlite3
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit,parse_qs
from backend.config import ROOT, ai_ready
from backend import naming, pipeline, providers, integrations, workflow, policy, studio

jobs={}
guard=threading.RLock()
starts=deque()
PORT=int(os.getenv("STANEAI_PORT","8765"))
STATIC={"index.html","style.css","app.js","studio.js","staneai.webp"}


def start(b):
    with guard:
        tick=time.monotonic()
        for key in list(jobs):
            if jobs[key]["state"]!="running" and tick-jobs[key]["start"]>3600:
                del jobs[key]
        while starts and tick-starts[0]>60: starts.popleft()
        if len(starts)>=12 or sum(j["state"]=="running" for j in jobs.values())>=2:
            raise OverflowError()
        if b["engine"]=="ai" and not ai_ready():
            raise ValueError("AI setup required. Open Settings or choose Local brainstorm.")
        engine=b["engine"]
        if engine in integrations.ENGINES and not integrations.configured()[engine]:
            raise ValueError("Configure the selected generation provider in the local .env file.")
        starts.append(tick)
        ident=secrets.token_urlsafe(20)
        job=dict(state="running",stages=[],start=tick,stop=threading.Event())
        jobs[ident]=job
    def update(label):
        with guard: job["stages"].append(label)
    def run():
        try:
            report=pipeline.execute(b,update,job["stop"])
            with guard:
                if job["stop"].is_set(): job["state"]="cancelled"
                else: job.update(state="complete",report=report)
        except InterruptedError:
            with guard: job["state"]="cancelled"
        except Exception as exc:
            with guard: job.update(state="failed",error=str(exc) if isinstance(exc,ValueError) else "Research failed before completion.")
    threading.Thread(target=run,daemon=True).start()
    return {"id":ident}


def response(data, status=200, kind="application/json; charset=utf-8"):
    body = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
    headers = [
        ("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
        ("X-Content-Type-Options", "nosniff"),
        ("Content-Security-Policy", "default-src 'self'; style-src 'self'; img-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"),
    ]
    return status, headers, body


def get_response(route):
    if route.path=="/api/studio/board":
        try: return response(studio.get_board(parse_qs(route.query).get("id",[""])[0]))
        except KeyError: return response({"error":"This search expired. Start a new name search."},404)
    if route.path=="/api/studio/selections":
        try: return response(studio.selections())
        except sqlite3.Error: return response({"error":"Saved names are temporarily unavailable. Try again."},503)
    if route.path=="/api/settings":
        return response(dict(free_only=policy.free_only(),provider_health=policy.health(),eligible_models=workflow.cloud_order(),search_order=workflow.search_order(),
                recipes=studio.recipes(),key_counts={code:len(integrations.key_slots(code)) for code in integrations.ENGINES},
                confirmed_accounts=sorted(policy.confirmed_accounts()),
                integrations=integrations.configured(),reader_eligible=bool(os.getenv("JINA_API_KEY")) and policy.allowed("jina"),
                ai_ready=ai_ready(),model=os.getenv("OPENAI_MODEL",""),styles=naming.STYLES,
                play_store_ready=bool(os.getenv("SERPAPI_API_KEY","").strip()),
                search="Brave Search" if os.getenv("ENABLE_BRAVE")=="1" and os.getenv("BRAVE_SEARCH_API_KEY") else "Mwmbl"))
    if route.path=="/api/research/status":
        with guard:
            job=jobs.get(parse_qs(route.query).get("id",[""])[0])
            if not job: return response({"error":"Run expired or missing."},404)
            snapshot={k:v for k,v in job.items() if k not in ("stop","start")}
            snapshot["stages"]=list(job["stages"])
        return response(snapshot)
    file=route.path.lstrip("/") or "index.html"
    if file not in STATIC: return response({"error":"Unknown route."},404)
    asset=ROOT/"dist"/file
    if not asset.exists(): return response({"error":"Asset missing."},404)
    return response(asset.read_bytes(),kind=mimetypes.guess_type(file)[0] or "application/octet-stream")


def post_response(route, content_type, content_length, stream):
    if content_type!="application/json": return response({"error":"JSON required."},415)
    try:
        n=int(content_length or "0")
        if not 0<n<=32768: return response({"error":"Invalid body size."},413)
        data=json.loads(stream.read(n))
        if not isinstance(data,dict): raise ValueError("JSON object required.")
        if route=="/api/studio/start": return response(studio.open_board(data),202)
        if route=="/api/studio/account":
            policy.set_confirmation(data.get("provider"),data.get("confirmed"))
            return response({"saved":True})
        if route=="/api/studio/refresh":
            if not isinstance(data.get("tab"),str): raise ValueError("A tab is required.")
            return response(studio.get_board(data.get("id"),data["tab"]),202)
        if route=="/api/studio/selections": return response(studio.update_selection(data))
        if route=="/api/studio/verify":
            name,b=studio.selected_brief(data.get("id"))
            if not verify_slots.acquire(blocking=False): raise OverflowError()
            try: return response(pipeline.check_name(name,b,['"'+name+'"'],True))
            finally: verify_slots.release()
        if route in ("/api/research/start","/api/names/generate","/api/names/refine"):
            return response(start(workflow.prepare(data)),202)
        if route=="/api/brand/analyze": return response(naming.analyze(workflow.prepare(data)))
        if route=="/api/research/cancel":
            with guard:
                job=jobs.get(data.get("id"))
                if job: job["stop"].set()
            return response({"found":bool(job)})
        if route=="/api/names/verify":
            b=workflow.prepare(data)
            name=data.get("name")
            if not isinstance(name,str) or not 1<len(name)<=80: raise ValueError("Invalid name.")
            if not verify_slots.acquire(blocking=False): raise OverflowError()
            try: return response(pipeline.check_name(name,b,['"'+name+'"'],True))
            finally: verify_slots.release()
        if route in ("/api/names/compare","/api/report/export"):
            with guard:
                job=jobs.get(data.get("id"))
                report=job.get("report") if job else None
            if not report: return response({"error":"Run expired or missing."},404)
            if route.endswith("export"): return response(report)
            names=data.get("names")
            if not isinstance(names,list) or not 1<=len(names)<=5 or not all(isinstance(x,str) for x in names):
                raise ValueError("Choose one to five names.")
            return response([r for r in report["names"] if r["name"] in names])
        if route=="/api/history/clear":
            with guard:
                # Running jobs stay listed until their thread ends, so they still count toward the limit.
                for key,job in list(jobs.items()):
                    job["stop"].set()
                    if job["state"]!="running": del jobs[key]
            with providers.database() as conn: conn.execute("DELETE FROM cache")
            return response({"cleared":True})
        return response({"error":"Unknown route."},404)
    except KeyError: return response({"error":"This search or selection has expired."},404)
    except OverflowError: return response({"error":"Too many requests. Try again shortly."},429)
    except (ValueError,TypeError,UnicodeError) as exc: return response({"error":str(exc)[:200]},400)
    except Exception: return response({"error":"Provider or local storage failure."},503)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def allowed(self):
        host = self.headers.get("Host", "")
        return host in (f"localhost:{self.server.server_port}", f"127.0.0.1:{self.server.server_port}") and self.headers.get("Origin") in (None, "http://"+host)

    def send_result(self, result):
        status, headers, body = result
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        if not self.allowed():
            return self.send_result(response({"error":"Invalid local origin."}, 403))
        self.send_result(get_response(urlsplit(self.path)))

    def do_POST(self):
        if not self.allowed():
            return self.send_result(response({"error":"Invalid local origin."}, 403))
        self.send_result(post_response(urlsplit(self.path).path, self.headers.get_content_type(),
                                       self.headers.get("Content-Length"), self.rfile))


class Server(ThreadingHTTPServer):
    """Refuse a port that is already taken. On Windows SO_REUSEADDR would let two servers share it,
    so it uses exclusive binding. Elsewhere SO_REUSEADDR only allows quick restarts over TIME_WAIT."""
    allow_reuse_address=False

    def server_bind(self):
        if hasattr(socket,"SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        else:
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        super().server_bind()


verify_slots=threading.BoundedSemaphore(2)
if __name__=="__main__":
    with Server(("127.0.0.1",PORT),Handler) as server:
        print(f"StaneAI Business Name Finder: http://127.0.0.1:{server.server_port}",flush=True)
        server.serve_forever()
