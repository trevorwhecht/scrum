"Waiting on you" holds only a conversation, artifact or video
Lane: standard — +~120 code (serve.py, board.py, lanes/unblock.md, dashboard column), +~80 tests.
Complex: yes — changes who answers every non-human stop and adds a dashboard state; the hand-off between auto-answer, the unblocker and Trevor needs design.

# "Waiting on you" holds only a conversation, an artifact or a video approval

Trevor 2026-12-19, three screenshots in one chat (edit 036 small tweak EDIT_APPROVE, trevskills-scrum 2707
UNCOMMITTED_CHANGES, billmeez 837 DATABASE_CHANGE): "for certain requests like small tweaks you dont need me to conrfrim like
this just push it though", "this doesnt need my approval.. I thought we updated our needs human column...", "needs human
should be if we need a full on conversation, approving an artifact or video..".

## Today

- `serve.py` `auto_answer_candidate` (line ~6367) offers a needs-human stop to Jev unless its `stopTitle` is in
  `AUTO_ANSWER_HUMAN_TITLES`.
- `auto_answer_blocked` (line ~6391) stops auto-answering after 2 auto picks on the same stop. The job then sits in
  "Waiting on you" with nothing for Trevor to decide. billmeez 837 got 2 Try again picks on a dev drift stop, then waited on him.
- The scrum-unblocker (`lanes/unblock.md`, `UNBLOCK_KINDS` in board.py) runs only for `round-limit`, `check-fail`, `ci-fail`,
  `conflict`, `blocked` and `render` asks made inside an orchestrator session. A stop that auto-answer gives up on never
  reaches it.

The fixes for these three stops ship as their own jobs: 2756 (small tweak), 2758 (dirty main), 2760 (dev drift owner). This
job is the catch-all, so the next new kind of stop does not land on Trevor either.

## Want

1. "Waiting on you" (the dashboard column, and any count or notice that calls a job Trevor's) shows only:
   - a stop whose `stopTitle` is in `AUTO_ANSWER_HUMAN_TITLES` (a real conversation: SPEC_QUESTION, PRODUCT_QUESTION,
     MD_CONTRADICTION, CONTENT_DRAFT, CONTENT_QUESTIONS, PROD_SETUP_NEEDED, CLOUD_SETUP);
   - an artifact or video approval (EDIT_APPROVE, VIDEO_REVIEW).
2. Any other needs-human stop that auto-answer will not or cannot answer (`auto_answer_blocked`, no recommend, a refused
   verb) is not left there. It gets one scrum-unblocker pass. Add an unblock kind for it (for example `stuck`), and the
   watchdog starts that pass in a headless session. REWORK and RESPEC act as `lanes/unblock.md` does today.
3. When the unblocker cannot clear it (ESCALATE, INVALID, or the 2 unblock cap), the job goes to a separate dashboard state
   shown apart from "Waiting on you" (for example "Stuck: Claude clears"). A `--top` lilguy or fast backlog item in
   trevskills-scrum names the stop's title and job as a pipeline bug to fix at its source. The chat skill
   trevskills-handle-needs-human (home repo) clears that state. Trevor is not asked.
4. Never auto-answer or unblock an edit-lane job outside the rules it has today (edit jobs keep their own approval path).

The state names and the trigger timing are the builder's call. The spec writer records the picks in spec.md.

## Tests

- A DATABASE_CHANGE stop with 2 auto picks (`auto_answer_blocked` true) is not counted in "Waiting on you" and gets a `stuck`
  unblock started.
- A SPEC_QUESTION stop and an EDIT_APPROVE stop stay in "Waiting on you" and get no unblock.
- An unblocker ESCALATE on a `stuck` stop moves the job to the separate state and adds one backlog item (not two on a rerun).

## Done when

The tests pass, and the live dashboard's "Waiting on you" count, read from `/api` after the change, equals the number of
needs-human jobs whose `stopTitle` is one of the titles in Want 1.
