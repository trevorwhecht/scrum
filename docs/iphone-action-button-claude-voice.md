# iPhone Action button: start a fresh Claude chat in one press

Trevor 2026-12-20: he uses claude.ai voice as a hands-free note taker while printing, and long chats burn usage, so he wants a new chat each session from the Action button.
Researched 2026-12-20 from Claude's help center, not tested on a phone (nothing here can run on an iPhone). Needs iOS 18 or later.

## What cannot be automated
Nothing documented starts **voice mode** itself. Claude's iOS help pages list no voice mode action, no Shortcuts action for it and no `claude://` link for it.
The only documented `claude://` routes are for Claude Code (`claude://code`, `claude://code/new`), and none opens a plain chat.
The widget's microphone button opens **dictation mode** (speech to text), which is not voice mode.

## Closest one press options (pick one)

**A. Action button opens Claude (documented, no Shortcut needed).**
1. Settings, Action Button, swipe to **Controls**, tap **Choose a Control...**, pick **Open Claude**.
2. Press and hold the Action button: Claude opens. Then tap New chat and the voice button (two taps).

**B. Shortcut that starts a new chat with a first line (documented intent, new chat guaranteed).**
1. Shortcuts app, tap +, add the action **Ask Claude** (Claude's App Intent).
2. Set its prompt to `add to my print notes`.
3. Name it `Print notes`.
4. Settings, Action Button, swipe to **Shortcut**, choose `Print notes`.
5. Press and hold: Claude gets a new chat that starts with that line, then tap the voice button to keep going by voice.
Caveats: the intent sends that line, so it counts toward usage and uses the app's default model; it needs the Claude app's default model chosen.

**C. Home Screen or Lock Screen widget.** The Claude widget has a Chat button (new chat) and a Microphone button (dictation). Not the Action button, but one tap from the Lock Screen.

## Recommendation
Use A for the least setup, B if every session should start with the "add to my print notes" line. Neither reaches voice mode in one press; the voice button is one tap after.
To check on the phone: open the Shortcuts app and search Claude actions; if a voice or new chat action shows up there that this research missed, use it in place of Ask Claude in B.

## Mac side
No Mac piece helps: AppleScript does not run on iPhone, and the Shortcut is built on the phone (or synced by iCloud, which needs nothing from us).

## Sources
- https://support.claude.com/en/articles/10302511-access-claude-for-ios-on-your-lock-screen-control-center-and-action-button
- https://support.claude.com/en/articles/10263469-use-claude-app-intents-shortcuts-and-widgets-on-ios
- https://support.claude.com/en/articles/14898120-open-the-claude-mobile-app-with-a-link
