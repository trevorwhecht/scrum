Spec writer runs on Opus when the orchestrator skips New job step 3's spec-model decision
Lane: fast
Complex: no

(1x, digest 159, job 1919-cloud-runner-export-a-worker-marker-in-a, $3.52 of $5.00). In `skills/trevskills-scrum/agent-model-clamp.py`, give a model-less `scrum-spec-writer` call `model: sonnet` when the JOB_DIR in its prompt says so: the last `spec-model` line in jev.log decides; else run `jev-gate.py spec-model <JOB_DIR>` with a 30 s timeout (it appends its own jev.log line) and use its answer. Any error, timeout or opus answer leaves the call alone, as `builder_model` does for job 1438. Add cases in `tests/test_agent_model_clamp.py` beside the builder tests: a sonnet spec-model line, an opus line and a bad JOB_DIR.
Hard stops: none
