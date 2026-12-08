# Project Structure

Where things live.

```text
Guinness/
├── README.md                        # Overview, quick start and links to the docs
├── CLAUDE.md                        # Rules and map of the code for AI assistants working here
├── docs/                            # Detail: features, deploying, evidence, security, testing, crawler, API, this file
├── vercel.json                      # Vercel serverless routing & bundle configuration
├── api/
│   └── index.py                     # Vercel Python Serverless Function entrypoint
├── app_server.py                    # Zero-dependency Python 3 server + embedded Swiss dataset
├── alerts.py                        # Tells the owner when a visitor says a venue does not serve Guinness (webhook; stdlib only)
├── guard.py                         # SSRF-safe fetching, input validation, rate limiting (stdlib only)
├── geocode.py                       # Swiss address -> map position (Nominatim; stdlib only)
├── evidence.py                      # What counts as evidence for a venue; strips invented data from the bundled files (stdlib only)
├── storage.py                       # File + Upstash/Vercel-KV persistence for community data (stdlib only)
├── overture.py                      # Fills missing venue websites from the Overture extract (stdlib only)
├── overpass.py                      # Overpass API access: backup servers, retries, cache, friendly errors (stdlib only)
├── tests/                           # python3 -m unittest suites; tests/js (UI helpers), tests/e2e (browser), tests/fixtures
├── .github/workflows/test.yml       # CI: runs every test suite on push / PR
├── .github/workflows/crawl.yml      # Crawl venue websites (manual + monthly); pushes the result to a data/crawl-<date> branch
├── index.html                       # Vite React entry HTML
├── package.json                     # React/Vite build and test scripts (no Node server)
├── package-lock.json                # Exact JavaScript package versions; CI and Vercel install from it (npm ci)
├── public/
│   ├── standalone.html              # Self-contained React + Leaflet UI served by app_server.py (no Node needed)
│   └── manifest.webmanifest, icon*.png/svg   # Install-to-home-screen metadata and icons
├── scripts/
│   ├── check_deploy.py              # Checks which commit is live on a deployment (git push -> Vercel)
│   ├── import_overture.py           # Builds server/data/overture_ch.json from Overture Maps (needs pyarrow)
│   ├── README.md                    # Documentation for scripts & automation utilities
│   ├── check_google_maps.py         # Google Maps venue & review verifier / importer
│   ├── check_crawl_result.py        # Refuses a crawl that lost most of the known venues (used by crawl.yml)
│   ├── crawl_summary.py             # Describes a crawl's changes for the pull request crawl.yml opens
│   └── crawl_switzerland.py         # Nationwide Swiss OSM Overpass + website menu crawler
├── server/
│   └── data/                        # swiss_crawl_results.json (website scans), overture_ch.json (websites), excluded/reviewed/override lists, attribution
└── src/
    ├── App.jsx                      # Main React application component
    ├── main.jsx                     # React DOM bootstrap
    ├── safeUrl.js                   # http(s)-only link helper (mirrored in standalone.html)
    ├── cluster.js, order.js         # Numbered map-pin clusters; list order (best evidence first)
    ├── detailSections.js            # Which sections the venue panel shows, and the link to the page we read
    ├── layout.js, geo.js, price.js  # Phone/desktop layout rules, distances, price parsing
    ├── addPrompt.js, mapClick.js, nearMePref.js, advanced.js   # Small UI helpers (each has a test in tests/js)
    ├── leaflet-global.js            # Leaflet is bundled, not loaded from a CDN
    ├── styles.css                   # Styling and theme variables
    └── components/
        ├── AddVenueModal.jsx        # Modal for submitting new venues (opened by a single click on the map)
        ├── ApiKeyModal.jsx          # Modal for switching Map modes & Google API key
        ├── MapCanvas.jsx            # Leaflet / Google Maps interactive map canvas
        ├── PintIcon.jsx             # Custom SVG Guinness pint markers & badges
        └── VenueDetailPanel.jsx     # 3-pillar verification & crowdsource side panel
```
