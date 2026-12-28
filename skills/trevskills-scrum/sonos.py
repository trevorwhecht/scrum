#!/usr/bin/env python3
"""Sonos (S1) control for the phone connector (mcp_bridge.py), through SoCo over the local network.

rooms() lists every room with its play state, volume, group coordinator, mute and whether its group is really playing;
play(room, kind, name, shuffle) plays a Sonos favorite, Sonos playlist, radio station (a missed name points to
spotify_play) or Spotify playlist link on the room's group coordinator; shuffle(room, on) turns shuffle on or off there,
keeping repeat; transport(room, action) pauses, resumes or skips on the coordinator; set_volume(room, level) sets the
room's own volume. Play and resume unmute the group and succeed only when sound is really coming out; resume falls back
to the speaker's queue, then the last link that played. SoCo is imported only inside functions,
so the bridge starts, and every other tool works, when SoCo is missing. Errors are mcp_bridge.ToolError.
"""
import contextlib
import fcntl
import functools
import os
import random
import re
import sys
import threading
import time
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mcp_bridge import ToolError  # noqa: E402

INSTALL = "python3 -m pip install --user soco"
KINDS = {"favorite": "get_sonos_favorites", "playlist": "get_sonos_playlists", "station": "get_favorite_radio_stations"}
ACTIONS = {"pause": "pause", "resume": "play", "next": "next"}
# Sonos play modes as (shuffle, repeat), so turning shuffle on or off keeps the repeat setting
MODES = {"NORMAL": (False, False), "REPEAT_ALL": (False, True), "REPEAT_ONE": (False, "ONE"),
         "SHUFFLE_NOREPEAT": (True, False), "SHUFFLE": (True, True), "SHUFFLE_REPEAT_ONE": (True, "ONE")}
# radio streams, line-in and TV have no moving track position
LIVE = re.compile(r"(x-rincon-mp3radio|x-sonosapi-stream|x-sonosapi-radio|x-sonosapi-hls|aac|hls-radio|"
                  r"x-rincon-stream|x-sonos-htastream):")
LINK = re.compile(r"(?:https?://open\.spotify\.com/(?:intl-[a-z]+/)?playlist/|spotify:playlist:)"
                  r"([A-Za-z0-9]+)/?(?:\?\S*)?")
ACTIVE = ("PLAYING", "TRANSITIONING")
BUDGET = 8.0  # seconds one call spends waiting on playback checks, inside the 15 s direct-task timeout
SETTLE = 2.5  # seconds a start may stay stopped, or PLAYING with a frozen track, before the next fallback
GAP = 2  # seconds between the two position readings that show a moving track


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


def _log(what, e):
    print(f"sonos: {what}: {e.__class__.__name__}: {e}", file=sys.stderr)


def _silence(members):
    """Why nothing in these rooms can be heard, or "" when one is unmuted with volume above 0."""
    read = []
    for s in members:
        try:
            read.append((s.volume, s.mute))
        except Exception as e:
            _log("volume not read", e)
    if any(volume > 0 and not mute for volume, mute in read):
        return ""
    if not read:
        return "no room answered"
    return "every room is at volume 0" if all(volume == 0 for volume, _ in read) else "every room with volume is muted"


def _seconds(position):
    """A track position "H:MM:SS" in seconds, or None when the speaker gives none."""
    try:
        h, m, sec = str(position).split(":")
        return int(h) * 3600 + int(m) * 60 + int(sec)
    except ValueError:
        return None


def _check(groups, budget, started, settle=BUDGET):
    """Judge each (coordinator, members) group: is sound really coming out. Waits at most `budget` seconds for all of
    them together. `started` means a start was just accepted, so a speaker not yet PLAYING is read again too.
    A group is given up after `settle` seconds stopped or PLAYING with no movement; one still TRANSITIONING, or not
    answering, keeps the whole budget, so a slow start is not replaced while it comes up.
    Returns one {"playing", "reason", "title", "artist"} per group."""
    begun = time.monotonic()
    end = begun + budget
    silent = [_silence(members) for _, members in groups]
    out = [{"playing": False, "reason": why, "title": "", "artist": ""} for why in silent]
    base = {}  # group index -> (when, track uri, position) the position is compared with
    since = {}  # group index -> when it was first read PLAYING, dropped when it leaves PLAYING
    give_up = {}  # group index -> when it is judged silent
    pending = set(range(len(groups)))
    while True:
        for i in sorted(pending):
            coord, now, got = groups[i][0], time.monotonic(), out[i]
            try:
                state = coord.get_current_transport_info().get("current_transport_state")
                info = coord.get_current_track_info()
            except Exception as e:
                _log("playback not read", e)
                state, info = None, {}
            got["title"], got["artist"] = info.get("title") or "", info.get("artist") or ""
            if silent[i]:
                pending.discard(i)
                continue
            got["reason"] = ("no track is moving" if state in ACTIVE else
                             "the speaker did not answer" if state is None else "it is stopped")
            if state not in ACTIVE and not started:
                pending.discard(i)
                continue
            uri, position = info.get("uri") or "", _seconds(info.get("position"))
            moved = False
            if position is not None:
                first = base.get(i)
                if first is None or first[1] != uri or position < first[2]:
                    base[i] = (now, uri, position)
                else:
                    moved = position > first[2] and now - first[0] >= GAP
            if state == "PLAYING" and (moved or LIVE.match(uri)):
                got["playing"], got["reason"] = True, ""
                pending.discard(i)
            if state == "PLAYING":
                since.setdefault(i, now)
                give_up[i] = max(since[i], base[i][0] if i in base else 0) + settle
            else:
                since.pop(i, None)
                give_up[i] = begun + settle if state not in (None, "TRANSITIONING") else end
        if not pending:
            return out
        left = min(end, max(give_up[i] for i in pending)) - time.monotonic()
        if left <= 0:
            return out
        time.sleep(min(1, left))


def _link_uri(text):
    """spotify:playlist:<id> for a Spotify playlist link, else None."""
    m = LINK.fullmatch(str(text or "").strip())
    return f"spotify:playlist:{m.group(1)}" if m else None


def _link_path():
    return Path(os.environ.get("SCRUM_SONOS_LINK") or Path.home() / ".claude" / "trevskills-scrum" / "sonos-link")


def _saved_link():
    """The last playlist link that really played, or None."""
    try:
        return _link_uri(_link_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as e:
        _log("saved link not read", e)
        return None


def _save_link(uri):
    path = _link_path()
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(uri + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except OSError as e:
        _log("link not saved", e)
        with contextlib.suppress(OSError):
            tmp.unlink()


@contextlib.contextmanager
def _queue_lock(coord):
    """One queue change at a time per coordinator, across the bridge's threads and the direct-task processes."""
    path = _link_path()
    lock = path.with_name(f"{path.name}.{re.sub(r'[^A-Za-z0-9]+', '-', coord.player_name)}.lock")
    try:
        lock.parent.mkdir(parents=True, exist_ok=True)
        f = open(lock, "a")
    except OSError as e:
        _log("queue not locked", e)
        f = None
    with f or contextlib.nullcontext():
        if f:
            fcntl.flock(f, fcntl.LOCK_EX)
        yield


def _start_queue(coord, random_start):
    size = coord.queue_size if random_start else 0
    coord.play_from_queue(random.randrange(size) if size else 0)


def _play_link(coord, uri, shuffle, random_start):
    """Make `uri` the whole queue and start it. A link the speaker refuses leaves the queue as it was."""
    from soco.plugins.sharelink import ShareLinkPlugin
    with _queue_lock(coord):
        try:
            first = ShareLinkPlugin(coord).add_share_link_to_queue(uri)
        except Exception as e:
            raise ToolError(f"{coord.player_name} refused that Spotify playlist link, so the queue is unchanged: {e}")
        if first > 1:
            coord.remove_range_from_queue(0, first - 1)
        if shuffle is not None:
            _set_shuffle(coord, shuffle)
        _start_queue(coord, random_start)


def _room(name, speakers=None):
    spk = speakers or _speakers()
    return spk[_pick(name, sorted(spk), "room")]


def _members(speakers, coord):
    """The rooms grouped under coordinator `coord`."""
    members = []
    for s in speakers.values():
        try:
            if s.group.coordinator.player_name == coord.player_name:
                members.append(s)
        except Exception as e:
            _log("group not read", e)
    return members


def _unmute(members):
    for s in members:
        try:
            if s.mute:
                s.mute = False
        except Exception as e:
            _log("not unmuted", e)


def _verify(coord, members):
    """Raise unless a start on this group is really heard."""
    got = _check([(coord, members)], BUDGET, started=True)[0]
    if not got["playing"]:
        raise ToolError(f"Nothing is playing on {coord.player_name}: {got['reason']}.")


def _shuffle_on(coord):
    try:
        return MODES[coord.play_mode][0]
    except Exception as e:
        _log("play mode not read", e)
        return False


def _resume_queue(coord):
    with _queue_lock(coord):
        _start_queue(coord, _shuffle_on(coord))


def _resume(coord, members):
    """Resume, else start the speaker's own queue, else the last link that played, until something is heard."""
    _unmute(members)
    silent = _silence(members)
    if silent:
        raise ToolError(f"Nothing is playing on {coord.player_name}: {silent}.")
    saved = _saved_link()
    try:
        queued = coord.queue_size
    except Exception as e:
        _log("queue not read", e)
        queued = 0
    starts = [("resume", coord.play)]
    if queued:
        starts.append(("queue", lambda: _resume_queue(coord)))
    if saved:
        starts.append(("saved link", lambda: _play_link(coord, saved, None, _shuffle_on(coord))))
    left = BUDGET
    for i, (what, start) in enumerate(starts):
        if i and left < GAP:  # too little time to hear it, so what is there is not replaced
            break
        try:
            start()
            started = True
        except Exception as e:
            _log(f"{coord.player_name} refused {what}", e)
            started = False
        since = time.monotonic()
        got = _check([(coord, members)], left, started, SETTLE if i < len(starts) - 1 else BUDGET)[0]
        left = max(0.0, left - (time.monotonic() - since))
        if got["playing"]:
            playing = (f" {got['title']}" if got["title"] else "") + (f" by {got['artist']}" if got["artist"] else "")
            return f"Playing{playing} on {coord.player_name}."
    raise ToolError(f"Nothing is playing on {coord.player_name}: {got['reason']}. "
                    "Send a Spotify playlist link to sonos_play.")


@_tool_errors
def rooms():
    speakers = _speakers()
    coords = {}
    for s in speakers.values():
        try:
            coords.setdefault(s.group.coordinator.player_name, s.group.coordinator)
        except Exception as e:  # its row below carries the error
            _log("group not read", e)
    judged = _check([(c, _members(speakers, c)) for c in coords.values()], BUDGET, started=False)
    heard = dict(zip(coords, judged))
    out = []
    for name, s in sorted(speakers.items()):
        try:
            state = s.get_current_transport_info().get("current_transport_state")
            group = s.group.coordinator.player_name
            out.append({"room": name, "state": state, "volume": s.volume, "group": group, "muted": s.mute,
                        "playing": heard[group]["playing"], "track": heard[group]["title"],
                        "artist": heard[group]["artist"]})
        except Exception as e:  # a speaker that dropped off mid-listing
            out.append({"room": name, "error": f"{e.__class__.__name__}: {e}"})
    return out


def _shuffle_note(shuffle):
    if shuffle is None:
        return ""
    return " Shuffle on." if shuffle else " Shuffle off."


@_tool_errors
def play(room, kind, name, shuffle=None):
    if shuffle is not None:
        _need_bool(shuffle, "shuffle")
    link = _link_uri(name)
    if link is None and kind not in KINDS:
        raise ToolError(f"kind must be one of {', '.join(KINDS)}")
    speakers = _speakers()
    spk = _room(room, speakers)
    coord = spk.group.coordinator
    members = _members(speakers, coord)
    if link:
        _unmute(members)
        try:
            _play_link(coord, link, shuffle, bool(shuffle))
        except ToolError:
            raise
        except Exception as e:
            raise ToolError(f"{spk.player_name} would not play that Spotify playlist link: {e}")
        _verify(coord, members)
        _save_link(link)
        return f"Playing the Spotify playlist on {coord.player_name}." + _shuffle_note(shuffle)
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
    _unmute(members)
    try:
        if kind == "playlist":
            with _queue_lock(coord):
                coord.clear_queue()
                coord.add_to_queue(item)
                if shuffle is not None:
                    _set_shuffle(coord, shuffle)
                _start_queue(coord, shuffle)
        else:
            res = getattr(item, "resources", None) or []
            if not res:
                raise ToolError(f"{title!r} has no playable address; pick another {kind}")
            coord.play_uri(res[0].uri, getattr(item, "resource_meta_data", "") or "", title=title)
    except ToolError:
        raise
    except Exception as e:
        raise ToolError(f"{spk.player_name} would not play {title!r}: {e}")
    _verify(coord, members)
    done = f"Playing {title} on {coord.player_name}."
    if shuffle is None:
        return done
    if kind != "playlist":
        return done + " Shuffle was not applied: it works only on a Sonos playlist."
    return done + _shuffle_note(shuffle)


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
    speakers = _speakers()
    coord = _room(room, speakers).group.coordinator
    if action == "resume":
        return _resume(coord, _members(speakers, coord))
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
