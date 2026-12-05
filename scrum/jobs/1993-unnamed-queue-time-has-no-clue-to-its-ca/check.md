CHECK: PASS
Test: related only (test_board.py -k timing, digest_start, write_timing; test_serve.py -k terminal_open): OK
Typecheck: none
Lint: ruff check --select F on board.py and tests/test_board.py: pass
Build: skipped, lilguy lane
E2E: skipped, lilguy lane
.env check: no .env file in diff
