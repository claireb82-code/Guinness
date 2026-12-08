# CLAUDE.md

Guidance for Claude Code and other AI assistants working in this repository. People should start with [README.md](README.md); the detail is in [docs/](docs/).

## What this is

The **Guinness Guide**: a map of where Guinness is served in Switzerland, with honest evidence for every venue. A Python standard-library server (`app_server.py`, run on Vercel through `api/index.py`) serves a React 18 + Vite UI (`src/`) and a Python-only standalone page (`public/standalone.html`). Data is bundled JSON in `server/data/`, plus community reports in Upstash/Vercel KV in production.

## Working rules (the owner's standing instructions)

- **Tests first.** Write the failing test, watch it fail, then fix. A bug fix needs a `regression:` test that fails on the old code. Document as you go: update the matching file in `docs/`, `scripts/README.md` and the docstring you touched in the same pull request.
- **Never push to `main`.** Work on a branch, open a pull request, and merge only when the owner says "merge N" and CI is green. After a merge, check that the production deploy is READY and serving that commit (`/api/config` shows `deployment.commit`).
- **Switzerland only. Guinness only** (the stout; a Guinness IPA, porter or Hop House 13 is not enough on its own).
- **Never claim "Confirmed" without evidence** we can point to. A venue the owner has reviewed (`server/data/reviewed_venues.json`, `excluded_venues.json`) is never listed for review again.
- **Try `www.` before calling a website dead**, and the other way round.
- **Keys and credentials never go in chat, code, logs or commits.** Use environment variables (see `.env.example`).
- Use one product name, **Guinness Guide**.

## Where to look

| Topic | Read |
| :--- | :--- |
| Labels, evidence tiers, what visitors see | [docs/evidence.md](docs/evidence.md) and `evidence.py` |
| Deploying, settings, alerts, checking a push went live | [docs/deploying.md](docs/deploying.md) |
| The monthly crawl and its PR | [docs/crawler.md](docs/crawler.md), `scripts/crawl_switzerland.py`, `scripts/crawl_summary.py` |
| REST endpoints | [docs/api.md](docs/api.md) |
| Security rules (SSRF guard, rate limits, validation) | [docs/security.md](docs/security.md), `guard.py` |
| Running the tests | [docs/testing.md](docs/testing.md) |
| File-by-file map | [docs/structure.md](docs/structure.md) |

## Commands

```bash
python3 app_server.py                  # API + standalone page on :3000
npm ci && npm run dev                  # React UI with hot reload on :5173 (proxies /api to :3000)
npm test                               # Python unittest + node --test (no network, no browser)
npm run test:e2e                       # builds, then Playwright browser tests
python3 -m pyflakes *.py scripts/*.py  # CI runs this too: no unused imports or variables
```

## Things that bite

- **`vercel.json` `includeFiles` must list every top-level Python module** (and stay under 256 characters). `tests/test_deploy.py` enforces it; add new modules there.
- **Install JavaScript packages with `npm ci`.** `package-lock.json` is committed; after changing `package.json` run `npm install` and commit both (`tests/test_repo.py` checks they agree).
- **The crawl workflow opens its own pull request** with a summary (`scripts/crawl_summary.py`). Read the *check* items before merging it; a crawl that could not read a site drops venues that were fine.
- **Evidence rules live in `evidence.py`** (dishes, shots, records, IPA/porter and markup never count as serving). Change them there, with tests in `tests/test_evidence.py`, not in the UI.
- **The standalone page (`public/standalone.html`) and the React UI are separate code.** A UI rule that must hold in both needs both updated and tested (`tests/e2e/`).
- **Venue text is third-party text.** Escape it before it reaches HTML or Markdown (see `esc()` in the UI, `_code()` in `scripts/crawl_summary.py`).
- Local servers started from a tool call die when the command ends; start them with `setsid nohup ... &` for browser tests.
- In the cloud sandbox GitHub is reached through `gh api` REST calls (no GraphQL, so no `gh pr`), and branch deletion is refused.
