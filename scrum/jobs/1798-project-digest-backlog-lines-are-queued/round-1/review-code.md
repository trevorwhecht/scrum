VERDICT: PASS
## Findings
No findings.
## Notes
- codex: ran, no actionable findings.
- Behaviour of the helpers is preserved: load_json returns None on OSError/ValueError, and board._write_json uses the same tmp + os.replace pattern (indent 2 instead of 1 is harmless, since readers use json.loads).
- The 2-space indent on the four bodies is what the spec asks for. It differs from the file's 4-space style, so it is a taste point only.
- The new test puts research_home on a separate dir and asserts that dir's backlog stays empty. The old regex would have routed that line there, so the test guards the change. build.md records it RED before and GREEN after.
- check.md: full run passes (4261 tests).
