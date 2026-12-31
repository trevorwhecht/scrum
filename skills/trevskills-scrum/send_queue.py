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
check, adds the row with the claim flag connector_sched:<draft_id> (Store.add_queued_send sets it to "1" in the row's
own commit), sets that flag to #<id> and connector_sched_name:<id> to the person's name, reads the row back, then marks
the draft sent with scheduled: <id>. A mark that cannot be written cancels the row. The same call again returns that
row, found by its words when the run died before the id was kept; another time is refused.
"""
import argparse, fcntl, json, os, re, sys, time  # noqa: E401
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLAIM = "connector_sched:{}"
NAME = "connector_sched_name:{}"
PENDING = "pending"
SENDABLE = re.compile(r"\+\d+|[^\s;@]+@[^\s;@]+")  # what the daemon can text: a number or an Apple ID email, never a chat guid


class Refused(Exception):
    """A request nothing was changed for; the reason goes back to the chat."""


# --- messageManager's own names, all in this block (tests/test_send_queue.py RealStoreTest runs them for real).

def _store():
    """The daemon's own queue. Store() would make a missing agent.db, a queue nothing sends."""
    from message_manager.core import imessage
    from message_manager.core.store import Store
    if not os.path.isfile(imessage.AGENT_DB):
        raise Refused("messageManager's agent.db is missing")
    return Store(imessage.AGENT_DB)


def _parse_when(text):
    """Epoch seconds for "YYYY-MM-DD HH:MM" Pacific through scheduledsend.parse_when, past times included (now=0, so
    its None means only a time that does not exist)."""
    from message_manager.handlers import scheduledsend
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", text):  # parse_when also takes "tomorrow 9am"
        raise Refused(f"send_at {text!r} is not a time: use YYYY-MM-DD HH:MM, 24 h, Pacific")
    at = scheduledsend.parse_when(text, 0.0)
    if at is None:
        raise Refused(f"send_at {text!r} does not exist (no such date or hour, or the clock change skips it)")
    return at


def _policy():
    """knowledge/policy.md as the daemon reads it: every value a string."""
    from message_manager.core import daemon, message_helper
    return daemon.load_policy(message_helper.POLICY)


def _needs_proof(record):
    from message_manager.core import message_helper
    return message_helper._needs_proof(record)


def _may_be_out(record):
    """An earlier send may have gone out: its try has a time, or it was a link text, which goes in parts and keeps no
    time when only some went."""
    from message_manager.core import message_helper
    sending = record.get("sending")
    return bool(sending) and (bool(sending.get("at")) or message_helper._has_link(record["text"]))


def _order_check(record):
    """The order's state, asked as message_helper's own send does: {"status": ok, retired, refused or unavailable}."""
    from message_manager.core import message_helper
    return message_helper._order_check(record["order_kind"], record.get("phones") or [], record.get("order"),
                                       record.get("emails"))


def _mark(f, record):
    """Writes the draft record back into its open, locked file, on disk before it returns."""
    from message_manager.core import message_helper
    message_helper._rewrite(f, record)


def _row(store, send_id):
    """The scheduled_sends row as {id, to, text, send_at (epoch), status, draft_id}, or None."""
    raw = store.get_scheduled(send_id)
    return None if raw is None else _as_row(raw)


def _pending(store):
    """Every pending row, soonest first."""
    return [_as_row(r) for r in store.pending_scheduled()]


def _as_row(raw):
    return {"id": raw["id"], "to": raw["handle"], "text": raw["body"], "send_at": raw["send_at"], "status": raw["status"],
            "draft_id": raw["draft_id"]}


def _who(store, row):
    """The name this file kept, or an approved draft's own (draft_name:<draft_id>), else the number."""
    return store.get_flag(NAME.format(row["id"])) or (
        row["draft_id"] and store.get_flag(f"draft_name:{row['draft_id']}")) or row["to"]

# --- end of the messageManager names


def _board():
    import board  # beside this file: a script's own folder is on sys.path
    return board


def _say_time(t):
    return _board().pacific_time(t)


def _when(text):
    """A send time every scheduled row may take: parse_when's, in the future, and one the daemon will send."""
    at = _parse_when(text)
    if at <= time.time():
        raise Refused(f"send_at {text!r} is in the past")
    policy = _policy()
    if policy.get("scheduled_enabled") != "true" or policy.get("scheduled_dry_run") != "false":  # the daemon's own test
        raise Refused("knowledge/policy.md would not send it (scheduled_enabled must be true and scheduled_dry_run false)")
    return at


def _scheduled(row, existing=False):
    return {"status": "scheduled", "id": row["id"], "to": row["to"], "text": row["text"], "send_ts": row["send_at"],
            "send_at": _say_time(row["send_at"]), "row_status": row["status"], "existing": existing}


def _keep(store, draft_id, send_id, person):
    store.set_flag(CLAIM.format(draft_id), f"#{send_id}")
    store.set_flag(NAME.format(send_id), person)


def _claimed_row(store, draft_id, record, claimed):
    """The row an earlier add of this draft made. A claim still "1" lost its id (the run died right after the row's
    commit), so its row is the pending one with the draft's number and words."""
    if claimed.startswith("#"):
        row = _row(store, int(claimed[1:]))
        if row is None or row["status"] != PENDING:
            raise Refused(f"that draft was scheduled as {claimed}, now {row['status'] if row else 'gone'}: draft it again")
        return row
    for row in _pending(store):
        if (row["draft_id"], row["to"], row["text"]) == (0, record.get("to"), record["text"]):
            _keep(store, draft_id, row["id"], record["person"])
            return row
    raise Refused("that draft was scheduled before and is no longer waiting, so it may have gone out: check the thread")


def _undo(store, draft_id, send_id):
    """Cancels a row add could not finish, and frees the still unsent draft to be scheduled again."""
    if not store.set_scheduled_status(send_id, "cancelled"):
        return f"row #{send_id} could not be cancelled: check message_scheduled and the thread"
    store.set_flag(CLAIM.format(draft_id), None)  # deleted: add_queued_send refuses any claim that exists
    return f"row #{send_id} was cancelled"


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
            row = _claimed_row(store, draft_id, record, claimed)
            if record.get("sent") is not None and record.get("scheduled") is None:  # sent by hand after a lost mark
                raise Refused(f"that draft was already sent, and #{row['id']} still holds it: message_cancel #{row['id']}")
            if abs(row["send_at"] - _parse_when(at)) >= 60:
                raise Refused(f"that draft is already scheduled as #{row['id']} for {_say_time(row['send_at'])}: use message_move")
            if record.get("scheduled") is None:  # the mark was lost after the row was made
                _mark(f, {**record, "sent": time.time(), "scheduled": row["id"]})
            return _scheduled(row, existing=True)
        if record.get("sent") is not None or record.get("retired"):  # a replaced draft has sent set
            raise Refused("that draft was already sent, replaced or retired")
        if record.get("channel") != "text":
            raise Refused("only a text can be scheduled")
        send_at = _when(at)
        if _needs_proof(record):
            raise Refused("the draft has no proof of the number: Message Helper must check it first")
        if _may_be_out(record):
            raise Refused("an earlier send of this draft may have gone out: check the thread")
        to, text = record.get("to"), record["text"]
        if not SENDABLE.fullmatch(to or ""):
            raise Refused("the draft has no number or email a scheduled text can go to")
        if record.get("order_kind"):
            check = _order_check(record)
            if check["status"] == "retired":  # as message_helper's send does: the draft can never go now
                _mark(f, {**record, "retired": check["reason"]})
            if check["status"] != "ok":
                raise Refused(f"the order check says no: {check.get('reason') or 'the order could not be read, try again'}")
        for row in _pending(store):
            if row["to"] == to and row["text"] == text:
                raise Refused(f"#{row['id']} already holds the same number and words")
        send_id = store.add_queued_send(to, text, send_at, CLAIM.format(draft_id))
        if send_id is None:
            raise Refused("that draft is already claimed: check message_scheduled")
        _keep(store, draft_id, send_id, record["person"])
        row = _row(store, send_id)
        if row is None or (row["to"], row["text"], row["status"]) != (to, text, PENDING) or abs(row["send_at"] - send_at) >= 1:
            raise Refused(f"the row did not read back as written; {_undo(store, draft_id, send_id)}")
        try:
            _mark(f, {**record, "sent": time.time(), "scheduled": send_id})
        except Exception as e:
            raise Refused(f"the draft could not be marked ({e.__class__.__name__}: {e}); {_undo(store, draft_id, send_id)}")
    return _scheduled(row)


def listing():
    store, now = _store(), time.time()
    return {"status": "ok", "rows": [{"id": r["id"], "who": _who(store, r), "send_at": _say_time(r["send_at"]),
                                      "text": r["text"], "due": r["send_at"] <= now} for r in _pending(store)]}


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
    if not store.set_scheduled_time(send_id, send_at):
        _still_pending(store, send_id)  # the daemon took it in between: say what it is now
    row = _row(store, send_id)
    if row is None or row["status"] != PENDING or abs(row["send_at"] - send_at) >= 1:
        raise RuntimeError(f"#{send_id} did not read back at the new time: check message_scheduled")
    return {"status": "ok", "id": send_id, "send_at": _say_time(row["send_at"])}


def cancel(send_id):
    store = _store()
    _still_pending(store, send_id)
    if not store.set_scheduled_status(send_id, "cancelled"):
        _still_pending(store, send_id)  # the daemon took it in between: say what it is now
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
