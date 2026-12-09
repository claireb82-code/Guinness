# Guinness Guide — Switzerland Venue & Menu Finder 🇨🇭🍺

A map of **pubs, bars, restaurants and hotels across Switzerland** that shows where **Guinness** is served, and how sure we are. Every venue is labelled from evidence we can point to: its own website or menu, OpenStreetMap, visitors' reports. Nothing is called *Confirmed* on a guess.

Live: https://guinness-pi.vercel.app (production deploys from `main`).

## What it does

- **Honest labels:** *Confirmed (on tap)*, *Confirmed (cans / bottles)*, *Possible*, *No Guinness found*, *Not checked yet*. Only the stout counts; a Guinness IPA, porter or Hop House 13 is not enough on its own.
- **Map and list:** numbered pin clusters, best-evidenced venues first, a "near me" view, phone-friendly one-pane-at-a-time layout, light and dark maps.
- **Visitors help:** anyone can confirm or deny Guinness at a venue, say how it is served and the price, or add a venue. Two "yes" reports confirm it and two "no" reports mark a venue *No Guinness found*, and the owner gets an alert so a wrong entry can be taken off the list.
- **Installable:** works as a home-screen app on phones.

The full feature list is in [docs/features.md](docs/features.md).

## Quick Start

### Run it locally

Needs only Python 3 (standard library). The API and the standalone page start on `http://localhost:3000`:

```bash
python3 app_server.py
```

To work on the React app (the UI deployed at `/` on Vercel) with hot reload, run the API as above and, in a second terminal:

```bash
npm ci
npm run dev      # http://localhost:5173, proxies /api to the Python server on port 3000
```

Run every test (Python and JavaScript; no network, no browser): `npm test`. Browser tests: `npm run test:e2e`.

**Optional Google keys (local development)**: copy [`.env.example`](.env.example) to `.env`. Anything deployed uses two separate keys; see [docs/deploying.md](docs/deploying.md).

## Documentation

| Read this | For |
| :--- | :--- |
| [docs/features.md](docs/features.md) | Everything the app does, in detail |
| [docs/evidence.md](docs/evidence.md) | How a venue gets its label, what visitors and the owner see, where the data comes from |
| [docs/deploying.md](docs/deploying.md) | Vercel setup, the settings that matter, alerts, checking a push went live |
| [docs/crawler.md](docs/crawler.md) | The monthly website crawl and the Google place-ID tools |
| [docs/api.md](docs/api.md) | Every REST endpoint |
| [docs/security.md](docs/security.md) | What protects the server, keys and visitors |
| [docs/testing.md](docs/testing.md) | The test suites and how to run them |
| [docs/structure.md](docs/structure.md) | Where things live |
| [scripts/README.md](scripts/README.md) | The command-line scripts |
| [CLAUDE.md](CLAUDE.md) | Rules and a code map for AI assistants working in this repository |

## Contributing

- Work on a feature branch and open a pull request into `main`; CI (`.github/workflows/test.yml`) must pass. `main` deploys to production on Vercel, so nothing is pushed to it directly.
- A behaviour change needs a test first (a bug fix needs a failing `regression:` test), and an update to the matching file in `docs/`, `scripts/README.md` and the module docstring it touches.
- JavaScript packages are pinned by `package-lock.json`. After changing `package.json`, run `npm install` and commit the lockfile with it (`tests/test_repo.py` checks they agree).
- Use one product name, **Guinness Guide**, in the UI and the docs, and Guinness-only wording (no other beers or countries yet).
