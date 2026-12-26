#!/usr/bin/env python3
"""PreToolUse hook (Agent|Task), wired into every headless scrum run by board.spawn's --settings JSON (NO_CACHE_TAX).

Job 1240: a scrum agent whose frontmatter pins `model: sonnet` or `model: haiku` (read from ~/.claude/agents, which
install.sh links to this repo's agents/) keeps that model when the orchestrator passes a pricier `model` override
(opus, fable, or a full id of a pricier family): the hook rewrites `model` to the frontmatter value. Every other call,
and any error, exits 0 with no output, so the hook never blocks a run. Builder, spec-writer, planner and approver pin
opus on purpose, so this rule never touches them.

Job 1438: a `scrum-builder` call with no `model` (the orchestrator skipped New job step 3's builder Model decision, so
the builder ran on Opus) gets `model: sonnet` when the JOB_DIR named in its prompt says so: jev.log's last `model` line
decides sonnet, or, with no such line, `jev-gate.py model <JOB_DIR>` (30 s timeout, appends its own jev.log line)
answers sonnet (job 2542: a run-all child with a pre-written spec.md skipped step 3's Model decision and a `Complex: yes`
header left it on Opus with no Jev call). Any error or an opus answer leaves the call alone.

Job 3257: a `scrum-builder` call whose `model` names Opus follows the same decision as a model-less one (messageManager
job 497, a shop job, passed `model: opus` with no decision run). A job whose jev.log has a `promote` line keeps its
builder on Opus, with or without an explicit `model`.

Job 1933: a model-less `scrum-spec-writer` call (the orchestrator skipped New job step 3's spec-model decision) gets
`model: sonnet` when jev.log's last `spec-model` line says sonnet, or, with no such line, when
`jev-gate.py spec-model <JOB_DIR>` (30 s timeout, appends its own jev.log line) answers sonnet. An error, a timeout or
an opus answer leaves the call alone.

Job 3300: a `scrum-spec-writer` call whose `model` names Opus follows that same decision (messageManager job 497's spec
writer passed it with no decision run)."""
import json, os, re, subprocess, sys
from pathlib import Path

RANK = {"haiku": 0, "sonnet": 1}  # any other model (opus, fable, inherit, an unknown id) ranks 2: pricier than both


def job_dir(tool_input):
    """The existing JOB_DIR named in the call's prompt, else None."""
    m = re.search(r"JOB_DIR\s*[=:]\s*[`'\"]?(/[^\s`'\"),;]+)", tool_input.get("prompt") or "")
    job = Path(m.group(1)) if m else None
    return job if job is not None and job.is_dir() else None


def last_decision(job, step):
    """The last `step` line's decision in job's jev.log, else None."""
    log, last = job / "jev.log", None
    if log.is_file():
        for line in log.read_text(errors="replace").splitlines():
            f = line.split("\t")
            if len(f) >= 5 and f[1] == step:
                last = f[4].strip()
    return last


MODEL_STEP = {"scrum-builder": "model", "scrum-spec-writer": "spec-model"}  # subagent_type -> jev step


def sonnet_override(tool_input, step):
    """The updatedInput for a call whose job's jev `step` says sonnet, else None."""
    job = job_dir(tool_input)
    if job is None or step == "model" and last_decision(job, "promote") is not None:
        return None  # a promoted builder was put on Opus on purpose (lanes/merge.md Sonnet promotion)
    last = last_decision(job, step)
    if last is None:
        gate = os.path.join(os.path.dirname(os.path.realpath(__file__)), "jev-gate.py")
        last = subprocess.run([sys.executable, gate, step, str(job)], capture_output=True, text=True,
                              timeout=30, check=True).stdout.strip()
    return {**tool_input, "model": "sonnet"} if last == "sonnet" else None


def clamp(event):
    """The hook output for one PreToolUse event, or None to leave the call alone."""
    tool_input = event["tool_input"]
    kind, model = tool_input.get("subagent_type"), tool_input.get("model")
    opus = isinstance(model, str) and "opus" in model.lower()
    if event.get("tool_name") in ("Agent", "Task") and kind in MODEL_STEP and (not model or opus):
        new = sonnet_override(tool_input, MODEL_STEP[kind])
        return new and {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                                               "updatedInput": new}}
    if event.get("tool_name") not in ("Agent", "Task") or not isinstance(model, str) or not model \
            or not isinstance(kind, str) or not re.fullmatch(r"scrum-[a-z0-9-]+", kind):
        return None
    text = (Path.home() / ".claude" / "agents" / f"{kind}.md").read_text()
    pin = re.search(r"^model:\s*(\S+)\s*$", text.split("---", 2)[1], re.M) if text.startswith("---") else None
    pin = pin.group(1) if pin else None
    asked = next((r for family, r in RANK.items() if family in model.lower()), 2)
    if pin not in RANK or asked <= RANK[pin]:
        return None
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                                   "updatedInput": {**tool_input, "model": pin}}}


def main():
    try:
        out = clamp(json.loads(sys.stdin.read()))
    except Exception:  # bad JSON, a missing agent file, an odd shape: fail open, never block a run
        return 0
    if out:
        print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
