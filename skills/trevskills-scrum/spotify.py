#!/usr/bin/env python3
"""Spotify control for the phone connector (mcp_bridge.py), through the Spotify Web API with urllib only.

Setup: a Spotify developer app (redirect URI http://127.0.0.1:8767/callback), SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET
lines in ~/.config/secrets/spotify.env (SPOTIFY_ENV_FILE overrides), then `python3 skills/trevskills-scrum/spotify.py login`
once, which saves the refresh token to ~/.config/secrets/spotify-token.json (SPOTIFY_TOKEN_FILE overrides, mode 600).
devices(), play(query, kind, device, shuffle), shuffle(on, device), transfer(device), transport(action, device),
set_volume(level, device), now_playing() and save_current() are what the bridge calls; play with kind playlist and a
name looks in Trevor's own and followed playlists before the public search; errors are mcp_bridge.ToolError. Neither
the client secret nor a token is ever printed or kept in the repo.
"""
import base64
import functools
import json
import os
import re
import secrets as _secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mcp_bridge import ToolError  # noqa: E402
from sonos import _pick  # noqa: E402  (imports SoCo only inside functions)

PORT = 8767
API = "https://api.spotify.com/v1"
AUTHORIZE = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
SCOPES = ("user-read-playback-state user-modify-playback-state user-read-currently-playing user-library-modify "
          "user-library-read playlist-read-private playlist-read-collaborative")
LOGIN = "python3 skills/trevskills-scrum/spotify.py login"
KINDS = ("track", "album", "playlist", "artist")
TRANSPORT = {"pause": ("PUT", "/me/player/pause"), "resume": ("PUT", "/me/player/play"),
             "next": ("POST", "/me/player/next"), "previous": ("POST", "/me/player/previous")}
NO_DEVICE = "Spotify has no active device; use spotify_transfer to pick one (spotify_devices lists them) or pass a device"
_cache = {"access": None, "exp": 0.0}


def _env_file():
    return Path(os.environ.get("SPOTIFY_ENV_FILE") or Path.home() / ".config" / "secrets" / "spotify.env")


def _token_file():
    return Path(os.environ.get("SPOTIFY_TOKEN_FILE") or Path.home() / ".config" / "secrets" / "spotify-token.json")


def _tool_errors(fn):
    """Turn any network exception into a ToolError, so the phone gets an isError result, not a dropped request."""
    @functools.wraps(fn)
    def wrapper(*a, **k):
        try:
            return fn(*a, **k)
        except ToolError:
            raise
        except Exception as e:
            raise ToolError(f"Spotify {fn.__name__} failed: {e.__class__.__name__}: {e}")
    return wrapper


def _http(method, url, headers=None, data=None):
    """One HTTP call → (status, body bytes). The only place the network is touched, so tests replace it."""
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def _client():
    path = _env_file()
    try:
        text = path.read_text()
    except OSError:
        raise ToolError(f"Spotify is not set up: create {path} with SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET lines "
                        f"(from a Spotify developer app), then run `{LOGIN}`")
    vals = {}
    for line in text.splitlines():
        k, sep, v = line.partition("=")
        if sep:
            vals[k.strip()] = v.strip().strip("'\"")
    if not vals.get("SPOTIFY_CLIENT_ID") or not vals.get("SPOTIFY_CLIENT_SECRET"):
        raise ToolError(f"{path} needs SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET lines; then run `{LOGIN}`")
    return vals["SPOTIFY_CLIENT_ID"], vals["SPOTIFY_CLIENT_SECRET"]


def _basic(cid, secret):
    return {"Authorization": "Basic " + base64.b64encode(f"{cid}:{secret}".encode()).decode(),
            "Content-Type": "application/x-www-form-urlencoded"}


def _token_call(form):
    cid, secret = _client()
    status, body = _http("POST", TOKEN_URL, _basic(cid, secret), urllib.parse.urlencode(form).encode())
    try:
        data = json.loads(body or b"{}")
    except ValueError:
        data = {}
    return status, data


def _save_token(refresh):
    p = _token_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"refresh_token": refresh}, f)
    os.chmod(p, 0o600)


def _refresh():
    _client()  # the env file is checked first, so a missing one names the env file
    try:
        refresh = json.loads(_token_file().read_text())["refresh_token"]
    except (OSError, ValueError, KeyError, TypeError):
        raise ToolError(f"Spotify is not logged in; run `{LOGIN}` on the Mac")
    status, data = _token_call({"grant_type": "refresh_token", "refresh_token": refresh})
    if status != 200 or not data.get("access_token"):
        _cache["access"] = None
        raise ToolError(f"Spotify refused the saved login (HTTP {status}); log in again with `{LOGIN}`")
    _cache["access"] = data["access_token"]
    _cache["exp"] = time.time() + float(data.get("expires_in") or 3600)
    if data.get("refresh_token") and data["refresh_token"] != refresh:
        _save_token(data["refresh_token"])


def _access():
    if not _cache["access"] or time.time() >= _cache["exp"] - 60:
        _refresh()
    return _cache["access"]


def _api(method, path, params=None, body=None):
    """A Web API call → (status, parsed JSON or None). Refreshes the token once on a 401."""
    url = API + path
    if params:
        url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    data = json.dumps(body).encode() if body is not None else None
    for attempt in (0, 1):
        headers = {"Authorization": "Bearer " + _access()}
        if data is not None:
            headers["Content-Type"] = "application/json"
        status, raw = _http(method, url, headers, data)
        if status == 401 and attempt == 0:
            _cache["access"] = None
            continue
        break
    try:
        parsed = json.loads(raw) if raw else None
    except ValueError:
        parsed = None
    if status == 404 and path.startswith("/me/player"):
        raise ToolError(NO_DEVICE)
    if status >= 400:
        msg = ((parsed or {}).get("error") or {}).get("message") if isinstance(parsed, dict) else None
        if status == 403 and "premium" in (msg or "").lower():
            msg = "Spotify Premium is required"
        raise ToolError(f"Spotify {method} {path} failed (HTTP {status}){': ' + msg if msg else ''}")
    return status, parsed


def _device_id(device):
    """The id of the device matching the name, or None when no device is asked for."""
    if device in (None, ""):
        return None
    found = (_api("GET", "/me/player/devices")[1] or {}).get("devices") or []
    name = _pick(device, list(dict.fromkeys(d.get("name", "") for d in found)), "device")
    same = [d for d in found if d.get("name", "") == name]
    if len(same) > 1:
        raise ToolError(f"more than one device is named {name!r} ({', '.join(str(d.get('type')) for d in same)}); "
                        "rename one in Spotify so the name is distinct")
    return same[0].get("id")


@_tool_errors
def devices():
    out = []
    for d in (_api("GET", "/me/player/devices")[1] or {}).get("devices") or []:
        out.append({"name": d.get("name"), "type": d.get("type"), "active": bool(d.get("is_active")),
                    "volume": d.get("volume_percent")})
    return out


def _direct_uri(query):
    q = query.strip()
    if q.startswith("spotify:"):
        return q
    m = re.match(r"https?://open\.spotify\.com/(?:intl-[a-z]+/)?(track|album|playlist|artist)/([A-Za-z0-9]+)", q)
    return f"spotify:{m.group(1)}:{m.group(2)}" if m else None


def _own_playlist(query):
    """Trevor's own and followed playlist matching query by _pick's rules → (uri, name), or None when none matches."""
    found, offset = [], 0
    while True:
        try:
            _, page = _api("GET", "/me/playlists", {"limit": 50, "offset": offset})
        except ToolError as e:
            if "(HTTP 403)" not in str(e):
                raise
            raise ToolError(f"Spotify would not list your playlists ({e}); log in again with `{LOGIN}` to allow it")
        items = (page or {}).get("items") or []
        found += [p for p in items if p and p.get("name") and p.get("uri")]
        if not items or not (page or {}).get("next"):
            break
        offset += 50
    try:
        name = _pick(query, list(dict.fromkeys(p["name"] for p in found)), "playlist")
    except ToolError as e:
        if str(e).startswith("no playlist "):
            return None
        raise
    return next(p["uri"] for p in found if p["name"] == name), name


def _shuffle_call(on, did):
    _api("PUT", "/me/player/shuffle", {"state": "true" if on else "false", "device_id": did})


@_tool_errors
def play(query, kind=None, device=None, shuffle=None):
    if shuffle is not None and not isinstance(shuffle, bool):
        raise ToolError("shuffle must be true or false")
    query = str(query or "").strip()
    if not query:
        raise ToolError("query is required: search text, a spotify: URI or an open.spotify.com link")
    kind = kind or "track"
    if kind not in KINDS:
        raise ToolError(f"kind must be one of {', '.join(KINDS)}")
    did = _device_id(device)
    uri = _direct_uri(query)
    label = query
    own = None if uri or kind != "playlist" else _own_playlist(query)
    if own:
        uri, label = own
    elif not uri:
        _, found = _api("GET", "/search", {"q": query, "type": kind, "limit": 1})
        items = [i for i in ((found or {}).get(kind + "s") or {}).get("items") or [] if i]
        if not items:
            raise ToolError(f"no Spotify {kind} found for {query!r}")
        uri, label = items[0]["uri"], items[0].get("name") or query
        if kind == "track" and items[0].get("artists"):
            label += " by " + items[0]["artists"][0].get("name", "")
        if kind == "playlist":
            label += " (a public search result, not one of your playlists)"
    body = {"uris": [uri]} if uri.startswith("spotify:track:") else {"context_uri": uri}
    missed = None
    if shuffle is not None:
        try:
            _shuffle_call(shuffle, did)
        except ToolError as e:  # an idle device takes no shuffle until playback starts; send it again after play
            missed = e
    _api("PUT", "/me/player/play", {"device_id": did}, body)
    done = f"Playing {label}" + (f" on {device}" if device else "")
    if missed:
        try:
            _shuffle_call(shuffle, did)
        except ToolError as e:
            return f"{done}, but shuffle did not change: {e}"
    if shuffle is None:
        return done + "."
    return done + (". Shuffle on." if shuffle else ". Shuffle off.")


@_tool_errors
def shuffle(on, device=None):
    if not isinstance(on, bool):
        raise ToolError("on must be true or false")
    _shuffle_call(on, _device_id(device))
    return "Shuffle on." if on else "Shuffle off."


@_tool_errors
def transfer(device):
    did = _device_id(device)
    if not did:
        raise ToolError("device is required; spotify_devices lists them")
    _api("PUT", "/me/player", None, {"device_ids": [did], "play": True})
    return f"Moved playback to {device}."


@_tool_errors
def transport(action, device=None):
    if action not in TRANSPORT:
        raise ToolError(f"action must be one of {', '.join(TRANSPORT)}")
    method, path = TRANSPORT[action]
    _api(method, path, {"device_id": _device_id(device)})
    return f"{action} sent."


@_tool_errors
def set_volume(level, device=None):
    if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= 100:
        raise ToolError("level must be a whole number from 0 to 100")
    _api("PUT", "/me/player/volume", {"volume_percent": level, "device_id": _device_id(device)})
    return {"volume": level}


def _current():
    status, data = _api("GET", "/me/player")
    if status == 204 or not data or not data.get("item"):
        return None
    return data


def _saved(track_id):
    """(saved, None) from /me/library/contains, or (None, reason) when the check cannot tell."""
    try:
        _, data = _api("GET", "/me/library/contains", {"uris": "spotify:track:" + track_id})
    except ToolError as e:
        msg = str(e)
        if "HTTP 403" in msg:
            msg += f"; log in again to grant the library-read scope: {LOGIN}"
        return None, msg
    except Exception as e:  # network errors must not hide the track details
        return None, f"saved check failed: {e}"
    if not isinstance(data, list) or not data or not isinstance(data[0], bool):
        return None, "saved check failed: Spotify did not return a true/false answer"
    return data[0], None


@_tool_errors
def now_playing():
    d = _current()
    if not d:
        return "Nothing is playing"
    it = d["item"]
    saved, saved_error = None, None
    if it.get("id") and it.get("type", "track") == "track":
        saved, saved_error = _saved(it["id"])
    out = {"track": it.get("name"), "artists": ", ".join(a.get("name", "") for a in it.get("artists") or []),
            "album": (it.get("album") or {}).get("name"), "device": (d.get("device") or {}).get("name"),
            "playing": bool(d.get("is_playing")), "progress_seconds": int((d.get("progress_ms") or 0) / 1000),
            "duration_seconds": int((it.get("duration_ms") or 0) / 1000), "saved": saved}
    if saved_error:
        out["saved_error"] = saved_error
    return out


@_tool_errors
def save_current():
    d = _current()
    if not d or not d["item"].get("id") or d["item"].get("type", "track") != "track":
        raise ToolError("Nothing is playing that can be saved; nothing was saved")
    _api("PUT", "/me/library", {"uris": "spotify:track:" + d["item"]["id"]})
    return f"Saved {d['item'].get('name')} to your library."


def login(port=PORT, ready=None, timeout=300, open_browser=True):
    """One-time OAuth authorization-code flow; saves the refresh token (mode 600). Prints the authorize URL only."""
    cid, secret = _client()
    redirect = f"http://127.0.0.1:{port}/callback"
    state = _secrets.token_urlsafe(16)
    url = AUTHORIZE + "?" + urllib.parse.urlencode({"client_id": cid, "response_type": "code", "redirect_uri": redirect,
                                                   "scope": SCOPES, "state": state})
    got = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            q = urllib.parse.parse_qs(u.query)
            if u.path != "/callback":
                self.send_response(404)
                self.end_headers()
                return
            ok = q.get("state", [None])[0] == state and bool(q.get("code"))
            got["code" if ok else "error"] = q["code"][0] if ok else (
                "state does not match" if q.get("state", [None])[0] != state else q.get("error", ["no code"])[0])
            body = (b"Spotify login saved. You can close this tab." if ok else b"Spotify login rejected.")
            self.send_response(200 if ok else 400)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = HTTPServer(("127.0.0.1", port), Handler)
    server.timeout = timeout
    try:
        print("Open this URL to approve Spotify access:\n" + url, flush=True)
        if ready:
            ready(url)
        if open_browser:
            webbrowser.open(url)
        deadline = time.time() + timeout
        while not got and time.time() < deadline:
            server.handle_request()
    finally:
        server.server_close()
    if "code" not in got:
        raise ToolError("Spotify login failed: " + got.get("error", "timed out waiting for the browser"))
    status, data = _token_call({"grant_type": "authorization_code", "code": got["code"], "redirect_uri": redirect})
    if status != 200 or not data.get("refresh_token"):
        raise ToolError(f"Spotify would not exchange the login code (HTTP {status}); check the app's redirect URI is {redirect}")
    _save_token(data["refresh_token"])
    return f"Saved the Spotify login to {_token_file()}."


if __name__ == "__main__":
    if sys.argv[1:] != ["login"]:
        sys.exit("usage: spotify.py login")
    try:
        print(login())
    except ToolError as e:
        sys.exit(str(e))
