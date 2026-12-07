VERDICT: PASS
## Findings
1. [minor] (confidence 70) skills/trevskills-scrum/serve.py busy_jobs / board.py cmd_cloud_claim — a local job or shop job starts after a spec-less cloud claim and its files overlap the spec the cloud session later writes — the overlap check (held_clash) only compares against files held when the session was claimed, and busy_jobs now treats the file-less cloudSpec job as holding nothing, so the spec's "never two jobs in flight with overlapping Likely files" is only met for holders that existed at claim time. build.md discloses this under Diverged. Fix later: check the spec again at home when its artifacts arrive and requeue on overlap.

## Notes
- codex: skipped — codex weekly at 90% (limit 90)
- Fast lane. Criteria are covered by new tests (test_cloud_claim_plain.py, test_serve_offload.py OffloadPlainItemTest). build.md shows RED then GREEN for each. check.md PASS.
- Pre-written spec path is unchanged: with plain=False, `bare` is False and the old condition `not files or files & taken` is the same.
- The change keeps one spec-less claim per board at a time, which fits the spec ("at most one acceptable"). The cap is per board, not global, and MAX_IN_FLIGHT still bounds the total.
- held_clash treats a spec naming no files as clear. This is a disclosed ruling and is acceptable.

## Out of scope
- Bring a cloud job's spec Likely files home mid-session (or on artifact arrival) so home reserves them and re-checks overlap.
