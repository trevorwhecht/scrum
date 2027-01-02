#!/usr/bin/env python3
"""Run a command while holding the machine-wide build lock, so only one project Build runs at a time.

usage: buildlock.py '<Build string>'   (run through sh -c)
       buildlock.py <cmd> [args...]    (run as argv, no shell)
       buildlock.py --project <file>   (run the `- Build:` line of <file> through sh -c; exit 2 when it is missing or none)

SCRUM_BUILD_LOCK overrides the lock file; SCRUM_BUILD_LOCK_TIMEOUT the wait for a slot in seconds (default 1800,
time held for the machine not counted); SCRUM_BUILD_LOCK_TOTAL_TIMEOUT the whole wait, holds included (default 5400);
SCRUM_<STEM>_LOCK_SLOTS how many may hold it at once (see slots(); default 2 for check.lock, else 1).
While board.py's cool-down flag is on, waiters go in board.lock_rank order (nearest the finish line first), then by
arrival; the waiting marker holds `<cwd>\n<rank>`.
On a HEAVY_LOCKS lock (build.lock, check.lock, e2e.lock) it also waits, marker written and no slot taken, while board.heavy_hold()
gives a reason (machine_hold, re-read every HOLD_POLL s), up to the total timeout.
On check.lock, while another Check holds a slot, it also waits that way until board.free_ram_pct() reads at least
SECOND_CHECK_FREE_RAM_PCT and while swap is pressing at half board.MAX_SWAP_PCT (take_slot; job 2185: two Checks' node processes ran macOS out of memory).
Each run that took a slot appends one line to heavy-steps.log (SCRUM_HEAVY_STEPS_LOG overrides it; log_step) with its wait, run time, cpu seconds of its child processes, load and cores.
Exits with the command's exit code, 124 on a lock timeout, 127 when the command is not found.
"""
import fcntl, math, os, re, resource, subprocess, sys, time
from pathlib import Path

DEFAULT_TIMEOUT = 1800.0
DEFAULT_TOTAL_TIMEOUT = 5400.0  # ends a wait inside the agents' 2 h Bash limit
HEAVY_LOCKS = ("build", "check", "e2e")  # lock stems held while board.heavy_hold gives a reason (jobs 1227, 1312); check.lock keeps its 2 slots
HOLD_POLL = 5  # seconds at least between heavy_hold (and free RAM) reads while waiting
SECOND_CHECK_FREE_RAM_PCT = 50  # free RAM a Check needs to start beside another Check (job 2185)
LOG_MAX, LOG_KEEP = 10000, 5000  # heavy-steps.log past LOG_MAX lines is trimmed to its last LOG_KEEP


def lock_path() -> Path:
    return Path(os.environ.get("SCRUM_BUILD_LOCK") or Path.home() / ".claude" / "trevskills-scrum" / "build.lock")


def slots(lock: Path) -> int:
    """SCRUM_<STEM>_LOCK_SLOTS for this lock (check.lock reads SCRUM_CHECK_LOCK_SLOTS); a missing or bad value
    (empty, not an integer, below 1) gives the default: 2 for a `check` lock, else 1."""
    default = 2 if lock.stem == "check" else 1
    name = "SCRUM_" + re.sub(r"\W", "_", lock.stem).upper() + "_LOCK_SLOTS"
    try:
        value = int(os.environ.get(name, ""))
    except ValueError:
        return default
    return value if value >= 1 else default


def slot_paths(lock: Path) -> list[Path]:
    """One slot is the lock file itself; N slots are `<lock>.0` .. `<lock>.N-1`."""
    n = slots(lock)
    return [lock] if n == 1 else [lock.with_name(f"{lock.name}.{i}") for i in range(n)]


def take(paths: list[Path]):
    """The open file of the first free slot, flocked; None when every slot is held."""
    for p in paths:
        f = open(p, "a")
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return f
        except BlockingIOError:
            f.close()
    return None


def waiting_dir(lock: Path) -> Path:
    """Where a waiting buildlock.py leaves `<pid>` holding its cwd; serve.py reads it."""
    return lock.with_name(lock.name + ".waiting")


def holder_path(slot: Path) -> Path:
    """Where the holder of `slot` leaves `<pid>\n<cwd>\n<epoch start>`; serve.py reads it to show and reap the holder."""
    return slot.with_name(slot.name + ".holder")


def prune_dead_waiters(lock: Path) -> None:
    """Unlink every waiting marker whose pid is dead (a SIGKILLed waiter never ran its `finally`). Never raises."""
    try:
        markers = list(waiting_dir(lock).iterdir())
    except OSError:
        return
    for m in markers:
        try:
            os.kill(int(m.name), 0)
        except ProcessLookupError:
            m.unlink(missing_ok=True)
        except (OSError, ValueError):
            pass  # alive but not ours, a non-pid name, or an unlink failure: leave it


def env_seconds(name: str, default: float) -> float:
    try:
        value = float(os.environ.get(name, ""))
    except ValueError:
        return default
    return value if math.isfinite(value) and value >= 0 else default


def timeout_s() -> float:
    return env_seconds("SCRUM_BUILD_LOCK_TIMEOUT", DEFAULT_TIMEOUT)


def total_timeout_s() -> float:
    return env_seconds("SCRUM_BUILD_LOCK_TOTAL_TIMEOUT", DEFAULT_TOTAL_TIMEOUT)


def board_module():
    """board.py, imported lazily from this file's folder; None when the import fails (the build still runs)."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import board
        return board
    except (Exception, SystemExit):
        return None


def machine_hold(board) -> str | None:
    """board.heavy_hold()'s reason; None when board is None or the call raises, so a step never fails over it."""
    try:
        return board.heavy_hold() if board else None
    except (Exception, SystemExit):
        return None


def free_ram_reader():
    """A function giving board.free_ram_pct(), read at most every HOLD_POLL s (the last reading in between); None when
    board.py cannot be imported or the call raises, so a step never fails or holds over it."""
    last = {"at": None, "pct": None}

    def read():
        if last["at"] is None or time.monotonic() - last["at"] >= HOLD_POLL:
            try:
                board = board_module()
                last["pct"] = board.free_ram_pct() if board else None
            except (Exception, SystemExit):
                last["pct"] = None
            last["at"] = time.monotonic()
        return last["pct"]
    return read


def swap_pressing_reader():
    """A function giving the hold text `swap used <n:.1f>% of RAM (> <limit:g>%)` while board.swap_pressing(free RAM,
    swap used, board.MAX_SWAP_PCT / 2) is true (the half limit board.ram_room sizes sessions with), else None; read at
    most every HOLD_POLL s. None when board.py cannot be imported or a reading is missing or raises, so a step never
    fails or holds over it."""
    last = {"at": None, "why": None}

    def read():
        if last["at"] is None or time.monotonic() - last["at"] >= HOLD_POLL:
            try:
                board = board_module()
                limit = board.MAX_SWAP_PCT / 2
                swap = board.swap_used_pct()
                pressing = swap is not None and board.swap_pressing(board.free_ram_pct(), swap, limit)
                last["why"] = f"swap used {swap:.1f}% of RAM (> {limit:g}%)" if pressing else None
            except (Exception, SystemExit):
                last["why"] = None
            last["at"] = time.monotonic()
        return last["why"]
    return read


def start_path(lock: Path) -> Path:
    """The flock every check.lock taker holds across its slot probe, free RAM read and slot take (take_slot)."""
    return lock.with_name(lock.name + ".start")


def take_slot(lock: Path, free_ram, swap_pressing=None) -> tuple:
    """(the open file of the slot taken, None), (None, None) when every slot is held, or (None, why) while another
    Check holds a check.lock slot and free_ram() reads under SECOND_CHECK_FREE_RAM_PCT or swap_pressing() (when given)
    returns a hold text (the free RAM text wins). On check.lock the probe, the
    read and the take run under one flock on start_path(lock), so two Checks that both find both slots free never
    both start; a first Check, an unknown reading and every other lock take a slot as take() does."""
    paths = slot_paths(lock)
    if lock.stem != "check" or len(paths) < 2:
        return take(paths), None
    with open(start_path(lock), "a") as gate:
        fcntl.flock(gate, fcntl.LOCK_EX)  # held for a probe and one free RAM read: milliseconds (memory_pressure)
        held = 0
        for p in paths:
            probe = take([p])
            if probe is None:
                held += 1
            else:
                probe.close()
        if held == len(paths):
            return None, None
        free = free_ram() if held else None
        if free is not None and free < SECOND_CHECK_FREE_RAM_PCT:
            return None, f"free RAM {free:g}% (< {SECOND_CHECK_FREE_RAM_PCT}%) for a second check"
        why = swap_pressing() if held and swap_pressing else None
        if why:
            return None, f"{why} for a second check"
        return take(paths), None


def marker_rank(m: Path) -> int:
    """A waiting marker's second line as its rank; 0 when it has none or it is not a number."""
    try:
        return int(m.read_text().split("\n")[1].strip())
    except (OSError, ValueError, IndexError):
        return 0


def outranked(board, marker: Path, rank: int) -> bool:
    """While board.cooling_down(), True when another live waiter's marker beside `marker` goes first: a higher rank,
    or the same rank with an older mtime (then a lower pid). Outside cool down, or on any error, False."""
    try:
        if not board or not board.cooling_down():
            return False
        mine = (marker.stat().st_mtime, int(marker.name))
        for m in marker.parent.iterdir():
            if m.name == marker.name:
                continue
            try:
                pid = int(m.name)
                try:
                    os.kill(pid, 0)
                except PermissionError:
                    pass  # alive, owned by another user
                theirs, at = marker_rank(m), (m.stat().st_mtime, pid)
            except (OSError, ValueError):
                continue  # a dead pid or a vanished marker never blocks
            if theirs > rank or (theirs == rank and at < mine):
                return True
    except Exception:
        pass
    return False


def log_step(stem: str, wait: float, run: float, cpu: float) -> None:
    """Append `<iso UTC> <lock stem> <cwd basename> wait=<s>s run=<s>s cpu=<s>s load5=<n> cores=<n>` to heavy-steps.log (job
    1244: which steps overlap, for a later pacing call), trimmed to its last LOG_KEEP lines once past LOG_MAX. Never
    raises, so a step's exit code never changes over it."""
    try:
        log = Path(os.environ.get("SCRUM_HEAVY_STEPS_LOG")
                   or Path.home() / ".claude" / "trevskills-scrum" / "heavy-steps.log")
        line = (f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {stem} {Path.cwd().name} wait={wait:.1f}s "
                f"run={run:.1f}s cpu={cpu:.1f}s load5={os.getloadavg()[1]:.2f} cores={os.cpu_count() or 0}\n")
        with open(log, "a") as f:
            f.write(line)
        lines = log.read_bytes().splitlines(keepends=True)  # about 1 MB at the cap: milliseconds beside a step
        if len(lines) > LOG_MAX:
            tmp = log.with_name(f"{log.name}.{os.getpid()}.tmp")
            tmp.write_bytes(b"".join(lines[-LOG_KEEP:]))
            os.replace(tmp, log)
    except Exception:
        pass  # the log is only a record; never fail or change a step over it


def build_from(path: str) -> str | None:
    try:
        text = Path(path).read_text()
    except (OSError, UnicodeDecodeError):
        return None
    m = re.search(r"^- Build:[ \t]*(.*)$", text, re.M)
    value = m.group(1).strip() if m else ""
    return None if value.lower() in ("", "none") else value


def main(argv: list[str]) -> int:
    if not argv:
        print("usage: buildlock.py '<command string>' | <cmd> [args...] | --project <file>", file=sys.stderr)
        return 2
    if argv[0] == "--project":
        if len(argv) != 2:
            print("buildlock: --project needs a path to project.md", file=sys.stderr)
            return 2
        value = build_from(argv[1])  # read before taking the lock, so a bad path never waits
        if value is None:
            print(f"buildlock: no runnable '- Build:' line in {argv[1]}", file=sys.stderr)
            return 2
        argv = [value]
    path = lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    asked = time.monotonic()
    heavy = path.stem in HEAVY_LOCKS
    why = machine_hold(board_module()) if heavy else None  # a hot machine holds Build, Check and E2E even with a slot free
    free_ram, swap = free_ram_reader(), swap_pressing_reader()
    # only a live flock holds a slot, so a leftover file never blocks
    f, ram_why = (None, None) if why else take_slot(path, free_ram, swap)
    if f is None:
        print(f"buildlock: holding for the machine: {why or ram_why} ({path})" if why or ram_why else
              f"buildlock: waiting for the build lock ({path})", file=sys.stderr, flush=True)
        told, told_ram, read_at = bool(why), bool(ram_why), time.monotonic()
        limit, total = timeout_s(), total_timeout_s()
        slot_wait, last = 0.0, asked  # slot_wait leaves out the time the machine held us
        marker = waiting_dir(path) / str(os.getpid())  # the dashboard reads this to show the Check is queued
        board, rank = board_module(), 0
        try:
            rank = int(board.lock_rank(os.getcwd())) if board else 0
        except (Exception, SystemExit):
            rank = 0  # the rank only orders cool-down waiters; never fail the build over it
        try:
            prune_dead_waiters(path)
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text(f"{os.getcwd()}\n{rank}")
        except OSError:
            pass  # the marker is only a hint; never fail the build over it
        try:
            while f is None:  # flock has no timeout, so poll LOCK_NB
                time.sleep(0.5)
                if heavy and time.monotonic() - read_at >= HOLD_POLL:
                    why, read_at = machine_hold(board), time.monotonic()
                    if why and not told:
                        print(f"buildlock: holding for the machine: {why} ({path})", file=sys.stderr, flush=True)
                        told = True
                # cool down: a job nearer the finish line goes first
                f, ram_why = (None, None) if why or outranked(board, marker, rank) else take_slot(path, free_ram, swap)
                if ram_why and not told_ram:
                    print(f"buildlock: holding for the machine: {ram_why} ({path})", file=sys.stderr, flush=True)
                    told_ram = True
                now = time.monotonic()
                if not (why or ram_why):
                    slot_wait += now - last
                last = now
                if f is None and (slot_wait >= limit or now - asked >= total):
                    print(f"buildlock: timed out after {limit if slot_wait >= limit else total:g} s waiting for the build lock ({path})",
                          file=sys.stderr)
                    return 124
        finally:
            try:
                marker.unlink(missing_ok=True)
            except OSError:
                pass  # the marker is only a hint; never let cleanup replace the build's exit code
    cmd = ["sh", "-c", argv[0]] if len(argv) == 1 else argv
    holder = holder_path(Path(f.name))
    began = time.monotonic()
    used = resource.getrusage(resource.RUSAGE_CHILDREN)  # job 3175: the change across the command is its tree's cpu
    with f:
        try:
            holder.write_text(f"{os.getpid()}\n{os.getcwd()}\n{time.time():.0f}")
        except OSError:
            pass  # the holder file is only a hint; never fail the build over it
        try:
            # the child inherits the lock fd, so the lock outlives a SIGKILLed wrapper until the build exits
            # ponytail: a build that daemonizes a long-lived grandchild keeps the lock until that grandchild exits
            # (serve.py e2e_lock_reap frees e2e.lock from one once a waiter has waited 2 h)
            return subprocess.call(cmd, pass_fds=(f.fileno(),))
        except (FileNotFoundError, PermissionError):
            return 127
        finally:
            try:
                holder.unlink(missing_ok=True)
            except OSError:
                pass  # never let cleanup replace the build's exit code
            end = resource.getrusage(resource.RUSAGE_CHILDREN)
            log_step(path.stem, began - asked, time.monotonic() - began,
                     (end.ru_utime + end.ru_stime) - (used.ru_utime + used.ru_stime))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
