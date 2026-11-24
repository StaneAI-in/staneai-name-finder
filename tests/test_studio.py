import json
import os
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError
from unittest.mock import patch

from backend import integrations, naming, policy, providers, studio, workflow


class StudioTests(unittest.TestCase):
    def setUp(self):
        tmp=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(policy,"USAGE",tmp/"usage.sqlite"))
        self.enterContext(patch.object(policy,"ACCOUNT_SETTINGS",tmp/"accounts.sqlite"))
        self.enterContext(patch.object(studio,"DB",tmp/"picks.sqlite"))
        self.enterContext(patch.object(studio,"boards",{}))
        self.enterContext(patch.object(policy,"cooldowns",{}))
        self.enterContext(patch.dict(os.environ,{"GEMINI_API_KEY":"one","GEMINI_KEY_2_API_KEY":"two",
            "HARD_CAPPED_FREE_PROVIDERS":"gemini"},clear=True))

    def test_free_account_setting_persists_and_is_reversible(self):
        self.assertFalse(policy.allowed("groq"))
        policy.set_confirmation("groq",True)
        self.assertEqual(policy.confirmed_accounts(),{"groq"})
        self.assertTrue(policy.allowed("groq"))
        policy.set_confirmation("groq",False)
        self.assertFalse(policy.allowed("groq"))
        with self.assertRaises(ValueError): policy.set_confirmation("other",True)

    def test_key_budget_and_provider_budget_are_atomic(self):
        url=integrations.ENGINES["gemini"][2]
        with patch.dict(os.environ,{"DAILY_REQUESTS_PER_MODEL_KEY":"1","DAILY_PROVIDER_REQUESTS":"2"}), \
             patch.object(providers,"build_opener") as client:
            client.return_value.open.return_value.__enter__.return_value.read.return_value=b"{}"
            trace={}
            for expected in [1,2]:
                integrations.model_request("gemini",url,{},trace)
                self.assertEqual(trace["key_slot"],expected)
            with self.assertRaisesRegex(policy.ProviderLimit,"budget"):
                integrations.model_request("gemini",url,{},trace)
            self.assertEqual(client.return_value.open.call_count,2)

    def test_shared_quota_and_independent_group_failover(self):
        def throttled():
            return HTTPError("https://example.org",429,"limited",{"Retry-After":"120"},BytesIO(b"{}"))
        with patch.object(providers,"get_json",side_effect=throttled()) as remote:
            with self.assertRaises(HTTPError):integrations.model_request("gemini","",{},None)
            self.assertEqual(remote.call_count,1)
        with patch.dict(os.environ,{"GEMINI_KEY_2_QUOTA_GROUP":"other-project"}), \
             patch.object(providers,"get_json",side_effect=[throttled(),{}]) as remote:
            trace={}
            integrations.model_request("gemini","",{},trace)
            self.assertEqual(trace["key_slot"],2)
            self.assertEqual([e["key_slot"] for e in trace["key_events"]],[1])
            self.assertEqual(remote.call_count,2)

    def test_invalid_key_uses_spare_but_duplicate_key_is_skipped(self):
        with patch.dict(os.environ,{"GEMINI_KEY_3_API_KEY":"two"}), \
             patch.object(providers,"get_json",side_effect=[HTTPError("",401,"",{},None),{}]):
            self.assertEqual(len(integrations.key_slots("gemini")),2)
            trace={}
            integrations.model_request("gemini","",{},trace)
            self.assertEqual(trace["key_slot"],2)
            self.assertEqual([e["key_slot"] for e in trace["key_events"]],[1])

    def test_provider_429_advances_through_four_slots_then_other_providers(self):
        engines=("gemini","groq","openrouter")
        settings={"HARD_CAPPED_FREE_PROVIDERS":"gemini,groq"}
        for engine in engines:
            for slot in range(1,5):
                prefix=engine.upper()
                variable=f"{prefix}_API_KEY" if slot==1 else f"{prefix}_KEY_{slot}_API_KEY"
                settings[variable]=f"fixture-{engine}-{slot}"
                settings[f"{prefix}_KEY_{slot}_QUOTA_GROUP"]=f"group-{slot}"
        candidate={"name":"Ladle Lane","category":"Metaphor","meaning":"A homely meal."}
        body=json.dumps({"choices":[{"finish_reason":"stop","message":{"content":json.dumps({"candidates":[candidate]})}}]}).encode()
        calls=[]
        working=None
        def respond(request,timeout):
            _,provider,index=request.get_header("Authorization").split("-")
            slot=int(index)
            calls.append((provider,slot))
            if (provider,slot)==working: return BytesIO(body)
            raise HTTPError(request.full_url,429,"limited",{"Retry-After":"120"},BytesIO(b"{}"))
        def generate(order):
            return workflow.Router(threading.Event()).generate_names(order,"Give brief meanings.",{"brief":"Coffee"},2)
        with patch.dict(os.environ,settings),patch.object(providers,"build_opener") as client:
            client.return_value.open.side_effect=respond
            for provider in engines:
                with self.subTest(provider=provider):
                    policy.cooldowns.clear()
                    calls.clear()
                    working=(provider,4)
                    rows,usage=generate([provider])
                    self.assertEqual(calls,[(provider,i) for i in range(1,5)])
                    self.assertEqual([(n["name_source"],n["key_slot"]) for n in rows],[working])
                    self.assertEqual([e["key_slot"] for e in usage["key_events"]],[1,2,3])
                    calls.clear()
                    generate([provider])
                    self.assertEqual(calls,[working])
            policy.cooldowns.clear()
            calls.clear()
            working=("groq",1)
            rows,usage=generate(engines)
        self.assertEqual(calls,[("gemini",i) for i in range(1,5)]+[working])
        self.assertEqual(rows,[{**candidate,"name_source":"groq","key_slot":1}])
        self.assertEqual(usage["failures"][0]["provider"],"gemini")
        self.assertNotIn("fixture-",json.dumps(usage))

    def test_free_model_uses_provider_quota_until_an_explicit_local_cap(self):
        url=integrations.ENGINES["gemini"][2]
        with patch.object(providers,"build_opener") as client:
            client.return_value.open.return_value.__enter__.return_value.read.return_value=b"{}"
            integrations.model_request("gemini",url,{},None)
            with closing(sqlite3.connect(policy.USAGE)) as db, db:
                db.execute("UPDATE usage SET requests=120")
            trace={}
            integrations.model_request("gemini",url,{},trace)
            self.assertEqual(trace["key_slot"],1)
            with patch.dict(os.environ,{"DAILY_PROVIDER_REQUESTS":"100"}),self.assertRaises(policy.ProviderLimit):
                integrations.model_request("gemini",url,{},None)
            self.assertEqual(client.return_value.open.call_count,2)

    def test_failed_refresh_clears_visible_rows_and_keeps_bucket_history(self):
        brief=workflow.prepare({"brief":"Coffee to go"})
        board=dict(brief=brief,seen={},commit=threading.Lock(),tabs={"market":{"names":[]}})
        candidate={"name":"Kettle Lane","category":"Metaphor","meaning":"A coffee stop."}
        def generate(code,instructions,content,target,trace):
            trace["key_slot"]=2
            return [candidate]
        with patch.object(workflow,"cloud_order",return_value=["groq"]), \
             patch.object(studio,"context_for",return_value=([],[])), \
             patch.object(integrations,"generate",side_effect=generate) as model, \
             patch.object(naming,"local_pool",side_effect=AssertionError("Unexpected local generation")):
            studio.run_tab(board,"market")
            tab=board["tabs"]["market"]
            self.assertEqual([row["key_slot"] for row in tab["names"]],[2])
            model.side_effect=integrations.ModelFailure("Rate limit reached.")
            studio.run_tab(board,"market")
            self.assertEqual((tab["state"],tab["names"],tab["usage"]["model"]),("error",[],None))
            self.assertIn("Rate limit reached",tab["message"])
            self.assertIn(naming.norm(candidate["name"]),board["seen"])

    def test_recipe_routes_include_their_actual_context(self):
        brief=workflow.prepare({"brief":"Coffee and tea"})
        configured={k:True for k in integrations.configured()}
        evidence=providers.evidence("Results returned","Test","Coffee","sample","https://en.wikipedia.org/wiki/Coffee",
                                    links=[{"title":"Coffee shops"}])
        def generate(model,ins,content,n,trace):
            self.assertTrue(json.loads(content)["references"])
            trace["key_slot"]=2
            return [{"name":"Beanel","category":"Blend","meaning":"Fresh coffee"}]
        with patch.object(workflow,"cloud_order",return_value=["openrouter","groq","gemini"]), \
             patch.object(integrations,"configured",return_value=configured),patch.object(policy,"allowed",return_value=True), \
             patch.object(integrations,"generate",side_effect=generate),patch.object(integrations,"search",return_value=evidence) as search, \
             patch.object(integrations,"vocabulary",return_value=(["latte"],[evidence])), \
             patch.object(workflow,"wiki_reference",return_value=evidence),patch.object(integrations,"read_source",return_value=evidence) as reader:
            for code,(_,expected,_,_,_) in studio.RECIPES.items():
                pool,_,usage=studio.candidate_pool(brief,code,[])
                self.assertEqual(usage["model"],expected)
                self.assertEqual(usage["key_slot"],2)
                self.assertEqual(pool[0]["name_source"],expected)
            self.assertEqual([call.args[0] for call in search.call_args_list],["serper","tavily","searchapi"])
            reader.assert_called_once_with("https://en.wikipedia.org/wiki/Coffee")

    def test_bucket_survives_board_expiry_duplicates_and_stale_updates(self):
        name="Rasoi-Sa"
        key=naming.norm(name)
        studio.boards["x"]={"seen":{key:{"id":key,"name":name,"tab":"story","meaning":"Food"}},
                            "brief":workflow.prepare({"brief":"Home food"})}
        add={"board":"x","name":name,"stage":1}
        studio.update_selection(add)
        studio.update_selection({"name":name,"from":1,"stage":2})
        studio.update_selection(add)
        studio.boards.clear()
        studio.update_selection({"name":name,"from":2,"stage":3})
        studio.update_selection({"name":name,"from":1,"stage":0})
        self.assertEqual([(r["id"],r["stage"]) for r in studio.selections()],[(key,3)])
        self.assertEqual(studio.selected_brief(key)[1]["brief"],"Home food")
        with self.assertRaises(ValueError): studio.update_selection({"name":name,"from":3,"stage":0})
