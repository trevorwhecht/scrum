#!/usr/bin/env node
// Renders One With Arts' own Print Label (generateShippingLabel: logo, QR, BOX n/N) for box_labels.py, one 4x6
// label per box. An order with more rows than fit runs onto extra pages with no logo or BOX n/N, as the app's own label
// does; `pages` in the answer counts every page. The order is read from prod, read only, or from --rows (a fixture order). The label code is bundled with
// esbuild and runs in headless Chromium on a page served as www.onewitharts.com from the checkout's public/ folder,
// so the QR is the real order link; the page reaches nothing else but the design it draws. A guest's order is refused:
// its QR needs a token only the app's server signs.
//
// node box-label-render.mjs --owa-dir DIR --order N --boxes N --out PDF [--rows JSON]
import { execFile, execFileSync } from "node:child_process";
import { createRequire } from "node:module";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { promisify } from "node:util";

const ORIGIN = "https://www.onewitharts.com";
const ESBUILD = "0.28.2";
const PAGES_AT_ONCE = 4; // labels are drawn in this many browser contexts, each its own process
const BLANK = { select: { vendor: true, vendorCode: true, styleName: true } };
export const SELECT = {
  id: true, nickname: true, dueDate: true,
  user: { select: { firstName: true, lastName: true, companyName: true, email: true, isGuest: true } },
  company: { select: { name: true } },
  orderLineItems: {
    select: {
      qty: true, disabledPrintLocations: true, blankMaster: BLANK,
      providedBlank: { select: { styleName: true, styleCode: true } },
      blankVariant: { select: { blankMaster: BLANK } },
      embellishmentBridge: { select: { embellishments: { select: { location: true, imageUrl: true } } } },
    },
  },
};

async function readOrder(req, url, id) {
  if (!url) throw new Error(".env.prod has no DATABASE_URL");
  const { PrismaClient } = req("@prisma/client");
  const prisma = new PrismaClient({ datasources: { db: { url } }, log: [] });
  try {
    return await prisma.$transaction(async (tx) => {
      await tx.$executeRaw`SET TRANSACTION READ ONLY`;
      return tx.order.findUnique({ where: { id }, select: SELECT });
    });
  } finally {
    await prisma.$disconnect().catch(() => {});
  }
}

// Why this order gets no label, or null.
export function refusal(order, id) {
  if (!order) return `There is no order ${id}.`;
  if (order.user?.isGuest) return `Order ${id} belongs to a guest, and only the app can make a guest's QR link. Print this one with Print Label in the app.`;
  return null;
}

// Points each design in `order` at a page path (one per distinct design) and returns get(path), which downloads it the
// first time the page asks: only the design the label draws is fetched, once for all boxes. A location turned off on a
// line loses its image. A design that cannot be fetched is a 404, so the label code fails instead of printing without
// the logo. A design is stored as a link or a bare store key under NEXT_PUBLIC_FILES_BASE_URL (the app's fileUrl). Data
// URLs and the TBD placeholder stay as they are: the label code reads them by value.
export function pageDesigns(order, base, fetchFn = fetch) {
  const paths = new Map();
  const answers = new Map();
  for (const li of order.orderLineItems ?? []) {
    const off = new Set(li.disabledPrintLocations ?? []);
    for (const e of li.embellishmentBridge?.embellishments ?? []) {
      const src = off.has(e.location) ? null : e.imageUrl;
      e.imageUrl = src;
      if (!src?.trim() || src.startsWith("data:") || src.includes("/tbd-placeholder.svg")) continue;
      if (!paths.has(src)) paths.set(src, `/__design/${paths.size}`);
      e.imageUrl = paths.get(src);
    }
  }
  const sources = new Map([...paths].map(([src, at]) => [at, src]));
  const load = async (src) => {
    try {
      const link = /^(image|raw)\//.test(src) && base ? `${base.replace(/\/+$/, "")}/${src.split("/").map(encodeURIComponent).join("/")}` : src;
      const r = await fetchFn(new URL(link, ORIGIN), { signal: AbortSignal.timeout(8000) });
      if (!r.ok) return { status: 404, body: "" };
      return { status: 200, contentType: r.headers.get("content-type") ?? "image/png", body: Buffer.from(await r.arrayBuffer()) };
    } catch {
      return { status: 404, body: "" };
    }
  };
  return (at) => {
    if (sources.has(at) && !answers.has(at)) answers.set(at, load(sources.get(at)));
    return answers.get(at);
  };
}

// The esbuild npx has already unpacked, run directly (npx alone adds about 4 s on a loaded Mac), else npx itself.
export function esbuildCommand(npxDir = path.join(os.homedir(), ".npm", "_npx")) {
  for (const dir of fs.existsSync(npxDir) ? fs.readdirSync(npxDir) : []) {
    const pkg = path.join(npxDir, dir, "node_modules", "esbuild");
    try {
      if (JSON.parse(fs.readFileSync(path.join(pkg, "package.json"), "utf8")).version === ESBUILD) return [path.join(pkg, "bin", "esbuild")];
    } catch {
      // not an esbuild folder, or a half-written one
    }
  }
  return ["npx", "-y", `esbuild@${ESBUILD}`];
}

// A page holding the bundled label code and the order, which reaches only the app's public/ files and its design.
export async function labelPage(browser, { owa, bundle, design, order }) {
  const page = await (await browser.newContext({ timezoneId: "America/Los_Angeles" })).newPage();
  await page.route("**/*", async (route) => {
    const url = new URL(route.request().url());
    if (url.origin !== ORIGIN) return route.abort();
    if (url.pathname === "/__labels") return route.fulfill({ contentType: "text/html", body: "<!DOCTYPE html><body></body>" });
    const found = await design(url.pathname);
    if (found) return route.fulfill(found);
    const file = path.join(owa, "public", decodeURIComponent(url.pathname));
    return url.pathname.startsWith("/api/") || !fs.existsSync(file)
      ? route.fulfill({ status: 404, body: "" })
      : route.fulfill({ path: file });
  });
  await page.goto(`${ORIGIN}/__labels`);
  await page.addScriptTag({ path: bundle });
  await page.evaluate((o) => { window.owaOrder = o; }, order);
  return page;
}

// Runs in the page: one box's label as base64, and how many pages its rows took.
export async function drawLabel(box) {
  const { jsPDF, generateShippingLabel } = window.owaLabel;
  const save = jsPDF.API.save;
  let doc = null;
  jsPDF.API.save = function () { doc = this; }; // catch the finished label instead of downloading it
  try { await generateShippingLabel(window.owaOrder, false, box); } finally { jsPDF.API.save = save; }
  if (!doc) throw new Error("label not made");
  return { b64: doc.output("datauristring").split("base64,")[1], pages: doc.getNumberOfPages() };
}

async function main(args) {
  const owa = path.resolve(args["owa-dir"]);
  const req = createRequire(path.join(owa, "package.json"));
  const id = Number(args.order);
  const boxes = Number(args.boxes);
  const envFile = path.join(owa, ".env.prod");
  const env = fs.existsSync(envFile) ? req("dotenv").parse(fs.readFileSync(envFile)) : {};
  const order = args.rows ? JSON.parse(args.rows) : await readOrder(req, env.DATABASE_URL, id);
  const error = refusal(order, id);
  if (error) return { ok: false, error };
  const design = pageDesigns(order, env.NEXT_PUBLIC_FILES_BASE_URL);

  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "box-label-"));
  const launching = req("@playwright/test").chromium.launch(); // starts while the bundle is built
  launching.catch(() => {}); // awaited below
  try {
    const entry = path.join(tmp, "entry.ts");
    const bundle = path.join(tmp, "label.js");
    fs.writeFileSync(entry, `import { jsPDF } from ${JSON.stringify(path.join(owa, "node_modules/jspdf"))}
import { generateShippingLabel } from ${JSON.stringify(path.join(owa, "src/utils/generateShippingLabel"))}
;(window as any).owaLabel = { jsPDF, generateShippingLabel }\n`);
    const [tool, ...toolArgs] = esbuildCommand();
    await promisify(execFile)(tool, [...toolArgs, entry, "--bundle", "--format=iife", "--platform=browser",
      `--tsconfig=${owa}/tsconfig.json`, "--external:html2canvas", "--external:dompurify", "--external:canvg",
      '--define:process.env.NODE_ENV="production"', "--define:process.env={}", "--log-level=error", `--outfile=${bundle}`], { cwd: owa });
    const browser = await launching;
    const files = Array.from({ length: boxes }, (_, i) => path.join(tmp, `box-${i + 1}.pdf`));
    let next = 1;
    let pages = 0;
    const drawBoxes = async () => {
      const page = await labelPage(browser, { owa, bundle, design, order });
      while (next <= boxes) {
        const n = next++;
        const made = await page.evaluate(drawLabel, { n, of: boxes });
        pages += made.pages;
        fs.writeFileSync(files[n - 1], Buffer.from(made.b64, "base64"));
      }
    };
    await Promise.all(Array.from({ length: Math.min(boxes, PAGES_AT_ONCE) }, drawBoxes));
    if (files.length === 1) fs.copyFileSync(files[0], args.out);
    else execFileSync("pdfunite", [...files, args.out]);
    return { ok: true, order: id, boxes, pages };
  } finally {
    await (await launching.catch(() => null))?.close();
    fs.rmSync(tmp, { recursive: true, force: true });
  }
}

// Run by box_labels.py (through the ~/.claude symlink, so compared by real path); the tests import it.
if (process.argv[1] && import.meta.url === pathToFileURL(fs.realpathSync(process.argv[1])).href) {
  try {
    const argv = process.argv.slice(2);
    const args = {};
    for (let i = 0; i < argv.length; i += 2) args[argv[i].slice(2)] = argv[i + 1];
    process.stdout.write(JSON.stringify(await main(args)) + "\n");
  } catch (e) {
    const first = String(e?.message ?? e).split("\n")[0].replace(/(?:prisma\+postgres|postgres(?:ql)?):\/\/\S+/g, "[redacted]");
    process.stderr.write(`box-label-render: ${first}\n`);
    process.exit(1);
  }
}
