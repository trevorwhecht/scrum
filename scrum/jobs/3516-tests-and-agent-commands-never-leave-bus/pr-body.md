- report_hogs counts two or more orphans (ppid 1) with the same command as one pack, summing per-member CPU growth (joining or exiting members add no spike); it still only reports.
- New stop_empty_loops (with the self-contained empty_loop_candidates rule) SIGTERMs orphaned, childless agent shell snapshots running an empty loop past LEFTOVER_GRACE_MIN with CPU at least a tenth of their age, and logs each as orphan waste with empty_loop=True; idle_cleanup runs it every pass.
- SHOP_CLEANUP_SCRIPT embeds the same function source, stops matching loops with signal 15 and prints loop lines; shop_cleanup logs them as waste with worker=<alias>.
- Builder and debugger rules and the repo CLAUDE.md say a load test carries its time limit in its own command; test_contracts asserts it.

Clean round: check gate + reviews. Spec and reviews: scrum/jobs/3516-tests-and-agent-commands-never-leave-bus/

🤖 Generated with [Claude Code](https://claude.com/claude-code)
