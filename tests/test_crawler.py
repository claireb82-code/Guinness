"""The website crawler (scripts/crawl_switzerland.py): safe fetching, robots.txt, which sites it reads, Overture websites,
the restaurant/hotel "mention" tier and the check that stops a bad crawl from being published."""

import importlib.util
import json
import os
import tempfile
import unittest
from unittest import mock

import evidence
import guard
import overture
import app_server as app
from tests.helpers import page_server, stop, QuietHandler, serve, make_pdf

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, "scripts", f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


crawler = load_script("crawl_switzerland")
checker = load_script("check_crawl_result")

REAL_FETCH = guard.fetch_page
REAL_FETCH_BYTES = guard.fetch_bytes


def local_fetch(url, **kw):
    """The crawler fetches through guard.fetch_page, which refuses loopback; let it reach the test's local servers."""
    return REAL_FETCH(url, allow_private=True, **kw)


class FetchTests(unittest.TestCase):
    def setUp(self):
        crawler._robots_cache.clear()

    def site(self, routes):
        server, base = page_server(routes)
        self.addCleanup(stop, server)
        patch = mock.patch.object(crawler.guard, "fetch_page", side_effect=local_fetch)
        patch.start()
        self.addCleanup(patch.stop)
        return base

    def test_regression_it_never_fetches_internal_addresses(self):
        """Website addresses come from OpenStreetMap tags anyone can edit: never fetch loopback or cloud-metadata hosts."""
        for url in ("http://127.0.0.1:9/", "http://localhost/", "http://169.254.169.254/latest/meta-data/", "http://10.0.0.5/"):
            with self.subTest(url=url):
                status, reason = crawler.fetch_html(url)
                self.assertIsNone(status)
                self.assertRegex(reason, r"unsafe|not allowed|public|refus", msg=reason)

    def test_reads_a_page_and_respects_robots_txt(self):
        base = self.site({
            "/robots.txt": (200, {"Content-Type": "text/plain"}, b"User-agent: *\nDisallow: /private\n"),
            "/": (200, {}, b"<html>" + b"x" * 60 + b" Guinness on tap 9.50 CHF</html>"),
            "/private": (200, {}, b"<html>" + b"y" * 60 + b"</html>"),
        })
        self.assertEqual(crawler.fetch_html(base + "/")[0], 200)
        status, reason = crawler.fetch_html(base + "/private")
        self.assertEqual((status, reason), (None, "disallowed by robots.txt"))

    def test_a_site_that_bans_this_crawler_is_left_alone(self):
        base = self.site({"/robots.txt": (200, {}, b"User-agent: GuinnessGuide\nDisallow: /\n"), "/": (200, {}, b"<html>" + b"x" * 60 + b"</html>")})
        self.assertEqual(crawler.fetch_html(base + "/"), (None, "disallowed by robots.txt"))

    def test_a_missing_robots_txt_allows_everything_and_is_asked_once_per_host(self):
        hits = []
        server, base = page_server({"/": (200, {}, b"<html>" + b"x" * 60 + b"</html>"), "/a": (200, {}, b"<html>" + b"x" * 60 + b"</html>")}, hits)
        self.addCleanup(stop, server)
        with mock.patch.object(crawler.guard, "fetch_page", side_effect=local_fetch):
            crawler.fetch_html(base + "/")
            crawler.fetch_html(base + "/a")
        self.assertEqual(hits.count("/robots.txt"), 1)

    def test_scan_finds_guinness_follows_a_menu_link_and_skips_social_media(self):
        base = self.site({
            "/": (200, {}, b"<html><body><p>Welcome to our pub. " + b"w" * 40 + b'</p><a href="/drinks">Drinks</a></body></html>'),
            "/drinks": (200, {}, b"<html><body>Draught: Guinness 5dl CHF 9.80, Kilkenny 8.00</body></html>"),
        })
        res = crawler.scan_venue_website({"website": base + "/"})
        self.assertTrue(res["foundOnMenu"])
        self.assertTrue(res["checkedUrl"].endswith("/drinks"))
        self.assertIn("Guinness", " ".join(res["snippets"]))
        social = crawler.scan_venue_website({"website": "https://www.facebook.com/somepub"})
        self.assertEqual((social["reachable"], social["foundOnMenu"]), (False, False))
        self.assertFalse(crawler.scan_venue_website({"website": base + "/nope"})["reachable"])
        self.assertFalse(crawler.scan_venue_website({})["scanned"])


class SelectionTests(unittest.TestCase):
    URLS = [f"u{i}" for i in range(10)]

    def test_default_is_every_pub_and_bar_plus_400(self):
        self.assertEqual(crawler.select_target_urls(self.URLS, 3), self.URLS)  # (only 10 exist: 3 + 400 covers them)
        many = [f"u{i}" for i in range(1000)]
        self.assertEqual(len(crawler.select_target_urls(many, 100)), 500)

    def test_all_reads_every_site_and_max_urls_caps_it(self):
        many = [f"u{i}" for i in range(1000)]
        self.assertEqual(len(crawler.select_target_urls(many, 100, scan_all=True)), 1000)
        self.assertEqual(crawler.select_target_urls(many, 100, scan_all=True, max_urls=7), many[:7])

    def test_command_line(self):
        a = crawler.parse_args(["--all", "--no-overture", "--max-urls", "50"])
        self.assertEqual((a.all, a.no_overture, a.max_urls), (True, True, 50))
        d = crawler.parse_args([])
        self.assertEqual((d.all, d.no_overture, d.max_urls), (False, False, None))


class OvertureFillTests(unittest.TestCase):
    def index(self):
        return overture.Index([
            {"name": "The Old Stand", "lat": 47.3700, "lng": 8.5400, "website": "https://oldstand.example/"},
            {"name": "Pizza Roma", "lat": 47.3800, "lng": 8.5500, "website": "pizza.example"},
            {"name": "Evil", "lat": 47.3900, "lng": 8.5600, "website": "http://127.0.0.1/admin"},
        ])

    def venues(self):
        mk = lambda name, cat, lat, lng, web=None: {"name": name, "category": cat, "lat": lat, "lng": lng, "website": web, "is_pub_or_candidate": cat == "pub"}
        return [mk("Old Stand", "pub", 47.3701, 8.5401), mk("Pizza Roma", "restaurant", 47.3801, 8.5501), mk("Evil", "pub", 47.3901, 8.5601), mk("Has Site", "pub", 47.37, 8.54, "https://x.example")]

    def test_pubs_get_their_overture_website_and_restaurants_only_with_all(self):
        vs = self.venues()
        self.assertEqual(crawler.fill_websites_from_overture(vs, index=self.index()), 1)
        self.assertEqual((vs[0]["website"], vs[0]["website_source"]), ("https://oldstand.example/", "overture"))
        self.assertIsNone(vs[1]["website"])
        vs = self.venues()
        self.assertEqual(crawler.fill_websites_from_overture(vs, index=self.index(), all_categories=True), 2)
        self.assertEqual(vs[1]["website"], crawler.safe_website("pizza.example"))

    def test_an_unsafe_overture_website_is_never_used_and_an_existing_one_is_kept(self):
        vs = self.venues()
        crawler.fill_websites_from_overture(vs, index=self.index(), all_categories=True)
        self.assertIsNone(vs[2]["website"])
        self.assertEqual(vs[3]["website"], "https://x.example")


class OvertureOnlyVenueTests(unittest.TestCase):
    """Venues that Overture Maps lists and OpenStreetMap does not are crawled too."""

    def place(self, **kw):
        base = {"id": "p1", "name": "Dublin Cliff", "category": "bar", "lat": 46.95, "lng": 7.45, "website": "http://www.dublincliff.example/", "phone": "+41 31 000 00 00",
                "address": "Gasse 1, 3011 Bern", "confidence": 0.95}
        base.update(kw)
        return base

    def osm(self, name="Other Bar", lat=47.0, lng=8.0):
        return {"name": name, "has_name": True, "lat": lat, "lng": lng}

    def test_a_new_venue_becomes_a_crawl_record_that_says_it_came_from_overture(self):
        [v] = crawler.overture_only_venues([self.osm()], [self.place()])
        self.assertEqual((v["osm_id"], v["name"], v["category"], v["region"], v["website"], v["website_source"]),
                         ("ov-p1", "Dublin Cliff", "bar", "bern", "http://www.dublincliff.example/", "overture"))
        self.assertEqual(v["city_name"], "3011 Bern")
        self.assertTrue(v["is_pub_or_candidate"])

    def test_a_venue_openstreetmap_already_has_is_not_added_again(self):
        near = self.osm("The Dublin Cliff Bar", 46.9503, 7.4501)  # same place, a few metres away
        self.assertEqual(crawler.overture_only_venues([near], [self.place()]), [])
        far = self.osm("Dublin Cliff", 46.99, 7.45)  # same name, a different place 4 km away
        self.assertEqual(len(crawler.overture_only_venues([far], [self.place()])), 1)

    def test_pubs_and_bars_only_unless_everything_is_read(self):
        places = [self.place(id="a", category="restaurant", name="Rössli"), self.place(id="b", category="hotel", name="Hotel Sonne"), self.place(id="c", category="pub", name="Old Pub")]
        self.assertEqual([v["osm_id"] for v in crawler.overture_only_venues([], places)], ["ov-c"])
        self.assertEqual(sorted(v["osm_id"] for v in crawler.overture_only_venues([], places, all_categories=True)), ["ov-a", "ov-b", "ov-c"])

    def test_weak_unsafe_directory_and_incomplete_entries_are_skipped(self):
        bad = [self.place(id="1", confidence=0.4), self.place(id="2", website="http://127.0.0.1/x"), self.place(id="3", website="https://www.tripadvisor.ch/x"),
               self.place(id="4", name=""), self.place(id="5", website=None), self.place(id="6", lat=None), self.place(id="7", lat=51.5, lng=-0.1)]
        self.assertEqual(crawler.overture_only_venues([], bad), [])

    def test_the_same_place_twice_in_overture_is_added_once(self):
        self.assertEqual(len(crawler.overture_only_venues([], [self.place(id="a"), self.place(id="b")])), 1)

    def test_an_irish_sounding_new_venue_is_flagged_like_one_from_openstreetmap(self):
        [v] = crawler.overture_only_venues([], [self.place(name="Paddy's Irish Pub", category="pub")])
        self.assertTrue(v["osm_is_irish"])


class NotTheBeerTests(unittest.TestCase):
    """Regression (crawl of 2026-11-12): an image file named guinness-pour.jpg made Caesar's Bar "Confirmed", and Kennedy's a
    "Beef & Guinness pie". Neither is evidence that the beer is poured."""

    def found(self, html):
        return crawler.parse_guinness_from_html(html)[0]

    def test_a_dish_or_a_record_is_not_a_serving(self):
        for text in ("Hungry enough to take our Beef & Guinness pie? Come & try", "Guinness Beef Stew CHF 22", "Guinness Chocolate Cake CHF 9", "we attempted the Guinness World Record"):
            self.assertFalse(self.found(f"<p>{text}</p>"), text)
            self.assertTrue(evidence.is_food_mention(text), text)

    def test_regression_a_dish_named_with_hyphens_is_not_a_serving(self):
        """Porter House (crawl of 2026-11-12): a burger topped with "Guinness-Honig-Zwiebelkonfit" was read as Guinness on the menu."""
        text = "Rindfleisch, Tomaten, Rucola, Guinness-Honig-Zwiebelkonfit, Guacamolesauce und einem Schuss Jameson Whiskey Swiss Burger"
        self.assertTrue(evidence.is_food_mention(text))
        self.assertEqual(evidence.website_mention_kind("pub", [text]), "mention")

    def test_regression_file_metadata_is_not_text_a_visitor_reads(self):
        """Old City (crawl of 2026-11-12): the hidden XMP metadata of a PDF menu, with design-layer names like
        photoshop:LayerText="guinness & blackcurrant syrup", counted as the pub's menu."""
        text = 'dolore eu feugiat" photoshop:LayerText="guinness &amp; blackcurrant syrup"/> <rdf:li photoshop:LayerName="esse molestie"'
        self.assertTrue(evidence.is_food_mention(text))
        self.assertFalse(self.found(f"<p>{text}</p>"))

    def test_a_file_name_or_address_is_not_text_a_visitor_reads(self):
        page = '{"fileName":"guinness-pour.jpg","url":"http:\\/\\/files.x.ch\\/image\\/guinness-pour.jpg"}'
        self.assertFalse(self.found(page))
        self.assertFalse(self.found('<img src="/images/guinness/logo.png"><a href="https://x.ch/guinness-menu.pdf">menu</a>'))

    def test_a_drink_is_still_found_even_next_to_food(self):
        for text in ("Guinness Draught 5dl CHF 9.80", "Guinness vom Fass", "Guinness 5dl 10.-", "Beef stew; Guinness on tap", "Frisch gezapftes Guinness, Pie of the day"):
            self.assertTrue(self.found(f"<p>{text}</p>"), text)
            self.assertFalse(evidence.is_food_mention(text), text)

    def test_a_pub_whose_only_mention_is_food_is_a_hint_not_a_confirmation(self):
        self.assertEqual(evidence.website_mention_kind("pub", ["Hungry enough to take our Beef & Guinness pie?"]), "mention")
        self.assertEqual(evidence.website_mention_kind("pub", ["Guinness vom Fass"]), "menu")
        self.assertEqual(evidence.website_mention_kind("pub", []), "mention")


class OvertureCrawlEvidenceTests(unittest.TestCase):
    """Regression (Overture crawl of 2026-11-12): records, shop filter lists, shots and machine data were "Confirmed"."""

    NOT_THE_BEER = (
        "Größte Whisky-Bar Die größte Whisky-Bar der Welt - über 2.500 Flaschen und Guinness-Weltrekord seit 1999",
        "Im Juli 2015 wurde die Destille beim Guinness Buch angemeldet",
        "Seit 5 Jahren Guinness World Rekord Halter der grössten Kirschtorte",
        "laut Guinness Buch der Rekorde das tiefste Tal der Alpen",
        "établissent un record inscrit dans le Livre Guinness 2010",
        "offrant un spectacle depuis le Guinness Village, parfaitement placé",
        "dschlösschen (2) Forged Irish Stout (1) Friesische Brauhaus (1) Granda (6) Guinness (2) Gusswerk (1) Hall & Woodhouse Ltd (2)",
        'zone":[0,"CLUB"],"price":[0,"CHF 6.00"],"item_de":[0,"Baby Guinness (2cl)"],"item_en":[0,"Baby Guinness (2cl)"]',
        'pagesMap":{"ihyhd":{"pageId":"ihyhd","title":"guinness de retour","pageUriSEO":"popup-ihyhd"',
        "Malta Guinness (Non Alcoholic) 33cl 5.00",
        "avec des ossobuchi à cuisson lente, cottura nella birra Guinness, les affettati",
    )

    def test_none_of_these_is_guinness_on_the_menu(self):
        for text in self.NOT_THE_BEER:
            self.assertEqual(evidence.serving_snippets([text]), [], text)
            for category in ("pub", "bar", "restaurant", "hotel"):
                self.assertEqual(evidence.website_mention_kind(category, [text]), "mention", (category, text))

    def test_real_serving_evidence_survives(self):
        for text in ("6chf Pints of Guinness during the match!!", "Guinness Stout 4.20% Half 6.5 Pint 9.5", "GUINNESS STOUT 7.5% 33cl - 6.00 60cl - 12.00", "Verschiedene Biere im Offenausschank (vom Lager bis hin zu Guinness)",
                     "Guinness – Frisch gezapftes Irish Stout", "Guinness 5,0% 33cl 7.-", "Balanced abbey beer 2.5dl - CHF 6 | 5dl - CHF 9.8 Guinness Ireland's cult beer 2.5dl - CHF 6"):
            self.assertEqual(evidence.serving_snippets([text]), [text], text)
            self.assertEqual(evidence.website_mention_kind("restaurant", [text]), "menu", text)

    def test_a_beer_compared_with_guinness_is_not_guinness(self):
        text = "à 4.5%, carbonaté à l'azote pour une mousse crémeuse, pour les amateurs de Guinness. La Pointe L'Apaisée WIPA ǀ 6,5% 5 5"
        self.assertEqual(evidence.website_mention_kind("bar", [text]), "mention")

    def test_a_record_found_on_a_crawled_page_is_not_a_hint_either(self):
        rec = {"id": "ch-ov-1", "name": "Le Grand Restaurant", "category": "restaurant", "address": "x", "lat": 47.0, "lng": 8.0, "website": "http://x.example",
               "menuCheck": {"checked": True, "foundOnMenu": True, "typesFound": ["Guinness (Listed on Website Menu)"], "extractedPrice": None,
                             "snippets": [self.NOT_THE_BEER[0]]}}
        v = evidence.sanitise_static_venue(rec)
        self.assertNotIn("tagCheck", v)
        self.assertEqual(app.compute_guinness_status(v)["status"], "no_guinness")
        self.assertEqual(evidence.sanitise_static_venue(v), v)

    def test_one_real_snippet_among_unusable_ones_keeps_the_venue_confirmed_and_prices_only_the_real_one(self):
        rec = {"id": "ch-ov-2", "name": "TUSK", "category": "restaurant", "address": "x", "lat": 47.0, "lng": 8.0, "website": "http://x.example",
               "menuCheck": {"checked": True, "foundOnMenu": True, "typesFound": ["x"], "extractedPrice": None,
                             "snippets": ["Malta Guinness (Non Alcoholic) 33cl 5.00", "GUINNESS STOUT 7.5% 33cl - 6.00 60cl - 12.00"]}}
        v = evidence.sanitise_static_venue(rec)
        self.assertEqual(v["menuCheck"]["snippets"], ["GUINNESS STOUT 7.5% 33cl - 6.00 60cl - 12.00"])
        self.assertIsNone(v["menuCheck"]["extractedPrice"], "no currency printed next to it: not guessed")
        self.assertEqual(app.compute_guinness_status(v)["statusLabel"], "Confirmed", "served, but how is not said: not guessed")


class StoredHintRecheckTests(unittest.TestCase):
    """Regression: the first Overture crawl stored "website mentions Guinness" hints judged by the old rules, and the loader trusted them."""

    def stored(self, category, snippets):
        return {"id": "ch-ov-9", "name": "X", "category": category, "address": "x", "lat": 47.0, "lng": 8.0, "website": "http://x.example",
                "tagCheck": {"kind": evidence.TAG_WEB, "text": evidence.TAG_TEXT[evidence.TAG_WEB]},
                "menuCheck": {"checked": True, "lastChecked": "2026-11-12", "foundOnMenu": False, "typesFound": [], "extractedPrice": None, "snippets": snippets}}

    def test_a_stored_hint_whose_text_is_a_record_or_a_shop_list_is_dropped(self):
        for text in ("das tiefste Tal der Alpen laut Guinness Buch der Rekorde", "dschlösschen (2) Forged Irish Stout (1) Granda (6) Guinness (2) Gusswerk (1)"):
            v = evidence.sanitise_static_venue(self.stored("hotel", [text]))
            self.assertNotIn("tagCheck", v, text)
            self.assertEqual((v["menuCheck"]["checked"], v["menuCheck"]["foundOnMenu"]), (True, False))
            self.assertEqual(app.compute_guinness_status(v)["status"], "no_guinness", text)
            self.assertEqual(evidence.sanitise_static_venue(v), v, "and it stays that way")

    def test_a_stored_hint_that_does_say_how_it_is_served_becomes_a_menu_check(self):
        v = evidence.sanitise_static_venue(self.stored("restaurant", ["Moretti 4,6% 33cl 6.- Corona 4,5% 35,5cl 7.50 Guinness 5,0% 33cl 7.- Super Bock 5,2% 25cl 4.-"]))
        self.assertNotIn("tagCheck", v)
        self.assertTrue(v["menuCheck"]["foundOnMenu"])
        self.assertEqual(app.compute_guinness_status(v)["statusLabel"], "Confirmed")
        self.assertEqual(evidence.sanitise_static_venue(v), v)

    def test_a_stored_hint_that_is_only_a_vague_mention_is_left_as_it_is(self):
        stored = self.stored("restaurant", ["St Patrick's night: Guinness and live music"])
        self.assertEqual(evidence.sanitise_static_venue(stored), stored)

    def test_other_stored_hints_are_not_touched(self):
        v = {**self.stored("pub", []), "tagCheck": {"kind": evidence.TAG_NAME, "text": evidence.TAG_TEXT[evidence.TAG_NAME]}}
        self.assertEqual(evidence.sanitise_static_venue(v), v)


class NameGuessRecheckTests(unittest.TestCase):
    """Regression: a restaurant called "2 Potes O'Feu" was "Possible: Irish-sounding name" although its website was read and says nothing."""

    def stored(self, category, checked=True, found=False):
        return {"id": "ch-ov-5", "name": "2 Potes O'Feu", "category": category, "address": "x", "lat": 46.2, "lng": 6.2, "website": "http://x.example",
                "tagCheck": {"kind": evidence.TAG_NAME, "text": evidence.TAG_TEXT[evidence.TAG_NAME]},
                "menuCheck": {"checked": checked, "lastChecked": "2026-11-12" if checked else None, "foundOnMenu": found, "typesFound": [], "extractedPrice": None,
                              "snippets": ["The website was read: no Guinness text found."] if checked else []}}

    def test_a_restaurant_or_hotel_with_a_read_silent_website_loses_the_name_guess(self):
        for category in ("restaurant", "hotel"):
            v = evidence.sanitise_static_venue(self.stored(category))
            self.assertNotIn("tagCheck", v)
            self.assertEqual(app.compute_guinness_status(v)["status"], "no_guinness", category)
            self.assertEqual(evidence.sanitise_static_venue(v), v, "stable on a second load")

    def test_pubs_bars_and_unread_sites_keep_the_guess(self):
        for stored in (self.stored("pub"), self.stored("bar"), self.stored("restaurant", checked=False)):
            self.assertEqual(evidence.sanitise_static_venue(stored), stored)
        self.assertEqual(app.compute_guinness_status(self.stored("restaurant", checked=False))["reason"], "Irish-sounding name (not checked)")
        for read in (self.stored("pub"), self.stored("bar")):
            self.assertEqual(app.compute_guinness_status(read)["reason"], "Irish-sounding name only: its website was read and doesn't mention Guinness")


class HostNotFoundTests(unittest.TestCase):
    """A domain that does not resolve is "could not resolve", not "unsafe", and is retried on the other www form."""

    def test_a_dns_failure_is_its_own_error_but_still_an_unsafe_url(self):
        with mock.patch.object(guard.socket, "getaddrinfo", side_effect=guard.socket.gaierror(-2, "Name or service not known")):
            with self.assertRaises(guard.CouldNotResolve) as ctx:
                guard.resolve_public("nope.example", 443)
        self.assertIsInstance(ctx.exception, guard.UnsafeURL)

    def test_the_crawler_says_could_not_resolve(self):
        with mock.patch.object(guard, "fetch_page", side_effect=guard.CouldNotResolve("Could not resolve host (x)")), mock.patch.object(crawler, "robots_allows", return_value=True):
            self.assertTrue(crawler.fetch_html("https://nope.example")[1].startswith("could not resolve host"))

    def test_the_live_scan_tries_the_other_form_when_the_name_does_not_resolve(self):
        calls = []

        def fake(url, **kw):
            calls.append(url)
            if url.startswith("https://www."):
                return "<li>Guinness Draught 5dl CHF 9.80</li>"
            raise guard.CouldNotResolve("Could not resolve host (x)")

        with mock.patch.object(guard, "fetch_page", fake):
            check = app.scrape_menu_url("https://pub.example")
        self.assertTrue(check["foundOnMenu"])
        self.assertEqual(calls, ["https://pub.example", "https://www.pub.example"])


class WwwFallbackTests(unittest.TestCase):
    """Regression: a site that only answers on www (kennedys.ch vs www.kennedys.ch) must not be reported as unreachable."""

    def test_the_other_host_form(self):
        self.assertEqual(guard.other_host_form("https://kennedys.ch/drinks?x=1"), "https://www.kennedys.ch/drinks?x=1")
        self.assertEqual(guard.other_host_form("https://www.kennedys.ch/"), "https://kennedys.ch/")
        self.assertEqual(guard.other_host_form("http://pub.example:8080/a"), "http://www.pub.example:8080/a")
        for url in ("http://127.0.0.1/x", "http://[::1]/x", "http://localhost/x", "nonsense"):
            self.assertIsNone(guard.other_host_form(url), url)

    def test_a_site_that_only_answers_on_www_is_read_there(self):
        calls = []

        def fake_fetch(url, max_time=3.5):
            calls.append(url)
            return (200, "<p>Guinness Draught 5dl CHF 9.80</p>") if url.startswith("https://www.") else (None, "could not resolve host")

        with mock.patch.object(crawler, "fetch_html", fake_fetch):
            res = crawler.scan_venue_website({"website": "https://pub.example"})
        self.assertTrue(res["reachable"] and res["foundOnMenu"])
        self.assertEqual(res["checkedUrl"], "https://www.pub.example")
        self.assertEqual(calls[:2], ["https://pub.example", "https://www.pub.example"])

    def test_a_truly_dead_site_is_still_unreachable_and_robots_is_still_respected(self):
        with mock.patch.object(crawler, "fetch_html", lambda url, max_time=3.5: (None, "could not resolve host")):
            self.assertFalse(crawler.scan_venue_website({"website": "https://dead.example"})["reachable"])
        calls = []

        def blocked(url, max_time=3.5):
            calls.append(url)
            return None, "disallowed by robots.txt"

        with mock.patch.object(crawler, "fetch_html", blocked):
            self.assertFalse(crawler.scan_venue_website({"website": "https://nobots.example"})["reachable"])
        self.assertEqual(calls, ["https://nobots.example"], "a robots.txt refusal is not retried on another host")

    def test_the_live_menu_scan_also_tries_the_other_form(self):
        calls = []

        def fake_fetch(url, **kw):
            calls.append(url)
            if url.startswith("https://www."):
                return "<li>Guinness Draught 5dl CHF 9.80</li>"
            raise OSError("could not resolve host")

        with mock.patch.object(guard, "fetch_page", fake_fetch):
            check = app.scrape_menu_url("https://pub.example")
        self.assertTrue(check["checked"] and check["foundOnMenu"])
        self.assertEqual(calls, ["https://pub.example", "https://www.pub.example"])

    def test_the_live_menu_scan_of_a_dead_site_is_unknown_after_trying_both_forms(self):
        calls = []

        def dead(url, **kw):
            calls.append(url)
            raise OSError("could not resolve host")

        with mock.patch.object(guard, "fetch_page", dead):
            check = app.scrape_menu_url("https://dead.example")
        self.assertFalse(check["checked"], "could not read: unknown, never 'no Guinness'")
        self.assertEqual(calls, ["https://dead.example", "https://www.dead.example"])

    def test_the_live_menu_scan_does_not_retry_an_unsafe_address(self):
        calls = []

        def unsafe(url, **kw):
            calls.append(url)
            raise guard.UnsafeURL("private address")

        with mock.patch.object(guard, "fetch_page", unsafe):
            self.assertFalse(app.scrape_menu_url("https://pub.example")["checked"])
        self.assertEqual(calls, ["https://pub.example"])

    def test_kennedys_is_stored_with_the_address_that_works(self):
        self.assertEqual(next(v for v in app.DEMO_VENUES if v["id"] == "zh-kennedys")["website"], "https://www.kennedys.ch")


try:
    import pypdf  # noqa: F401
    HAVE_PYPDF = True
except ImportError:
    HAVE_PYPDF = False


class PdfMenuTests(unittest.TestCase):
    """Regression: Kennedy's drinks list is a PDF, so its website looked silent about Guinness."""

    def setUp(self):
        crawler._robots_cache.clear()

    def site(self, routes):
        server, base = page_server(routes)
        self.addCleanup(stop, server)
        for name, fn in (("fetch_page", local_fetch), ("fetch_bytes", lambda url, **kw: REAL_FETCH_BYTES(url, **{**kw, "allow_private": True}))):
            patch = mock.patch.object(crawler.guard, name, side_effect=fn)
            patch.start()
            self.addCleanup(patch.stop)
        return base

    HOME = b"<html><body><p>Welcome to our pub. " + b"w" * 40 + b'</p><a href="/files/Drinks_Menu.pdf">Drinks</a> <a href="/files/impressum.pdf">Legal</a></body></html>'

    def test_the_links_worth_reading_are_the_menu_pdfs_on_the_same_site(self):
        body = ('<a href="/a/26_Drinks_Menu.pdf">x</a> <a href="https://other.example/m_menu.pdf">other site</a> <a href="/impressum.pdf">Legal</a> '
                '<a href="/b/file.pdf">Speisekarte</a> <a href="/c/Karte.pdf?v=2">y</a> <a href="/a/26_Drinks_Menu.pdf">again</a>')
        self.assertEqual(crawler.find_pdf_menu_links(body, "https://www.pub.example/"),
                         ["https://www.pub.example/a/26_Drinks_Menu.pdf", "https://www.pub.example/b/file.pdf"], "two at most, same site, no duplicates")

    @unittest.skipUnless(HAVE_PYPDF, "needs pypdf")
    def test_guinness_on_a_pdf_drinks_menu_is_found_with_the_pdf_as_the_evidence(self):
        pdf = make_pdf("DRAUGHT BEERS - GUINNESS - IRL - 4.2% - 5dl CHF 10.00 - Kilkenny 5dl CHF 10.00")
        base = self.site({"/": (200, {}, self.HOME), "/files/Drinks_Menu.pdf": (200, {"Content-Type": "application/pdf"}, pdf)})
        res = crawler.scan_venue_website({"website": base + "/"})
        self.assertTrue(res["foundOnMenu"])
        self.assertTrue(res["checkedUrl"].endswith("/files/Drinks_Menu.pdf"))
        self.assertEqual(res["extractedPrice"], "CHF 10.00")
        self.assertIn("GUINNESS", " ".join(res["snippets"]).upper())

    @unittest.skipUnless(HAVE_PYPDF, "needs pypdf")
    def test_regression_a_menu_pdf_is_read_as_text_not_as_raw_bytes(self):
        """Old City (crawl of 2026-11-12): the home page's "menu" link was a PDF, fetched like a web page, so the file's hidden metadata
        (design layers named "guinness & ...") was taken for the menu. Only the PDF's own text may count."""
        pdf = make_pdf("Pilsner CHF 5.00") + b'\n% <rdf:li photoshop:LayerText="guinness and blackcurrant syrup"/> Guinness on tap CHF 9.00\n'
        base = self.site({"/": (200, {}, self.HOME), "/files/Drinks_Menu.pdf": (200, {"Content-Type": "application/pdf"}, pdf)})
        res = crawler.scan_venue_website({"website": base + "/"})
        self.assertFalse(res["foundOnMenu"], res)

    @unittest.skipUnless(HAVE_PYPDF, "needs pypdf")
    def test_a_pdf_without_guinness_leaves_the_site_read_and_silent_and_only_menu_pdfs_are_fetched(self):
        hits = []
        server, base = page_server({"/": (200, {}, self.HOME), "/files/Drinks_Menu.pdf": (200, {}, make_pdf("Pilsner CHF 5.00")),
                                    "/files/impressum.pdf": (200, {}, make_pdf("Guinness"))}, hits)
        self.addCleanup(stop, server)
        for name, fn in (("fetch_page", local_fetch), ("fetch_bytes", lambda url, **kw: REAL_FETCH_BYTES(url, **{**kw, "allow_private": True}))):
            patch = mock.patch.object(crawler.guard, name, side_effect=fn)
            patch.start()
            self.addCleanup(patch.stop)
        res = crawler.scan_venue_website({"website": base + "/"})
        self.assertEqual((res["reachable"], res["foundOnMenu"]), (True, False))
        self.assertIn("/files/Drinks_Menu.pdf", hits)
        self.assertNotIn("/files/impressum.pdf", hits, "a legal-notice PDF is not a menu")

    def test_a_pdf_that_is_not_a_pdf_or_cannot_be_read_gives_nothing_and_never_raises(self):
        base = self.site({"/": (200, {}, self.HOME), "/files/Drinks_Menu.pdf": (200, {}, b"<html>Guinness 5dl CHF 9</html>")})
        self.assertIsNone(crawler.fetch_pdf_text(base + "/files/Drinks_Menu.pdf"), "no %PDF header")
        self.assertEqual(crawler.pdf_text(b"%PDF-1.4 truncated garbage"), "")
        self.assertEqual(crawler.pdf_text(b""), "")

    def test_a_pdf_on_an_unsafe_address_is_never_fetched(self):
        self.assertIsNone(crawler.fetch_pdf_text("http://127.0.0.1:9/menu.pdf"))
        self.assertIsNone(crawler.fetch_pdf_text("http://169.254.169.254/menu.pdf"))

    @unittest.skipUnless(HAVE_PYPDF, "needs pypdf")
    def test_a_robots_txt_ban_covers_pdfs_too(self):
        base = self.site({"/robots.txt": (200, {}, b"User-agent: *\nDisallow: /files/\n"), "/": (200, {}, self.HOME),
                          "/files/Drinks_Menu.pdf": (200, {}, make_pdf("GUINNESS 5dl CHF 10.00"))})
        self.assertFalse(crawler.scan_venue_website({"website": base + "/"})["foundOnMenu"])


class DirectorySiteTests(unittest.TestCase):
    """Regression: a Ticino tourism listing became The Trinity Irish Pub's "website" and was reported as "read: no Guinness text found"."""

    def test_listing_and_social_pages_are_not_a_venues_own_website(self):
        for url in ("http://www.ticino.ch/it/restaurants/details/The-Trinity-Irish-Pub/128703.html", "https://www.tripadvisor.ch/Restaurant_Review-x.html",
                    "https://de.tripadvisor.com/x", "https://www.facebook.com/somepub", "https://m.facebook.com/somepub", "https://www.google.com/maps/place/x",
                    "https://www.booking.com/hotel/ch/x.html", "https://www.local.ch/de/d/lugano/x"):
            self.assertIsNone(crawler.safe_website(url), url)

    def test_a_pubs_own_website_is_kept_even_when_its_name_contains_a_directory_word(self):
        for url in ("https://www.thetrinity.ch/", "https://ticino-pub.example/", "https://notfacebook.com/", "https://maxbar.ch/menu", "https://boxing.example/"):
            self.assertEqual(crawler.is_directory_site(url), False, url)
            self.assertTrue(crawler.safe_website(url), url)

    def test_an_overture_directory_page_is_not_filled_in(self):
        vs = [{"name": "The Trinity Irish Pub", "category": "pub", "lat": 46.00688, "lng": 8.96029, "website": None, "is_pub_or_candidate": True}]
        index = overture.Index([{"name": "The Trinity Irish Pub", "lat": 46.00689, "lng": 8.96031, "website": "http://www.ticino.ch/it/restaurants/details/The-Trinity-Irish-Pub/128703.html"}])
        self.assertEqual(crawler.fill_websites_from_overture(vs, index=index), 0)
        self.assertIsNone(vs[0]["website"])


class StarterListContentTests(unittest.TestCase):
    def test_regression_a_starter_venue_whose_website_is_dead_and_that_nothing_else_verifies_is_not_listed(self):
        """The Shenanigans Irish Pub Lugano (Via Pioda 5) could not be verified anywhere and its website is dead."""
        self.assertFalse([v for v in app.DEMO_VENUES if "shenanigan" in v["name"].lower() or "shenanigan" in str(v.get("website", "")).lower()])


class MentionTierTests(unittest.TestCase):
    """Once restaurants and hotels are read, a recipe must not become a "Confirmed" venue."""

    def test_pubs_and_bars_that_name_guinness_count_as_serving_it(self):
        self.assertEqual(evidence.website_mention_kind("pub", ["Gallus Pub: Geniesst frisches Guinness"]), "menu")
        # a "bar" can be a shop or a wholesaler (the 2026-11-12 crawl): it needs wording that says how Guinness is served
        self.assertEqual(evidence.website_mention_kind("bar", ["we love Guinness"]), "mention")
        self.assertEqual(evidence.website_mention_kind("bar", ["Guinness vom Fass 5dl"]), "menu")
        self.assertEqual(evidence.website_mention_kind("bar", ["Guinness Stout 4.20% Half 6.5 Pint 9.5"]), "menu")

    def test_restaurants_and_hotels_need_serving_wording_or_a_price(self):
        self.assertEqual(evidence.website_mention_kind("restaurant", ["Beef stew braised in Guinness, with carrots"]), "mention")
        self.assertEqual(evidence.website_mention_kind("hotel", ["St Patrick's night: Guinness and live music"]), "mention")
        self.assertEqual(evidence.website_mention_kind("restaurant", ["Guinness vom Fass 5dl CHF 9.80"]), "menu")
        self.assertEqual(evidence.website_mention_kind("hotel", ["Hardy's: Guinness im Offenausschank"]), "menu")
        self.assertEqual(evidence.website_mention_kind("restaurant", ["Guinness 0.0 alkoholfrei"]), "menu")

    def test_text_from_page_metadata_never_counts_as_a_menu(self):
        self.assertEqual(evidence.website_mention_kind("pub", ['<meta name="keywords" content="Goldau,Guinness,Kilkenny"']), "mention")

    def crawl_record(self, category, snippets):
        return {"id": "ch-node-9", "name": "X", "category": category, "address": "Switzerland", "lat": 47.3, "lng": 8.5, "website": "http://x.example",
                "menuCheck": {"checked": True, "foundOnMenu": True, "typesFound": ["Guinness (Listed on Website Menu)"], "extractedPrice": None, "snippets": snippets}}

    def test_a_restaurant_dish_is_no_evidence_at_all_and_stays_that_way(self):
        v = evidence.sanitise_static_venue(self.crawl_record("restaurant", ["our stew braised in Guinness"]))
        self.assertNotIn("tagCheck", v)
        self.assertEqual((v["menuCheck"]["checked"], v["menuCheck"]["foundOnMenu"]), (True, False))
        self.assertEqual(evidence.sanitise_static_venue(v), v)

    def test_a_restaurant_that_mentions_guinness_without_saying_it_is_served_is_a_possible_hint_not_a_confirmation(self):
        v = evidence.sanitise_static_venue(self.crawl_record("restaurant", ["St Patrick's night: Guinness and live music"]))
        self.assertEqual(v["tagCheck"]["kind"], evidence.TAG_WEB)
        self.assertFalse(v["menuCheck"]["foundOnMenu"])
        summary = app.compute_guinness_status(v)
        self.assertEqual((summary["status"], summary["statusLabel"]), ("likely_serves", "Possible"))
        self.assertEqual(summary["reason"], "Its website mentions Guinness (not clearly on a menu)")
        # and it stays that way when loaded again
        self.assertEqual(evidence.sanitise_static_venue(v), v)

    def test_a_pub_that_names_guinness_stays_confirmed(self):
        v = evidence.sanitise_static_venue(self.crawl_record("pub", ["Getränke: frisches Guinness, Kilkenny"]))
        self.assertNotIn("tagCheck", v)
        self.assertEqual(app.compute_guinness_status(v)["statusLabel"], "Confirmed")


class CheckCrawlResultTests(unittest.TestCase):
    def write(self, ids):
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d, True)
        path = os.path.join(d, "r.json")
        with open(path, "w") as f:
            json.dump({"confirmedVenues": [{"id": i} for i in ids]}, f)
        return path

    def test_a_normal_update_passes(self):
        ok, msg = checker.check(self.write(["a", "b", "c", "d"]), self.write(["a", "b", "c", "e", "f"]))
        self.assertTrue(ok, msg)
        self.assertIn("2 new", msg)

    def test_regression_a_crawl_that_lost_most_known_venues_is_refused(self):
        ok, msg = checker.check(self.write(list("abcdefghij")), self.write(["a", "b"]))
        self.assertFalse(ok)
        self.assertIn("network trouble", msg)

    def test_empty_missing_or_malformed_new_results_are_refused(self):
        old = self.write(["a"])
        self.assertFalse(checker.check(old, self.write([]))[0])
        self.assertFalse(checker.check(old, "/nonexistent.json")[0])
        bad = os.path.join(tempfile.mkdtemp(), "bad.json")
        with open(bad, "w") as f:
            f.write('{"nope": 1}')
        self.assertFalse(checker.check(old, bad)[0])

    def test_no_previous_results_is_fine(self):
        self.assertTrue(checker.check("/nonexistent.json", self.write(["a"]))[0])

    def test_command_line_exit_codes(self):
        import contextlib
        import io

        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(checker.main(["--old", self.write(["a", "b"]), "--new", self.write(["a", "b"])]), 0)
            self.assertEqual(checker.main(["--old", self.write(list("abcdef")), "--new", self.write(["a"])]), 1)


class StarterListCrawlTests(unittest.TestCase):
    """The hand-written starter list is not in OpenStreetMap's output, so the crawler reads those websites itself."""

    VENUES = [
        {"id": "a", "category": "pub", "website": "https://a.example", "menuUrl": "https://a.example/guessed-link"},
        {"id": "b", "category": "bar", "website": "https://b.example"},
        {"id": "c", "category": "pub", "website": "http://127.0.0.1/secret"},
        {"id": "d", "category": "pub"},
    ]

    def test_it_reads_each_venues_website_and_never_the_guessed_deep_link(self):
        seen = []

        def fake_scan(venue):
            seen.append(venue)
            return {"scanned": True, "reachable": True, "httpStatus": 200, "checkedUrl": venue["website"], "foundOnMenu": venue["website"].startswith("https://a"),
                    "typesFound": ["Guinness Draught (On Tap)"], "extractedPrice": None, "snippets": ["Guinness on tap"]}

        res = crawler.scan_starter_venues(self.VENUES, scan=fake_scan, now_iso="2026-11-11T00:00:00+00:00")
        self.assertEqual(sorted(res), ["a", "b"], "no address that is not a public website, and none without one")
        self.assertTrue(all("menuUrl" not in v for v in seen))
        self.assertEqual(res["a"]["checkedAt"], "2026-11-11T00:00:00+00:00")
        self.assertTrue(res["a"]["foundOnMenu"] and not res["b"]["foundOnMenu"])

    def test_a_crashing_scan_is_unreadable_not_no_guinness(self):
        def boom(_venue):
            raise RuntimeError("tls handshake failed")

        res = crawler.scan_starter_venues(self.VENUES[:1], scan=boom)
        self.assertFalse(res["a"]["reachable"])
        self.assertNotIn("foundOnMenu", res["a"])

    def test_the_overlay_reaches_the_venues_the_app_serves(self):
        target = app.DEMO_VENUES[0]["id"]
        check = {"reachable": True, "checkedAt": "2026-11-11T00:00:00+00:00", "checkedUrl": "https://pub.example/birre",
                 "foundOnMenu": True, "snippets": ["Guinness Draught — Pint CHF 9.20"]}
        with mock.patch.object(app, "load_starter_checks", return_value={target: check}), mock.patch.object(app, "load_menu_readings", return_value={}):
            venues = {v["id"]: v for v in app.get_all_combined_venues({})}
        v = venues[target]
        self.assertEqual((v["menuCheck"]["checked"], v["menuCheck"]["foundOnMenu"]), (True, True))
        self.assertEqual(v["menuUrl"], "https://pub.example/birre")
        other = next(x for x in venues.values() if x["id"] != target and str(x["id"]).startswith(("zh-", "al-", "ge-", "ba-")))
        self.assertFalse(other["menuCheck"]["checked"], "venues without a crawler record stay unchecked")
        self.assertNotIn("menuUrl", other)

    def test_regression_the_app_stays_consistent_when_a_crawl_has_read_every_starter_website(self):
        """The first crawl that wrote starterChecks failed its own post-crawl tests (a test assumed no starter venue had been read)."""
        base = {"checkedAt": "2026-11-11T00:00:00+00:00", "reachable": True}
        checks = {}
        for i, v in enumerate(app.DEMO_VENUES):
            site = v["website"]
            checks[v["id"]] = [
                {**base, "checkedUrl": site, "foundOnMenu": True, "snippets": ["Guinness Draught 5dl CHF 9.80"]},
                {**base, "checkedUrl": site, "foundOnMenu": False, "snippets": []},
                {"reachable": False, "error": "timed out"},
            ][i % 3]
        with mock.patch.object(app, "load_starter_checks", return_value=checks):
            venues = {v["id"]: v for v in app.get_all_combined_venues({})}
        for vid, check in checks.items():
            v = venues[vid]
            if check.get("foundOnMenu"):
                self.assertTrue(v["menuCheck"]["foundOnMenu"], vid)
                self.assertNotIn("priceHint", v, "a price read from the website replaces the unchecked hint")
                self.assertEqual(app.compute_guinness_status(v)["statusLabel"], "Confirmed", vid)
            elif check.get("reachable"):
                self.assertTrue(v["menuCheck"]["checked"], vid)
                self.assertNotEqual(app.compute_guinness_status(v)["status"], "no_guinness", f"{vid}: a silent website is not proof")
            else:
                self.assertFalse(v["menuCheck"]["checked"], f"{vid}: an unreadable site changes nothing")
                self.assertEqual(v["tagCheck"]["kind"], "starter_list", vid)

    def test_a_missing_or_malformed_results_file_means_no_checks(self):
        with mock.patch.object(app, "CRAWL_RESULTS_PATH", "/nonexistent.json"):
            self.assertEqual(app.load_starter_checks(), {})
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"starterChecks": ["not", "a", "dict"]}, f)
        try:
            with mock.patch.object(app, "CRAWL_RESULTS_PATH", f.name):
                self.assertEqual(app.load_starter_checks(), {})
        finally:
            os.unlink(f.name)


class WorkflowTests(unittest.TestCase):
    def test_the_crawl_workflow_publishes_a_branch_not_a_pull_request_and_checks_first(self):
        with open(os.path.join(ROOT, ".github", "workflows", "crawl.yml"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("workflow_dispatch", text)
        self.assertIn("check_crawl_result.py", text)
        self.assertIn("git push origin", text)
        self.assertNotIn("gh pr create", text, "a PR made by the workflow would not run the checks that protect main")
        self.assertNotIn("git push origin main", text)
        self.assertLess(text.index("check_crawl_result.py"), text.index("git push origin"))


if __name__ == "__main__":
    unittest.main()


class CarryOverReviewedTests(unittest.TestCase):
    """Regression (crawl of 2026-11-12): Kreuz Herzogenbuchsee, which the owner marked "investigate", was simply not found by one crawl
    (site slow or changed) and vanished from the map. A venue the owner reviewed keeps its earlier record when a crawl misses it."""

    def test_a_reviewed_venue_the_crawl_missed_keeps_its_earlier_record(self):
        old = [{"id": "a", "name": "Seen again"}, {"id": "b", "name": "Missed"}, {"id": "c", "name": "Never reviewed"}]
        new = [{"id": "a", "name": "Seen again (new)"}]
        out = crawler.carry_over_reviewed(new, old, {"a", "b"})
        self.assertEqual([v["name"] for v in out], ["Seen again (new)", "Missed"], "the fresh record wins; unreviewed misses are not resurrected")

    def test_nothing_changes_when_nothing_was_missed_and_bad_input_is_ignored(self):
        new = [{"id": "a"}]
        self.assertEqual(crawler.carry_over_reviewed(new, [{"id": "a"}], {"a"}), new)
        self.assertEqual(crawler.carry_over_reviewed(new, None, {"a"}), new)
        self.assertEqual(crawler.carry_over_reviewed(new, [{"name": "no id"}, "x"], {"a"}), new)


class ChainSiteTests(unittest.TestCase):
    """Regression (Stars and Stripes Oerlikon, 2026-11): one website for several branches, each with its own drinks-menu PDF on its own
    location page. The crawler read only the homepage once for all branches, picked the wine and brunch PDFs, and skipped the 42 MB drinks PDF."""

    def setUp(self):
        crawler._robots_cache.clear()

    def site(self, routes):
        server, base = page_server(routes)
        self.addCleanup(stop, server)
        for name, fn in (("fetch_page", local_fetch), ("fetch_bytes", lambda url, **kw: REAL_FETCH_BYTES(url, **{**kw, "allow_private": True}))):
            patch = mock.patch.object(crawler.guard, name, side_effect=fn)
            patch.start()
            self.addCleanup(patch.stop)
        return base

    @staticmethod
    def page(links):
        return ("<html><body><p>Welcome to our American restaurant and sports bar, open daily. " + "w" * 40 + "</p>"
                + "".join(f'<a href="{h}">{t}</a> ' for h, t in links) + "</body></html>").encode()

    def test_regression_drinks_menu_pdfs_come_before_food_brunch_and_wine_lists(self):
        body = ('<a href="/pdfs/202505weinkartess.pdf">Weinkarte</a> <a href="/pdfs/202602brunchkarteoerlikon.pdf">Brunch</a> '
                '<a href="/pdfs/202602ssoerlgetrankekarte.pdf">Getränke</a> <a href="/pdfs/Speisekarte.pdf">Speisen</a>')
        links = crawler.find_pdf_menu_links(body, "https://www.pub.example/")
        self.assertEqual(links[0], "https://www.pub.example/pdfs/202602ssoerlgetrankekarte.pdf", "the drinks list is read first")
        self.assertEqual(len(links), 2)

    @unittest.skipUnless(HAVE_PYPDF, "needs pypdf")
    def test_regression_a_large_drinks_pdf_is_read_but_a_large_food_pdf_is_not(self):
        def large(text):  # the real content (and the index at its end) lies beyond 3 MB, as in a designed brochure full of images
            return make_pdf(text, pad=4_000_000)

        drinks, food = large("our international beers on tap: Guinness 5dl CHF 9.80"), large("Guinness on tap Guinness 5dl CHF 9.80")
        base = self.site({"/": (200, {}, self.page([("/files/Getraenkekarte.pdf", "Getränke")])), "/files/Getraenkekarte.pdf": (200, {}, drinks)})
        self.assertTrue(crawler.scan_venue_website({"website": base + "/"})["foundOnMenu"], "a drinks menu may be large")
        base2 = self.site({"/": (200, {}, self.page([("/files/Speisekarte.pdf", "Speisekarte")])), "/files/Speisekarte.pdf": (200, {}, food)})
        self.assertFalse(crawler.scan_venue_website({"website": base2 + "/"})["foundOnMenu"], "a large food menu is still skipped")

    @unittest.skipUnless(HAVE_PYPDF, "needs pypdf")
    def test_regression_each_branch_of_a_chain_reads_its_own_location_page(self):
        routes = {
            "/": (200, {}, self.page([("/standorte/oerlikon.html", "Oerlikon"), ("/standorte/glattpark.html", "Glattpark")])),
            "/standorte/oerlikon.html": (200, {}, self.page([("/pdfs/oerl_getraenke.pdf", "Getränkekarte"), ("/pdfs/wein.pdf", "Weinkarte")])),
            "/standorte/glattpark.html": (200, {}, self.page([("/pdfs/glatt_getraenke.pdf", "Getränkekarte")])),
            "/pdfs/oerl_getraenke.pdf": (200, {}, make_pdf("international beers on tap Guinness 2.5dl CHF 6.50 5dl CHF 9.80")),
            "/pdfs/glatt_getraenke.pdf": (200, {}, make_pdf("draft beer on tap Schuetzengarten lager 2.5dl CHF 4.90 Swiss stout 3.3dl CHF 7.00")),
            "/pdfs/wein.pdf": (200, {}, make_pdf("Wine list")),
        }
        base = self.site(routes)
        oerlikon = crawler.scan_venue_website({"website": base + "/", "city_name": "8050 Zürich Oerlikon"})
        self.assertTrue(oerlikon["foundOnMenu"], oerlikon)
        self.assertTrue(oerlikon["checkedUrl"].endswith("/pdfs/oerl_getraenke.pdf"))
        glattpark = crawler.scan_venue_website({"website": base + "/", "city_name": "8152 Glattpark"})
        self.assertFalse(glattpark["foundOnMenu"], "the Glattpark menu does not list Guinness")
        self.assertTrue(glattpark["reachable"])

    def test_regression_a_pdf_served_from_a_script_address_is_a_pdf_not_a_web_page(self):
        """starsandstripes.ch serves its menus as /filefly/api?action=stream&path=%2Fpdfs%2F...pdf: the .pdf is in the query string."""
        href = "/de/filefly/api?action=stream&amp;path=%2Fpdfs%2F202608sssportsbarguide20262027.pdf"
        self.assertTrue(crawler.is_pdf_href(href))
        self.assertTrue(crawler.is_pdf_href("/files/Menu.PDF?v=2"))
        self.assertFalse(crawler.is_pdf_href("/de/p/standorte/oerlikon-1115.html"))
        home = self.page([(href, "Sportsbar guide"), ("/de/p/reservation.html", "Reservation Oerlikon"), ("/de/p/standorte/oerlikon-1115.html", "Oerlikon"),
                          ("/de/p/standorte/glattpark-1080.html", "Glattpark")])
        self.assertEqual(crawler.find_location_page(home.decode(), "https://x.example/de", "8050 Zürich Oerlikon"), "https://x.example/de/p/standorte/oerlikon-1115.html",
                         "other links that merely say Oerlikon in their text, or in a PDF name, are not the branch page")

    def test_branches_sharing_one_website_are_scanned_separately_other_sites_once(self):
        def v(name, site, city):
            return {"name": name, "website": site, "city_name": city}

        chain = [v("S&S Glattpark", "http://starsandstripes.ch/", "8152 Glattpark"), v("S&S Oerlikon", "http://starsandstripes.ch", "8050 Zürich Oerlikon"),
                 v("S&S Rorschach", "http://starsandstripes.ch/", "Rorschach")]
        same_place = [v("Hotel A", "https://hotel.example", "Davos"), v("Hotel A Bar", "https://hotel.example/", "7260 Davos")]
        groups = crawler.build_scan_groups(chain + same_place)
        keys = {g[0]["name"]: k for k, g in groups.items()}
        self.assertEqual(len(groups), 4, "three branches + one hotel site")
        self.assertEqual(len({chain[0]["scan_key"], chain[1]["scan_key"], chain[2]["scan_key"]}), 3)
        self.assertEqual(same_place[0]["scan_key"], same_place[1]["scan_key"], "one place, one scan")
        self.assertEqual(same_place[0]["scan_key"], "https://hotel.example", "an ordinary site keeps its address as the key")
        self.assertTrue(all(len(g) >= 1 for g in groups.values()) and keys)


class OtherGuinnessBeersTests(unittest.TestCase):
    """Owner's rule (2026-11): a Guinness IPA or a Guinness (West Indies) Porter is not the Guinness stout, so on its own it does not make a
    venue Confirmed. It stays a hint (Possible). Guinness 0.0 and the stout next to an IPA still count."""

    ONLY_IPA = "GRIMBERGEN – BLANCHE – 50 CL 8 GUINNESS IPA – 25 CL 5.5 GUINNESS IPA – 50 CL 8"
    ONLY_PORTER = "Ale 4,5% 0.5l 9 Amber Shepherd Neame 1698 6,5% 0.5l 9 Dunkles Amber Irland Guinness West Indies Porter 6% 0.5l 9,8"
    STOUT_AND_IPA = "Grimbergen Blonde 6.7% 5.50 8.00 Guinness Irland, 4.2% 6.50 9.00 Guinness IPA Irland, 5.0% 6.50 9.00"

    def test_regression_an_ipa_or_porter_alone_is_not_a_serving_of_guinness(self):
        for text in (self.ONLY_IPA, self.ONLY_PORTER, "Guinness Nitro IPA 5dl CHF 9.50"):
            self.assertEqual(evidence.serving_snippets([text]), [], text)
            self.assertEqual(evidence.website_mention_kind("pub", [text]), "mention", text)
            self.assertTrue(evidence.only_other_guinness_beers([text]), text)

    def test_regression_hop_house_13_is_not_the_stout_either(self):
        """Owner (2026-11): only Guinness is listed, not Hop House 13 (Guinness' lager). Soho, Roots Restaurant and Wyn's Pub named only that."""
        for text in ("Grimbergen Blanche 2.5dl 6.00 5.0dl 9.00 Guinness Hop House 13 2.5dl 6.00 5.0dl 9.00 Valaisanne",
                     "BEER MENU (Beer on Tap) GUINNESS HOPHOUSE 13 (IRL, 5.0%) Grimbergen Rouge (BE, 6.0%)", "Guinness Hop-House 13 5dl CHF 9.00"):
            self.assertEqual(evidence.serving_snippets([text]), [], text)
            self.assertTrue(evidence.only_other_guinness_beers([text]), text)
            self.assertEqual(evidence.website_mention_kind("bar", [text]), "mention", text)
        stout = "BEER MENU (Beer on Tap) GUINNESS (IRL, 4.2%) 25 cl / 50 cl 5.50 / 9.80 GUINNESS HOPHOUSE 13 (IRL, 5.0%) 25 cl / 50 cl 5.50 / 9.80"
        self.assertEqual(evidence.serving_snippets([stout]), [stout], "the stout listed next to Hop House 13 (The Kings Pub) still counts")

    def test_the_stout_still_counts_next_to_an_ipa_and_so_does_the_zero(self):
        self.assertEqual(evidence.serving_snippets([self.STOUT_AND_IPA]), [self.STOUT_AND_IPA])
        self.assertFalse(evidence.only_other_guinness_beers([self.STOUT_AND_IPA]))
        self.assertEqual(evidence.website_mention_kind("bar", ["Guinness 0.0 44cl 7.50"]), "menu")
        self.assertFalse(evidence.only_other_guinness_beers(["no mention of the brand here"]))

    def test_a_stored_confirmation_made_from_an_ipa_alone_becomes_a_possible_hint(self):
        record = {"id": "ch-ov-x", "name": "Aquatis Hotel", "category": "hotel", "city": "lausanne", "lat": 46.5, "lng": 6.6,
                  "menuCheck": {"checked": True, "foundOnMenu": True, "typesFound": ["Guinness Draught (On Tap)"], "extractedPrice": "CHF 5.50",
                                "snippets": [self.ONLY_IPA]}}
        v = evidence.sanitise_static_venue(record)
        self.assertEqual(v["tagCheck"]["kind"], "web_mention")
        self.assertIn("IPA", v["tagCheck"]["text"])
        self.assertFalse(v["menuCheck"]["foundOnMenu"])
        self.assertEqual(app.compute_guinness_status(v)["statusLabel"], "Possible")
        self.assertEqual(evidence.sanitise_static_venue(v), v, "loading it again changes nothing")

    def test_the_scan_keeps_looking_and_a_real_stout_listing_wins_over_an_ipa_mention(self):
        crawler._robots_cache.clear()
        server, base = page_server({
            "/": (200, {}, b"<html><body><p>Try our Guinness IPA and craft beers. " + b"w" * 40 + b'</p><a href="/drinks">Drinks</a></body></html>'),
            "/drinks": (200, {}, b"<html><body><p>Draught: Guinness 5dl CHF 9.80 stout from Ireland, Kilkenny 5dl 9.80</p></body></html>"),
        })
        self.addCleanup(stop, server)
        with mock.patch.object(crawler.guard, "fetch_page", side_effect=local_fetch):
            res = crawler.scan_venue_website({"website": base + "/"})
        self.assertTrue(res["foundOnMenu"])
        self.assertIn("5dl CHF 9.80", " ".join(res["snippets"]))

    def test_a_site_that_only_names_an_ipa_is_still_reported_as_a_hint_not_lost(self):
        crawler._robots_cache.clear()
        server, base = page_server({"/": (200, {}, b"<html><body><p>On tap: Guinness IPA 5dl CHF 9.00. " + b"w" * 40 + b"</p></body></html>")})
        self.addCleanup(stop, server)
        with mock.patch.object(crawler.guard, "fetch_page", side_effect=local_fetch):
            res = crawler.scan_venue_website({"website": base + "/"})
        self.assertTrue(res["foundOnMenu"])
        self.assertTrue(evidence.only_other_guinness_beers(res["snippets"]))


class LostPubsTests(unittest.TestCase):
    """Regression (crawl of 2026-11-12 lost una más, The Kings Pub, Al Capone and Half Time, all with real Guinness listings earlier):
    the crawl followed menu links only to the very same host spelling, spent its two sub-page tries on style sheets and scripts, and gave
    slow pages too little time under 120 parallel workers."""

    def setUp(self):
        crawler._robots_cache.clear()

    def test_regression_a_menu_link_on_the_www_or_bare_form_of_the_same_site_is_the_same_site(self):
        """unamas.ch listed as www.unamas.ch linked its menu as https://unamas.ch/unsere-karte/: never followed."""
        self.assertTrue(crawler.same_site("https://www.unamas.ch/", "https://unamas.ch/unsere-karte/"))
        self.assertTrue(crawler.same_site("https://unamas.ch/", "http://www.unamas.ch/menu"))
        self.assertFalse(crawler.same_site("https://www.unamas.ch/", "https://unamas.ch.evil.example/menu"))
        self.assertFalse(crawler.same_site("https://www.unamas.ch/", "https://facebook.com/unamas"))

    def test_regression_style_sheets_and_scripts_are_not_menu_pages(self):
        hits = []
        home = (b"<html><body><p>Welcome to our pub, open every day. " + b"w" * 40 + b"</p>"
                b'<link href="/elementor-pro/assets/css/widget-nav-menu.min.css?ver=3.34" rel="stylesheet">'
                b'<script src="/assets/js/bar-menu.min.js"></script><a href="/img/bar-menu.png">x</a><a href="/menu/">Menu</a></body></html>')
        server, base = page_server({"/": (200, {}, home), "/menu/": (200, {}, b"<html><body>BEER MENU (Beer on Tap) GUINNESS 25 cl / 50 cl 5.50 / 9.80 Kilkenny</body></html>")}, hits)
        self.addCleanup(stop, server)
        with mock.patch.object(crawler.guard, "fetch_page", side_effect=local_fetch):
            res = crawler.scan_venue_website({"website": base + "/"})
        self.assertTrue(res["foundOnMenu"], res)
        self.assertEqual([h for h in hits if h.endswith((".css", ".js", ".png")) or ".css?" in h], [], "assets are never fetched as menu pages")

    def test_regression_slow_pages_get_enough_time(self):
        seen = []

        def fake(url, max_time=3.5):
            seen.append(max_time)
            return 200, "<html><body><p>Our pub " + "w" * 60 + '</p><a href="/menu/">Menu</a></body></html>' if url.endswith("/") and "menu" not in url else "<p>nothing here at all, no beer named</p>" + "x" * 40

        with mock.patch.object(crawler, "fetch_html", fake):
            crawler.scan_venue_website({"website": "https://pub.example/"})
        self.assertTrue(seen and min(seen) >= 5, f"every page read gets at least 5 s, got {seen}")


class HeavyPagesAndDishesTests(unittest.TestCase):
    """Regression (crawl of 2026-11-27 lost Guarany, Platzhirsch Langenthal and Alp and Horn): their homepages are 0.9-2 MB of page-builder
    code, and the crawler kept only the first 450 KB, so the Guinness text (char 725,000) and the menu PDF link (char 562,000) were never seen.
    Also: a lamb dish "mijotée à la Guinness", "Guinness-Caramel" and an "Irish Carbomb" cocktail were taken for the beer."""

    FILLER = b"<script>" + b"var x=1;" * 120_000 + b"</script>"  # ~960 KB of page-builder code

    def setUp(self):
        crawler._robots_cache.clear()

    def test_regression_text_far_down_a_heavy_page_is_read(self):
        page = b"<html><body><p>Welcome to our bar, open every day. " + b"w" * 40 + b"</p>" + self.FILLER + b"<p>Draught beers: Guinness 5dl CHF 9.80, Kilkenny 5dl CHF 9.80</p></body></html>"
        server, base = page_server({"/": (200, {}, page)})
        self.addCleanup(stop, server)
        with mock.patch.object(crawler.guard, "fetch_page", side_effect=local_fetch):
            res = crawler.scan_venue_website({"website": base + "/"})
        self.assertTrue(res["foundOnMenu"], "a page of a megabyte is read to its end")

    @unittest.skipUnless(HAVE_PYPDF, "needs pypdf")
    def test_regression_a_menu_pdf_linked_far_down_a_heavy_page_is_found(self):
        page = (b"<html><body><p>Welcome to our bar, open every day. " + b"w" * 40 + b"</p>" + self.FILLER
                + b'<a href="/s/Getraenke.pdf">Drinks</a></body></html>')
        server, base = page_server({"/": (200, {}, page), "/s/Getraenke.pdf": (200, {}, make_pdf("Draught: Guinness 5dl CHF 9.80"))})
        self.addCleanup(stop, server)
        for name, fn in (("fetch_page", local_fetch), ("fetch_bytes", lambda url, **kw: REAL_FETCH_BYTES(url, **{**kw, "allow_private": True}))):
            patch = mock.patch.object(crawler.guard, name, side_effect=fn)
            patch.start()
            self.addCleanup(patch.stop)
        res = crawler.scan_venue_website({"website": base + "/"})
        self.assertTrue(res["foundOnMenu"] and res["checkedUrl"].endswith("/s/Getraenke.pdf"), res)

    def test_regression_a_dish_a_dessert_and_a_cocktail_are_not_the_beer(self):
        for text in ("Souris d’agneau mijotée à la Guinness, pomme purée et légumes CHF 44.- Cromesquis",
                     "DESSERT Sticky Toffee Pudding Guinness-Caramel · Geräucherter Doppelrahm",
                     "Irish Carbomb (0,25L Guinness + 2 cl Baileys + Schuss Irish Whiskey) 7,30 Stable-Special",
                     "Boeuf braisé à la Guinness 38.-"):
            self.assertTrue(evidence.is_food_mention(text), text)
            self.assertEqual(evidence.serving_snippets([text]), [], text)
        for text in ("irisches fassbier Guinness 0,3L / 0,5 L 3,80 / 5,60 Kilkenny", "Guinness Draught 5dl CHF 9.00"):
            self.assertFalse(evidence.is_food_mention(text), text)


class UnreadSitesKeepTheirEvidenceTests(unittest.TestCase):
    """Regression (crawls of 2026-11-27 lost 5, then 20, real venues: una más, Engel, Big Ben Pub, Old Gregory, Hans Heiri's, Revier...):
    every crawl reads a slightly different set of sites (timeouts, hosts that refuse a burst of requests). A venue whose evidence was read
    earlier must not vanish because today's read of its site failed or was partial; only a site read in full that says nothing drops it."""

    PREV = [{"id": "ch-a", "name": "Unread Pub", "menuCheck": {"foundOnMenu": True}},
            {"id": "ch-b", "name": "Changed Pub", "menuCheck": {"foundOnMenu": True}},
            {"id": "ch-c", "name": "Partly Read Pub", "menuCheck": {"foundOnMenu": True}},
            {"id": "ch-d", "name": "Seen Again", "menuCheck": {"foundOnMenu": True}},
            {"id": "ch-e", "name": "Name Guess", "tagCheck": {"kind": "irish_name"}, "menuCheck": {"foundOnMenu": False}},
            {"id": "ch-f", "name": "Never Scanned", "menuCheck": {"foundOnMenu": True}}]
    RESULTS = {"ch-a": {"scanned": True, "reachable": False, "foundOnMenu": False},
               "ch-b": {"scanned": True, "reachable": True, "foundOnMenu": False, "incomplete": False},
               "ch-c": {"scanned": True, "reachable": True, "foundOnMenu": False, "incomplete": True},
               "ch-d": {"scanned": True, "reachable": True, "foundOnMenu": True},
               "ch-e": {"scanned": True, "reachable": False}}

    def test_a_venue_whose_site_was_not_read_or_only_partly_read_keeps_its_earlier_record(self):
        new = [{"id": "ch-d", "name": "Seen Again (new)"}]
        out = crawler.carry_over_unread(new, self.PREV, self.RESULTS.get, "2026-11-12T00:00:00+00:00")
        self.assertEqual([v["name"] for v in out], ["Seen Again (new)", "Unread Pub", "Partly Read Pub", "Never Scanned"])
        self.assertTrue(all(v["carriedOverFrom"] == "2026-11-12T00:00:00+00:00" for v in out[1:]), "says it was carried over, and from when")
        self.assertNotIn("carriedOverFrom", out[0])

    def test_a_site_read_in_full_that_no_longer_says_so_drops_the_venue_and_guesses_are_not_carried(self):
        out = crawler.carry_over_unread([], self.PREV, self.RESULTS.get, "x")
        names = [v["name"] for v in out]
        self.assertNotIn("Changed Pub", names)
        self.assertNotIn("Name Guess", names, "an Irish-name guess is not evidence read from a site")

    def test_nothing_changes_without_a_previous_file(self):
        new = [{"id": "ch-d"}]
        self.assertEqual(crawler.carry_over_unread(new, None, self.RESULTS.get, "x"), new)

    def test_the_scan_says_when_a_page_or_pdf_it_wanted_could_not_be_read(self):
        crawler._robots_cache.clear()
        home = b'<html><body><p>Welcome to our pub, open every day. ' + b"w" * 40 + b'</p><a href="/menu/">Menu</a></body></html>'
        server, base = page_server({"/": (200, {}, home), "/menu/": (500, {}, b"error")})
        self.addCleanup(stop, server)
        with mock.patch.object(crawler.guard, "fetch_page", side_effect=local_fetch):
            res = crawler.scan_venue_website({"website": base + "/"})
        self.assertFalse(res["foundOnMenu"])
        self.assertTrue(res["incomplete"], "the menu page could not be read")
        server2, base2 = page_server({"/": (200, {}, b"<html><body><p>Welcome to our pub, open every day. " + b"w" * 40 + b"</p></body></html>")})
        self.addCleanup(stop, server2)
        with mock.patch.object(crawler.guard, "fetch_page", side_effect=local_fetch):
            res2 = crawler.scan_venue_website({"website": base2 + "/"})
        self.assertFalse(res2["incomplete"], "a site with nothing more to read was read in full")


class MarkupAndCocktailTests(unittest.TestCase):
    """Regression (crawl of 2026-11-27, 14:30): Le Poids Public was Confirmed from a navigation label (aria-label="Guinness"), Pinte Pub & Club from
    a cocktail inside escaped JSON ("Guinness with drop shot of Baileys & Jameson"), and Banca had a hint from "Guinness-Schaum" (foam on a cocktail)."""

    LABEL = 'v1smN8"></a></li><li><a href="./#comp-l0fld357" aria-label="Guinness" class="v1smN8"></a></li></ol></nav></div><!--/$-->'
    SHOT = 'n&quot;:[0,&quot;Guinness with drop shot of Baileys &amp; Jameson&quot;],&quot;descri'
    FOAM = "Spencer Cola-Sirup, Angostura Bitter, Wild Turkey Bourbon, Lagavullin 12, Guinness-Schaum hoher Alkoholgehalt | rauchig"
    REAL_POST = 'item-action" aria-label="La Guinness a trouvé sa place derrière notre bar 🍺☘️'

    def test_regression_a_page_label_a_cocktail_in_escaped_json_and_a_foam_are_not_the_beer(self):
        for text in (self.LABEL, self.SHOT, self.FOAM):
            self.assertTrue(evidence.is_food_mention(text), text)
            self.assertEqual(evidence.serving_snippets([text]), [], text)
            self.assertEqual(evidence.website_mention_kind("pub", [text]), "mention", text)

    def test_a_sentence_a_visitor_reads_is_not_dropped_just_because_it_sits_in_a_label(self):
        self.assertFalse(evidence.is_food_mention(self.REAL_POST))
        self.assertFalse(evidence.is_food_mention("Guinness Draught 5dl CHF 9.00 | Kilkenny"))

    def test_the_stored_confirmations_become_no_guinness_found(self):
        for name, text in (("Le Poids Public", self.LABEL), ("Pinte Pub & Club", self.SHOT)):
            record = {"id": "ch-ov-" + name[:4], "name": name, "category": "pub", "city": "geneva", "lat": 46.2, "lng": 6.1,
                      "menuCheck": {"checked": True, "foundOnMenu": True, "typesFound": ["Guinness Draught (On Tap)"], "snippets": [text]}}
            v = evidence.sanitise_static_venue(record)
            self.assertEqual(app.compute_guinness_status(v)["statusLabel"], "No Guinness found", name)
