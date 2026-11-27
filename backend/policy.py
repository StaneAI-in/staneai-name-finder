"""Server-owned billing eligibility, daily reservations and provider cooldowns."""
import os
import sqlite3
import threading
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit
from .config import DATA, number

USAGE = DATA / "quotas.sqlite"
ACCOUNT_SETTINGS = DATA / "provider-settings.sqlite"
STUDIO_ACCOUNTS = {"gemini","groq","serper","searchapi","tavily","jina"}
FREE = {"openrouter","mwmbl","searxng","datamuse","dictionary","wikimedia","rdap","serpapi-account"}
MODELS = {"openrouter","gemini","groq","cerebras"}
METERED = {"gemini","groq","serper","tavily","brave","serpapi","searchapi","jina","namecheap","cerebras"}
HOSTS = {"openrouter.ai":"openrouter","api.groq.com":"groq","generativelanguage.googleapis.com":"gemini",
         "api.cerebras.ai":"cerebras","api.mwmbl.org":"mwmbl","google.serper.dev":"serper",
         "api.tavily.com":"tavily","www.searchapi.io":"searchapi","api.search.brave.com":"brave",
         "api.datamuse.com":"datamuse","api.dictionaryapi.dev":"dictionary","en.wikipedia.org":"wikimedia",
         "rdap.verisign.com":"rdap","r.jina.ai":"jina","serpapi.com":"serpapi"}
lock=threading.RLock()
cooldowns={}
verified_until={}
last_response={}

class ProviderLimit(OSError):
    """A local policy decision with a credential-free reason suitable for display."""


class SlotLimit(ProviderLimit):
    """This credential or quota group is unavailable, another group may still work."""


def flag(name, default):
    return os.getenv(name,"true" if default else "false").strip().lower() in ("true","1","yes")


def free_only():
    return flag("FREE_ONLY",True) or not flag("ALLOW_PAID_APIS",False)


def confirmed_accounts():
    if not ACCOUNT_SETTINGS.exists(): return set()
    with lock:
        db=sqlite3.connect(ACCOUNT_SETTINGS,timeout=4)
        try:
            return {r[0] for r in db.execute("SELECT provider FROM confirmed_accounts")}
        except sqlite3.OperationalError:
            return set()
        finally: db.close()


def set_confirmation(provider,confirmed):
    if provider not in STUDIO_ACCOUNTS or type(confirmed) is not bool: raise ValueError("Invalid account setting.")
    with lock:
        ACCOUNT_SETTINGS.parent.mkdir(parents=True,exist_ok=True)
        db=sqlite3.connect(ACCOUNT_SETTINGS,timeout=4)
        try:
            with db:
                db.execute("CREATE TABLE IF NOT EXISTS confirmed_accounts(provider TEXT PRIMARY KEY)")
                if confirmed: db.execute("INSERT OR IGNORE INTO confirmed_accounts VALUES(?)",(provider,))
                else: db.execute("DELETE FROM confirmed_accounts WHERE provider=?",(provider,))
        finally: db.close()


def allowed(provider):
    if provider in FREE: return True
    if provider not in METERED: return False
    capped={s.strip().lower() for s in os.getenv("HARD_CAPPED_FREE_PROVIDERS","").split(",")}
    return not free_only() or provider in capped or verified_until.get(provider,0)>time.monotonic() or provider in confirmed_accounts()


def identify(url):
    p=urlsplit(url)
    configured=os.getenv("SEARXNG_BASE_URL","").rstrip("/")
    if configured and url==configured+"/search" and p.hostname in ("127.0.0.1","::1") and not p.username and not p.password and p.scheme in ("https","http"):
        return "searxng"
    if p.scheme!="https" or p.username or p.password or p.port not in (443,None):
        raise OSError("Unsupported provider destination.")
    if p.hostname=="serpapi.com" and p.path=="/account.json": return "serpapi-account"
    return HOSTS.get(p.hostname,"unknown")


def health():
    with lock:
        return {k:("Cooling down" if cooldowns.get(k,0)>time.monotonic() else value)
                for k,value in last_response.items()}


def observed(provider,state):
    with lock: last_response[provider]=state


def _daily_budget(name, default):
    if not os.getenv(name, "").strip():
        return default
    return int(number(name, 0, 0, 100000))


def _reserve_daily(db, day, identifier, cap, error):
    if cap == 0:
        raise error
    updated = db.execute("""
        INSERT INTO usage VALUES (:day, :id, 1) ON CONFLICT(day,provider)
        DO UPDATE SET requests=requests+1 WHERE :cap IS NULL OR requests < :cap
    """, {"day": day, "id": identifier, "cap": cap})
    if not updated.rowcount:
        raise error


def reserve(provider, *, slot=None, scope=None):
    with lock:
        if not allowed(provider): raise ProviderLimit("Free account eligibility could not be verified.")
        if cooldowns.get(provider,0)>time.monotonic():
            remaining=int(cooldowns[provider]-time.monotonic())+1
            raise ProviderLimit(f"Provider cooling down. Retry in {remaining} seconds.")
        remaining = max(cooldowns.get(slot, 0), cooldowns.get(scope, 0)) - time.monotonic()
        if slot and remaining > 0:
            raise SlotLimit(f"This key or its quota group can retry in {int(remaining)+1} seconds.")
        USAGE.parent.mkdir(parents=True,exist_ok=True)
        db=sqlite3.connect(USAGE,timeout=4)
        try:
            day=datetime.now(timezone.utc).date().isoformat()
            with db:
                db.execute("CREATE TABLE IF NOT EXISTS usage(day TEXT, provider TEXT, requests INTEGER, PRIMARY KEY(day,provider))")
                db.execute("DELETE FROM usage WHERE day < ?",(day,))
                model_key = slot is not None and provider in MODELS
                free_model = model_key and free_only()
                cap = _daily_budget("DAILY_PROVIDER_REQUESTS", None if free_model else 100)
                _reserve_daily(db, day, provider, cap, ProviderLimit("Daily provider request budget exhausted."))
                if model_key:
                    key_cap = _daily_budget("DAILY_REQUESTS_PER_MODEL_KEY", None if free_model else 25)
                    _reserve_daily(db, day, slot, key_cap, SlotLimit("Daily request budget for this key exhausted."))
        finally: db.close()


def cooldown(provider, retry_after=None, default=30):
    try:
        delay=float(retry_after)
    except (TypeError,ValueError):
        try: delay=parsedate_to_datetime(retry_after).timestamp()-time.time()
        except (TypeError,ValueError,OverflowError,AttributeError): delay=default
    with lock:
        cooldowns[provider]=max(cooldowns.get(provider,0),time.monotonic()+max(1,delay))
