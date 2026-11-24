import os
import unittest
from io import BytesIO
from threading import Event
from unittest.mock import patch
from backend import pipeline as flow, registrar, providers as p


class VerificationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ,{'SERPAPI_API_KEY':''}))

    def test_registrar_results_stay_unknown_on_errors(self):
        reply=b'<ApiResponse Status="OK"><DomainCheckResult Domain="sample.com" ErrorNo="0" Available="true"/><DomainCheckResult Domain="sample.in" ErrorNo="12" Available="false"/></ApiResponse>'
        cfg={"HARD_CAPPED_FREE_PROVIDERS":"namecheap","NAMECHEAP_API_USER":"sample","NAMECHEAP_API_KEY":"test","NAMECHEAP_CLIENT_IP":"192.0.2.1"}
        with patch.dict(os.environ,cfg),patch.object(registrar,"build_opener") as service:
            service.return_value.open.return_value=BytesIO(reply)
            results=registrar.check_domains("sample",["com","in"],True)
            self.assertEqual(["Confirmed available","Provider unavailable"],[r["status"] for r in results])
            self.assertEqual(service.return_value.open.call_count,1)

    def test_all_web_conflicts_prevent_winner(self):
        def respond(q,*args):
            name=q.strip('"')
            return p.evidence("Results returned","Search","Observed","Limited","https://example.org",links=[
                {"title":name,"url":"https://example.org","summary":"Example"}])
        with patch.object(p,"search",side_effect=respond):
            report=flow.execute(flow.validate({"brief":"coffee for commuters","online":True,"extensions":"in"}),lambda _:None,Event())
            self.assertIsNone(report["winner"])
            self.assertTrue(all(r["risk"]=="Review" for r in report["names"]))

    def test_ranked_pick_requires_search_evidence(self):
        result=p.evidence("No conflict found in checked sources","Search","No matches","Limited","https://example.org",links=[])
        with patch.object(p,"search",return_value=result):
            report=flow.execute(flow.validate({"brief":"gentle skincare","online":True,"extensions":"in"}),lambda _:None,Event())
            self.assertIn(report["winner"],[r["name"] for r in report["names"]])
            self.assertTrue(all(any(e["source"]=="IP India" and e["status"]=="Manual verification required"
                for e in r["checks"]) for r in report["names"]))
