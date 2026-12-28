#!/usr/bin/env python3
"""PreToolUse hook (Bash), wired into every headless scrum run by board.spawn's --settings JSON (NO_CACHE_TAX).

Job 3130: a text or email to anyone but Trevor goes through Message Helper, never gmail-send.py or imsg-send.sh
(messageManager 487 sent the chat's own words that way). It denies a command that runs `gmail-send.py send`,
`imsg-send.sh` (every mode) or `imsg-send-at.sh`, unless every recipient is Trevor's: notify-to, the first line of
alert-to.txt or SCRUM_NOTIFY_TO (phones on the last 10 digits, emails in any case). A send it cannot parse is denied;
reading, grepping or echoing the scripts and a heredoc body are not sends, but text a shell reads on stdin and a
substitution in an unquoted heredoc run, so both are checked. Every other call exits 0 with no output."""
import json, os, re, sys  # noqa: E401
from pathlib import Path

IMSG, IMSG_AT, GMAIL = "imsg-send.sh", "imsg-send-at.sh", "gmail-send.py"
NAMES = (IMSG, IMSG_AT, GMAIL)
PYTHON = re.compile(r"python[\d.]*")
SHELLS = {"sh", "bash", "zsh", "dash", "source", "."}
KEYWORDS = {"if", "then", "elif", "else", "do", "while", "until", "!", "{", "time", "exec", "command", "builtin",
            "nohup", "setsid", "noglob"}
WRAPPERS = {"env", "time", "timeout", "gtimeout", "nice", "sudo", "xargs", "uv", "caffeinate", "stdbuf", "arch"}
ASSIGN = re.compile(r"([A-Za-z_]\w*)=(.*)", re.S)
REASON = ("send-guard: a job texts or emails only Trevor with gmail-send.py or imsg-send.sh{}. A message to anyone "
          "else goes through Message Helper, run from ~/Developer/repos/python/messageManager: "
          "`uv run python -m message_manager.core.message_helper draft <who> --channel <text|instagram|gmail> "
          "--about \"<facts>\"`, then `message_helper send <id> --person --channel --text --yes` only after Trevor "
          "said yes to those exact words (a reply to a vendor's email needs no yes).")


def lex(s, commands, i=0, stop=""):
    """Append each simple command of shell text `s` to `commands`, substitutions included, as (its words, quotes
    removed and redirects dropped; the texts its pipeline feeds on stdin: heredocs, here-strings, echo and printf),
    from i up to an unmatched `stop`; returns the index after it. ValueError when a quote or substitution stays open."""
    words, word, skip_next, depth, heredocs, fed = [], None, "", 0, [], []

    def end_word():
        nonlocal word, skip_next
        if word is not None:
            if not skip_next:
                words.append(word)
            elif skip_next == "<<<":
                fed.append(word)
            skip_next, word = "", None

    def end_command(piped=False):
        nonlocal words, fed
        end_word()
        if words:
            commands.append((words, fed))
            if words[0] in ("echo", "printf"):
                text = [w for w in words[1:] if not w.startswith(("-", "%"))]
                fed.append(" ".join(text).replace("\\n", "\n"))
            if not piped:
                fed = []  # the next command starts its own pipeline
        words = []

    def substitution(j):
        nonlocal word
        closer = "`" if s[j] == "`" else ")"
        word = (word or "") + "$"
        return lex(s, commands, j + (1 if closer == "`" else 2), closer)

    while i < len(s):
        c = s[i]
        if c == stop and not depth:
            end_command()
            return i + 1
        if c in " \t":
            end_word()
        elif c == "\n":
            end_command()
            for delimiter, quoted, feeds in heredocs:
                body = []
                while i < len(s):
                    j = s.find("\n", i + 1)
                    j = len(s) if j < 0 else j
                    line, i = s[i + 1:j], j
                    if line.strip() == delimiter:
                        break
                    body.append(line)
                body = "\n".join(body)
                feeds.append(body)
                k = 0
                while not quoted and k < len(body):
                    if body[k] == "`" or body.startswith("$(", k):
                        k = lex(body, commands, k + (1 if body[k] == "`" else 2), "`" if body[k] == "`" else ")")
                    else:
                        k += 2 if body[k] == "\\" else 1
            heredocs = []
        elif c == "#" and word is None:
            j = s.find("\n", i)
            i = len(s) if j < 0 else j
            continue
        elif c == "\\":
            if s[i + 1:i + 2] != "\n":
                word = (word or "") + s[i + 1:i + 2]
            i += 1
        elif c == "'":
            j = s.index("'", i + 1)
            word, i = (word or "") + s[i + 1:j], j
        elif c == '"':
            word, i = word or "", i + 1
            while s[i:i + 1] != '"':
                if i >= len(s):
                    raise ValueError("unterminated quote")
                if s[i] == "\\" and s[i + 1:i + 2] in ('"', "\\", "$", "`", "\n"):
                    word, i = word + s[i + 1].replace("\n", ""), i + 2
                elif s[i] == "`" or s.startswith("$(", i):
                    i = substitution(i)
                else:
                    word, i = word + s[i], i + 1
        elif c == "`" or s.startswith("$(", i):
            i = substitution(i)
            continue
        elif c in "<>" or s.startswith("&>", i):
            if word is not None and word.isdigit():
                word = None  # the fd of 2>file
            end_word()
            op = re.compile(r"<<<|<<-?|&>>?|>>|>&|<&|>\||<>|[<>]").match(s, i)[0]
            i += len(op)
            if op in ("<<", "<<-"):
                m = re.compile(r"[ \t]*(['\"]?)(\\?)([\w.-]+)\1").match(s, i)
                if m:
                    heredocs.append((m[3], m[1] or m[2], fed))
                    i = m.end()
            elif s[i:i + 1] != "(":  # <(cmd) is a command, not a file name
                skip_next = op
            continue
        elif c in ";&|()":
            end_command(piped=c == "|" and s[i + 1:i + 2] != "|")
            depth += {"(": 1, ")": -1}.get(c, 0)
        else:
            word = (word or "") + c
        i += 1
    if stop:
        raise ValueError("unterminated substitution")
    end_command()
    return i


def handles():
    """Trevor's own handles: (phones as their last 10 digits, lower-case emails)."""
    state = Path(os.environ.get("SCRUM_REGISTRY") or Path.home() / ".claude" / "trevskills-scrum" / "projects.json").parent
    found = [os.environ.get("SCRUM_NOTIFY_TO") or ""]
    for path in (Path.home() / ".claude" / "trevskills-scrum" / "notify-to",
                 Path(os.environ.get("SCRUM_PULSE") or state / "pulse.log").with_name("alert-to.txt")):
        try:
            found.append(path.read_text(encoding="utf-8").strip().split("\n")[0])
        except (OSError, UnicodeDecodeError):
            pass
    found = [h.strip() for h in found if h.strip()]
    phones = {re.sub(r"\D", "", h)[-10:] for h in found if "@" not in h}
    return {p for p in phones if len(p) == 10}, {h.lower() for h in found if "@" in h}


def is_trevor(recipient, mine):
    phones, emails = mine
    recipient = recipient.strip()
    if "@" in recipient:
        return recipient.lower() in emails
    return bool(re.fullmatch(r"\+?[\d ().-]+", recipient)) and re.sub(r"\D", "", recipient)[-10:] in phones


def recipients(script, args):
    """Who a run of `script` sends to: a list, [] for a run that sends nothing, None when it cannot be told."""
    if script == IMSG:
        while args and args[0] in ("--file", "--link", "--chat"):
            if args[0] == "--chat":
                return None  # a group chat is never Trevor alone
            args = args[1:]
        return args[:1] or None
    if script == IMSG_AT:
        return args[1:2] or None
    sub = next((a for a in args if not a.startswith("-")), "")
    if sub != "send":
        return None if "$" in sub else []
    found, to = [], False
    for k, arg in enumerate(args):
        flag, eq, value = arg.partition("=")
        is_to = len(flag) > 2 and "--to".startswith(flag)
        if not (is_to or len(flag) > 2 and "--cc".startswith(flag)):
            continue
        value = value if eq else (args[k + 1] if k + 1 < len(args) else "")
        to = to or is_to
        for one in value.split(","):
            address = re.search(r"<([^<>]*)>", one)
            found.append(address[1] if address else one)
    return found if to else None


def sends_to_others(command, mine, variables=None, level=0):
    """True when `command` runs a send that is not provably to Trevor alone."""
    if level > 5:
        raise ValueError("nested too deep")
    variables = {} if variables is None else variables
    commands = []
    lex(command, commands)

    def expand(word):
        return re.sub(r"\$\{?([A-Za-z_]\w*)\}?", lambda m: variables.get(m[1], m[0]), word)

    for words, fed in commands:
        piped_args = False
        while words:
            assignment = ASSIGN.fullmatch(words[0])
            if assignment:
                variables[assignment[1]] = expand(assignment[2])
                words = words[1:]
            elif words[0] in KEYWORDS:
                words = words[1:]
            elif os.path.basename(words[0]) in WRAPPERS:
                piped_args = piped_args or os.path.basename(words[0]) == "xargs"
                # its own options and their values are unknown: go on at the first script or interpreter named
                words = next((words[k:] for k in range(1, len(words))
                              if (name := os.path.basename(expand(words[k]))) in NAMES or name in SHELLS
                              or PYTHON.fullmatch(name)), [])
            else:
                break
        if not words:
            continue
        script, args = os.path.basename(expand(words[0])), words[1:]
        if script == "eval":
            if sends_to_others(" ".join(args), mine, variables, level + 1):
                return True
            continue
        if script in SHELLS or PYTHON.fullmatch(script):
            shell, stdin = script in SHELLS, False
            while args and args[0].startswith("-"):
                option, args = args[0], args[1:]
                if shell and not option.startswith("--") and "c" in option:
                    if args and sends_to_others(args[0], mine, variables, level + 1):
                        return True
                    args, fed = [], []
                elif not shell and option in ("-c", "-m"):
                    args = []
                elif option in ("-W", "-X") or shell and re.fullmatch(r"-\w*o", option):
                    args = args[1:]
                stdin = stdin or shell and re.fullmatch(r"-\w*s\w*", option)
            if shell and (stdin or not args or args[0] == "/dev/stdin"):
                if any(sends_to_others(text, mine, variables, level + 1) for text in fed):
                    return True
                continue
            if not args:
                continue
            script, args = os.path.basename(expand(args[0])), args[1:]
        if script not in NAMES:
            continue
        who = recipients(script, args)
        if who is None or (piped_args and who) or not all(is_trevor(r, mine) for r in who):
            return True
    return False


def deny(why=""):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": REASON.format(why)}}


def check(event):
    """The hook output for one PreToolUse event, or None to leave the call alone."""
    command = (event.get("tool_input") or {}).get("command")
    if event.get("tool_name") != "Bash" or not isinstance(command, str):
        return None
    if not any(name in re.sub(r"[\\'\"]", "", command) for name in ("imsg-send", "gmail-send")):
        return None
    try:
        return deny() if sends_to_others(command, handles()) else None
    except Exception:  # a send that cannot be read is never let through
        return deny(", and this command could not be parsed")


def main():
    try:
        out = check(json.load(sys.stdin))
    except Exception:  # an unreadable event never blocks a run
        return
    if out:
        print(json.dumps(out))


if __name__ == "__main__":
    main()
