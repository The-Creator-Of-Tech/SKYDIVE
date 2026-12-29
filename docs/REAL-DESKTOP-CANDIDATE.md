# Aero Workbench 0.3 — real selected desktop task candidate

This independent Windows product is a scoped real-desktop agent, not OpenAI
Skydive and not a claim of full parity. It replaces the old practice workspace
as the primary UI and the Windows installer no longer bundles the practice
workspace executable. The previous 0.2 verified pilot remains a separate
historical baseline. Only exact passing native and packaged test results
constitute evidence for this candidate.

## Use
1. Configure **your own** Gemini key in Settings (process memory only).
2. Use the explicit isolated Chrome launch (signed installed Chrome, fresh
   temporary profile, no personal profile) or manually open a fresh blank
   English Notepad, then select its exact verified window.
3. Capture a local preview and manually foreground the selected app within
   eight seconds. Selection and capture alone send nothing to a provider.
4. Enter a task in the compact floating bar. For Chrome review the exact
   public Google query; for Notepad review exact literal draft and optional
   new local .txt destination. Authorize the whole bounded task and remote
   selected-app frame transfer once.
5. The planner sees approved actual app captures; an independent local broker
   checks target, fresh frame, typed semantic action and exact scope before
   every actual native input. It then obtains actual post-action state.
   One task has at most 12 actions / 120 seconds, no arbitrary buttons, paths,
   URLs, shell, login, payments, messages, downloads or unrelated apps.
6. Stop from the floating bar or **Ctrl+Alt+Shift+Esc**. The global shortcut is
   registered independently without key hooks/logging. During the separately
   consented task, a passive activity guard reads only injected-event flags
   to disarm on physical keyboard/mouse activity. It never records key codes,
   text, coordinates or events and never blocks user input. Both registration
   and activity guard must be available; if not,
   autonomous task execution is disabled. On Stop no new input is authorized;
   an already-dispatched OS operation/network request cannot be recalled.
   The UI remains visible while outstanding cleanup completes. The first
   provider image must still match the locally reviewed app semantic state.
7. Voice dictation explicitly records up to five seconds of audio, sends only
   that audio to Gemini and returns editable text. A reviewed explicit
   “open Chrome” intent offers the actual isolated launch; a reviewed
   “open Chrome and search ...” intent retains the query for separate capture
   and task authorization. No arbitrary program launch. Live voice/screen guidance
   is a separate bounded 30-second selected-app session with explicit
   consent; concurrent voice corrections during execution remain a separate
   gate, not a claimed completed feature. Audio activity uses actual PCM RMS.

## Scope and verification
- Chrome public search only: actual verified address field and browser results,
  no arbitrary result-link navigation/forms or personal authenticated profile.
  Opening a relevant result is not established in this first bounded adapter. Results must
  independently verify exact approved Google origin/query. Gemini explanation
  of the observed screenshot is AI output, not a proved fact beyond native
  postconditions.
- Notepad: actual fresh blank document, exact approved literal text, native
  readback. If authorized, actual native Save As to a new verified local path;
  success requires exact resulting tab/document, new file path and independent
  UTF-8 byte/hash verification. No Python shadow-file export substitutes. The exact local path is not
  serialized to the model; a filename may appear in the locally displayed
  post-save image, which is not transmitted to Gemini.
- Live local preview cadence is bounded; provider request and capture workers
  do not queue input. Stale semantic observations force fresh re-planning or
  stop; unexpected focus or app state fails closed. No hidden personal desktop
  capture, raw audio or screen recording files, global shell or keylogger.
- Local task activity history only, no persistent raw screenshot or audio logs.
  Google account quota/charges and free-tier data use depend on your own
  Google project. A working transport test double is not a live API test.

## Public interfaces, not copied product internals
[OpenAI public Skydive help](https://help.openai.com/en/articles/20001745-using-skydive-on-mac-and-windows)
describes the compact controller/voice/text interaction; the floating design
here is original. [Microsoft UI Automation](https://learn.microsoft.com/en-us/windows/win32/winauto/entry-uiauto-win32),
[RegisterHotKey](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-registerhotkey),
[Gemini model](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite)
and [audio input](https://ai.google.dev/gemini-api/docs/audio) are public APIs.
No proprietary Skydive model, assets or code are accessed.

## Evidence boundaries
Portable tests of broker/planner use explicit synthetic adapter/transport
test doubles; they test trust boundaries, not real application acceptance.
Windows native tests must actually exercise compatible apps or report skip
or failure. The installed selftest checks real primary floating GUI,
emergency-shortcut registration/unregistration and no-target refusal,
dependency imports and actual installer/uninstall. It does NOT claim actual
Chrome/Notepad, live Gemini, Hinglish, microphone or physical PC validation.
General unrestricted desktop control, broad app support, exact proprietary
animations/latency, simultaneous voice correction/action and the full earlier
18-case specification are not established merely by this candidate.

For physical compatibility testing only, the advanced panel provides an
explicit **Native Notepad self-check (no AI)**. It requires a selected,
captured fresh blank Notepad, the user's explicit synthetic new local
filename and reviewed fixed test text, global Stop and manual activity guard.
It performs the actual two native operations through the same broker and
verifies actual file hash; no provider or hidden script execution. This
diagnostic is not evidence of live Gemini planning, and portable doubles
testing it are not actual Windows acceptance.
