# Aero Workbench — independent SKYDIVE desktop assistant

Original, unaffiliated Windows-first software inspired by publicly documented
desktop-assistance workflows. It is not OpenAI Skydive, a model copy, or a
stable production release. The objective is comparable useful interaction;
current parity and physical verification are incomplete.

## Download and install

**Development candidates:** choose the successful Windows installable candidate for the exact source revision on the [integration branch Actions page](https://github.com/The-Creator-Of-Tech/SKYDIVE/actions?query=branch%3Afeature%2Ffreefall-engine-integration). The previous actual installed/validated bundled-model candidate is [631cfd2 (Windows artifact)](https://github.com/The-Creator-Of-Tech/SKYDIVE/actions/runs/52726929796/artifacts/18231765291). The [v0.3.8 diagnostic prerelease](https://github.com/The-Creator-Of-Tech/SKYDIVE/releases/tag/v0.3.8-diagnostic) is historical.

Download the Windows x64 installer and evidence ZIP from a successful candidate
workflow. It bundles the Python runtime, voice/native dependencies and the
pinned offline English wake model; no manual Python/model setup is needed.
The per-user unsigned development installer is not a signed-publisher or
production-readiness claim. Close earlier Aero instances before installing.

- [Actual hosted installed lifecycle run](https://github.com/The-Creator-Of-Tech/SKYDIVE/actions/runs/52554719303)
- [Separate candidate checks — failed native/legacy gates; portable passed](https://github.com/The-Creator-Of-Tech/SKYDIVE/actions/runs/52554719364)
- [Detailed v0.3.5 actual diagnostic and known limits](docs/LOCAL-VERIFICATION-035.md)
- [Independent reference parity audit: exact v0.3.5 historical snapshot](docs/PARITY-AUDIT-035.md)

## First real local verification (no API key needed)

Open Aero Workbench. The floating bar is the compact interface. Press
**Ctrl+Alt+Shift+O** to expose the normal accessible Controls window, or start
**Aero Workbench Controls** from the Start menu when no instance is running.

Click **Run local Notepad test (no AI)**. Select/launch a provably fresh blank
Notepad, choose a new .txt output file, and approve the exact synthetic
text/app/path once. No preceding Target/View is needed. Actual selected-app
focus, capture, typed draft, native Save As and readback/digest must succeed
before the app reports PASSED. If a native stage fails, record its precise
LOCAL-/NP-/VIEW- diagnostic. The actual file is never created by a hidden
export or shadow write.

For explicit known typed requests such as “Open Notepad and type hello world”
or “Open Chrome and search Python tutorials”, review the exact local scope.
The separate native broker verifies each action. Unknown apps, commands,
credentials, unrelated windows, message sending, payments, overwrite and
unapproved external actions are excluded.

## Deliberate spoken computer-control candidate (development branch)

The new **Control** button in the floating bar arms one finite local grant.
Choose isolated public Chrome and/or a new blank Notepad, exact public HTTPS
hosts, and one absent local .txt output path (or an explicitly selected dedicated
local folder for one named Chrome-summary file), plus explicit provider-sharing
choices. Then use **Hold talk** for each deliberate instruction; ordinary
operations inside that grant do not require a second transcript submission.
The control session uses the existing normal Windows activation, exact native
identity, human-input cancellation, emergency Stop, and independent action
and result checks. Model proposals cannot create their own authority. Deliberate screen questions
(e.g. “Bro, meri screen dekho”, “What is visible?”) use the exact current
already authorized foreground public browser or previously reviewed selected
known ordinary app with separate frame-sharing consent. They do not launch,
focus, click, search, save or perform structural operations. Local Result
shows a bounded, source-qualified model explanation. A generic screen answer
is not automatically retained as a writable document summary. If the exact
foreground/consented source changed, explanation stops rather than exposing
a different frame. Optional **local status voice** is unchecked by default.
If explicitly enabled for this Control grant, only fixed verified-status or
clarification/explanation-ready phrases use an installed Microsoft Windows
English SAPI voice, through the same existing speaker stream. No page/model
text, paths, secrets or receipt text are sent to a speech provider. Mute,
Stop, expired scope or a new Hold cancels pending speech; unmute never replays
an old receipt. Installed voice/audio availability and actual audible output
are not guaranteed; the local Result panel remains authoritative.
The separate legacy Live review workflow is still available.

Optional **hands-free wake-address control** is a separate default-off consent.
The Windows development installer contains the pinned official English
Vosk model and runtime, with locally verified installed files. Source installs
can install the optional runtime (`install.ps1 -Voice`) and separately select
an existing extracted local model from the
[official Vosk model list](https://alphacephei.com/vosk/models).
For example, `vosk-model-small-en-us-0.15` is a 40 MB Apache-2.0 model; the
reviewed official archive SHA256 is
`30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498`
([upstream archive checksum review](https://bugzilla.redhat.com/show_bug.cgi?id=2446523)).
The packaged verified model is preselected but Hands-free is still off by
default. For a source install or local override, choose the ordinary local
extracted folder containing `am` in the Control consent dialog.
No model is automatically downloaded by the running app, and the local model
path is never transmitted. Missing/unsupported models block hands-free mode;
End control and arm the separate Hold mode. The selected model's acoustic
accuracy, accent/language compatibility and wake recognition are not guaranteed.

In a private setting, deliberately begin each finite request with **Cloudy**
or **Aero**, e.g. “Cloudy, open Chrome.” Microphone samples are processed by
local bounded VAD and the offline recognizer. Only completed clips where that
recognizer detects a high-confidence leading wake word are sent to Gemini Live
and the separate independent terminal ASR. Both recognizers must agree on
that exact prefix; the scope receives the remaining exact finalized command.
Unaddressed speech is not uploaded by the default wake-address route and cannot
authorize actions. The separately unchecked, one-use read-only reply slot allows
only six exact English screen questions after an addressed verified Chrome
receipt, within 10 seconds, with fresh physical quiet before and again after
the actual visible countdown acknowledgment. Local whole-phrase confidence and independent terminal
ASR must agree. No wake-free mutation or chained reply is permitted. Nearby
speech may match; this is not speaker authentication.
This is not speaker authentication or guaranteed TV/replay/false-wake immunity.
A new detected local utterance can conservatively cancel old work even if it
later fails wake recognition. Pause mic discards pending local capture and
revokes outstanding authority; pause during a pending upload may end the
session. Stop closes audio. The single speaker/microphone quiet gate rejects
known overlapping/echo playback. Already submitted audio cannot be recalled.
Use Hold mode when acoustic recognition or background privacy is uncertain.

The held audio is sent to Gemini Live and a separate one-shot recognition
request over the exact locally sealed turn. Final recognition must complete
before planning; partial/ambient/model-output speech never acts. The selected
public page frame and bounded visible text are shared only after explicit
frame consent. A model-generated summary is shown locally and identified as
unverified in factual accuracy; actual native/file receipts are authoritative.
Voice output is not a receipt for native work. No paid fallback.

Dynamic browser navigation selects only exact independently observed public
links on preapproved hosts. An exact addressed organic ordinal can open the
matching result only when the current first public Google results page exposes
a fresh complete native accessibility card prefix with positive organic group
markers. Generic link order/geometry/model opinion is **not** rank evidence.
If the native structure or exact selected destination cannot be verified, the read-only Result tab
shows up to six independently observed safe unique approved visible titles in
alphabetical (not result-ranked) order; no link is opened on that fallback. Deliberately speak
the exact title on the current page to request navigation. A deliberately
addressed “Go back” returns only to the exact immediately previous independently
verified public URL in the same session (not arbitrary browser history).
New document saving verifies exact native readback and independently rereads
the actual new file bytes. With a dedicated folder grant, say “Save summary as
learning notes.txt”; the exact literal safe name is locally derived and one new
file is permitted. A different name cannot silently override a preselected file.
A separate default-off **direct summary-file** grant selects one ordinary local
folder, Chrome with frame consent, and no Notepad/editor authority. After a
retained source-bound summary, deliberately say “Save summary directly as
learning notes.txt”. Windows creates one exclusive new UTF-8 file through the
pinned native workspace handle and verifies actual readback; it does not open
Notepad. Generic saves or editor commands never substitute for this mode, and
no name/path is sent to the model. No overwrite or model-chosen output path.
Exact addressed app open/return and
public-search primitives run directly under local scope without another model
planning call. Cross-app return only uses the normal exact two-window scoped
activation; the successfully saved editor is retained for focus only. Unexpected/uncertain effects stop rather than retry silently.

Optional selected-app window-set mode: locally preview and pin one to three
ordinary known-navigation windows, then preview a final window and explicitly
authorize the exact 2–4 member set in Control. The final preview is stable
**Current window**; focus it before commands. With one pin say “Switch to
pinned window”; with multiple pins say “Switch to pinned window 1”, 2 or 3
as listed in the local consent. “Switch to current window” returns to the
original final preview, not whichever app happens to be foreground. Only these
exact already-reviewed identities share the finite action budget; structural
operations and guidance use only the active approved window. Changed preview,
unrelated foreground or Windows activation refusal stops the lane. No generic
launch, arbitrary click, or continuous multi-window sharing.

For a reviewed ordinary app or exact 2–4 member reviewed set, a separate
optional **selected-app summary export** mode is read-only, with an explicitly
chosen local folder and separately checked export-authorized aliases for a set.
Deliberately say “Summarize this visible content” on the active approved alias;
independently verified switching preserves separately retained source summaries.
“Save summary directly as learning notes.txt” exports only the exact active
source after fresh current-state verification. Generic explanations never
become export authority. One new file, no overwrite, no editor, no native app
input besides exact verified set switching; no continuous stream or automatic
multi-source comparison.

Optional **unified reviewed/browser session** grants two independently bounded
lanes in one deliberate voice session: an exact reviewed ordinary app/window
set, and an isolated public Chrome lane. Explicitly consent to both types of
current app frames, the exact hosts, and at most one eligible new-file output
grant. “Switch to browser lane” or “Switch to selected lane” uses a local
one-use transition, not a model permission. For an exact addressed “Open
Chrome”, “Return to Chrome” (when already verified), or literal public
“Search for ...” command from the reviewed lane,
the local authority can route to the already granted browser lane, verify
the transition and run the requested browser action under the very same
sealed turn. A lane with no launched browser is selected without claiming
foreground activation; a subsequent verified launch is separately charged.
An exact addressed “Switch to Paint”, “Return to Calculator” or “Show
Notepad” may identify one uniquely reviewed known app, never launch an
unreviewed window. Duplicate reviewed app names or a reviewed Notepad competing with
an approved editor require clarification; a named target already active may refuse rather than claim a
new focus change. Ambiguous or mixed directives are not automatically planned
across lanes. Switching between existing exact targets requires the normal verified
Windows foreground transition and retained state. One shared
command/action/time budget, revocation and voice revision gate covers both.
Optional hands-free active-lane live frames require additional independent
streaming consent per eligible lane, at most 120 seconds and one shared
frame budget: isolated public Chrome or an exact single ordinary reviewed
nonexport app. Never inactive, editor, multi-window or selected export
frames; no automatic fallback, and no wake-free replies. A selected-source
export grant remains source-bound
and excludes a second browser output; no automatic generic-explanation or
cross-lane transfer is authorized. In the separately consented reviewed-set
summary-export mode, explicitly summarize at least two approved sources
including the current one, then say “Save combined retained summaries directly
as learning notes.txt” to create a single source-labelled local document of
all retained eligible snapshots. No inactive capture, new model request,
semantic comparison, overwrite or automatic export. Inactive content may
have changed; verified file bytes do not verify model-generated facts.
Optional, separately unchecked retained-comparison consent allows an exact
addressed “Compare retained summaries” to send only those approved retained
source IDs and model-generated texts to Gemini together. The result is a
read-only labelled comparison with uncertainty, not current inactive pixels,
verified facts, native action or a new file; the local combined export remains
separate.

For a separately unchecked **bounded public research** grant with isolated
approved Chrome and a dedicated direct-output folder, deliberately address
“Research rainwater collection using three sources and save summary directly
as rain notes.txt”. The default is two sources; explicit two or three are
supported. The literal public topic and safe new filename come from the
sealed utterance, never the planner. The dynamic proposal loop chooses only
current independently grouped approved organic results, validates exact
native destinations, retains model-generated visible-page summaries with
source title/URL, and creates one deterministic new file only after all
required distinct sources verify. It may stop if no safe sources are
available; no arbitrary query expansion, login, external send, unrelated
window actions, model filename, overwrite, or partial file. With an additional
separately unchecked research comparison permission, explicitly request
“Research rainwater collection using three sources and compare them and
recommend one source and save summary directly as rain notes.txt”.
Only the already retained public summary texts, stable source IDs and exact
topic are sent together for one bounded model comparison, uncertainty and
recommendation among those sources (or no reliable choice). The same named
report includes that clearly unverified analysis and original exact
source-labelled text. No raw inactive pixels, native metadata, new action,
additional file or arbitrary recommendation. This is a bounded class of
public research, not unrestricted general autonomy. The separate retained
selected-source comparison remains read-only.

### Optional semantic intent and subject decisions (development candidate)

The control authorization dialog now includes a **default-off** text-only natural
language interpretation option. A deliberately spoken non-exact English, Hindi
or Hinglish objective can be interpreted by a real Gemini structured-response
adapter. The proposal is displayed with the original utterance and exact native
operation; a single local approval binds it to the same existing voice revision
and scope. You do not need to memorize the canonical syntax, but the local
review is retained for model interpretations and no model response grants new
permissions. Exact routine commands still follow their existing automatic path.
Clarifications retain a bounded sequence of prior deliberately spoken user
utterances (up to six) and a versioned, unapproved structured public objective
(topic, constraints, criteria and missing fields) in the current session, not a
hidden screen transcript. Refinements retain prior constraints; explicit
corrections may change topic while retaining others, and a local no-save
correction cancels pending output. A stale, rejected or expired correction does
not revive an older objective. A four-turn free course → Hindi → beginner →
save interaction can remain one draft until final approval. A second, bounded composition path supports one reviewed standalone Chrome
sequence of 2–5 typed operations: optional initial Chrome open, an exact public
search, verified organic ordinal navigation, exact back, visible-page summary,
and optionally one final new direct or Notepad file. The complete sequence is
reviewed once, consumes one original sealed turn, and preflights all required
capabilities and worst-case action budget. Each native step must produce its
own exact verified receipt; navigation invalidates prior summaries, and a
sequence-owned summary source is freshly rechecked before output. A failure,
Stop, source drift or ambiguity stops the remaining steps without automatic
retry. The locally reviewed default filename is available for a final direct
save if missing; Notepad requires an exact named destination. Other multi-app
or structural sequences remain unsupported; no harmless subset is silently
executed. General task execution and multilingual live understanding remain
unverified.

A separately default-off **criteria-based candidate comparison** option extends
compound public research. With two or three verified, approved public result
pages and an explicitly reviewed public topic, criteria and new .txt filename,
the runner retains matching visible text snapshots from each source. Gemini
returns candidate subject identities, criterion cells with exact quote citations,
observed/missing/conflict states, and a recommendation or explicit uncertainty.
The local sink independently checks source membership, exact quote text, request
binding and current frame before creating one new file. Recommendations are model
inference; quote membership does not prove factual truth or semantic entailment.
Distinct approved URLs are not necessarily independent organizations. Hard requirements, soft preferences and exclusions can also be explicitly
represented in the reviewed subject plan as typed predicates (exact/contains/
numeric bounds with an explicit unit). The local eligibility evaluator checks
literal candidate-bound evidence, not the model's inference. A candidate with
violated, unknown or conflicting hard/excluded evidence cannot be recommended;
soft missing/preference mismatches are reported, not silently made mandatory.
Compatibility for older known explicit strict qualifiers fails closed rather
than recommending an ineligible subject. Explicit targeted requirement
replacement/removal/relaxation preserves unrelated criteria; ambiguous,
negated or conditional edits cannot silently erase them. The evaluator supports
bounded explicit facts, not universal natural-language entailment or fact
verification. The older reading-source recommendation remains a separate operation. This subject report
uses secure direct output, not Notepad; it requires explicit raw visible-text
sharing consent, no sensitive public pages, and the local destination review.
If an explicit save request has no named file and an existing dedicated direct
output folder is granted, the assistant may propose a deterministic local leaf
(e.g. Comparison report.txt, with an unoccupied numbered suffix before review).
The exact folder and leaf must be accepted once; no provider transmission of
the local choice, scope expansion, overwrite or alternate-name retry follows.
It is not general automated multi-application execution. While a structured
research objective is incomplete no browser action is dispatched. The bounded
standalone browser sequence above is separate from the multi-source report
executor; multi-source criteria cannot be silently reduced to a single page.

**Status:** this is an implementation candidate, not verified complete
continuous interactive Windows/Gemini acceptance. See
[development evidence and limitations](docs/DELIBERATE-CONTROL.md) and
[actual installed-product acceptance observer / offline language probe](qa/README.md).

## Optional Gemini voice and selected-app guidance

Enter your own key in the local Settings wizard. It remains process-local;
do not paste it into code, chat, screenshots, logs or GitHub. Google's
[Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing) and project
eligibility/quotas apply; no unlimited free claim or paid fallback.

Choose Live:
- **Voice + reviewed spoken tasks (Gemini task requests)** — genuine
  public Gemini Live input audio and nonblocking reviewed function proposals
  for bounded supported tasks, not unrestricted native authority.
- **Voice + transcript only** — diagnostic without model task requests.
- **Voice only — compatibility** — audio-only, no transcription/tools/screen.
- Optional selected-app screen sharing requires explicit local preview
  review; app-only frames are bounded and stop on revoked scope.

Speak an exact supported request, review the heard/model proposal and
authorize the local task scope shown. Routine exact native steps do not
require a separate Gemini planner request or per-click confirmation.
Provider availability and physical task success are not established by
portable tests. Use Settings' **Check configured key access** only for a
single explicit metadata check; HTTP 200 does not prove Live access.

Stop or **Ctrl+Alt+Shift+Esc** disarms further work independently of provider.
Physical user input has priority. In-flight OS/network operations cannot be
recalled. No background recording, broad full-desktop upload or arbitrary
model code. The supported scope is verified isolated Chrome public search,
fresh blank modern Notepad literal text/new-file Save As, and bounded
selected-app preview/guide; not arbitrary apps, unrestricted browsing or
full cross-app autonomous parity.

## Develop from source

Windows 11, standard non-elevated account, Python 3.12 x64:

    .\install.ps1
    .\start.ps1
    # or:
    .\start.ps1 -Controls

Active Live dependencies are installed by default. Optional local Vosk speech
dependencies require `-Voice` and a user-supplied suitable model; the project
does not automatically download one or bypass provider requirements.

The active source entry is `python -m skydive_assist` (add `--controls` for
regular controls), not the retired practice console. The installed package
uses the same active controller. Build packaging locally only if you need
development, or use the verified hosted installer above.

## Testing and evidence

    python -m tests.suite all
    python -m tests.suite active
    python -m tests.suite legacy

All-suite tests, active Windows controller checks, historical fixture checks,
and real external native desktop checks have distinct CI evidence. The
historical practice-only marker and fixture tests remain visible as their own
regression job. They are not shipped user workflows and their known failures
must not be counted as passed active/native functionality. Old documentation
is preserved only in [historical archive](docs/LEGACY-PRACTICE-0.2.md).

Actual native external tests are opt-in on compatible interactive standard-user
Windows desktops using designated synthetic data. Hosted elevated/server or
ARM64 environments can be genuinely blocked. A successful package lifecycle
or mocked/portable test does not prove real provider, microphone, desktop
actions, user task success, performance or parity. See the versioned evidence
and parity reports rather than extrapolating.

This is ongoing independent research and engineering on the dedicated
candidate branch. The default branch is not a claim of completed parity.

## Previous development candidate (0.3.6)

The next isolated source candidate retains actual verified local search
results or an unsaved draft as selected-app context, without retaining any
execution authority. A reviewed follow-up Save As can use a single genuine
one-use prior verified-draft receipt and the exact original target, with a
new user-chosen local .txt path and fresh native revalidation. It cannot
open or overwrite an existing document. The opt-in Live task protocol can
return only a bounded completed/failed/cancelled status tied to the exact
original function call; native completion requires actual verified receipt.
No draft text, pathname or raw screenshot accompanies that outcome.

Actual teaching marker primitives are independent of the legacy practice
console, with an optional explicitly approved clipped short label. These
passed the hosted owned native popup primitive test; external target and actual provider evidence remain blocked.
See [context and follow-up scope](docs/CONTEXT-FOLLOWUP-036.md).


## Current development candidate (0.3.7)

Open **Explore ordinary app (read-only)** in the accessible Controls panel.
Select a compatible ordinary app, explicitly consent to a local capture,
and review the full exact image and bounded visible action-control labels.
A separate explicit consent is required to send this one reviewed app image,
metadata and question to Gemini. The response can explain the snapshot and
suggest one observed control; no native action authority is attached.
An optional reviewed click-through native marker is bounded to that exact
control and expires after 4.5 seconds. Stop clears the local review.

This is not unrestricted computer control or continuous whole-monitor capture.
The ordinary-app selector is intentionally conservative; no general sensitivity
classifier can guarantee that an unknown application's pixels are non-private.
See [selected-app explorer scope and evidence](docs/SEMANTIC-GUIDANCE-037.md).


## Critical Stop/consent correction (0.3.8 candidate)

An independent adversarial controller test identified an inherited race:
a stale Yes response to an authorization modal that was already open when
Stop occurred could restart a task. Do not use historical diagnostics for
desktop-action or Live acceptance. The 0.3.8 source patch binds the review to
the original controller generation, checks it under the same dispatch lock,
and refuses old task, launch, Save As, guide, speech recording, Live and
ordinary-app review approvals after Stop/redirection. A genuinely fresh
review is required. Physical Windows acceptance and actual provider access
are still separate gates; see [Stop/consent regression](docs/STOP-CONSENT-038.md).


## Historical general semantic agent development checkpoint (v0.4.0-dev)

The isolated development branch introduces a different, dynamic architecture
instead of another fixed task-command list. In regular Controls choose
**Dynamic selected-app agent**, or choose the same option under Target. Preview
one compatible ordinary app locally, enter your actual objective (or copy
current reviewed Live input via **Review spoken goal and start**), optionally choose
a measurable observed control goal, and authorize the bounded session once.
The planner proposes one semantic operation at a time using current screenshot,
trusted runtime control capability/state and prior independently verified
receipts. The broker checks fresh state, dispatches one native UI Automation
operation, reobserves and independently validates its effect before another
proposal. Unknown or consequential operations remain guidance-only. This is
not an all-app agent: the initial native scope permits only benign navigation
in verified local ordinary Paint/Calculator/Notepad contexts. A separate explicit fresh blank Notepad literal-edit scope uses the same
dynamic planner and policy broker. Enter the exact local text in its separate
box; the model chooses only the observed edit capability and the actual native
adapter independently verifies the precise text digest/length before ending
the session. No raw literal field or post-edit screenshot is sent. Arbitrary
clicks, general editing of existing documents, system tools, online actions
and cross-app dispatch remain excluded; the existing exact search/save
adapters remain separate.

No natural-language completion claim is inferred from the model: without a
reviewed observable goal, the user must review the result. The reviewed Live task tool can propose a natural selected-app objective only if it matches the actual complete recognized utterance; the same one user session review and cancellation share the existing Live/action lanes;
not an autonomous arbitrary spoken task. See [architecture and acceptance
scope](docs/GENERAL-AGENT-DEVELOPMENT.md). This branch is development only;
separate production readiness, physical app and provider acceptance remain
unverified.


## Scoped desktop action engine development (v0.4.1-dev)

The separate action-engine branch broadens the reusable native action and task
contract without creating arbitrary model-controlled operating-system access.
Choose **Dynamic scoped desktop agent** from regular Controls/Target. Inspect
a local ordinary-window preview; optionally pin up to three more separately
reviewed windows, then choose a finite shared task budget (up to 64 operations
and 1800 seconds) and one explicit objective. Only the exact granted existing
normal-integrity windows can be activated; never an arbitrary program or window.
The first fresh image of each window must match its approved local preview.

The independent planner/broker now supports verified UIA focus, selection,
expand/collapse, scroll, and bounded read-only state wait. In verified ordinary
contexts, separately reviewed toggle, pointer movement, and a physical single
left-click are offered only for exact observed eligible controls and expected
state transitions. Unfamiliar installed ordinary applications can opt in to
structural operations only, with human review of **every** native action and a
fresh exact image before dispatch. No generic unknown-effect button click,
right/double click, drag, keyboard shortcuts, arbitrary typing, system command,
sensitive/account or irreversible action authority is granted.

Optional local draft mode permits bounded unverified model working notes across
approved app observations and a local text preview. Review and edit a generated
draft, select/capture a verified fresh blank Notepad, copy the draft into its
local exact-literal box, and separately authorize the write. Independent native
length/hash proof is required. Model notes are **not** verified facts and are
never native input. No unrestricted general document editing or automatic Save
As in this lane (previous exact Notepad save adapters remain separate).

Optional **Hold to command** Live mode sends only local PCM captured while you
explicitly hold its visible control. Idle microphone samples are discarded
locally. Actual provider input offsets must match the deliberate capture and
revision; overlapping playback, stale or ambiguous input, missing offsets, and
late fragments reject. Local review of the exact spoken objective is still
required before action. Continuous conversational Live remains separate. No
provider credentials, audio hardware or real end-to-end voice acceptance was
available in this development environment.

See [scope, verification and native regression analysis](docs/SCOPED-ACTION-ENGINE.md).
This is a development branch, **not a production release or a full parity claim**.

## Local workspace output development

From **Dynamic scoped desktop agent**, open **Create new local folder / text
file (review exact output)**. Explicitly choose an existing local workspace,
enter a relative destination and review the exact content in the scrollable
local confirmation. An unverified cross-app draft can prefill the text box;
review/edit it before confirming. No Gemini key or external application is
required to create an approved local item. One explicit confirmation creates
one new directory or one new UTF-8 `.txt` file (up to 65,536 bytes); existing
parents are required. The output lane never overwrites, deletes, moves, opens an
existing file for content, or accepts executable extensions. The planner cannot
access a filesystem handle or approve its own output. Stop cancels new work;
if system creation was already dispatched, partial/new output may remain and
must be inspected manually. No automatic retry or cleanup deletion.

The Windows backend pins the selected ordinary fixed local NTFS path and its
ancestor handles without delete-sharing, uses native exclusive handle-relative
creation, refuses reparse points and aliases, and verifies the actual created
object. Text is flushed and independently read back with exact byte length and
SHA-256. Linux is a separate development/testing backend with explicit limits
and no-follow/exclusive direct-child text-file operations; Linux directory
creation is deliberately unavailable because mkdir does not return an exact
created directory handle. Select an existing subfolder as its own reviewed root
on Linux. On Windows the native returned-handle directory operation is separately
verified by the actual host tests. This is genuine local
file output, not Notepad/browser automation, autonomous folder management, or
verified end-to-end voice/task parity. See [local file output scope](docs/WORKSPACE-OUTPUT.md).


## Freefall source integration development branch

A separate development branch, `feature/freefall-engine-integration`, selectively
reuses actual MIT-licensed source from the exact official
[Freefall v0.5.0 commit](https://github.com/walidboulanouar/freefall/tree/548a00995765f6f5c8c3d8b6a3b9ddf98026ba88)
within the existing independent scoped desktop engine. It adapts native
input provenance, bounded verified-cycle recovery, local voice activity and
whole-stop recognition, exact bounded transcript review, and optional scoped
teaching marker geometry. No upstream binary, unrestricted line-command
executor, provider key, network/update configuration, broad screen capture or
branding is bundled. Source map, adaptations, rejected alternatives and actual
acceptance limitations are in [Freefall integration evaluation](docs/FREEFALL-INTEGRATION.md)
and [third-party source notices](THIRD_PARTY_NOTICES.md). No claim of full
Freefall or OpenAI Skydive feature parity follows from selective reuse.


### Reviewed multi-window compound tasks (development candidate)

With semantic intent enabled and an already approved multi-window summary set
active, a single natural request can propose a bounded collection across two to
four reviewed windows, optionally compare their retained summaries, and save
one new combined text file in the existing approved folder. One visible local
review shows the exact aliases, ordered operations and filename; the user
does not issue individual window-switch commands. Each foreground, retained
state, summary receipt and final exclusive write/readback must verify.
Comparison requires its existing separate consent and is labeled unverified
model analysis in both the response and report. Earlier source snapshots may
have changed; inactive windows are never silently recaptured. The sequence
never inherits older summaries or retries uncertain effects.

The focused integration tests use synthetic model responses and reviewed
source frames. A Windows-only fixture also drives normal actual test-owned
HWND foreground switches and actual NTFS create/readback within this same
sequence. That fixture is not real external application/Gemini/microphone
acceptance. Arbitrary application control, browser-to-selected-window compound
plans, and unsupported or mixed external actions still require clarification
or are refused. The known hosted elevated-token browser blocker remains.

### Reviewed-window intent and local microphone selection

The development candidate checks a model proposal against explicit reviewed
window references, exclusions, counts, requested order, and comparison
permission before displaying a local review. A numbered pin must already
exist in the reviewed set. English, Hindi and Hinglish reference forms are
supported conservatively; ambiguous or unsupported requests do not gain
authority. An explicit positive summary with a no-save constraint may
continue only after revoking the prior output request; it never creates a file.

Settings now offers a **Microphone settings (local)** device selector. Refresh
the local list, select a unique input and choose **Use chosen microphone**.
The OS default is unchanged unless the user chooses a device. An explicit
choice is held only in this process and its PortAudio index and descriptive
metadata are checked before new Live, remote dictation, or offline recognition
streams. This is not a permanent hardware ID; changed or ambiguous device
metadata requires re-selection. Device labels are not sent to the provider.
Actual physical microphone operation remains subject to existing consent and
real Windows hardware testing.

Provider access checks are tied to the explicit configuration revision.
A revoked or superseded result cannot show stale success or authenticate a
later key; an already-dispatched network request cannot be recalled. The
metadata diagnostic is still not proof of real Live voice access.

### Candidate count, source visits, and recommendation count

A locally reviewed subject-report request keeps three independent roles:
requested distinct evidence-qualified subjects, exact permitted source visits,
and explicit requested recommendation count. A later singular winner (including
Hinglish postpositive selection) cannot replace the original comparison size.
Explicit counts and reviewed eligibility predicates are retained across the
versioned pending objective. The local review and native file request bind the
same roles; an explicit zero-recommendation report rejects any provider choice.
Multiple requested winners and full/ordinal candidate rankings are recognized as
unsupported rather than silently collapsed to one. Ambiguous intent remains
fail-closed. The existing approved browsing and new-file limits are unchanged.

Independent owner regression reproduced: 6/11 passed, 5 failed at the previous
revision. The complete extracted visible test text is preserved unchanged
(`tests/test_skydive_research_counts.py`, SHA256
`8fbaeaef0076c2a29f1807abd71d034d999f8e2b053c85e528ab7b593a05fd08`,
4383 rendered ASCII bytes vs Library metadata 4384; original binary transfer
not established). All 34 rendered owner assertions pass in the repaired suite.
The independent held-out role cases, native boundary fixtures and limitations
are documented in [research count QA](qa/SEMANTIC-RESEARCH-COUNT-QA.md).

The [remaining-work acceptance register](qa/REMAINING-WORK.md) tracks actual
browser, model, human-speech, native Windows, conversation, UI and release
evidence separately. Real Cloud Chrome browser component tests and human
recorded speech are not installed product acceptance. A real model UI result
is not an authorized API integration. Do not claim end-to-end acceptance
until the installed application completes an independently witnessed natural
instruction on an ordinary interactive Windows desktop.

### Structured semantic provider response

The semantic planner now requests a documented Gemini JSON Schema via
`generationConfig.responseJsonSchema` with `responseMimeType: application/json`.
The generated schema contains only the currently offered operation enum,
typed exact proposal/draft/requirement fields and no additional object
properties. Locally derived candidate, source-limit, recommendation and
ranking metadata is deliberately not provider response authority; local
guards recompute it from the reviewed conversation. A narrower conservative
guard on modern typed subject proposals and typed research drafts rejects missing recognized
price/free, level/beginner and explicit language predicates even if the
model otherwise emitted valid JSON. Independent ISO 639-1 English/Hindi language-name data identifies explicit strict labeled languages without assuming locations are languages; ambiguous or unlisted qualifiers still need review. The live HTTP response must independently match the exact proposed schema before the semantic decoder runs; older explicitly injected offline fixtures preserve their compatibility. This limited recognizer cannot establish
general natural-language completeness. Existing legacy fixture behavior is
retained for proposals that did not carry the typed requirements field.

No provider schema result bypasses the existing independent decoder or
native consent and exact review. Unsupported schemas or HTTP failures fail
closed, with no unconstrained retry. Google documents JSON Schema output for
[Gemini 3.5 Flash Lite](https://aistudio.google.com/docs/models/gemini-3.5-flash-lite)
and the supported [schema subset](https://aistudio.google.com/docs/structured-output);
the [GenerateContent reference](https://aistudio.google.com/api-reference/generate-content)
documents the JSON response configuration.

The actual free AI Studio legacy OpenAPI editor rejected both the exact
JSON Schema and a separately attempted equivalent OpenAPI nullable form;
it did not permit keeping the strict additional-field restriction. There
were zero extra model calls and no schema weakening.
[Observed UI blocker](qa/STRUCTURED-GEMINI-UI-BLOCKER.md). The real API
request is **implemented and locally tested, but not yet verified against
the live API**. A privately configured authorized free-tier API key is
required to test that exact request. The prior real model UI evidence remains
1 accepted / 4 rejected responses across two prompt revisions; it is not
a full acceptance claim.
