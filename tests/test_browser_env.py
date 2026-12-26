import os, shutil, subprocess, tempfile, unittest
from pathlib import Path
from unittest import mock

import browser_env

HERE = Path(__file__).resolve().parent


class FakeTest(unittest.TestCase):
    def test_x(self):
        pass


class PlaywrightRootTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)

    def root(self, name, playwright=True):
        d = self.base / name
        (d / ("playwright" if playwright else "@playwright/cli")).mkdir(parents=True)
        return str(d)

    def test_first_root_whose_chromium_launches(self):
        cli_only, no_chromium, good, later = (self.root("cli", playwright=False), self.root("bare"), self.root("good"),
                                              self.root("later"))
        probes = []

        def probe(node, root):
            probes.append(root)
            return "Executable doesn't exist" if root == no_chromium else None
        with mock.patch.object(browser_env, "probe", probe):
            got = browser_env.playwright_root("node", {"NODE_PATH": cli_only + os.pathsep + no_chromium, "PATH": ""},
                                              fallbacks=(good, later))
        self.assertEqual(got, (good, None))
        self.assertEqual(probes, [no_chromium, good])  # a root without a playwright folder is never probed

    def test_none_found_names_every_root_tried(self):
        cli_only, no_chromium = self.root("cli", playwright=False), self.root("bare")
        with mock.patch.object(browser_env, "probe", lambda node, root: "Executable doesn't exist"):
            root, why = browser_env.playwright_root("node", {"PATH": ""}, fallbacks=(cli_only, no_chromium))
        self.assertIsNone(root)
        self.assertIn(cli_only + ": no playwright module", why)
        self.assertIn(no_chromium + ": Executable doesn't exist", why)

    def fake_playwright(self, name, launch):
        """A node_modules root whose `playwright` module's chromium.launch(opts) runs the JS body `launch`."""
        root = self.root(name)
        (Path(root) / "playwright" / "index.js").write_text(
            "exports.chromium = {launch: async opts => { %s return {close: async () => {}}; }};\n" % launch)
        return root

    def test_scrum_chrome_sets_executable_path_for_probe_and_run(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not on PATH")
        root = self.fake_playwright("exe", 'if (!(opts && opts.executablePath === "/x/chrome")) throw new Error("Executable doesn\'t exist");')
        env = dict(os.environ, SCRUM_CHROME="/x/chrome")
        env.pop("NODE_PATH", None)
        with mock.patch.dict(os.environ, {"SCRUM_CHROME": "/x/chrome"}):
            self.assertIsNone(browser_env.probe(node, root))
        self.test = FakeTest("test_x")
        with mock.patch.object(browser_env, "found_root", lambda n, e: (root, None)), mock.patch.dict(browser_env.SPENT, clear=True):
            got = browser_env.run(self.test, node, 'const {chromium} = require("playwright");'
                                  ' chromium.launch({headless: true}).then(() => console.log(JSON.stringify("ok")))', env)
        self.assertEqual(got, "ok")
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SCRUM_CHROME", None)
            self.assertIn("Executable doesn't exist", browser_env.probe(node, root))  # unset: the plain launch

    def test_shop_local_root_is_a_fallback(self):
        self.assertIn(os.path.expanduser("~/.local/lib/node_modules"), browser_env.FALLBACK_ROOTS)

    def test_probe_falls_back_to_system_chrome(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not on PATH")
        chrome_only = self.fake_playwright("chrome", 'if (!(opts && opts.channel === "chrome")) throw new Error("Executable doesn\'t exist");')
        neither = self.fake_playwright("none", 'throw new Error("Executable doesn\'t exist");')
        self.assertIsNone(browser_env.probe(node, chrome_only))
        self.assertEqual(browser_env.probe(node, neither), "Executable doesn't exist")

    def test_npm_global_root_is_tried(self):
        bin_dir = self.base / "bin"
        bin_dir.mkdir()
        npm = bin_dir / "npm"
        glob = self.root("global")
        npm.write_text(f"#!/bin/sh\necho {glob}\n")
        npm.chmod(0o755)
        with mock.patch.object(browser_env, "probe", lambda node, root: None):
            self.assertEqual(browser_env.playwright_root("node", {"PATH": str(bin_dir)}, fallbacks=()), (glob, None))


class RunTest(unittest.TestCase):
    def setUp(self):
        browser_env.SPENT.clear()
        self.addCleanup(browser_env.SPENT.clear)
        patcher = mock.patch.object(browser_env, "found_root", lambda node, env: ("/pw/node_modules", None))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.test = FakeTest("test_x")

    def done(self, stdout):
        return subprocess.CompletedProcess([], 0, stdout=stdout, stderr="")

    def test_returns_last_json_line_with_node_path_set(self):
        with mock.patch.object(browser_env.subprocess, "run", return_value=self.done('noise\n{"a": 1}\n')) as run:
            self.assertEqual(browser_env.run(self.test, "node", "S", {"X": "1"}), {"a": 1})
        self.assertEqual(run.call_args.args[0], ["node", "-e", browser_env.LAUNCH_WRAP + "S"])
        self.assertEqual(run.call_args.kwargs["env"]["NODE_PATH"], "/pw/node_modules")
        self.assertEqual(run.call_args.kwargs["env"]["X"], "1")
        self.assertEqual(run.call_args.kwargs["timeout"], 120)

    def test_script_skip_line_skips_with_its_reason(self):
        with mock.patch.object(browser_env.subprocess, "run", return_value=self.done('{"skip": "chromium failed to launch: x"}\n')):
            with self.assertRaisesRegex(unittest.SkipTest, "chromium failed to launch: x"):
                browser_env.run(self.test, "node", "S", {})

    def test_a_list_result_is_returned(self):
        with mock.patch.object(browser_env.subprocess, "run", return_value=self.done('[1, 2]\n')):
            self.assertEqual(browser_env.run(self.test, "node", "S", {}), [1, 2])

    def test_no_playwright_skips_with_reason(self):
        with mock.patch.object(browser_env, "found_root", lambda node, env: (None, "no Playwright: /a: no playwright module")), \
                mock.patch.object(browser_env.subprocess, "run") as run:
            with self.assertRaisesRegex(unittest.SkipTest, "no Playwright: /a: no playwright module"):
                browser_env.run(self.test, "node", "S", {})
        run.assert_not_called()

    def test_module_cap_well_under_the_bash_cap(self):
        self.assertLessEqual(browser_env.MODULE_CAP_S, 300)
        self.assertLessEqual(browser_env.SCRIPT_CAP_S, 120)

    def test_spent_module_cap_skips_without_running(self):
        browser_env.SPENT[FakeTest.__module__] = 300
        with mock.patch.object(browser_env.subprocess, "run") as run:
            with self.assertRaisesRegex(unittest.SkipTest, "300 s browser time cap"):
                browser_env.run(self.test, "node", "S", {})
        run.assert_not_called()

    def test_timeout_is_the_cap_left_and_hitting_it_skips(self):
        browser_env.SPENT[FakeTest.__module__] = 250
        with mock.patch.object(browser_env.subprocess, "run", side_effect=subprocess.TimeoutExpired("node", 50)) as run:
            with self.assertRaisesRegex(unittest.SkipTest, "300 s browser time cap"):
                browser_env.run(self.test, "node", "S", {})
        self.assertEqual(run.call_args.kwargs["timeout"], 50)
        self.assertGreaterEqual(browser_env.SPENT[FakeTest.__module__], 250)

    def test_script_timeout_inside_the_cap_still_errors(self):
        with mock.patch.object(browser_env.subprocess, "run", side_effect=subprocess.TimeoutExpired("node", 120)):
            with self.assertRaises(subprocess.TimeoutExpired):
                browser_env.run(self.test, "node", "S", {})

    def test_spent_time_adds_up_per_module(self):
        now, took = [10.0], [30.0, 5.0]

        def run(*_, **__):
            now[0] += took.pop(0)
            return self.done('{}\n')
        with mock.patch.object(browser_env.time, "monotonic", side_effect=lambda: now[0]), \
                mock.patch.object(browser_env.subprocess, "run", side_effect=run):
            browser_env.run(self.test, "node", "S", {})
            browser_env.run(self.test, "node", "S", {})
        self.assertEqual(browser_env.SPENT[FakeTest.__module__], 35.0)


class BrowserModulesUseHelperTest(unittest.TestCase):
    def test_every_browser_module_runs_through_browser_env(self):
        mods = sorted(HERE.glob("*_browser.py")) + [HERE / "test_dashboard_routing.py"]
        self.assertGreater(len(mods), 10)
        for path in mods:
            text = path.read_text()
            self.assertFalse('"root", "-g"' in text, path.name)
            self.assertIn("browser_env.run(self, self.node, ", text, path.name)
