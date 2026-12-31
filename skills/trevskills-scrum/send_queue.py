#!/usr/bin/env python3
"""The phone connector's scheduled texts (job 3599): adds, lists, moves and cancels rows of messageManager's own
scheduled_sends queue through its Store. Rows are draft_id 0 rows, which message_manager/handlers/scheduled.py sends.

Run by mcp_bridge.py from the messageManager repo, like message_helper:
  uv run python <this file> add <draft_id> --at "YYYY-MM-DD HH:MM"   (24 h, Pacific)
  uv run python <this file> list
  uv run python <this file> move <id> --at "YYYY-MM-DD HH:MM"
  uv run python <this file> cancel <id>
Each prints one JSON object; status is scheduled, ok or refused (with reason). It puts its cwd first on sys.path
and imports message_manager only inside functions, so it loads nothing of messageManager until a command runs.

add takes a Message Helper draft the connector showed, and under message_helper's flock on the draft file runs every
check, adds the row, keeps its id under the claim connector_sched:<draft_id> and the person's name under
connector_sched_name:<id> (Store.set_flag), reads it back, then marks the draft sent with scheduled: <id>. A mark
that cannot be written cancels the row. The same call again returns that row; another time is refused.
"""
import argparse, fcntl, json, os, sys, time  # noqa: E401
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLAIM = "connector_sched:{}"
NAME = "connector_sched_name:{}"
PENDING = "pending"


class Refused(Exception):
    """A request nothing was changed for; the reason goes back to the chat."""


# --- The messageManager names this helper calls. Job 3599 was built in a cloud container without messageManager, so
# --- every exact name and signature below is a guess from the spec; correct them here only (build.md Rulings).

def _store():
    from message_manager.core.store import Store
    return Store()


def _parse_when(text):
    """Epoch seconds for "YYYY-MM-DD HH:MM" Pacific, through scheduledsend.parse_when; Refused with its reason."""
    from message_manager.core import scheduledsend
    try:
        when = scheduledsend.parse_when(text)
    except ValueError as e:
        raise Refused(f"send_at {text!r}: {e}")
    if when is None:
        raise Refused(f"send_at {text!r} is not a time: use YYYY-MM-DD HH:MM, 24 h, Pacific")
    return float(when.timestamp() if hasattr(when, "timestamp") else when)


def _policy():
    """knowledge/policy.md as messageManager reads it."""
    from message_manager.core.policy import load_policy
    return load_policy()


def _needs_proof(record):
    from message_manager.core import message_helper
    return message_helper._needs_proof(record)


def _order_check(record):
    from message_manager.core import message_helper
    return message_helper._order_check(record)


def _row(store, send_id):
    """The scheduled_sends row as {id, to, text, send_at (epoch), status}, or None."""
    raw = store.get_queued_send(send_id)
    return None if raw is None else _as_row(raw)


def _pending(store):
    return [_as_row(r) for r in store.list_queued_sends(status=PENDING)]


def _add_row(store, to, text, send_at):
    return int(store.add_queued_send(to=to, text=text, send_at=send_at, draft_id=0))


def _as_row(raw):
    d = dict(raw)
    return {"id": int(d["id"]), "to": d.get("to") or "", "text": d.get("text") or "", "send_at": float(d["send_at"]),
            "status": d.get("status") or ""}

# --- end of the messageManager names


def _board():
    if str(HERE) not in sys.path:
        sys.path.append(str(HERE))  # after messageManager's own folders
    import board
    return board


def _say_time(t):
    return _board().pacific_time(t)


def _when(text):
    """A send time every scheduled row may take: parse_when's, in the future, and one the daemon will send."""
    at = _parse_when(text)
    if at <= time.time():
        raise Refused(f"send_at {text!r} is in the past")
    policy = _policy() or {}

    def setting(key):
        return str(policy.get(key)).strip().lower()
    if setting("scheduled_enabled") != "true" or setting("scheduled_dry_run") != "false":
        raise Refused("knowledge/policy.md would not send it (scheduled_enabled must be true and scheduled_dry_run false)")
    return at


def _ok(result):
    if result is True or (isinstance(result, str) and result.strip().lower() == "ok"):
        return True
    return isinstance(result, (tuple, list)) and bool(result) and _ok(result[0])


def _scheduled(row, store, existing=False):
    return {"status": "scheduled", "id": row["id"], "to": row["to"], "text": row["text"], "send_ts": row["send_at"],
            "send_at": _say_time(row["send_at"]), "row_status": row["status"], "existing": existing,
            "who": store.get_flag(NAME.format(row["id"])) or row["to"]}


def _mark(f, record):
    """Writes the draft record back into its open, locked file."""
    f.seek(0)
    f.truncate()
    json.dump(record, f, ensure_ascii=False)
    f.flush()


def add(draft_id, at):
    board = _board()
    record, why = board.read_draft(draft_id)
    if record is None:
        raise Refused(why)
    store = _store()
    with open(board.drafts_dir() / f"{draft_id}.json", "r+", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)  # message_helper's own lock on the draft file
        record = json.load(f)
        claimed = store.get_flag(CLAIM.format(draft_id))
        if claimed:
            row = _row(store, int(claimed))
            if row is None or row["status"] != PENDING:
                raise Refused(f"that draft was scheduled as #{claimed}, now {row['status'] if row else 'gone'}: draft it again")
            if abs(row["send_at"] - _parse_when(at)) >= 60:
                raise Refused(f"that draft is already scheduled as #{row['id']} for {_say_time(row['send_at'])}: use message_move")
            if record.get("scheduled") is None:  # the mark was lost after the row was made
                _mark(f, {**record, "sent": record.get("sent") or time.time(), "scheduled": row["id"]})
            return _scheduled(row, store, existing=True)
        if record.get("sent") is not None or record.get("superseded") or record.get("retired"):
            raise Refused("that draft was already sent, replaced or retired")
        if record.get("channel") != "text":
            raise Refused("only a text can be scheduled")
        send_at = _when(at)
        if _needs_proof(record):
            raise Refused("the draft has no proof of the number: Message Helper must check it first")
        if (record.get("sending") or {}).get("at"):
            raise Refused("an earlier send of this draft may have gone out: check the thread")
        if record.get("order_kind") and not _ok(check := _order_check(record)):
            raise Refused(f"the order check says no: {check}")
        to, text = record.get("to") or "", record["text"]
        if not to:
            raise Refused("the draft has no number")
        for row in _pending(store):
            if row["to"] == to and row["text"] == text:
                raise Refused(f"#{row['id']} already holds the same number and words")
        send_id = _add_row(store, to, text, send_at)
        store.set_flag(CLAIM.format(draft_id), str(send_id))
        store.set_flag(NAME.format(send_id), record.get("person") or "")
        row = _row(store, send_id)
        if row is None or (row["to"], row["text"], row["status"]) != (to, text, PENDING) or abs(row["send_at"] - send_at) >= 1:
            store.set_scheduled_status(send_id, "cancelled")
            store.set_flag(CLAIM.format(draft_id), "")
            raise Refused(f"row #{send_id} did not read back as written, so it was cancelled")
        try:
            _mark(f, {**record, "sent": time.time(), "scheduled": send_id})
        except Exception as e:
            store.set_scheduled_status(send_id, "cancelled")
            store.set_flag(CLAIM.format(draft_id), "")  # the draft is still unsent, so it may be scheduled again
            raise Refused(f"the draft could not be marked ({e.__class__.__name__}: {e}), so row #{send_id} was cancelled")
    return _scheduled(row, store)


def listing():
    store, now = _store(), time.time()
    rows = sorted(_pending(store), key=lambda r: (r["send_at"], r["id"]))
    return {"status": "ok", "rows": [{"id": r["id"], "who": store.get_flag(NAME.format(r["id"])) or r["to"],
                                      "send_at": _say_time(r["send_at"]), "text": r["text"],
                                      "due": r["send_at"] <= now} for r in rows]}


def _still_pending(store, send_id):
    row = _row(store, send_id)
    if row is None:
        raise Refused(f"there is no scheduled text #{send_id}")
    if row["status"] != PENDING:
        raise Refused(f"#{send_id} is already {row['status']}; nothing changed")
    return row


def move(send_id, at):
    store = _store()
    send_at = _when(at)
    _still_pending(store, send_id)
    store.set_scheduled_time(send_id, send_at)
    row = _row(store, send_id)
    if row is None or row["status"] != PENDING or abs(row["send_at"] - send_at) >= 1:
        raise RuntimeError(f"#{send_id} did not read back at the new time: check message_scheduled")
    return {"status": "ok", "id": send_id, "send_at": _say_time(row["send_at"])}


def cancel(send_id):
    store = _store()
    _still_pending(store, send_id)
    store.set_scheduled_status(send_id, "cancelled")
    row = _row(store, send_id)
    if row is None or row["status"] != "cancelled":
        raise RuntimeError(f"#{send_id} did not read back as cancelled: check message_scheduled")
    return {"status": "ok", "id": send_id, "state": "cancelled"}


def main(argv=None) -> int:
    sys.path.insert(0, os.getcwd())
    ap = argparse.ArgumentParser(prog="send_queue.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("draft_id")
    a.add_argument("--at", required=True)
    sub.add_parser("list")
    m = sub.add_parser("move")
    m.add_argument("id", type=int)
    m.add_argument("--at", required=True)
    c = sub.add_parser("cancel")
    c.add_argument("id", type=int)
    args = ap.parse_args(argv)
    try:
        out = (add(args.draft_id, args.at) if args.cmd == "add" else listing() if args.cmd == "list"
               else move(args.id, args.at) if args.cmd == "move" else cancel(args.id))
    except Refused as e:
        out = {"status": "refused", "reason": str(e)}
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
