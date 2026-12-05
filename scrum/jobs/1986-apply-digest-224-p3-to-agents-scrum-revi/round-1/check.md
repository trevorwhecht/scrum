CHECK: PASS

Test: python3 tests/run_parallel.py exit 1 (full run; every failing file is outside the diff)
Test: pre-existing, tests/test_serve_run_outcome.py passes alone
Test: pre-existing, tests/test_serve_waste_leftover.py fails on origin/main
Test: pre-existing, tests/test_shop.py fails on origin/main
Test: pre-existing, tests/test_dashboard_mobile_390_browser.py fails on origin/main
Test: pre-existing, tests/test_dashboard_header_menu_browser.py fails on origin/main
```
ERROR: test_ai_usage_bars_aligned_390 (test_dashboard_header_menu_browser.HeaderMenu.test_ai_usage_bars_aligned_390)
ERROR: test_meters_no_overlap_390 (test_dashboard_header_menu_browser.HeaderMenu.test_meters_no_overlap_390)
FAIL: test_header_compact_390px (test_dashboard_mobile_390_browser.DashboardMobile390BrowserTest.test_header_compact_390px)
FAIL: test_header_two_bands_390 (test_dashboard_mobile_390_browser.DashboardMobile390BrowserTest.test_header_two_bands_390)
FAIL: test_stage_picker_390 (test_dashboard_mobile_390_browser.DashboardMobile390BrowserTest.test_stage_picker_390)
ERROR: test_buttons_hidden_until_menu_open (test_dashboard_header_menu_browser.HeaderMenu.test_buttons_hidden_until_menu_open)
ERROR: test_discuss_listed_while_process_alive (test_serve_run_outcome.BoardGetAndDiscussTest.test_discuss_listed_while_process_alive)
FAIL: test_header_fits_390px (test_dashboard_mobile_390_browser.DashboardMobile390BrowserTest.test_header_fits_390px)
FAIL: test_header_two_rows_1440 (test_dashboard_mobile_390_browser.DashboardMobile390BrowserTest.test_header_two_rows_1440)
ERROR: test_desktop_has_no_hamburger (test_dashboard_header_menu_browser.HeaderMenu.test_desktop_has_no_hamburger)
FAIL: test_header_held_and_fable_390px (test_dashboard_mobile_390_browser.DashboardMobile390BrowserTest.test_header_held_and_fable_390px)
FAIL: test_signals_whole_tree_and_sums_cpu (test_serve_waste_leftover.StopTreeTest.test_signals_whole_tree_and_sums_cpu)
FAIL: test_backup_failure_deletes_nothing (test_shop.MdSyncTest.test_backup_failure_deletes_nothing)
FAIL: test_header_held_and_fable_390px (test_dashboard_mobile_390_browser.DashboardMobile390BrowserTest.test_header_held_and_fable_390px)
Job 1136: with the Claude group at its longest (allowance 0, held until, Fable near limit) the header stays
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/workspace/scrum/.claude/worktrees/scrum-1986-apply-digest-224-p3-to-agents-scrum-revi/tests/test_dashboard_mobile_390_browser.py", line 261, in test_header_held_and_fable_390px
    got = self.browse("header")
          ^^^^^^^^^^^^^^^^^^^^^
  File "/workspace/scrum/.claude/worktrees/scrum-1986-apply-digest-224-p3-to-agents-scrum-revi/tests/test_dashboard_mobile_390_browser.py", line 220, in browse
    self.assertNotIn("error", got, got)
AssertionError: 'error' unexpectedly found in {'error': 'page.waitForFunction: Timeout 30000ms exceeded.\n    at [eval]:28:18'} : {'error': 'page.waitForFunction: Timeout 30000ms exceeded.\n    at [eval]:28:18'}

======================================================================
FAIL: test_signals_whole_tree_and_sums_cpu (test_serve_waste_leftover.StopTreeTest.test_signals_whole_tree_and_sums_cpu)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/workspace/scrum/.claude/worktrees/scrum-1986-apply-digest-224-p3-to-agents-scrum-revi/tests/test_serve_waste_leftover.py", line 61, in test_signals_whole_tree_and_sums_cpu
    self.assertEqual(cpu, 5.0)
AssertionError: 5.1 != 5.0

======================================================================
FAIL: test_backup_failure_deletes_nothing (test_shop.MdSyncTest.test_backup_failure_deletes_nothing)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/workspace/scrum/.claude/worktrees/scrum-1986-apply-digest-224-p3-to-agents-scrum-revi/tests/test_shop.py", line 1807, in test_backup_failure_deletes_nothing
    self.assertIs(self.sync(), False)
AssertionError: True is not False

----------------------------------------------------------------------
Ran 1151 tests in 311.708s

FAILED (failures=3, errors=1, skipped=8)

Ran 4605 tests in 441.6s
exit=1
```

Lint: pre-existing, no error in diff files (ruff check --select F . exit 1: F401 in tests/test_dashboard_edit_view.py, tests/test_serve_shop_blocking.py, tests/test_serve_shop_unreachable.py)
```
5 |
  |

F401 [*] `os` imported but unused
 --> tests/test_serve_shop_blocking.py:3:24
  |
1 | """Job 1794: a blocked shop call (ssh to a worker waiting out its timeout) must not hold watchdog_tick's thread, so the
2 | steps after shop_tick (idle_cleanup, stop_leftovers) still run on time."""
3 | import contextlib, io, os, threading, time, unittest
  |                        ^^
4 | from unittest import mock
  |
help: Remove unused import: `os`
  |
2 | steps after shop_tick (idle_cleanup, stop_leftovers) still run on time."""
  - import contextlib, io, os, threading, time, unittest
3 + import contextlib, io, threading, time, unittest
4 | from unittest import mock
  |

F401 [*] `unittest` imported but unused
 --> tests/test_serve_shop_unreachable.py:3:25
  |
1 | """Job 1650: shop_tick on a worker that drops mid-dispatch costs one failed ssh call, not one STEP_TIMEOUT per step.
2 | Unlike test_serve_shop.py, the real shop.py runs here; only subprocess.run (the ssh) is faked."""
3 | import subprocess, sys, unittest
  |                         ^^^^^^^^
4 | from pathlib import Path
5 | from unittest import mock
  |
help: Remove unused import: `unittest`
  |
2 | Unlike test_serve_shop.py, the real shop.py runs here; only subprocess.run (the ssh) is faked."""
  - import subprocess, sys, unittest
3 + import subprocess, sys
4 | from pathlib import Path
  |

Found 3 errors.
[*] 3 fixable with the `--fix` option.
```

Typecheck: none
Build: skipped, no runtime file in diff
E2E: skipped, fast lane
