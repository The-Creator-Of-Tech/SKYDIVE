# Freefall engine integration evaluation (pinned v0.5.0)

Upstream: [walidboulanouar/freefall at exact commit 548a00995765f6f5c8c3d8b6a3b9ddf98026ba88](https://github.com/walidboulanouar/freefall/tree/548a00995765f6f5c8c3d8b6a3b9ddf98026ba88), retrieved in a separate source-only checkout and verified with Git. Upstream MIT license blob `87ad63f884afba7ccea1ef3dade5e8a0885d172f`, copyright (c) 2026 Freefall contributors; exact full legal text in `third_party/freefall/LICENSE`. Source pin was verified independently via GitHub connector and local Git SHA. See `THIRD_PARTY_NOTICES.md` for each selected source file, blob and adaptation. No upstream installer, binary, hosted service, API request, fake demo, credentials, telemetry, models, assets, logos or update system were executed or imported. The previous last validated scoped SKYDIVE snapshot is exact remote [330193c6b0621c2fd0a80517387f8d37d62a07f1](https://github.com/The-Creator-Of-Tech/SKYDIVE/commit/330193c6b0621c2fd0a80517387f8d37d62a07f1); its exact tree `b4575c80b602d103022a165da69a89f5574f4477` is this feature branch base. The later keyboard-experimental branch remains separate and failed actual native acceptance.

## Three implementation strategies evaluated

1. **Wholesale Freefall fork/rebrand** — rejects the product's actual Windows target. At the pinned source, upstream `pyproject.toml` describes macOS with an experimental Windows CLI; the pinned README explicitly labels Windows and Linux preview. SwiftUI/AppKit voice/overlay shell is macOS-specific; Windows CLI is not the same interactive floating UI. Full Python brain depends on pinned MCP/HTTP/SSE/cryptography/ONNX optional speech models and platform modules, plus provider setup, network, background capture, update/signature state and raw command dispatch. Incorporating it wholesale adds new trust/dependency/licensing surface and cannot independently establish Windows parity. Upstream's own benchmark statements are vendor evidence, predominantly Mac; not measured results of SKYDIVE.
2. **Bridge upstream executable as a second agent** — rejects duplicated voice/capture/control authority and lifecycle. Source `brain/loop.py` streams line-level actions, and `audio/voice.py` may emit early intents while speech is ongoing; upstream broad executor, direct screen input and provider tool dispatch do not implement SKYDIVE's exact local review/foreground/control/readback/one-use proposal cancellation contract. A sidecar cannot safely confer these missing constraints merely through a UI wrapper. No remote/local shell execution bridge is added.
3. **Selective original MIT source reuse/adaptation within the existing independent action broker** — chosen. Import demonstrably compatible, dependency-light mechanisms into the existing actual execution path and preserve user consent, scoped preview, exact current target identity, no arbitrary model commands, independent native proof, physical takeover, emergency Stop and release validation. This includes own injected event provenance, bounded verified action-cycle detection, local voice activity/stop handling, and independent local annotation geometry. Keep provider credential handling and structured local action authorization in SKYDIVE. Do not identify upstream simulated or unbounded actions, screenshot changed pixels, inferred typing, or model self-reported done as verified work.

### Important expectations

These selected modules improve the actual existing engine; this is not a claim to have transplanted complete Freefall voice-to-action, arbitrary Windows computer-use or OpenAI Skydive. Actual Gemini provider access, microphone hardware, broad unfamiliar external desktop execution and natural conversational redirection still require independent genuine interactive standard-user acceptance. The current source deliberately retains individual exact action review for consequential or uncertain effects. Model output does not authorize itself; local VAD/whole-stop recognition may revoke but never grant action authority.

No new third-party Python/runtime dependencies are required by the selected source adaptations; upstream dependency list is not installed. The complete upstream MIT source notice must appear in the source checkout and actual packaged installer alongside the existing dependency notices. The installer self-test verifies the legal file's exact SHA-256 and source attribution presence. No Freefall branding or copyrighted visual assets are redistributed.


## Scoped brain, conversational receipt and selected-screen integration follow-up

`freefall_context.py` directly adapts the exact pinned Freefall `_planner_history`
and `build_context` bounded history/feedback mechanisms. Unlike upstream raw
commands, only an independently verified, rechecked local receipt can enter
historical state deltas. The actual runner supplies at most twelve structural
historical effects and six fixed local feedback codes to the current planner
alongside the fresh selected app image and permitted controls. Each ledger is
one task epoch, pinned to exact existing app grants and bounded deadline. The
model cannot use historical context to gain authority or assert global task
completion. No raw screen labels, paths, old pixels, user text or credentials
are stored in the ledger. New voice input/Stop invalidates old action scope;
new objectives still receive explicit local review and current preview.

The actual reviewed Live action worker returns bounded local historical
receipt count, last verified action kind and exact independent-goal boolean
for the matching current call. Unverified model content cannot manufacture a
receipt, cancelled/inconsistent result is not successful, no additional
provider requests or prior screen text are attached. This is real scoped
conversational progress, not a claim of automatic unrestricted voice-to-action.

`freefall_frame_gate.py` adapts pinned capture/gate.py fit-size, difference and
heartbeat concepts without copying its weaker grayscale/caret suppression.
The actual `VisionSession` Live selected-window observer discards only exact
decoded-pixel duplicates and sends a freshly captured heartbeat or changed
image; `changed_rect` is advisory local pixel metadata only. On each new
capture, any superseded delivery token is invalidated. Existing exact same
selected semantic-state, foreground, identity, bounded consent, no saved
path, Stop and delivery checks remain. A semantic scope change needs renewed
review, not automatic authorization. Independent action predispatch and
postcondition checks never use these visual differences or cached images.


### Native marker width causal correction

The actual separate Windows diagnostic run 52699225916 received the exact
low 32 bits of our full-pointer-size random marker, while native hook flags
confirmed injection, cursor reached the exact owned target, and the ABI
reported x64 INPUT 40 bytes, mouse 32/extra offset 24, keyboard 24/extra offset
16. Full marker equality failed and guard cancelled safely. This demonstrates
marker high bits were not delivered by that Windows input path; it does not
identify which OS/host component shortened them. The independent SDK C++
fixture did not execute because a test-only symbol ambiguity failed compile.
A positive nonzero random 31-bit process marker (rather than upstream fixed
constant) is now proposed to survive exact low-width delivery. Full pointer
marker equality and actual OS injected flags are still both required; there is
no low-word masking, partial match, or injected-only acceptance. Actual owned
mouse/keyboard/foreign cancellation acceptance must verify this correction.
