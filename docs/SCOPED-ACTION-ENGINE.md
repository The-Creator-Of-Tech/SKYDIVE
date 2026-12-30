# Scoped desktop action engine — development checkpoint

This architecture is a reusable hybrid: documented Gemini Live Bidi speech
with local deliberate-capture and review gates, separate structured multimodal
single-step Gemini planner, and independent native policy/verification. It is
not the original proprietary Skydive product and does not claim full parity.

## Authority and action loop

1. Explicit local app selection, native ordinary identity/foreground checks,
   per-window full local preview, bounded app set (1–4), one user objective,
   one shared finite budget/expiry, and explicit consent to selected-app
   provider sharing. No model grants permissions or requests hidden windows.
2. Local `AgentTaskRouter` activates only one approved exact window at a time
   using normal Win32 activation. No foreground tricks, keyboard emulation or
   fallback on denial. It verifies exact source/target identity and resulting
   foreground, and validates that first fresh image matches approved preview.
3. Structured model proposal uses fresh observed UIA controls and opaque local
   app/control IDs. The model sees current approved foreground content and
   verified receipts, not an unconstrained OS API. UI text is untrusted data.
4. Independent `PolicyBroker` validates scope, observed pattern, roles, exact
   action, target, fresh state, physical human activity, expiry and Stop.
   One action in flight; stale pre-dispatch changes allow bounded replanning.
5. Known ordinary focus/scroll/expand/collapse/tab selection may be routine.
   Stateful controls and exact pointer movement/left-click require local
   action-time review. Unfamiliar ordinary app mutation is an explicit opt-in
   structural subset only; **every** native operation requires human review.
   Unknown effects are not assumed benign, and arbitrary clicks are rejected.
6. Human review uses exact fresh local image and control outline. Native lane
   is paused while the local dialog is open; emergency Stop/voice/generation
   remain independently active. Re-arm physical user guard, verify exact app
   focus and fresh semantic/pixel equality before dispatch. Stale, declined,
   expired or changed approval cannot execute an operation.
7. Native operation must report independently verified trusted state change
   (or actual verified in-scope foreground activation). A timeout or uncertain
   post-dispatch effect stops; no blind retries. User physical input, new voice
   revision, emergency Stop, provider loss, or revoked scope stop future work.
8. Only a locally specified observable final goal or exact authorized blank
   editor literal readback can yield verified completion. Model `done`, working
   notes, draft, guide, or changed pixels are never proof of objective success.

## Action inventory

| Operation | Implemented boundary | Real external acceptance |
|---|---|---|
| Focus, scroll (horizontal/vertical), expand/collapse, tab selection | Native UIA pattern/state, same exact ordinary window | Blocked/unverified |
| List/radio select and checkbox toggle | Verified known ordinary pattern, action-time local review | Blocked/unverified |
| Mouse movement and single left-click | Exact current observed control center, real UIA hit proof, separately reviewed stateful control, verified postcondition | Primitive fixture and hosted evidence separately reported; external blocked/unverified |
| Bounded wait | Trusted visible state-change, cancellable four short observations, no native input | Portable boundary only |
| Existing app switching | One ordinary Win32 activation among locally reviewed existing window grants, no fallback, global budget | Portable boundary; actual external switching unverified |
| Local information transfer | Optional bounded unverified working notes and local draft preview, separately reviewed fresh blank editor literal, exact readback hash | Portable boundary; real Gemini/native blocked |
| Unknown ordinary app structural navigation | Explicit local opt-in; immutable every-action review requirement, same process/path/integrity/sensitive-control checks | Implemented but external unverified |
| Actual text entry | Exact separately authorized fresh blank Notepad literal, one write/no post-edit upload | Existing specialized native adapter, actual modern Notepad unavailable remotely |
| App launch and Save As | Existing separate exact Chrome/Notepad local-reviewed adapters, no generalized launch/Save As | Blocked in current remote setup |
| General unknown button click, right/double-click, drag, arbitrary shortcuts/typing/text selection, filesystem or existing document mutation, arbitrary browser navigation | Missing from scoped dynamic engine | Not accepted |

## Voice

Current raw Bidi input-transcription text is not documented as guaranteed
speaker-authenticated or final. Early documented voice activity/interim/
interrupted events conservatively revoke stale review and disarm native work.
Deliberate hold mode is separate explicit consent, manual VAD start/audio/end,
no idle PCM upload or playback-overlap authority. Provider input text must have
matching documented audio offsets; missing/late/replayed offsets and late
fragments after a claim invalidate the exact command. The local user review is
still mandatory for the objective, and the model only proposes. This is **not**
full natural continuous voice-to-action. Actual provider/microphone/key absent;
no live provider or audio claim based on synthetic transport tests.

Official provider references: https://aistudio.google.com/docs/live-api and
https://aistudio.google.com/docs/live-api/tools and
https://aistudio.google.com/api-reference/live . No paid fallback.

## Windows failures and verification limits

The exact previous remote f96730a external Chrome log in run 52669986407
explicitly refused the isolated Chrome process because integrity was elevated;
the generic blank-window failure happened *before* any blank inspection. New
source checks the host ordinary token before spawning or profile creation and
retains independent child/window validation. No UAC guard weakening. Original
external tests are retained. Actual modern Notepad and normal-integrity
external app targets were unavailable on hosted machines. Windows 11 ARM
metadata and disposable standard-user routes previously exhausted; no retries
or user's laptop use.

The historical legacy overlay's earlier generic worker failure did not reveal
its exact stage. Native popup implementations now use one shared verified
show/topmost/noactivate primitive with exact geometry, style, foreground and
hit-test checks and sanitized stage-specific diagnostics; the legacy tests
remain actual required tests. Actual test-owned Windows native UIA/checkbox/
physical click and popup fixtures are **primitive** evidence only, not external
user app or full product acceptance. Hosted evidence must confirm outcome.

Independent unseen task and actual CI job results are reported separately. Do
not treat portable tests, synthetic provider transport, owned fixture primitives,
installer lifecycle or successful artifact generation as full external task
completion. Actual Live, cross-app goal, dynamic unfamiliar application,
physical user takeover and extended stability/performance acceptance remain
unverified or blocked until compatible environments/credentials are available.

### Independent pre-publication cancellation finding

Independent QA reproduced a provider tool-cancellation race in the first local
frozen snapshot: cancellation after final local confirmation but before action
lease creation could lose the exact call ID. The corrected controller pins the
exact proposal call and voice revision during review and atomically binds the
call to the action lease under the cancellation lock. A cancellation before
start, between lease binding and worker start, or during the bound action
revokes the lease; stale work cannot dispatch. Deterministic controller
regression tests use an instrumented worker boundary, not real desktop input.
The first snapshot was not published as a branch or installable release.

### First published development candidate: actual hosted Windows finding

Branch commit `481da7fe8545caff5eb38f08a66ae8da4bf8261d` had actual Windows
CI run `52688245431`. Historical legacy owned-window tests passed (30 pass,
3 skipped, including all five previous overlay failures). The active Windows
suite did **not** pass: 368 pass, 17 skipped, 1 failure, 1 error. Independent
external Chrome and guide acceptance still rejected the elevated host token.
The separate owned native checkbox fixture reached verified focus and toggle
but failed at physical click; the generic UIA error did not determine its cause.
The package/installer lifecycle succeeded in run `52688245375`, but that
candidate is not recommended for release while active native tests fail.

The active popup registration traceback exposed a specific shared ctypes
prototype collision: cached DLL attributes allowed separate ctypes structure
classes to overwrite each other's `argtypes`. The corrected binder obtains a
fresh function object per declaration. The pointer hit path now uses the
actual generated `IUIAutomation.ElementFromPoint` argument structure after
verifying its exact signed coordinate layout, rather than assuming a generated
alias. Native click stages and fixture setup report fixed diagnostic labels.
The latter is a candidate correction, not proof of the previous generic error's
root cause. Both changes require a fresh actual Windows run, with the original
assertions retained; no real external app or provider acceptance is implied.

### Exact native keyboard focus traversal (development)

One optional `tab_focus` proposal identifies a visible exact destination control,
with `forward` (Tab) or `backward` (Shift+Tab) and a trusted source control ID.
The operation is offered only when the current sole focus and destination are
ordinary supported structural controls with exact native HWNDs and Windows
`GetNextDlgTabItem` independently proves that destination's native adjacency.
UI Automation enumeration order is not treated as tab order. Unknown apps,
editors, password controls, unrelated/ambiguous windows and unavailable native
adjacency do not gain keyboard authority. The user sees the actual source and
destination in the exact local action review, and must explicitly authorize
that one focused transition. Fresh local identity, foreground, modifiers,
geometry, current focused element and adjacency are checked immediately before
the bounded paired physical key input, with no generic key strings, arbitrary
shortcuts, text, or unsupported fallback. Any uncertain/wrong result stops;
there is no blind retry. The local independent postcondition requires the
source to lose focus and exact destination to gain it without other trusted
semantic/layout changes. Actual owned native fixture evidence is distinguished
from external app or end-to-end provider acceptance. Not all modern UIA controls
provide native HWND tab order; the feature remains unavailable there.
