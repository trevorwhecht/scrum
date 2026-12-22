CHECK: PASS
Test: python3 tests/run_parallel.py exit 1, 6470 tests. Failures only in tests/test_ink_label.py (13 fail, 8 error; PDF size check 600x900, shop Mac) and test_dashboard_backlog_attach_browser (load flake).
Test: pre-existing, tests/test_ink_label.py fails on origin/main (same 13 failures, 8 errors on the main checkout)
Test: pre-existing, test_dashboard_backlog_attach_browser passes alone
Typecheck: none
Lint: none
Build: skipped, no runtime file in diff
E2E: skipped, no E2E line in project.md
