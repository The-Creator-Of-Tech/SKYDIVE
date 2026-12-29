# Windows concurrent media/action candidate (0.3.2)

This isolated branch extends the verified 0.3.1 standalone audio diagnostic.
It is not a released replacement and is not a claim of full Skydive parity.

## Actual implementation

- Independent Gemini Live microphone/playback worker and bounded selected-app
  native task worker. Audio-only does not require a screen or supported app.
  Explicit separate consent enables input transcription for review and permits
  app-only frames for an attached screen and a subsequently authorized task in
  that exact app. Each task still requires its own explicit authorization.
- Optional selected-window stream uses actual native captures, one frame per
  second or less, foreground/identity and semantic-state validation. No whole
  monitor upload, unrelated app, background capture, or raw frame history.
  On a matching task with separately renewed Live screen consent, the independent vision lane stops and only actual
  verified recent broker frames are eligible. The audio lane remains active
  on screen pause. A one-use generation token is rechecked immediately before
  each actual WebSocket video send; stale queued images are dropped. No
  filename-bearing saved document frame is sent.
- Only documented Gemini provider input transcription after microphone PCM
  transmission is a correction signal. It cancels the active broker, never
  executes model speech or inferred commands. It is not guaranteed immediate
  acoustic onset (echo/ambient speech can also trigger cancellation).
  Actual fragments are held in memory, shown for review. The explicit Review heard task button copies
  exact text and opens the normal scope authorization flow. No automatic
  submission, inferred final transcript or new task permission.
- Stop/hotkey cancels both lanes; physical input cancels action independently.
  One native action lane, one global native capture callback slot, stale
  generations discarded, existing native identity/path/verification guards.
  In-flight OS or already-transmitted network operations cannot be recalled.
- No proprietary source or assets, no automatic fallback or quota bypass.
  Same public Gemini Live model, explicit session caps and diagnostic stages.

## Verification limits

Linux tests verify the controller's actual coordination code with mocked
hardware boundaries; provider protocol tests use synthetic PCM and mock
network, not Google account/live hardware. Hosted Windows can prove package
lifecycle only where actual apps and non-elevated desktop are supported.
Physical microphone/playback, actual concurrent Gemini + native task,
latency, Chrome/modern Notepad end-to-end and actual marker remain unverified.
Full monitor remote capture is intentionally omitted because reliable
third-party sensitive-window exclusion cannot be assured. Changing
read-only world state pauses the stream; a matching explicitly authorized
task can supply current verified frames, otherwise select/review again.
No automatic arbitrary application execution or cross-app control.
