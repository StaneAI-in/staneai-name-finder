from contextlib import contextmanager
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from datetime import datetime, timezone
from urllib.parse import urlencode, quote, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError
from .config import DATA, ROOT
from . import policy

CACHE = DATA / "research.sqlite"
search_lock = threading.Lock()
next_search = 0.0


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def safe_url(value):
    try:
        p = urlsplit(value)
        return isinstance(value, str) and p.scheme in ("https","http") and bool(p.hostname) and not p.username
    except (TypeError, ValueError, AttributeError):
        return False


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def get_json(base, params=None, headers=None, *, timeout=4, body=None, slot=None, scope=None):
    url = base + (("?" + urlencode(params)) if params else "")
    request_headers={"Accept":"application/json","User-Agent":"StaneAI-NameFinder/1.0", **(headers or {})}
    payload=None
    if body is not None:
        request_headers["Content-Type"]="application/json"
        payload=json.dumps(body,ensure_ascii=False).encode()
    provider=policy.identify(base)
    req=Request(url,headers=request_headers,data=payload)
    for attempt in range(2):
        policy.reserve(provider,slot=slot,scope=scope)
        try:
            with build_opener(NoRedirect).open(req, timeout=timeout) as response:
                data=json.loads(response.read(1024 * 1024))
                policy.observed(provider,"Responded")
                return data
        except HTTPError as exc:
            policy.observed(provider,"HTTP "+str(exc.code))
            if exc.code==429:
                retry_after=exc.headers.get("Retry-After")
                if provider=="openrouter" and not retry_after:
                    reset=exc.headers.get("X-RateLimit-Reset","")
                    if reset.isdecimal() and len(reset)<=14:
                        retry_after=int(reset)/1000-time.time()
                policy.cooldown(scope or provider,retry_after,60)
            if body is not None or attempt or exc.code not in (502,503,504):
                raise
            time.sleep(.4)
        except OSError:
            policy.observed(provider,"Unreachable")
            # A timeout on one key must not block that provider's other keys.
            policy.cooldown(slot or provider,default=20)
            raise


@contextmanager
def database():
    CACHE.parent.mkdir(parents=True,exist_ok=True)
    conn = sqlite3.connect(CACHE, timeout=5)
    conn.execute((ROOT / "backend/schema.sql").read_text())
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def cached(provider, key, ttl, fetch, refresh=False):
    key=" ".join(key.split())
    digest = hashlib.sha256(key.casefold().encode()).hexdigest()
    with database() as conn:
        conn.execute("DELETE FROM cache WHERE expires < ?",(time.time(),))
        row = conn.execute("SELECT payload FROM cache WHERE provider=? AND query_key=?", (provider,digest)).fetchone()
        if row and not refresh:
            return json.loads(row[0])
    result = fetch()
    if result["status"] != "Provider unavailable":
        with database() as conn:
            conn.execute("INSERT OR REPLACE INTO cache VALUES(?,?,?,?)",(provider,digest,json.dumps(result),time.time()+ttl))
    return result


def evidence(status, source, summary, limitation, url, **extra):
    return dict(status=status,source=source,summary=summary,limitation=limitation,url=url,timestamp=now(),**extra)


def flatten(text):
    if isinstance(text,list):
        return "".join(str(t.get("value",t.get("text",""))) for t in text if isinstance(t,dict))
    return text if isinstance(text,str) else ""


def search(query, refresh=False, engine=None):
    brave = os.getenv("ENABLE_BRAVE") == "1" and bool(os.getenv("BRAVE_SEARCH_API_KEY"))
    if engine is not None: brave=engine=="brave"
    source = "Brave Search" if brave else "Mwmbl"
    manual = "https://www.google.com/search?" + urlencode({"q":query})
    limit = "One search index and a bounded result set. Similar names may be missed."
    def fetch():
        global next_search
        try:
            if brave:
                obj = get_json("https://api.search.brave.com/res/v1/web/search",{"q":query,"count":5},
                               {"X-Subscription-Token":os.environ["BRAVE_SEARCH_API_KEY"]})
                rows = obj["web"]["results"]
            else:
                with search_lock:
                    time.sleep(max(0,next_search-time.monotonic()))
                    next_search = time.monotonic()+1.05
                obj = get_json("https://api.mwmbl.org/api/v2/search/",{"q":query})
                rows = obj.get("results") if isinstance(obj,dict) else obj
            if not isinstance(rows,list):
                raise ValueError()
            links = []
            for row in rows[:8]:
                url = row.get("url") if isinstance(row,dict) else None
                if safe_url(url):
                    links.append(dict(url=url[:2000],title=flatten(row.get("title"))[:250] or urlsplit(url).hostname,
                                      summary=flatten(row.get("description") or row.get("extract") or row.get("snippet"))[:320]))
            if rows and not links:
                raise ValueError()
            return evidence("Results returned" if links else "No conflict found in checked sources",source,
                            f"{len(links)} search results for {query}",limit,manual,links=links)
        except (OSError,ValueError,KeyError,TypeError):
            return evidence("Provider unavailable",source,"Search did not return usable evidence.",limit,manual,links=[])
    return cached(source,query,3600,fetch,refresh)


def domain(name, extension, online, refresh=False):
    label = re.sub(r"[^a-z0-9]","",name.lower())
    host = label+"."+extension
    manual = "https://lookup.icann.org/en/lookup?name="+quote(host)
    limitation = "Registration data alone cannot confirm registrability."
    if not online or extension not in ("com","net") or not name.isascii() or not label:
        return evidence("Manual verification required","ICANN Lookup",host,limitation,manual)
    def lookup():
        try:
            data = get_json("https://rdap.verisign.com/"+extension+"/v1/domain/"+host)
            if data.get("objectClassName") != "domain" or str(data.get("ldhName","")).lower() != host:
                raise ValueError()
            status = "Registered or taken"
        except HTTPError as error:
            status = "Unknown" if error.code == 404 else "Provider unavailable"
        except (OSError,ValueError,TypeError,AttributeError):
            status = "Provider unavailable"
        return evidence(status,"Verisign RDAP",host,limitation,manual)
    return cached("rdap",host,21600,lookup,refresh)


def manuals(name,market):
    india = bool(re.search(r"\bindia\b|भारत|\bbharat\b",market,re.I))
    sources = [("Trademark","WIPO","https://www.wipo.int/en/web/global-brand-database/index")]
    if india:
        sources += [("Trademark","IP India","https://ipindia.gov.in/trade-marks-before-you-apply-search-existing-trademarks"),
                    ("Company / LLP","MCA","https://www.mca.gov.in/")]
    else:
        sources += [("Company register","Registry directory","https://www.gleif.org/en/about-lei/code-lists/gleif-registration-authorities-list")]
    handle = quote("".join(c for c in name.lower() if c.isalnum()))
    for platform,url in [("Instagram","https://www.instagram.com/"),("Facebook","https://www.facebook.com/"),
                         ("LinkedIn","https://www.linkedin.com/company/"),("X","https://x.com/"),("YouTube","https://www.youtube.com/@")]:
        sources.append(("Social handle",platform,url+handle))
    return [evidence("Manual verification required",source,kind+" check for "+name,
                     "Confirm directly with this source.",url) for kind,source,url in sources]
