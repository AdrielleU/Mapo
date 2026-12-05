# Data classification and flow (rules 4.1–4.7)

Reviewed: 2026-12-05

Each deployment holds its own data; the project itself runs no hosted service and holds no user data.

| Data | Class | Comes from | Stored in | Who can access (15.3) | Retention (21.4) |
|---|---|---|---|---|---|
| Business listings (name, address, phone, hours, website, ratings) | public | Google Maps | job store (SQLite in `data/`, or Postgres) and result files in `data/` | anyone who can reach the UI (login optional) | until the job is deleted |
| Reviews (text, reviewer names), owner info | PII | Google Maps | job store / `data/` | same | until the job is deleted |
| Found emails and social profiles | PII | Hunter.io, Apollo.io, RapidAPI, website scraping | job store / `data/` | same | until the job is deleted |
| AI lead scores, pitch summaries, review analysis | internal | LLM provider | job store / `data/` | same | until the job is deleted |
| Uploaded lead CSVs (de-duplication) | PII | operator upload | `data/` — unconfirmed whether kept after the job | same | unconfirmed |
| Exported results | PII | the app | CSV/JSON in `data/`, Google Sheets, S3, Postgres, webhook targets | whoever has access to that target | target's own policy |
| API keys, login, TOTP secret | confidential | operator | `.env`, `mapo.yaml` | operator | until changed |
| Sessions | confidential | login | server memory | — | session lifetime; cleared on restart |

## Encryption per data store (rules 14.1–14.12)
| Store | At rest | In transit | In backup | Keys held by |
|---|---|---|---|---|
| SQLite job store and `data/` files | not encrypted by the app; host disk encryption is the deployer's job — unconfirmed | local file | none shipped — unconfirmed | deployment operator |
| Postgres (optional profile) | volume `pgdata`, not encrypted by the app — unconfirmed | container network (no TLS configured) | none shipped — unconfirmed | deployment operator |
| S3 / Google Sheets outputs | provider default encryption | HTTPS | provider's | provider / operator account |
| Browser ↔ app | — | plain HTTP on port 8000; TLS only via the operator's reverse proxy | — | deployment's certificate |

## Third-party services that receive data (rules 20.2, 20.3)
| Service | Data it receives | Agreement (SOC 2 report / BAA / DPA) |
|---|---|---|
| Google Maps (scraped, via optional proxies) | search queries | not an API agreement — scraping; deployer's responsibility |
| Hunter.io, Apollo.io, RapidAPI | business domains and names | deployer's own account — unconfirmed |
| Anthropic, OpenAI, Google Gemini, or self-hosted vLLM | business records, reviews, ICP text | deployer's own account — unconfirmed |
| Google Sheets, AWS S3, Postgres, Slack/webhook URLs (optional outputs) | full result rows | deployer's own account — unconfirmed |
| Proxy providers (optional) | all scraper traffic | deployer's choice |

Classes: public · internal · confidential · PHI/PII.

## Rules for this project
- Test data is synthetic (4.3): tests build their records in code (`tests/*.py`); there are no data fixture files.
- Files of these types never enter git or images: csv, xls*, pdf, db, sqlite, zip, logs (.gitignore, .dockerignore). `.gitignore` covers `/data/` and `*.db`; add the other types (4.4).
