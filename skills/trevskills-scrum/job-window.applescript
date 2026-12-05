-- argv: a directory, a job id, "raise" or "keep", the job's stored Ghostty terminal id ("" for none), then the command's
-- words. Ghostty tab names are read only and it has no busy flag, so serve.py stores the terminal id this script prints.
-- The command ends in `&& exit`, so a finished session closes its terminal: a stored id that still names a terminal is a
-- running job, which is focused and never run again ("focused <id>"). Otherwise a new window types the command into the
-- login shell in that directory ("opened <id>").
-- "keep" never activates Ghostty or raises a window, so it opens behind the app Trevor is typing in (2026-11-10);
-- "raise" (Trevor's own click) focuses the terminal and activates Ghostty.
-- Each word is shell-quoted, as in serve.py's NEW_WINDOW_SCRIPT, so nothing in them runs as shell.
on run argv
  set wanted to item 4 of argv
  set cmd to "cd -- " & quoted form of item 1 of argv
  set sep to " && "
  repeat with a in items 5 thru -1 of argv
    set cmd to cmd & sep & quoted form of (a as text)
    set sep to " "
  end repeat
  set doRaise to item 3 of argv is "raise"
  tell application "Ghostty"
    if wanted is not "" then
      repeat with t in terminals
        if (id of t as text) is wanted then
          if doRaise then my raiseTerm(t)
          return "focused " & wanted
        end if
      end repeat
    end if
    set cfg to new surface configuration
    set initial working directory of cfg to item 1 of argv
    set initial input of cfg to cmd & " && exit" & linefeed
    set w to new window with configuration cfg
    set t to focused terminal of selected tab of w
    if doRaise then activate
    return "opened " & (id of t as text)
  end tell
end run

on raiseTerm(t)
  tell application "Ghostty"
    focus t
    activate
  end tell
end raiseTerm
