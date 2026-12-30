# Third-party source notices

## Freefall source adaptations (MIT)

Upstream project: [walidboulanouar/freefall](https://github.com/walidboulanouar/freefall); exact source commit `548a00995765f6f5c8c3d8b6a3b9ddf98026ba88`, v0.5.0. Copyright (c) 2026 Freefall contributors. The full permitted MIT notice is preserved verbatim in [`third_party/freefall/LICENSE`](third_party/freefall/LICENSE), exact upstream blob `87ad63f884afba7ccea1ef3dade5e8a0885d172f`, SHA-256 `88609e5af51d7179633b2f967375596b4d99dc9f3c58d713d3be57b23ba9d9ad`. In the installed application the same license and this source notice are included under `docs/third-party-notices/freefall-source/LICENSE` and `docs/THIRD_PARTY_NOTICES.md`. This notice applies to identified upstream-origin portions only, not a claim to change the license of unrelated project source. No upstream artwork, branding, executable, telemetry, update system, credentials or external service is bundled.

| Pinned original source path | Git blob SHA | Compatible reuse and modifications |
|---|---|---|
| `src/freefall/_win32.py` | `a8f730106eb85a5374d3911c14d9769564f3606b` | Original input-tag provenance concept; upstream static constant replaced by random nonzero process-local ULONG_PTR, no upstream DPI/startup runtime copied. |
| `src/freefall/act/windows.py` | `a62c47182949baccbe495f22667be6d780480047` | Own mouse/keyboard injected-event `dwExtraInfo` tagging mechanism adapted into the existing guarded native input constructors. |
| `src/freefall/act/interrupt_win.py` | `a2c1ebc38e62de68b44bcc102f5064c4758f5e92` | Native hook event attribution adapted: own process-local nonzero random tag plus actual OS-injected flag; physical and other injected events revoke action authority. No original keycode/coordinate logging. |
| `src/freefall/brain/loop.py` | `d69150994ffdd632cb83c3569ae57844034aefc4` | Bounded last 12 planner history adapted to typed independently verified receipt effects, not raw streamed commands. |
| `src/freefall/brain/prompt.py` | `adec0474465a32587548dfa471f96bb3e7c86e3c` | Bounded last 12 confirmed history and last 6 recovery feedback, narrowed to trusted structural deltas and fixed local codes. |
| `src/freefall/capture/gate.py` | `6fe7d52777a4f70b1cb6e92d7aa187c17a4633c3` | Fresh pixel duplicate/heartbeat and approximate changed-cell geometry, only after selected app capture validations and never action evidence or cached delivery. |
| `src/freefall/brain/recover.py` | `c6592113f90660615b7a7c5e23d6823ab744fd03` | Three-repeat / ABAB pattern recognition adapted to a bounded typed, independently verified exact app/state/action transition history; stops for local review rather than unrestricted string actions, retries, simulated success or remote prompt injection. |
| `src/freefall/audio/vad.py` | `a50a10dfd15508adf3fbbcc9728d0f58cb8b4660` | Vendored pure adaptive PCM EnergyVAD with local wrapper for conservative early cancellation; no model/speaker authority. |
| `src/freefall/live/gemini.py` | `7d8b663ae235056c4c85cfb55e0a93bbe8a5780a` | Raw input transcription fragment accumulation adapted to bounded cumulative local review, without assuming undocumented `finished` authority, requesting additional upstream services, or auto-executing partial intent. |
| `src/freefall/audio/utterance.py` | `6baf5cff02f469e84535b0cf1f3d43773d4f90a7` | Vendored pure utterance stop classification for conservative cancel-only behavior, never authorization or rewriting the exact approved objective. |
| `app/Sources/FreefallCore/DrawGeometry.swift` | `ee66edd095d45acc6ec8c0d6b58cd96f2e15b6b3` | Pure original arrow-to-element geometry adapted to new local Python selected-app teaching marker subject to exact authorized bounds and no activation/input. No macOS SwiftUI shell or visual asset imported. |

Copies/adaptations retain source-level attribution and exact license notices. The packaged application separately includes the existing third-party dependency notices generated from its actual pinned installed dependencies.

### Local source paths and provenance

- `skydive_assist/input_provenance.py`, with consumers `desktop_native.py` and `manual_activity.py`: actual tagged constructor and injected-hook source adaptation (three Win32 upstream files above).
- `skydive_assist/freefall_recovery.py`, consumed by the guarded `agent_runner.py`: actual repeated transition recognition adapted from `brain/recover.py`.
- `skydive_assist/vendor_freefall_audio/vad.py` and `utterance.py`: byte-identical upstream Git blobs verified locally; `voice_activity.py` and the existing `live_guidance.py` supply the stronger local, bounded, revoke-only and review-only compatibility wrapper. Raw accumulation adapted from `live/gemini.py`; no undocumented finality or upstream transport adopted.
- `skydive_assist/freefall_guide_geometry.py`, consumed by `native_popup.py`: translated pure arrow geometry, bounded local display and selected-client footprint; original ring and label/fallback behavior retained.

Additional scoped engine integration: `skydive_assist/freefall_context.py`, used by `agent_runner.py` and `agent_planner.py`, adapts the upstream bounded planner context; local `conversation_receipt.py` and reviewed Live controller return only verified count/action-kind and independent goal evidence to the matching call. `skydive_assist/freefall_frame_gate.py`, consumed by `vision_session.py` and the actual reviewed selected-window Live path, adapts the screen change/heartbeat algorithm with exact decoded RGBA equality only. No prior private content, old image, raw command text, or new permission is inferred from this context.
