"""owa_read.py and owa-read.mjs: the top customers rules, the SQL gate, the read-only role and its setup. Rows come from
fixtures (SCRUM_OWA_READ_ROWS) or from owa-read.mjs against a recording fake @prisma/client in a temp onewitharts folder
(SCRUM_OWA_READ_LOOKUP); nothing reaches a real database."""
import contextlib, io, json, os, re, shlex, shutil, sys, tempfile, unittest, unittest.mock  # noqa: E401
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL))
import mcp_bridge  # noqa: E402
import owa_read  # noqa: E402

NODE = shutil.which("node", path=os.pathsep.join([os.environ.get("PATH", ""), *mcp_bridge.UV_EXTRA_DIRS]))
DB_URL = "postgresql://owa:hunter2@db.example.com:5432/owa?sslmode=require"

# A stand-in for onewitharts' @prisma/client: it logs every statement to <plan>.log and answers from the plan file, a
# list of {match, rows | error}: the first entry whose match is in the statement answers it. The function name lookup is
# answered from {functions, own}: which of the names it was handed (after a dot, before a parenthesis) are on those lists.
FAKE_PRISMA = r'''
const fs = require("fs");
const file = process.env.FAKE_DB;
const plan = JSON.parse(fs.readFileSync(file, "utf8"));
const log = (line) => fs.appendFileSync(file + ".log", JSON.stringify(line) + "\n");
const run = async (sql, ...names) => {
  if (sql.includes("pg_proc")) {
    log(["functions", ...names]);
    fs.writeFileSync(file + ".lookup", sql);
    const { functions = [], own = [] } = plan.find((p) => p.functions || p.own) || {};
    return [...names[0].filter((n) => functions.includes(n)), ...names[1].filter((n) => own.includes(n))].map((name) => ({ name }));
  }
  log(sql);
  const hit = plan.find((p) => sql.includes(p.match));
  if (hit && hit.crash) throw new Error(hit.crash);
  if (hit && hit.error) {
    const e = new Error("\nInvalid `prisma.$queryRawUnsafe()` invocation:\n\n\nRaw query failed.");
    throw Object.assign(e, { code: "P2010", meta: hit.error });
  }
  return (hit && hit.rows) || [];
};
const tx = { $executeRawUnsafe: run, $queryRawUnsafe: run, order: { findMany: (q) => run("order.findMany " + JSON.stringify(q.where)) } };
exports.PrismaClient = class {
  constructor(options) { log("url " + options.datasources.db.url); }
  async $transaction(work) {
    log("BEGIN");
    try { const out = await work(tx); log("COMMIT"); return out; } catch (e) { log("ROLLBACK"); throw e; }
  }
  async $disconnect() {}
};
'''


def user(uid, first, last, company=None, score=None, trend=None, leads=(), sms=False, email=False):
    return {"id": uid, "firstName": first, "lastName": last, "companyName": company, "smsOptOut": sms,
            "marketingEmailOptOut": email, "difficultyScore": score, "difficultyTrend": trend, "leads": list(leads)}


def lead(score, trend=None, edited=False, created="2026-01-01T00:00:00.000Z"):
    return {"difficultyScore": score, "difficultyTrend": trend, "difficultyEdited": edited, "createdAt": created}


def order(oid, who, total, state=6, final=None, tax=0, qty=10, created="2026-06-15T19:00:00.000Z", company=None):
    return {"id": oid, "stateId": state, "createdAt": created, "finalPrice": final, "totalPrice": total, "salesTax": tax,
            "totalQty": qty, "user": who, "company": company}


JANE = user("u1", "Jane", "Doe", "Compa Coffee")
BOB = user("u2", "Bob", "Ray")
ANN = user("u3", "Ann", "Lee")
ACME = {"id": "c1", "name": "Acme"}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.owa = Path(tmp.name)
        (self.owa / "node_modules" / "@prisma" / "client").mkdir(parents=True)
        (self.owa / "node_modules" / "@prisma" / "client" / "index.js").write_text(FAKE_PRISMA)
        (self.owa / "node_modules" / "dotenv").mkdir()
        (self.owa / "node_modules" / "dotenv" / "index.js").write_text(
            'exports.parse = (b) => Object.fromEntries(String(b).split("\\n").filter(Boolean).map((l) => '
            '[l.slice(0, l.indexOf("=")), l.slice(l.indexOf("=") + 1)]));')
        (self.owa / ".env.prod").write_text(f"DATABASE_URL={DB_URL}\n")
        env = {k: v for k, v in os.environ.items() if not k.startswith("SCRUM_OWA_")}
        patch = unittest.mock.patch.dict(os.environ, {**env, "SCRUM_OWA_DIR": str(self.owa)}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def rows(self, **rows):
        os.environ["SCRUM_OWA_READ_ROWS"] = json.dumps(rows)

    def fake_db(self, *plan):
        """owa-read.mjs itself against the fake client, answering from `plan`."""
        path = self.owa / "plan.json"
        path.write_text(json.dumps(plan))
        os.environ["FAKE_DB"] = str(path)
        os.environ["SCRUM_OWA_READ_LOOKUP"] = shlex.join([NODE, str(SKILL / "owa-read.mjs")])

    def statements(self):
        """Every statement the fake client got, the connection line left out."""
        log = self.owa / "plan.json.log"
        lines = [json.loads(ln) for ln in log.read_text().splitlines()] if log.exists() else []
        return [ln for ln in lines if isinstance(ln, list) or not ln.startswith("url ")]

    def refused(self, call, *args):
        with self.assertRaises(owa_read.OwaReadError) as caught:
            call(*args)
        return str(caught.exception)

    def main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = owa_read.main(list(argv))
        return code, out.getvalue(), err.getvalue()


class TopCustomersTest(Base):
    def top(self, orders, **args):
        """(head line, rows) of the answer."""
        self.rows(orders=orders)
        head, *rows = owa_read.top_customers(args).split("\n")
        return head, rows

    def names(self, orders, **args):
        return [re.split("[,:]", row.split(". ", 1)[1])[0] for row in self.top(orders, **args)[1]]

    def test_top_customers_counts_only_states_3_to_6(self):
        orders = [order(i, JANE, 10 ** i, state=i) for i in range(7)]
        head, rows = self.top(orders)
        self.assertEqual(rows, ["1. Jane Doe, Compa Coffee: 4 orders, $1,111,000.00, last order 2026-06-15, "
                                "difficulty unrated"])
        self.assertIn("states 3 to 6", head)
        self.assertEqual(self.top([order(1, JANE, 5, state=2)])[1], ["No customers match."])
        # finalPrice over totalPrice (0 included), less the sales tax, never below 0
        orders = [order(1, JANE, 500, final=107.75, tax=7.75), order(2, JANE, 50, tax=None), order(3, JANE, None),
                  order(4, JANE, 900, final=0, tax=8)]
        self.assertIn(": 4 orders, $150.00,", self.top(orders)[1][0])

    def test_top_customers_filters_sorts_and_keeps_ties(self):
        orders = [order(1, JANE, 300, qty=5), order(2, BOB, 100, qty=50), order(3, BOB, 100, qty=60),
                  order(4, ANN, 200, qty=24), order(5, None, 400, qty=70), order(6, None, 10, qty=70)]
        self.assertEqual(self.names(orders), ["Jane Doe", "Bob Ray", "Ann Lee"])
        self.assertEqual(self.names(orders, sort="orders", limit=1), ["Bob Ray"])
        self.assertEqual(self.names(orders, limit=1), ["Jane Doe"])
        self.assertEqual(self.names(orders, limit=2), ["Jane Doe", "Bob Ray", "Ann Lee"])  # $200 each
        self.assertEqual(self.names(orders, sort="orders", limit=2), ["Bob Ray", "Jane Doe", "Ann Lee"])  # 1 order each
        self.assertEqual(self.names(orders, min_order_total=200), ["Jane Doe", "Ann Lee"])  # Bob's $100 orders drop first
        self.assertEqual(self.names(orders, min_order_pieces=24), ["Bob Ray", "Ann Lee"])
        self.assertEqual(self.names([order(1, JANE, 107.75, tax=7.75)], min_order_total=100), ["Jane Doe"])
        head, _ = self.top(orders, min_order_total=200, min_order_pieces=24, max_difficulty=7, limit=5, sort="orders",
                           **{"from": "2026-01-01", "to": "2026-12-31"})
        self.assertEqual(head, "Top customers by orders, up to 5: orders in states 3 to 6, 2026-01-01 to 2026-12-31 "
                               "Pacific, at least $200.00 an order, at least 24 pieces an order, difficulty 7 or lower or "
                               "unrated. Totals leave out sales tax. 1 order left out for having no customer.")
        self.assertIn(" 2 orders left out for having no customer.", self.top(orders)[0])
        self.assertIn(" 0 orders left out", self.top([order(1, JANE, 5)])[0])

    def test_top_customers_date_range_in_pacific_across_dst(self):
        # 2026 Pacific clock changes: Mar 8 (a 23 hour day) and Nov 1 (a 25 hour day).
        orders = [order(1, JANE, 1, created="2026-03-08T07:59:59.000Z"),  # Mar 7 23:59:59 PST
                  order(2, JANE, 10, created="2026-03-08T08:00:00.000Z"),  # Mar 8 00:00 PST
                  order(3, JANE, 100, created="2026-03-09T06:59:59.000Z"),  # Mar 8 23:59:59 PDT
                  order(4, JANE, 1000, created="2026-03-09T07:00:00.000Z"),  # Mar 9 00:00 PDT
                  order(5, BOB, 1, created="2026-11-01T06:59:59.000Z"),  # Oct 31 23:59:59 PDT
                  order(6, BOB, 10, created="2026-11-01T07:00:00.000Z"),  # Nov 1 00:00 PDT
                  order(7, BOB, 100, created="2026-11-02T07:59:59.000Z"),  # Nov 1 23:59:59 PST
                  order(8, BOB, 1000, created="2026-11-02T08:00:00.000Z")]  # Nov 2 00:00 PST
        self.assertEqual(self.top(orders, **{"from": "2026-03-08", "to": "2026-03-08"})[1],
                         ["1. Jane Doe, Compa Coffee: 2 orders, $110.00, last order 2026-03-08, difficulty unrated"])
        self.assertEqual(self.top(orders, **{"from": "2026-11-01", "to": "2026-11-01"})[1],
                         ["1. Bob Ray: 2 orders, $110.00, last order 2026-11-01, difficulty unrated"])
        self.assertIn(": 3 orders, $1,110.00,", self.top(orders, **{"from": "2026-11-01"})[1][0])
        self.assertIn(": 1 order, $1.00,", self.top(orders, to="2026-03-07")[1][0])

    def test_top_customers_by_business(self):
        orders = [order(1, JANE, 100, company=ACME), order(2, BOB, 50, company=ACME), order(3, ANN, 120),
                  order(4, None, 5, company={"id": "c2", "name": "Zed"})]
        head, rows = self.top(orders, group_by="business")
        self.assertEqual(rows, ["1. Acme: 2 orders, $150.00, last order 2026-06-15, difficulty unrated",
                                "2. Zed: 1 order, $5.00, last order 2026-06-15, difficulty unrated"])
        self.assertTrue(head.startswith("Top businesses by total, up to 25:"), head)
        self.assertIn(" 1 order left out for having no business.", head)
        # a customer's row names the business of the newest counted order, else the account's own company name
        orders = [order(1, JANE, 1, company=ACME), order(2, JANE, 1, created="2026-07-01T19:00:00.000Z",
                                                        company={"id": "c2", "name": "Zed"})]
        self.assertIn("1. Jane Doe, Zed: 2 orders", self.top(orders)[1][0])

    def test_top_customers_refuses_bad_input(self):
        os.environ["SCRUM_OWA_READ_ROWS"] = "not json"  # a lookup that runs would fail with its own error
        cases = [({"group_by": "city"}, "group_by"), ({"sort": "profit"}, "sort"), ({"from": "2026-02-30"}, "from"),
                 ({"to": "12/01/2026"}, "to"), ({"from": "20260101"}, "from"),
                 ({"from": "2026-02-02", "to": "2026-02-01"}, "after"),
                 ({"min_order_total": -1}, "min_order_total"), ({"min_order_total": "lots"}, "min_order_total"),
                 ({"min_order_total": float("nan")}, "min_order_total"), ({"min_order_pieces": -1}, "min_order_pieces"),
                 ({"min_order_pieces": 1.5}, "min_order_pieces"), ({"limit": 0}, "limit"), ({"limit": 201}, "limit"),
                 ({"limit": True}, "limit"), ({"max_difficulty": 0}, "max_difficulty"),
                 ({"max_difficulty": 11}, "max_difficulty")]
        for args, word in cases:
            with self.subTest(args), unittest.mock.patch.object(owa_read.subprocess, "Popen",
                                                                side_effect=AssertionError("a lookup ran")):
                self.assertIn(word, self.refused(owa_read.top_customers, args))

    def test_top_customers_difficulty_from_user_else_lead(self):
        old, new = "2026-01-01T00:00:00.000Z", "2026-05-01T00:00:00.000Z"
        cases = [
            (user("u", "A", "B", score=7, trend="up", leads=[lead(2, "down", True)]), "difficulty 7 of 10, trend up"),
            (user("u", "A", "B", score=7, leads=[lead(2, "down", True)]), "difficulty 7 of 10"),  # never the lead's trend
            (user("u", "A", "B", trend="up", leads=[lead(3, "down")]), "difficulty 3 of 10, trend down, from the lead"),
            (user("u", "A", "B", leads=[lead(3, None, True)]), "difficulty 3 of 10, from the lead, edited by hand"),
            (user("u", "A", "B", leads=[lead(4, None, True, old), lead(9, "up", False, new)]),
             "difficulty 4 of 10, from the lead, edited by hand"),
            (user("u", "A", "B", leads=[lead(4, None, False, new), lead(9, "up", False, old)]),
             "difficulty 4 of 10, from the lead"),
            (user("u", "A", "B", leads=[lead(None, None, True, new), lead(5, None, False, old)]),
             "difficulty 5 of 10, from the lead"),
            (user("u", "A", "B", leads=[lead(None, "up")]), "difficulty unrated"),
        ]
        for who, said in cases:
            with self.subTest(said):
                self.assertEqual(self.top([order(1, who, 5)])[1],
                                 [f"1. A B: 1 order, $5.00, last order 2026-06-15, {said}"])
        hard, easy = user("u1", "A", "B", leads=[lead(9, "up")]), user("u2", "C", "D", score=2, trend="down")
        self.assertEqual(self.top([order(1, easy, 5, company=ACME), order(2, hard, 5, company=ACME),
                                   order(3, ANN, 5, company=ACME)], group_by="business")[1],
                         ["1. Acme: 3 orders, $15.00, last order 2026-06-15, difficulty 9 of 10, trend up, from the lead"])

    def test_top_customers_max_difficulty_keeps_unrated(self):
        orders = [order(1, user("u1", "Hard", "One", score=8), 50), order(2, user("u2", "Edge", "Two", score=7), 40),
                  order(3, ANN, 30), order(4, user("u4", "Lead", "Hard", leads=[lead(9)]), 20)]
        self.assertEqual(self.names(orders, max_difficulty=7), ["Edge Two", "Ann Lee"])
        self.assertEqual(self.names(orders, max_difficulty=7, limit=1), ["Edge Two"])
        self.assertEqual(self.names(orders), ["Hard One", "Edge Two", "Ann Lee", "Lead Hard"])

    def test_top_customers_marks_opt_outs(self):
        texts, mail = user("u1", "No", "Texts", sms=True), user("u2", "No", "Mail", email=True)
        both = user("u4", "No", "Both", sms=True, email=True)
        rows = self.top([order(1, texts, 5), order(2, mail, 4), order(3, both, 3), order(4, ANN, 2)])[1]
        self.assertEqual([r.partition("unrated")[2] for r in rows],
                         [", TEXTS BLOCKED", ", MARKETING EMAIL OFF", ", TEXTS BLOCKED, MARKETING EMAIL OFF", ""])
        rows = self.top([order(1, texts, 5, company=ACME), order(2, ANN, 4, company=ACME)], group_by="business")[1]
        self.assertTrue(rows[0].endswith(", TEXTS BLOCKED for No Texts"), rows)

    def test_top_customers_redacts_and_caps(self):
        many = [order(i, user(f"u{i}", "N" * 600, str(i)), 5) for i in range(200)]
        many[0]["user"]["companyName"] = DB_URL
        self.rows(orders=many)
        text = owa_read.top_customers({"limit": 200})
        self.assertLessEqual(len(text), 40000)
        self.assertIn("left out", text.splitlines()[-1])
        self.assertNotIn("N" * 501, text)
        self.assertNotIn("hunter2", text)
        # ties past the limit are kept, but never past 200 rows
        tied = [order(i, user(f"u{i}", "Tie", f"{i:03}"), 5) for i in range(201)]
        for sort in ("orders", "total"):
            with self.subTest(sort):
                rows = self.top(tied, sort=sort)[1]
                self.assertEqual((len(rows), rows[199].split(":")[0]), (201, "200. Tie 199"))
                self.assertIn("More rows were left out: only the first 200 are shown.", rows[200])
        rows = self.top(tied[:200])[1]
        self.assertEqual((len(rows), rows[-1].split(":")[0]), (200, "200. Tie 199"))


class CheckSqlTest(Base):
    def test_owa_query_accepts_plain_selects(self):
        for sql in ['SELECT id FROM "User"', 'select count(*) as n from "Order";', " \n SELECT 1 ; ",
                    'WITH big AS (SELECT "userId", sum("totalPrice") AS t FROM "Order" GROUP BY 1) SELECT * FROM big',
                    "SELECT 'drop table; -- /* $1 set_config(''x'') for update' AS x", 'SELECT "a""b(" AS "set" FROM t',
                    "SELECT id FROM t WHERE a IN (1, 2) AND (b OR NOT (c)) AND EXISTS (SELECT 1) AND d = ANY (e)",
                    "SELECT x::numeric(10, 2), cast(y AS varchar(20)), round(z::numeric, 2) FROM t",
                    "SELECT row_number() OVER (PARTITION BY a ORDER BY b), count(*) FILTER (WHERE c) FROM t",
                    "SELECT date_trunc('month', \"createdAt\" AT TIME ZONE 'UTC'), substring(a from 1 for 3) FROM t",
                    "SELECT id FROM t OFFSET 5 FETCH FIRST 10 ROWS ONLY", "SELECT '\\d+' AS re, \"updatedAt\" FROM t",
                    "SELECT 'café' AS a, pg_catalog.lower('X') AS b", "SELECT snapshot->>'a' - 1 FROM order_versions"]:
            with self.subTest(sql):
                self.assertEqual(owa_read.check_sql(sql), sql.strip().removesuffix(";").strip())

    def refuse_all(self, cases):
        for sql, word in cases:
            with self.subTest(sql), unittest.mock.patch.object(owa_read.subprocess, "Popen",
                                                               side_effect=AssertionError("a lookup ran")):
                os.environ["SCRUM_OWA_READ_ROWS"] = "{}"
                self.assertIn(word, self.refused(owa_read.query, sql))

    def test_owa_query_refuses_writes_and_second_statements(self):
        self.refuse_all([
            ("", "blank"), ("  ", "blank"), (None, "text"), (5, "text"), (";", "SELECT or WITH"),
            ("SELECT 1; SELECT 2", "one statement"), ("SELECT 1;;", "one statement"),
            ("SELECT 1; DROP TABLE x;", "one statement"),
            ('UPDATE "User" SET a = 1', "SELECT or WITH"), ('"SELECT" 1', "SELECT or WITH"), ("(SELECT 1)", "SELECT or WITH"),
            ("EXPLAIN SELECT 1", "SELECT or WITH"), ("SELECTED", "SELECT or WITH"),
            ("WITH a AS (DELETE FROM t RETURNING id) SELECT * FROM a", "DELETE"),
            ("WITH a AS (insert into t values (1)) SELECT 1", "INSERT"), ("WITH a AS (UPDATE t SET x = 1) SELECT 1", "UPDATE"),
            ("WITH a AS (MERGE INTO t USING b ON true) SELECT 1", "MERGE"), ("SELECT 1 INTO x", "INTO"),
            ("SELECT 1 DROP", "DROP"), ("SELECT 1 CREATE", "CREATE"), ("SELECT 1 ALTER", "ALTER"),
            ("SELECT 1 TRUNCATE", "TRUNCATE"), ("SELECT 1 GRANT", "GRANT"), ("SELECT 1 REVOKE", "REVOKE"),
            ("SELECT 1 COPY", "COPY"), ("SELECT 1 SET", "SET"), ("SELECT 1 RESET", "RESET"), ("SELECT 1 LOCK", "LOCK"),
            ("SELECT 1 CALL", "CALL"), ("SELECT 1 DO", "DO"), ("SELECT 1 EXECUTE", "EXECUTE"),
            ("SELECT id FROM t FOR UPDATE", "FOR UPDATE"), ("SELECT id FROM t for\nshare", "FOR SHARE"),
            ("SELECT id FROM t FOR NO KEY UPDATE", "FOR NO"), ("SELECT id FROM t FOR KEY SHARE", "FOR KEY"),
            ("SELECT 1 -- x", "comment"), ("SELECT 1 /* x */", "comment"), ("SELECT 1/**/", "comment"),
            ("SELECT $1", "$"), ("SELECT $$a$$", "$"), ("SELECT a$b", "$"),
            (r"SELECT E'a\'b'", "E''"), ("SELECT e'a'", "E''"), ("SELECT U&'a'", "U&"), ('SELECT u&"a"', "U&"),
            (r"SELECT 'a\' AS x", "backslash"), ("SELECT 'a", "never ends"), ('SELECT "a', "never ends"),
            ("SELECT 1) AS q, (SELECT 2", "parenthes"), ("SELECT (1", "parenthes"), ("SELECT 1\x00", "character"),
            ("SELECT '\ud800'", "character"), ("SELECT " + "1" * 4994, "5,000")])
        self.assertEqual(len(owa_read.check_sql("SELECT " + "1" * 4993)), 5000)

    def test_owa_query_refuses_functions_off_the_allowlist(self):
        self.refuse_all([(f"SELECT {call}", name) for call, name in [
            ("set_config('role', 'none', true)", "set_config"), ("query_to_xml('x', true, true, '')", "query_to_xml"),
            ("dblink('a', 'b')", "dblink"), ("pg_sleep(5)", "pg_sleep"), ("pg_read_file('/etc/passwd')", "pg_read_file"),
            ("repeat('x', 1000000000)", "repeat"), ("PG_SLEEP (5)", "pg_sleep"), ("pg_sleep\n(5)", "pg_sleep"),
            ('"repeat"(\'x\', 9)', "repeat"), ("pg_catalog.repeat('x', 9)", "repeat"),
            ('pg_catalog . "repeat" (\'x\', 9)', "repeat"), ("public.lower('x')", "lower"), ("public.values(1)", "values"), ('"LOWER"(\'x\')', "LOWER"),
            ('"select"(1)', "select"), ("lpad('x', 1000000000)", "lpad"), ("current_setting('x')", "current_setting"),
            ("lower\u00a0(1)", "lower"), ("nope(1)", "nope"),
            # type names that are also plain functions, unlike char, varchar and numeric
            ("bpchar('a', 100000000, true)", "bpchar"), ("timestamptz(now(), 3)", "timestamptz"),
            # one-argument functions Postgres also calls as value.name
            ("(5).pg_sleep", "pg_sleep"), ("(5).anything", "anything"), ("(ARRAY[5])[1].anything", "anything"),
            ("x.pg_sleep FROM unnest(ARRAY[5]) AS x", "pg_sleep"), ('x."pg_sleep" FROM unnest(ARRAY[5]) AS x', "pg_sleep"),
            ("x.lo_get FROM unnest(ARRAY[5]) AS x", "lo_get"), ("x.dblink FROM unnest(ARRAY['a']) AS x", "dblink")]])


class QueryTest(Base):
    def db_rows(self, *rows):
        """The fake database answering the wrapped query with `rows`, each its JSON text as Postgres writes it."""
        self.fake_db({"match": "SELECT row_to_json", "rows": [{"r": r} for r in rows]})

    def test_owa_query_sets_read_only_and_role_before_sql(self):
        self.db_rows('{"n":1}')
        self.assertEqual(owa_read.query("SELECT 1 AS n;"), "1 row. Times are UTC.\nn\n1. 1")
        self.assertEqual(self.statements(), [
            "BEGIN", "SET TRANSACTION READ ONLY", "SET LOCAL statement_timeout = '10s'", "SET LOCAL ROLE claude_read",
            ["functions", [], []], "SELECT row_to_json(q)::text AS r FROM (\nSELECT 1 AS n\n) AS q LIMIT 201", "COMMIT"])

    def query_db(self, sql, **functions):
        """query(sql) against a database holding `functions`: (the refusal or "", the names looked up, whether sql ran)."""
        self.fake_db({"match": "SELECT row_to_json", "rows": [{"r": '{"n":1}'}]}, functions)
        (self.owa / "plan.json.log").unlink(missing_ok=True)
        try:
            owa_read.query(sql)
            said = ""
        except owa_read.OwaReadError as e:
            said = str(e)
        ran = self.statements()
        self.assertEqual((ran[3], ran[4][0]), ("SET LOCAL ROLE claude_read", "functions"))
        return said, ran[4][1:], any("row_to_json" in s for s in ran[5:])

    def test_owa_query_refuses_a_function_called_without_parentheses(self):
        escape = """SELECT x.ts_stat FROM unnest(array['select to_tsvector(''simple'', set_config(''role'', ''none'', true))']) AS x
            UNION ALL
            SELECT y.ts_stat FROM unnest(array['select to_tsvector(''simple'', password) from "User"']) AS y"""
        for sql in (escape, escape.replace(".ts_stat", '."ts_stat"'),
                    "SELECT x . TS_STAT FROM unnest(array['a']) AS x", "SELECT 1 FROM t AS x ORDER BY x.ts_stat",
                    "SELECT x.ts_stat FROM (SELECT 'a' AS ts_stat) AS x",  # a name made with AS changes nothing
                    "SELECT pg_catalog.ts_stat FROM unnest(array['a']) AS pg_catalog"):
            with self.subTest(sql):
                said, _, ran = self.query_db(sql, functions=["ts_stat"])
                self.assertIn("ts_stat", said)
                self.assertFalse(ran)

    def test_owa_query_keeps_columns_that_no_function_answers_for(self):
        # c.name is a column the role may read, so the database does not name it; x.lower is on the allowlist
        said, names, ran = self.query_db('SELECT c.name, c."createdAt", x.lower, count(*) FROM public."Company" c',
                                         functions=["lower"])
        self.assertEqual((said, names, ran), ("", [["Company", "createdAt", "name"], ["count", "lower"]], True))
        lookup = " ".join((self.owa / "plan.json.lookup").read_text().split())
        for part in ("(p.proname = ANY ($1::text[]::name[]) AND p.pronargs > 0 AND p.pronargs - p.pronargdefaults <= 1 AND "
                     'p.proname::text NOT IN (SELECT g."column" FROM (SELECT c.relname::text',
                     "AND has_column_privilege(c.oid, a.attnum, 'SELECT') ORDER BY",
                     "OR (p.proname = ANY ($2::text[]::name[]) AND n.nspname <> 'pg_catalog')"):
            self.assertIn(part, lookup)

    def test_owa_query_refuses_a_function_of_the_databases_own(self):
        for sql, name in (("SELECT cube(1)", "cube"), ("SELECT lower('a')", "lower"), ("SELECT x.lower FROM t AS x", "lower")):
            with self.subTest(sql):
                said, _, ran = self.query_db(sql, own=[name])
                self.assertIn(name, said)
                self.assertFalse(ran)

    def test_owa_query_not_set_up_runs_nothing(self):
        missing = {"match": "SET LOCAL ROLE", "error": {"code": "22023", "message": 'role "claude_read" does not exist'}}
        orders = {"match": "order.findMany", "rows": [order(1, JANE, 5)]}
        self.fake_db(missing, orders)
        for call, args in [(owa_read.query, ("SELECT 1",)), (owa_read.schema, ())]:
            said = self.refused(call, *args)
            self.assertIn("not set up yet", said)
            self.assertIn("python3 ~/.claude/skills/trevskills-scrum/owa_read.py --setup", said)
        self.assertEqual(self.statements(), ["BEGIN", "SET TRANSACTION READ ONLY", "SET LOCAL statement_timeout = '10s'",
                                             "SET LOCAL ROLE claude_read", "ROLLBACK"] * 2)
        self.assertIn("1. Jane Doe", owa_read.top_customers({}))
        self.assertEqual(self.statements()[10:], ["BEGIN", "SET TRANSACTION READ ONLY", 'order.findMany {"stateId":{"in":[3,4,5,6]}}', "COMMIT"])
        self.fake_db({"match": "SET LOCAL ROLE", "crash": "socket closed"})  # a lost connection is not a missing setup
        said = self.refused(owa_read.query, "SELECT 1")
        self.assertIn("socket closed", said)
        self.assertNotIn("not set up", said)

    def test_owa_query_redacts_and_caps(self):
        self.db_rows(json.dumps({"a": DB_URL, "b": {"apiKey": "abcdef123"}, "c": "x" * 501, "d": "y" * 500,
                                 "e": "sk-" + "a" * 30, "f": "one\ntwo"}))
        text = owa_read.query("SELECT 1")
        self.assertNotIn("hunter2", text)
        self.assertNotIn("abcdef123", text)
        self.assertNotIn("sk-aaa", text)
        values = text.split("\n")[2].removeprefix("1. ").split(" | ")
        self.assertEqual([values[0], values[3], values[4], values[5]], ["[redacted]", "y" * 500, "[redacted]", "one two"])
        self.assertTrue(values[2].startswith("x" * 400) and values[2].endswith("(cut)") and len(values[2]) == 500, values[2])
        self.db_rows(*['{"n":7}'] * 201)
        lines = owa_read.query("SELECT 1").split("\n")
        self.assertEqual((lines[-2], len(lines)), ("200. 7", 203))
        self.assertIn("More rows were left out", lines[-1])
        self.db_rows(*['{"n":7}'] * 200)
        self.assertEqual(owa_read.query("SELECT 1").split("\n")[-1], "200. 7")
        self.db_rows(*[json.dumps({"n": f"{i}" + "z" * 450}) for i in range(150)])  # past a 64 KB pipe too
        text = owa_read.query("SELECT 1")
        lines = text.split("\n")
        self.assertLessEqual(len(text), 40000)
        self.assertGreater(len(text), 39000)
        self.assertTrue(lines[-2].endswith("z" * 450), lines[-2])
        self.assertIn("left out", lines[-1])
        self.db_rows(json.dumps({f"c{i}": "z" * 450 for i in range(100)}))
        self.assertIn("fewer columns", self.refused(owa_read.query, "SELECT 1"))

    def test_owa_query_serializes_bigint_and_dates(self):
        self.db_rows('{"n":9007199254740993,"d":1234.50,"t":"2026-12-01T08:00:00","j":{"a":[1,2.5]},"z":null,"b":true}')
        self.assertEqual(owa_read.query("SELECT 1").split("\n")[1:],
                         ["n | d | t | j | z | b",
                          '1. 9007199254740993 | 1234.50 | 2026-12-01T08:00:00 | {"a": [1, 2.5]} | null | true'])
        self.db_rows('{"n":' + "9" * 5000 + ',"s":"\\ud800!"}')  # past Python's digit limit; half a character
        self.assertEqual(owa_read.query("SELECT 1").split("\n")[2], "1. " + "9" * 494 + " (cut) | ?!")
        self.db_rows('{"id":1,"id":2}')  # two columns of one name: neither is lost
        self.assertEqual(owa_read.query("SELECT 1").split("\n")[1:], ["id | id (2)", "1. 1 | 2"])
        self.db_rows()
        self.assertEqual(owa_read.query("SELECT 1"), "No rows.")

    def test_owa_query_error_carries_database_message_redacted(self):
        self.fake_db({"match": "SELECT row_to_json", "error": {
            "code": "42501", "message": f"permission denied for table User {DB_URL}"}})
        said = self.refused(owa_read.query, 'SELECT "password" FROM "User"')
        self.assertIn("permission denied for table User [redacted]", said)
        self.assertNotIn("hunter2", said)

    def test_owa_schema_lists_granted_columns_only(self):
        columns = [{"table": "Order", "column": "id", "type": "integer"},
                   {"table": "Order", "column": "createdAt", "type": "timestamp(3) without time zone"},
                   {"table": "User", "column": "id", "type": "text"}]
        self.fake_db({"match": "has_column_privilege(c.oid, a.attnum, 'SELECT')", "rows": columns})
        text = owa_read.schema()
        self.assertIn('\n"Order": "id" integer, "createdAt" timestamp(3)\n"User": "id" text', text)
        self.assertIn("0 archived, 1 Needs Review, 2 Awaiting Payment, 3 Print Ready, 4 Pick Up Ready, 5 Payment Needed, "
                      "6 completed", text)
        self.assertEqual(self.statements()[1:4], ["SET TRANSACTION READ ONLY", "SET LOCAL statement_timeout = '10s'",
                                                  "SET LOCAL ROLE claude_read"])
        for name in ("User", '"User"', "user", " User "):
            one = owa_read.schema(name)
            self.assertIn('"User": "id" text', one)
            self.assertNotIn('"Order":', one)
        self.assertIn("Account", self.refused(owa_read.schema, "Account"))
        self.assertIn("text", self.refused(owa_read.schema, 5))
        self.fake_db({"match": "has_column_privilege", "rows": []})  # the role is there but was granted nothing
        self.assertIn("not set up yet", self.refused(owa_read.schema))


COLUMNS = [("Account", "id"), ("Account", "access_token"), ("Order", "id"), ("Order", "token"), ("Order", "designKEY"),
           ("Order", "totalPrice"), ("PasswordReset", "id"), ("Session", "id"), ("User", "id"), ("User", "password"),
           ("User", "difficultyScore"), ("VerificationToken", "identifier"), ("_prisma_migrations", "id"),
           ("odd\"name", "id"), ("staff", "totpSecretEnc"), ("staff", "Credential"), ("staff", "mySalt"),
           ("staff", "valueHash"), ("staff", "session_state")]
GRANTS = ['GRANT SELECT ("id", "totalPrice") ON public."Order" TO claude_read',
          'GRANT SELECT ("id", "difficultyScore") ON public."User" TO claude_read',
          'GRANT SELECT ("id") ON public."odd""name" TO claude_read']


class LookupsTest(Base):
    """owa_customer, owa_order_detail and owa_recent_quotes: fixed SELECTs that go through the same checked read."""

    def sql(self, call, args):
        self.fake_db({"match": "SELECT row_to_json", "rows": [{"r": '{"n":1}'}]})
        (self.owa / "plan.json.log").unlink(missing_ok=True)
        self.assertEqual(call(args), "1 row. Times are UTC.\nn\n1. 1" + ("\nState ids: " + self.states
                                                                         if call is owa_read.recent_quotes else ""))
        return next(s for s in self.statements() if isinstance(s, str) and "row_to_json" in s)

    states = "0 archived, 1 Needs Review, 2 Awaiting Payment, 3 Print Ready, 4 Pick Up Ready, 5 Payment Needed, 6 completed."

    def test_customer_matches_name_or_company_with_the_word_quoted(self):
        sql = self.sql(owa_read.customer, {"name": "  O'Brien   Co "})
        self.assertIn("ILIKE '%' || 'O''Brien Co' || '%'", sql)
        self.assertIn('u."companyName" ILIKE', sql)
        self.assertIn("LIMIT 10", sql)
        self.assertNotIn("email", sql.lower())

    def test_customer_refuses_bad_names(self):
        for bad in (None, "", "   ", 5, "a" * 101, "a\\", "100%", "a_b", "a\x00b"):
            with self.subTest(bad=bad):
                self.assertIn("name must be", self.refused(owa_read.customer, {"name": bad}))
        self.assertEqual(self.statements(), [])

    def test_order_detail_by_number(self):
        self.fake_db({"match": "SELECT row_to_json", "rows": [{"r": '{"n":1}'}]})
        table = "1 row. Times are UTC.\nn\n1. 1"
        self.assertEqual(owa_read.order_detail({"order": "557"}), f"{table}\nLines:\n{table}")
        order_sql, lines_sql = (s for s in self.statements() if isinstance(s, str) and "row_to_json" in s)
        self.assertIn('WHERE o."id" = 557', order_sql)
        self.assertIn('WHERE l."orderId" = 557', lines_sql)
        (self.owa / "plan.json.log").unlink()
        for bad in (None, "", 0, -1, 1.5, "x", 2 ** 31):
            with self.subTest(bad=bad):
                self.assertIn("order must be", self.refused(owa_read.order_detail, {"order": bad}))

    def order_db(self, order_rows, line_rows):
        """The fake database answering the order read and the lines read separately."""
        self.fake_db({"match": 'FROM "OrderLineItem" l', "rows": [{"r": r} for r in line_rows]},
                     {"match": 'FROM "Order" o', "rows": [{"r": r} for r in order_rows]})

    def reads(self):
        return [s for s in self.statements() if isinstance(s, str) and "row_to_json" in s]

    ORDER = "1 row. Times are UTC.\norder | pieces\n1. 602 | 9"

    def test_order_detail_lists_each_lines_sizes(self):
        self.order_db(['{"order":602,"pieces":9}'],
                      ['{"line":11,"style":"Jersey Tee","color":"Black","size":"S","qty":2}',
                       '{"line":11,"style":"Jersey Tee","color":"White","size":"S","qty":3}',
                       '{"line":12,"style":"Hoodie","color":"Navy","size":"XL","qty":4}'])
        self.assertEqual(owa_read.order_detail({"order": 602}),
                         self.ORDER + "\nLines:\n3 rows. Times are UTC.\nline | style | color | size | qty\n"
                         "1. 11 | Jersey Tee | Black | S | 2\n2. 11 | Jersey Tee | White | S | 3\n"
                         "3. 12 | Hoodie | Navy | XL | 4")
        lines = self.reads()[1]
        self.assertIn('l."id" AS "line"', lines)
        self.assertIn('s."size" AS "size"', lines)
        self.assertIn('LEFT JOIN order_line_item_sizes s ON s."orderLineItemId" = l."id"', lines)
        self.assertIn('LEFT JOIN blank_variants sv ON sv."id" = s."blankVariantId"', lines)
        self.assertIn('WHERE l."orderId" = 602 ORDER BY l."id", s."id"\n', lines)

    def test_order_detail_keeps_lines_without_sizes_and_provided_garments(self):
        self.order_db(['{"order":602,"pieces":9}'],
                      ['{"line":13,"style":"Their Jacket","color":"Red","size":null,"qty":9}'])
        self.assertEqual(owa_read.order_detail({"order": 602}),
                         self.ORDER + "\nLines:\n1 row. Times are UTC.\nline | style | color | size | qty\n"
                         "1. 13 | Their Jacket | Red | null | 9")
        lines = self.reads()[1]
        self.assertIn('COALESCE(p."styleName", m."styleName") AS "style"', lines)
        self.assertIn('COALESCE(p."color", sv."color", lv."color") AS "color"', lines)
        self.assertIn('COALESCE(s."qty", l."qty") AS "qty"', lines)
        self.assertIn('FROM "OrderLineItem" l LEFT JOIN blank_masters m ON m."id" = l."blankMasterId"', lines)
        self.assertIn('LEFT JOIN provided_blanks p ON p."id" = l."providedBlankId"', lines)
        self.assertIn('LEFT JOIN order_line_item_sizes s ON', lines)
        self.assertIn('LEFT JOIN blank_variants lv ON lv."id" = l."blankVariantId"', lines)

    def test_order_detail_unknown_or_empty_order(self):
        self.order_db([], ['{"line":1}'])
        self.assertEqual(owa_read.order_detail({"order": 999}), "No rows.")
        self.assertEqual(len(self.reads()), 1)
        self.order_db(['{"order":602,"pieces":9}'], [])
        self.assertEqual(owa_read.order_detail({"order": 602}), self.ORDER + "\nLines:\nNo rows.")

    def test_order_detail_not_set_up_or_lines_read_fails(self):
        self.fake_db({"match": "SET LOCAL ROLE",
                      "error": {"code": "22023", "message": 'role "claude_read" does not exist'}})
        said = self.refused(owa_read.order_detail, {"order": 602})
        self.assertIn("not set up yet", said)
        self.assertIn("python3 ~/.claude/skills/trevskills-scrum/owa_read.py --setup", said)
        self.fake_db({"match": 'FROM "OrderLineItem" l', "error": {"code": "42501", "message": "permission denied for table x"}},
                     {"match": 'FROM "Order" o', "rows": [{"r": '{"order":602}'}]})
        self.assertIn("permission denied for table x", self.refused(owa_read.order_detail, {"order": 602}))

    def test_recent_quotes_limit_and_state(self):
        sql = self.sql(owa_read.recent_quotes, {})
        self.assertTrue(sql.endswith("ORDER BY o.\"createdAt\" DESC, o.\"id\" DESC LIMIT 10\n) AS q LIMIT 201"))
        self.assertNotIn("WHERE", sql)
        sql = self.sql(owa_read.recent_quotes, {"limit": 50, "state": 0})
        self.assertIn('WHERE o."stateId" = 0 ORDER BY', sql)
        self.assertIn("LIMIT 50\n", sql)
        for args in ({"limit": 0}, {"limit": 51}, {"state": 7}, {"state": -1}, {"state": "1; DROP"}):
            with self.subTest(args=args):
                self.assertIn("must be a whole number", self.refused(owa_read.recent_quotes, args))


class SetupTest(Base):
    def setup_db(self, readable=(), password=None, user_id=None):
        """A database with COLUMNS where, after the grants, `readable` withheld columns still read."""
        denied = {"error": {"code": "42501", "message": "permission denied for table User"}}
        self.fake_db(
            {"match": "has_column_privilege('claude_read'",
             "rows": [{"table": t, "column": c} for t, c in [("User", "id"), ("Order", "id"), *readable]]},
            {"match": "format_type", "rows": [{"table": t, "column": c, "type": "text"} for t, c in COLUMNS]},
            {"match": 'SELECT "id" FROM public."User"', **(user_id or {"rows": [{"id": "u1"}]})},
            {"match": 'SELECT "password" FROM public."User"', **(password or denied)})

    def test_setup_grants_leave_out_secret_columns_and_tables(self):
        self.setup_db()
        code, out, err = self.main("--setup")
        self.assertEqual((code, err), (0, ""))
        ran = self.statements()
        self.assertEqual([s for s in ran if s.startswith("GRANT")],
                         ["GRANT USAGE ON SCHEMA public TO claude_read", *GRANTS])
        first = ran[:ran.index("COMMIT")]
        self.assertEqual(first[0], "BEGIN")
        self.assertIn("CREATE ROLE claude_read NOLOGIN", first[2])
        self.assertIn("ALTER ROLE claude_read WITH NOLOGIN NOSUPERUSER", first[3])
        self.assertTrue(first[3].endswith("PASSWORD NULL"))
        self.assertEqual(first[4:9], [
            "REVOKE ALL ON ALL TABLES IN SCHEMA public FROM claude_read",
            "REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM claude_read",
            "REVOKE ALL ON ALL ROUTINES IN SCHEMA public FROM claude_read",
            "REVOKE ALL ON SCHEMA public FROM claude_read", "GRANT USAGE ON SCHEMA public TO claude_read"])
        # then both reads under the role, each in its own read-only transaction
        guard = ["BEGIN", "SET TRANSACTION READ ONLY", "SET LOCAL statement_timeout = '10s'", "SET LOCAL ROLE claude_read"]
        self.assertEqual(ran[len(first) + 1:], [*guard, 'SELECT "id" FROM public."User" LIMIT 1', "COMMIT",
                                                *guard, 'SELECT "password" FROM public."User" LIMIT 1', "ROLLBACK"])
        self.assertIn("claude_read is set up", out)

    def test_setup_dry_run_changes_nothing(self):
        self.setup_db()
        code, out, _ = self.main("--setup", "--dry-run")
        self.assertEqual(code, 0)
        ran = self.statements()
        self.assertEqual((ran[:2], len(ran), ran[-1]), (["BEGIN", "SET TRANSACTION READ ONLY"], 4, "COMMIT"))
        self.assertIn("format_type", ran[2])
        for grant in GRANTS:
            self.assertIn(grant + ";", out)
        self.assertIn("Nothing changed", out)
        for left in ('"User": password', '"Order": token, designKEY', '"Account": the whole table',
                     '"_prisma_migrations": the whole table',
                     '"staff": totpSecretEnc, Credential, mySalt, valueHash, session_state'):
            self.assertIn(left, out)
        with self.assertRaises(SystemExit):
            self.main("--check-top", "--dry-run")
        self.rows(columns=[{"table": "User", "column": "id", "type": "text"}])  # fixture rows: only the dry run
        self.assertIn('GRANT SELECT ("id") ON public."User" TO claude_read;', self.main("--setup", "--dry-run")[1])
        self.assertIn("only takes --dry-run", self.main("--setup")[2])
        os.environ["SCRUM_OWA_READ_LOOKUP"] += " --rows ''"  # blank fixture rows never mean the real database
        del os.environ["SCRUM_OWA_READ_ROWS"]
        self.assertIn("JSON", self.main("--setup")[2])
        self.assertEqual(self.statements(), ran)

    def test_setup_twice_emits_the_same_statements(self):
        self.setup_db()
        self.assertEqual(self.main("--setup")[0], 0)
        once = self.statements()
        self.assertEqual(self.main("--setup")[0], 0)
        self.assertEqual(self.statements(), once * 2)
        self.assertIn("EXCEPTION WHEN duplicate_object THEN NULL", once[2])  # a role already there is not an error

    def test_setup_fails_when_password_is_readable(self):
        self.setup_db(readable=[("User", "password")])  # through a grant to PUBLIC, say
        code, out, err = self.main("--setup")
        self.assertEqual((code, out), (1, ""))
        self.assertIn('"User"."password"', err)
        self.assertEqual(self.statements()[-1], "ROLLBACK")
        self.assertNotIn("COMMIT", self.statements())
        for case, word in [({"password": {"rows": [{"password": "x"}]}}, '"User"."password"'),
                           ({"password": {"crash": "socket closed"}}, "socket closed"),
                           ({"user_id": {"error": {"code": "42501", "message": "permission denied for schema public"}}},
                            "permission denied for schema public")]:
            with self.subTest(word):
                self.setup_db(**case)
                code, out, err = self.main("--setup")
                self.assertEqual((code, out), (1, ""))
                self.assertIn(word, err)


class LookupTest(Base):
    def test_test_run_reads_nothing(self):
        with unittest.mock.patch.object(owa_read.subprocess, "Popen", side_effect=AssertionError("a lookup ran")):
            for call, args in [(owa_read.top_customers, ({},)), (owa_read.schema, ()), (owa_read.query, ("SELECT 1",))]:
                self.assertIn("nothing was read", self.refused(call, *args))
            for argv in (["--check-top"], ["--setup"], ["--setup", "--dry-run"]):
                code, out, err = self.main(*argv)
                self.assertEqual((code, out), (1, ""))
                self.assertIn("nothing was read", err)

    def test_lookup_failure_is_an_error_redacted(self):
        self.fake_db({"match": "order.findMany", "crash": f"Can't reach database server at {DB_URL}"})
        said = self.refused(owa_read.top_customers, {})
        self.assertIn("Can't reach database server at [redacted]", said)
        self.assertNotIn("hunter2", said)
        (self.owa / ".env.prod").unlink()
        self.assertIn(".env.prod is missing", self.refused(owa_read.top_customers, {}))
        (self.owa / ".env.prod").write_text("OTHER=1\n")
        self.assertIn("has no DATABASE_URL", self.refused(owa_read.top_customers, {}))
        os.environ["SCRUM_OWA_READ_LOOKUP"] = "/bin/echo hello"
        self.assertIn("no answer", self.refused(owa_read.top_customers, {}))
        os.environ["SCRUM_OWA_READ_LOOKUP"] = "/bin/sh -c 'sleep 60'"
        with unittest.mock.patch.object(owa_read, "LOOKUP_TIMEOUT", 0.2):
            self.assertIn("gave no answer in 0.2 s", self.refused(owa_read.top_customers, {}))
        os.environ["SCRUM_OWA_READ_LOOKUP"] = "/no/such/command"
        self.assertIn("/no/such/command", self.refused(owa_read.top_customers, {}))
        shutil.rmtree(self.owa / "node_modules")
        self.assertIn("npm install", self.refused(owa_read.top_customers, {}))
        os.environ["SCRUM_OWA_DIR"] = str(self.owa / "gone")
        self.assertIn("is missing", self.refused(owa_read.top_customers, {}))

    def test_check_top_prints_only_a_count(self):
        self.rows(orders=[order(1, JANE, 5), order(2, BOB, 5), order(3, BOB, 5), order(4, None, 5)])
        self.assertEqual(self.main("--check-top"), (0, "2 customers\n", ""))
        self.rows(orders=[])
        self.assertEqual(self.main("--check-top"), (1, "", "no customer with an order in states 3 to 6 came back\n"))
        self.fake_db({"match": "order.findMany", "crash": f"timed out {DB_URL}"})
        del os.environ["SCRUM_OWA_READ_ROWS"]
        code, out, err = self.main("--check-top")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("timed out [redacted]", err)


if __name__ == "__main__":
    unittest.main()
