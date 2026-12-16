# Real-chain E2E drivers and local test doubles

This folder holds the **external drivers and fixtures** behind the real-backend E2E scripts in
`frontend/scripts/` (`e2e-*.browser.mjs`). The scripts drive a real browser (headless Chrome via CDP),
a real Vite dev server and a real FastAPI/PostgreSQL backend. They do **not** replace `window.fetch`
and do **not** fabricate tokens. All accounts, articles, activities and mail addresses are synthetic;
nothing here is production data.

## Layout

| Path | Purpose |
| --- | --- |
| `_env.mjs` | Shared output/credential locations (`tests/e2e/.out/` by default) |
| `cdp-e2e-*.mjs` | CDP drivers for the 14 `frontend/scripts/e2e-*.browser.mjs` chains |
| `e2e-ingest.mjs` | Maintainer ingestion chain: real `official_events --import-records --write` CLI + real PG + API read-back |
| `support/create-onboarding-user.py` | Create/reset a synthetic `@stu.pku.edu.cn` account that has not finished onboarding; writes `onboarding-credentials.json` |
| `support/seed-content.py` | Seed 24 synthetic public articles (`E2E-SEED`) via the product ingestion path |
| `support/seed-activities.py` | Seed 2 synthetic dated activities (`E2E-ACTIVITY`) via the product ingestion path; writes `seed-activities.json` |
| `support/smtp-catcher.py` | Local SMTP (2525, STARTTLS) + HTTP (2526 `/latest`) catcher for the password-reset chain |
| `support/llm-stub.py` | Local OpenAI-compatible streaming stub (8899) — **not a language model**; only exercises the backend's HTTP/SSE path |
| `support/perf-load.mjs` | Dependency-free sequential baseline / stepped-concurrency probe |

Generated files (credentials, seed JSON, result JSON, mail dumps, cert/key) go to `tests/e2e/.out/`,
which is git-ignored. Do not commit them.

## Prerequisites

Run from the repository root. Tested on Windows (Git Bash + Python from `backend/.venv`):

- Node 22 (`node --test`, `WebSocket`, `fetch`) and Python 3.13 (`backend/.venv`)
- backend at `http://127.0.0.1:8000`, Vite at `http://127.0.0.1:8765`
- headless Chrome with CDP on `http://127.0.0.1:9222`
- a local PostgreSQL test database (`DATABASE_URL` for `backend`, `create-onboarding-user.py`, `seed-*.py`, `e2e-ingest.mjs`)

## 1. Prepare local data (synthetic only)

```bash
# optional: register the campus places catalogue used by the map / activity chains
cd backend && .venv/Scripts/python.exe -m app.services.content.catalog && cd ..

python tests/e2e/support/create-onboarding-user.py
python tests/e2e/support/seed-content.py
python tests/e2e/support/seed-activities.py
```

`create-onboarding-user.py` prints a random password and stores it in
`tests/e2e/.out/onboarding-credentials.json` (override with `E2E_OUT_DIR` / `E2E_CREDENTIALS`).
`seed-activities.py` writes `tests/e2e/.out/seed-activities.json` (override with `E2E_ACTIVITIES`).
The seed scripts default to a local dev database and respect `DATABASE_URL`; set it to your own
local test database.

## 2. Optional local test doubles

**Password-reset chain**

```bash
mkdir -p tests/e2e/.out/smtp
openssl req -x509 -newkey rsa:2048 -keyout tests/e2e/.out/smtp/key.pem \
  -out tests/e2e/.out/smtp/cert.pem -days 3 -nodes -subj "/CN=127.0.0.1" \
  -addext "subjectAltName=IP:127.0.0.1"
python tests/e2e/support/smtp-catcher.py        # SMTP 2525 + HTTP 2526
```

Start the backend with `SMTP_HOST=127.0.0.1 SMTP_PORT=2525 SMTP_FROM=noreply@e2e.local` and
`SSL_CERT_FILE=<repo>/tests/e2e/.out/smtp/cert.pem`.

**Agent chat chain**

```bash
python tests/e2e/support/llm-stub.py             # 127.0.0.1:8899
```

Start the backend with `AGENT_SESSION_SECRET=<local-only-secret>` and
`AGENT_LLM_BASE_URL=http://127.0.0.1:8899/v1`, `AGENT_LLM_API_KEY=local-e2e-llm-key`,
`AGENT_LLM_MODEL=local-e2e-model`. The stub only assembles a fixed reply from retrieved records;
it checks the retrieval/SSE plumbing, **not** real model quality.

Other chains use the real login form; set `AUTH_TEST_LOGIN_ENABLED=true` for the local backend if
you also run the existing account/test helpers.

## 3. Run a chain

```bash
node tests/e2e/cdp-e2e-calendar.mjs      # results: tests/e2e/.out/e2e-calendar-results.json
node tests/e2e/cdp-e2e-profile.mjs       # etc.
node tests/e2e/e2e-ingest.mjs            # maintainer CLI chain
node tests/e2e/support/perf-load.mjs http://127.0.0.1:8000
```

Each driver prints `PASS ...` / `FAIL ...` and its duration, writes a result JSON under
`tests/e2e/.out/`, and exits non-zero on failure. Override the output directory with `E2E_OUT_DIR`.

| Driver | Browser chain / use case |
| --- | --- |
| `cdp-e2e.mjs` | `e2e-favorites.browser.mjs` — favourite an activity |
| `cdp-e2e-content.mjs` | `e2e-content.browser.mjs` — content feed, load more, search |
| `cdp-e2e-onboarding.mjs` | `e2e-onboarding.browser.mjs` — first-login onboarding branch |
| `cdp-e2e-feedback.mjs` | `e2e-feedback.browser.mjs` — submit feedback / view progress |
| `cdp-e2e-calendar.mjs` | `e2e-calendar.browser.mjs` — monthly calendar |
| `cdp-e2e-profile.mjs` | `e2e-profile.browser.mjs` — edit profile |
| `cdp-e2e-password.mjs` | `e2e-password.browser.mjs` — change password |
| `cdp-e2e-detail.mjs` | `e2e-detail.browser.mjs` — activity detail / error states |
| `cdp-e2e-map.mjs` | `e2e-map.browser.mjs` — nearby activities on the map (CDP geolocation override) |
| `cdp-e2e-password-reset.mjs` | `e2e-password-reset.browser.mjs` — forgot-password reset (local SMTP catcher) |
| `cdp-e2e-agent-history.mjs` | `e2e-agent-history.browser.mjs` — conversation history list/search/open |
| `cdp-e2e-notifications.mjs` | `e2e-notifications.browser.mjs` — collect + notification preferences + inbox read |
| `cdp-e2e-article-bookmarks.mjs` | `e2e-article-bookmarks.browser.mjs` — bookmark an article |
| `cdp-e2e-agent-chat.mjs` | `e2e-agent-chat.browser.mjs` — ask the Agent (local model stub) |
| `e2e-ingest.mjs` | maintainer ingestion CLI (`official_events --import-records --write`) + API read-back |

Boundaries: these are single-machine, synthetic-data chains. The Agent model is a local stub,
the reset email goes to a local catcher, map geolocation is a CDP override, ingestion uses the
direct `--import-records` CLI rather than LLM splitting/OCR, and nothing here replaces
member review or real-user acceptance (acceptance-layer evidence is listed in
`docs/testing/验收层缺口清单.md`).

See `docs/testing.md` for the map of test layers and `docs/testing/` for the design/coverage
documents.
