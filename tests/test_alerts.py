"""Alerts to the site owner when a visitor says a venue does NOT serve Guinness, so the owner can decide whether it should come off the list."""

import json
import os
import unittest
from unittest import mock

import alerts
import app_server
from tests.test_api import ApiTestCase

VENUE = {
    "id": "ch-ov-123", "name": "Paddy's Pub", "category": "pub", "address": "Bahnhofstrasse 1, 8001 Zürich", "city": "zurich",
    "guinnessSummary": {"status": "likely_serves", "statusLabel": "Possible", "reason": "Irish-sounding name only: its website was read and doesn't mention Guinness"},
    "crowdCheck": {"confirmedCount": 1, "deniedCount": 2},
}
NTFY = "https://ntfy.sh/guinness-guide-secret-topic"
SLACK = "https://hooks.slack.com/services/T000/B000/XXXX"
DISCORD = "https://discord.com/api/webhooks/123/abc"
GENERIC = "https://example.org/hook/abc"


class SendRecorder:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def __call__(self, url, headers, body, timeout):
        self.calls.append({"url": url, "headers": headers, "body": body, "timeout": timeout})
        if self.fail:
            raise OSError("webhook is down")


def send(url=NTFY, venue=VENUE, kind="report", note="", post=None, **kw):
    return alerts.send_denial_alert(venue, kind, note, env={"ALERT_WEBHOOK_URL": url} if url is not None else {}, post=post or SendRecorder(), check_host=lambda host: None, **kw)


class MessageTests(unittest.TestCase):
    def test_only_a_no_is_a_denial(self):
        self.assertTrue(alerts.is_denial("none"))
        for fmt in ("draught", "cans_bottles", "unknown", "", None, "None "):
            self.assertFalse(alerts.is_denial(fmt), repr(fmt))

    def test_the_message_says_who_what_and_how_to_remove_it(self):
        text = alerts.denial_message(VENUE, "report", "They only pour Murphy's now")
        for needle in ("Paddy's Pub", "Bahnhofstrasse 1", "Possible", "Denied by 2", "Confirmed by 1", "Murphy's", "ch-ov-123", "excluded_venues.json", "google.com/maps"):
            self.assertIn(needle, text)

    def test_regression_the_message_quotes_the_threshold_the_status_rule_really_uses(self):
        """The alert once hard-coded its own number; it must follow evidence.DENIALS_FOR_NO_GUINNESS."""
        import evidence
        text = alerts.denial_message(VENUE, "report")
        self.assertIn(f"({evidence.DENIALS_FOR_NO_GUINNESS} denials mark it", text)
        with mock.patch.object(evidence, "DENIALS_FOR_NO_GUINNESS", 7):
            self.assertIn("(7 denials mark it", alerts.denial_message(VENUE, "report"))

    def test_a_note_is_cut_short_and_cannot_add_lines_or_control_characters(self):
        text = alerts.denial_message(VENUE, "report", "x" * 600 + "\nSECOND\r\n\x00\x07line")
        note_line = next(line for line in text.splitlines() if line.startswith("Visitor note"))
        self.assertLessEqual(len(note_line), 260)
        self.assertNotIn("\x00", text)
        self.assertNotIn("\x07", text)
        self.assertEqual(sum(1 for line in text.splitlines() if "SECOND" in line), 0, "the note stays on one line (and is cut before the second one)")

    def test_a_new_venue_added_as_not_served_says_so(self):
        text = alerts.denial_message(VENUE, "added")
        self.assertIn("added", text.lower())

    def test_missing_fields_never_break_the_message(self):
        text = alerts.denial_message({"id": "x"}, "report", None)
        self.assertIn("x", text)
        self.assertNotIn("None", text)


class RequestFormatTests(unittest.TestCase):
    def test_ntfy_gets_plain_text_and_ascii_headers(self):
        rec = SendRecorder()
        self.assertEqual(send(NTFY, venue={**VENUE, "name": "Café Zürich — Ünïcode"}, post=rec), "sent")
        call = rec.calls[0]
        self.assertEqual(call["url"], NTFY)
        self.assertIn("Café Zürich", call["body"].decode("utf-8"))
        for k, v in call["headers"].items():
            v.encode("latin-1")  # urllib encodes headers as latin-1: this must not raise
        self.assertIn("Title", call["headers"])

    def test_slack_gets_json_with_markup_neutralised(self):
        rec = SendRecorder()
        send(SLACK, note="<!channel> <https://evil.example|click> & more", post=rec)
        payload = json.loads(rec.calls[0]["body"])
        self.assertEqual(rec.calls[0]["headers"]["Content-Type"], "application/json")
        self.assertNotIn("<!channel>", payload["text"])
        self.assertNotIn("<https://evil.example", payload["text"])
        self.assertIn("&amp;", payload["text"])

    def test_discord_gets_json_and_may_not_mention_anyone(self):
        rec = SendRecorder()
        send(DISCORD, note="@everyone look", post=rec)
        payload = json.loads(rec.calls[0]["body"])
        self.assertIn("content", payload)
        self.assertEqual(payload["allowed_mentions"], {"parse": []})

    def test_any_other_webhook_gets_generic_json(self):
        rec = SendRecorder()
        send(GENERIC, post=rec)
        payload = json.loads(rec.calls[0]["body"])
        self.assertEqual(payload["event"], "guinness_denial")
        self.assertEqual(payload["venueId"], "ch-ov-123")
        self.assertTrue(payload["text"] and payload["content"])


class SafetyTests(unittest.TestCase):
    def setUp(self):
        alerts.reset()

    def test_without_a_webhook_nothing_happens(self):
        rec = SendRecorder()
        self.assertEqual(send(None, post=rec), "not-configured")
        self.assertEqual(send("", post=rec), "not-configured")
        self.assertEqual(rec.calls, [])

    def test_only_public_https_addresses_are_used(self):
        rec = SendRecorder()
        for bad in ("http://ntfy.sh/topic", "ftp://x.example/h", "javascript:alert(1)", "https://user:pw@x.example/h", "not a url", "https://"):
            self.assertEqual(send(bad, post=rec), "refused", bad)
        self.assertEqual(rec.calls, [])

    def test_a_host_that_resolves_to_a_private_address_is_refused(self):
        rec = SendRecorder()

        def private(host):
            raise alerts.guard.UnsafeURL("private address")

        self.assertEqual(alerts.send_denial_alert(VENUE, "report", "", env={"ALERT_WEBHOOK_URL": "https://intranet.example/h"}, post=rec, check_host=private), "refused")
        self.assertEqual(rec.calls, [])

    def test_a_failing_webhook_never_raises_and_is_quick(self):
        rec = SendRecorder(fail=True)
        self.assertEqual(send(post=rec), "failed")
        self.assertLessEqual(rec.calls[0]["timeout"], 5)

    def test_a_flood_is_capped_per_hour(self):
        rec = SendRecorder()
        results = [send(post=rec, now=1000.0 + i) for i in range(alerts.MAX_PER_HOUR + 5)]
        self.assertEqual(results.count("sent"), alerts.MAX_PER_HOUR)
        self.assertEqual(results.count("rate-limited"), 5)
        self.assertEqual(send(post=rec, now=1000.0 + 3700), "sent", "the hour passes, alerts resume")


class HandlerTests(ApiTestCase):
    """The real request handler: a 'no' triggers one alert; a 'yes' does not; an alert problem never breaks the visitor's report."""

    def setUp(self):
        super().setUp()
        alerts.reset()

    def post_with_alert(self, path, body, side_effect=None):
        with mock.patch.object(app_server.alerts, "send_denial_alert", side_effect=side_effect or (lambda *a, **k: "sent")) as fake:
            result = self.post(path, body)
        return result, fake

    def test_a_visitor_report_of_no_alerts_the_owner_with_the_venue_and_the_note(self):
        (status, data, _), fake = self.post_with_alert("/api/crowd-report", {"venueId": "v-known", "servingFormat": "none", "note": "closed down"})
        self.assertEqual(status, 200)
        self.assertEqual(fake.call_count, 1)
        venue, kind, note = fake.call_args.args[:3]
        self.assertEqual((venue["id"], kind, note), ("v-known", "report", "closed down"))
        self.assertEqual(venue["crowdCheck"]["deniedCount"], 1, "the alert carries the count including this report")

    def test_a_report_that_it_is_served_does_not_alert(self):
        for fmt in ("draught", "cans_bottles"):
            (status, _, _), fake = self.post_with_alert("/api/crowd-report", {"venueId": "v-known", "servingFormat": fmt})
            self.assertEqual(status, 200)
            fake.assert_not_called()

    def test_a_new_venue_added_as_not_served_alerts_the_owner(self):
        body = {"name": "Nope Pub", "lat": 47.37, "lng": 8.54, "category": "pub", "city": "zurich", "servingFormat": "none"}
        (status, data, _), fake = self.post_with_alert("/api/add-venue", body)
        self.assertEqual(status, 200)
        self.assertEqual(fake.call_count, 1)
        self.assertEqual((fake.call_args.args[0]["name"], fake.call_args.args[1]), ("Nope Pub", "added"))

    def test_a_new_venue_added_as_served_does_not_alert(self):
        body = {"name": "Yes Pub", "lat": 47.37, "lng": 8.54, "category": "pub", "city": "zurich", "servingFormat": "draught"}
        (status, _, _), fake = self.post_with_alert("/api/add-venue", body)
        self.assertEqual(status, 200)
        fake.assert_not_called()

    def test_an_alert_that_blows_up_never_breaks_the_visitors_report(self):
        (status, data, _), fake = self.post_with_alert("/api/crowd-report", {"venueId": "v-known", "servingFormat": "none"}, side_effect=RuntimeError("boom"))
        self.assertEqual(status, 200)
        self.assertEqual(fake.call_count, 1)
        self.assertEqual(self.backend.load()["crowdReports"]["v-known"][0]["servingFormat"], "none", "the report was still saved")

    def test_the_webhook_address_is_never_exposed_by_the_api(self):
        with mock.patch.dict(os.environ, {"ALERT_WEBHOOK_URL": NTFY}):
            status, data, _ = self.call("GET", "/api/config")
        self.assertNotIn("ntfy", json.dumps(data))
        self.assertNotIn("ALERT", json.dumps(data))


if __name__ == "__main__":
    unittest.main()
