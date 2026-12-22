VERDICT: PASS
## Findings
None.

## Notes
- `scrum/inflight` goes through `rpc()`, which only `do_POST` reaches after `gate()` (secret check with `hmac.compare_digest`, bare 404 on a wrong secret, Origin check). So the new method is behind the same secret as every other method and adds no unauthenticated surface. All it returns is an integer count.
- `bridge_restart.py` sends the Bearer secret only to the hard-coded `http://127.0.0.1:<port>/mcp`, so there is no SSRF. It never prints the secret or the URL. Its result lines hold fixed text, tool names, and at most the first 80 characters of git or launchctl stderr. None of those carry the secret. Exceptions from `urlopen` are caught and never printed.
- Subprocesses use list argv with no shell. The launchctl target is fixed to `gui/<uid>/com.trevskills.scrum-mcp`. `<old HEAD>` goes to `git diff` as a positional argument without a `--` separator. A value starting with `-` (for example `--output=...`) would be read as an option. The value comes from Merge's own recorded `git rev-parse` SHA, which is trusted input, so this is theoretical. Adding `--end-of-options`, or checking the value against a SHA regex, would harden it.
- `imported_siblings` only reads `X.py` files that already exist beside `mcp_bridge.py`, using `ast.parse`. It never executes them. Module names come from import statements, so there is no path traversal.
- No new dependencies (stdlib only) and no `.env*` files in the diff.
