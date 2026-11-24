import os
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError, URLError
from unittest.mock import patch
from backend import integrations, naming, pipeline, policy, providers, workflow
from backend.similarity import similarity


class AutomaticWorkflowTests(unittest.TestCase):
    def setUp(self):
        temp=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(policy,"USAGE",Path(temp)/"quota.sqlite"))
        self.enterContext(patch.object(policy,"ACCOUNT_SETTINGS",Path(temp)/"accounts.sqlite"))
        self.enterContext(patch.object(providers,"CACHE",Path(temp)/"cache.sqlite"))
        self.enterContext(patch.object(policy,"cooldowns",{}))
        self.enterContext(patch.object(policy,"verified_until",{}))
        self.enterContext(patch.dict(os.environ,{"FREE_ONLY":"true","HARD_CAPPED_FREE_PROVIDERS":"",
             "ALLOW_PAID_APIS":"true","AUTO_PROVIDER_FALLBACK":"true","SERPAPI_API_KEY":"","DAILY_PROVIDER_REQUESTS":"2"}))

    def test_legacy_controls_do_not_override_server(self):
        b=workflow.prepare({"brief":"Ghar jaisa lunch","engine":"ai","mode":"quick","online":False,"search_provider":"paid"})
        self.assertTrue(b["automatic"] and b["online"])
        self.assertEqual(b["mode"],"deep")
        self.assertTrue(policy.free_only())
        self.assertFalse(policy.allowed("tavily"))

    def test_unknown_pricing_and_paid_model_block_without_http(self):
        with self.assertRaises(OSError):policy.reserve("unknown")
        with self.assertRaises(OSError):policy.reserve("gemini")
        with patch.dict(os.environ,{"GROQ_MODEL":"unpriced-model","GROQ_API_KEY":"test"}),patch.object(providers,"get_json") as remote:
            with self.assertRaisesRegex(ValueError,"allowlist"):integrations.generate("groq","names","test",1)
            remote.assert_not_called()

    def test_quota_and_retry_after(self):
        policy.reserve("openrouter")
        policy.reserve("openrouter")
        with self.assertRaisesRegex(OSError,"budget"):policy.reserve("openrouter")
        with patch.object(providers,"build_opener") as client:
            client.return_value.open.side_effect=HTTPError("https://api.datamuse.com/words",429,"slow",{"Retry-After":"90"},None)
            with self.assertRaises(HTTPError): providers.get_json("https://api.datamuse.com/words")
            with self.assertRaisesRegex(OSError,"cooling"): providers.get_json("https://api.datamuse.com/words")
            self.assertEqual(client.return_value.open.call_count,1)

    def test_fallback_and_cancel(self):
        stop=threading.Event()
        router=workflow.Router(stop)
        hits=[]
        def send(p):
            hits.append(p)
            if p=="first":raise ValueError("malformed")
            return {"ok":True}
        self.assertEqual(router.run(["first","second"],send,bool)[0],"second")
        self.assertEqual(router.run(["first","second"],send,bool)[0],"second")
        self.assertEqual(hits,["first","second","second"])
        stop.set()
        with self.assertRaises(InterruptedError):router.run(["third"],send,bool)

    def test_report_keeps_only_the_api_names_even_for_a_short_batch(self):
        b=workflow.prepare({"brief":"Tiffin for office teams","extensions":"in"})
        def generate(code,ins,content,target,profile=False,trace=None):
            if profile:return {"audience":"Teams","industry":"Food","positioning":"Convenient lunch","keywords":["meal"]}
            trace["key_slot"]=3
            return [{"name":"Ladle Lane","category":"Metaphor","meaning":"A homely meal."}]
        with patch.object(workflow,"cloud_order",return_value=["openrouter"]),patch.object(integrations,"generate",side_effect=generate), \
             patch.object(integrations,"vocabulary",return_value=([],[])),patch.object(workflow,"wiki_reference",return_value={}), \
             patch.object(providers,"search",side_effect=OSError("offline")):
            report=pipeline.execute(b,lambda _:None,threading.Event())
        self.assertEqual(len(report["names"]),1)
        self.assertEqual(report["generated"],1)
        self.assertEqual(report["analysis"]["profile_source"],"openrouter")
        self.assertIsNone(report["winner"])
        self.assertTrue(all(n["risk_score"] is None for n in report["names"]))
        self.assertTrue(report["provider_notes"])
        self.assertEqual([n["name"] for n in report["names"] if n["name_source"]=="openrouter"],["Ladle Lane"])
        self.assertEqual(report["names"][0]["key_slot"],3)
        self.assertEqual(report["generation"]["cloud_candidates"],1)
        self.assertEqual(report["generation"]["pattern_candidates"],0)
        cloud_idea=next(row for row in report["names"] if row["name"]=="Ladle Lane")
        self.assertNotIn("technique",cloud_idea)

    def test_sound_patterns_are_brief_based_attributed_and_filtered(self):
        import random
        ideas=naming.sound_pattern_ideas(["Loom","Rasoi","रसोई"],random.Random(1),10)
        self.assertTrue(ideas)
        self.assertEqual({row["name"] for row in ideas},{"Loomra","Lora","Rasoilo","Ralo"})
        self.assertTrue(all(row["technique"]["project"]=="thorwhalen/brand" for row in ideas))
        self.assertEqual(naming.sound_pattern_ideas(["रसोई","AI"],random.Random(1),10),[])
        b=workflow.prepare({"brief":"Tiffin for office teams","required":"Oak","forbidden":"Dabba"})
        profile=naming.analyze(b)
        pool=naming.local_pool(b,profile,120)
        filtered=naming.rank(pool,b,profile)
        self.assertEqual(len(pool),120)
        self.assertTrue(any(row.get("technique") for row in filtered))
        self.assertTrue(all("Oak" in row["name"] and "dabba" not in row["name"].lower() for row in filtered))

    def test_connection_failure_returns_a_safe_error_without_a_shortlist(self):
        brief=workflow.prepare({"brief":"Office lunches","extensions":"in"})
        error=URLError(PermissionError(13,"private diagnostic"))
        with patch.object(workflow,"cloud_order",return_value=["openrouter"]), \
             patch.dict(os.environ,{"OPENROUTER_API_KEY":"test"}), \
             patch.object(providers,"get_json",side_effect=error), \
             patch.object(naming,"local_pool",side_effect=AssertionError("Unexpected local generation")), \
             self.assertRaisesRegex(integrations.ModelFailure,"OpenRouter.*denied permission") as failure:
            pipeline.execute(brief,lambda _:None,threading.Event())
        self.assertNotIn("private diagnostic",str(failure.exception))

    def test_filtered_cloud_names_are_not_replaced_locally(self):
        brief=workflow.prepare({"brief":"Office lunches","extensions":"in","forbidden":"Melo"})
        def generate(code,instructions,content,target,profile=False,trace=None):
            if profile: raise integrations.ModelOutputFailure("The API returned no usable output for this task.")
            return [{"name":"Melo","category":"Coined","meaning":"A bright tone."}]
        with patch.object(workflow,"cloud_order",return_value=["openrouter"]), \
             patch.object(integrations,"generate",side_effect=generate), \
             patch.object(providers,"get_json",side_effect=OSError()), \
             self.assertRaisesRegex(ValueError,"No candidates met"):
            pipeline.execute(brief,lambda _:None,threading.Event())

    def test_last_model_request_goes_to_names_before_optional_profile(self):
        brief=workflow.prepare({"brief":"Office lunches","extensions":"in"})
        requests=[]
        def generate(code,instructions,content,target,profile=False,trace=None):
            requests.append("profile" if profile else "names")
            if profile: raise integrations.ModelFailure("Daily provider request budget exhausted.")
            trace["key_slot"]=4
            return [{"name":"Ladle Lane","category":"Metaphor","meaning":"A homely meal."}]
        with patch.object(workflow,"cloud_order",return_value=["groq"]), \
             patch.object(integrations,"generate",side_effect=generate), \
             patch.object(providers,"get_json",side_effect=OSError()):
            result=pipeline.execute(brief,lambda _:None,threading.Event())
        self.assertEqual(requests,["names","profile"])
        self.assertEqual([(n["name_source"],n["key_slot"]) for n in result["names"]],[("groq",4)])
        self.assertEqual(result["generation"]["failures"][0]["stage"],"profile")

    def test_normalization_similarity_and_determinism(self):
        self.assertEqual(naming.norm("Ｆoo Bar"),"foobar")
        self.assertEqual(naming.phone("रसोई"),"रसोई")
        self.assertEqual(similarity("abcd","abxd"),.75)
        b=workflow.prepare({"brief":"Ghar jaisa tiffin"})
        a=naming.analyze(b)
        self.assertEqual(naming.local_pool(b,a,120),naming.local_pool(b,a,120))

    def test_loopback_search_http_contract(self):
        with patch.dict(os.environ,{"SEARXNG_BASE_URL":"https://user@example.com"}):
            self.assertEqual(workflow.searx_url(),"")
        with patch.dict(os.environ,{"SEARXNG_BASE_URL":"http://127.0.0.1:8080"}),patch.object(providers,"get_json",return_value={
            "results":[{"url":"https://example.org","title":"Market","content":"Evidence"}]}) as request:
            result=workflow.searx_search("market",False)
            self.assertEqual(request.call_args.args[1]["format"],"json")
            self.assertEqual(result["links"][0]["summary"],"Evidence")
