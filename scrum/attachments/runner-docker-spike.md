# Spike: can the cloud runner take docker projects (billmeez)?

Job 2184, 2026-12-07. Docs only. Nothing here was run in a live Managed Agents container: the repo and board were read, billmeez was read through `gh api`, and anything not read is marked **inferred**.

## Answer

**Yes for most of it, no for the leak test, and only after one small change.**

billmeez's docker use is one thing: the leak test that `npm test` runs as its `posttest` (`scripts/leak-test/run.ts`, `setup.ts`). It needs a real Postgres 18 on 127.0.0.1:5434 plus PgBouncer in transaction mode on 6434, with SCRAM login roles (`NOBYPASSRLS`) and row level security. `jest.config.js` `testMatch` is unit and component tests under `src/`, `scripts/` and `tests/`, which read as mocked, with no database. (**Inferred**: not every test file was opened.) The runner does not need Postgres to run those.

So the cheapest fix is not to run Postgres in the container. It is to let the runner run jest only and leave the leak test to the Mac and to billmeez's own CI.

## Why the container route is the wrong first move

- **Docker itself:** no daemon in a Managed Agents container (**inferred**: unprivileged, no docker-in-docker). `setup.ts` calls `docker info`, `docker start`, `docker port`, so the local path cannot run there as written.
- **pglite:** single connection, no `CREATE ROLE ... PASSWORD` login or SCRAM auth, no PgBouncer. The leak test exists to prove one shop's RLS setting cannot leak across a pooled backend, so a stand-in that has no pool proves nothing. Ruled out.
- **A postgres binary (apt or the npm `embedded-postgres` package):** possible, but costs more than it buys:
  - `ALLOWED_HOSTS` in `cloud_runner.py` is github.com, api.github.com, codeload.github.com, objects.githubusercontent.com, raw.githubusercontent.com and api.typesafe.ai. `environment_body()` also sets `allow_package_managers: True`, which (**inferred from the name**) opens the standard registries (npm, pip, the distro apt mirror).
  - The distro apt mirror carries an older Postgres than billmeez's pinned `postgres:18` image; 18 comes from apt.postgresql.org, which is not allowed. The test would run on another major version than prod, weakening the one test that guards shop isolation.
  - PgBouncer is in the distro repo, so that part works. `embedded-postgres` fetches its binaries as npm packages, so the registry route may carry 18 too: **unchecked**.
  - `setup.ts` already has a "service containers" mode for CI where no docker command runs (its header says so), but it expects both services to be there. A "local binaries" mode would be a new billmeez code path, in a repo where the leak test is guarded by `ciWorkflow.test.ts`.

## The change it needs

1. **billmeez `scrum/project.md`:** `Test:` becomes `npx jest` (not `npm test`, which fires `posttest`), and a new profile line says the runner needs no database, e.g. `- Runner database: none`. The leak test stays in the Mac's Check gate (`Shop database` is a Mac concept) and in billmeez CI.
2. **`board.py` `shop_project_excluded`** (line 6299): it excludes any project whose profile contains `docker` (any case), so billmeez stays off the runner even with the new line. Add one regex like `SHOP_DATABASE_RE`, `^- Runner database:[ \t]*none[ \t]*$`, and skip the docker test when it matches and the call is for the cloud offload (`shop=False`) only. The shop path keeps `Shop database: ready` as it is. `docker_projects()` (serve.py 5808) reads docker the same way and is separate: it starts Docker Desktop on the Mac, so it keeps seeing billmeez.
3. **Tests:** `tests/test_board.py` or the file holding the `shop_project_excluded` tests gets two cases (docker plus the new line: not excluded for the cloud; docker alone: still excluded). `lanes/cloud.md` Offload step 4 and `lanes/shop.md` say "docker projects never"; both get the exception.
4. **Likely files for the build job:** `skills/trevskills-scrum/board.py`, `tests/test_board.py` (or the matching `test_shop*.py`), `skills/trevskills-scrum/lanes/cloud.md`, `skills/trevskills-scrum/lanes/shop.md`.

## Risks and what to check first

- **The runner would skip the leak test, so a cloud-built change that breaks RLS passes the runner and fails later on the Mac.** The runner never merges an API job (the Mac does), but whether the Mac reruns `npm test` with the leak test before that merge was not checked, and billmeez CI is manual-dispatch only. Settle that first: if nothing reruns the leak test, the runner needs it, or or restrict the runner to billmeez items whose Likely files avoid `prisma/` and `src/lib/shop/`.
- **Other billmeez needs in the container:** `npm ci` runs `postinstall` (`prisma generate`) and may fetch Prisma engine binaries from binaries.prisma.sh, which is not in `ALLOWED_HOSTS` (**inferred, unchecked**). If it is blocked, `prisma generate` fails and typecheck and jest fail with it. Probe this first.
- **Probe before building anything:** one throwaway API session on a billmeez checkout running `npm ci && npx jest src/lib/shop` and `curl -sI https://binaries.prisma.sh` would settle both the Prisma host and the jest-without-database claim in a few minutes, for cents.
- **If the full leak test must run on the runner after all:** add apt.postgresql.org and www.postgresql.org to `ALLOWED_HOSTS` (and `environment_body`, then re-run `cloud_runner.py setup` to update the live environment), install postgresql-18 and pgbouncer in the session, and add the local-binaries mode to `setup.ts`. Treat that as a separate, larger job.
