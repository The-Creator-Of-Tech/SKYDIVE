# Dynamic general-agent architecture (development checkpoint)

## Independent architecture findings

The previous v0.3.8 candidate has a competent bounded exact-task broker but
the primary native action enum is limited to isolated Chrome query and
Notepad literal typing/Save As. Live tools request only those fixed tasks;
the read-only semantic explorer discovers controls but cannot execute them.
Adding more literal commands would not create a general application-independent
planner or native effect verification.

## New vertical slice

- **AgentSession**: immutable exact selected foreground identity, user
  objective, epoch, issuance time, 120-second TTL, at most eight native
  operations and optional user-selected observable goal. No model creates
  authority.
- **Observation**: selected app identity, immutable fresh revision and bounded
  screenshot, actual visible UIA control role/opaque runtime ID, bounds,
  discovered pattern capabilities, trusted expand/selection/scroll state and
  digest. No document value extraction, background or whole-monitor capture.
- **Planner**: explicit separate Gemini consent, one constrained typed proposal
  using fresh app metadata, screenshot and bounded verified step history,
  never command/script/coordinate authority. Screen text is untrusted data.
- **PolicyBroker**: serial one-step lane, exact selected context and pattern,
  fresh pre-dispatch state, physical-user/cancellation/TTL gates, native
  action only for approved semantic operations, independent postcondition
  from new observation. Pre-dispatch changes permit bounded replanning only;
  uncertain result after actual dispatch stops without retry.
- **Native operation**: actual public Windows UIA ExpandCollapse,
  SelectionItem and Scroll (one verified increment). Restrict to compatible
  verified benign local ordinary app contexts. Unknown labels and effects
  cannot authorize generic Invoke, arbitrary text, filesystem, account, messaging,
  system, network, or arbitrary coordinate input.
- **Explicit exact edit**: a specialized fresh blank Notepad wrapper proves
  selected editor identity and blank state before actual existing native
  literal entry. The same agent planner can propose one edit operation
  against that observed opaque ID only. Exact local user-entered literal
  is held separately, not model-supplied; independent actual post-read
  length and SHA-256 must match before terminal success. No second edit,
  existing document, Save As, arbitrary writable UIA control or post-edit
  provider screenshot.
- **Controller**: actual selected-app preview and visible scoped session,
  one task review and action authorization, same Stop-generation interlock,
  current reviewed Live speech or a genuine reviewed function proposal matching the entire actual transcript can populate the objective; new provider input
  or physical manual action cancels the active native lane. No model voice
  output is task authority. Live audio remains separate; no hidden screen
  transfer or delegated broad action. In-flight OS/provider calls cannot
  be recalled.
- **Completion**: trusted native postcondition proves each action, not
  merely a state digest change. Optional explicit user-selected control
  goal (selected, expanded/collapsed, scroll endpoint) can independently
  prove task completion. Otherwise return verified steps and require
  user review.

## Use

Open regular Controls or Target → **Dynamic selected-app agent**. Select
and locally preview one compatible ordinary app; inspect full screenshot.
Typed goal or **Review spoken goal and start** (actual current transcript,
one explicit task authorization, no automatic dispatch). For fresh blank
Notepad entry, select the separate **Fresh literal editor** row and enter
the exact non-sensitive literal in the local box. The goal and initial
reviewed preview are sent remotely; the separate literal box is not. Optionally choose a concrete verification
target. Approve one selected-app session explicitly. Actual routine in-scope
operations may proceed without per-step clicking. Stop/focus/identity/
activity/scope uncertainty fail closed; no automatic paid provider retry.

The initial scope is deliberately narrow: Paint/Calculator/Notepad when
actual ordinary compatible identity and UIA patterns are supported.
App-independent control discovery and policy/planning use reusable typed
interfaces, but unknown apps remain guide-only. Arbitrary text editing across existing documents/apps, non-routine consequential confirmation, direct multi-app
switching/launching, unrestricted workflow execution and full Skydive parity
are not delivered by this slice. Existing literal Notepad/Chrome adapters
remain separate, not generalized acceptance proof.

Portable tests use real broker/planner/controller methods and explicitly
test-only native/provider boundaries; actual externally selected app tests
require a compatible normal-integrity interactive Windows desktop and
specific native UIA patterns. A successful installed no-target UI lifecycle
does not establish actual native agent execution, model behavior, voice or
performance. Independent blind test variations and remote job results are
separately reported; suite success is never a physical acceptance claim.
