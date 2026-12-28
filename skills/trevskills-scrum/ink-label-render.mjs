#!/usr/bin/env node
// Renders One With Arts' own ink label PDF for print_ink_label (ink_label.py), with no dev server.
//
// It bundles the app's label sources (generateInkLabel.ts, inksViewHelpers.ts, inkAdditiveSettings.ts and what
// they import) with the app's own TypeScript, opens one blank page in headless Chromium on a routed origin that
// serves only that bundle, jsPDF and the 3 public files the label fetches, and calls the bundled inkLabelPdfBlob.
// Every other request is aborted. The ink and tub come from prod, read only, or from --rows (fixture rows for
// tests). The gates are the app's: a label needs recipe rows, no library link, a tub and an order name.
//
// node ink-label-render.mjs --owa-dir DIR (--ink TEXT | --tub ID) [--order-name TEXT] [--out PDF]
//                           [--rows JSON] [--cache DIR] [--pick-only]
// node ink-label-render.mjs --owa-dir DIR --cache DIR --bundle-only
//
// Stdout is one JSON line, exit 0: {"ok": true, "ink", "tub", "grams", "orderName", "pdf", "aborted"},
// {"ok": false, "choices": [...], "more", "message"} or {"ok": false, "error"}; --bundle-only prints
// {"bundle", "built", "files"}. A crash exits 1 with its text on stderr. A database URL never reaches stdout or
// stderr.
import { createRequire } from "node:module";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

// Bump when the bundle's wrapper changes shape, so a cached bundle in the old shape is not reused.
const BUNDLE_FORMAT = "1";
const ENTRIES = {
  label: "src/utils/generateInkLabel.ts",
  helpers: "src/app/admin/dashboard/views/inks/inksViewHelpers.ts",
  additives: "src/lib/inkAdditiveSettings.ts",
};
const RESOLVE_SUFFIXES = [".ts", ".tsx", ".js", "/index.ts", "/index.tsx"];
// The files labelPdf.ts fetches, from the app's public/ folder.
const PUBLIC_FILES = {
  "/ink-label-template.svg": "image/svg+xml",
  "/fonts/WishfulWaves.ttf": "font/ttf",
  "/fonts/SuperFunky.ttf": "font/ttf",
};
const ORIGIN = "https://ink-label.invalid";
const SELF = fileURLToPath(import.meta.url);
const CHOICE_CAP = 10;
const DB_URL = /(?:prisma\+postgres|postgres(?:ql)?):\/\/\S+/g;

const redact = (text) => String(text).replace(DB_URL, "[redacted]");
const firstLine = (e) => redact(String((e && e.message) || e).split("\n")[0]);
const say = (obj) => process.stdout.write(JSON.stringify(obj) + "\n");

// Each flag's value is the next argument as it is, so ink text such as "--pick-only" stays ink text.
function parseArgs(argv) {
  const switches = new Set(["--pick-only", "--bundle-only"]);
  const valued = new Set(["--owa-dir", "--ink", "--tub", "--order-name", "--out", "--rows", "--cache"]);
  const args = {};
  for (let i = 0; i < argv.length; i++) {
    const flag = argv[i];
    if (switches.has(flag)) args[flag.slice(2)] = true;
    else if (valued.has(flag)) {
      if (i + 1 >= argv.length) throw new Error(`${flag} needs a value`);
      args[flag.slice(2)] = argv[++i];
    } else throw new Error(`unknown argument ${flag}`);
  }
  if (!args["owa-dir"]) throw new Error("--owa-dir is required");
  if (args["bundle-only"]) {
    if (!args.cache) throw new Error("--bundle-only needs --cache");
  } else if (("ink" in args) === ("tub" in args)) throw new Error("give exactly one of --ink or --tub");
  return args;
}

// ---- bundle -------------------------------------------------------------------------------------

function resolveImport(owa, from, spec) {
  let base;
  if (spec.startsWith("@/")) base = path.posix.join("src", spec.slice(2));
  else if (spec.startsWith("./") || spec.startsWith("../")) base = path.posix.join(path.posix.dirname(from), spec);
  else return null;
  for (const candidate of [base, ...RESOLVE_SUFFIXES.map((s) => base + s)]) {
    const full = path.join(owa, candidate);
    if (fs.existsSync(full) && fs.statSync(full).isFile()) return candidate;
  }
  throw new Error(`label bundle: cannot find ${spec}, imported by ${from}`);
}

function transpile(ts, rel, source) {
  return ts.transpileModule(source, {
    fileName: rel,
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020, esModuleInterop: true, jsx: ts.JsxEmit.ReactJSX },
  }).outputText;
}

// Every file the entries reach, transpiled, with each import mapped to a file. jspdf is window.jspdf in the page;
// any other package fails the bundle by name.
function buildGraph(owa, ts) {
  const modules = new Map();
  const todo = Object.values(ENTRIES);
  while (todo.length) {
    const rel = todo.shift();
    if (modules.has(rel)) continue;
    const code = transpile(ts, rel, fs.readFileSync(path.join(owa, rel), "utf8"));
    const imports = {};
    for (const [, spec] of code.matchAll(/\brequire\("([^"]+)"\)/g)) {
      if (spec === "jspdf") continue;
      const target = resolveImport(owa, rel, spec);
      if (target === null) throw new Error(`label bundle: ${rel} imports the package ${spec}, which the bundle does not carry`);
      imports[spec] = target;
      todo.push(target);
    }
    modules.set(rel, { code, imports });
  }
  return modules;
}

function bundleText(modules) {
  const defs = [...modules].map(
    ([rel, m]) => `defs[${JSON.stringify(rel)}] = [${JSON.stringify(m.imports)}, function (require, module, exports) {\n${m.code}\n}];`,
  );
  const entries = Object.entries(ENTRIES).map(([key, rel]) => `${key}: load(${JSON.stringify(rel)})`).join(", ");
  return `(function () {
var defs = {};
${defs.join("\n")}
var cache = {};
function load(rel) {
  if (cache[rel]) return cache[rel].exports;
  var module = { exports: {} };
  cache[rel] = module;
  var imports = defs[rel][0];
  defs[rel][1](function (spec) {
    if (spec === "jspdf") return window.jspdf;
    if (!(spec in imports)) throw new Error("label bundle: " + rel + " needs " + spec);
    return load(imports[spec]);
  }, module, module.exports);
  return module.exports;
}
window.__inkLabel = { ${entries} };
})();
`;
}

// A hash of the bundle format, this file, the TypeScript version and each source file's path and bytes.
function bundleKey(owa, tsVersion, files) {
  const hash = crypto.createHash("sha256");
  hash.update(`${BUNDLE_FORMAT}\0${tsVersion}\0`);
  hash.update(fs.readFileSync(SELF));
  for (const rel of files) {
    const body = fs.readFileSync(path.join(owa, rel));
    hash.update(`\0${rel}\0${body.length}\0`);
    hash.update(body);
  }
  return hash.digest("hex").slice(0, 24);
}

// Write to a tmp file, then rename: two runs at once each write whole files, so neither needs a lock.
function writeWhole(file, text) {
  const tmp = `${file}.${process.pid}.${crypto.randomBytes(4).toString("hex")}.tmp`;
  fs.writeFileSync(tmp, text);
  fs.renameSync(tmp, file);
}

function lastGraph(cache) {
  try {
    const files = JSON.parse(fs.readFileSync(path.join(cache, "manifest.json"), "utf8")).files;
    return Array.isArray(files) && files.length ? files : null;
  } catch {
    return null;
  }
}

// The cached bundle for these sources, else a new one. The key covers every file of the last graph, so a change to
// any of them (an import included) builds again; a file outside the graph never does.
function ensureBundle(owa, req, cache) {
  fs.mkdirSync(cache, { recursive: true });
  const tsVersion = JSON.parse(fs.readFileSync(req.resolve("typescript/package.json"), "utf8")).version;
  const known = lastGraph(cache);
  if (known && known.every((rel) => fs.existsSync(path.join(owa, rel)))) {
    const file = path.join(cache, `bundle-${bundleKey(owa, tsVersion, known)}.js`);
    if (fs.existsSync(file)) return { bundle: file, built: false, files: known };
  }
  const modules = buildGraph(owa, req("typescript"));
  const files = [...modules.keys()].sort();
  const file = path.join(cache, `bundle-${bundleKey(owa, tsVersion, files)}.js`);
  writeWhole(file, bundleText(modules));
  writeWhole(path.join(cache, "manifest.json"), JSON.stringify({ files }));
  return { bundle: file, built: true, files };
}

// ---- lookup -------------------------------------------------------------------------------------

const squash = (text) => String(text ?? "").toLowerCase().replace(/\s+/g, "");
// The app's inkDisplayName (src/lib/stockInkMatching.ts): the name, else the Pantone code.
const displayName = (ink) => String(ink.name ?? "").trim() || String(ink.pantoneCode ?? "").trim() || `ink ${ink.id}`;

const capped = (list) => ({ choices: list.slice(0, CHOICE_CAP), more: Math.max(0, list.length - CHOICE_CAP) });

// Active inks whose name or Pantone code equals the text (ignoring case and whitespace), else those that contain
// it. Plain string compares, so % and _ are literal.
function nameMatches(inks, text) {
  const wanted = squash(text);
  if (!wanted) return [];
  const keys = (ink) => [squash(ink.name), squash(ink.pantoneCode)].filter(Boolean);
  const exact = inks.filter((ink) => keys(ink).includes(wanted));
  return exact.length ? exact : inks.filter((ink) => keys(ink).some((k) => k.includes(wanted)));
}

const inkChoice = (ink) => ({
  ink_id: ink.id,
  name: displayName(ink),
  tubs: (ink.containers ?? []).map((t) => ({ tub_id: t.id, grams: t.sizeGrams })),
});

// The ink and tub a call names, or the choices or refusal that answer it instead. `db` reads the rows.
async function pick(db, args) {
  let ink;
  let tub;
  if ("tub" in args) {
    const tubId = Number(args.tub);
    tub = Number.isSafeInteger(tubId) && tubId > 0 ? await db.tubById(tubId) : null;
    if (!tub) return { ok: false, error: `No tub ${args.tub}` };
    if (tub.inkColorId == null) return { ok: false, error: `Tub ${tub.id} is a formula tub with no saved ink, so the app has no label for it` };
    ink = await db.inkById(tub.inkColorId);
    if (!ink) return { ok: false, error: `Tub ${tub.id} names ink ${tub.inkColorId}, which is not saved` };
  } else {
    const text = String(args.ink).trim();
    const hits = nameMatches(await db.activeInks(), text);
    // Digits are an ink id too, active or not; a different ink matching by name makes it a choice.
    if (/^\d+$/.test(text)) {
      const byId = await db.inkById(Number(text));
      if (byId && !hits.some((h) => h.id === byId.id)) hits.unshift(byId);
    }
    if (hits.length === 0) return { ok: false, error: `No active ink matches '${text}'` };
    if (hits.length > 1) {
      const { choices, more } = capped(hits.map(inkChoice));
      return { ok: false, choices, more, message: `${hits.length} inks match '${text}'. Call again with one ink id or tub id.` };
    }
    ink = hits[0];
  }
  const name = displayName(ink);
  if (!(ink.ingredients ?? []).length) return { ok: false, error: `${name} has no recipe rows, so the app has no label for it` };
  // The app's isLibraryLinked (inksViewHelpers.ts): a library formula ink has no label button.
  if (ink.librarySeries && ink.libraryCode) return { ok: false, error: `${name} is linked to a library formula, so the app has no label for it` };
  if (!tub) {
    const tubs = ink.containers ?? [];
    if (tubs.length === 0) return { ok: false, error: `${name} has no tub, so its label has no batch size. Save its tub first.` };
    if (tubs.length > 1) {
      const { choices, more } = capped(
        tubs.map((t) => ({ ink_id: ink.id, name, tub_id: t.id, grams: t.sizeGrams, note: String(t.note ?? "").trim() })),
      );
      return { ok: false, choices, more, message: `${name} has ${tubs.length} tubs. Call again with one tub id.` };
    }
    tub = tubs[0];
  }
  const orderName = String(args["order-name"] ?? "").trim() || String(tub.note ?? "").trim();
  if (!orderName) return { ok: false, error: `Tub ${tub.id} has no note, so the label has no order name. Call again with order_name.` };
  return { ok: true, ink, tub, orderName };
}

function fixtureDb(rows) {
  const inks = rows.inks ?? [];
  const tubs = rows.tubs ?? [];
  const withTubs = (ink) => ({ ...ink, containers: tubs.filter((t) => t.inkColorId === ink.id) });
  return {
    inkById: async (id) => {
      const ink = inks.find((i) => i.id === id);
      return ink ? withTubs(ink) : null;
    },
    activeInks: async () => inks.filter((i) => i.isActive).map(withTubs),
    tubById: async (id) => tubs.find((t) => t.id === id) ?? null,
    additiveSettings: async () => (rows.settings ?? []).filter((s) => String(s.setting).startsWith("inkAdditives")),
  };
}

// Reads only: findUnique and findMany, inside a transaction set READ ONLY before anything else.
function prismaDb(tx) {
  const include = { ingredients: true, containers: true };
  return {
    inkById: (id) => tx.inkColor.findUnique({ where: { id }, include }),
    activeInks: () => tx.inkColor.findMany({ where: { isActive: true }, include }),
    tubById: (id) => tx.inkContainer.findUnique({ where: { id } }),
    additiveSettings: () => tx.universalSettings.findMany({ where: { setting: { startsWith: "inkAdditives" } } }),
  };
}

async function pickWithSettings(db, args) {
  const picked = await pick(db, args);
  if (picked.ok) picked.settings = await db.additiveSettings();
  return picked;
}

// The URL comes from the app's .env.prod and is only ever handed to PrismaClient.
async function lookupProd(owa, req, args) {
  const envFile = path.join(owa, ".env.prod");
  if (!fs.existsSync(envFile)) throw new Error(`${envFile} is missing`);
  const url = req("dotenv").parse(fs.readFileSync(envFile)).DATABASE_URL;
  if (!url) throw new Error(`${envFile} has no DATABASE_URL`);
  const { PrismaClient } = req("@prisma/client");
  const prisma = new PrismaClient({ datasources: { db: { url } }, log: [] });
  try {
    return await prisma.$transaction(
      async (tx) => {
        await tx.$executeRaw`SET TRANSACTION READ ONLY`;
        return pickWithSettings(prismaDb(tx), args);
      },
      { maxWait: 10000, timeout: 20000 },
    );
  } finally {
    await prisma.$disconnect().catch(() => {});
  }
}

function lookup(owa, req, args) {
  return args.rows ? pickWithSettings(fixtureDb(JSON.parse(args.rows)), args) : lookupProd(owa, req, args);
}

// ---- render -------------------------------------------------------------------------------------

// The only files the page can load; each public file must exist, or the render fails with its path.
function pageFiles(owa, req, bundleFile) {
  const files = {
    "/": { type: "text/html", body: '<!doctype html><script src="/jspdf.umd.min.js"></script><script src="/bundle.js"></script>' },
    "/jspdf.umd.min.js": { type: "text/javascript", path: req.resolve("jspdf/dist/jspdf.umd.min.js") },
    "/bundle.js": { type: "text/javascript", path: bundleFile },
  };
  for (const [urlPath, type] of Object.entries(PUBLIC_FILES)) {
    const full = path.join(owa, "public", urlPath);
    if (!fs.existsSync(full)) throw new Error(`label file missing: ${full}`);
    files[urlPath] = { type, path: full };
  }
  return files;
}

// The ink fields the app's label helpers read, as plain JSON for the page.
function pageInk(ink) {
  return {
    id: ink.id,
    name: ink.name ?? null,
    pantoneCode: ink.pantoneCode ?? null,
    inkType: ink.inkType,
    brand: ink.brand ?? null,
    group: ink.group ?? null,
    librarySeries: ink.librarySeries ?? null,
    libraryCode: ink.libraryCode ?? null,
    ingredients: (ink.ingredients ?? []).map((i) => ({ name: i.name, percent: i.percent, sortOrder: i.sortOrder })),
  };
}

// The label input, built the way InksViewStockLabel (InksView-Stock-Modal.tsx) builds it, through the bundled
// helpers, then the bundled inkLabelPdfBlob's bytes as base64. Runs in the page.
async function labelInPage({ ink, sizeGrams, orderName, settings }) {
  const app = window.__inkLabel;
  const byKey = Object.fromEntries(settings.map((r) => [r.setting, r.value]));
  const components = [...ink.ingredients].sort((a, b) => a.sortOrder - b.sortOrder).map((i) => ({ name: i.name, percentage: i.percent }));
  const input = {
    seriesLabel: app.helpers.inkLabelHeader(ink),
    pantoneCode: app.helpers.stockCardLabel(ink),
    components,
    batchGrams: sizeGrams,
    orderName,
    additives: app.additives.mixAdditives(app.additives.resolveInkAdditives(byKey)[ink.inkType] ?? [], app.additives.inkMixLine(ink), components),
  };
  const bytes = new Uint8Array(await (await app.label.inkLabelPdfBlob(input)).arrayBuffer());
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}

// The PDF bytes and how many requests were aborted. Any console error fails the render, so labelPdf.ts's
// helvetica fallback (it logs "Failed to load custom fonts" first) never reaches a printer.
async function render(browser, files, picked) {
  const pageErrors = [];
  let aborted = 0;
  const page = await browser.newPage();
  page.on("console", (msg) => {
    if (msg.type() === "error") pageErrors.push(msg.text());
  });
  page.on("pageerror", (e) => pageErrors.push(String((e && e.message) || e)));
  await page.route("**/*", (route) => {
    const url = new URL(route.request().url());
    const file = url.origin === ORIGIN ? files[url.pathname] : undefined;
    let body;
    try {
      body = file && (file.body ?? fs.readFileSync(file.path));
    } catch {
      body = undefined; // a file that cannot be read is aborted like any other request
    }
    if (body === undefined) {
      aborted += 1;
      return route.abort();
    }
    return route.fulfill({ status: 200, contentType: file.type, body });
  });
  await page.goto(`${ORIGIN}/`);
  const base64 = await page.evaluate(labelInPage, {
    ink: pageInk(picked.ink),
    sizeGrams: picked.tub.sizeGrams,
    orderName: picked.orderName,
    settings: picked.settings.map((s) => ({ setting: s.setting, value: s.value })),
  });
  if (pageErrors.length) throw new Error(`label page error: ${pageErrors.map((t) => t.split("\n")[0]).join(" | ")}`);
  return { pdf: Buffer.from(base64, "base64"), aborted };
}

// ---- main ---------------------------------------------------------------------------------------

function summary(picked, pdf, aborted) {
  return {
    ok: true,
    ink: { id: picked.ink.id, name: displayName(picked.ink) },
    tub: { id: picked.tub.id, sizeGrams: picked.tub.sizeGrams },
    grams: picked.tub.sizeGrams,
    orderName: picked.orderName,
    pdf,
    ...(aborted === undefined ? {} : { aborted }),
  };
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const owa = path.resolve(args["owa-dir"]);
  const req = createRequire(path.join(owa, "package.json"));
  const cache = args.cache ?? path.join(os.tmpdir(), "ink-label-cache");
  if (args["bundle-only"]) return say(ensureBundle(owa, req, cache));
  if (args["pick-only"]) {
    const picked = await lookup(owa, req, args);
    return say(picked.ok ? summary(picked, null) : picked);
  }
  // Chromium starts while the rows are read. A pick that answers without a label never waits for it: exiting
  // kills a browser playwright-core already started.
  const launching = Promise.resolve().then(() => req("playwright-core").chromium.launch({ headless: true }));
  launching.catch(() => {});
  let browser;
  try {
    const picked = await lookup(owa, req, args);
    if (!picked.ok) return say(picked);
    const files = pageFiles(owa, req, ensureBundle(owa, req, cache).bundle);
    browser = await launching;
    const { pdf, aborted } = await render(browser, files, picked);
    const out = path.resolve(args.out ?? path.join(fs.mkdtempSync(path.join(os.tmpdir(), "ink-label-")), "label.pdf"));
    fs.writeFileSync(out, pdf);
    say(summary(picked, out, aborted));
  } finally {
    if (browser) await browser.close().catch(() => {});
  }
}

try {
  await main();
  process.exit(0);
} catch (e) {
  process.stderr.write(`ink-label-render: ${firstLine(e)}\n`);
  process.exit(1);
}
