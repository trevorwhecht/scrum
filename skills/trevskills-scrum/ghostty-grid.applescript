-- argv: 4 groups of a directory and one command line (already shell-quoted by serve.py osa_grid; "" for a plain login
-- shell), for the panes top-left, top-right, bottom-left, bottom-right. Opens one Ghostty window split 2x2; each pane
-- starts in its directory and types its line into the login shell. Prints "ok <n>" for each pane n it opened, one per
-- line, so serve.py drops a closed chat only once its pane exists. Never activates Ghostty (2026-11-10).
on run argv
  set done to {}
  tell application "Ghostty"
    set w to new window with configuration (my paneConfig(item 1 of argv, item 2 of argv))
    set p1 to focused terminal of selected tab of w
    set end of done to "ok 1"
    set p2 to missing value
    try
      set p2 to split p1 direction right with configuration (my paneConfig(item 3 of argv, item 4 of argv))
      set end of done to "ok 2"
    end try
    set p3 to missing value
    try
      set p3 to split p1 direction down with configuration (my paneConfig(item 5 of argv, item 6 of argv))
      set end of done to "ok 3"
    end try
    try
      if p2 is not missing value then
        split p2 direction down with configuration (my paneConfig(item 7 of argv, item 8 of argv))
      else
        split p3 direction right with configuration (my paneConfig(item 7 of argv, item 8 of argv))
      end if
      set end of done to "ok 4"
    end try
  end tell
  set AppleScript's text item delimiters to linefeed
  return done as text
end run

on paneConfig(dir, cmdLine)
  tell application "Ghostty"
    set cfg to new surface configuration
    set initial working directory of cfg to dir
    if cmdLine is not "" then set initial input of cfg to cmdLine & linefeed
  end tell
  return cfg
end paneConfig
