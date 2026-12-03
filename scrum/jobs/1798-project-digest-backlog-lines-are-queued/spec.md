Narrow PIPELINE_LINE_RE and share JSON record helpers
Lane: fast
Complex: no

Make `PIPELINE_LINE_RE` in `skills/trevskills-scrum/serve.py` match only `board.py`, `serve.py`, `dashboard.html` or `skills/trevskills-scrum/`; in `tests/test_serve.py` change the `Dashboard row clips` line in `test_digest_auto_routes_pipeline_backlog_proposal_to_scrum_board` to name `skills/trevskills-scrum/dashboard.html` and add a case where a line naming `src/app/admin/dashboard/views/orders/OrdersView-helpers.ts` stays on the project board. Also make `e2e_full_record` and `ui_sweep_record` each `return rec if isinstance(rec := load_json(root / <its file>), dict) else None`, and `write_e2e_full` and `write_ui_sweep` each call `board._write_json(root / <its file>, rec)`, deleting the four copied bodies.

## Pre-written spec

# Narrow PIPELINE_LINE_RE and share the JSON record helpers
UI surface: no
Hard stops: none
Human setup: none
Lane: fast
Complex: no

## Problem
`PIPELINE_LINE_RE` in `serve.py` matches bare `dashboard`, so a project digest backlog line naming a project path such as `src/app/admin/dashboard/...` is routed to the scrum board. Separately, `e2e_full_record`/`ui_sweep_record` and `write_e2e_full`/`write_ui_sweep` hold copied JSON read/write bodies that `load_json` and `board._write_json` already cover.

## Scope
In:
- `PIPELINE_LINE_RE` matches only `board.py`, `serve.py`, `dashboard.html` or `skills/trevskills-scrum/`.
- `e2e_full_record` and `ui_sweep_record` each `return rec if isinstance(rec := load_json(root / <its file>), dict) else None`; `write_e2e_full` and `write_ui_sweep` each call `board._write_json(root / <its file>, rec)`; the four copied bodies are deleted (indent changes 1 to 2).
- `tests/test_serve.py`: in `test_digest_auto_routes_pipeline_backlog_proposal_to_scrum_board` the `Dashboard row clips` line names `skills/trevskills-scrum/dashboard.html`; add a case for a line naming `src/app/admin/dashboard/views/orders/OrdersView-helpers.ts` staying on the project board.
- Existing record tests read via json.loads, so need no edit.
Out: no other routing or helper changes.

## Acceptance criteria
1. A digest backlog line naming `src/app/admin/dashboard/views/orders/OrdersView-helpers.ts` is added to the project board, not the research home (verify: new test in `tests/test_serve.py`, with `research_home` patched to a separate home dir whose backlog stays empty).
2. A line naming `skills/trevskills-scrum/dashboard.html` still matches `PIPELINE_LINE_RE`, as do `board.py`, `serve.py` and `skills/trevskills-scrum/` (verify: updated test plus existing tests).
3. `e2e_full_record` and `ui_sweep_record` return a dict from a valid file and None for a missing, malformed or non-dict file (verify: existing record tests in `tests/test_serve.py` and `tests/test_serve_e2e_full_handover.py`).
4. `write_e2e_full` and `write_ui_sweep` write via `board._write_json` and the file round-trips through json.loads (verify: the same existing tests).

## Likely files
- `skills/trevskills-scrum/serve.py` (e2e_full_record, write_e2e_full, ui_sweep_record, write_ui_sweep; PIPELINE_LINE_RE)
- `tests/test_serve.py`

## Assumptions
- Size: about 2 files, 30 lines
- `board` is already imported in serve.py, and `load_json` is defined in serve.py.
- A line naming only `dashboard.html` of another project is matched too.
