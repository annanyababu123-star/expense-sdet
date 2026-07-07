# Expense Compliance System — SDET Test Suite

A minimal backend (FastAPI + SQLite) simulating a corporate expense-approval
system, built specifically to demonstrate SDET-style automated testing:
authorization boundary attacks, concurrency/race-condition attacks, input
fuzzing, and fault-injection/rollback testing — not just happy-path checks.

## Why this project

Most "testing" portfolio projects are Selenium click-scripts against a UI.
This one instead targets the failure modes that actually matter at a firm
where a bug means real money moves incorrectly: broken authorization,
race conditions in financial transactions, unvalidated input, and partial
failures leaving data in a corrupted state.

## Architecture

- **FastAPI** backend, **SQLite** via SQLAlchemy
- **JWT-based auth** — role (`EMPLOYEE`/`MANAGER`) and `department_id` are
  embedded as immutable, signed claims and checked server-side on every
  request. Signed, not encrypted: anyone can read a token's contents, but
  editing them invalidates the signature — see `tests/test_jwt_tampering.py`.
- **Short-lived access tokens (15 min) + rotatable refresh tokens (7 days).**
  If an access token is ever stolen, the window it's useful for is small.
  Refresh tokens are single-use (rotated on every exchange — reusing an
  already-exchanged one fails immediately) and revocable server-side via
  `/api/v1/auth/logout`, unlike a stateless JWT which can only be
  invalidated by waiting out its own expiry.
- **Constant-time login regardless of username validity** — verifies
  against a dummy bcrypt hash even when the username doesn't exist, closing
  a real, measured timing side-channel (343ms difference before the fix,
  0.2ms after) that would otherwise let an attacker enumerate valid
  usernames without ever guessing a password.
- **Login rate limiting** — a username is locked out for 60 seconds after
  5 failed attempts, even if the correct password is used on attempt 6.
  In-memory for this demo; a real multi-instance deployment would need this
  backed by Redis or a DB table instead of per-process memory.
- **Atomic budget deduction** via a single conditional `UPDATE ... WHERE
  remaining_budget >= amount` statement — this is what makes the race
  condition test pass without explicit locks. Two concurrent requests can't
  both pass the `WHERE` check for the same row; the DB serializes writes.
- **Full transaction rollback** on any failure mid-approval, via a
  fault-injection hook that tests can inject to simulate a DB timeout or
  network drop.
- **Multi-level approval** — expenses at or above ₹5,000 require TWO
  distinct managers' sign-off before funds move, not just one; a single
  approver is a single point of failure. Simplified honestly: this is two
  different managers in the same department, not a separate finance/senior
  approver tier — a reasonable scope reduction for a demo, not a full
  production approval hierarchy.
- **Audit log** — every approve/reject/create attempt is recorded, whether
  it succeeded OR was blocked. An IDOR/spoofing attempt that gets a 403
  still leaves a permanent trace instead of vanishing.
- **Bill image retention** — uploaded receipts are saved to disk (not
  discarded after OCR) and linked to who uploaded them and which expense
  they became, with real file-size/type validation at the actual save
  point, not just the UI's dropdown filter.
- **JWT secret loaded from environment** (`JWT_SECRET_KEY`), not hardcoded
  — falls back to an insecure dev default with a loud warning if unset.
- **CORS** explicitly configured to named local origins rather than left
  wide open to `*` — verified by tests that a random, never-configured
  origin does NOT get reflected back as allowed.
- **HTTPS enforcement, opt-in via `ENFORCE_HTTPS=true`** — off by default
  so local dev and the test suite run over plain HTTP without friction.
  `scripts/generate_dev_tls_cert.sh` generates a self-signed cert for local
  HTTPS testing (browsers will warn about it — expected for self-signed).
  In a real deployment, TLS is more commonly terminated at a reverse proxy
  (nginx/Caddy/load balancer) in front of the app rather than here directly.
  **Tokens are never placed in a URL** (query string or path) — always in
  the `Authorization` header — since URLs get written into server access
  logs, browser history, and can leak via the `Referer` header.

## Test scenarios (`tests/`)

| File | Scenario | What it proves |
|---|---|---|
| `test_idor.py` | IDOR defense | A manager can't approve expenses outside their own department by guessing IDs; employees can't approve at all |
| `test_department_spoofing.py` | Department spoofing on creation | A user can't submit an expense claiming a department that isn't their own |
| `test_jwt_tampering.py` | JWT signature verification | An edited token (e.g. self-promoting role to MANAGER) is rejected outright, even though the payload itself is freely readable |
| `test_auth_timing_and_refresh.py` | Timing side-channel + refresh flow | Login timing no longer leaks valid usernames; refresh tokens rotate (single-use) and are revocable via logout |
| `test_cors.py` | CORS policy | Confirms only explicitly allowed origins are reflected — not a silent `"*"` wildcard |
| `test_https_enforcement.py` | HTTPS redirect mechanism | Proves `HTTPSRedirectMiddleware` correctly redirects HTTP → HTTPS when enabled |
| `test_rate_limiting.py` | Login brute-force protection | Lockout after 5 failed attempts, per-username, resets on success |
| `test_concurrency.py` | Dual-approval race | Two simultaneous ₹4,000 approvals against a ₹5,000 budget — exactly one succeeds |
| `test_multi_level_approval.py` | Multi-level approval | Large expenses need two DISTINCT managers; a failed final approval doesn't wrongly consume the approver's one-time slot |
| `test_reject.py` | Reject flow | Managers can reject (with the same RBAC/IDOR checks as approve); rejected expenses never touch the budget |
| `test_audit_log.py` | Audit trail | BLOCKED attempts (not just successes) are logged with actor, action, and outcome |
| `test_bill_image_retention.py` | Bill image persistence | Uploads are validated (size/type), saved uniquely, and linked to the uploader |
| `test_fuzzing.py` | Input validation | Negative amounts, wrong types, missing fields, SQL-injection-shaped strings all get a clean `422`, never a `500` |
| `test_resilience.py` | Chaos / rollback | A fault injected mid-transaction rolls back both the budget deduction AND the status change |

## Running it

**Note:** the bill-upload feature needs Tesseract installed as a system
binary (see "Bill/invoice extraction" section below) — everything else
works without it.

**Set up your JWT secret** (copy `.env.example` to `.env` and fill in a
real value, or just export `JWT_SECRET_KEY` directly) - the app will run
with an insecure default otherwise, with a loud warning.

```bash
python -m venv venv
source venv/bin/activate         # Windows: venv\Scripts\activate
pip install -r requirements.txt

# Run the API
uvicorn app.main:app --reload
# Interactive API docs: http://localhost:8000/docs

# Run the test suite
pytest tests/ -v

# Run the interactive demo UI
streamlit run streamlit_app.py
```

## Interactive demo (Streamlit)

`streamlit_app.py` is a visual demo that calls the exact same `app/service.py`
functions used by the API and the test suite — it isn't a separate mock.
It has a login (4 pre-seeded demo users), a dashboard, expense
submission/approval, and an **"Attack Demos"** tab where you can click a
button to literally fire the dual-approval race condition, try SQL-injection
strings, or inject a simulated DB failure and watch the rollback happen live.

Each browser session gets its own isolated in-memory database, so it's safe
to deploy publicly — one visitor's demo data can't affect another's.

### Deploying it for free (so people can actually use it)

1. Push this repo to GitHub
2. Go to [share.streamlit.io](https://share.streamlit.io), sign in with GitHub
3. Click "New app," point it at this repo, set the main file to `streamlit_app.py`
4. Deploy — you get a public URL you can put directly on your resume/LinkedIn

## Bill/invoice extraction (OCR)

The "Upload Bill" tab in the Streamlit demo reads an actual receipt image
and extracts merchant name, date, time, and total amount — using real OCR
(Tesseract), not a hardcoded lookup.

**Currency & date convention:** built for India — amounts are in Rupees
(the parser recognizes `₹`, `Rs.`, and `INR` prefixes), and numeric dates
are parsed as **DD/MM/YYYY** first (falling back to MM/DD only if DD/MM
isn't a valid calendar date).

**Why Tesseract and not a custom-trained model:** OCR itself (turning pixels
into raw text) is a deep learning problem requiring millions of labeled
training images — not something to reasonably build from scratch for this
project, the same way you wouldn't write your own JSON parser. Tesseract is
free, runs fully offline, and is a fair, standard tool to build on top of.

**What's actually original here:** everything *after* raw OCR text.
`app/bill_extraction.py` is deliberately split into two pieces:

- `ocr_image_to_text()` — the only part that touches Tesseract (I/O). Uses
  `--psm 6` (uniform text block) rather than Tesseract's default page
  segmentation, which was verified to scramble receipt line order (it split
  "Amount Due: Rs 650.00" across 8 out-of-order lines under default settings).
- `parse_bill_fields()` — pure logic that turns messy raw text into
  structured, validated fields, including handling genuinely garbled OCR:
  invalid dates get flagged instead of silently accepted, "Subtotal" is
  never mistaken for "Total", missing "TOTAL" keywords fall back to the
  largest amount on the bill, and — found while testing against real
  output — if the currency prefix itself gets OCR-corrupted (e.g. "Rs."
  losing its "R" to noise) but a total keyword and number both survive on
  the same line, it still recovers the number with an explicit
  "couldn't confirm a currency symbol" warning rather than silently
  discarding a perfectly findable total.

This split matters for testing: `parse_bill_fields()` is unit-tested with
**pinned, real Tesseract output** captured from the sample bills — including
its actual mistakes. See `tests/test_bill_extraction.py`.

### Setup

Tesseract itself is a system binary, not a Python package — `pip install`
alone isn't enough:

```bash
# Ubuntu/Debian
sudo apt-get install tesseract-ocr

# macOS
brew install tesseract

# Windows: download the installer from
# https://github.com/UB-Mannheim/tesseract/wiki
```

Then generate the sample bill images (only needs to be run once):

```bash
python scripts/generate_sample_bills.py
```

The 5 generated samples are deliberately varied, not just placeholders:
a clean receipt, an alternate date/wording format, a deliberately
faded/noisy scan (where OCR genuinely misreads the currency prefix), a
receipt with no "TOTAL" keyword at all, and one with an unusual
day-first textual date and no time — each stresses a different part of
the parsing logic, mirroring the same "adversarial fixture design" used in
the fuzzing tests.

## Known limitations / honest caveats (good interview talking points)

- SQLite is used for portability. The atomic-`UPDATE` pattern works here
  because SQLite serializes writes at the file level, but in Postgres/MySQL
  you'd more typically reach for `SELECT ... FOR UPDATE` or serializable
  isolation for the same guarantee — worth discussing the tradeoff.
- JWTs here aren't revocable (no blocklist/short-lived refresh flow) — fine
  for a demo, not for production.
- Rate limiting and audit logging ARE implemented (see above), but the rate
  limiter's state is in-process memory — a real multi-instance deployment
  needs this backed by Redis or a shared DB table instead.
- OCR accuracy depends entirely on image quality — the parser flags
  low-confidence results (invalid dates, missing totals) but can't correct
  OCR misreads. In production, extracted fields should require human
  confirmation before an expense is finalized, not auto-submitted blindly.
- Multi-level approval is simplified to "two distinct managers in the same
  department" rather than a real approver-hierarchy/role-tier system.
- There's still no GET endpoint to list/read expenses or budgets through
  the API — the Streamlit demo queries the database directly rather than
  going through the API for reads, so another service integrating with
  this system could create and approve expenses, but couldn't read
  existing state without direct DB access.
- No CORS/security hardening beyond what's listed above (no HTTPS
  enforcement, no security headers, no CSRF protection) - reasonable for
  a Bearer-token API demo, not production-hardened.
