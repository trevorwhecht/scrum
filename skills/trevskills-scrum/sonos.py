#!/usr/bin/env python3
"""Sonos (S1) control for the phone connector (mcp_bridge.py), through SoCo over the local network.

rooms() lists every room with its play state, volume and group coordinator; play(room, kind, name, shuffle) plays a
Sonos favorite, Sonos playlist or radio station on the room's group coordinator (a missed name points to spotify_play);
shuffle(room, on) turns shuffle on or off there, keeping repeat; transport(room, action) pauses, resumes or
skips on the coordinator; set_volume(room, level) sets the room's own volume. SoCo is imported only inside functions,
so the bridge starts, and every other tool works, when SoCo is missing. Errors are mcp_bridge.ToolError.
"""
import functools
import random
import types
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mcp_bridge import ToolError  # noqa: E402

INSTALL = "python3 -m pip install --user soco"
KINDS = {"favorite": "get_sonos_favorites", "playlist": "get_sonos_playlists", "station": "get_favorite_radio_stations"}
ACTIONS = {"pause": "pause", "resume": "play", "next": "next"}
# Sonos play modes as (shuffle, repeat), so turning shuffle on or off keeps the repeat setting
MODES = {"NORMAL": (False, False), "REPEAT_ALL": (False, True), "REPEAT_ONE": (False, "ONE"),
         "SHUFFLE_NOREPEAT": (True, False), "SHUFFLE": (True, True), "SHUFFLE_REPEAT_ONE": (True, "ONE")}


def _tool_errors(fn):
    """Turn any SoCo/network exception into a ToolError, so the phone gets an isError result, not a dropped request."""
    @functools.wraps(fn)
    def wrapper(*a, **k):
        try:
            return fn(*a, **k)
        except ToolError:
            raise
        except Exception as e:
            raise ToolError(f"Sonos {fn.__name__} failed: {e.__class__.__name__}: {e}")
    return wrapper


def _soco():
    try:
        import soco
    except ImportError:
        raise ToolError(f"SoCo is not installed on the Mac that runs the scrum connector; run `{INSTALL}` and "
                        "restart the scrum MCP")
    return soco


def _speakers():
    found = _soco().discover(timeout=5)
    if not found:
        raise ToolError("no Sonos speakers answered; check the Mac is on the speakers' Wi-Fi/network")
    by_name = {}
    for s in found:
        by_name.setdefault(s.player_name, s)
    return by_name


def _pick(wanted, names, what):
    """Case-insensitive exact match wins, else a unique substring; otherwise a ToolError listing the candidates."""
    w = str(wanted or "").strip().lower()
    if not w:
        raise ToolError(f"{what} is required; choices: {', '.join(names) or 'none'}")
    exact = [n for n in names if n.lower() == w]
    if len(exact) == 1:
        return exact[0]
    near = exact or [n for n in names if w in n.lower()]
    if len(near) == 1:
        return near[0]
    if near:
        raise ToolError(f"{what} {wanted!r} matches more than one: {', '.join(near)}")
    raise ToolError(f"no {what} {wanted!r}; choices: {', '.join(names) or 'none'}")


def _entry(e):
    """A dict entry {"title", "uri"} becomes an item with .title and .resources like a DIDL item."""
    if not isinstance(e, dict):
        return e
    return types.SimpleNamespace(title=e.get("title", ""), resources=[types.SimpleNamespace(uri=e["uri"])] if e.get("uri") else [],
                                 resource_meta_data=e.get("meta", ""))


def _need_bool(value, name):
    if not isinstance(value, bool):
        raise ToolError(f"{name} must be true or false")


def _set_shuffle(coord, on):
    """Turn shuffle on or off on a group coordinator, keeping its repeat setting."""
    repeat = MODES[coord.play_mode][1]
    coord.play_mode = next(m for m, sr in MODES.items() if sr == (on, repeat))


def _room(name):
    spk = _speakers()
    return spk[_pick(name, sorted(spk), "room")]


@_tool_errors
def rooms():
    out = []
    for name, s in sorted(_speakers().items()):
        try:
            state = s.get_current_transport_info().get("current_transport_state")
            out.append({"room": name, "state": state, "volume": s.volume, "group": s.group.coordinator.player_name})
        except Exception as e:  # a speaker that dropped off mid-listing
            out.append({"room": name, "error": f"{e.__class__.__name__}: {e}"})
    return out


@_tool_errors
def play(room, kind, name, shuffle=None):
    if shuffle is not None:
        _need_bool(shuffle, "shuffle")
    if kind not in KINDS:
        raise ToolError(f"kind must be one of {', '.join(KINDS)}")
    spk = _room(room)
    coord = spk.group.coordinator
    # SoCo's music_library has no get_sonos_playlists; the speaker object does (SoCo 0.33.0)
    got = getattr(spk if kind == "playlist" else spk.music_library, KINDS[kind])()
    if isinstance(got, dict):  # get_favorite_radio_stations returns {"favorites": [{"title", "uri"}, ...], ...}
        got = got.get("favorites") or []
    items = [_entry(e) for e in got]
    titles = {}
    for it in items:
        titles.setdefault(it.title, it)
    try:
        title = _pick(name, list(titles), kind)
    except ToolError as e:
        if not str(e).startswith(f"no {kind} "):
            raise  # an ambiguous or missing name keeps its own message
        raise ToolError(f"{e}. Spotify playlists play with spotify_play, kind playlist, device {spk.player_name}.")
    item = titles[title]
    try:
        if kind == "playlist":
            coord.clear_queue()
            coord.add_to_queue(item)
            start = 0
            if shuffle is not None:
                _set_shuffle(coord, shuffle)
                if shuffle and coord.queue_size:
                    start = random.randrange(coord.queue_size)
            coord.play_from_queue(start)
        else:
            res = getattr(item, "resources", None) or []
            if not res:
                raise ToolError(f"{title!r} has no playable address; pick another {kind}")
            coord.play_uri(res[0].uri, getattr(item, "resource_meta_data", "") or "", title=title)
    except ToolError:
        raise
    except Exception as e:
        raise ToolError(f"{spk.player_name} would not play {title!r}: {e}")
    done = f"Playing {title} on {coord.player_name}."
    if shuffle is None:
        return done
    if kind != "playlist":
        return done + " Shuffle was not applied: it works only on a Sonos playlist."
    return done + (" Shuffle on." if shuffle else " Shuffle off.")


@_tool_errors
def shuffle(room, on):
    _need_bool(on, "on")
    coord = _room(room).group.coordinator
    try:
        _set_shuffle(coord, on)
    except Exception as e:
        raise ToolError(f"{coord.player_name} refused shuffle: {e}. If Spotify is playing there, use spotify_shuffle")
    return f"Shuffle {'on' if on else 'off'} for {coord.player_name}."


@_tool_errors
def transport(room, action):
    if action not in ACTIONS:
        raise ToolError(f"action must be one of {', '.join(ACTIONS)}")
    coord = _room(room).group.coordinator
    try:
        getattr(coord, ACTIONS[action])()
    except Exception as e:
        raise ToolError(f"{coord.player_name} refused {action}: {e}")
    return f"{action} sent to {coord.player_name}."


@_tool_errors
def set_volume(room, level):
    if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= 100:
        raise ToolError("level must be a whole number from 0 to 100")
    spk = _room(room)
    try:
        spk.volume = level
    except Exception as e:
        raise ToolError(f"{spk.player_name} refused the volume change: {e}")
    return {"room": spk.player_name, "volume": level}
