# Gemini Live reviewed desktop task requests (0.3.4 candidate)

The prior voice-only assistant could talk but could not invoke any task
proposal. This revision actually declares a public Gemini Live
NON_BLOCKING `request_desktop_task` function in the separately consented
**Voice + reviewed spoken tasks (Gemini task requests)** mode. The model can
propose four bounded operations: open fresh Notepad, open isolated Chrome,
literal text in fresh Notepad, or a public Google search. It does not have
a native-input, shell, arbitrary application or general web action tool.

The callback accepts no model-only request. It requires actual recent
provider input transcription following microphone PCM, the current media
lease and matching observed speech revision, supported intent and literal
data grounded in the observed speech. It queues one ephemeral proposal;
a duplicate, unsupported, stale, canceled or unrelated proposal is
rejected. A new genuine input fragment following a proposal resets that
review buffer for the next turn. Input correction and Stop still disarm
the native task lane. Model output/audio is not a command source.

The nonblocking function response reports only `awaiting_user_review` or
`rejected`, with the matching documented call ID/name. No success is
reported to Gemini just because a proposal was queued. The response is
terminal for that function call; the model has no later result channel in
this candidate. Actual verified completion or failure appears in the
controller's current task status and timestamped activity history.
The voice system explicitly explains the distinction.

## User workflow

1. Enter your own valid Gemini key in Settings. Start the reviewed task
   voice profile and authorize input transcription and proposal review.
2. Say, for example, "Open Notepad and type hello world" or "Search Python
   tutorials". An actual recognized speech-linked proposal appears in the
   expanded review area; nothing happens until you click **Review proposed
   task**. If the model does not propose or the literal/intent is uncertain,
   the observed heard text remains available for manual review.
3. Confirm app launch if needed. The new Notepad launcher is the fixed
   Windows system application, not arbitrary executable. It selects only a
   provably new ordinary single blank tab and does not read restored
   documents. If Windows does not expose a verified new blank window,
   manually create/select a fresh blank Notepad. Chrome is an isolated new
   profile, not personal Chrome. After an explicitly approved launch the
   controller may acquire a local preview and open ordinary task scope
   review. No upload or typing before scope authorization.
4. Review exact literal text or public query and authorize the selected
   app. Normal broker/native verification, Stop, physical input revocation,
   no file overwrite, and explicit optional new local .txt Save As still
   apply. Inspect actual current task status, not any spoken claim.

Compatibility voice-only (no transcription/screen/tools) and transcript-only
(no task function) are distinct explicit choices, no silent retry, fallback,
key rotation or subscription. The expanded controller displays Current Live
and Current task separately from timestamped historical entries, including
earlier provider errors. No raw close reason/key/audio/screen logs.

Public Gemini tool protocol: https://aistudio.google.com/docs/live-api/tools#async-function-calling

The provider documentation specifies no normal cancellation event for
NON_BLOCKING calls; local speech, scope and Stop checks independently
invalidate unconsumed proposals. Actual provider function calling, real
Windows Notepad launch/save, and physical concurrent voice+task behavior
remain unverified by portable/mock network test results.
