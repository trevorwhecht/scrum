Backlog: add
Item: board.py cmd_stuck_escalate: set stuckFiled only after cmd_backlog_add succeeds (or clear it on failure) so a failed backlog write is retried by stuck_tick; add a test in tests/test_board.py (from 2761-waiting-on-you-holds-only-a-conversation)
