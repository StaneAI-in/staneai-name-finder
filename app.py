import json
import mimetypes
import os
import secrets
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


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def reply(self,data,status=200,kind="application/json; charset=utf-8"):
        blob=data if isinstance(data,bytes) else json.dumps(data,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type",kind)
        self.send_header("Content-Length",str(len(blob)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Security-Policy","default-src 'self'; style-src 'self'; img-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'")
        self.end_headers()
        try: self.wfile.write(blob)
        except (BrokenPipeError,ConnectionResetError): pass

    def allowed(self):
        host=self.headers.get("Host","")
        return host in (f"localhost:{self.server.server_port}",f"127.0.0.1:{self.server.server_port}") and self.headers.get("Origin") in (None,"http://"+host)

    def do_GET(self):
        if not self.allowed(): return self.reply({"error":"Invalid local origin."},403)
        route=urlsplit(self.path)
        if route.path=="/api/studio/board":
            try: return self.reply(studio.get_board(parse_qs(route.query).get("id",[""])[0]))
            except KeyError: return self.reply({"error":"This search expired. Start a new name search."},404)
        if route.path=="/api/studio/selections": return self.reply(studio.selections())
        if route.path=="/api/settings":
            return self.reply(dict(free_only=policy.free_only(),provider_health=policy.health(),eligible_models=workflow.cloud_order(),search_order=workflow.search_order(),
                    recipes=studio.recipes(),key_counts={code:len(integrations.key_slots(code)) for code in integrations.ENGINES},
                    confirmed_accounts=sorted(policy.confirmed_accounts()),
                    integrations=integrations.configured(),reader_eligible=bool(os.getenv("JINA_API_KEY")) and policy.allowed("jina"),
                    ai_ready=ai_ready(),model=os.getenv("OPENAI_MODEL",""),styles=naming.STYLES,
                    play_store_ready=bool(os.getenv("SERPAPI_API_KEY","").strip()),
                    search="Brave Search" if os.getenv("ENABLE_BRAVE")=="1" and os.getenv("BRAVE_SEARCH_API_KEY") else "Mwmbl"))
        if route.path=="/api/research/status":
            with guard:
                job=jobs.get(parse_qs(route.query).get("id",[""])[0])
                if not job: return self.reply({"error":"Run expired or missing."},404)
                snapshot={k:v for k,v in job.items() if k not in ("stop","start")}
                snapshot["stages"]=list(job["stages"])
            return self.reply(snapshot)
        file=route.path.lstrip("/") or "index.html"
        if file not in STATIC: return self.reply({"error":"Unknown route."},404)
        asset=ROOT/"dist"/file
        if not asset.exists(): return self.reply({"error":"Asset missing."},404)
        return self.reply(asset.read_bytes(),kind=mimetypes.guess_type(file)[0] or "application/octet-stream")

    def do_POST(self):
        if not self.allowed(): return self.reply({"error":"Invalid local origin."},403)
        if self.headers.get_content_type()!="application/json": return self.reply({"error":"JSON required."},415)
        try:
            n=int(self.headers.get("Content-Length","0"))
            if not 0<n<=32768: return self.reply({"error":"Invalid body size."},413)
            data=json.loads(self.rfile.read(n))
            if not isinstance(data,dict): raise ValueError("JSON object required.")
            route=urlsplit(self.path).path
            if route=="/api/studio/start": return self.reply(studio.open_board(data),202)
            if route=="/api/studio/account":
                policy.set_confirmation(data.get("provider"),data.get("confirmed"))
                return self.reply({"saved":True})
            if route=="/api/studio/refresh":
                if not isinstance(data.get("tab"),str): raise ValueError("A tab is required.")
                return self.reply(studio.get_board(data.get("id"),data["tab"]),202)
            if route=="/api/studio/selections": return self.reply(studio.update_selection(data))
            if route=="/api/studio/verify":
                name,b=studio.selected_brief(data.get("id"))
                if not verify_slots.acquire(blocking=False): raise OverflowError()
                try: return self.reply(pipeline.check_name(name,b,['"'+name+'"'],True))
                finally: verify_slots.release()
            if route in ("/api/research/start","/api/names/generate","/api/names/refine"):
                return self.reply(start(workflow.prepare(data)),202)
            if route=="/api/brand/analyze": return self.reply(naming.analyze(workflow.prepare(data)))
            if route=="/api/research/cancel":
                with guard:
                    job=jobs.get(data.get("id"))
                    if job: job["stop"].set()
                return self.reply({"found":bool(job)})
            if route=="/api/names/verify":
                b=workflow.prepare(data)
                name=data.get("name")
                if not isinstance(name,str) or not 1<len(name)<=80: raise ValueError("Invalid name.")
                if not verify_slots.acquire(blocking=False): raise OverflowError()
                try: return self.reply(pipeline.check_name(name,b,['"'+name+'"'],True))
                finally: verify_slots.release()
            if route in ("/api/names/compare","/api/report/export"):
                with guard:
                    job=jobs.get(data.get("id"))
                    report=job.get("report") if job else None
                if not report: return self.reply({"error":"Run expired or missing."},404)
                if route.endswith("export"): return self.reply(report)
                names=data.get("names")
                if not isinstance(names,list) or not 1<=len(names)<=5 or not all(isinstance(x,str) for x in names):
                    raise ValueError("Choose one to five names.")
                return self.reply([r for r in report["names"] if r["name"] in names])
            if route=="/api/history/clear":
                with guard:
                    for job in jobs.values(): job["stop"].set()
                    jobs.clear()
                with providers.database() as conn: conn.execute("DELETE FROM cache")
                return self.reply({"cleared":True})
            return self.reply({"error":"Unknown route."},404)
        except KeyError: return self.reply({"error":"This search or selection has expired."},404)
        except OverflowError: return self.reply({"error":"Too many requests. Try again shortly."},429)
        except (ValueError,TypeError,UnicodeError) as exc: return self.reply({"error":str(exc)[:200]},400)
        except Exception: return self.reply({"error":"Provider or local storage failure."},503)


verify_slots=threading.BoundedSemaphore(2)
if __name__=="__main__":
    with ThreadingHTTPServer(("127.0.0.1",PORT),Handler) as server:
        print(f"StaneAI Business Name Finder: http://127.0.0.1:{server.server_port}",flush=True)
        server.serve_forever()
