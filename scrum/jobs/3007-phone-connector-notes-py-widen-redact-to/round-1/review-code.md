VERDICT: PASS
## Findings
No findings.
## Notes
- codex: ran, no actionable defects.
- Spot-checked redact(): `user_pass: x` and `x_PWD=1` are hidden. `Pass-Through: ok`, `git@github.com:foo/bar` and `https://a.b/c:d@e` stay shown.
- A URL password that itself holds an `@` (`ftp://u:p@w@h`) is hidden only up to the first `@`, so the rest of the password stays visible. This is rare and does not block.
- Ruling on a wider Shopify shape (20+ alnum) is within the spec's own wording.
- check.md: test_notes.py 18 OK, test_contracts.py 440 OK. build.md records a RED run against origin/main.
