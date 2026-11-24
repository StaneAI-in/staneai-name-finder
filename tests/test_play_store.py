import os
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch
from backend import pipeline, play_store as store, providers


def listing(title, package="org.example.app"):
    return {"title":title, "link":"https://play.google.com/store/apps/details?id="+package}


def response(**kwargs):
    return {"search_metadata":{"status":"Success"}, **kwargs}


class PlayStoreTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for context in [patch.object(providers,"CACHE",Path(temp.name)/"test.db"),
                        patch.dict(os.environ,{"SERPAPI_API_KEY":"fixture-key","HARD_CAPPED_FREE_PROVIDERS":"serpapi"})]:
            context.start()
            self.addCleanup(context.stop)

    def test_same_title_cached_with_actual_listing(self):
        item=listing("Rasoi Relay")
        payload=response(app_highlight=item,organic_results=[{"items":[item]}])
        with patch.object(providers,"get_json",return_value=payload) as get:
            first=store.check("RASOI RELAY","IN",True)
            second=store.check("rasoi relay","IN",True)
            store.check("rasoi relay","US",True)
            store.check("rasoi relay","IN",True,refresh=True)
            self.assertEqual(get.call_count,3)
            self.assertEqual(get.call_args.args[1]["engine"],"google_play")
        self.assertEqual(first,second)
        self.assertEqual("Same title found",first["label"])
        self.assertEqual(1,len(first["links"]))
        self.assertIn("id=org.example.app",first["links"][0]["url"])
        self.assertNotIn("fixture-key",str(first))

    def test_subtitle_and_unicode(self):
        self.assertEqual("Similar title",store.match_type("Rasoi Relay","RasoiRelay: Daily Lunch"))
        self.assertEqual("Same title",store.match_type("Straße","STRASSE"))
        self.assertIsNone(store.match_type("Go","Google Maps"))

    def test_success_without_conflict_is_scoped(self):
        for sections in [[],[{"items":[listing("Another app")]}]]:
            with patch.object(providers,"get_json",return_value=response(organic_results=sections)):
                row=store.check("New Name","IN",True,refresh=True)
                self.assertEqual("No match in checked results",row["label"])
                self.assertEqual("No conflict found in checked sources",row["status"])

    def test_bad_responses_stay_unknown(self):
        for payload in [{"error":"quota"},response(),response(organic_results=[{"items":[{"title":"A","link":"https://example.com"}]}])]:
            with patch.object(providers,"get_json",return_value=payload):
                self.assertEqual("Provider unavailable",store.check("Sample","IN",True)["status"])
        with patch.object(providers,"get_json",side_effect=TimeoutError()):
            self.assertEqual("Provider unavailable",store.check("Sample","IN",True)["status"])

    def test_no_credentials_or_opt_in(self):
        with patch.dict(os.environ,{"SERPAPI_API_KEY":""}), patch.object(providers,"get_json") as remote:
            self.assertEqual("Not checked",store.check("A B","IN",False)["status"])
            r=store.check("A B","CA",True)
            self.assertEqual("Manual verification required",r["status"])
            self.assertIn("gl=CA",r["url"])
            indexed=[{"url":listing("x")["link"],"title":"A B - Apps on Google Play"}]
            hit=store.check("A B","CA",True,indexed)
            self.assertEqual("Potential conflict",hit["status"])
            self.assertIn("indexed",hit["summary"])
            remote.assert_not_called()

    def test_play_conflicts_remove_winners(self):
        def lookup(base,params,**kwargs):
            return response(app_highlight=listing(params["q"]))
        empty=providers.evidence("No conflict found in checked sources","Web","empty","limited","https://example.com",links=[])
        b=pipeline.validate({"brief":"Coffee blends for office","online":True,"extensions":"in","play_country":"ca"})
        with patch.object(providers,"search",return_value=empty),patch.object(providers,"get_json",side_effect=lookup):
            report=pipeline.execute(b,lambda _:None,Event())
        self.assertIsNone(report["winner"])
        for row in report["names"]:
            self.assertEqual("Review",row["risk"])
            self.assertEqual("CA",row["checks"][1]["country"])
        with self.assertRaises(ValueError):
            pipeline.validate({"brief":"Tiffin","play_country":"123"})

