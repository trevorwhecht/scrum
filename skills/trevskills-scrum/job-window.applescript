-- argv: a directory, a job id, "raise" or "keep", the job's stored Ghostty terminal id ("" for none), then the command's
-- words. Ghostty tab names are read only and it has no busy flag, so serve.py stores the terminal id this script prints.
-- The command ends in `&& exit`, so a finished session closes its terminal: a stored id that still names a terminal is a
-- running job, which is focused and never run again ("focused <id>"). Otherwise a new window types the command into the
-- login shell in that directory ("opened <id>").
-- "keep" never activates Ghostty or raises a window, so it opens behind the app Trevor is typing in (2026-11-10);
-- "raise" (Trevor's own click) focuses the terminal and activates Ghostty.
-- Keep mode first reuses a free chat pane (a cleared claude chat auto-clear.py marked, listed by `serve.py --free-panes`):
-- it skips Ghostty's focused terminal while Ghostty is frontmost, takes the pane, sends Ctrl+C twice, waits for claude to
-- exit, then types the command (no `&& exit`, so the pane returns to a shell and then to a fresh claude chat: "reused <id>").
-- With no free pane a new window opens and focus goes back to the terminal that was focused before.
-- The pane loop has a 10 s budget from script start (run_terminal times out at 15 s): no new pane and no further waiting once
-- it is spent, and the loop stops after the first pane that fails, so the new-window code below is always reached.
-- Each word is shell-quoted, as in serve.py's NEW_WINDOW_SCRIPT, so nothing in them runs as shell.
on run argv
  set startedAt to current date
  set budget to 10
  set wanted to item 4 of argv
  set cmd to "cd -- " & quoted form of item 1 of argv
  set sep to " && "
  repeat with a in items 5 thru -1 of argv
    set cmd to cmd & sep & quoted form of (a as text)
    set sep to " "
  end repeat
  set doRaise to item 3 of argv is "raise"
  set serveCmd to "PATH=$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH python3 " & quoted form of ((do shell script "dirname " & quoted form of (POSIX path of (path to me))) & "/serve.py")
  set prevId to ""
  if not doRaise then
    set frontName to ""
    try
      tell application "System Events" to set frontName to name of first application process whose frontmost is true
    end try
    if frontName is "Ghostty" then
      try
        tell application "Ghostty"
          set prevId to (id of focused terminal of selected tab of front window) as text
        end tell
      end try
    end if
  end if
  tell application "Ghostty"
    if wanted is not "" then
      repeat with t in terminals
        if (id of t as text) is wanted then
          if doRaise then my raiseTerm(t)
          return "focused " & wanted
        end if
      end repeat
    end if
    if not doRaise then
      set ttys to {}
      try
        set ttys to paragraphs of (do shell script serveCmd & " --free-panes")
      end try
      set stopLoop to false
      repeat with tty in ttys
        if (current date) - startedAt > budget then exit repeat
        set ttyName to tty as text
        if ttyName is not "" then
          set winTitle to "scrum-free-" & ttyName & "-" & (random number from 1000 to 9999)
          try
            do shell script "printf '\\033]0;%s\\007' " & quoted form of winTitle & " > /dev/" & quoted form of ttyName
            delay 0.3
            set pane to missing value
            repeat with t in terminals
              if (name of t as text) is winTitle and (id of t as text) is not prevId then set pane to t
            end repeat
            if pane is not missing value then
              set paneCwd to do shell script serveCmd & " --take-free-pane " & quoted form of ttyName
              set stopLoop to true
              send key "c" modifiers "control" to pane
              send key "c" modifiers "control" to pane
              set gone to false
              repeat 20 times
                if (current date) - startedAt > budget then exit repeat
                delay 0.5
                if (do shell script "ps -t " & quoted form of ttyName & " -o command= | grep -c claude; true") is "0" then
                  set gone to true
                  exit repeat
                end if
              end repeat
              if gone then
                set tail to ""
                if paneCwd is not "" then set tail to "; cd -- " & quoted form of paneCwd & " && ~/.claude/scripts/claude-pick.py"
                input text cmd & tail & linefeed to pane
                return "reused " & (id of pane as text)
              end if
            end if
          end try
        end if
        if stopLoop then exit repeat
      end repeat
    end if
    set cfg to new surface configuration
    set initial working directory of cfg to item 1 of argv
    set initial input of cfg to cmd & " && exit" & linefeed
    set w to new window with configuration cfg
    set t to focused terminal of selected tab of w
    if doRaise then activate
    if not doRaise and prevId is not "" then
      repeat with p in terminals
        if (id of p as text) is prevId then
          focus p
          exit repeat
        end if
      end repeat
    end if
    return "opened " & (id of t as text)
  end tell
end run

on raiseTerm(t)
  tell application "Ghostty"
    focus t
    activate
  end tell
end raiseTerm
