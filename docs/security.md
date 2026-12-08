# Security Notes

What protects the server, the keys and the visitors.

What the Python API ([`app_server.py`](../app_server.py) + [`guard.py`](../guard.py)) enforces — each point has tests in `tests/`:

- **No server-side request forgery.** Every venue-website fetch goes through `guard.fetch_page`: only `http(s)`; the hostname is resolved and **all** addresses must be public (no loopback, private, link-local/cloud-metadata, CGNAT, multicast, IPv4-mapped/NAT64/6to4 tricks); the connection is made to the *validated* IP (no DNS re-resolution), **every redirect hop is re-validated**, `file://`/`ftp://` redirects are refused, and downloads are capped at 1.5 MB with a hard 10 s wall-clock deadline (slow-drip servers are cut off). Unsafe URLs are reported as "not scanned", never as "no Guinness".
- **Submissions are validated and bounded**: JSON-only bodies (≤ 20 KB, which also blocks cross-site form posts), whitelisted enums, length limits, price normalised to `CHF 9.50`, coordinates must be inside Switzerland, websites must be public `http(s)` URLs (`javascript:`, `data:`, IP literals, `localhost` are rejected). Errors come back as readable JSON, never a dropped connection.
- **No result poisoning.** A menu scan is only *saved* for a known venue and only when the scanned page is on that venue's own site; otherwise the caller sees their result but nothing is stored for other visitors. Spoofed Google Maps links (e.g. `google.com.evil.com`) are replaced by a safe search link.
- **No scripted links.** Both UIs only ever link to `http(s)` website URLs (`safeHttpUrl`; a test keeps `standalone.html` and `src/safeUrl.js` identical and checks no website `href` bypasses it). All other venue text is HTML-escaped / rendered by React.
- **Keys**: see "Deploying to Vercel" above. `/api/config` never returns a server key.

**Not covered / known limitations**

- Rate limits are per client IP; a determined attacker with many IPs is not stopped. They bound accidental and casual abuse and your Google bill together with a budget alert.
- Community submissions are unauthenticated by design. Capped list sizes bound the damage; add moderation or sign-in before relying on them.
- The Redis REST client is exercised against a fake server in tests (the Upstash protocol as documented), **not yet against a live Upstash instance** — deploy and submit one test report to confirm.
