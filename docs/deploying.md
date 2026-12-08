# Deploying and operating

Putting the app on Vercel, the settings that matter, alerts, and checking that a push really went live.

## Deploying to Vercel

This repository is pre-configured for deployment to [Vercel](https://vercel.com): import the GitHub repository at [vercel.com/new](https://vercel.com/new) (or run `npx vercel --prod`). Serverless API & routing live in [`vercel.json`](../vercel.json) and [`api/index.py`](../api/index.py), which route all `/api/*` endpoints to `StoutScoutHandler` in [`app_server.py`](../app_server.py) and bundle the Swiss dataset **and the modules the function imports (`guard.py`, `storage.py`)**. If you add another local Python module, add it to `includeFiles` in `vercel.json` (a test, `tests/test_deploy.py`, fails if you forget).

### Before you go live — three settings that matter

**1. Community data needs a database.** Vercel functions only have a private, temporary `/tmp`, so crowd reports and community-added venues written there vanish on the next cold start and differ between visitors. Without a database, those two endpoints answer `503` ("Community submissions are not enabled…") instead of silently losing data, and `/api/config` reports `"communitySubmissions": false`.

To enable them, add an Upstash Redis database to the project (Vercel dashboard → **Storage** / **Marketplace** → *Upstash Redis*, free tier is enough). The integration normally creates `KV_REST_API_URL` and `KV_REST_API_TOKEN` (the app accepts `UPSTASH_REDIS_REST_URL` / `UPSTASH_REDIS_REST_TOKEN` too — check **Settings → Environment Variables** to see which names yours created, and add the missing pair yourself if neither exists), then **redeploy**. No code or dependencies change; [`storage.py`](../storage.py) talks to it over HTTPS. Data layout, caps (2,000 reports, 500 community venues) and failure behaviour are documented at the top of `storage.py`.

**2. Use two separate Google keys — and never put a server key where browsers can see it.**

| Variable | Used for | Restrict it to |
| :--- | :--- | :--- |
| `GOOGLE_MAPS_BROWSER_KEY` | Map tiles in the browser. **Sent to every visitor by `/api/config`**, so it must be public-safe. | *Maps JavaScript API* only + your site's HTTP referrers (`https://your-app.vercel.app/*`) |
| `GOOGLE_PLACES_API_KEY` | Server-side Places calls. **Never sent to browsers.** | *Places API (New)* only (no referrer restriction works for server calls; use a budget alert) |

On a Vercel deployment the legacy `GOOGLE_MAPS_API_KEY` is **ignored** (it used to be returned verbatim by `/api/config`). **If you previously set it in Vercel, treat it as public: restrict or rotate it in Google Cloud.** The server key is *not* used for anonymous visitors on a public deployment unless you set `ALLOW_PUBLIC_GOOGLE_LIVE=1`; visitors can still paste their own key into the "API Key / Mode" dialog, which bills them, not you. If you do enable it, set a Google Cloud budget alert and keep the rate limits below.

**3. Rate limits** (per client IP; shared across instances when the database is configured, otherwise per instance) protect your Google quota and the public Overpass service. Override via environment variables:

| Variable | Default | Protects |
| :--- | :--- | :--- |
| `RATE_LIMIT_WRITES_PER_HOUR` | `10` | `/api/crowd-report`, `/api/add-venue`, `/api/relocate-venue` |
| `RATE_LIMIT_SCANS_PER_10MIN` | `120` | `/api/scan-menu` (the "scan all" button sends one per venue), small OSM lookups, `/api/check-google-maps` without Google |
| `RATE_LIMIT_GOOGLE_PER_10MIN` | `15` | anything that calls Google Places |
| `RATE_LIMIT_HEAVY_PER_10MIN` | `3` | nationwide Overpass scan (`mode=osm_ch`) |

Over-limit requests get `429` with a `Retry-After` header; both UIs show the message. Set `RATE_LIMIT_DISABLED=1` only for local debugging.

### Alerts when a visitor says no Guinness

When a visitor reports that a venue does **not** serve Guinness (the "Tell us what you saw" form, or adding a venue as not served), the owner gets a message, so they can decide whether the venue should come off the list. Nothing is removed automatically: three denials already turn a venue into "No Guinness found" on the map, and taking it off altogether is done by adding its id to `server/data/excluded_venues.json`.

The message says what was reported, the venue's status now, how many visitors have denied or confirmed it, the visitor's note (cut to 200 characters, one line), the venue id to put in the exclusion list, and a map link. It contains nothing about the visitor.

Set the environment variable **`ALERT_WEBHOOK_URL`** (an `https` address, treated as a secret; in Vercel: Project Settings, Environment Variables, Production, then redeploy). Without it nothing is sent.
- **ntfy** (push notifications on your phone, free, no account): install the ntfy app, subscribe to a topic with a long random name, and set `https://ntfy.sh/<that topic>`. Anyone who knows the topic name can read the alerts, so make it long and random.
- **Slack**: an incoming-webhook address (`https://hooks.slack.com/services/...`). Links and `@channel` in a visitor's note are neutralised.
- **Discord**: a channel webhook (`https://discord.com/api/webhooks/...`); nobody can be @-mentioned through it.
- **Anything else** receives a JSON POST with `text`, `content`, `venueId` and `venueName`.

Safety: only public `https` addresses are used (a host that resolves to a private address is refused); there is a 4-second timeout and every failure is swallowed and logged without the address, so an alert problem never breaks a visitor's report; at most 30 alerts go out per hour per server instance. Code: `alerts.py`; tests: `tests/test_alerts.py`.

### Checking that a git push really went live

Vercel deploys automatically when the repository is connected: a push to the **Production Branch** (`main`) updates the live site, any other branch or PR gets its own **preview** URL. To confirm a deploy, the app reports the commit it is running in `/api/config`:

```json
"deployment": { "commit": "0123456789abcdef…", "commitShort": "0123456", "branch": "main", "environment": "production" }
```

(`environment` is `production`, `preview`, `development` or `local`; the values come from variables Vercel sets for every deployment, and only these four fields are exposed.) Compare it with the commit you pushed:

```bash
python3 scripts/check_deploy.py https://guinness-pi.vercel.app --head                       # is my current commit live?
python3 scripts/check_deploy.py https://guinness-pi.vercel.app --commit a1b2c3d --wait 300  # wait up to 5 min for the build
python3 scripts/check_deploy.py https://<preview-url> --head --environment preview          # check a preview
```

Exit status: `0` the commit is live · `1` a different commit (or an older deployment without this feature) is live · `2` bad usage or unreachable. Preview URLs are behind Vercel login by default, so check previews from the Vercel dashboard or disable protection for them. Tests: `tests/test_deploy_info.py`.

If a push does not deploy: the Vercel GitHub app may not have access to the repository (GitHub → Settings → Applications → Vercel → Configure), the Production Branch may not be `main` (Project → Settings → Git), or the connection may have broken when the repository was renamed. Environment variables are scoped per environment (Production / Preview / Development) and only apply to *new* deployments.
