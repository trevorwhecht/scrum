CHECK: PASS

Test: python3 tests/run_parallel.py — exit 0
```
shard 1/4: 2130 tests OK in 246.2s
shard 2/4: 2130 tests OK in 247.6s
shard 3/4: 2130 tests OK in 246.3s
shard 4/4: 2129 tests OK in 265.9s
Ran 8519 tests in 267.2s
```

Typecheck: none

Lint: ruff check --select F . — exit 0
```
All checks passed!
```

Build: none
E2E: skipped, no E2E line in project.md
One way doors: none
Skip markers: none
Build criteria: none missing
