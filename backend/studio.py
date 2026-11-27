"""Five independent naming batches and the single-owner selection buckets."""
import http.client
import json
import re
import secrets
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

from . import integrations as api, naming, policy, providers, workflow
from .config import DATA


RECIPES = {
    "wordplay": ("Wordplay", "gemini", "Datamuse",
        "Wordplay. Build catchy portmanteaus, rhymes, alliteration and clever twists of spelling. "
        "Blend the related words in the references with the sound of the brief into one fresh word "
        "where both parts are still recognisable.", "playful"),
    "market": ("Market", "groq", "Serper",
        "Market-smart. The references are existing brands in this market: stand apart from them. "
        "Hint at the customer's outcome or emotion (speed, comfort, trust, delight) without putting the brief's "
        "product-category or audience words inside the name.", "benefit"),
    "discovery": ("Discovery", "openrouter", "Tavily",
        "Discovery. Use bold, unexpected metaphors from nature, science, craft, music or mythology. "
        "The link to the business should click after one sentence of explanation.", "metaphor"),
    "minimal": ("Minimal", "gemini", "SearchApi",
        "Minimal. One word, 4-7 letters, at most two syllables. Prefer invented or subtly altered spellings "
        "over plain dictionary words, and never echo an existing famous brand.", "short"),
    "story": ("Story", "groq", "Jina Reader",
        "Story. Draw on Indian culture, history, languages and the reference article to find a name "
        "with a story behind it. Hindi, Sanskrit or regional roots are welcome if easy to say globally.", "heritage"),
}
DB = DATA / "selections.sqlite"
boards = {}
lock = threading.RLock()
workers = ThreadPoolExecutor(max_workers=5, thread_name_prefix="name-tab")


def recipes():
    return [dict(id=code,label=label,model=model,research=research) for code,(label,model,research,_,_) in RECIPES.items()]


def context_for(code, brief, profile):
    keywords=[workflow.scrub(word) for word in profile["keywords"]]
    seed=next((w for w in keywords if re.fullmatch("[a-zA-Z]{3,24}",w)), "")
    if code=="wordplay":
        words,evidence=api.vocabulary(seed) if seed else ([],[])
        return words, evidence
    if code=="story":
        if not seed: return [],[]
        wiki=workflow.wiki_reference(seed)
        evidence=[wiki]
        if wiki["status"]=="Results returned" and api.configured()["reader"] and policy.allowed("jina"):
            article="https://en.wikipedia.org/wiki/"+quote(wiki["summary"].replace(" ","_"),safe="")
            evidence.append(api.read_source(article))
        return [e["summary"] for e in evidence if e["status"]=="Results returned"], evidence
    provider={"market":"serper","discovery":"tavily","minimal":"searchapi"}[code]
    query=workflow.scrub(" ".join([profile["industry"],profile["market"],*keywords[:3],"brands"]))
    # The tab's own search service goes first. If it is down, another eligible service answers.
    order=[provider] if api.configured()[provider] and policy.allowed(provider) else []
    order+=[s for s in workflow.search_order() if s!=provider]
    evidence=[]
    for service in order[:3]:
        try:
            if service in api.SEARCH: found=api.search(service,query)
            elif service=="searxng": found=workflow.searx_search(query,False)
            else: found=p_search(query,service)
        except (OSError,ValueError,KeyError,TypeError,sqlite3.Error,http.client.HTTPException):
            # A down or misconfigured service must not end the batch: record it and try the next one.
            found=providers.evidence("Provider unavailable",service,"Search did not return usable evidence.",
                                     "This service could not be reached.","",links=[])
        evidence.append(found)
        if found["status"]!="Provider unavailable": break
    links=evidence[-1].get("links",[]) if evidence else []
    return [row["title"] for row in links[:5]],evidence


def p_search(query,engine):
    return providers.search(query,engine=engine)


def candidate_pool(brief,code,previous):
    _,preferred,_,direction,_=RECIPES[code]
    profile=naming.analyze(brief)
    models=workflow.cloud_order()
    cues,evidence=context_for(code,brief,profile) if models else ([],[])
    if code=="wordplay": profile["roots"].extend(cues)
    order=list(dict.fromkeys(([preferred] if preferred in models else [])+models))
    router=workflow.Router(threading.Event())
    payload=dict(brief=workflow.compact_brief(brief),references=cues,
                 avoid=[workflow.scrub(n) for n in (brief["rejected"]+previous)[-35:]])
    pool,usage=router.generate_names(order,workflow.naming_instructions(direction),payload,25)
    if models and preferred not in models:
        usage["failures"].insert(0,dict(provider=preferred,reason="Check the key, model and free-tier settings in API connections."))
    return pool,profile,{**usage,"research":evidence}


def snapshot(board):
    return dict(id=board["id"],brief=board["brief"]["brief"],tabs={k:dict(v) for k,v in board["tabs"].items()})


def run_tab(board,code):
    try:
        with lock:
            previous=[row["name"] for row in board["seen"].values()]
        brief=board["brief"]
        pool,profile,usage=candidate_pool(brief,code,previous)
        if not usage["model"]:
            with lock:
                board["tabs"][code].update(state="error",names=[],usage=usage,message=workflow.naming_error(usage["failures"]))
            return
        # Commit under the per-board lock so simultaneous batches cannot display the same name.
        with board["commit"]:
            with lock: shown=[row["name"] for row in board["seen"].values()]
            # Skip exact repeats and near-duplicates (Maika / Maikaa) of names other tabs already show.
            choices=naming.rank(pool,brief,profile,preferred_source=usage["model"],similar_to=shown)[:10]
            rows=[{k:r[k] for k in ("name","category","meaning","name_source","key_slot","score") if k in r} for r in choices]
            for row in rows: row["id"]=naming.norm(row["name"])
            message="" if len(rows)==10 else f"{len(rows)} fresh names met these preferences."
            with lock:
                tab=board["tabs"][code]
                tab.update(state="ready" if rows else "empty",names=rows,message=message,usage=usage)
                board["seen"].update({naming.norm(r["name"]):{**r,"tab":code} for r in rows})
    except Exception:
        with lock: board["tabs"][code].update(state="error",names=[],usage=None,message="This batch could not finish. Refresh this tab to retry.")


def open_board(data):
    brief=workflow.prepare(data)
    with lock:
        now=time.monotonic()
        idle=[key for key,b in boards.items() if all(t["state"]!="loading" for t in b["tabs"].values())]
        for key in idle:
            if len(boards)>=12 or now-boards[key]["created"]>86400: del boards[key]
        active=sum(t["state"]=="loading" for b in boards.values() for t in b["tabs"].values())
        if active>5: raise OverflowError()
        ident=secrets.token_urlsafe(18)
        board=dict(id=ident,brief=brief,created=now,commit=threading.Lock(),seen={},
                   tabs={c:dict(state="loading",names=[],message="",usage=None) for c in RECIPES})
        boards[ident]=board
        for code in RECIPES: workers.submit(run_tab,board,code)
        return snapshot(board)


def get_board(ident,refresh=None):
    with lock:
        board=boards.get(ident)
        if not board: raise KeyError("Search expired.")
        if refresh is not None:
            if refresh not in RECIPES: raise ValueError("Unknown tab.")
            tab=board["tabs"][refresh]
            if tab["state"]!="loading":
                tab.update(state="loading",message="")
                workers.submit(run_tab,board,refresh)
        return snapshot(board)


def selection_db():
    DB.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(DB,timeout=8)
    db.execute("""CREATE TABLE IF NOT EXISTS picks (
        id TEXT PRIMARY KEY, stage INTEGER NOT NULL, row TEXT NOT NULL, brief TEXT NOT NULL)""")
    return db


def selections():
    db=selection_db()
    try:
        return [{**json.loads(row),"id":k,"stage":s} for k,s,row in db.execute(
            "SELECT id,stage,row FROM picks ORDER BY rowid DESC")]
    finally: db.close()


def update_selection(data):
    key=data.get("name")
    if not isinstance(key,str) or not 1<=len(key)<=120: raise ValueError("Invalid candidate.")
    key=naming.norm(key)
    stage=data.get("stage")
    if type(stage) is not int or stage not in range(4): raise ValueError("Invalid bucket.")
    db=selection_db()
    try:
        with db:
            if "board" in data:
                if stage!=1: raise ValueError("Select a candidate into your first bucket.")
                with lock:
                    board=boards.get(data["board"])
                    if not board or key not in board["seen"]: raise KeyError("Search or candidate expired.")
                    row=board["seen"][key]
                    brief=board["brief"]
                db.execute("INSERT OR IGNORE INTO picks VALUES(?,1,?,?)",(key,json.dumps(row),json.dumps(brief)))
            else:
                old=data.get("from")
                if type(old) is not int or old not in (1,2,3) or abs(stage-old)!=1:
                    raise ValueError("Move names one bucket at a time.")
                if stage==0: db.execute("DELETE FROM picks WHERE id=? AND stage=?",(key,old))
                else: db.execute("UPDATE picks SET stage=? WHERE id=? AND stage=?",(stage,key,old))
        return {"saved":True}
    finally: db.close()


def selected_brief(key):
    db=selection_db()
    try:
        entry=db.execute("SELECT row,brief FROM picks WHERE id=?",(key,)).fetchone()
        if not entry: raise KeyError("Selection missing.")
        return json.loads(entry[0])["name"],workflow.prepare(json.loads(entry[1]))
    finally: db.close()
