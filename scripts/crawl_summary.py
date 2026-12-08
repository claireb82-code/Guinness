#!/usr/bin/env python3
"""
Summarise a website crawl for the pull request the monthly crawl workflow opens.

Compares the crawl results already on `main` with the fresh ones and says, in plain words, which venues were added, which are no
longer found, and which look wrong. The owner reads this before merging, so it is deliberately cautious:

* an added venue is flagged when its only "Guinness" text is an IPA/porter/Hop House 13, a dish or a record, or its website is on a
  foreign domain (a German pub chain's page is not a Swiss venue);
* a venue that disappeared is a "correct removal" when its old evidence would not pass today's rules (a dish, a name guess), and
  "check" when it had real evidence (so the crawl probably just failed to read its website this time).

    python3 scripts/crawl_summary.py --old old.json --new server/data/swiss_crawl_results.json --out summary.md --github-output "$GITHUB_OUTPUT"
"""

import argparse
import json
import math
import os
import re
import sys
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import evidence  # noqa: E402

# Country domains of the places our Swiss venues' lookalikes come from. Generic-use ones (.io, .tv, .co ...) are not listed.
FOREIGN_TLDS = {"de", "at", "fr", "it", "uk", "ie", "nl", "be", "es", "pl", "us", "cz", "dk", "se", "no"}
GITHUB_BODY_LIMIT = 60000
DUPLICATE_METRES = 150  # Flangans / Flanagan's (the same pub listed twice) were 8 m apart


def _venues(doc):
    rows = doc.get("confirmedVenues") if isinstance(doc, dict) else None
    return {v["id"]: v for v in (rows or []) if isinstance(v, dict) and isinstance(v.get("id"), str) and v["id"]}


def _snippets(v):
    return [x for x in ((v.get("menuCheck") or {}).get("snippets") or []) if isinstance(x, str)]


def _types(v):
    return [x for x in ((v.get("menuCheck") or {}).get("typesFound") or []) if isinstance(x, str)]


def _tag_kind(v):
    return (v.get("tagCheck") or {}).get("kind") if isinstance(v.get("tagCheck"), dict) else None


def _has_real_evidence(v):
    return bool(evidence.serving_snippets(_snippets(v))) or _tag_kind(v) == "osm_tag"


def _tld(url):
    try:
        host = (urlparse(url).hostname or "") if isinstance(url, str) else ""
    except ValueError:
        return ""
    return host.rsplit(".", 1)[-1].lower() if "." in host else ""


def _why(v):
    types = " ".join(_types(v))
    if evidence.serving_snippets(_snippets(v)):
        if "On Tap" in types:
            return "Guinness on tap, from its website"
        if "Cans" in types:
            return "Guinness cans or bottles, from its website"
        return "Guinness mentioned on its website"
    if _tag_kind(v) == "osm_tag":
        return "OpenStreetMap tags it as serving Guinness"
    if _snippets(v):
        return "its website text is not a serving mention"
    if _tag_kind(v) == "irish_name":
        return "Irish-sounding name only (website not read)"
    return "no evidence recorded"


def _flags(v):
    flags = []
    snippets = _snippets(v)
    if snippets and _tag_kind(v) != "osm_tag":
        if evidence.only_other_guinness_beers(snippets):
            flags.append("only a Guinness IPA, porter or Hop House 13 on its website (not the stout)")
        elif not evidence.serving_snippets(snippets):
            flags.append("its website names Guinness only as a dish, record, shot or event")
    tld = _tld(v.get("website"))
    if tld in FOREIGN_TLDS:
        flags.append(f"website is on a foreign domain (.{tld})")
    return flags


def _host(url):
    try:
        host = (urlparse(url).hostname or "") if isinstance(url, str) else ""
    except ValueError:
        return ""
    return host.lower().removeprefix("www.")


def _metres(a, b):
    try:
        la1, lo1, la2, lo2 = (math.radians(float(x)) for x in (a["lat"], a["lng"], b["lat"], b["lng"]))
    except (KeyError, TypeError, ValueError):
        return None
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))


def _duplicates_of(v, venues):
    """Other listed venues on the same website within DUPLICATE_METRES: probably one place listed twice."""
    host = _host(v.get("website"))
    if not host:
        return []
    out = []
    for o in venues.values():
        if o is v or _host(o.get("website")) != host:
            continue
        d = _metres(v, o)
        if d is not None and d <= DUPLICATE_METRES:
            out.append(o)
    return out


def _row(v):
    return {"id": v["id"], "name": v.get("name") or v["id"], "category": v.get("category") or "", "city": v.get("city") or "", "website": v.get("website") or ""}


def summarise(old_doc, new_doc):
    old, new = _venues(old_doc), _venues(new_doc)
    added, gone, carried = [], [], []
    for vid, v in new.items():
        if v.get("carriedOverFrom"):
            carried.append({**_row(v), "carriedOverFrom": v["carriedOverFrom"]})
        if vid not in old:
            twins = _duplicates_of(v, new)
            dup = [f"possible duplicate of {_code(twins[0].get('name') or twins[0]['id'])} (same website, a few metres away)"] if twins else []
            added.append({**_row(v), "why": _why(v), "flags": _flags(v) + dup})
    for vid, v in old.items():
        if vid not in new:
            check = _has_real_evidence(v)
            gone.append({**_row(v), "verdict": "check" if check else "correct",
                         "reason": "it had real evidence last time, so the crawl probably could not read its website" if check
                         else "its old evidence would not pass today's rules"})
    flagged = [a for a in added if a["flags"]]
    to_check = [g for g in gone if g["verdict"] == "check"]
    return {"old_total": len(old), "new_total": len(new), "added": added, "gone": gone, "carried_over": carried,
            "flagged": len(flagged), "to_check": len(to_check), "needs_attention": bool(flagged or to_check)}


def _code(text, limit=80):
    """User-supplied text goes in a code span with nothing that could become a link, HTML or a notification outside it."""
    text = re.sub(r"[\x00-\x1f\x7f`\[\]<>]", " ", str(text or ""))
    text = re.sub(r"\s+", " ", text.replace("|", "/")).strip()
    return "`" + (text[:limit] or "-") + "`"


def _site(row):
    try:
        host = urlparse(row["website"]).hostname or ""
    except ValueError:
        host = ""
    return _code(host.removeprefix("www.")) if host else ""


def _table(header, rows, limit):
    out = ["| " + " | ".join(header) + " |", "| " + " | ".join(":---" for _ in header) + " |"]
    out += ["| " + " | ".join(r) + " |" for r in rows[:limit]]
    if len(rows) > limit:
        out.append("")
        out.append(f"…and {len(rows) - limit} more.")
    return out


def render_markdown(s, limit=40):
    a, g, c = s["added"], s["gone"], s["carried_over"]
    lines = ["## Crawl summary", "",
             f"**Confirmed venues: {s['old_total']} → {s['new_total']}** "
             f"({len(a)} added, {len(g)} no longer found, {len(c)} kept from the previous crawl because their website could not be read this time)", ""]
    if s["needs_attention"]:
        doubts = []
        if s["flagged"]:
            doubts.append(f"{s['flagged']} added venue(s) look doubtful")
        if s["to_check"]:
            doubts.append(f"{s['to_check']} removed venue(s) had real evidence, so the crawl may simply not have read their websites")
        lines += ["⚠️ **Check before merging:** " + " and ".join(doubts) + ". This pull request is a draft until you have looked.", ""]
    else:
        lines += ["✅ Nothing looks wrong: every added venue has evidence that passes today's rules, and every removal is one the rules explain.", ""]
    if a:
        lines += [f"### Added ({len(a)})", ""]
        lines += _table(["Venue", "Type", "Why it is listed", "Doubts"],
                        [[_code(r["name"]), r["category"], r["why"] + (" · " + _site(r) if _site(r) else ""), "; ".join(r["flags"]) or "–"]
                         for r in sorted(a, key=lambda r: (not r["flags"], r["name"].lower()))], limit)
        lines.append("")
    if g:
        lines += [f"### No longer found ({len(g)})", ""]
        lines += _table(["Venue", "Type", "Verdict", "Why"],
                        [[_code(r["name"]), r["category"], "check" if r["verdict"] == "check" else "correct removal", r["reason"]]
                         for r in sorted(g, key=lambda r: (r["verdict"] != "check", r["name"].lower()))], limit)
        lines.append("")
    if c:
        lines += [f"### Kept from the previous crawl ({len(c)})", "", "Their websites could not be read this time, so the earlier result stays until they can.", ""]
        lines += _table(["Venue", "Type"], [[_code(r["name"]), r["category"]] for r in c], limit)
        lines.append("")
    lines += ["How to read this: a *correct removal* means the old entry only had a dish, a record or a name guess, which the crawler now ignores. "
              "*Check* means the old entry had real evidence, so look at the venue's website before accepting the removal. "
              "Generated by `scripts/crawl_summary.py`."]
    text = "\n".join(lines)
    return text if len(text) <= GITHUB_BODY_LIMIT else text[:GITHUB_BODY_LIMIT - 200] + "\n\n…(summary cut to fit GitHub's size limit)"


def _load(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--old", required=True)
    ap.add_argument("--new", required=True)
    ap.add_argument("--out", help="write the markdown here (default: print it)")
    ap.add_argument("--github-output", help="append draft=, added=, gone= lines for later workflow steps")
    ap.add_argument("--limit", type=int, default=40, help="rows per table")
    args = ap.parse_args(argv)
    s = summarise(_load(args.old), _load(args.new))
    md = render_markdown(s, args.limit)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(md + "\n")
    else:
        print(md)
    if args.github_output:
        with open(args.github_output, "a", encoding="utf-8") as f:
            f.write(f"draft={'true' if s['needs_attention'] else 'false'}\nadded={len(s['added'])}\ngone={len(s['gone'])}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
