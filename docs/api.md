# REST API Endpoints

Every endpoint the server answers.

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/config` | Returns regional presets (`CITY_PRESETS`), the **browser** map key (never the server key) and `communitySubmissions` (whether a database is available for reports / new venues) |
| `GET` | `/api/venues` | Returns filtered Swiss venues (`city`, `lat`, `lng`, `radius`, `scrapeMenus`) |
| `POST` | `/api/check-google-maps` | Checks Google Maps / Places or a Google Maps URL/query for Guinness and imports venues |
| `POST` | `/api/scan-switzerland` | Queries OpenStreetMap Overpass API live across Switzerland for Guinness/Irish pubs |
| `POST` | `/api/scan-menu` | Live-scrapes a specific venue's website or menu URL for Guinness variants & CHF price |
| `POST` | `/api/crowd-report` | Submits a community report: serving format (required), price, and Guinness 0.0 |
| `POST` | `/api/add-venue` | Adds a new hospitality venue to the map and optionally scrapes its menu URL |
| `GET` | `/api/geocode?q=` | Looks up a Swiss address (OpenStreetMap Nominatim, cached): `{found, lat, lng, label}`; 503 if the lookup service is busy |
| `POST` | `/api/relocate-venue` | Moves a visitor-added venue to its stored address (`{venueId}`); the visitor cannot supply coordinates |

---

All `POST` endpoints require `Content-Type: application/json` and answer errors as `{"error": "..."}` with status `400` (invalid input), `413` (body > 20 KB), `415` (wrong content type), `429` (rate limited, with `Retry-After`) or `503` (no database / database down). See [Security Notes](security.md).
