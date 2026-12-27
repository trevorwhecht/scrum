#!/usr/bin/env node
// Reads the One With Arts prod database for owa_read.py, through the onewitharts checkout's own @prisma/client and
// .env.prod, or answers from --rows (fixture rows for tests).
//
// node owa-read.mjs --owa-dir DIR (--orders | --schema | --query | --setup [--dry-run]) [--rows JSON]
//
// --orders: every order in states 3 to 6 with what top customers needs. A plain read-only transaction, no role.
// --schema: the columns the claude_read role may select. --query: {"sql", "dotted", "called"} on stdin, the SQL already
//   checked by owa_read.check_sql and the names in it that may reach a function. When one does (REACHED), the SQL does
//   not run and the answer is {"functions": [names]}. Both run as claude_read; when that role cannot be set, neither runs
//   and the answer is {"notSetUp": "<why>"}.
// --setup: the one mode that writes: it makes the claude_read role and its column grants (--dry-run only lists them).
//
// Stdout is one JSON line, exit 0: {"orders"}, {"columns"}, {"rows"} (each row its JSON text, as Postgres writes it, so
// a bigint or decimal keeps every digit), or {"statements", "leftOut"}. A failure exits 1 with "owa-read: <the
// database's own message>" on stderr. A database URL never reaches stdout or stderr.
import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";

const ORDER_STATES = [3, 4, 5, 6]; // ORDER_STEP production to completed, onewitharts src/lib/orderStates.ts
const ROLE = "claude_read";
const ROW_LIMIT = 201; // one over what owa_read.py shows, so it can say more was left out
const NO_TABLES = new Set(["account", "session", "verificationtoken", "passwordreset", "_prisma_migrations"]);
const SECRET_COLUMN = /password|secret|token|session|totp|credential|salt|hash|key/i;
const DB_URL = /(?:prisma\+postgres|postgres(?:ql)?):\/\/\S+/g;
const PERMISSION_DENIED = "42501";

const ORDER_SELECT = {
  id: true, stateId: true, createdAt: true, finalPrice: true, totalPrice: true, salesTax: true, totalQty: true,
  user: {
    select: {
      id: true, firstName: true, lastName: true, companyName: true, smsOptOut: true, marketingEmailOptOut: true,
      difficultyScore: true, difficultyTrend: true,
      leads: { select: { difficultyScore: true, difficultyTrend: true, difficultyEdited: true, createdAt: true } },
    },
  },
  company: { select: { id: true, name: true } },
};

// Every column of the public tables `where` keeps, in table and column order.
const columnsSql = (where = "") => `SELECT c.relname::text AS "table", a.attname::text AS "column",
  format_type(a.atttypid, a.atttypmod) AS "type"
FROM pg_catalog.pg_class c
JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid
WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') AND a.attnum > 0 AND NOT a.attisdropped ${where}
ORDER BY c.relname, a.attnum`;
const GRANTED = columnsSql("AND has_column_privilege(c.oid, a.attnum, 'SELECT')");
const ROLE_READS = columnsSql(`AND has_column_privilege('${ROLE}', c.oid, a.attnum, 'SELECT')`);
// Names in a query that would call a function owa_read.py does not allow. $1: names after a dot, where Postgres calls any
// function that takes one argument, unless the name is a column the role may select. $2: names on the allowlist or before a
// parenthesis, where only a function outside pg_catalog is wrong. ::name cuts a long name as Postgres cuts it in the query.
const REACHED = `SELECT DISTINCT p.proname::text AS name
FROM pg_catalog.pg_proc p
JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
WHERE (p.proname = ANY ($1::text[]::name[]) AND p.pronargs > 0 AND p.pronargs - p.pronargdefaults <= 1
    AND p.proname::text NOT IN (SELECT g."column" FROM (${GRANTED}) AS g))
  OR (p.proname = ANY ($2::text[]::name[]) AND n.nspname <> 'pg_catalog')
ORDER BY 1`;

class NotSetUp extends Error {}

const redact = (text) => String(text).replace(DB_URL, "[redacted]");
// The database's own message, else the error's text without Prisma's "Invalid `...` invocation" lines.
const said = (e) =>
  redact(e?.meta?.message ?? String(e?.message ?? e).split("\n").filter((l) => l.trim() && !/^Invalid `/.test(l)).join(" "));
const quoted = (name) => `"${name.replace(/"/g, '""')}"`;

function parseArgs(argv) {
  const args = { modes: [] };
  for (let i = 0; i < argv.length; i++) {
    const flag = argv[i];
    if (["--orders", "--schema", "--query", "--setup"].includes(flag)) args.modes.push(flag.slice(2));
    else if (flag === "--dry-run") args.dryRun = true;
    else if (flag === "--owa-dir" || flag === "--rows") {
      if (i + 1 >= argv.length) throw new Error(`${flag} needs a value`);
      args[flag.slice(2)] = argv[++i];
    } else throw new Error(`unknown argument ${flag}`);
  }
  if (!args["owa-dir"]) throw new Error("--owa-dir is required");
  if (args.modes.length !== 1) throw new Error("give exactly one of --orders, --schema, --query or --setup");
  return { ...args, mode: args.modes[0] };
}

// The setup statements, the same on every run over the same tables, and the columns no statement grants.
function setupPlan(columns) {
  const tables = new Map();
  for (const { table, column } of columns) tables.set(table, [...(tables.get(table) ?? []), column]);
  const statements = [
    `DO $$ BEGIN CREATE ROLE ${ROLE} NOLOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END $$`,
    `ALTER ROLE ${ROLE} WITH NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD NULL`,
    ...["ALL TABLES IN SCHEMA", "ALL SEQUENCES IN SCHEMA", "ALL ROUTINES IN SCHEMA", "SCHEMA"].map(
      (what) => `REVOKE ALL ON ${what} public FROM ${ROLE}`,
    ),
    `GRANT USAGE ON SCHEMA public TO ${ROLE}`,
  ];
  const leftOut = [];
  for (const [table, names] of tables) {
    const wholeTable = NO_TABLES.has(table.toLowerCase());
    const hidden = names.filter((name) => wholeTable || SECRET_COLUMN.test(name));
    const open = names.filter((name) => !hidden.includes(name));
    if (hidden.length) leftOut.push({ table, columns: hidden, wholeTable });
    if (open.length) statements.push(`GRANT SELECT (${open.map(quoted).join(", ")}) ON public.${quoted(table)} TO ${ROLE}`);
  }
  return { statements, leftOut };
}

// Read only first, then the time limit, then the role: nothing after this line runs as the owner.
async function asRole(tx) {
  await tx.$executeRawUnsafe("SET TRANSACTION READ ONLY");
  await tx.$executeRawUnsafe("SET LOCAL statement_timeout = '10s'");
  try {
    await tx.$executeRawUnsafe(`SET LOCAL ROLE ${ROLE}`);
  } catch (e) {
    throw e?.meta?.code ? new NotSetUp(said(e)) : e; // refused by the database, not a lost connection
  }
}

async function setup(transaction, dryRun) {
  const plan = await transaction(async (tx) => {
    if (dryRun) await tx.$executeRawUnsafe("SET TRANSACTION READ ONLY");
    const made = setupPlan(await tx.$queryRawUnsafe(columnsSql()));
    if (dryRun) return made;
    for (const statement of made.statements) await tx.$executeRawUnsafe(statement);
    // A grant to PUBLIC or another role could still open a column left out: then nothing is saved.
    const hidden = new Set(made.leftOut.flatMap((t) => t.columns.map((c) => `${quoted(t.table)}.${quoted(c)}`)));
    const open = (await tx.$queryRawUnsafe(ROLE_READS)).map((r) => `${quoted(r.table)}.${quoted(r.column)}`);
    const leaked = open.filter((name) => hidden.has(name));
    if (leaked.length) throw new Error(`${ROLE} could still read ${leaked.join(", ")}, so nothing was saved`);
    return made;
  });
  if (dryRun) return plan;
  const read = (column) =>
    transaction(async (tx) => {
      await asRole(tx);
      await tx.$queryRawUnsafe(`SELECT ${quoted(column)} FROM public."User" LIMIT 1`);
    });
  await read("id");
  const refusal = await read("password").then(() => null, (e) => e);
  if (!refusal) throw new Error(`${ROLE} can read "User"."password"; do not use it until that grant is gone`);
  if (refusal.meta?.code !== PERMISSION_DENIED) throw refusal;
  return plan;
}

const MODES = {
  orders: (transaction) =>
    transaction(async (tx) => {
      await tx.$executeRawUnsafe("SET TRANSACTION READ ONLY");
      return { orders: await tx.order.findMany({ where: { stateId: { in: ORDER_STATES } }, select: ORDER_SELECT }) };
    }),
  schema: (transaction) =>
    transaction(async (tx) => {
      await asRole(tx);
      return { columns: await tx.$queryRawUnsafe(GRANTED) };
    }),
  query: (transaction) => {
    const { sql, dotted, called } = JSON.parse(fs.readFileSync(0, "utf8"));
    return transaction(async (tx) => {
      await asRole(tx);
      const reached = await tx.$queryRawUnsafe(REACHED, dotted, called);
      if (reached.length) return { functions: reached.map((row) => row.name) };
      const rows = await tx.$queryRawUnsafe(
        `SELECT row_to_json(q)::text AS r FROM (\n${sql}\n) AS q LIMIT ${ROW_LIMIT}`,
      );
      return { rows: rows.map((row) => row.r) };
    });
  },
  setup: (transaction, args) => setup(transaction, args.dryRun),
};

function fixture(rows, args) {
  if (args.mode === "orders") return { orders: rows.orders ?? [] };
  if (args.mode === "schema") return { columns: rows.columns ?? [] };
  if (args.mode === "query") return { rows: (rows.rows ?? []).slice(0, ROW_LIMIT).map((r) => JSON.stringify(r)) };
  if (!args.dryRun) throw new Error("--setup changes a real database, so with --rows it only takes --dry-run");
  return setupPlan(rows.columns ?? []);
}

// The URL comes from the app's .env.prod and is only ever handed to PrismaClient.
async function prod(owa, args) {
  const req = createRequire(path.join(owa, "package.json"));
  const envFile = path.join(owa, ".env.prod");
  if (!fs.existsSync(envFile)) throw new Error(`${envFile} is missing`);
  const url = req("dotenv").parse(fs.readFileSync(envFile)).DATABASE_URL;
  if (!url) throw new Error(`${envFile} has no DATABASE_URL`);
  const { PrismaClient } = req("@prisma/client");
  const prisma = new PrismaClient({ datasources: { db: { url } }, log: [] });
  const limits = { maxWait: 10000, timeout: args.mode === "setup" ? 90000 : 15000 };
  try {
    return await MODES[args.mode]((work) => prisma.$transaction(work, limits), args);
  } catch (e) {
    if (e instanceof NotSetUp) return { notSetUp: e.message };
    throw e;
  } finally {
    await prisma.$disconnect().catch(() => {});
  }
}

// Each exit waits for its write: an answer past a pipe's 64 KB would be cut by an exit right after it.
try {
  const args = parseArgs(process.argv.slice(2));
  const out = args.rows !== undefined ? fixture(JSON.parse(args.rows), args) : await prod(path.resolve(args["owa-dir"]), args);
  process.stdout.write(JSON.stringify(out) + "\n", () => process.exit(0));
} catch (e) {
  process.stderr.write(`owa-read: ${said(e)}\n`, () => process.exit(1));
}
