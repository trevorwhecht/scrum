STATUS: READY
## Summary
notes.py redact() now hides Stripe, Google, Shopify and SendGrid key shapes, URL passwords (new URL_PASSWORD regex, applied in redact()), and keys ending _PASS/_PWD (SECRET_PAIR lookahead gains `[_.-](?:pass|pwd)\b`).
## Acceptance criteria
1. New shapes, URL password, DB_PASS/SMTP_PWD/APP_PWD pairs, near misses (bypass, compass, `pass: the exam`, host:8080/a@b), search never finds secret values, key name line still found — verified by `python3 -m unittest discover -s tests -p 'test_notes.py'` (18 tests, OK) — PASS
RED (mutation): with notes.py stashed to origin/main, `-k developer_values` printed `FAIL: test_developer_values_redacted`, `FAILED (failures=1)`.
## Rulings
- Ruling: Shopify shape is `shp(?:at|ss)_[A-Za-z0-9]{20,}` (spec said hex 32 or 20+ alnum) — the wider one covers both — low cost.
- Ruling: dropped a `sk_live_short` near miss and searched key names SMTP_PWD — search matches by words, so "sk_live" / "db" words hit other lines.
## Scrum map
- none
## Commits
8ba412c5 Widen notes redact() to URL passwords, _PASS/_PWD keys and more key shapes
