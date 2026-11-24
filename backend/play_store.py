"""Screen app display names against one country storefront."""
import os
import re
import unicodedata
from urllib.parse import parse_qs, urlencode, urlsplit

from . import providers as p

SOURCE = "Google Play"
ORIGIN = "https://play.google.com"
LIMIT = "First-page app titles in the selected storefront, using English display titles. Regional or unlisted apps may be missed."


def title_key(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def match_type(name, title):
    if title_key(name) == title_key(title):
        return "Same title"
    def compact(text):
        return "".join(c for c in title_key(text) if c.isalnum() or unicodedata.category(c).startswith("M"))
    candidate = compact(name)
    # A branding subtitle or joined spelling is evidence for a human review.
    prefix = re.split(r"\s*[:|–—]\s*|\s+-\s+", title, maxsplit=1)[0]
    if candidate and candidate in (compact(title), compact(prefix)):
        return "Similar title"
    return None


def app_link(raw, country):
    parts = urlsplit(raw)
    if parts.scheme != "https" or parts.netloc != "play.google.com" or parts.path != "/store/apps/details":
        return None
    package = parse_qs(parts.query).get("id", [""])[0]
    if not re.fullmatch(r"[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+", package):
        return None
    return ORIGIN + "/store/apps/details?" + urlencode({"id":package,"gl":country,"hl":"en"})


def parse_listings(data, country):
    if not isinstance(data, dict) or data.get("error") or data.get("search_metadata", {}).get("status") != "Success":
        raise ValueError("Incomplete search")
    rows = []
    if "app_highlight" in data:
        rows.append(data["app_highlight"])
    organic = data.get("organic_results", [])
    if not isinstance(organic, list):
        raise ValueError("Unknown response format")
    for section in organic:
        if isinstance(section,dict) and isinstance(section.get("items"),list):
            rows.extend(section["items"])
        else:
            rows.append(section)
    if not rows and "organic_results" not in data:
        raise ValueError("No app listing section")
    listings = {}
    for row in rows:
        if not isinstance(row,dict) or not isinstance(row.get("title"),str) or not row["title"].strip():
            raise ValueError("Missing listing title")
        raw=row.get("link")
        url=app_link(raw,country) if isinstance(raw,str) else None
        if not url:
            raise ValueError("Missing listing URL")
        listings[url] = {"url":url, "title":row["title"].strip()[:300]}
    return list(listings.values())


def check(name, country, online, web_links=(), refresh=False):
    country=country.upper()
    search_url=ORIGIN+"/store/search?"+urlencode(dict(q=name,c="apps",gl=country,hl="en"))

    def result(status, text, **extra):
        return p.evidence(status,SOURCE,text,LIMIT,search_url,country=country,**extra)

    def matches(listings):
        found=[]
        for item in listings:
            kind=match_type(name,item["title"])
            if kind:
                found.append({**item,"match":kind})
        return sorted(found,key=lambda m:m["match"]!="Same title")

    def conflict(found, via):
        return result("Potential conflict",f'{found[0]["match"]} found via {via}: {found[0]["title"]}.',
                      label=found[0]["match"]+" found",links=found)

    if not online:
        return result("Not checked","Enable online research or open the Play Store search.",label="Not checked",links=[])

    api_key=os.getenv("SERPAPI_API_KEY","").strip()
    if api_key and p.policy.allowed("serpapi"):
        def lookup():
            try:
                data=p.get_json("https://serpapi.com/search.json",
                                dict(engine="google_play",store="apps",q=name,gl=country.lower(),hl="en",api_key=api_key),timeout=20)
                listings=parse_listings(data,country)
                found=matches(listings)
                if found:
                    return conflict(found,"SerpApi")
                return result("No conflict found in checked sources",
                              f"No matching title among {len(listings)} returned app listings.",
                              label="No match in checked results",links=[])
            except (OSError,ValueError,TypeError,AttributeError):
                return result("Provider unavailable","Play Store lookup failed. Open the store search to review.",
                              label="Search unavailable",links=[])
        checked=p.cached("serpapi-google-play",country+"|"+title_key(name),3600,lookup,refresh)
        if checked["status"]!="Provider unavailable":
            return checked
    else:
        message=("The account's free search limit is unverified. Open the storefront to check." if api_key else
                 "Add SERPAPI_API_KEY for an automatic storefront search, or open Google Play.")
        checked=result("Manual verification required",message,
                       label="Manual check needed",links=[])

    # An already-returned web result can establish a listing even without storefront access.
    indexed=[]
    for item in web_links:
        url=app_link(item["url"],country)
        if url:
            title=re.sub(r"\s*[-–—|]\s*(?:Apps on Google Play|Google Play)\s*$","",item["title"],flags=re.I)
            indexed.append(dict(url=url,title=title))
    found=matches(indexed)
    if found:
        hit=conflict(found,"a web-indexed Google Play listing")
        hit["limitation"]="This indexed listing may be outdated. Confirm its current title and regional availability on Google Play."
        return hit
    return checked

