STATUS: READY
## Summary
Replaced the one occurrence of digest 224 p3's old text in `agents/scrum-review-ux.md` with the new text, byte for byte (the swap was scripted from spec.md's fenced blocks; old text count = 1, old 664 chars → new 658 chars; file now 22314 chars, under the 22350 cap). Retargeted the one contract pin on the old wording and added a pin for the new offline clause.

## Acceptance criteria
1. Replace the one occurrence of the old text in `agents/scrum-review-ux.md` with the new text — verified by `git diff origin/main -- agents/scrum-review-ux.md` (1 line changed, exactly old→new) and `python3 -m unittest discover -s tests -p 'test_contracts.py'` — PASS
   - RED (source restored to origin/main, test at HEAD): `python3 -m unittest tests.test_contracts.ContractTest.test_review_ui_ux_read_shared_render_base` → `FAIL ... AssertionError: '\`<dir>/manifest.json\` instead of a BASE worktree' not found` — FAILED (failures=1)
   - GREEN: `python3 -m unittest discover -s tests -p 'test_contracts.py'` → Ran 382 tests, OK (skipped=1)

## Rulings
- Ruling: retargeted `test_review_ui_ux_read_shared_render_base` (tests/test_contracts.py) so review-ui still expects "instead of adding the BASE worktree" and review-ux expects "instead of a BASE worktree", and added an assert for "or, offline, symlink WORKTREE's `node_modules` and run `next dev --webpack`" in review-ux's **Compare with the base.** paragraph — the new text drops the pinned phrase in ux only; the offline phrase is unique to the new rule — cost if wrong: a test edit to revert.
- Ruling: `test_review_agents_base_render_before_additive` ("is never called additive" count 1, 22350 cap) and `test_no_unrequested_redesigns` still pass unchanged — the new text keeps that phrase once and the file shrank by 6 chars.
- Ruling: Lint (`ruff check --select F .`) exits 1 on 3 F401 unused imports in tests/test_dashboard_edit_view.py, tests/test_serve_shop_blocking.py, tests/test_serve_shop_unreachable.py — none are in this diff (diff touches only agents/scrum-review-ux.md and tests/test_contracts.py); left alone as out of scope.
- Typecheck: none (PROJECT). No shell command or SQL was added to markdown beyond the prose clause from the digest.

## Scrum map
- none

## Commits
- 69b272c1 Apply digest 224 p3 to agents/scrum-review-ux.md
