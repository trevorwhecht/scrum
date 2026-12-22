#!/usr/bin/env node
// Renders One With Arts' own ink label PDF for print_ink_label (ink_label.py), with no dev server.
//
// The ink and tub come from prod, read only, or from --rows (fixture rows for tests). The gates are the app's:
// a label needs recipe rows, no library link, a tub and an order name.
//
// node ink-label-render.mjs --owa-dir DIR (--ink TEXT | --tub ID) [--order-name TEXT] [--out PDF]
//                           [--rows JSON] [--cache DIR] [--pick-only]
//
// Stdout is one JSON line, exit 0: {"ok": true, "ink", "tub", "grams", "orderName", "pdf"},
// {"ok": false, "choices": [...], "more", "message"} or {"ok": false, "error"}. A crash exits 1 with its text on
// stderr. A database URL never reaches stdout or stderr.
import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";

const CHOICE_CAP = 10;
const DB_URL = /(?:prisma\+postgres|postgres(?:ql)?):\/\/\S+/g;

const redact = (text) => String(text).replace(DB_URL, "[redacted]");
const firstLine = (e) => redact(String((e && e.message) || e).split("\n")[0]);
const say = (obj) => process.stdout.write(JSON.stringify(obj) + "\n");

// Each flag's value is the next argument as it is, so ink text such as "--pick-only" stays ink text.
function parseArgs(argv) {
  const switches = new Set(["--pick-only"]);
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
  if (("ink" in args) === ("tub" in args)) throw new Error("give exactly one of --ink or --tub");
  return args;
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

// ---- main ---------------------------------------------------------------------------------------

function summary(picked, pdf) {
  return {
    ok: true,
    ink: { id: picked.ink.id, name: displayName(picked.ink) },
    tub: { id: picked.tub.id, sizeGrams: picked.tub.sizeGrams },
    grams: picked.tub.sizeGrams,
    orderName: picked.orderName,
    pdf,
  };
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const owa = path.resolve(args["owa-dir"]);
  const req = createRequire(path.join(owa, "package.json"));
  const picked = await lookup(owa, req, args);
  if (!picked.ok) return say(picked);
  if (args["pick-only"]) return say(summary(picked, null));
  throw new Error("the label render is not built yet");
}

try {
  await main();
  process.exit(0);
} catch (e) {
  process.stderr.write(`ink-label-render: ${firstLine(e)}\n`);
  process.exit(1);
}
