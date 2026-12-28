#!/usr/bin/env python3
"""How long the phone connector's notes_search takes.

  python3 notes_timing.py          the calls in mcp-actions.log before and after this file last changed (its merge):
                                   count, median and slowest. Exit 75 when none came after, 0 when every one after took
                                   under 3 seconds, else 1. The log is only read.
  python3 notes_timing.py --bench  build the index of this Mac's real notes (notes_index.py) in this process and time it:
                                   searches while it is building, the build, then five searches at once, and the peak
                                   memory. Exit 0 when every search took under 3 seconds and memory stayed within 600 MB,
                                   else 1. Prints times and counts, no text of a note.

SCRUM_MCP_ACTIONS_LOG names another log (mcp_bridge.actions_log_path). Stdlib only."""
import argparse, json, resource, statistics, sys, threading, time  # noqa: E401
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import mcp_bridge  # noqa: E402

LIMIT = 3.0  # seconds a search may take
MEMORY = 600  # MB the process may take at its peak
NO_CALLS = 75  # EX_TEMPFAIL: nothing to judge yet
BENCH = ("HSA flash", "which mesh for white ink on black", "LSA", "squeegee durometer", "className useState")
COMMON = ("import from", "the return value of a function", "test", "id name", "const props")
BUILD_WAIT = 1800  # seconds --bench waits for the first complete pass


def number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def calls(log):
    """[(time, seconds)] of the notes_search calls in the log; a missing file has none and a malformed line is skipped."""
    try:
        lines = Path(log).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            r = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(r, dict) and r.get("action") == "notes_search" and number(r.get("t")) and number(r.get("ms")):
            out.append((r["t"], r["ms"] / 1000))
    return out


def report(log, since):
    """Print the calls before and after `since`; returns the exit code."""
    every = calls(log)
    after = [s for t, s in every if t >= since]
    for name, took in (("before", [s for t, s in every if t < since]), ("after", after)):
        print(f"notes_search {name}: {len(took)} calls"
              + (f", median {statistics.median(took):.1f} s, slowest {max(took):.1f} s" if took else ""))
    if not after:
        return NO_CALLS
    return 0 if max(after) < LIMIT else 1


def at_once(queries):
    """[(query, seconds, reply)] of the searches, all started together as phone calls are."""
    out = [None] * len(queries)

    def one(i, query):
        t = time.monotonic()
        reply = mcp_bridge.TOOLS["notes_search"][0]({"query": query})
        out[i] = (query, time.monotonic() - t, reply)
    threads = [threading.Thread(target=one, args=x) for x in enumerate(queries)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if None in out:
        raise RuntimeError("a search failed")
    return out


def show(name, got):
    print(f"{name}: slowest {max(s for _q, s, _r in got):.2f} s (" + ", ".join(f"{q}: {s:.2f}" for q, s, _r in got) + ")", flush=True)
    return max(s for _q, s, _r in got)


def bench():
    import notes_index  # beside this file
    began = time.monotonic()
    index = notes_index.start()
    slowest = [show("cold, five at once", first := at_once(BENCH))]
    if not all("incomplete" in r for _q, _s, r in first):
        raise RuntimeError("the index was built before the cold searches: nothing cold was timed")
    cold = 0.0
    while not index.ready.wait(5) and time.monotonic() - began < BUILD_WAIT:
        cold = max(cold, max(s for _q, s, _r in at_once(BENCH)))
    if not index.ready.is_set():
        print(f"the index was not built within {BUILD_WAIT} s")
        return 1
    print(f"cold, five at once, every 5 s of the build: slowest {cold:.2f} s")
    print(f"build: {time.monotonic() - began:.1f} s, {len(index.docs)} files", flush=True)
    slowest += [cold, show("warm, five at once", at_once(BENCH)), show("warm, common words, five at once", at_once(COMMON))]
    index.stop()
    index.helper.wait()
    unit = 1 << 20 if sys.platform == "darwin" else 1 << 10  # ru_maxrss is bytes on a Mac, KB elsewhere
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / unit
    for t in threading.enumerate():
        if t.name == "notes-index":
            t.join(60)  # it takes the end of the helper, whose peak can be read from then on
    helper = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / unit
    print(f"peak memory: {peak:.0f} MB, and its helper process {helper:.0f} MB")
    return verdict(max(slowest), peak + helper)


def verdict(slowest, memory):
    """--bench's exit code for the slowest search in seconds and the peak memory in MB."""
    return 0 if slowest < LIMIT and memory <= MEMORY else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="How long the phone connector's notes_search takes.")
    ap.add_argument("--bench", action="store_true", help="build and time the index of this Mac's real notes")
    a = ap.parse_args(argv)
    if a.bench:
        return bench()
    return report(mcp_bridge.actions_log_path(), Path(__file__).stat().st_mtime)


if __name__ == "__main__":
    sys.exit(main())
