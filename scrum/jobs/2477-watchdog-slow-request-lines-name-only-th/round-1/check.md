CHECK: PASS
Test: python3 tests/run_parallel.py exit 0, 5461 tests (two load flakes passed on retry: WatchdogIdleParentTest.test_skips_child_in_progress, AutoContinueTest.test_one_bad_project_does_not_block_others)
E2E: skipped, no runtime file matches UI globs
Build: skipped, no runtime file in diff
Lint: ruff --select F clean
