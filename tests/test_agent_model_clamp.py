"""agent-model-clamp.py: the PreToolUse hook board.spawn wires in through --settings (job 1240).
Each test feeds the script one hook event on stdin with HOME pointed at a temp dir whose .claude/agents links the
repo's agents, so the real frontmatter pins decide."""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "trevskills-scrum" / "agent-model-clamp.py"


class AgentModelClampTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        agents = self.home / ".claude" / "agents"
        agents.mkdir(parents=True)
        for md in (ROOT / "agents").glob("*.md"):
            (agents / md.name).symlink_to(md)
        (agents / "scrum-fixture-haiku.md").write_text("---\nname: scrum-fixture-haiku\nmodel: haiku\n---\nbody\n")

    def run_hook(self, stdin):
        return subprocess.run([sys.executable, str(SCRIPT)], input=stdin, capture_output=True, text=True, timeout=30,
                              env={**os.environ, "HOME": str(self.home)})

    def event(self, kind, model=None, tool="Agent"):
        tool_input = {"description": "Review UI", "prompt": "Review round 1", "subagent_type": kind}
        if model is not None:
            tool_input["model"] = model
        return json.dumps({"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input})

    def assert_untouched(self, stdin):
        out = self.run_hook(stdin)
        self.assertEqual((out.returncode, out.stdout, out.stderr), (0, "", ""))

    def test_review_ui_on_opus_is_clamped_to_sonnet(self):
        out = self.run_hook(self.event("scrum-review-ui", "opus"))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout), {"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "allow",
            "updatedInput": {"description": "Review UI", "prompt": "Review round 1", "subagent_type": "scrum-review-ui",
                             "model": "sonnet"}}})

    def test_pricier_overrides_and_task_tool_are_clamped(self):
        for kind, model, tool, pin in (("scrum-review-code", "fable", "Agent", "sonnet"),
                                       ("scrum-digest-reader", "claude-opus-4-6", "Agent", "sonnet"),
                                       ("scrum-tracker", "opus", "Task", "sonnet"),
                                       ("scrum-fixture-haiku", "sonnet", "Agent", "haiku"),
                                       ("scrum-fixture-haiku", "claude-sonnet-4-5", "Agent", "haiku")):
            out = self.run_hook(self.event(kind, model, tool))
            self.assertEqual(json.loads(out.stdout)["hookSpecificOutput"]["updatedInput"]["model"], pin, (kind, model))

    def test_review_code_with_no_model_is_untouched(self):
        self.assert_untouched(self.event("scrum-review-code"))

    def test_same_or_cheaper_model_is_untouched(self):
        for kind, model in (("scrum-review-code", "sonnet"), ("scrum-review-e2e", "claude-sonnet-4-5"),
                            ("scrum-review-ux", "haiku"), ("scrum-fixture-haiku", "haiku")):
            with self.subTest(kind=kind, model=model):
                self.assert_untouched(self.event(kind, model))

    def test_builder_on_opus_is_untouched(self):
        self.assert_untouched(self.event("scrum-builder", "opus"))

    # Job 1438: a model-less builder call follows its job's Model decision.
    def job(self, feature="Do a thing\n\n## Goal\nx\n", spec=None, log=None):
        d = self.home / "jobs" / "1"
        d.mkdir(parents=True, exist_ok=True)
        (d / "feature.md").write_text(feature)
        if spec is not None:
            (d / "spec.md").write_text(spec)
        if log is not None:
            (d / "jev.log").write_text(log)
        return d

    def builder_event(self, d, model=None, tool="Agent"):
        tool_input = {"subagent_type": "scrum-builder", "description": "Build", "prompt": f"JOB_DIR={d}\nBuild it."}
        if model is not None:
            tool_input["model"] = model
        return json.dumps({"tool_name": tool, "tool_input": tool_input})

    def builder(self, d):
        out = self.run_hook(self.builder_event(d))
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        return json.loads(out.stdout)["hookSpecificOutput"]["updatedInput"].get("model") if out.stdout else None

    def test_builder_sonnet_when_jev_log_last_model_line_says_sonnet(self):
        d = self.job(log="t\tmodel\tq\traw\topus\t1\nt\tspec-model\tq\traw\topus\t1\nt\tmodel\tq\traw\tsonnet\t1\n")
        self.assertEqual(self.builder(d), "sonnet")

    def test_builder_opus_when_last_model_line_says_opus_even_if_complex_no(self):
        d = self.job(feature="Complex: no\nx\n", log="t\tmodel\tq\traw\topus\t1\n")
        self.assertIsNone(self.builder(d))

    def test_builder_sonnet_from_complex_no_header_and_logs_it(self):
        d = self.job(feature="Complex: no\nx\n## Goal\n")
        self.assertEqual(self.builder(d), "sonnet")
        fields = (d / "jev.log").read_text().splitlines()[-1].split("\t")
        self.assertEqual((fields[1], fields[4]), ("model", "sonnet"))

    def test_builder_complex_no_from_spec_when_feature_has_no_header(self):
        self.assertEqual(self.builder(self.job(spec="Complex: no\n## AC\n")), "sonnet")

    def test_builder_untouched_when_gate_says_opus(self):
        self.assertIsNone(self.builder(self.job(feature="")))  # an empty feature.md gives opus without a Jev call

    # Job 2542: a run-all child with a pre-written spec.md and no jev.log still gets the Model decision.
    # In process with subprocess.run mocked, so no Jev call or Keychain read happens.
    def test_builder_runs_the_model_gate_without_a_line_even_for_complex_yes(self):
        import importlib.util
        from unittest import mock
        spec = importlib.util.spec_from_file_location("agent_model_clamp", SCRIPT)
        clamp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(clamp)
        d = self.job(feature="Complex: yes\nx\n", spec="Complex: yes\n## AC\n")
        tool_input = {"subagent_type": "scrum-builder", "prompt": f"JOB_DIR={d}\nBuild it."}
        for answer, model in (("sonnet", "sonnet"), ("opus", None)):
            with mock.patch.object(clamp.subprocess, "run", return_value=mock.Mock(stdout=answer + "\n")) as run:
                new = clamp.sonnet_override(tool_input, "model")
            self.assertEqual(run.call_args.args[0][2:], ["model", str(d)])
            self.assertEqual(new and new["model"], model)

    def test_builder_explicit_opus_left_alone(self):
        for feature, log in (("Complex: no\nx\n", "t\tmodel\tq\traw\topus\t1\n"),
                             ("", "")):  # an empty feature.md makes the gate answer opus without a Jev call
            with self.subTest(feature=feature, log=log):
                self.assert_untouched(self.builder_event(self.job(feature=feature, log=log), "opus"))
        for prompt in ("no job dir here", "JOB_DIR=/nonexistent/zzz"):
            with self.subTest(prompt=prompt):
                self.assert_untouched(json.dumps({"tool_name": "Agent", "tool_input": {
                    "subagent_type": "scrum-builder", "model": "opus", "prompt": prompt}}))

    def test_builder_with_model_or_bad_job_dir_is_untouched(self):
        d = self.job(feature="Complex: no\n")
        self.assert_untouched(self.builder_event(d, "sonnet"))
        for prompt in ("no job dir here", "JOB_DIR=/nonexistent/zzz"):
            self.assert_untouched(json.dumps({"tool_name": "Agent", "tool_input": {
                "subagent_type": "scrum-builder", "prompt": prompt}}))

    # Job 3257: an explicit Opus builder follows the same Model decision.
    def test_builder_explicit_opus_follows_the_model_decision(self):
        for model, tool, feature, log in (("opus", "Agent", "Complex: yes\nx\n", "t\tmodel\tq\traw\tsonnet\t1\n"),
                                          ("claude-opus-4-6", "Task", "Complex: no\nx\n## Goal\n", "")):
            with self.subTest(model=model, tool=tool):
                d = self.job(feature=feature, log=log)
                out = self.run_hook(self.builder_event(d, model, tool))
                self.assertEqual((out.returncode, out.stderr), (0, ""))
                self.assertEqual(json.loads(out.stdout or "null"), {"hookSpecificOutput": {
                    "hookEventName": "PreToolUse", "permissionDecision": "allow",
                    "updatedInput": {"subagent_type": "scrum-builder", "description": "Build",
                                     "prompt": f"JOB_DIR={d}\nBuild it.", "model": "sonnet"}}})
                fields = (d / "jev.log").read_text().splitlines()[-1].split("\t")
                self.assertEqual((fields[1], fields[4]), ("model", "sonnet"))

    def test_promoted_builder_is_never_clamped(self):
        d = self.job(feature="Complex: no\nx\n",
                     log="t\tmodel\tq\traw\tsonnet\t1\nt\tpromote\t-\tchanges round 1\topus\t0.0\n")
        for model in ("opus", None):
            with self.subTest(model=model):
                self.assert_untouched(self.builder_event(d, model))
        self.assertEqual(self.spec_writer(f"JOB_DIR={d}"), "sonnet")  # promote is the builder's mark only

    def test_builder_fable_and_cheaper_models_are_untouched(self):
        d = self.job(feature="Complex: no\nx\n## Goal\n")
        for model in ("fable", "sonnet", "haiku"):
            with self.subTest(model=model):
                self.assert_untouched(self.builder_event(d, model))

    # Job 1933: a model-less spec-writer call follows its job's spec-model decision.
    def spec_writer(self, prompt):
        stdin = json.dumps({"tool_name": "Agent", "tool_input": {"subagent_type": "scrum-spec-writer",
                                                                 "description": "Spec", "prompt": prompt}})
        out = self.run_hook(stdin)
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        return json.loads(out.stdout)["hookSpecificOutput"]["updatedInput"].get("model") if out.stdout else None

    def test_spec_writer_sonnet_when_last_spec_model_line_says_sonnet(self):
        d = self.job(log="t\tspec-model\tq\traw\topus\t1\nt\tmodel\tq\traw\topus\t1\nt\tspec-model\tq\traw\tsonnet\t1\n")
        self.assertEqual(self.spec_writer(f"JOB_DIR={d}\nSpec it."), "sonnet")

    def test_spec_writer_untouched_when_last_spec_model_line_says_opus(self):
        d = self.job(feature="Complex: no\nx\n", log="t\tspec-model\tq\traw\tsonnet\t1\nt\tspec-model\tq\traw\topus\t1\n")
        self.assertIsNone(self.spec_writer(f"JOB_DIR={d}"))

    def test_spec_writer_runs_the_gate_without_a_line_and_it_logs(self):
        d = self.job(feature="Complex: no\nx\n## Goal\n")  # the gate answers sonnet from the header, no Jev call
        self.assertEqual(self.spec_writer(f"JOB_DIR={d}"), "sonnet")
        fields = (d / "jev.log").read_text().splitlines()[-1].split("\t")
        self.assertEqual((fields[1], fields[4]), ("spec-model", "sonnet"))

    def test_spec_writer_untouched_when_gate_says_opus(self):
        d = self.job(feature="")  # an empty feature.md gives opus without a Jev call
        self.assertIsNone(self.spec_writer(f"JOB_DIR={d}"))

    def test_spec_writer_with_model_or_bad_job_dir_is_untouched(self):
        d = self.job(feature="Complex: no\n")
        for model in ("fable", "sonnet", "haiku"):
            with self.subTest(model=model):
                self.assert_untouched(json.dumps({"tool_name": "Agent", "tool_input": {
                    "subagent_type": "scrum-spec-writer", "model": model, "prompt": f"JOB_DIR={d}"}}))
        for prompt in ("no job dir here", "JOB_DIR=/nonexistent/zzz"):
            for extra in ({}, {"model": "opus"}):
                self.assert_untouched(json.dumps({"tool_name": "Agent", "tool_input": {
                    "subagent_type": "scrum-spec-writer", "prompt": prompt, **extra}}))

    # Job 3300: an explicit Opus spec writer follows the same spec-model decision.
    def test_spec_writer_explicit_opus_follows_the_spec_model_decision(self):
        for model, tool, feature, log in (("opus", "Agent", "x\n", "t\tspec-model\tq\traw\tsonnet\t1\n"),
                                          ("claude-opus-4-6", "Task", "Complex: no\nx\n## Goal\n", "")):
            with self.subTest(model=model, tool=tool):
                d = self.job(feature=feature, log=log)
                tool_input = {"subagent_type": "scrum-spec-writer", "prompt": f"JOB_DIR={d}", "model": model}
                out = self.run_hook(json.dumps({"tool_name": tool, "tool_input": tool_input}))
                self.assertEqual((out.returncode, out.stderr), (0, ""))
                self.assertEqual(json.loads(out.stdout or "null"), {"hookSpecificOutput": {
                    "hookEventName": "PreToolUse", "permissionDecision": "allow",
                    "updatedInput": {**tool_input, "model": "sonnet"}}})
                fields = (d / "jev.log").read_text().splitlines()[-1].split("\t")
                self.assertEqual((fields[1], fields[4]), ("spec-model", "sonnet"))
        d = self.job(log="t\tspec-model\tq\traw\topus\t1\n")
        self.assert_untouched(json.dumps({"tool_name": "Agent", "tool_input": {
            "subagent_type": "scrum-spec-writer", "model": "opus", "prompt": f"JOB_DIR={d}"}}))

    def test_non_scrum_agent_is_untouched(self):
        self.assert_untouched(self.event("general-purpose", "opus"))

    def test_garbage_stdin_exits_zero_with_no_output(self):
        for stdin in ("not json{", "", "[1, 2]", json.dumps({"tool_name": "Agent", "tool_input": "x"})):
            with self.subTest(stdin=stdin):
                self.assert_untouched(stdin)

    def test_missing_or_unsafe_agent_name_is_untouched(self):
        for kind in ("scrum-not-an-agent", "scrum-../../etc/passwd", "scrum-review-ui/../scrum-review-ui"):
            with self.subTest(kind=kind):
                self.assert_untouched(self.event(kind, "opus"))

    def test_other_tools_are_untouched(self):
        self.assert_untouched(self.event("scrum-review-ui", "opus", tool="Bash"))


if __name__ == "__main__":
    unittest.main()
