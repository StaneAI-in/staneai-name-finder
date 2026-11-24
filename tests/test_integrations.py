import json
import os
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch
from backend import integrations as api, pipeline, providers


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.enterContext(patch.object(providers,"CACHE",Path(temp.name)/"c.db"))
        keys={spec[1]:"fixture" for spec in [*api.ENGINES.values(),*api.SEARCH.values()]}
        self.enterContext(patch.dict(os.environ,{**keys,"JINA_API_KEY":"fixture","SERPAPI_API_KEY":""}))

    def test_model_adapters_reach_ranking_without_other_calls(self):
        names=[{"name":"Silken Mile","category":"Metaphorical","meaning":"A soft route."}]
        body={"choices":[{"finish_reason":"stop","message":{"content":json.dumps({"candidates":names})}}]}
        for code,(label,key,url,model) in api.ENGINES.items():
            with self.subTest(engine=code),patch.object(providers,"get_json",return_value=body) as request:
                report=pipeline.execute(pipeline.validate({"brief":"Premium travel","engine":code}),lambda _:None,Event())
                self.assertEqual(report["names"][0]["name"],"Silken Mile")
                self.assertEqual(code,report["engine"])
                self.assertEqual(request.call_count,1)
                self.assertEqual(request.call_args.args[0],url)
                self.assertEqual(request.call_args.kwargs["body"]["model"],os.getenv(code.upper()+"_MODEL") or model)
                self.assertNotIn("fixture",str(report))

    def test_no_paid_router_and_invalid_provider_output(self):
        with patch.dict(os.environ,{"OPENROUTER_MODEL":"company/paid"}),patch.object(providers,"get_json") as remote:
            with self.assertRaisesRegex(ValueError,"free"):
                api.generate("openrouter","Name things","coffee",3)
            remote.assert_not_called()
        for bad in [{"error":"internal"}, {"choices":[{"finish_reason":"length"}]},
                    {"choices":[{"finish_reason":"stop","message":{"content":'{"candidates":[{"name":"X"}]}'}}]}]:
            with patch.object(providers,"get_json",return_value=bad),self.assertRaisesRegex(ValueError,"no usable"):
                api.generate("groq","test","test",2)

    def test_search_adapters_normalization_cache_and_failures(self):
        for code,bucket,urlkey in [("tavily","results","url"),("serper","organic","link"),("searchapi","organic_results","link")]:
            data={bucket:[{urlkey:"https://example.org","title":"Sample","snippet":"A result","content":"A result"}]}
            with self.subTest(service=code),patch.object(providers,"get_json",return_value=data) as remote:
                result=api.search(code,"office lunch")
                self.assertEqual(result["links"][0]["summary"],"A result")
                self.assertEqual(result,api.search(code,"office lunch"))
                self.assertEqual(remote.call_count,1)
                self.assertEqual(api.search(code,"office lunch",True)["status"],"Results returned")
                remote.return_value={"error":"bad key"}
                self.assertEqual(api.search(code,"unknown query")["status"],"Provider unavailable")

    def test_word_enrichment_and_jina_with_real_pipeline(self):
        def provider(url,*args,**kwargs):
            if "datamuse" in url:return [{"word":"velvet"}]
            if "dictionaryapi" in url:return [{"meanings":[{"definitions":[{"definition":"Great comfort."}]}]}]
            if "r.jina.ai" in url:return {"data":{"content":"A published market description."}}
            raise AssertionError(url)
        market=providers.evidence("Results returned","Test","Checked","Bounded","https://example.org",
                                  links=[dict(url="https://en.wikipedia.org/wiki/Textile",title="Market",summary="Source")])
        data={"brief":"Premium textile brand","style":"Luxury","word_lookup":True,"online":True,"reader":True,"extensions":"in"}
        with patch.object(providers,"get_json",side_effect=provider),patch.object(api,"public_article",return_value=True),patch.object(providers,"search",return_value=market):
            report=pipeline.execute(pipeline.validate(data),lambda _:None,Event())
        self.assertIn("Velvet",report["analysis"]["roots"])
        self.assertEqual(2,len(report["analysis"]["vocabulary_evidence"]))
        self.assertIn("published",report["analysis"]["reader_evidence"][0]["summary"])

    def test_reader_restrictions_and_offline_mode(self):
        self.assertFalse(api.public_article("http://example.org/"))
        self.assertFalse(api.public_article("https://127.0.0.1/"))
        self.assertFalse(api.public_article("https://user:pass@example.com/"))
        with patch.object(providers,"get_json",side_effect=AssertionError("unexpected external request")):
            report=pipeline.execute(pipeline.validate({"brief":"Handmade gift shop","reader":True}),lambda _:None,Event())
            self.assertEqual(report["analysis"]["reader_evidence"],[])
            self.assertTrue(report["names"])
