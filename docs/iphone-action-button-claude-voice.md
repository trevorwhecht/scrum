# iPhone Action button: speak a note into a new Claude chat

**Shortcut: `Claude Voice Note`. Status: Not tried on a phone yet.**

It takes your words on one press, but it cannot put them in the chat by itself. **One press is not possible** with anything the sources show: you still paste and send.

What one press does:
1. iOS dictation opens (speech to text, not Claude's voice mode). Speak your note.
2. If there are words, they are copied to the clipboard and `https://claude.ai/new` is opened, which should bring up the Claude app on a new chat.
3. If you cancel or say nothing, nothing is copied or opened and no chat starts, so it costs no usage.

The taps left after that:
1. Touch and hold the message box (tap it first if the keyboard is not up).
2. Tap **Paste**.
3. Tap the send arrow.

## Set it up (iPhone, iOS 18 or later)
1. Open the Shortcuts app and check `Claude Voice Note` is there. It was added on the Mac, and iCloud Shortcuts sync should carry it over.
2. Settings, **Action Button**, swipe to **Shortcut**, tap **Choose a Shortcut**, pick `Claude Voice Note`.
3. Press and hold the Action button, allow any permission prompts, and say a test sentence.

## If it fails
- **No speech to text on the press, or it cuts you off:** open the shortcut and check the first action, **Dictate Text**. Its **Stop Listening** option decides when it stops.
- **The page opens in Safari instead of the app:** replace the last **Open URLs** action with **Open App**, pick Claude, then tap New chat yourself before pasting.
- **Next route to try, to skip the paste:** keep **Copy to Clipboard**. After it, inside the same If, add **URL Encode** on **Dictated Text**, then make **Open URLs** open `https://claude.ai/new?q=` followed by the encoded text. The app should open, but it is not known whether it fills the message box from `q`. If the box is empty, paste as before. If it is filled, you still tap send.
- **Another route to try:** add the **Ask Claude** action in place of the clipboard and URL actions, with **Dictated Text** as its prompt, inside the same If. It is not known whether it saves a chat you can open afterwards. It counts toward usage.
- **Simplest fallback:** Settings, Action Button, swipe to **Controls**, **Choose a Control...**, **Open Claude**. Then start a new chat and tap the microphone.

## Which route, and why
Route used: the iOS **Dictate Text** action first, then clipboard, then a new chat.
- Rejected, a link or action that opens Claude with its own dictation on a new chat: no checked source shows one. The widget's microphone button does it, but no link or action for it is published.
- Rejected, dictate then send the words into a new chat with no tap: it needs either Ask Claude, whose identifier no checked source shows (and which Claude's help says runs without opening the app), or a link that prefills a plain chat on iOS. The candidate link is `https://claude.ai/new?q=...`: the app claims it, but no checked source shows the app reading `q`, or sending the words without a tap. Neither is in the shortcut.

## What was tried
None of these was run on an iPhone.

| Route | Source or command checked | What it showed | Date |
|---|---|---|---|
| Plain chat `claude://` link | [Help 14898120](https://support.claude.com/en/articles/14898120-open-the-claude-mobile-app-with-a-link); `grep -aoE 'claude://claude\.ai/new[?a-z_=&]*' /Applications/Claude.app/Contents/Resources/app.asar` | The help page documents mobile `claude://` links for the Code tab only. The Mac desktop app holds `claude://claude.ai/new?surface=chat&source=desktop_action`, which says nothing about iOS. Not tried on a phone. | 2026-12-23 |
| `https://claude.ai/new` | `curl https://claude.ai/.well-known/apple-app-site-association` | The iOS app `Q6L2SF6YDW.com.anthropic.claude` claims `/new`, so it should open the app on a new chat. Not tried on a phone. | 2026-12-23 |
| `https://claude.ai/new?q=...` | Same file | The app claims this too, so it should open the app: rules match in order, and the plain `/new` rule, which matches any query, comes before the rule that excludes queries (`"?": "?*"`). No checked source shows the app reading `q`, so prefill is unproven. A fragment other than `settings*` is excluded. Not tried on a phone. | 2026-12-23 |
| Widget microphone button | [Help 10263469](https://support.claude.com/en/articles/10263469-use-claude-app-intents-shortcuts-and-widgets-on-ios); the association file | Opens the app in dictation mode. No link, control or Shortcuts action for that route is published. Not tried on a phone. | 2026-12-23 |
| "Ask Claude" App Intent | Help 10263469; shortcuts-playground 1.1.0 `toolkit-v63-tool-ids.json`, `APPINTENTS.md`, `THIRD_PARTY_ACTIONS.md`; web searches | Identifier **not found** (the only `AskClaudeIntent` listed, `com.sindresorhus.AI-Actions.AskClaudeIntent`, is another developer's app). Help says it works without opening the Claude app and uses the default model. It does not say whether it saves a chat. Not tried on a phone. | 2026-12-23 |
| **Open Claude** control | [Help 10302511](https://support.claude.com/en/articles/10302511-access-claude-for-ios-on-your-lock-screen-control-center-and-action-button) | Can be put on the Action button and opens the app. No new chat or dictation is mentioned. Not tried on a phone. | 2026-12-23 |

Also seen and not tried on a phone: the app claims `/mobile-client-only/share` (no parameters published), and a widget Claude makes itself can have an Action button control (iOS 26.4 or later, paid plans, [help 18999074](https://support.claude.com/en/articles/18999074-make-your-own-home-screen-widgets-with-claude-for-ios)).

## Mac side
The shortcut is built on the Mac, not on the phone. Its source is [`shortcuts/claude-voice-note.xml`](shortcuts/claude-voice-note.xml). After a change, with the shortcuts-playground plugin's `bin` folder:
1. `validate-shortcut docs/shortcuts/claude-voice-note.xml`
2. `sign-shortcut docs/shortcuts/claude-voice-note.xml --name "Claude Voice Note"`
3. Delete the old `Claude Voice Note` in the Shortcuts app, open the signed `.shortcut` file it printed and click **Add Shortcut**. `shortcuts list` must show the name once.

iCloud sync to the phone cannot be checked from the Mac.
