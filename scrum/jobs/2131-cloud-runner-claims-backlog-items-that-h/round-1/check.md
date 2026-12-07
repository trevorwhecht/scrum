CHECK: PASS
Test: related only (cloud_claim_plain, serve_offload, cloud_runner, serve_shop, backlog, contracts, cloud_api_home, cloud_artifacts, cloud_launch_prompt, test_board -k cloud_claim/requeue/cmd_ready, test_serve -k idle_claim/busy/offload): all exit 0.
Typecheck: none
Lint: pre-existing, ruff F841 in tests/test_dashboard_cooldown.py:130, not in diff
Build: skipped, no runtime file in diff
E2E: skipped, fast lane
