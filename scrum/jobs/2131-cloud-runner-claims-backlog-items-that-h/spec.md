Cloud runner claims backlog items that have no pre-written spec
Lane: fast
Complex: yes — Likely files are unknown until the cloud spec returns, so the overlap and blocked_all rules need a new design

The cloud runner (API credit, Managed Agents) should claim plain backlog items, not only the ones that come with a spec already written.

Why: board.py cmd_cloud_claim skips any item that has no pre-written spec with readable Likely files (spec_path). Pre-written specs come from only two places: follow-ups a finished job saves with backlog-spec (board.py ~1885), and a requeued job's spec (board.py ~1197). Every item Trevor or a chat adds with backlog-add is plain text, so the runner can never take it. As of 2026-12-07 10 AM, no item in any of the 11 registered projects has a pre-written spec. processes.log shows the runner's last offload at 2026-12-06 2:08 PM, nearly 20 hours with no claim. Meanwhile owa's API credit ($135.20 left of $200) expires 2026-12-13 18:27 UTC. Trevor 2026-12-07: "sometimes my computer still is getting slow because it is working too hard ... we should consider having mac and cloud take on a few more tasks possibly sooner". Runner record since 2026-12-04: 15 jobs, 13 done, 12 of 13 passed on the first round. That is as good as this Mac (230 of 236 done, 83% first pass), so quality is no reason to keep work home.

Build: offload_tick's claim may take an open item that passes its existing skip (digest proposals, Runs on main, main-only terms, lilguy_home, shop_project_excluded) and has no pre-written spec. Its spec is written first, by the scrum-spec-writer role inside the cloud session on the API credit, so this Mac spends no CPU on it. Its Likely files are reserved once the spec is back. Rules the design must keep:
- Never two jobs in flight (cloud, build, or a local job's worktree) whose Likely files overlap. If a returned spec overlaps one, the job waits for that job or goes home, it is not built on top of it.
- A cloud job still writing its spec must not block every other claim the way cmd_cloud_claim's blocked_all does today for a job with no Likely files. At most one spec-less cloud claim in flight at a time is acceptable.
- The same goes for a shop Mac job: its spec.md stays on the shop Mac, so here it has no Likely files and blocks every cloud claim in its project (2026-12-07: shop jobs trevskills-scrum 2130 and castatsea 018 left both projects with nothing the runner could take). Bring the shop spec's Likely files home when the shop writes it (shop.py sync), or count a file-less shop job as blocking only its own item.
- Pre-written spec items keep their current path unchanged.
Tests: a plain item is claimed for the cloud, a returned spec that overlaps a building job does not build on it, one spec-less claim does not block a pre-written spec claim, and the existing cloud-claim tests stay green.

Lane: fast (+~80 code in board.py, serve.py and cloud_runner.py, +~70 tests)

Hard stops: none
