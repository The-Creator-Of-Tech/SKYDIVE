# Selected ordinary app explorer (0.3.7 candidate)

This is an original, read-only guidance route, not a new desktop action
adapter. The existing reviewed native task scope (Chrome search/Notepad
draft and new Save As) is unchanged.

1. In regular Controls, choose **Explore ordinary app (read-only)**.
2. Choose a listed compatible installed app by executable name and PID.
   Refresh only enumerates verified ordinary metadata. Explicitly review
   local capture consent. Focus the selected app if Windows declines ordinary
   activation.
3. The explorer captures the exact app's foreground client image and bounded
   visible action/structure control names/types/bounds, never arbitrary
   Text/ValuePattern document contents. Inspect the full local image; no
   provider request happens on capture.
4. Ask a bounded question. If the reviewed frame is newer than 30 seconds,
   separately approve transmission of exactly the displayed image,
   control metadata and your question to the configured Gemini endpoint.
   No file path, title, PID, HWND, model tools, native input or fallback.
   Current foreground and identity plus exact last-frame semantic-control
   metadata are checked before transfer and after response. Metadata
   equality does not prove current pixels/text are identical: this is
   an explanation of the reviewed snapshot, not continuous visual awareness.
5. A response may suggest one exact observed control. Approve an optional
   native click-through marker with a short reviewed label, or ring-only.
   No input is generated. It waits for target focus, verifies exact control
   bounds, target identity, foreground/geometry and periodic semantic state,
   expires within 4.5 seconds, and hides on Stop or state/focus change.

Stop revokes local scope, invalidates pending results and clears full preview
dialogs. In-flight OS/network operations cannot be recalled. Unknown ordinary
apps may still render sensitive information despite conservative app exclusions
and bounded UIA password checks: user review and separate remote consent are
mandatory. There is no broad monitor capture, background upload, recording,
document value extraction, arbitrary app action or generalized task execution.

Portable tests use synthetic boundary adapters and actual DTO/protocol checks.
The optional genuine external Paint capture/marker Windows tests need a
compatible normal-integrity interactive desktop; skipped/blocked tests do not
constitute functionality proof. The frozen installed lifecycle verifies the
new regular explorer opens with no selected frame and disabled provider
submission. Actual external app compatibility, Gemini acceptance, actual
physical user guidance and latency remain unverified until corresponding
tests execute successfully.
