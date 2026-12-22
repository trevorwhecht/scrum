#!/usr/bin/env node
// Reads One With Arts orders for open_order (open_order.py): one order by id, or every open order (states 1 to 5 of
// the app's ORDER_STEP in src/lib/orderStates.ts: not archived 0, not completed 6). The rows come from prod, read
// only, through the onewitharts checkout's own @prisma/client, or from --rows (fixture rows for tests).
//
// node open-order-lookup.mjs --owa-dir DIR (--id N | --open) [--rows JSON]
//
// Stdout is one JSON line, exit 0: {"orders": [{"id", "stateId", "nickname", "firstName", "lastName", "company",
// "due"}]}, where due is the due date as the dashboard's order card shows it on Trevor's Macs ("Dec 30, 2026"), or
// null. A crash exits 1 with its first line on stderr. A database URL never reaches stdout or stderr.
import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";

const OPEN_STATES = [1, 2, 3, 4, 5];
// The card's formatDate (src/lib/format.ts) in the Macs' own zone, whatever zone this process runs in.
const DUE = new Intl.DateTimeFormat("en-US", {
  month: "short", day: "numeric", year: "numeric", timeZone: "America/Los_Angeles",
});
const SELECT = {
  id: true, stateId: true, nickname: true, dueDate: true,
  user: { select: { firstName: true, lastName: true } },
  company: { select: { name: true } },
};
const DB_URL = /(?:prisma\+postgres|postgres(?:ql)?):\/\/\S+/g;

const redact = (text) => String(text).replace(DB_URL, "[redacted]");
const firstLine = (e) => redact(String((e && e.message) || e).split("\n")[0]);

// Each flag's value is the next argument as it is.
function parseArgs(argv) {
  const valued = new Set(["--owa-dir", "--id", "--rows"]);
  const args = {};
  for (let i = 0; i < argv.length; i++) {
    const flag = argv[i];
    if (flag === "--open") args.open = true;
    else if (valued.has(flag)) {
      if (i + 1 >= argv.length) throw new Error(`${flag} needs a value`);
      args[flag.slice(2)] = argv[++i];
    } else throw new Error(`unknown argument ${flag}`);
  }
  if (!args["owa-dir"]) throw new Error("--owa-dir is required");
  if (("id" in args) === Boolean(args.open)) throw new Error("give exactly one of --id or --open");
  if ("id" in args && !/^\d+$/.test(args.id)) throw new Error("--id must be a whole number");
  return args;
}

function fixtureDb(rows) {
  const orders = rows.orders ?? [];
  return {
    byId: async (id) => orders.find((o) => o.id === id) ?? null,
    open: async () => orders.filter((o) => OPEN_STATES.includes(o.stateId)).sort((a, b) => a.id - b.id),
  };
}

// Reads only: findUnique and findMany, inside a transaction set READ ONLY before anything else.
function prismaDb(tx) {
  return {
    byId: (id) => tx.order.findUnique({ where: { id }, select: SELECT }),
    open: () => tx.order.findMany({ where: { stateId: { in: OPEN_STATES } }, select: SELECT, orderBy: { id: "asc" } }),
  };
}

const row = (o) => ({
  id: o.id,
  stateId: o.stateId,
  nickname: o.nickname ?? null,
  firstName: o.user?.firstName ?? null,
  lastName: o.user?.lastName ?? null,
  company: o.company?.name ?? null,
  due: o.dueDate ? DUE.format(new Date(o.dueDate)) : null,
});

async function read(db, args) {
  const found = "id" in args ? [await db.byId(Number(args.id))].filter(Boolean) : await db.open();
  return { orders: found.map(row) };
}

// The URL comes from the app's .env.prod and is only ever handed to PrismaClient.
async function readProd(owa, args) {
  const req = createRequire(path.join(owa, "package.json"));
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
        return read(prismaDb(tx), args);
      },
      { maxWait: 10000, timeout: 15000 },
    );
  } finally {
    await prisma.$disconnect().catch(() => {});
  }
}

try {
  const args = parseArgs(process.argv.slice(2));
  const out = args.rows
    ? await read(fixtureDb(JSON.parse(args.rows)), args)
    : await readProd(path.resolve(args["owa-dir"]), args);
  process.stdout.write(JSON.stringify(out) + "\n");
  process.exit(0);
} catch (e) {
  process.stderr.write(`open-order-lookup: ${firstLine(e)}\n`);
  process.exit(1);
}
