# Should some of scrum be rebuilt in Rust? (2026-12-31)

**No.** The one slow spot found has a cheaper fix in Python: `board.py` is re-compiled on every call.

## Is Rust really that much faster?

Yes, for code that spends its time computing inside Python. The video's example
(almost 5 s to 42 ms) is a nested loop comparing every pair of strings, which is the
best case. Time spent waiting on files, `git`, `gh`, the network or a model does not
get faster in another language, and most of a scrum job is that waiting.

## What was measured

Main Mac, Python 3.14.8, load average about 45 to 65 (8 cores), so the absolute times
are high. Compare the rows with each other. Median of 15 runs:

| Command | Wall time |
| --- | --- |
| `python3 -c pass` | 43 ms |
| Reading `board.json` (4.3 MB) | 74 ms |
| `board.py statusline`, run as a script (today) | 399 to 476 ms |
| The same command through `import board` | 124 to 148 ms |
| Compiling `board.py` (20,104 lines) alone | 243 ms |

Python saves compiled bytecode for imported modules, never for the script it is asked
to run. So each `python3 board.py ...` compiles the whole file first. That covers the
status line (every 60 s in each open session) and every `B` command a job runs.

`serve.py` imports `board`, so it pays that once. It had used 23 minutes of CPU in
16.8 hours, about 2% of one core.

## What to do

1. Make `board.py` start from cached bytecode: a small entry file that imports the
   code and calls `main()`, keeping the `board.py` path that hooks and settings use.
   It saves about 0.25 s of each call measured above, with no new toolchain.
2. Keep the rest in Python. A Rust port needs `cargo` on every Mac (this one has
   none), a build step where an edit now goes live on merge, and a second language in
   the tests.
3. Where one small program runs very often, a compiled one can still pay off. Scrum
   already did this once: the git guard, which runs before every Bash call, is Go
   (`skills/trevskills-scrum/gitguard`).

## The tool in the video

[fast-anything](https://github.com/EL4CTEO/fast-anything) is real and active (8,736
stars, Apache-2.0 per GitHub, pushed 2026-12-31). Its README now also offers edits in
the same language before any port. It was not installed or run here. Its README warns
that commands it runs have your permissions and can reach outside services, so do not
point it at `board.py` against the live board.
