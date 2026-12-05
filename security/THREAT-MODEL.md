# Threat model (rule 1.6) — keep it to one page; review when the architecture changes

Reviewed: 2026-12-05

Mapo is self-hosted software: each deployment runs its own copy (`docker-compose.yaml`). This model covers the
software as shipped in this repo.

## What we protect
- Scraped and enriched business records: names, phones, addresses, websites, owner info, reviews (with reviewer names), and found emails — mostly public business data, but emails of named people and reviewer names are PII.
- Uploaded lead CSVs used for de-duplication.
- API keys for enrichment, AI, Google Sheets, S3, proxies, and webhook URLs (`.env`, `mapo.yaml`).

## Entry points
- Web UI + REST API + WebSocket on port 8000 (`backend/server.py`), optional login (`backend/auth.py`).
- CLI (`run.py scrape|enrich`) and scheduled jobs (`backend/scheduler.py`).
- Outbound: Google Maps via the gosom binary and proxies; enrichment, AI and output targets.

## Trust boundaries
- Browser → (operator's reverse proxy) → FastAPI → SQLite/Postgres job store and `data/` files.
- App → Google Maps, scraped websites (untrusted HTML), Hunter/Apollo/RapidAPI, LLM providers, Sheets/S3/Postgres outputs, webhook URLs.

## Top threats and what stops them
| Threat | Mitigation | Rule |
|---|---|---|
| Anyone on the network runs scrapes or downloads results | optional login (username/password, constant-time compare, optional TOTP), HttpOnly SameSite=Lax cookie | 15.8 |
| Hostile website content breaks the scraper or the UI | scraping in a separate Go/Chromium process; untrusted pages treated as data | 7.7 |
| Leaked provider keys | keys in `.env` (gitignored) | 3.1 |
| Vulnerable dependency | lockfile; `pip-audit` in `.github/workflows/ci.yml` | 5.1, 7.1 |
| Results committed to git | `/data/` gitignored | 4.4 |

## Open risks
Tracked privately in the company risk register while unfixed; security acknowledged them on 2026-12-05: R-MAP-01, R-MAP-02, R-MAP-03, R-MAP-04, R-MAP-05.
Details are not published until fixed (then they move to the changelog).
