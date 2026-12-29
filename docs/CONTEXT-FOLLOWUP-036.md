# Verified local context and follow-up task candidate (0.3.6)

This development increment builds on the verified diagnostic v0.3.5 release.
It is not unrestricted desktop automation, full memory or a stable release.

## Actual implemented capabilities

- An independently verified public Chrome result or exact unsaved Notepad
  draft can remain selected locally after its one-task broker stops. The
  actual target object and immutable receipt are retained in memory only.
  No existing user document or arbitrary browser profile is opened. The
  displayed receipt preview is historical until View obtains a fresh verified
  selected-window capture. Screen sharing still requires separate explicit
  consent, and no saved filename-bearing image is transmitted.
- Follow-up “save” or actual speech-linked `save_notepad` proposal requires
  that exact original unsaved draft receipt, issued by the real broker and
  registered one-use in a process-local weak-reference registry. A user
  chooses a new ordinary local .txt output and reviews the exact prior
  draft/path. The new authorization allows one Save As only, no replace,
  no arbitrary model path. Fresh native observation, exact text, path and
  saved byte digest are independently checked. A stale, forged, copied,
  replayed, saved, wrong-target or changed draft fails closed.
- Live function review optionally returns a terminal bounded status to the
  actual matching call using documented NON_BLOCKING function responses.
  Accepted initial status is pending; a later completed status is sent only
  by a controller worker that actually verified native result or exact
  new-app launch. Failed/cancelled states contain no raw reason, document
  text, output path or image. User explicitly consents to this status
  channel. Duplicate/stale/cancelled results never confer authority or claim
  completion. Plain audio and transcript-only setup remain separate.
- Genuine selected-app teaching marker uses independent native popup
  primitives rather than importing retired practice marker code.
  Optional label: exact user-reviewed printable guide text at most 60
  characters, clipped within approved client geometry, marker click-through,
  nonactivating, identity/focus/geometry/semantic/expiry guarded. No mouse or
  keyboard input from the marker.
- Source CLI and regular installer entrypoint are the same active controller.
  Retired practice console remains in an explicitly named historical module
  for its own regression suite; it is not the product UI or installer.
  Active Windows checks, retired native fixtures, and actual external native
  tests are distinct jobs. Full portable discovery still includes all
  cases; historical failures are not hidden or counted as product passes.

## Example bounded user workflow

In reviewed task voice mode, say “Open Notepad and type hello world.”
Review the actual speech-linked proposal and exact local task once.
After a verified unsaved draft result, say “Desktop par save kar do.”
Review the save proposal and choose a new .txt path. The prior verified
receipt allows **one** approved actual Notepad Save As without retyping the
draft. The voice model receives completion status only after native
readback and saved digest are actually verified. If the voice connection
ends naturally after independent local consent, the local task may finish;
the visible result remains authoritative.

Typed exact task and follow-up save also work through the ordinary Controls
entry, without a Gemini planner for the already-known literal task.
User corrections, manual takeover and independent Stop still disarm work.

## Verification boundaries

Actual provider connections and physical native task completion are not
established by portable/mock transport tests. A genuine same-host
normal-integrity external-app test is still required. Remote standard-user
attempts have encountered environment/preflight blockers; accompanying
reports identify the actual stage, not a passed native task. No user
laptop, user credentials, paid resources or weakened native guards.

Still missing: unrestricted dynamic result-link navigation, broad
unfamiliar-app action planning, whole desktop/multiple-monitor shared
perception, persistent sensitive memory, equivalent motion/latency benchmark
and full reference product parity. The historical independent 0.3.5 audit
in this repository does not claim these incremental changes are already
physically verified.

Public continuation protocol:
https://aistudio.google.com/api-reference/generate-content
https://aistudio.google.com/docs/live-api/tools
