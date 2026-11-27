"""Outbound services. Call only the provider the user selected for the operation."""
import http.client
import ipaddress
import json
import os
import re
import socket
import sqlite3
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlsplit

from . import providers as p
from .config import number
from . import policy

ENGINES = {
    "openrouter": ("OpenRouter", "OPENROUTER_API_KEY", "https://openrouter.ai/api/v1/chat/completions", "openrouter/free"),
    "cerebras": ("Cerebras", "CEREBRAS_API_KEY", "https://api.cerebras.ai/v1/chat/completions", "gpt-oss-120b"),
    "groq": ("Groq", "GROQ_API_KEY", "https://api.groq.com/openai/v1/chat/completions", "openai/gpt-oss-20b"),
    "gemini": ("Gemini", "GEMINI_API_KEY", "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "gemini-3.1-flash-lite"),
}
SEARCH = {
    "serpapi": ("SerpApi","SERPAPI_API_KEY"),
    "serper": ("Serper", "SERPER_API_KEY"),
    "tavily": ("Tavily", "TAVILY_API_KEY"),
    "searchapi": ("SearchApi", "SEARCHAPI_API_KEY"),
}


def key_slots(engine):
    prefix=engine.upper()
    slots=[]
    seen=set()
    for index in range(1,5):
        variable=ENGINES[engine][1] if index==1 else f"{prefix}_KEY_{index}_API_KEY"
        key=os.getenv(variable,"").strip()
        if key and key not in seen:
            # Keys from the same project or organization share provider rate limits.
            group=os.getenv(f"{prefix}_KEY_{index}_QUOTA_GROUP","").strip() or "shared"
            slots.append((index,key,f"{engine}/quota/{group}"))
            seen.add(key)
    return slots


def search_keys(code):
    """Search keys in order: SERPER_API_KEY, then SERPER_KEY_2_API_KEY up to SERPER_KEY_4_API_KEY."""
    keys=[]
    for index in range(1,5):
        variable=SEARCH[code][1] if index==1 else f"{code.upper()}_KEY_{index}_API_KEY"
        key=os.getenv(variable,"").strip()
        if key and key not in [k for _,k in keys]:
            keys.append((index,key))
    return keys


def configured():
    endpoints = {**ENGINES, **SEARCH, "reader":("Jina Reader","JINA_API_KEY")}
    return {code: bool(key_slots(code)) if code in ENGINES else bool(search_keys(code)) if code in SEARCH
            else bool(os.getenv(spec[1], "").strip()) for code, spec in endpoints.items()}


class ModelFailure(ValueError):
    """A safe explanation for this model attempt, without a response body or request URL."""


class ModelOutputFailure(ModelFailure):
    """The server responded but its output was unusable for this particular task."""


def decode_json(text):
    """Read a JSON value from model text, tolerating code fences or a sentence around it."""
    if not isinstance(text,str): raise ValueError("No text content.")
    text=re.sub(r"^\s*```[a-zA-Z]*\s*|\s*```\s*$","",text.strip())
    try:
        return json.loads(text)
    except ValueError:
        pass
    for opener,closer in (("{","}"),("[","]")):
        start,end=text.find(opener),text.rfind(closer)
        if 0<=start<end:
            try: return json.loads(text[start:end+1])
            except ValueError: pass
    raise ValueError("No JSON found.")


def model_request(engine,url,body,trace,parse=None):
    """Try key 1, then 2, 3 and 4. Any per-key failure moves on to the next key."""
    blocked_groups=set()
    last_error=None
    for index,key,scope in key_slots(engine):
        if scope in blocked_groups: continue
        slot=f"{engine}/key/{index}"
        try:
            data=p.get_json(url,headers={"Authorization":"Bearer "+key},body=body,timeout=65,slot=slot,scope=scope)
            result=parse(data) if parse else data
            if trace is not None: trace["key_slot"]=index
            return result
        except policy.SlotLimit as exc:
            last_error=exc
            reason=str(exc)
        except policy.ProviderLimit:
            raise
        except ModelOutputFailure as exc:
            last_error=exc
            reason="This key returned unusable output. Trying the next key."
        except HTTPError as exc:
            invalid_key=exc.code==401
            if exc.code in (400,403) and engine=="gemini":
                try:
                    error=json.loads(exc.read(16384))
                    if isinstance(error,list): error=error[0]  # the OpenAI-compatible endpoint wraps it in a list
                    error=error["error"]
                    details=error.get("details",[])
                    invalid_key=(any(isinstance(d,dict) and d.get("reason") in {"API_KEY_INVALID","API_KEY_EXPIRED"} for d in details)
                                 or "api key" in str(error.get("message","")).lower())
                except (OSError,KeyError,IndexError,TypeError,ValueError,AttributeError): pass
            if invalid_key:
                policy.cooldown(slot,default=300)
                reason="The provider rejected this key."
            elif exc.code==429:
                blocked_groups.add(scope)
                reason="The provider rate-limited this quota group."
            elif exc.code==402:
                blocked_groups.add(scope)
                policy.cooldown(scope,exc.headers.get("Retry-After"),300)
                reason="The provider requires credit for this account."
            elif exc.code in (400,404,413):
                # The request itself is wrong (bad body, model or URL, too large); another key would fail the same way.
                raise
            elif exc.code>=500:
                reason=f"The provider was temporarily unavailable (HTTP {exc.code})."
            else:
                # 403 and similar can be specific to one account, so another key may still work.
                reason=f"The provider refused this key's request (HTTP {exc.code})."
            last_error=exc
        except (OSError,http.client.HTTPException) as exc:
            last_error=exc
            reason="This key's request timed out or could not connect."
        except sqlite3.Error as exc:
            last_error=exc
            reason="Local usage storage was busy for this key."
        if trace is not None:
            trace.setdefault("key_events",[]).append(dict(provider=engine,key_slot=index,reason=reason))
    if last_error is not None: raise last_error
    raise ModelFailure("No API key is configured.")


def parse_output(data, target, profile):
    response = data["choices"][0]
    if str(response.get("finish_reason") or "").lower() == "length":
        raise ValueError("Output hit the token limit")  # a partial list must fail over, not pass as a full batch
    decoded = decode_json(response["message"]["content"])
    if profile:
        if not isinstance(decoded,dict) or not all(isinstance(decoded.get(k),str) and 0<len(decoded[k])<=160 for k in ("industry","audience","positioning")):
            raise ValueError("Invalid profile")
        words=decoded.get("keywords")
        if not isinstance(words,list) or not all(isinstance(w,str) and 0<len(w)<=32 for w in words[:8]):
            raise ValueError("Invalid keywords")
        return {**{k:decoded[k] for k in ("industry","audience","positioning")},"keywords":words[:8]}
    # Some free models name the list differently or return the bare list.
    rows = decoded if isinstance(decoded,list) else next(
        (decoded[k] for k in ("candidates","names","ideas","results") if isinstance(decoded.get(k),list)), None)
    if not isinstance(rows,list):
        raise ValueError("No candidate list")
    names = []
    limits={"name":80,"category":100,"meaning":500}
    for row in rows[:target]:
        if isinstance(row,dict) and all(isinstance(row.get(f),str) and 0<len(row[f].strip())<=limit for f,limit in limits.items()):
            names.append({f:row[f].strip() for f in limits})
    if not names:
        raise ValueError("No valid candidates")
    return names


def generate(engine, instructions, content, target, *, profile=False, trace=None):
    label, env_key, url, default_model = ENGINES[engine]
    if not key_slots(engine):
        raise ValueError(f"{label} requires {env_key} in the local server configuration.")
    model = os.getenv(engine.upper()+"_MODEL") or default_model
    if engine == "openrouter" and not (model == "openrouter/free" or model.endswith(":free")):
        raise ValueError("Select a free OpenRouter model for this integration.")
    if policy.free_only() and model!=default_model:
        raise ValueError("Model is outside the free-only allowlist.")
    max_tokens = int(number("MAX_OUTPUT_TOKENS",6000,512,16000))
    if profile:
        max_tokens=min(max_tokens,750)
        schema="Return a JSON object with industry, audience, positioning (short strings) and keywords (English words)."
    else:
        schema=f"Return a JSON object with a candidates array of {target} distinct ideas. Each item has three short strings: name, category, meaning."
    messages = [{"role":"system","content":instructions+" "+schema},
                {"role":"user","content":content}]
    body = {"model":model,"messages":messages,"response_format":{"type":"json_object"}}
    body["max_completion_tokens" if engine in ("groq","cerebras") else "max_tokens"] = max_tokens
    def parse(data):
        try:
            return parse_output(data, target, profile)
        except (KeyError,IndexError,ValueError,TypeError,AttributeError):
            raise ModelOutputFailure("The API returned no usable output for this task.") from None
    try:
        return model_request(engine,url,body,trace,parse)
    except ModelFailure:
        raise
    except HTTPError as error:
        reason={401:"The API key was rejected.",403:"Access was denied.",402:"Account credit is required.",
                429:"The rate limit or quota was reached."}.get(error.code,"The provider could not complete this request.")
        raise ModelFailure(f"HTTP {error.code}. {reason}") from None
    except policy.ProviderLimit as error:
        raise ModelFailure(str(error)) from None
    except OSError as error:
        cause=getattr(error,"reason",error)
        if isinstance(cause,PermissionError):
            reason="This server was denied permission to connect to the API."
        elif isinstance(cause,socket.gaierror):
            reason="This server could not resolve the API hostname."
        elif isinstance(cause,TimeoutError):
            reason="The API connection timed out."
        else:
            reason="This server could not reach the API."
        raise ModelFailure(reason) from None
    except http.client.HTTPException:
        raise ModelFailure("The API connection dropped before the answer arrived.") from None
    except sqlite3.Error:
        raise ModelFailure("Local usage storage was busy. Try again.") from None
    except (KeyError,IndexError,ValueError,TypeError,AttributeError):
        raise ModelOutputFailure("The API returned no usable output for this task.") from None


def search(code, query, refresh=False):
    if code=="default":
        return p.search(query,refresh)
    label, env_key = SEARCH[code]
    manual = "https://www.google.com/search?"+urlencode({"q":query})
    limit = "One search index and a bounded result set."
    def lookup():
        # Key 1 first; a limit, error or bad response on one key moves to the next.
        for index,key in search_keys(code):
            found=attempt(index,key)
            if found: return {**found,"key_slot":index}
        return p.evidence("Provider unavailable",label,"No usable search response. Check configuration, quota and network.",
                          limit,manual,links=[])
    def attempt(index,key):
        slot=f"{code}/key/{index}"
        try:
            if code=="serper":
                data=p.get_json("https://google.serper.dev/search",headers={"X-API-KEY":key},body={"q":query,"num":5},
                                timeout=12,slot=slot,scope=slot)
                rows=data["organic"]
            elif code=="tavily":
                data=p.get_json("https://api.tavily.com/search",headers={"Authorization":"Bearer "+key},
                                body={"query":query,"search_depth":"basic","max_results":5},timeout=15,slot=slot,scope=slot)
                rows=data["results"]
            elif code=="serpapi":
                data=p.get_json("https://serpapi.com/search.json",{"engine":"google","q":query,"api_key":key,"num":5},
                                timeout=12,slot=slot,scope=slot)
                rows=data["organic_results"]
            else:
                data=p.get_json("https://www.searchapi.io/api/v1/search",{"engine":"google","q":query},
                                {"Authorization":"Bearer "+key},timeout=20,slot=slot,scope=slot)
                rows=data["organic_results"]
            if not isinstance(rows,list):
                raise ValueError()
            links=[]
            for row in rows[:5]:
                url=row.get("url") if code=="tavily" else row.get("link")
                if p.safe_url(url):
                    links.append({"url":url[:2000],"title":str(row.get("title") or urlsplit(url).hostname)[:240],
                                  "summary":str(row.get("content") or row.get("snippet") or "")[:320]})
            if rows and not links:
                raise ValueError()
            return p.evidence("Results returned" if links else "No conflict found in checked sources",label,
                              f"{len(links)} results for {query}",limit,manual,links=links)
        except HTTPError as exc:
            if exc.code in (401,403): policy.cooldown(slot,default=300)
            elif exc.code==402: policy.cooldown(slot,default=3600)
            return None
        except (OSError,ValueError,KeyError,TypeError,AttributeError,http.client.HTTPException,sqlite3.Error):
            return None
    return p.cached(label,query,3600,lookup,refresh)


def vocabulary(seed):
    """English-word associations and a definition of the seed; never infer a coined name's origin."""
    term=seed.strip().casefold()
    if not re.fullmatch("[a-z][a-z -]{0,59}",term):
        return [],[]
    assoc_url="https://api.datamuse.com/words?"+urlencode({"ml":term,"max":8})
    def related():
        data=p.get_json("https://api.datamuse.com/words",{"ml":term,"max":8})
        if not isinstance(data,list): raise ValueError()
        words=[r["word"] for r in data if isinstance(r,dict) and isinstance(r.get("word"),str)
               and re.fullmatch("[a-zA-Z]{2,18}",r["word"])][:8]
        return p.evidence("Results returned" if words else "No entries","Datamuse",", ".join(words) or "No related roots.",
                          "Semantic associations for the English seed.",assoc_url,words=words)
    dictionary_url="https://api.dictionaryapi.dev/api/v2/entries/en/"+quote(term,safe="")
    def definition():
        try:
            data=p.get_json(dictionary_url)
        except HTTPError as err:
            if err.code==404:
                return p.evidence("No entries","Free Dictionary API","No dictionary entry for "+term+".","English seed only.",dictionary_url)
            raise
        meaning=next(d["definition"] for entry in data for m in entry["meanings"] for d in m["definitions"]
                     if isinstance(d.get("definition"),str) and d["definition"].strip())
        return p.evidence("Results returned","Free Dictionary API",term+" — "+meaning[:450],"Definition applies to the seed word.",dictionary_url)
    sources=[]
    for provider,link,fn in [("Datamuse",assoc_url,related),("Free Dictionary API",dictionary_url,definition)]:
        def lookup():
            try: return fn()
            except (OSError,ValueError,KeyError,TypeError,StopIteration,AttributeError):
                return p.evidence("Provider unavailable",provider,"Word lookup unavailable.","English seed only.",link)
        sources.append(p.cached(provider,term,86400,lookup))
    return sources[0].get("words",[]),sources


def public_article(url):
    """Only public HTTPS sources from the selected search adapter may reach Reader."""
    try:
        parts=urlsplit(url)
        if (not p.safe_url(url) or parts.scheme!="https" or parts.port not in (443,None)
                or not parts.hostname or "." not in parts.hostname or parts.fragment or len(url)>2000):
            return False
        addresses=socket.getaddrinfo(parts.hostname,443,type=socket.SOCK_STREAM)
        return bool(addresses) and all(ipaddress.ip_address(a[4][0]).is_global for a in addresses)
    except (OSError,ValueError,TypeError):
        return False


def read_source(url):
    limit="Excerpt from one public search result. Website text is untrusted evidence."
    def lookup():
        try:
            key=os.getenv("JINA_API_KEY","")
            parts=urlsplit(url)
            trusted_article=(parts.hostname=="en.wikipedia.org" and parts.path.startswith("/wiki/") or
                             parts.hostname=="play.google.com" and parts.path=="/store/apps/details")
            if not key or not trusted_article or not public_article(url):
                raise ValueError()
            data=p.get_json("https://r.jina.ai/"+url,headers={"Authorization":"Bearer "+key},timeout=15)
            article=data["data"]
            if not isinstance(article["content"],str) or not article["content"].strip():
                raise ValueError()
            return p.evidence("Results returned","Jina Reader",article["content"].strip()[:600],limit,url)
        except (OSError,ValueError,TypeError,KeyError):
            return p.evidence("Provider unavailable","Jina Reader","Could not read this public source.",limit,url)
    return p.cached("Jina Reader",url,21600,lookup)
