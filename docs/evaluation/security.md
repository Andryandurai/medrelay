# Security model and verification

Measured at commit `407e737` (9 Dec 2026; independent review on 9-10 Dec, section 11). Every number below was
**measured** on Windows 11 (a loaded laptop, so timings are noisy; sizes are exact). Simulated data only. Commands to
reproduce everything are in [section 8](#8-how-to-reproduce). Section 3.10, the rows marked "10 Dec" in sections 1
and 2, the bandit re-run in section 5, section 7 item 13 and the status notes in section 10 reflect the current
`main` (10 Dec 2026, commit `fecae83`).

**Before these changes** (commit `574c525`): argon2, JWT with expiry, RBAC and the audit chain already existed,
but responses carried no security headers or CSP, CORS allowed every method/header with credentials, an
unset `JWT_SECRET` fell back to a secret published in the repo, login had no attempt limit and answered
unknown emails 50× faster than wrong passwords, request bodies were unbounded (except the 2 MB upload
check after reading), nothing was compressed or cache-controlled, and the container ran as root.

**Independent adversarial review** (9 Dec 23:35 to 00:50 IST, resumed 10 Dec 06:05 to 06:45 IST,
[section 11](#11-independent-adversarial-review)): every measurement and scan below was re-run by an independent reviewer,
22 attack tests were added, and five real defects were fixed: parallel requests could get past the login limit
(24 of 30 guesses went through, limit 10); parallel argon2 checks had no memory bound (+1.2 GiB peak for 20 at
once, too much for a 512 MB host); every blocked guess at a demo account still ran a full argon2 check, so the
limiter did not bound that work; any SPA URL starting with `/redoc` (e.g. `/redoc-x`) was served under the relaxed
API-docs CSP, which allows inline scripts; and behind a proxy only the first `X-Forwarded-For` header line was
read, so a client's own line could choose its per-IP key.

## 1. Scorecard

| Control | Result (measured) | Code | Test / evidence |
|---|---|---|---|
| Every API endpoint authenticated | **65 / 65** non-public `/api/v1` operations return 401 to anonymous **and** forged-token callers (68 operations; 3 public on purpose: health, login, demo cards) | `app/core/rbac.py` | `security/test_auth_coverage.py` walks the real route table |
| JWT | HS256 pinned; `sub`, `iat`, `exp`, `iss`, `aud` required and verified; `alg:none`, HS512, tampered, foreign-key, public-dev-key, expired, wrong/missing iss/aud, malformed: **all rejected** (21 cases) | `app/core/security.py` | `test_jwt_and_secret.py` |
| No public signing key | `JWT_SECRET` unset or a committed placeholder → random 384-bit per-process secret + warning; secret never logged (`repr=False`) | `app/core/config.py` | `test_jwt_and_secret.py` |
| Login brute force | 10 failures / 5 min per client IP **and** per email → **429 + Retry-After** (live: 10× 401 then 429, `retry-after: 288`). Holds under parallel requests: 30 wrong passwords sent at once → exactly **10× 401 + 20× 429** (before the review fix: 24× 401). A remote client cannot choose its per-IP key: socket peer, or the proxy-appended `X-Forwarded-For` entry read across all header lines (review fix; callers on the same machine: section 7, item 3) | `app/core/ratelimit.py`, `app/api/v1/auth.py` | `test_login_rate_limit.py` (11 tests), `test_attack_scenarios.py` |
| No account enumeration | same status + body for unknown email and wrong password; timing equalised (below) | `app/api/v1/auth.py` | `test_unknown_email_and_wrong_password_look_identical` |
| Memory under parallel logins | at most 2 argon2 hashes at once (each needs 64 MiB): 20 parallel checks raise the process peak by **65 MiB** (before the review fix: **1,218 MiB**); wall time 0.1 to 0.4 s longer for 20 at once (review re-runs: 1.32 to 1.85 s capped vs 1.24 to 1.45 s uncapped; noisy, loaded machine) | `app/core/security.py` | `test_parallel_password_checks_are_capped` + section 11 |
| Security headers + CSP | on every response (API, SPA, assets, 404, 413, 500); real SPA in Edge: **15 routes, 0 CSP violations, 0 console errors, every map-tile request OK** (2 runs: 12/12 and 16/16); review re-run 10 Dec on the main tree's newer SPA build (06:03, adds `/methodology`, `/data`): **17 routes, 0 violations, 0 console errors, 16/16 tiles**. The relaxed docs CSP applies to exactly `/api/v1/docs` and `/redoc` (review fix) | `app/core/middleware.py` | `test_headers_csp_cache.py` + `csp_browser_check.mjs` + `test_docs_policy_only_on_the_docs_pages` |
| Inline script allowed by hash only | `script-src 'self' 'sha256-n4Pw…qhM='` computed at startup from the built `index.html` (no `'unsafe-inline'` / `'unsafe-eval'` for scripts) | `app/core/middleware.py` | `test_spa_csp_contains_the_hash_of_the_inline_script` |
| Request size | bodies > 3 MB → **413** (declared length and chunked streams; uploads included) | `app/core/middleware.py` | `test_limits_errors_gzip.py` |
| Error hygiene | unhandled exception → `{"detail": "Internal error"}`, no stack trace; full trace in the server log | `app/core/middleware.py` | `test_unhandled_error_returns_a_generic_500` |
| CORS | dev origins only (settings); production same-origin (`CORS_ORIGINS=""` in the image); `*` ignored | `app/core/middleware.py` | `test_cors_only_for_configured_dev_origins` |
| Efficiency: gzip | `/risks` 142,822 → 9,787 B (**−93 %**), `/models/metrics` 177,889 → 13,183 B (−93 %), main JS 505,355 → 160,443 B | `app/core/middleware.py` | `test_large_json_is_gzipped` |
| Efficiency: caching | `/assets/*` `public, max-age=31536000, immutable`; `index.html` `no-cache` | `app/main.py` | `test_hashed_assets_are_immutable_and_index_is_revalidated` |
| Container | non-root uid 1000, read-only app dir, writable `/tmp` only, HEALTHCHECK via urllib, no compiler/Node in the runtime stage, `$PORT` (default 8080) | `Dockerfile`, `.dockerignore` | review (not built locally, see 7) |
| Scans | bandit: 0 open HIGH/MEDIUM in app code (1 HIGH reviewed); 10 Dec re-run on the current `main`: **0 issues at any severity** (`-l`), 4 suppressed by a `# nosec` with its reason (section 5); pip-audit **0 vulns / 54 pinned packages**; npm prod: 1 moderate; secrets: **0** high-confidence hits in 405 files and **101 commits** of history (reviewer re-run 23:51 IST: same gates, 406 files, 110 commits) | `scripts/security_scan.ps1` | section 5 |
| Tests | `security`: **79** (57 by the builder + 22 review attack tests); full backend suite on the final code: **626 passed / 0 failed / 0 skipped** (review re-run, 10 Dec; the builder's run before the review: 604); existing Playwright e2e against the hardened server (CSP on, builder's run): **9 / 9 passed** (demo flow 1-8, page sweeps incl. dark mode + Tamil, RBAC) | `backend/app/tests/security/`, `e2e/tests/` | |
| 10 Dec hardening (current `main`) | demo tokens refused once demo mode is off (401), explicit other facility (403), reset only in demo mode (404), one simulation write at a time and transfer race (409), id, body and budget bounds (422), copilot throttle (429), strict SPA CSP | section 3.10 | one test per control, listed in 3.10 |

## 2. Threat model

**Assets.** (1) Integrity of stock, transfer and purchase decisions (a forged approval moves real medicine in a
real deployment); (2) approval authority (who may approve what, for which facility); (3) the audit trail;
(4) accounts and the JWT signing key; (5) the optional Gemini API key; (6) availability of the public demo.
There is no real patient or personal data: all people, facilities and numbers are simulated (plan 12.1).

**Actors.** A1 anonymous internet user of the public demo URL; A2 a signed-in low-privilege user (pharmacist,
auditor) trying to act beyond their role or facility; A3 an insider with database access (rewriting history);
A4 an attacker injecting script or content into the SPA (XSS, clickjacking, malicious third-party content);
A5 the LLM provider (data leaving the system); A6 a network attacker (TLS is terminated by the platform).

**Trust boundaries.** Browser ↔ platform proxy (TLS) ↔ container (FastAPI + SQLite file in `/tmp`);
container → Gemini API (optional, server-side only); browser → `tile.openstreetmap.org` (images only).

| STRIDE | Threat (actor) | Controls | Residual |
|---|---|---|---|
| **S**poofing | Guess a password (A1); forge or replay a token (A1/A2); mint a token with the public dev secret (A1); keep using a demo token after demo mode is switched off (A1, 10 Dec) | argon2id; sliding-window lockout per IP + per email with 429; HS256 pinned with iss/aud/exp required; placeholder secrets replaced by a random secret at startup; a demo account's token gets 401 once `DEMO_MODE` is off (3.10) | Demo passwords are public in demo mode (by design); 12 h token lifetime, no revocation list |
| **T**ampering | Approve beyond threshold / other facility (A2); edit audit rows (A3); inject oversized or malformed input (A1/A2); send the same transfer action twice at once (A2, 10 Dec) | RBAC on every endpoint (65/65 tested) + facility scope + server-side state machine with re-checked constraints; the transfer row is claimed before each transition, so a parallel duplicate gets 409 (3.10); audit hash chain + HMAC checkpoints + external receipts; Pydantic validation, bounded ids, quantities, reasons and list sizes, finite budgets (422, 3.10), settings RANGES, CSV validator (dry run before apply), 3 MB body cap, 2 MB/5000-row upload caps | An insider holding both the DB and `JWT_SECRET` can re-sign checkpoints (receipts kept outside still detect it) |
| **R**epudiation | Deny an approval or edit (A2); erase the trail with "Reset demo" outside the demo (admin, 10 Dec) | Every state change writes `audit_log` (who, when, before/after, reason) inside the chain; `POST /sim/reset` answers 404 unless `DEMO_MODE=true` (3.10) | Single-node clock; in the public demo a reset still erases the trail (by design: it restores the seed) |
| **I**nformation disclosure | Account enumeration (A1); stack traces (A1); pharmacist reads other facilities (A2); PII to the LLM (A5); secrets in the public repo (all) | identical 401 text and argon2 work for unknown users; generic 500; facility scope (403/404, D23; since 10 Dec an explicit other `facility_id` gets 403 on every endpoint, 3.10); facts-only prompts with user names/emails stripped and copilot redaction; `.env` ignored, `repr=False`, history scan; `Cache-Control: no-store` on API data; `Referrer-Policy` | Health endpoint shows router names and demo/LLM flags (used by the login page) |
| **D**enial of service | Huge bodies (A1); login flooding to lock out the demo (A1); memory growth via email sprays (A1); copilot question floods (A1/A2, 10 Dec); parallel simulation writes (A2, 10 Dec) | 413 before reading; bounded limiters (10,000 keys, LRU); demo accounts with the published password are exempt from the login lockout in DEMO_MODE; copilot: 30 questions per user per minute, then 429 + `Retry-After` (3.10); one simulation write at a time, a second gets 409 (3.10); gzip only ≥ 1 KB | One container, one worker; no rate limit on the other endpoints (all need a token). The copilot limit counts per user id and the six demo accounts are shared, so one visitor can block the copilot for everyone on the same demo account (7, item 13) |
| **E**levation of privilege | XSS stealing the token from localStorage (A4); clickjacking an approve button (A4); calling an admin endpoint as a pharmacist (A2) | strict CSP (no inline/eval scripts, hash-pinned pre-paint script, no inline style attributes, `object-src 'none'`, `base-uri 'self'`), React escaping, no `dangerouslySetInnerHTML` in the SPA; `frame-ancestors 'none'` + `X-Frame-Options: DENY`; `require_permission` on every mutating route | None in the SPA policy (no `'unsafe-inline'` since 10 Dec, 3.4); the two API docs pages keep `'unsafe-inline'` (7, item 6) |

## 3. Controls implemented (with file references)

### 3.1 Passwords and tokens: `backend/app/core/security.py`, `backend/app/core/config.py`
- **argon2id** via `argon2-cffi` 25.1 defaults (RFC 9106 low-memory profile: t=3, m=64 MiB, p=4, 16-byte salt).
- **JWT**: `create_token` adds `iss` (`medrelay`) and `aud` (`medrelay-web`); `decode_token` pins
  `algorithms=["HS256"]`, requires `sub, iat, exp, iss, aud` and verifies signature, expiry, issuer and
  audience. Any failure returns `None` → 401 in `get_current_user` (`app/core/rbac.py`).
- **Signing key**: before this change an unset `JWT_SECRET` meant signing with
  `dev-only-insecure-secret-change-me`, a value published in the repository, so anyone could mint an ADMIN
  token and forge audit checkpoints (their HMAC key is derived from the same secret). Now `Settings`
  replaces that value, the empty string and the `.env.example` placeholder with `secrets.token_urlsafe(48)`
  (once per process), logs one warning, and keeps the secret out of `repr` (also `gemini_api_key`). Secrets
  shorter than 32 characters are kept but warned about. `render.yaml` (the live host) generates a random
  `JWT_SECRET` on Render (`generateValue: true`); on any other host, set it in the platform's secret store
  (`docs/DEPLOYMENT.md`).

### 3.2 Brute-force protection: `backend/app/core/ratelimit.py`, `backend/app/api/v1/auth.py`
- `SlidingWindowLimiter`: per key a deque of failure times; blocked once a key holds `LOGIN_MAX_FAILURES`
  (10) failures in `LOGIN_WINDOW_SECONDS` (300); `Retry-After` = seconds until the oldest counted failure
  leaves the window (rounded up, never 0 while blocked). Thread-safe, at most 10,000 keys (LRU eviction);
  emptied at every server start (`lifespan`), which also keeps test clients independent.
- **Atomic check and count** (review fix): `login` calls `acquire()`, which checks the limit and records the
  attempt in one locked step *before* the slow argon2 check; a right password gives the attempt back with
  `undo()`. Before, the check and the recording of a failure were separate steps around a ~0.5 s password
  check, so requests sent together all passed the check: 30 parallel wrong passwords → 24 checked (limit 10).
- **Bounded argon2 memory** (review fix, `app/core/security.py`): every hash or verification takes 64 MiB, so at
  most `MAX_PARALLEL_HASHES` (2) run at once and further logins wait for a slot. Measured with
  `GetProcessMemoryInfo` in one process, 20 threads verifying at the same moment: peak working set +1,218 MiB
  before, +65 MiB after, wall time 1.32 to 1.47 s before and 1.34 to 1.57 s after (argon2 already uses 4 lanes,
  so more parallel hashes gave no extra throughput). Second pass (10 Dec, same method, script run twice per
  mode in fresh processes): +1,218 MiB uncapped, +65 MiB capped, both runs identical; wall time 1.24 to 1.26 s
  uncapped and 1.32 to 1.39 s capped; with the committed script `backend/tools/argon2_memory_check.py`
  the same +1,218 / +65 MiB and 1.45 s vs 1.85 s. So the cap costs 0.1 to 0.4 s for 20 simultaneous logins.
  Render's free instance has 512 MB.
- Keys: `ip:<client>` and `email:<normalised email>` (unknown emails too, so lockout behaviour does not reveal
  which accounts exist). While blocked, the password is **not checked** (no guessing oracle) and 429 is
  returned. A success clears the account's failures but not the IP's (an attacker cannot reset their IP
  budget by signing in to their own account).
- **Demo stays one-click**: in `DEMO_MODE`, a demo account presented with its *published* password still
  signs in during a lockout, so someone else's failures cannot lock demo users out (there is no secret to guess).
  While blocked, the password is first compared with the published one (`hmac.compare_digest` on bytes); only
  that password goes on to argon2 (review fix: before, every blocked guess at a demo account ran argon2).
- **Client IP**: socket peer by default; with `FORWARDED_FOR_HOPS=n` (n trusted proxies) the n-th address
  from the right of `X-Forwarded-For`, which a client cannot spoof (the image sets 1: one platform proxy).
  Several `X-Forwarded-For` header lines are read as one list in order (RFC 9110 5.3). Review fix: only the first
  line was read, so if a proxy adds its own line, the client's forged line chose the key (10 forged addresses = 10
  fresh budgets; now the 11th attempt gets 429).
- **Enumeration**: unknown email and wrong password give the same 401 body; unknown emails pay one argon2
  verification against a dummy hash. Measured medians (15 requests each, loaded machine):

  | Login attempt | before | after |
  |---|---|---|
  | wrong password for an existing account | ≈ 518 ms (same code path, not re-measured) | 518 ms |
  | unknown email | **9 ms** (50× faster: enumerable) | 628 ms (same order) |

- Login input is bounded (`email` ≤ 254, `password` ≤ 1024 characters → 422) before any hashing.

### 3.3 RBAC, facility scope and the state machine (existing, now covered end to end)
`app/core/rbac.py` (`require_permission`, `facility_scope`, roles × permissions), services re-check scope
and constraints (`app/services/transfers.py`), D23 (pharmacists: 403 for another facility, 404 for
out-of-scope objects). New: `test_auth_coverage.py` enumerates all 68 `/api/v1` operations from the live
OpenAPI document and asserts 401 for anonymous and tampered-token callers on the 65 non-public ones, and
that no router hides a route from the schema. Existing role matrices: `tests/redistribution_procurement/test_api.py`,
`tests/impact_whatif/test_uncertainty_properties.py::test_rbac_every_role`, `tests/audit_trust/test_uploads.py`, …

### 3.4 Headers and Content-Security-Policy: `backend/app/core/middleware.py`
Every response (including 404/413/500 and static files) carries `X-Content-Type-Options: nosniff`,
`Referrer-Policy: strict-origin-when-cross-origin`,
`Permissions-Policy: camera=(), microphone=(), geolocation=(), payment=(), usb=()`,
`Cross-Origin-Opener-Policy: same-origin`, `Cross-Origin-Resource-Policy: same-origin`,
`X-Frame-Options: DENY`; `Strict-Transport-Security: max-age=31536000; includeSubDomains` only on HTTPS
(direct or `X-Forwarded-Proto: https`). Three CSPs:

| Area | Policy |
|---|---|
| SPA | `default-src 'self'; script-src 'self' 'sha256-<hash of the inline pre-paint script>'; style-src 'self'; style-src-elem 'self'; img-src 'self' data: https://tile.openstreetmap.org; font-src 'self' data:; connect-src 'self'; manifest-src 'self'; worker-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'` |
| JSON API | `default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'` (+ `Cache-Control: no-store`) |
| Swagger UI `/api/v1/docs`, ReDoc `/redoc` | FastAPI's pages: jsDelivr bundles + their inline bootstrap script (`'unsafe-inline'` on these two static pages only, matched exactly: `/redoc-x` or `/redoc/x` gets the SPA policy) |

- **Script hash**: `inline_script_hashes()` reads the built `index.html` at startup, hashes every inline
  `<script>` body after the same CRLF→LF normalisation the browser's HTML parser applies, and adds
  `'sha256-…'` to `script-src` (built SPA today: `'sha256-n4PwmaQyjgsMVs0lbxb2kBhoI/jyLbmNI5txwfaXqhM='`).
  A rebuilt `index.html` gets its new hash automatically on the next start.
- **No inline style attributes**: the SPA policy has no `style-src-attr` relaxation and no `'unsafe-inline'`
  at all. The only style attribute the app used to set through HTML (the Leaflet `divIcon` chevron in
  `NetworkMap`) now turns with an SVG `transform` attribute, rendered identically (same geometry at every
  angle in Edge). React, Recharts and Leaflet set styles through the CSSOM, which the policy does not
  restrict. `test_spa_csp_allows_no_inline_code_or_style_attributes` pins this.
- **Verified in a real browser**: `backend/tools/csp_browser_check.mjs` (installed Edge,
  headless, temporary profile) against the built SPA served by this backend on 127.0.0.1:8201 with a fresh
  seed: logged-out `/login` + one-click demo login, then `/`, `/availability`, `/expiry`, `/time-machine`,
  `/redistribution`, `/transfers`, `/procurement`, `/impact`, `/models`, `/audit`, `/settings`,
  `/facilities/2`, `/medicine/2/3`, `/no-such-page` as the admin:

  ```
  routes 15 · csp_violations 0 · console_errors 0 · page_errors 0 · tile responses ok 12 / failed 0 · tiles loaded on / : 8
  final code, second run: identical, tile responses ok 16 / failed 0
  ```
  Swagger UI rendered 68 operations with 0 violations; ReDoc showed 1 (its logo host), fixed by allowing
  `https://cdn.redoc.ly` images on that page.

### 3.5 Input, upload and request-size validation
- `BodySizeLimitMiddleware`: `Content-Length` > 3 MB → 413 before the app runs; chunked bodies are
  counted while read and stopped with 413 at the limit (tested with a 4 MB chunked stream). Applies to
  `POST /uploads/{kind}` as well (its own validator caps files at 2 MB / 5000 rows, `app/services/uploads.py`).
- Pydantic models on every body; path ids bounded (`Path(..., ge=1, le=2**63-1)`); `PUT /settings`
  validates every value against `RANGES` (D33); uploads are a dry-run validation report first and only an
  error-free batch can be applied (`docs/engines/trust.md`).

### 3.6 Audit trail: `backend/app/services/audit.py`
Tamper-evident SHA-256 hash chain over every audit row, `GET /audit/verify`, HMAC-signed checkpoints and
external receipts (`POST /audit/checkpoint`). The checkpoint key derives from `JWT_SECRET`, so the
auto-generated secret also closes "forge a checkpoint with the public dev key". Note: with an auto-generated
secret, receipts from before a restart no longer verify; set `JWT_SECRET` to keep them valid.

### 3.7 LLM safety (existing): `backend/app/engines/explain/`, `backend/app/engines/copilot/`
The app works with no key (template text). With a key, `numeric_guard.check()` rejects any LLM text that
contains a number not present in the computed facts (fallback: template); prompts carry facts only, with
user names, emails and ids stripped (`explain/llm.py::_strip_private`) and emails/phone numbers redacted
from copilot questions (`copilot/llm.py::redact`). The key is server-side only and never sent to the SPA.

### 3.8 Errors and CORS
`internal_error_handler` logs method, path and traceback server-side and returns
`{"detail": "Internal error"}` with the strict API headers (the response is produced outside the middleware
stack, so it sets them itself). Router import failures in `/health` now show only the exception type.
CORS is installed only when `CORS_ORIGINS` lists explicit origins (`*` is dropped), without credentials
(tokens travel in the `Authorization` header, not cookies, so CSRF does not apply), methods limited to
GET/POST/PUT/PATCH/DELETE and headers to Authorization/Content-Type/Accept-Language. The image sets
`CORS_ORIGINS=` (same-origin only).

### 3.9 Container: `Dockerfile`, `.dockerignore`
Three stages; the runtime stage is `python:3.11-slim` + a copied virtualenv + the app + the SPA build + the
seed. No compiler or Node toolchain is installed in it (wheels only; Node exists only in the discarded `web`
stage). Runs as the unprivileged `USER 1000`; `/app` is root-owned and read-only for that
user (`chmod -R a+rX,go-w`); the only writes go to `/tmp` (working DB copy, WAL files). `HEALTHCHECK` uses
`python -c "urllib.request.urlopen('http://127.0.0.1:$PORT/api/v1/health')"`; `$PORT` is honoured (default
8080). The exact HEALTHCHECK command was run locally against this backend: exit 0 while the server is up,
exit 1 on a port with no server. `.dockerignore` keeps `.env*`, keys, databases, tests, node_modules, docs, scripts and the local chat
history out of the build context.

### 3.10 Hardening of 10 Dec (current `main`)

Added after the review. Each control is pinned by the test named in its row. Code paths are under `backend/app/`,
tests under `backend/app/tests/`.

| Control | Behaviour | Code | Test |
|---|---|---|---|
| Demo tokens after demo mode | a demo account's token gets **401** "Demo accounts are disabled" once `DEMO_MODE` is off (login already answered 403); ordinary accounts keep working | `core/rbac.py` (`get_current_user`) | `security/test_service_hardening.py::test_demo_token_is_refused_once_demo_mode_is_off` |
| Explicit other facility | a pharmacist who names another `facility_id` gets **403** (procurement suggestions used to switch silently to their own facility); `GET /facilities/{id}` checks the scope first, so a pharmacist cannot probe which ids exist | `api/deps.py` (`scoped_facility`), `api/v1/facilities.py` | `api_contract_rbac/test_scope_consistency.py` (2 tests) |
| Reset gate | `POST /sim/reset` copies the seed over the working database and so erases the audit chain: **404** unless `DEMO_MODE=true` | `api/v1/sim.py` | `security/test_service_hardening.py::test_reset_is_refused_outside_demo_mode` |
| One simulation write at a time | advance, scenario switch, reset and recompute share one process lock; a second call gets **409** at once (before, parallel calls could apply the same day's stock movements twice) | `core/exclusive.py`, `api/v1/sim.py`, `api/v1/engine.py` | `security/test_service_hardening.py::test_simulation_writes_run_one_at_a_time` |
| Transfer race | each transition first claims the proposal row (a no-op `UPDATE ... WHERE status = <the status read>`); a parallel duplicate gets **409**. Before: 4 parallel dispatches of one transfer all returned 200 and moved the stock 4 times | `services/transfers.py` (`_get`) | `api_contract_rbac/test_concurrent_transfer_actions.py::test_parallel_dispatches_move_stock_once` |
| Id bounds and body limits | integer ids in 1..2^63-1 (above that SQLite overflowed: 500); quantities ≤ 1,000,000; reasons ≤ 500 characters; a purchase order ≤ 1,000 suggestion ids; `GET /engine/runs` `limit` ≥ 1. Anything else: **422** | `api/deps.py` (`IdPath`, `IdQuery`, `OptIdQuery`, `MAX_QTY`, `MAX_REASON`), the routers | `security/test_service_hardening.py::test_every_integer_id_parameter_is_bounded`, `::test_request_bodies_and_limits_are_bounded` |
| Finite budget | `budget_inr` refuses NaN and infinity (**422**): `total > NaN` is always false, so a NaN budget let any purchase order past the cap | `api/v1/procurement.py` (`allow_inf_nan=False`) | `security/test_service_hardening.py::test_request_bodies_and_limits_are_bounded` |
| Copilot throttle | 30 questions per user per minute, then **429** + `Retry-After` (each question writes a log row and, with a Gemini key, makes an API call); cleared at server start. Limit of the public demo: section 7, item 13 | `core/ratelimit.py` (`copilot_limiter`), `api/v1/copilot.py` | `security/test_service_hardening.py::test_copilot_questions_are_throttled_per_user` |
| Strict SPA CSP | no `'unsafe-inline'` at all (described in 3.4) | `core/middleware.py` (`spa_csp`) | `security/test_headers_csp_cache.py::test_spa_csp_allows_no_inline_code_or_style_attributes` |

## 4. Platform efficiency (gzip and caching)

`GZipMiddleware(minimum_size=1024, compresslevel=6)`; already-compressed types (fonts, images, PDF) are
skipped. Sizes on the wire from the running server (seeded Scenario 0, admin token; `curl -w %{size_download}`
with `Accept-Encoding: identity` = before, `gzip` = after; the app had no compression before):

| Endpoint | before (bytes) | after gzip (bytes) | after / before |
|---|---:|---:|---:|
| `GET /api/v1/models/metrics` | 177,889 | 13,183 | 7.4 % |
| `GET /api/v1/risks` | 142,822 | 9,787 | 6.9 % |
| `GET /api/v1/proposals` | 95,980 | 7,575 | 7.9 % |
| `GET /api/v1/forecasts/2/3` (Facility A × Medicine X) | 16,996 | 2,336 | 13.7 % |
| `GET /api/v1/expiry` | 5,335 | 1,193 | 22.4 % |
| `GET /api/v1/facilities` | 5,028 | 872 | 17.3 % |
| `GET /api/v1/routing/plan` | 1,648 | 711 | 43.1 % |
| `GET /api/v1/dashboard/summary` (< 1 KB: not compressed) | 375 | 375 | 100 % |
| `/assets/index-*.js` (main bundle) | 505,355 | 160,443 | 31.7 % |
| `/assets/index-*.css` | 75,908 | 13,913 | 18.3 % |

Caching: hashed `/assets/*` → `Cache-Control: public, max-age=31536000, immutable` (a returning visitor
re-downloads nothing until a deploy changes the hash); `index.html` and every client route →
`no-cache` (always revalidated, so a redeploy is visible at once); un-hashed root files (`favicon.svg`) →
`public, max-age=3600`; API data → `no-store`.

## 5. Scan results (`scripts/security_scan.ps1`, 9 Dec 2026 23:17 IST, exit 0, 39 s)

| Scan | Result | Gate |
|---|---|---|
| bandit 1.9.4 on `backend/app` (16.4 k LOC, tests reported separately) | 10 findings in application code: **1 HIGH** B701 (`engines/explain/render.py`, Jinja2 `autoescape=False`) **reviewed**: the templates produce plain text that React renders as text (there is no `dangerouslySetInnerHTML` in the SPA), so HTML escaping would only corrupt it; **9 LOW**: 8× B101 `assert` used for internal invariants (`db/session.py`, `engines/procurement.py`, `engines/redistribute.py`, `engines/scan.py`, `services/transfers.py`) and 1× B105 for the published demo password (`db/demo_accounts.py`). 2 false positives in the files changed here are marked `# nosec B105` with a reason (`"token_type": "bearer"`, the public placeholder constant). No B311 in application code (simulation randomness uses NumPy generators). Test code of all packages: 1,925 findings, 1,920 of them B101 (pytest `assert`), plus B105×2, B107×1, B311×1, B608×1 in test fixtures; 11 `# nosec` markers in the whole backend, all in the files changed here: 2 in application code with the reason on the line, 9 on test fixture passwords, the secret-scan patterns and its fixed-argument `git` call | PASS (0 open HIGH/MEDIUM) |
| pip-audit 2.10.1 on `backend/requirements.txt` (`--no-deps --disable-pip`, the file is fully pinned) | **54 packages, 0 known vulnerabilities** | PASS |
| npm audit `--omit=dev`, frontend | 65 production packages: **1 moderate** — `i18next` 25.10.10 < 26.3.4, GHSA-6jcc-5g8w-32mx (`deepExtend` DoS when merging untrusted resource bundles; MedRelay merges only its own bundled strings). Fix = major upgrade to 27.x (frontend owners). Including dev dependencies (305): 2 critical + 2 moderate, all in the test runner (`vitest` ≤ 4.1.10, `tinypool`, `@vitest/mocker`; fix: vitest 5.x) — never shipped (the runtime image has no Node) | PASS (no high/critical in production deps) |
| npm audit `--omit=dev`, e2e | 1 production package (only dev deps exist), 0 vulnerabilities; including dev (5): 0 | PASS |
| secrets, working tree (405 tracked + untracked-not-ignored files) | **0** high-confidence matches (Google/GitHub/AWS/Slack/OpenAI/Anthropic key formats, private-key blocks). Generic `key/token/password = "..."` assignments: only the allow-listed public values (`Demo@12345`, the dev placeholder) and benign literals (OAuth `"bearer"`, test fixtures, i18n labels) — values are printed masked | PASS |
| secrets, full git history (`git log -p --all`: **101 commits** on all local branches, including the other parameter branches at scan time; every added line) | **0** high-confidence matches; generic matches are test fixtures (e.g. a wrong-secret JWT test value), version ranges and the allow-listed public values | PASS |

**bandit re-run on the current `main`** (10 Dec, `fecae83`; bandit 1.9.4, from `backend/`):
`bandit -r app -x app/tests -l` reports **no issues** (0 low, 0 medium, 0 high) in 22,938 lines of application code.
Four findings are suppressed by a `# nosec` marker with its reason on the same line: B105 on the OAuth2 token type
(`app/api/v1/auth.py:84`), the public JWT placeholder (`app/core/config.py:17`) and the published demo password
(`app/db/demo_accounts.py:11`), and B701 on the plain-text Jinja2 templates (`app/engines/explain/render.py:389`).
The 8 `assert` findings are gone (explicit exceptions since `d7db928`). bandit also logs a warning 3 times for
`auth.py:84`: the line's 3 other strings do not trigger B105. These are log lines, not findings.

## 6. Tests

- `python -m pytest app/tests/security -q -p no:cacheprovider -o addopts=""` → **57 passed** before the
  review; the review added 22 attack tests in `test_attack_scenarios.py` (79 in all, every one green in the full
  run below)
  (rate limit + Retry-After, per-IP and per-email windows, demo exemption, enumeration, headers on API and
  SPA responses, HSTS only on HTTPS, CSP script hash (synthetic CRLF build + the real build), cache headers
  for assets vs `index.html`, docs CSP, CORS, 413 for declared/chunked/upload bodies, generic 500, 21 JWT
  negative cases, secret auto-generation and log hygiene, gzip on large JSON (wire bytes < 25 %), no gzip for
  small/PDF responses, auth coverage of all 65 non-public operations, limiter reset on server start, no
  credentials in tracked files).
- Full backend suite in this worktree, final code: `python -m pytest app/tests -q -p no:cacheprovider -o addopts=""`
  → **604 passed, 0 failed, 0 skipped in 694 s** (the 547 existing tests, including the Scenario 0 checks such as
  `redistribution_procurement/test_redistribution.py::test_scenario0_proposals`, unchanged and green, plus the 57 new ones).
  Review re-run on the final code (10 Dec, 06:12 to 06:37 IST, three other test suites running on the same
  machine): **626 passed, 0 failed, 0 skipped in 1,470 s** (the 604 + the 22 attack tests).
- Existing Playwright e2e suite (`e2e/`, installed Edge, headless) against this backend serving the built SPA
  with all headers and the CSP active: **9 passed (5.4 min)** — demo flow steps 1-8 (approve, dispatch, receive,
  PDFs), admin and pharmacist page sweeps (no console errors), phone width, dark mode + Tamil (exercises the
  hash-allowed pre-paint script), map unmount, cancel, pharmacist/auditor RBAC.
- ruff clean and mypy clean on every Python file changed here.

## 7. Residual risks and honest limitations

1. **Public demo accounts** (`DEMO_MODE=true`): six fictional accounts share the password `Demo@12345`, shown
   on the login page, and are exempt from the lockout. Anyone can act as any demo role — intended for the public demo;
   `DEMO_MODE=false` disables them (login → 403, `/auth/demo-accounts` → 404, and a token issued earlier → 401).
2. **Single instance, SQLite in `/tmp`**: no high availability; a restart restores the seed (demo state is
   lost); horizontal scaling would need PostgreSQL and a shared limiter.
3. **In-memory rate limiter**: per process, cleared on restart; N instances would allow N× the attempts. Its
   per-IP key depends on `FORWARDED_FOR_HOPS` matching the real proxy chain: too low and all users share the
   proxy's address (one attacker can make others hit 429 — except demo logins), too high and the IP can be
   spoofed; the per-email limit holds in both cases. Found in the review: uvicorn's own `--proxy-headers`
   (on by default, trusts `127.0.0.1` only) replaces the peer address with `X-Forwarded-For` for callers on the
   same machine, so a **local** caller can choose its per-IP key (measured: a spoofed header got 401 instead of
   429 on 127.0.0.1). Remote callers are not trusted by uvicorn, and the per-email limit is unaffected.
4. **Auto-generated secret**: without `JWT_SECRET`, every restart signs everyone out and invalidates older
   audit receipts. Set `JWT_SECRET` (32+ random characters) in the platform's secret store.
5. **Tokens**: bearer token in `localStorage` (readable by any script that runs in the page — mitigated by the
   strict script CSP), 12-hour lifetime, no server-side revocation.
6. **CSP relaxations**: none for the SPA; `'unsafe-inline'` + jsDelivr on the two API documentation pages (can be turned off with `docs_url=None` in production).
7. **Compression**: gzip runs per request (no pre-compressed assets); responses mixing secrets with reflected
   attacker input could in theory leak through compressed sizes (BREACH) — no MedRelay response reflects
   attacker-controlled input next to a secret, and the token is only in the login response.
8. **Container not built locally**: the Docker Desktop engine was not running on this machine, so the image
   was not built or run here (only its HEALTHCHECK command was exercised); the first platform build is its
   first execution. The review checked the one non-root risk it could check without Docker: the seed is
   written in rollback-journal mode (`seed_demo` ends with `journal_mode=DELETE`; header bytes 18-19 = 1, no
   `-wal`/`-shm` files), so uid 1000 can read `/app/seed.db` (`a+r`) and the "Reset demo" backup can open it
   with `mode=ro` without creating files in the read-only `/app`. A WAL-mode seed would have failed there.
   WSL was not usable either (its disk is on a drive that is not attached), so uid 1000 was not executed.
9. **Scans are point-in-time** (9 Dec 2026); advisories appear daily — rerun `scripts/security_scan.ps1`.
10. Not in scope: WAF/DDoS protection (platform), MFA, password policy/rotation (demo accounts only), malware
    scanning of uploads (CSV text only, parsed with the standard library, never executed or stored as files).
11. **Hosting** (checked 10 Dec 06:10 in the main tree: `render.yaml` and `docs/DEPLOYMENT.md`): **one Render
    Docker web service serves the SPA and the API from the same URL**, built from this `Dockerfile`. So the CSP,
    headers and caching rules above apply as built, and no CORS is needed. `render.yaml` generates `JWT_SECRET`
    (`generateValue: true`), so item 4 does not apply there. Render sets `PORT`, which the image honours, and the
    free instance has 512 MB, which is why argon2 is capped (3.2). After the first deploy, check that
    `FORWARDED_FOR_HOPS=1` matches Render's proxy chain (item 3). (An earlier note in this file assumed the SPA
    would be on Vercel; the main tree no longer plans that. If it ever moves there with a rewrite to Render, the
    document headers would come from Vercel: copy the policy into `vercel.json`, printed from `backend/` with
    `python -c "from pathlib import Path; from app.core.middleware import spa_csp, inline_script_hashes; print(spa_csp(inline_script_hashes(Path('../frontend/dist/index.html').read_text('utf-8'))))"`,
    and count Vercel's hop in `FORWARDED_FOR_HOPS`.)
12. **Argon2 cap trades memory for latency**: logins beyond `MAX_PARALLEL_HASHES` wait for a slot while holding
    one of the worker threads that run sync endpoints (AnyIO's default limit is 40). Correct-password logins are not
    rate limited, and the demo password is public, so a flood of demo sign-ins slows other requests down instead
    of exhausting memory. Not measured under load; a platform-level request limit would bound it.
13. **Copilot limit on shared demo accounts** (10 Dec): the copilot allows 30 questions per user id per minute
    (3.10). The six demo accounts are public and shared, so one visitor who sends 30 questions a minute as Admin
    blocks the copilot (429) for everyone else signed in as Admin, until up to a minute after they stop. This is a
    known limitation of the public demo; with personal accounts each user has their own budget. Signing in, the
    other pages and the other demo accounts are not affected.

## 8. How to reproduce

```powershell
# backend tests (from the repo root)
cd backend; .venv\Scripts\python.exe -m pytest app/tests/security -q -p no:cacheprovider -o addopts=""
.venv\Scripts\python.exe -m ruff check app/core app/main.py app/api/v1/auth.py app/tests/security

# all scans + summary (network needed for pip-audit / npm audit)
powershell -ExecutionPolicy Bypass -File scripts\security_scan.ps1

# real-browser CSP check (installed Microsoft Edge; temporary profile; nothing else is touched)
cd frontend; npm ci; npm run build; cd ..\e2e; npm ci; cd ..
cd backend; .venv\Scripts\python.exe -m app.db.seed_demo --out $env:TEMP\mr\seed.db
Copy-Item $env:TEMP\mr\seed.db $env:TEMP\mr\work.db
$env:DATABASE_URL="sqlite:///$($env:TEMP -replace '\\','/')/mr/work.db"; $env:SEED_DB_PATH="$env:TEMP\mr\seed.db"; $env:CORS_ORIGINS=""
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8201   # leave running
# second terminal, repo root:
node backend\tools\csp_browser_check.mjs    # MEDRELAY_URL to override; exit 1 on any finding
# another SPA build (e.g. a newer frontend/dist copied elsewhere): start the server with $env:STATIC_DIR="<that dist>";
# the CSP hash follows its index.html. The route list includes '/methodology' and '/data' (added by the review for
# the newer frontend; an older build shows its 404 page there). E2E_DIR=<repo>\e2e if the script is run from a copy.

# gzip sizes (second terminal; $T = access_token from POST /api/v1/auth/login)
curl.exe -s -o NUL -w "%{size_download}`n" -H "Accept-Encoding: identity" -H "Authorization: Bearer $T" http://127.0.0.1:8201/api/v1/risks
curl.exe -s -o NUL -w "%{size_download}`n" -H "Accept-Encoding: gzip" -H "Authorization: Bearer $T" http://127.0.0.1:8201/api/v1/risks

# argon2 memory with and without the cap (Windows; one mode per process), from backend/
.venv\Scripts\python.exe -m tools.argon2_memory_check uncapped 20
.venv\Scripts\python.exe -m tools.argon2_memory_check capped 20

# live brute-force check: ten 401s, then 429 with Retry-After
1..11 | % { curl.exe -s -o NUL -w "%{http_code} " -X POST http://127.0.0.1:8201/api/v1/auth/login -H "Content-Type: application/json" -d '{\"email\":\"officer@medrelay.demo\",\"password\":\"wrong\"}' }
```

## 9. Configuration added (all optional, safe defaults)

| Variable | Default | Meaning |
|---|---|---|
| `JWT_SECRET` | (random per process if unset/placeholder) | HS256 signing key; also keys audit checkpoints |
| `JWT_ISSUER` / `JWT_AUDIENCE` | `medrelay` / `medrelay-web` | required `iss` / `aud` claims |
| `MAX_BODY_BYTES` | 3145728 | larger request bodies → 413 |
| `LOGIN_MAX_FAILURES` / `LOGIN_WINDOW_SECONDS` | 10 / 300 | brute-force window (per IP and per email) |
| `FORWARDED_FOR_HOPS` | 0 (image: 1) | trusted proxies appending to `X-Forwarded-For` |
| `CORS_ORIGINS` | Vite dev origins (image: empty) | explicit cross-origin callers; empty = same-origin only |

## 10. Follow-ups outside the files changed here

| File | Issue | Suggested fix |
|---|---|---|
| `backend/app/engines/explain/render.py:248` | bandit B701 (Jinja2 `autoescape=False`), reviewed as intended (plain text) | add `# nosec B701` with that reason, then remove the entry from `$BanditReviewed` in the scan script. **Status 10 Dec:** the marker is on `main` (now `render.py:389`); the `$BanditReviewed` entry is still in the script, unused |
| `backend/app/db/session.py`, `engines/procurement.py`, `engines/redistribute.py`, `engines/scan.py`, `services/transfers.py` | 8× `assert` for invariants (bandit B101): skipped under `python -O` | raise explicit exceptions if the image is ever run with `-O`. **Status 10 Dec:** done on `main` (`d7db928`); no `assert` left in application code |
| `frontend/package.json` | `i18next` 25.10.10: GHSA-6jcc-5g8w-32mx (moderate, prod); `vitest` 3.2.7 → `tinypool` / `@vitest/mocker` advisories (critical, dev only) | upgrade i18next to 27.x and vitest to 5.x after checking the release notes |
| deployment (one Render Docker service from `render.yaml`) | the image listens on `$PORT` (Render sets it; default 8080) and assumes one proxy (`FORWARDED_FOR_HOPS=1`); `render.yaml` already generates `JWT_SECRET` | after the first deploy, compare a login's `X-Forwarded-For` chain with `FORWARDED_FOR_HOPS` and set it to match (section 7, items 3 and 11) |
| `docs/API.md` | new behaviours not yet listed | `POST /auth/login` may return 429 + `Retry-After`; any body > 3 MB → 413; unhandled errors → 500 `{"detail":"Internal error"}`; `/health.routers_failed` values are exception type names. **Status 10 Dec:** done on `main`, with the status codes of 3.10 |
| `e2e/tests/demo-flow.spec.ts` | every run rewrites tracked `docs/screenshots/*.png` | write to `test-results/` unless a flag asks for doc screenshots |

## 11. Independent adversarial review

An independent reviewer checked these changes on 9 Dec from 23:35 to 00:50 IST. It tried to break each claim, re-ran each measurement and scan itself, and fixed what was really
broken at the root. That pass was interrupted before it committed; the review was resumed on 10 Dec at 06:05 IST,
which kept its changes after checking them, then added a second pass (11.4). The attacks are tests in
`backend/app/tests/security/test_attack_scenarios.py` (22 tests: 20 from the first pass, 2 from the second).

### 11.1 Attacks tried

| Attack | Before the review | After |
|---|---|---|
| 30 wrong passwords for one account at the same moment (threads behind a barrier, in process) | **24× 401** with a limit of 10. **Defect**: check-then-act race (the check and the recording of a failure were separate steps around a ~0.5 s argon2 check) | at most 10× 401, the rest 429, whatever the timing: `acquire()` checks and counts in one locked step (3 repeated runs pass) |
| The same burst live: 30 parallel `curl` to 127.0.0.1:8211, two different accounts | not measured live before the fix (the in-process test above is the before figure) | **10× 401 + 20× 429**, both times |
| 40 threads calling `acquire()` together (unit) | (new method) | exactly 3 admitted when the limit is 3 |
| Email variants (upper case, padded, title case, swapped case, tabs) from 10 different IPs | one counter: the 11th attempt gets 429 | unchanged |
| Invented `X-Forwarded-For`, `X-Real-IP` and `Forwarded` on every request (default `FORWARDED_FOR_HOPS=0`) | ignored in the app: one per-IP budget | unchanged. Live from 127.0.0.1, uvicorn itself trusts the header (section 7, item 3) |
| Lock out the one-click demo login: a stranger used up the shared IP budget on other emails | the demo card (any case) still signs in; a wrong demo password gets 429 | unchanged |
| Demo exemption with `DEMO_MODE=false` | demo login 403; after 10 failures 429, no exemption | unchanged |
| Flood a demo account with wrong passwords once it is blocked (5 guesses, including a Tamil and an empty one) | all 429, but **each ran a full argon2 check** (5 of 5). **Defect**: the limiter did not bound this work | 0 argon2 checks for the 5 guesses (the published password is compared first, in constant time on bytes); the published password still signs in (1 check) |
| Security headers on 401 (missing or forged token), 404, 405, 422 (missing fields, broken JSON), 413 and 429 | all carry the API CSP, `nosniff`, `X-Frame-Options`, `no-store` and `Referrer-Policy` | unchanged |
| 500 on a non-API path, with a token in the exception text | generic body, no token, strict headers | unchanged |
| `/index.html`, and a client route with `If-None-Match`; an old hashed asset that no longer exists | `no-cache` plus the CSP script hash; the 404 for the missing asset has no `immutable` | unchanged |
| Bearer token or signing secret in the log (a 500 with `Authorization`, a forged token) | neither appears; `repr(Settings)` hides the secret | unchanged |
| 16 parallel password checks (instrumented hasher) | no limit | at most 2 at once |
| 20 parallel argon2 verifications with real hashes, peak working set of the process | **+1,218 MiB**. **Defect** on a 512 MB host | **+65 MiB** (`MAX_PARALLEL_HASHES = 2`; method in 3.2) |

### 11.2 Measurements re-run by the reviewer

- **CSP in a real browser** (`csp_browser_check.mjs`, installed Edge, backend on 127.0.0.1:8211 with a fresh seed
  built from this worktree in 25 s): two runs, each 15 routes, **0 CSP violations, 0 console errors, 0 page errors**,
  tile responses 12 OK and 0 failed, 8 tiles on the Command Centre. Strict variant without
  `style-src-attr 'unsafe-inline'` (port 8212): **3 violations** (`/` 1, `/redistribution` 2), all from
  `NetworkMap-*.js`, plus 4 console messages (one late message is logged on `/availability`).
- **Strict policy is now the default** (10 Dec): the map chevron turns with an SVG `transform` attribute and
  `style-src-attr` is gone from the SPA policy. `csp_browser_check.mjs` on a fresh backend serving the new
  build: **17 routes, 0 CSP violations, 0 console errors, 0 page errors**, map tiles 27 OK and 0 failed.
- **gzip**: the same sizes as section 4, within 1 byte (`/models/metrics` 13,182, `/forecasts/2/3` 2,335).
- **Caching**: the same headers as section 4; a missing asset's 404 has no `Cache-Control`.
- **PDF**: `GET /transfers/16/note.pdf` with `Accept-Encoding: gzip` returns no `Content-Encoding`,
  `application/pdf`, 4,477 bytes starting with `%PDF-1.4`. The identity download has the same length; the bytes
  differ only in the PDF `/ID` trailer, which reportlab generates on each render.
- **Live brute force**: the 11th attempt gets 429 with `retry-after: 289`, plus the CSP and `no-store`. A demo login
  with the published password while both keys were blocked: 200.
- **Scans**: `scripts/security_scan.ps1` re-run at 23:51 IST, exit 0, 59 s. bandit: the same 10 findings; pip-audit:
  54 packages, 0 vulnerabilities (JSON report checked); npm: the same counts; secrets: 0 high-confidence matches in
  406 files and 110 commits (other branches have grown since). The masked generic values are test fixtures and the
  scanner's own regex patterns.
- **Server log** (539 lines covering all of the above): 0 JWTs (`eyJ`); the only line that mentions the secret is
  the startup warning, which has no value in it.
- **Seed readable by uid 1000**: rollback-journal mode confirmed (section 7, item 8).

### 11.3 Not done by the reviewer, and limits

- The Docker image was not built (the engine was not running, again at 06:20 on 10 Dec; the WSL disk is missing).
- The first pass's CSP sweep covers the frontend at `574c525`; the second pass ran it on a newer main-tree build
  (11.4). Rerun `csp_browser_check.mjs` after frontend changes.
- The existing Playwright e2e suite was not re-run by the reviewer (the builder's 9/9 stands as reported).

### 11.4 Second pass (10 Dec, 06:05 to 06:45 IST)

Started from the first pass's uncommitted changes: read them, re-ran them (`security` 77 passed in 52 s,
ruff and mypy clean), kept all of them. Then:

| Attack | Before | After |
|---|---|---|
| Open `/redoc-x`, `/redocument`, `/redoc.evil` or `/redoc/x` (the SPA answers any client route) | the SPA was served under the **API-docs CSP**: `script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net`. **Defect**: `security_headers()` chose that policy with a bare prefix match (`path.startswith(("/api/v1/docs", "/redoc"))`), so any XSS sink in the SPA would have been exploitable on those URLs. `/api/v1/docsx` (a 404) also lost `no-store` | the SPA policy (hash-only scripts); `/api/v1/docsx` gets the API policy and `no-store`; `/api/v1/docs` and `/redoc` keep the docs policy. Fix: `is_docs_path()` matches the two paths exactly (`app/core/middleware.py`) |
| Behind one proxy (`FORWARDED_FOR_HOPS=1`), send your own `X-Forwarded-For` line with a new address each time, while the proxy appends its own line | each forged first line became the per-IP key (measured with `client_ip()`: two lines `203.0.113.66` then `198.51.100.9` gave `203.0.113.66`), so 10 forged addresses gave 10 fresh budgets. **Defect**: `request.headers.get()` returns only the first line | all lines are read as one list (`getlist`, RFC 9110 5.3): the proxy's address is the key, and the 11th attempt gets 429, the same as with one comma-joined line. Fix in `app/core/ratelimit.py` |

Re-measured live (worktree code on 127.0.0.1:8221, fresh seed built in 2 min, no `JWT_SECRET`):

- **CSP in a real browser on the newer SPA**: the main tree's `frontend/dist` (built 06:03 on 10 Dec;
  it adds `/methodology` and `/data`) was copied to a scratch folder and served by this worktree's backend. The sweep
  (`csp_browser_check.mjs` with those 2 routes added) covered 17 routes (the login page with the demo one-click,
  15 pages, a 404 page):
  **0 CSP violations, 0 console errors, 0 page errors**, tile responses 16 OK / 0 failed, 8 tiles on the Command
  Centre. So the policy still fits the frontend as it is being changed.
- **Brute force**: 12 sequential wrong passwords: 10× 401, then 429 with `retry-after: 290`, the API CSP,
  `X-Frame-Options: DENY` and `no-store`; then the admin demo card's login while the IP was blocked: 200.
- **gzip** (bytes on the wire, identity → gzip): `/risks` 142,822 → 9,787; `/models/metrics` 177,889 → 13,183;
  `/proposals` 95,980 → 7,575; `/forecasts/2/3` 16,996 → 2,337; `/routing/plan` 1,648 → 711 (section 4: the same
  within 1 byte).
- **PDF**: `/transfers/16/note.pdf` with `Accept-Encoding: gzip`: `application/pdf`, no `Content-Encoding`, starts
  with `%PDF-1.4`, 4,480 bytes, the same length as the identity download.
- **Caching**: `/` `no-cache` + the SPA CSP; a hashed asset `public, max-age=31536000, immutable`; a missing asset
  404 without `Cache-Control`.
- **413**: a 3.2 MB JSON body, declared and chunked: 413 both.
- **Server log** (296 lines covering all of the above): 0 JWTs (`eyJ`); the only line mentioning the secret is the
  startup warning, with no value in it.
- **Scans** (`scripts/security_scan.ps1`, 06:16 to 06:17 IST, exit 0, 103 s): bandit 10 findings (LOW 9, HIGH 1
  reviewed), 0 open HIGH/MEDIUM; pip-audit 54 packages, 0 vulnerabilities (`requirements.txt` is a full
  `uv pip compile` lock: the installed runtime dependency closure has no unpinned package, so `--no-deps` misses
  nothing; the venv's own pip/setuptools are not audited); npm frontend prod 1 moderate (dev
  included: 2 critical, 2 moderate), e2e 0; secrets 0 high-confidence in 406 files and 114 commits. The `AIza…`
  values in the generic list were checked: a 14-character fake in a test and the scanners' own regex patterns.
- **Argon2 memory, re-measured** (3.2): 20 simultaneous verifications, peak working set +1,218 MiB uncapped vs
  +65 MiB with the cap, three times each (the last with the committed `argon2_memory_check.py`); the first pass's
  figures reproduce exactly. The cap adds 0.1 to 0.4 s of wall time for the 20 (noisy, loaded machine).
- **Committed sweep on the worktree's own build** (port 8222, after adding the 2 routes to the script): 17 routes,
  0 violations, 0 console errors, 0 page errors, 16/16 tiles; `/methodology` and `/data` show the 404 page there.
- **Full backend suite** on the final code: **626 passed, 0 failed, 0 skipped in 1,470 s** (604 + 22).
- **Docker**: still not built (engine not running at 06:20).

Checked by reading the code and found sound (no change): email case/whitespace and Unicode variants either share the account's key
or cannot sign in to it (the lookup is exact after `strip().lower()`); the 500 handler adds its own headers because
it runs outside the middleware stack; gzip skips `text/event-stream` (Starlette default) and PDFs; `client_ip()`
falls back to the socket peer when the chain is shorter than `FORWARDED_FOR_HOPS`; no route sets its own CSP or
framing header (only the intended static `Cache-Control`), so the middleware's values always apply; the one CSV
export (upload templates) can only contain lot numbers that passed the upload check, which strips cells and rejects
a leading `= + - @` (spreadsheet formula injection); the SPA in both trees has no `dangerouslySetInnerHTML`, and
the Leaflet `divIcon` labels go through `escapeHtml`. Noted, not changed: FastAPI
serves Swagger's OAuth2 redirect page at `/docs/oauth2-redirect` (its default, independent of `docs_url`) under the
SPA policy, so its inline script would be blocked; MedRelay has no OAuth flow, so nothing uses it.
