#!/usr/bin/env node
// Renders One With Arts' own Print Label (generateShippingLabel: logo, QR, BOX n/N) for box_labels.py, one 4x6 page
// per box. The order is read from prod, read only, or from --rows (a fixture order). The label code is bundled with
// esbuild and runs in headless Chromium on a page served as www.onewitharts.com from the checkout's public/ folder,
// so the QR is the real order link; the page reaches nothing else.
//
// node box-label-render.mjs --owa-dir DIR --order N --boxes N --out PDF [--rows JSON]
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const ORIGIN = "https://www.onewitharts.com";
const BLANK = { select: { vendor: true, vendorCode: true, styleName: true } };
const SELECT = {
  id: true, nickname: true, dueDate: true,
  user: { select: { firstName: true, lastName: true, companyName: true, email: true } },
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

// A design is stored as a link or a bare store key under NEXT_PUBLIC_FILES_BASE_URL (the app's fileUrl). One that
// cannot be fetched becomes an empty data URL, so the label code fails instead of dropping the logo.
async function asData(imageUrl, base) {
  if (!imageUrl || imageUrl.startsWith("data:")) return imageUrl;
  const r = await fetch(new URL(/^(image|raw)\//.test(imageUrl) && base ? `${base.replace(/\/+$/, "")}/${imageUrl.split("/").map(encodeURIComponent).join("/")}` : imageUrl, ORIGIN), { signal: AbortSignal.timeout(8000) }).catch(() => null);
  if (!r?.ok) return "data:,";
  return `data:${r.headers.get("content-type") ?? "image/png"};base64,${Buffer.from(await r.arrayBuffer()).toString("base64")}`;
}

async function main(args) {
  const owa = path.resolve(args["owa-dir"]);
  const req = createRequire(path.join(owa, "package.json"));
  const id = Number(args.order);
  const boxes = Number(args.boxes);
  const envFile = path.join(owa, ".env.prod");
  const env = fs.existsSync(envFile) ? req("dotenv").parse(fs.readFileSync(envFile)) : {};
  const order = args.rows ? JSON.parse(args.rows) : await readOrder(req, env.DATABASE_URL, id);
  if (!order) return { ok: false, error: `There is no order ${id}.` };
  for (const li of order.orderLineItems ?? []) {
    const off = new Set(li.disabledPrintLocations ?? []);
    for (const e of li.embellishmentBridge?.embellishments ?? []) {
      e.imageUrl = off.has(e.location) ? null : await asData(e.imageUrl, env.NEXT_PUBLIC_FILES_BASE_URL);
    }
  }

  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "box-label-"));
  let browser;
  try {
    const entry = path.join(tmp, "entry.ts");
    const bundle = path.join(tmp, "label.js");
    fs.writeFileSync(entry, `import { jsPDF } from ${JSON.stringify(path.join(owa, "node_modules/jspdf"))}
import { generateShippingLabel } from ${JSON.stringify(path.join(owa, "src/utils/generateShippingLabel"))}
;(window as any).owaLabel = { jsPDF, generateShippingLabel }\n`);
    execFileSync("npx", ["-y", "esbuild@0.28.2", entry, "--bundle", "--format=iife", "--platform=browser",
      `--tsconfig=${owa}/tsconfig.json`, "--external:html2canvas", "--external:dompurify", "--external:canvg",
      '--define:process.env.NODE_ENV="production"', "--log-level=error", `--outfile=${bundle}`], { cwd: owa, stdio: "pipe" });
    browser = await req("@playwright/test").chromium.launch();
    const page = await (await browser.newContext({ timezoneId: "America/Los_Angeles" })).newPage();
    await page.route("**/*", (route) => {
      const url = new URL(route.request().url());
      if (url.origin !== ORIGIN) return route.abort();
      if (url.pathname === "/__labels") return route.fulfill({ contentType: "text/html", body: "<!DOCTYPE html><body></body>" });
      const file = path.join(owa, "public", decodeURIComponent(url.pathname));
      return url.pathname.startsWith("/api/") || !fs.existsSync(file)
        ? route.fulfill({ status: 404, body: "" })
        : route.fulfill({ path: file });
    });
    await page.goto(`${ORIGIN}/__labels`);
    await page.addScriptTag({ path: bundle });
    const files = [];
    for (let n = 1; n <= boxes; n++) {
      const b64 = await page.evaluate(async ({ order, box }) => {
        const { jsPDF, generateShippingLabel } = window.owaLabel;
        const save = jsPDF.API.save;
        let doc = null;
        jsPDF.API.save = function () { doc = this; }; // catch the finished label instead of downloading it
        try { await generateShippingLabel(order, false, box); } finally { jsPDF.API.save = save; }
        if (!doc) throw new Error("label not made");
        return doc.output("datauristring").split("base64,")[1];
      }, { order, box: { n, of: boxes } });
      files.push(path.join(tmp, `box-${String(n).padStart(2, "0")}.pdf`));
      fs.writeFileSync(files.at(-1), Buffer.from(b64, "base64"));
    }
    if (files.length === 1) fs.copyFileSync(files[0], args.out);
    else execFileSync("pdfunite", [...files, args.out]);
    return { ok: true, order: id, boxes };
  } finally {
    await browser?.close();
    fs.rmSync(tmp, { recursive: true, force: true });
  }
}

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
