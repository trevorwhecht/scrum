Phone connector notes.py: widen redact() to also hide passwords in URLs, *_PASS and *_PWD keys, Stripe sk_live_/sk_test_/rk_live_, Google AIza, Shopify shpat_/shpss_ and SendGrid SG. keys, with tests in notes_read and notes_search (from 2979)
Lane: fast — one source file plus its test
Points: 2
Hard stops: none
UI surface: no

## Spec
Edit `skills/trevskills-scrum/notes.py` (SECRET_PAIR, SECRET_SHAPES; redact() stays the one entry) and `tests/test_notes.py` (extend `test_developer_values_redacted`, whose body/shown pair covers read and search).
- `SECRET_SHAPES` gains: Stripe `\b[sr]k_(?:live|test)_[A-Za-z0-9]{10,}` (sk_live_, sk_test_, rk_live_, rk_test_); Google `\bAIza[0-9A-Za-z_-]{35}`; Shopify `\bshp(?:at|ss)_[A-Fa-f0-9]{32}` style (shpat_/shpss_ + 20+ alnum); SendGrid `\bSG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}`.
- URL passwords: `scheme://user:PASSWORD@host` becomes `scheme://user:[redacted]@host` (keep scheme, user, host).
- `SECRET_PAIR` key words gain `pass` and `pwd` as a word suffix/part: keys ending `_PASS`, `_PWD` (DB_PASS=x, SMTP_PWD: x) redact their value. Near misses stay shown: `bypass: yes`, `compass = north`, `Socket sizes = 10 mm`, `pass: the exam` must be decided by a test; use a whole-word/underscore-delimited match for pass/pwd (`(?:^|[_.-])(?:pass|pwd)\b` style), so `password`, `passwd` keep working and `compass`, `bypass` do not match.
- Tests: add each new shape, a URL password line, `DB_PASS`/`APP_PWD` pairs, and the near misses to the body/shown strings in `test_developer_values_redacted`, plus a `notes.search` check that a secret value never finds its file (add values to the loop) and that the key name line still does.
- Run only `python3 -m unittest discover -s tests -p 'test_notes.py'`.
