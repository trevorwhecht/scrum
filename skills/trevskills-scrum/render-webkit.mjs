#!/usr/bin/env node
// Review render, WebKit phone shot (lanes/review.md Shared render): after render.py, shoots each path in WebKit as an
// iPhone 15 Pro Max (DPR 2) to <out>/<slug>-430-webkit.png and merges a `webkit` key into <out>/manifest.json.
// playwright loads from --project-dir, else the first projects.json folder that has it. A missing Playwright or WebKit writes `webkit: {skipped}`; always exits 0 on that or a page failure.
import { createRequire } from "node:module";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const SETTLE_CAP = 10000;
const GOTO_TIMEOUT = 30000;
const INSTALL = "npx playwright install webkit";
const USAGE = "usage: node render-webkit.mjs --url <url> --out <dir> --project-dir <dir> [--cookies <storageState file>] <path>...";

function parseArgs(argv) {
  const opts = { paths: [] };
  const flags = { "--url": "url", "--out": "out", "--project-dir": "projectDir", "--cookies": "cookies" };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a in flags) {
      if (i + 1 >= argv.length) return null;
      opts[flags[a]] = argv[++i];
    } else if (a.startsWith("--")) {
      return null;
    } else {
      opts.paths.push(a);
    }
  }
  return opts.url && opts.out && opts.projectDir && opts.paths.length ? opts : null;
}

// render.py's slug(): `root` for /, else the path with / turned into - and the leading - dropped.
const slug = (p) => (p === "/" ? "root" : p.replaceAll("/", "-").replace(/^-/, ""));

// projects.json's folders (SCRUM_REGISTRY moves it), for a project with no Playwright of its own.
function registeredDirs() {
  const file = process.env.SCRUM_REGISTRY || path.join(os.homedir(), ".claude", "trevskills-scrum", "projects.json");
  try {
    const list = JSON.parse(fs.readFileSync(file, "utf8"));
    return Array.isArray(list) ? list.filter((d) => typeof d === "string") : [];
  } catch { return []; }
}

function loadDeps(projectDir) {
  for (const dir of [projectDir, ...registeredDirs()]) {
    const req = createRequire(path.join(dir, "package.json"));
    const tryLoad = (name) => { try { return req(name); } catch { return null; } };
    const pw = tryLoad("playwright") || tryLoad("@playwright/test");
    if (pw) return { webkit: pw.webkit, devices: pw.devices };
  }
  return { missing: "playwright" };
}

// Read-modify-write on the finished manifest.json: only the `webkit` key changes.
function mergeManifest(out, webkit) {
  fs.mkdirSync(out, { recursive: true });
  const file = path.join(out, "manifest.json");
  let manifest = {};
  try {
    const parsed = JSON.parse(fs.readFileSync(file, "utf8"));
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) manifest = parsed;
  } catch { /* no manifest yet */ }
  manifest.webkit = webkit;
  fs.writeFileSync(file, JSON.stringify(manifest, null, 2) + "\n");
}

const skipped = (out, why) => mergeManifest(out, { skipped: `${why}; run \`${INSTALL}\`` });
const firstLine = (e) => String((e && e.message) || e).split("\n")[0];

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  if (!opts) { console.error(USAGE); process.exit(2); }
  const out = path.resolve(opts.out);
  const deps = loadDeps(path.resolve(opts.projectDir));
  if (deps.missing) return skipped(out, `${deps.missing} not installed in ${opts.projectDir}`);
  const device = deps.devices && deps.devices["iPhone 15 Pro Max"];
  if (!deps.webkit || !device) return skipped(out, "this Playwright has no webkit or iPhone 15 Pro Max device");
  let browser;
  try {
    browser = await deps.webkit.launch();
  } catch (e) {
    return skipped(out, `webkit will not launch: ${firstLine(e)}`);
  }
  const pages = [];
  try {
    const ctxOpts = { ...device, deviceScaleFactor: 2 };
    if (opts.cookies) ctxOpts.storageState = opts.cookies;
    const ctx = await browser.newContext(ctxOpts);
    fs.mkdirSync(out, { recursive: true });
    for (const p of opts.paths) {
      const shot = `${slug(p)}-430-webkit.png`;
      const page = await ctx.newPage();
      try {
        const resp = await page.goto(new URL(p, opts.url).href, { waitUntil: "load", timeout: GOTO_TIMEOUT });
        await page.waitForLoadState("networkidle", { timeout: SETTLE_CAP }).catch(() => {});
        if (resp && !resp.ok()) {
          pages.push({ path: p, shot: null, status: `error: HTTP ${resp.status()}` });
        } else {
          await page.screenshot({ path: path.join(out, shot), fullPage: true });
          pages.push({ path: p, shot, status: "ok" });
        }
      } catch (e) {
        pages.push({ path: p, shot: null, status: `error: ${firstLine(e)}` });
      } finally {
        await page.close().catch(() => {});
      }
    }
  } catch (e) {
    for (const p of opts.paths) {
      if (!pages.some((x) => x.path === p)) pages.push({ path: p, shot: null, status: `error: ${firstLine(e)}` });
    }
  } finally {
    await browser.close().catch(() => {});
  }
  mergeManifest(out, { pages });
}

try {
  await main();
} catch (e) {
  console.error(e && e.stack ? e.stack : String(e));
}
