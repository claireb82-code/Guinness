"""
Tell the site owner when a visitor says a venue does NOT serve Guinness, so the owner can decide whether it should come off the list.

Nothing is removed automatically: three denials already turn a venue into "No Guinness found" on the map, but taking it off the list
altogether (``server/data/excluded_venues.json``) is the owner's call. The alert says what was reported, what the venue's status is now,
how many visitors have denied or confirmed it, and how to remove it.

Set ``ALERT_WEBHOOK_URL`` (an https address; treat it as a secret) to receive alerts:

* ntfy.sh   ``https://ntfy.sh/<a-long-random-topic>``: push notifications on your phone with the free ntfy app, no account needed;
* Slack     an incoming-webhook address (``https://hooks.slack.com/services/...``);
* Discord   a channel webhook address (``https://discord.com/api/webhooks/...``);
* anything else gets a JSON POST (``text``, ``content`` and the venue id).

Without it, nothing is sent. Sending never slows or breaks a visitor's report: it has a short timeout, every failure is swallowed (and
logged without the address), and at most ``MAX_PER_HOUR`` alerts go out per hour so a flood of reports cannot flood the owner.
"""

import json
import os
import re
import time
import unicodedata
import urllib.parse
import urllib.request
from collections import deque

import guard

WEBHOOK_ENV = "ALERT_WEBHOOK_URL"
MAX_PER_HOUR = 30
SEND_TIMEOUT = 4  # seconds
NOTE_MAX = 200
DENIALS_THAT_FLIP_THE_STATUS = 3  # see compute_guinness_status in app_server.py

_sent = deque()  # when each alert went out (this process only)


def reset():
    """Forget the hourly count (tests)."""
    _sent.clear()


def is_denial(serving_format):
    """A visitor's answer to "how is it served?" that means "it is not": exactly ``"none"``."""
    return serving_format == "none"


def _one_line(text, limit):
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(text or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _ascii(text):
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


def denial_message(venue, kind, note=None):
    """The alert text (plain, several short lines). ``kind`` is "report" (a visitor's report) or "added" (a venue added as not served)."""
    venue = venue if isinstance(venue, dict) else {}
    vid = venue.get("id") or ""
    name = _one_line(venue.get("name") or vid or "a venue", 80)
    summary = venue.get("guinnessSummary") or {}
    crowd = venue.get("crowdCheck") or {}
    where = " · ".join(x for x in (_one_line(venue.get("category"), 20), _one_line(venue.get("address"), 90)) if x)
    lines = [
        f"A visitor added a venue and says it does NOT serve Guinness: {name}"
        if kind == "added"
        else f"A visitor says there is NO Guinness at: {name}"
    ]
    if where:
        lines.append(where)
    if summary.get("statusLabel"):
        reason = f" ({_one_line(summary.get('reason'), 120)})" if summary.get("reason") else ""
        lines.append(f"Status now: {summary['statusLabel']}{reason}")
    lines.append(
        f"Denied by {int(crowd.get('deniedCount') or 0)} · Confirmed by {int(crowd.get('confirmedCount') or 0)} visitors "
        f"({DENIALS_THAT_FLIP_THE_STATUS} denials mark it \"No Guinness found\")"
    )
    note = _one_line(note, NOTE_MAX)
    if note:
        lines.append(f"Visitor note: “{note}”")
    if vid:
        lines.append(f"To take it off the list: add id {vid} to server/data/excluded_venues.json")
    query = urllib.parse.quote_plus(f"{name} {_one_line(venue.get('address'), 90)}".strip())
    lines.append(f"Map: https://www.google.com/maps/search/?api=1&query={query}")
    return "\n".join(lines)


def build_request(url, text, title, venue=None, kind="report"):
    """(headers, body bytes) in the form the webhook's service expects."""
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    if host == "ntfy.sh" or host.endswith(".ntfy.sh") or host.startswith("ntfy."):
        # Headers must be latin-1: the title is folded to ASCII (the body carries the real name).
        return {"Content-Type": "text/plain; charset=utf-8", "Title": _ascii(title)[:120] or "Guinness Guide", "Priority": "default", "Tags": "warning"}, text.encode("utf-8")
    if host == "hooks.slack.com":
        safe = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")  # no links, no @channel
        return {"Content-Type": "application/json"}, json.dumps({"text": safe}).encode("utf-8")
    if host in ("discord.com", "discordapp.com") and parts.path.startswith("/api/webhooks"):
        return {"Content-Type": "application/json"}, json.dumps({"content": text[:1900], "allowed_mentions": {"parse": []}}).encode("utf-8")
    payload = {"event": "guinness_denial", "kind": kind, "venueId": (venue or {}).get("id"), "venueName": (venue or {}).get("name"), "text": text, "content": text}
    return {"Content-Type": "application/json"}, json.dumps(payload).encode("utf-8")


def _post(url, headers, body, timeout):
    req = urllib.request.Request(url, data=body, headers={"User-Agent": "GuinnessGuideAlerts/1.0", **headers}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - https only, checked by send_denial_alert
        resp.read(0)


def _public_host(host):
    guard.resolve_public(host, 443)


def send_denial_alert(venue, kind, note="", *, env=None, post=None, check_host=None, now=None):
    """Send one alert. Never raises. Returns "sent", "not-configured", "refused" (not a public https address), "rate-limited" or "failed"."""
    env = os.environ if env is None else env
    url = str(env.get(WEBHOOK_ENV) or "").strip()
    if not url:
        return "not-configured"
    try:
        if not url.lower().startswith("https://"):
            raise guard.UnsafeURL("only https addresses are used")
        url = guard.normalize_http_url(url, max_len=500)
        (check_host or _public_host)(urllib.parse.urlsplit(url).hostname)
    except guard.CouldNotResolve:
        return "failed"
    except guard.UnsafeURL:
        return "refused"
    now = time.time() if now is None else now
    while _sent and now - _sent[0] > 3600:
        _sent.popleft()
    if len(_sent) >= MAX_PER_HOUR:
        return "rate-limited"
    _sent.append(now)
    try:
        text = denial_message(venue, kind, note)
        title = "Guinness Guide: 'no Guinness' report" + (f" - {venue.get('name')}" if isinstance(venue, dict) and venue.get("name") else "")
        headers, body = build_request(url, text, title, venue if isinstance(venue, dict) else None, kind)
        (post or _post)(url, headers, body, SEND_TIMEOUT)
        return "sent"
    except Exception as exc:  # noqa: BLE001 - an alert must never break the visitor's report; the address is a secret, so it is not logged
        print(f"[alerts] webhook failed: {type(exc).__name__}", flush=True)
        return "failed"
