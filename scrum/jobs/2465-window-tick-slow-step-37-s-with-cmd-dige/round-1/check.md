CHECK: PASS
Test: related only (test_board.py and test_serve.py run by -k digest -k questions per repo CLAUDE.md, never whole; all other related files ran whole)
Test: pre-existing, tests/test_serve_orphan_child.py fails on origin/main too
Typecheck: none
Lint: ruff check --select F clean
Build: skipped, lilguy lane
E2E: skipped, lilguy lane
Proof: none — no UI glob match
