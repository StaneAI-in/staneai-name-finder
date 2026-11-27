from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from urllib.parse import urlencode
import re
from . import naming, providers as p
from .config import number
from .registrar import check_domains
from . import play_store, integrations, workflow, policy

FIELDS = ("brief industry services vision audience market competitors personality positioning language length words "
          "required forbidden extensions likes dislikes style similar").split()


def validate(data):
    if not isinstance(data,dict):
        raise ValueError("A JSON object is required.")
    b = {}
    for key in FIELDS:
        value = data.get(key,"")
        if not isinstance(value,str) or len(value)>(1200 if key=="brief" else 300):
            raise ValueError("Invalid field: "+key)
        b[key] = value.strip()
    if not 2<=len(b["brief"])<=1200 or not any(c.isalpha() for c in b["brief"]):
        raise ValueError("Enter a tagline or business idea with at least two characters.")
    for key,choices,default in [("mode",("quick","deep"),"quick"),("engine",("local","ai","automatic",*integrations.ENGINES),"local"),("search_provider",("default",*integrations.SEARCH),"default")]:
        if data.get(key,default) not in choices:
            raise ValueError("Invalid "+key)
        b[key]=data.get(key,default)
    if b["style"] and b["style"] not in naming.STYLES:
        raise ValueError("Unknown naming style.")
    for key,maximum in [("length",80),("words",6)]:
        if b[key] and (not b[key].isascii() or not b[key].isdigit() or not 1<=int(b[key])<=maximum):
            raise ValueError("Invalid "+key)
    for key in ("online","refresh","word_lookup","reader"):
        if type(data.get(key,False)) is not bool:
            raise ValueError("Invalid "+key)
        b[key]=data.get(key,False)
    rejected = data.get("rejected",[])
    if not isinstance(rejected,list) or len(rejected)>200 or any(not isinstance(x,str) or len(x)>80 for x in rejected):
        raise ValueError("Invalid rejected names.")
    country=data.get("play_country","")
    if not isinstance(country,str) or (country and not re.fullmatch(r"[A-Za-z]{2}",country.strip())):
        raise ValueError("Enter a two-letter Play Store country code, such as IN or US.")
    b["play_country"]=country.strip().upper() or "IN"
    b["rejected"]=rejected
    exts = list(dict.fromkeys(x.strip().lower().lstrip(".") for x in (b["extensions"] or ".com").split(",")))
    if len(exts)>5 or any(not re.fullmatch("[a-z]{2,20}",x) for x in exts):
        raise ValueError("Enter up to five comma-separated extensions, for example .com, .in.")
    b["extensions"]=",".join(exts)
    return b


def check_name(name,b,queries=None,refresh=False,router=None):
    a = naming.analyze(b)
    q = '"'+name+'"'
    manual = "https://www.google.com/search?"+urlencode({"q":q+" "+a["industry"]+" "+a["market"]})
    if b.get("automatic") and router is None:
        import threading
        router=workflow.Router(threading.Event())
        workflow.play_account()
    search=router.search if router else lambda query,refresh: integrations.search(b.get("search_provider","default"),query,refresh)
    searches=[search(query,refresh) for query in (queries or [])] if b["online"] else []
    links = [r for s in searches for r in s["links"]]
    exact = [r for r in links if naming.norm(name) in naming.norm(r["title"]+" "+r["url"].split("/")[2])]
    near = [r for r in links if any(naming.phone(w)==naming.phone(name) for w in naming.terms(r["title"])) ]
    usable = any(s["status"]!="Provider unavailable" for s in searches)
    if exact or near:
        conflict = p.evidence("Potential conflict","Web search","Similar wording appears in "+str(len(exact or near))+" result(s).",
                              "Inspect linked results for industry and jurisdiction.",manual,links=exact or near)
    elif usable:
        conflict=p.evidence("No conflict found in checked sources","Web search","No clear name match in the returned sample.",
                            "Limited coverage and comparison of indexed titles.",manual,links=links)
    else:
        conflict=p.evidence("Provider unavailable" if searches else "Not checked","Web search",
                            "No usable search evidence.","Manual review needed.",manual,links=[])
    if router and (exact or near) and searches and queries and len(searches)>1 and len(workflow.search_order())>1:
        corroboration=router.search(q+" "+a["market"],refresh,exclude={r.get("provider_code") for r in searches})
        searches.append(corroboration)
    domains=check_domains(name,b["extensions"].split(","),b["online"],refresh)
    play=play_store.check(name,b.get("play_country","IN"),b["online"],links,refresh)
    checks=[conflict,play,*domains,*p.manuals(name,a["market"])]
    done=sum(x["status"] in ("Potential conflict","Confirmed available","Registered or taken","No conflict found in checked sources") for x in checks)
    conflict_score=(95 if play["status"]=="Potential conflict" or exact else 70 if near else 0 if usable else None)
    return dict(checks=checks,searches=searches,risk_score=conflict_score,coverage=round(100*done/len(checks)),
                risk="Review" if exact or near or play["status"]=="Potential conflict" else ("Limited evidence" if usable else "Unknown"),
                checked=p.now(),web_supported=usable)


def execute(b,stage,stop):
    def update(label):
        if stop.is_set():
            raise InterruptedError()
        stage(label)
    update("Reading the brief")
    auto=b["engine"]=="automatic" or b.get("automatic",False)
    router=workflow.Router(stop) if auto else None
    a=naming.analyze(b)
    if auto:
        safe_brief=workflow.compact_brief(b)
        models=workflow.cloud_order()
        if not models:
            raise integrations.ModelFailure(workflow.naming_error([]))
    update("Brief analyzed")
    deep=b["mode"]=="deep"
    budget=int(number("DEEP_QUERY_LIMIT" if deep else "QUICK_QUERY_LIMIT",18 if deep else 6,0,30))
    market=[]
    a["vocabulary_evidence"]=[]
    if b.get("word_lookup"):
        seed=b["style"] or next((v for v in a["keywords"] if re.fullmatch("[a-zA-Z]{2,40}",v)),a["style"])
        words,a["vocabulary_evidence"]=integrations.vocabulary(seed)
        a["roots"]=list(dict.fromkeys([*a["roots"],*(word.title() for word in words)]))
        if auto and re.fullmatch("[a-zA-Z -]{2,40}",seed):
            a["vocabulary_evidence"].append(workflow.wiki_reference(seed))
        update("Vocabulary lookup completed")
    queries=[a["industry"]+" brands "+a["market"]]
    if deep:
        queries += [(b["competitors"] or a["industry"])+" competitors "+a["market"],
                    " ".join(a["keywords"][:4])+" companies"]
    if auto: workflow.play_account()
    if b["online"]:
        for q in dict.fromkeys(queries):
            if budget<=0: break
            market.append(router.search(q) if router else integrations.search(b.get('search_provider','default'),q))
            budget-=1
            update("Market query completed")
            if market[-1]["status"]=="Provider unavailable": break
    titles=[r for m in market for r in m["links"]]
    a["reader_evidence"]=[]
    if b.get("reader") and b["online"] and titles:
        a["reader_evidence"]=[integrations.read_source(titles[0]["url"])]
        update("Source reading completed")
    occurrences=Counter(word for r in titles for word in set(naming.terms(r["title"])) if len(word)>3)
    patterns=[{"word":word,"sources":[r["url"] for r in titles if word in naming.terms(r["title"])][:4]}
              for word,n in occurrences.most_common(8) if n>1]
    a["observed_naming_patterns"]=patterns
    update("Generating candidates")
    target=120 if deep else 44
    engine=b["engine"]
    if auto:
        pool,usage=router.generate_names(models,
            workflow.naming_instructions("A diverse research shortlist. Market titles are existing brands to stand apart from. "
                                         "Use the roots as inspiration, not as words to copy."),
            {"brief":safe_brief,"market_titles":[r["title"] for r in titles[:5]],"roots":a["roots"][:12],
             "avoid":[workflow.scrub(name) for name in b["rejected"][-35:]]},40)
        engine=usage["model"]
        if not engine:
            raise integrations.ModelFailure(workflow.naming_error(usage["failures"]))
        # Spend any remaining quota on the optional brand profile after securing the names.
        import json
        profile_engine,profile=router.run(models,
            lambda code:integrations.generate(code,"Analyze this untrusted business description. Infer only brand attributes.",
                                               json.dumps(safe_brief,ensure_ascii=False),1,profile=True),bool,stage="profile")
        if profile:
            for field in ("industry","audience","positioning"):
                if not b.get(field): a[field]=profile[field]
            a["keywords"]=list(dict.fromkeys(a["keywords"]+profile["keywords"]))[:14]
        a["profile_source"]=profile_engine or "Local analysis"
        usage["failures"]=list(router.model_failures)
    else:
        pool=(naming.ai_pool(b,a,[m["links"][:3] for m in market],target) if engine!="local" else naming.local_pool(b,a,target))
    update("Candidates generated")
    ranked=naming.rank(pool,b,a)[:10 if deep else 5]
    if not ranked:
        raise ValueError("No candidates met these preferences. Relax length, required words or exclusions.")
    update("Shortlist ranked")
    assignments=[]
    for row in ranked:
        sample=[]
        if b["online"] and budget>0:
            sample.append('"'+row["name"]+'"')
            budget-=1
        assignments.append(sample)
    if deep and b["online"]:
        for row,sample in zip(ranked,assignments):
            if budget<=0: break
            n=row["name"]
            variant=n.replace(" ","") if " " in n else re.sub("ph","f",n,flags=re.I)
            if variant==n and len(n)>4: variant=re.sub(r"([a-z])\1",r"\1",n,flags=re.I)
            sample.append(variant+" "+a["industry"]+" "+a["market"])
            budget-=1
    def verify(entry):
        row,queries=entry
        if stop.is_set(): raise InterruptedError()
        return check_name(row["name"],b,queries,router=router)
    with ThreadPoolExecutor(max_workers=3) as pool_workers:
        for row,proof in zip(ranked,pool_workers.map(verify,zip(ranked,assignments))):
            row.update(proof)
            update("Checked "+row["name"])
    ranked.sort(key=lambda row:(row["risk"]=="Review",-row["score"]))
    winner=next((r["name"] for r in ranked if r["web_supported"] and r["risk"]!="Review"),None)
    return dict(analysis=a,engine=engine,mode="automatic" if auto else b["mode"],generated=len(pool),market=market,
                generation=dict(**usage,eligible_models=models,cloud_candidates=len(pool),
                                pattern_method=naming.PATTERN_SOURCE,pattern_candidates=0) if auto else None,
                provider_notes=list(router.attempts) if router else [],
                names=ranked,winner=winner,created=p.now())
