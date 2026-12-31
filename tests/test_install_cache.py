"""Job 2549: `board.py install <dir>` fills one shared npm install per lockfile sha and APFS-clones it into each worktree."""
import hashlib, io, json, os, sys, tempfile, time, unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ["SCRUM_MUTE"] = "1"
import board  # noqa: E402

# A fake npm: logs "<cwd>|<HOME>|<CLAUDE_HOME>|<CODEX_HOME>|<args>" and makes node_modules on ci/install.
# FAKE_NPM_FAIL=<first arg> makes that call exit 3.
FAKE_NPM = """#!/bin/sh
echo "$PWD|$HOME|$CLAUDE_HOME|$CODEX_HOME|$*" >> "$FAKE_LOG"
if [ "${FAKE_NPM_FAIL:-}" = "$1" ]; then exit 3; fi
# FAKE_PLAIN_FILL_FAIL=1 makes the Install without --ignore-scripts exit 5 inside a fill folder.
if [ -n "${FAKE_PLAIN_FILL_FAIL:-}" ] && [ "$*" = "ci" ]; then case "$PWD" in */.fill-*) exit 5 ;; esac; fi
case "$1" in
  ci|install) if [ -n "${FAKE_NPM_EMPTY:-}" ]; then exit 0; fi
    # like npm: a plain install over a filled tree is up to date and runs no dependency install script
    if [ "$*" = install ] && [ -d node_modules ]; then exit 0; fi
    built=built; if [ "$2" = --ignore-scripts ]; then built=unbuilt; fi
    mkdir -p node_modules/dep && echo $built > node_modules/dep/index.js; /bin/cp package.json node_modules/seen-package.json ;;
  rebuild) if [ -d node_modules/dep ]; then echo built > node_modules/dep/index.js; fi ;;
  run) if [ "${FAKE_RUN_FAIL:-}" = "$2" ]; then exit 4; fi ;;
esac
exit 0
"""
# A fake cp: logs its args, then copies without -c so the test runs on any filesystem. FAKE_CP_FAIL=1 makes it exit 1
# after leaving a partial target behind.
FAKE_CP = """#!/bin/sh
echo "$*" >> "$FAKE_CP_LOG"
if [ "${FAKE_CP_FAIL:-}" = "1" ]; then mkdir -p "$4/partial"; exit 1; fi
exec /bin/cp -R "$3" "$4"
"""


class InstallCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.repo = self.base / "billmeez"
        self.root = self.repo / "scrum"
        self.root.mkdir(parents=True)
        self.cache = self.base / "cache"
        self.bin = self.base / "bin"
        self.bin.mkdir()
        for name, body in (("npm", FAKE_NPM), ("cp", FAKE_CP)):
            (self.bin / name).write_text(body)
            (self.bin / name).chmod(0o755)
        self.log = self.base / "npm.log"
        self.cp_log = self.base / "cp.log"
        env = mock.patch.dict(os.environ, {"PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                                           "SCRUM_NODE_CACHE": str(self.cache), "FAKE_LOG": str(self.log),
                                           "FAKE_CP_LOG": str(self.cp_log)})
        env.start()
        self.addCleanup(env.stop)
        for k in ("FAKE_NPM_FAIL", "FAKE_RUN_FAIL", "FAKE_CP_FAIL", "FAKE_NPM_EMPTY", "FAKE_PLAIN_FILL_FAIL"):
            os.environ.pop(k, None)
        self.project("npm ci")
        nv = mock.patch.object(board, "_node_version", side_effect=lambda env=None: self.node_version)
        self.node_version = "v22.1.0"
        nv.start()
        self.addCleanup(nv.stop)

    def project(self, install):
        (self.root / "project.md").write_text(f"# Project\n- Stack: x\n- Install: {install}\n- Test: npm test\n")

    def target(self, name, lock='{"lockfileVersion": 3}', npmrc=True):
        d = self.base / "wt" / name
        d.mkdir(parents=True)
        (d / "package.json").write_text(json.dumps({"name": "x", "scripts": {"postinstall": "prisma generate"},
                                                    "dependencies": {"a": "1"}}))
        if lock is not None:
            (d / "package-lock.json").write_text(lock)
        if npmrc:
            (d / ".npmrc").write_text("fund=false\n")
        return d

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def run_install(self, d, home=None):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = board.cmd_install(self.root, d, home)
        return rc, out.getvalue()

    def key(self, lock='{"lockfileVersion": 3}', node=None):
        node = self.node_version if node is None else node
        return self.cache / "billmeez" / hashlib.sha256(lock.encode() + b"\0" + node.encode()).hexdigest()

    def test_miss_fills_once_then_clones(self):
        d = self.target("a")
        rc, _ = self.run_install(d)
        self.assertEqual(rc, 0)
        calls = self.calls()
        fill = [c for c in calls if c.endswith("|ci --ignore-scripts")]
        self.assertEqual(len(fill), 1, calls)
        fill_dir = Path(fill[0].split("|")[0])
        self.assertEqual(fill_dir.parent, self.cache / "billmeez")
        self.assertNotEqual(fill_dir, self.key())
        self.assertTrue(any(c.startswith(f"{fill_dir}|") and c.endswith("|rebuild") for c in calls), calls)
        self.assertLess([c.split("|")[-1] for c in calls].index("ci --ignore-scripts"),
                        [c.split("|")[-1] for c in calls].index("rebuild"))
        self.assertFalse(fill_dir.exists())
        self.assertTrue((self.key() / "node_modules" / "dep" / "index.js").is_file())
        self.assertEqual(sorted(p.name for p in self.key().iterdir()),
                         [".npmrc", "node_modules", "package-lock.json", "package.json"])
        seen = json.loads((self.key() / "node_modules" / "seen-package.json").read_text())
        self.assertNotIn("scripts", seen)
        self.assertEqual(seen["dependencies"], {"a": "1"})
        self.assertEqual(self.cp_log.read_text().split(),
                         ["-cR", "--", str(self.key() / "node_modules"), str(d / "node_modules")])
        self.assertEqual((d / "node_modules" / "dep" / "index.js").read_text(), "built\n")
        self.assertTrue((self.cache / "billmeez" / ".lock").exists())

    def test_same_lockfile_clones_without_install(self):
        self.run_install(self.target("a"))
        before = len(self.calls())
        d = self.target("b")
        rc, _ = self.run_install(d)
        self.assertEqual(rc, 0)
        new = self.calls()[before:]
        self.assertEqual([c.split("|")[-1] for c in new], ["run postinstall --if-present", "run prepare --if-present"])
        self.assertTrue((d / "node_modules" / "dep" / "index.js").is_file())
        rows = (self.cache / "install.log").read_text().splitlines()
        self.assertEqual([r.split("\t")[1:] for r in rows],
                         [["billmeez", str(self.base / "wt" / "a"), "fill", "0"],
                          ["billmeez", str(d), "clone", "0"]])

    def test_changed_lockfile_new_key(self):
        self.run_install(self.target("a"))
        d = self.target("b", lock='{"lockfileVersion": 3, "x": 1}')
        self.run_install(d)
        self.assertEqual(len([c for c in self.calls() if c.endswith("|ci --ignore-scripts")]), 2)
        self.assertTrue((self.key() / "node_modules").is_dir())
        self.assertTrue((self.key('{"lockfileVersion": 3, "x": 1}') / "node_modules").is_dir())

    def test_node_version_keys_cache(self):
        self.run_install(self.target("a"))
        self.node_version = "v24.0.0"
        d = self.target("b")
        self.run_install(d)
        self.assertEqual(len([c for c in self.calls() if c.endswith("|ci --ignore-scripts")]), 2)
        self.assertTrue((self.key(node="v22.1.0") / "node_modules").is_dir())
        self.assertTrue((self.key(node="v24.0.0") / "node_modules").is_dir())

    def assert_plain(self, d, install):
        self.assertFalse((self.cache / "billmeez").exists())
        self.assertFalse(self.cp_log.exists())
        return [c for c in self.calls() if c.startswith(f"{d}|")]

    def test_shell_operator_install_runs_plain(self):
        for n, install in enumerate(("npm ci && npm run gen", "npm ci; true", "npm ci | cat", "npm ci || npm install")):
            with self.subTest(install=install):
                self.project(install)
                d = self.target(f"op{n}")
                with mock.patch.object(board.subprocess, "run", return_value=mock.Mock(returncode=0)) as run:
                    rc, _ = self.run_install(d)
                self.assertEqual(rc, 0)
                self.assertEqual(run.call_count, 1)
                self.assertEqual(run.call_args.args[0], install)
                self.assertEqual(run.call_args.kwargs["cwd"], d)
                self.assertTrue(run.call_args.kwargs["shell"])
                self.assertFalse((self.cache / "billmeez").exists())

    def test_unsafe_package_json_skips_cache(self):
        cases = {"preinstall": {"scripts": {"preinstall": "x"}}, "install": {"scripts": {"install": "x"}},
                 "workspaces": {"workspaces": ["packages/*"]},
                 "file": {"dependencies": {"a": "file:../a"}}, "link": {"devDependencies": {"a": "link:../a"}}}
        for name, extra in cases.items():
            with self.subTest(name=name):
                d = self.target(name)
                (d / "package.json").write_text(json.dumps({"name": "x", **extra}))
                rc, _ = self.run_install(d)
                self.assertEqual(rc, 0)
                self.assertEqual([c.split("|")[-1] for c in self.assert_plain(d, "npm ci")], ["ci"])

    def test_postinstall_and_registry_deps_still_cached(self):
        d = self.target("ok")
        (d / "package.json").write_text(json.dumps({"name": "x", "scripts": {"postinstall": "p", "prepare": "q"},
                                                    "dependencies": {"a": "^1", "b": "github:o/r"}}))
        self.run_install(d)
        self.assertTrue((self.key() / "node_modules").is_dir())

    def test_postinstall_runs_in_target(self):
        d = self.target("a")
        self.run_install(d)
        tail = self.calls()[-2:]
        self.assertEqual([c.split("|")[0] for c in tail], [str(d), str(d)])
        self.assertEqual([c.split("|")[-1] for c in tail], ["run postinstall --if-present", "run prepare --if-present"])
        os.environ["FAKE_RUN_FAIL"] = "postinstall"
        rc, _ = self.run_install(self.target("b"))
        self.assertEqual(rc, 4)

    def test_result_is_real_directory(self):
        d = self.target("a")
        self.run_install(d)
        self.assertTrue((d / "node_modules").is_dir())
        self.assertFalse((d / "node_modules").is_symlink())

    def test_no_dependencies_still_clones(self):
        """Live run: `npm ci` on a lockfile with no dependencies writes no node_modules; the fill still makes a key."""
        os.environ["FAKE_NPM_EMPTY"] = "1"
        a, b = self.target("a"), self.target("b")
        self.assertEqual(self.run_install(a)[0], 0)
        rc, out = self.run_install(b)
        self.assertEqual(rc, 0)
        self.assertNotIn("install: fallback", out)
        self.assertEqual(len([c for c in self.calls() if c.endswith("|ci --ignore-scripts")]), 1)
        self.assertTrue((b / "node_modules").is_dir())
        self.assertEqual([r.split("\t")[3] for r in (self.cache / "install.log").read_text().splitlines()],
                         ["fill", "clone"])

    def test_failed_install_leaves_no_cache_and_returns_code(self):
        for step in ("ci", "rebuild"):
            with self.subTest(step=step):
                os.environ["FAKE_NPM_FAIL"] = step
                d = self.target(f"a-{step}")
                rc, out = self.run_install(d)
                last = (self.cache / "install.log").read_text().splitlines()[-1].split("\t")
                self.assertNotIn("install: fallback", out)
                if step == "ci":
                    self.assertFalse(self.key().exists())
                    self.assertEqual([p.name for p in (self.cache / "billmeez").iterdir()], [".lock"])
                    self.assertEqual(rc, 3)
                    self.assertFalse((d / "node_modules").exists())
                    self.assertEqual(last[3:], ["fill", "3"])
                else:  # a failed rebuild (optional native build) is redone by the plain Install in the fill folder
                    self.assertEqual(rc, 0)
                    self.assertIn("install: npm rebuild exited 3; running the plain Install", out)
                    self.assertTrue((self.key() / "node_modules" / "dep" / "index.js").is_file())
                    fill = [c.split("|") for c in self.calls() if c.split("|")[-1] == "ci"]
                    self.assertEqual([Path(c[0]).parent for c in fill], [self.cache / "billmeez"])
                    self.assertTrue((d / "node_modules" / "dep" / "index.js").is_file())
                    self.assertEqual(last[3:], ["fill", "0"])

    def test_second_target_clones_the_key_kept_after_a_failed_rebuild(self):
        os.environ["FAKE_NPM_FAIL"] = "rebuild"
        self.run_install(self.target("a"))
        before = len(self.calls())
        d = self.target("b")
        rc, _ = self.run_install(d)
        self.assertEqual(rc, 0)
        self.assertEqual([c.split("|")[-1] for c in self.calls()[before:]],
                         ["run postinstall --if-present", "run prepare --if-present"])
        self.assertTrue((d / "node_modules" / "dep" / "index.js").is_file())

    def test_failed_rebuild_with_npm_install_keeps_a_built_tree(self):
        self.project("npm install")
        os.environ["FAKE_NPM_FAIL"] = "rebuild"
        d = self.target("a")
        rc, out = self.run_install(d)
        self.assertEqual(rc, 0)
        self.assertNotIn("install: fallback", out)
        for tree in (self.key(), d):
            self.assertEqual((tree / "node_modules" / "dep" / "index.js").read_text(), "built\n")

    def test_failed_rebuild_and_failed_plain_install_fall_back_with_no_cache(self):
        os.environ["FAKE_NPM_FAIL"] = "rebuild"
        os.environ["FAKE_PLAIN_FILL_FAIL"] = "1"
        d = self.target("a")
        rc, out = self.run_install(d)
        self.assertEqual(rc, 0)
        self.assertFalse(self.key().exists())
        self.assertIn("install: fallback, npm rebuild exited 3", out)
        c = self.calls()[-1].split("|")
        self.assertEqual((c[0], c[-1]), (str(d), "ci"))

    def test_leftover_temp_dir_ignored(self):
        proj = self.cache / "billmeez"
        stale = proj / f".fill-{self.key().name}"
        (stale / "node_modules").mkdir(parents=True)
        bare = self.key()  # a key dir with no node_modules (never renamed into place whole) is not a hit either
        bare.mkdir(parents=True)
        d = self.target("a")
        rc, _ = self.run_install(d)
        self.assertEqual(rc, 0)
        self.assertEqual(len([c for c in self.calls() if c.endswith("|ci --ignore-scripts")]), 1)
        self.assertTrue((self.key() / "node_modules" / "dep").is_dir())

    def test_cp_failure_falls_back_to_install_in_place(self):
        d = self.target("a")
        (d / "node_modules").mkdir()
        os.environ["FAKE_CP_FAIL"] = "1"
        rc, out = self.run_install(d)
        self.assertEqual(rc, 0)
        self.assertTrue(out.splitlines()[-1].startswith("install: fallback, "), out)
        self.assertFalse((d / "node_modules" / "partial").exists())
        last = self.calls()[-1].split("|")
        self.assertEqual((last[0], last[-1]), (str(d), "ci"))  # the Install as written, in the target
        self.assertEqual((self.cache / "install.log").read_text().splitlines()[-1].split("\t")[3:], ["fallback", "0"])
        os.environ["FAKE_NPM_FAIL"] = "ci"
        rc, out = self.run_install(self.target("b"))
        self.assertEqual(rc, 3)  # the in-place Install's code
        with mock.patch.object(board, "prune_node_cache", side_effect=OSError("disk full")):
            os.environ.pop("FAKE_NPM_FAIL")
            os.environ.pop("FAKE_CP_FAIL")
            rc, out = self.run_install(self.target("c", lock='{"other": 1}'))
        self.assertEqual(rc, 0)
        self.assertIn("install: fallback, ", out)
        self.assertIn("disk full", out)

    def test_existing_node_modules_replaced(self):
        d = self.target("a")
        (d / "node_modules" / "stale").mkdir(parents=True)
        (d / "node_modules" / "stale" / "x.js").write_text("old")
        main_nm = self.repo / "node_modules" / "frommain"
        main_nm.mkdir(parents=True)
        rc, _ = self.run_install(d)
        self.assertEqual(rc, 0)
        self.assertFalse((d / "node_modules" / "stale").exists())
        self.assertFalse((d / "node_modules" / "frommain").exists())
        self.assertTrue((d / "node_modules" / "dep" / "index.js").is_file())
        self.assertEqual(self.cp_log.read_text().split()[2], str(self.key() / "node_modules"))

    def test_prune_keeps_two_newest(self):
        locks = ['{"v": 1}', '{"v": 2}', '{"v": 3}']
        now = time.time()
        for i, lock in enumerate(locks[:2]):
            self.run_install(self.target(f"t{i}", lock=lock))
            os.utime(self.key(lock), (now - 1000 + i * 100, now - 1000 + i * 100))
        self.run_install(self.target("hit", lock=locks[0]))  # a hit refreshes v1's mtime past v2's
        self.assertGreater(self.key(locks[0]).stat().st_mtime, now - 100)
        self.run_install(self.target("t2", lock=locks[2]))
        keys = sorted(p.name for p in (self.cache / "billmeez").iterdir() if not p.name.startswith("."))
        self.assertEqual(keys, sorted([self.key(locks[0]).name, self.key(locks[2]).name]))
        self.assertTrue((self.cache / "billmeez" / ".lock").exists())

    def test_non_npm_install_runs_unchanged(self):
        for install, want in (("pnpm install --frozen-lockfile", "pnpm install --frozen-lockfile"),
                              ("uv sync", "uv sync"),
                              ("./install.sh (symlinks skills/ and agents/ into ~/.claude)", "./install.sh")):
            with self.subTest(install=install):
                self.project(f"`{install}`" if install == "uv sync" else install)
                d = self.target(install.split()[0].strip("./"))
                with mock.patch.object(board.subprocess, "run",
                                       return_value=mock.Mock(returncode=5)) as run:
                    rc, _ = self.run_install(d)
                self.assertEqual(rc, 5)
                self.assertEqual(run.call_count, 1)
                self.assertEqual(run.call_args.args[0], want)
                self.assertEqual(run.call_args.kwargs["cwd"], d)
                self.assertFalse((self.cache / "billmeez").exists())

    def test_none_install_runs_nothing(self):
        for install in ("none", "", "`none`"):
            with self.subTest(install=install):
                self.project(install)
                with mock.patch.object(board.subprocess, "run") as run:
                    rc, _ = self.run_install(self.base)
                self.assertEqual(rc, 0)
                run.assert_not_called()

    def test_no_lockfile_runs_plain(self):
        d = self.target("a", lock=None)
        rc, _ = self.run_install(d)
        self.assertEqual(rc, 0)
        self.assertEqual([c.split("|")[0] + "|" + c.split("|")[-1] for c in self.calls()], [f"{d}|ci"])
        self.assertFalse((self.cache / "billmeez").exists())
        self.assertFalse(self.cp_log.exists())

    def test_home_override_keeps_cache_root(self):
        os.environ.pop("SCRUM_NODE_CACHE")
        fake_home = self.base / "realhome"
        with mock.patch.object(board.pwd, "getpwuid", return_value=mock.Mock(pw_dir=str(fake_home))):
            self.assertEqual(board.node_cache_root(), fake_home / ".cache" / "trevskills-scrum" / "node_modules")
            iso = self.base / "T"
            d = self.target("a")
            rc, _ = self.run_install(d, home=str(iso))
        self.assertEqual(rc, 0)
        self.assertTrue((fake_home / ".cache" / "trevskills-scrum" / "node_modules" / "billmeez").is_dir())
        self.assertFalse((iso / ".cache").exists())
        for c in self.calls():
            self.assertEqual(c.split("|")[1:4], [str(iso), str(iso / ".claude"), str(iso / ".codex")], c)
        self.assertNotEqual(os.environ["HOME"], str(iso))
        os.environ["SCRUM_NODE_CACHE"] = str(self.cache)
        self.assertEqual(board.node_cache_root(), self.cache)

    def report(self, project):
        out = io.StringIO()
        with redirect_stdout(out):
            return board.main(["install-report", project])

    def test_install_report_codes(self):
        self.assertEqual(self.report("billmeez"), 75)
        d = self.target("a")
        self.run_install(d)
        self.assertEqual(self.report("billmeez"), 0)
        self.assertEqual(self.report("onewitharts"), 75)
        import shutil
        shutil.rmtree(d)  # the worktree was removed since: still a pass
        self.assertEqual(self.report("billmeez"), 0)
        d2 = self.target("b")
        self.run_install(d2)
        shutil.rmtree(d2 / "node_modules")
        (d2 / "node_modules").symlink_to(self.base)  # a symlink is not a real directory
        self.assertEqual(self.report("billmeez"), 1)
        os.environ["FAKE_CP_FAIL"] = "1"
        self.run_install(self.target("c"))  # newest row is a fallback
        self.assertEqual(self.report("billmeez"), 1)
        os.environ.pop("FAKE_CP_FAIL")
        os.environ["FAKE_RUN_FAIL"] = "prepare"
        self.run_install(self.target("e"))  # clone with rc 4
        self.assertEqual(self.report("billmeez"), 1)


if __name__ == "__main__":
    unittest.main()
