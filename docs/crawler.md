# Nationwide Switzerland Crawler & Google Maps Venue Checker

Finding more venues: the website crawl, and the one-off Google place-ID tools.

## Finding more venues: the website crawl

The crawler (`scripts/crawl_switzerland.py`) asks OpenStreetMap for Swiss pubs, bars, restaurants and hotels, adds the website Overture Maps knows for venues OpenStreetMap lists without one, and reads each website looking for Guinness. A hit is real evidence (the page text is kept). It re-runs the nationwide OpenStreetMap query and a 120-worker website scanner across all 26 cantons:

```bash
python3 scripts/crawl_switzerland.py          # every pub/bar website plus 400 hotels/restaurants (about 2,000 sites)
python3 scripts/crawl_switzerland.py --all    # every website, restaurants and hotels too (about 8,000 sites, roughly 10 minutes)
```

Options: `--max-urls N`, `--no-overture`. It only fetches through the app's SSRF-safe fetcher (`guard.fetch_page`: public hosts only, TLS verified, size and time limits, never an address from a tag without validating it), honours each site's `robots.txt`, and uses the app's Overpass client (mirrors and retries). A pub or bar that names Guinness counts as serving it; a restaurant or hotel needs serving wording or a price, otherwise it becomes a *Possible* hint ("Its website mentions Guinness (not clearly on a menu)"), so a recipe or an event is never shown as Confirmed.

**Running it on GitHub (recommended):** Actions -> **Crawl venue websites** -> *Run workflow* (it also runs monthly). The job crawls, checks the result (`scripts/check_crawl_result.py` refuses a crawl that lost more than 30% of the venues we already know, which means it ran into network trouble; `tests/test_evidence.py` re-checks the data) and pushes the new `server/data/swiss_crawl_results.json` to a branch named `data/crawl-<date>`. It then **opens a pull request** whose description (from `scripts/crawl_summary.py`) lists the venues added, the venues no longer found (a *correct removal* when the old entry only had a dish, a record or a name guess; *check* when it had real evidence, so the crawl probably just could not read the site), venues kept from the previous crawl, and doubts such as a Guinness IPA being the only evidence, a foreign domain or a possible duplicate. The pull request is a **draft** when something needs a look, and the workflow starts the test checks for it itself (a pull request made with a workflow's own token does not start them). This needs Settings -> Actions -> General -> *Allow GitHub Actions to create and approve pull requests*; without it the branch is still pushed and the run summary tells you to open the pull request by hand.

The crawl takes about an hour, so its result is also saved as a downloadable workflow artifact (`crawl-results`, kept 14 days) before anything is published. The branch is built on `main`'s *current* tip plus only the results file: GitHub refuses a push made with a workflow's own token when the branch differs from `main` in `.github/workflows/`, which happened on 2026-12-08 when a pull request that changed a workflow was merged while the crawl was running.

To check bars, pubs, restaurants, cafés, and hotels on Google Maps (via Google Places API New `places:searchNearby` & `places:searchText`, or by cross-checking Swiss venues and Google Maps URLs), scrape their online menus for Guinness, and feed the verified input directly into the Guinness Finder:

```bash
python3 scripts/check_google_maps.py
```

See [`scripts/README.md`](../scripts/README.md) for full details on crawler options, Google Maps checking flags, output datasets, and git sync utilities.

## Google place IDs (one-off, manual)

`scripts/discover_google_places.py` (workflow **Discover Google place IDs**) searches Google Places (New) for Irish pubs, pubs and bars around 24 Swiss places and stores **only Google place IDs**, matched to venues we already have (`server/data/google_place_ids.json`). Google's terms allow place IDs to be stored but not most other content, so names, locations, ratings, reviews and website addresses are used in memory and never written. When a place has a website that names Guinness as served, the result keeps the place ID and what *the venue's own website* said (`findings`, for review; nothing is applied automatically). The venue's Google Maps link then opens that exact place (`query_place_id`). It is manual only (no schedule), has a hard request cap (`--max-requests`, default 240, about US$0.035 per request at most) and stops at the first quota or permission error. It needs the secret `GOOGLE_PLACES_API_KEY` (a key restricted to Places API (New)); also set a daily quota and a budget alert in Google Cloud. Tests: `tests/test_google_discovery.py` (fake Google; no network).
