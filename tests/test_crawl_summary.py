"""The monthly crawl opens a pull request; scripts/crawl_summary.py writes what the owner reads before merging it."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import crawl_summary  # noqa: E402


def venue(vid, name="Pub", category="pub", website="https://pub.example.ch/", snippets=None, types=None, tag_kind=None, **extra):
    v = {
        "id": vid, "name": name, "category": category, "city": "zurich", "website": website,
        "menuCheck": {"checked": True, "foundOnMenu": bool(snippets), "typesFound": types or [], "snippets": snippets or []},
    }
    if tag_kind:
        v["tagCheck"] = {"kind": tag_kind, "text": "x"}
    v.update(extra)
    return v


TAP = ["Guinness on tap 6.50 and Kilkenny on tap 6.00"]
dish = ["Beef braised in Guinness with mash 28.50"]
IPA_ONLY = ["Guinness IPA 5.0% 6.50"]


def doc(*venues):
    return {"stats": {}, "confirmedVenues": list(venues)}


class SummariseTests(unittest.TestCase):
    def test_counts_and_added_and_gone(self):
        old = doc(venue("a", snippets=TAP, types=["Guinness Draught (On Tap)"]), venue("b", snippets=TAP))
        new = doc(venue("a", snippets=TAP, types=["Guinness Draught (On Tap)"]), venue("c", snippets=TAP, types=["Guinness Draught (On Tap)"]))
        s = crawl_summary.summarise(old, new)
        self.assertEqual((s["old_total"], s["new_total"]), (2, 2))
        self.assertEqual([v["id"] for v in s["added"]], ["c"])
        self.assertEqual([v["id"] for v in s["gone"]], ["b"])

    def test_added_says_why_it_is_listed(self):
        new = doc(
            venue("tap", snippets=TAP, types=["Guinness Draught (On Tap)"]),
            venue("cans", snippets=["Guinness 0.33 cans 5.00"], types=["Guinness (Cans / Bottles)"]),
            venue("mention", category="restaurant", snippets=["Guinness vom Fass 0.3l 5.50"], types=["Guinness (mentioned on website)"]),
            venue("osm", snippets=[], tag_kind="osm_tag"),
            venue("name", snippets=[], tag_kind="irish_name"),
        )
        why = {v["id"]: v["why"] for v in crawl_summary.summarise(doc(), new)["added"]}
        self.assertIn("on tap", why["tap"].lower())
        self.assertIn("cans", why["cans"].lower())
        self.assertIn("website", why["mention"].lower())
        self.assertIn("openstreetmap", why["osm"].lower())
        self.assertIn("name", why["name"].lower())

    def test_flags_a_new_venue_whose_only_evidence_is_a_guinness_ipa(self):
        s = crawl_summary.summarise(doc(), doc(venue("ipa", snippets=IPA_ONLY, types=["Guinness (mentioned on website)"])))
        self.assertTrue(any("ipa" in f.lower() for f in s["added"][0]["flags"]))
        self.assertTrue(s["needs_attention"])

    def test_flags_a_new_venue_whose_text_is_only_a_dish(self):
        s = crawl_summary.summarise(doc(), doc(venue("dish", snippets=dish, types=["Guinness (mentioned on website)"])))
        self.assertTrue(s["added"][0]["flags"])
        self.assertTrue(s["needs_attention"])

    def test_flags_a_website_outside_switzerland(self):
        s = crawl_summary.summarise(doc(), doc(venue("de", website="https://www.kneipe.de/", snippets=TAP, types=["Guinness Draught (On Tap)"])))
        self.assertTrue(any(".de" in f for f in s["added"][0]["flags"]))

    def test_swiss_and_generic_domains_are_not_flagged(self):
        new = doc(*[venue(f"v{i}", website=w, snippets=TAP, types=["Guinness Draught (On Tap)"])
                    for i, w in enumerate(["https://a.ch/", "https://www.b.swiss/", "https://c.com/", "https://d.li/", None])])
        s = crawl_summary.summarise(doc(), new)
        self.assertEqual([v["flags"] for v in s["added"]], [[]] * 5)
        self.assertFalse(s["needs_attention"])

    def test_flags_two_listings_that_look_like_the_same_place(self):
        """Flangans / Flanagan's was one pub listed twice: same website, 8 m apart. A chain's separate branches are not duplicates."""
        a = venue("a", name="Wine not?", website="https://wine-not.ch/", snippets=TAP, types=["Guinness Draught (On Tap)"], lat=47.0, lng=8.0)
        b = venue("b", name="Winenot ?", website="https://www.wine-not.ch/", snippets=TAP, types=["Guinness Draught (On Tap)"], lat=47.00005, lng=8.00005)
        s = crawl_summary.summarise(doc(), doc(a, b))
        self.assertTrue(all(any("duplicate" in f.lower() for f in v["flags"]) for v in s["added"]))
        self.assertTrue(s["needs_attention"])
        far = {**b, "lat": 47.2, "lng": 8.4}
        s = crawl_summary.summarise(doc(), doc(a, far))
        self.assertFalse(any(v["flags"] for v in s["added"]))

    def test_a_venue_already_on_main_next_to_a_new_one_is_still_a_possible_duplicate(self):
        a = venue("a", name="Flanagan's", website="https://flanagans.ch/", snippets=TAP, types=["Guinness Draught (On Tap)"], lat=47.0, lng=8.0)
        b = venue("b", name="Flangans", website="https://flanagans.ch/", snippets=TAP, types=["Guinness Draught (On Tap)"], lat=47.00008, lng=8.0)
        s = crawl_summary.summarise(doc(a), doc(a, b))
        self.assertEqual([v["id"] for v in s["added"]], ["b"])
        self.assertTrue(any("duplicate" in f.lower() for f in s["added"][0]["flags"]))

    def test_a_clean_month_needs_no_attention(self):
        old = doc(venue("a", snippets=TAP, types=["Guinness Draught (On Tap)"]))
        new = doc(venue("a", snippets=TAP, types=["Guinness Draught (On Tap)"]), venue("b", snippets=TAP, types=["Guinness Draught (On Tap)"]))
        self.assertFalse(crawl_summary.summarise(old, new)["needs_attention"])

    def test_gone_venue_that_had_weak_evidence_is_a_correct_removal(self):
        """The crawler now ignores dishes; a venue that was only listed for a dish should be gone."""
        old = doc(venue("dish", snippets=dish, types=["Guinness (mentioned on website)"]))
        s = crawl_summary.summarise(old, doc(venue("x", snippets=TAP, types=["Guinness Draught (On Tap)"])))
        self.assertEqual(s["gone"][0]["verdict"], "correct")
        self.assertFalse(s["needs_attention"])

    def test_gone_venue_that_had_good_evidence_probably_was_not_read(self):
        old = doc(venue("tap", snippets=TAP, types=["Guinness Draught (On Tap)"]))
        s = crawl_summary.summarise(old, doc(venue("x", snippets=TAP, types=["Guinness Draught (On Tap)"])))
        self.assertEqual(s["gone"][0]["verdict"], "check")
        self.assertTrue(s["needs_attention"])

    def test_gone_venue_listed_for_an_osm_tag_needs_a_check(self):
        old = doc(venue("osm", snippets=[], tag_kind="osm_tag"))
        s = crawl_summary.summarise(old, doc(venue("x", snippets=TAP)))
        self.assertEqual(s["gone"][0]["verdict"], "check")

    def test_gone_venue_listed_only_for_its_name_is_not_a_worry(self):
        old = doc(venue("name", snippets=[], tag_kind="irish_name"))
        s = crawl_summary.summarise(old, doc(venue("x", snippets=TAP)))
        self.assertEqual(s["gone"][0]["verdict"], "correct")

    def test_carried_over_venues_are_listed_and_not_counted_as_gone_or_added(self):
        old = doc(venue("k", snippets=TAP, types=["Guinness Draught (On Tap)"]))
        new = doc(venue("k", snippets=TAP, types=["Guinness Draught (On Tap)"], carriedOverFrom="2026-11-27T14:29:54+00:00"))
        s = crawl_summary.summarise(old, new)
        self.assertEqual([v["id"] for v in s["carried_over"]], ["k"])
        self.assertEqual((s["added"], s["gone"]), ([], []))

    def test_tolerates_junk(self):
        s = crawl_summary.summarise({}, {"confirmedVenues": [None, "x", {"name": "no id"}, venue("a", snippets=TAP)]})
        self.assertEqual(s["new_total"], 1)
        self.assertEqual(crawl_summary.summarise(None, None)["new_total"], 0)


class RenderTests(unittest.TestCase):
    def test_markdown_has_the_headline_numbers_and_sections(self):
        old = doc(venue("tap", name="Gone Pub", snippets=TAP, types=["Guinness Draught (On Tap)"]))
        new = doc(venue("n", name="New Pub", snippets=TAP, types=["Guinness Draught (On Tap)"]))
        md = crawl_summary.render_markdown(crawl_summary.summarise(old, new))
        self.assertIn("1 → 1", md)
        self.assertIn("New Pub", md)
        self.assertIn("Gone Pub", md)
        self.assertRegex(md, r"(?i)added")
        self.assertRegex(md, r"(?i)no longer found|gone")

    def test_venue_names_cannot_inject_markdown_links_html_or_mentions(self):
        evil = "[x](http://evil) <img src=x onerror=1> @octocat | `code`\nnext line"
        md = crawl_summary.render_markdown(crawl_summary.summarise(doc(), doc(venue("e", name=evil, snippets=TAP, types=["Guinness Draught (On Tap)"]))))
        self.assertNotIn("<img", md)
        self.assertNotIn("](http", md)
        self.assertNotIn("\nnext line", md)
        # the mention only appears inside a code span, which GitHub does not notify
        for line in md.splitlines():
            if "@octocat" in line:
                before = line.split("@octocat")[0]
                self.assertEqual(before.count("`") % 2, 1, line)

    def test_long_lists_are_cut_with_a_count(self):
        new = doc(*[venue(f"v{i}", snippets=TAP, types=["Guinness Draught (On Tap)"]) for i in range(120)])
        md = crawl_summary.render_markdown(crawl_summary.summarise(doc(), new), limit=30)
        self.assertIn("and 90 more", md)
        self.assertLess(len(md), 60000)

    def test_says_when_attention_is_needed(self):
        s = crawl_summary.summarise(doc(venue("tap", snippets=TAP, types=["Guinness Draught (On Tap)"])), doc(venue("x", snippets=TAP)))
        self.assertRegex(crawl_summary.render_markdown(s), r"(?i)check before merging")

    def test_the_warning_only_mentions_what_is_actually_doubtful(self):
        dup_a = venue("a", name="A", website="https://x.ch/", snippets=TAP, types=["Guinness Draught (On Tap)"], lat=47.0, lng=8.0)
        dup_b = {**dup_a, "id": "b", "name": "B"}
        md = crawl_summary.render_markdown(crawl_summary.summarise(doc(), doc(dup_a, dup_b)))
        self.assertIn("added venue", md)
        self.assertNotRegex(md, r"0 removed|removed venue")
        gone = crawl_summary.render_markdown(crawl_summary.summarise(doc(venue("t", snippets=TAP, types=["Guinness Draught (On Tap)"])), doc(venue("x", snippets=TAP, types=["Guinness Draught (On Tap)"]))))
        self.assertIn("removed venue", gone)
        self.assertNotRegex(gone, r"0 added")

    def test_says_when_all_is_clear(self):
        s = crawl_summary.summarise(doc(), doc(venue("x", snippets=TAP, types=["Guinness Draught (On Tap)"])))
        self.assertNotRegex(crawl_summary.render_markdown(s), r"(?i)check before merging")


class CliTests(unittest.TestCase):
    def run_cli(self, old, new, *extra):
        with tempfile.TemporaryDirectory() as d:
            paths = {}
            for key, content in (("old", old), ("new", new)):
                paths[key] = os.path.join(d, key + ".json")
                with open(paths[key], "w") as f:
                    json.dump(content, f)
            out = os.path.join(d, "summary.md")
            gh = os.path.join(d, "gh_output")
            p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "crawl_summary.py"), "--old", paths["old"], "--new", paths["new"],
                                "--out", out, "--github-output", gh, *extra], capture_output=True, text=True)
            def read(path):
                if not os.path.exists(path):
                    return ""
                with open(path) as f:
                    return f.read()

            return p, read(out), read(gh)

    def test_writes_markdown_and_github_outputs(self):
        p, md, gh = self.run_cli(doc(), doc(venue("x", snippets=TAP, types=["Guinness Draught (On Tap)"])))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("Crawl summary", md)
        self.assertIn("draft=false", gh)
        self.assertIn("added=1", gh)

    def test_asks_for_a_draft_pr_when_something_needs_checking(self):
        old = doc(venue("tap", snippets=TAP, types=["Guinness Draught (On Tap)"]))
        p, _md, gh = self.run_cli(old, doc(venue("x", snippets=TAP)))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("draft=true", gh)

    def test_a_missing_old_file_is_not_an_error(self):
        with tempfile.TemporaryDirectory() as d:
            new = os.path.join(d, "new.json")
            with open(new, "w") as f:
                json.dump(doc(venue("x", snippets=TAP)), f)
            p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "crawl_summary.py"), "--old", os.path.join(d, "none.json"), "--new", new, "--out", os.path.join(d, "o.md")],
                               capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)


if __name__ == "__main__":
    unittest.main()
