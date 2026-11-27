"""The naming prompt asks for ownable brand names and each tab keeps its own creative direction."""
import json
import threading
import unittest
from unittest.mock import patch

from backend import naming, studio, workflow


class PromptingTests(unittest.TestCase):
    def capture(self, code):
        seen = {}
        def generate(router, order, instructions, payload, count):
            seen.update(instructions=instructions, payload=payload)
            return [], dict(model=None, key_slot=None, key_events=[], failures=[])
        brief = workflow.prepare({"brief": "Ghar jaisa tiffin for busy office teams"})
        with patch.object(workflow.Router, "generate_names", generate), \
             patch.object(workflow, "cloud_order", return_value=["gemini"]), \
             patch.object(studio, "context_for", return_value=(["Dabba Express"], [])):
            _, profile, _ = studio.candidate_pool(brief, code, [])
        return seen, profile

    def test_every_tab_sends_the_shared_naming_rules_and_its_own_direction(self):
        directions = set()
        for code in studio.RECIPES:
            with self.subTest(tab=code):
                seen, _ = self.capture(code)
                text = seen["instructions"]
                for rule in ("ownable", "Hindi", "generic", "domain", "meaning"):
                    self.assertIn(rule, text)
                directions.add(studio.RECIPES[code][3])
                self.assertIn(studio.RECIPES[code][3], text)
        self.assertEqual(len(directions), len(studio.RECIPES))

    def test_tab_mood_words_are_not_pushed_into_names_or_scoring(self):
        seen, profile = self.capture("market")
        self.assertNotIn("style_cues", seen["payload"])
        self.assertNotIn("Guild", json.dumps(seen["payload"]))
        self.assertNotIn("Guild", profile["roots"])

    def test_research_report_uses_the_same_rules(self):
        captured = {}
        def generate(router, order, instructions, payload, count):
            captured["instructions"] = instructions
            return [], dict(model=None, key_slot=None, key_events=[], failures=[])
        from backend import integrations, pipeline
        brief = workflow.prepare({"brief": "Tiffin for office teams"})
        with patch.object(workflow.Router, "generate_names", generate), \
             patch.object(workflow, "cloud_order", return_value=["gemini"]), \
             patch.object(integrations, "vocabulary", return_value=([], [])), \
             patch.object(workflow, "wiki_reference", return_value={}), \
             patch.object(workflow.Router, "search", return_value={"status": "Provider unavailable", "links": []}), \
             self.assertRaises(integrations.ModelFailure):
            pipeline.execute(brief, lambda _: None, threading.Event())
        self.assertIn("ownable", captured["instructions"])

    def test_plain_generic_single_words_are_filtered(self):
        brief = workflow.prepare({"brief": "Tiffin for office teams"})
        profile = naming.analyze(brief)
        pool = [dict(name=n, category="Coined", meaning="x") for n in ("Box", "Zen", "Form", "Nook", "Rasoiva")]
        self.assertEqual([r["name"] for r in naming.rank(pool, brief, profile)], ["Rasoiva"])


class RankingQualityTests(unittest.TestCase):
    def setUp(self):
        self.brief = workflow.prepare({"brief": "Ghar jaisa tiffin for busy office teams"})
        self.profile = naming.analyze(self.brief)

    def test_names_that_copy_brief_words_rank_below_original_ones(self):
        pool = [dict(name="TiffinSync", category="Coined blend", meaning="x"),
                dict(name="Kesarly", category="Coined blend", meaning="x")]
        ranked = [r["name"] for r in naming.rank(pool, self.brief, self.profile)]
        self.assertEqual(ranked, ["Kesarly", "TiffinSync"])

    def test_required_words_are_not_penalised(self):
        brief = workflow.prepare({"brief": "Ghar jaisa tiffin for busy office teams", "required": "Tiffin"})
        pool = [dict(name="TiffinSync", category="Coined blend", meaning="x"),
                dict(name="Tiffinova", category="Coined blend", meaning="x")]
        scores = {r["name"]: r["score"] for r in naming.rank(pool, brief, naming.analyze(brief))}
        self.assertEqual(scores["TiffinSync"], scores["Tiffinova"])

    def test_near_duplicates_of_names_shown_in_other_tabs_are_dropped(self):
        pool = [dict(name=n, category="Coined", meaning="x") for n in ("Maikaa", "Kesarly", "Banyan")]
        ranked = naming.rank(pool, self.brief, self.profile, similar_to=["Maika", "Banyan"])
        self.assertEqual([r["name"] for r in ranked], ["Kesarly"])

    def test_tab_batches_skip_names_close_to_earlier_tabs(self):
        board = dict(brief=self.brief, commit=threading.Lock(), seen={"maika": {"name": "Maika"}},
                     tabs={"story": dict(state="loading", names=[], message="", usage=None)})
        pool = [dict(name="Maikaa", category="Coined", meaning="x", name_source="groq", key_slot=1),
                dict(name="Kesarly", category="Coined", meaning="x", name_source="groq", key_slot=1)]
        usage = dict(model="groq", key_slot=1, key_events=[], failures=[], research=[])
        with patch.object(studio, "candidate_pool", return_value=(pool, self.profile, usage)):
            studio.run_tab(board, "story")
        self.assertEqual([r["name"] for r in board["tabs"]["story"]["names"]], ["Kesarly"])


if __name__ == "__main__":
    unittest.main()
