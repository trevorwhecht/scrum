#!/usr/bin/env python3
"""Put a One With Arts order on one of Trevor's Macs' screens, from the phone connector (open_order) or the CLI.

  python3 open_order.py --order TEXT --mac main|shop [--dry-run]

Stdlib only.
"""
import argparse, json, sys, time  # noqa: E401
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# Mac name: (ssh alias, or None for this Mac; the account open-link opens the order in). Only Trevor's own Macs.
MACS = {"main": (None, "owa"), "shop": ("shopmac", "owa")}


class OrderError(Exception):
    """A refused call or a failed open. Its text says why."""


def _checked(order, mac):
    if order is not None and not isinstance(order, str):
        raise OrderError("order must be text: an order number or a customer name.")
    if order is None or not order.strip():
        raise OrderError("order is blank. Give an order number or a customer name.")
    if mac is None or mac == "":
        raise OrderError(f"mac is required: {' or '.join(MACS)}.")
    if not isinstance(mac, str) or mac not in MACS:
        raise OrderError(f"mac must be {' or '.join(MACS)}, not {mac!r}.")
    return order.strip(), mac


def open_order(order, mac, dry_run=False):
    """The answer text for putting `order` (an order number or a customer name) on `mac`'s screen. Raises OrderError
    on a refused call or a failed open."""
    order, mac = _checked(order, mac)
    raise OrderError("not built yet")


def main(argv=None):
    p = argparse.ArgumentParser(description="Put a One With Arts order on a Mac's screen.")
    p.add_argument("--order", required=True, help="order number or customer name")
    p.add_argument("--mac", required=True, help=" or ".join(MACS))
    p.add_argument("--dry-run", action="store_true", help="look it up and read the Mac's tabs; open nothing")
    a = p.parse_args(argv)
    started = time.monotonic()
    try:
        answer = open_order(a.order, a.mac, dry_run=a.dry_run)
    except OrderError as e:
        print(json.dumps({"error": str(e), "seconds": round(time.monotonic() - started, 2)}))
        return 1
    print(json.dumps({"answer": answer, "seconds": round(time.monotonic() - started, 2)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
