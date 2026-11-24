"""Read-only registrar adapter. A successful response covers only its named domain."""
import os
import re
from urllib.parse import urlencode
from urllib.request import Request, build_opener
from xml.etree import ElementTree as ET
from . import policy
from .providers import NoRedirect, evidence, domain


def check_domains(name, extensions, online, refresh=False):
    account=os.getenv("NAMECHEAP_API_USER")
    enabled=online and policy.allowed('namecheap') and account and os.getenv("NAMECHEAP_API_KEY") and os.getenv("NAMECHEAP_CLIENT_IP")
    if not enabled or not name.isascii():
        return [domain(name,ext,online,refresh) for ext in extensions]
    label=re.sub("[^a-z0-9]","",name.lower())
    if not label:
        return [domain(name,ext,False) for ext in extensions]
    hosts=[label+"."+ext for ext in extensions]
    params=dict(ApiUser=account,UserName=account,ApiKey=os.environ["NAMECHEAP_API_KEY"],
                Command="namecheap.domains.check",ClientIp=os.environ["NAMECHEAP_CLIENT_IP"],DomainList=",".join(hosts))
    states={}
    try:
        policy.reserve("namecheap")
        req=Request("https://api.namecheap.com/xml.response",data=urlencode(params).encode(),method="POST")
        with build_opener(NoRedirect).open(req,timeout=5) as response:
            root=ET.fromstring(response.read(131072))
        if root.get("Status")=="OK":
            for result in root.findall(".//{*}DomainCheckResult"):
                host=result.get("Domain","").lower()
                if host in hosts and result.get("ErrorNo")=="0":
                    states[host]={"true":"Confirmed available","false":"Registered or taken"}.get(result.get("Available","").lower(),"Unknown")
    except (OSError,ET.ParseError,ValueError):
        pass
    return [evidence(states.get(h,"Provider unavailable"),"Namecheap registrar",h,
                     "Registrar observation at the recorded time. Pricing and eligibility may vary.",
                     "https://www.namecheap.com/domains/registration/results/?domain="+h) for h in hosts]
