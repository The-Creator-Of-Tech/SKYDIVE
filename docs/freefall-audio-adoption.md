# Selective Freefall audio integration

The upstream `walidboulanouar/freefall` tree was inspected without running the
application, pinned to commit [`548a00995765f6f5c8c3d8b6a3b9ddf98026ba88`](https://github.com/walidboulanouar/freefall/tree/548a00995765f6f5c8c3d8b6a3b9ddf98026ba88).
The original MIT license (Copyright (c) 2026 Freefall contributors) accompanies
these unmodified source modules at `skydive_assist/vendor_freefall_audio/LICENSE`.
The project must include that notice with distributed binaries as well as source.

| Upstream source | Git blob | SHA-256 of exact adopted bytes |
|---|---|---|
| `src/freefall/audio/vad.py` | `a50a10dfd15508adf3fbbcc9728d0f58cb8b4660` | `e4a014a4d1e84a27e97f5f5759635a98a398b0b4eb98108fa55001aec1e442ae` |
| `src/freefall/audio/utterance.py` | `6baf5cff02f469e84535b0cf1f3d43773d4f90a7` | `a0ee739ff8e15521b5b6576809b2d0b8688c139ef1648705c7026b4e0f1e88e0` |
| `LICENSE` | `87ad63f884afba7ccea1ef3dade5e8a0885d172f` | `88609e5af51d7179633b2f967375596b4d99dc9f3c58d713d3be57b23ba9d9ad` |

Both modules use only the Python standard library. No Freefall installation,
additional provider traffic, new runtime dependencies, model download,
credentials, paid backend, third-party command executor, or laptop was used.

## What is actually integrated

* `LocalVoiceActivity` wraps the **real adaptive Freefall EnergyVAD**. It runs
  only in the explicitly consented continuous reviewed Live profile. A probable
  local input onset triggers independent revocation of an old native objective
  before an awaited/provider transcript can arrive. A separate asyncio lane
  polls the local signal, so awaiting network I/O does not itself suppress it.
  The vendor's PCM buffer is retained in memory at most a bounded utterance
  (20 seconds), never exposed to the planner, additionally uploaded, or stored
  on disk; it is discarded on session cleanup or playback suppression. Actual
  output-device playback plus a 400 ms guard suppresses the local detector
  because physical echo and speaker distinction were not validated. The
  existing remote interruption signals, explicit local hold mode, and physical
  emergency Stop still operate independently.
* Whole-stop detection uses Freefall's multilingual stop detector with a
  narrow romanized Hindi supplement (`ruko`, `ruk jao`, `bas karo`, `band karo`).
  A stop-only utterance cannot become a new model task proposal. `stop the
  timer` and `ruko Java search karo` are not classified as whole-stop requests.
  It never executes a command from speech.
* The bounded raw-fragment review buffer adapts the source idea `heard += piece`
  in [`src/freefall/live/gemini.py::GeminiLiveBackend.events`](https://github.com/walidboulanouar/freefall/blob/548a00995765f6f5c8c3d8b6a3b9ddf98026ba88/src/freefall/live/gemini.py)
  (Git blob `7d8b663ae235056c4c85cfb55e0a93bbe8a5780a`). It preserves real provider
  spaces and split words, tolerates exact cumulative prefix updates, displays
  the bounded cumulative review snapshot, and fails on overflow rather than
  silently turning a suffix into a new objective. Freefall's noise-tag cleanup
  is used solely as a boolean reject predicate; altered text is not substituted
  for the user's exact received words. No undocumented `finished` field or
  model-output completion claims become local user consent.

## Why the entire Freefall agent was not transplanted

`src/freefall/audio/voice.py::VoicePipeline.run` invokes `on_intent` on a partial
utterance when estimated `addressed_to_agent` and `intent_complete` probabilities
exceed its threshold (default 0.7); with no decider the estimate defaults to 1.0.
A later final transcript can correct the running objective. That is useful for
responsive planning, but is **not** authenticated local intent or action scope;
executing a partial before a corrective phrase is especially risky. The
post-pause heuristic can retain unrelated speech. The source also accumulates
textual event history and its CLI prints heard utterances. We did not import
those behaviors or claim the source can grant action authority.

`src/freefall/live/gemini.py::GeminiLiveBackend.events` accumulates pieces and
uses a provider-observed `finished` flag for a final transcript. Current public
[Gemini Bidi WebSocket reference](https://aistudio.google.com/api-reference/live)
documents input transcripts as independently ordered, text and optional
start/end offsets; it does not establish that `finished` identifies a complete,
authenticated user's intended objective. This implementation therefore does
not use it as authority. Gemini Live 1's asynchronous tools are supported but
remain untrusted proposals; free-tier provider data may be used for product
improvement ([official model docs](https://aistudio.google.com/docs/models/gemini-live-1)).

`src/freefall/providers/gemini_live.py` implements mutable provider endpoints,
proxy configuration, provider-driven reconnect/resumption, with screen/frame
streaming. Wholesale reuse would replace this project's fixed TLS/no-redirect
endpoint and independent fresh media scope checks. `src/freefall/brain/loop.py`
streams text command lines to a dispatch queue while the model is still writing;
we do not import a generic model command interpreter into the narrowly approved
local executor. The upstream architecture has valuable latency ideas, but these
parts require separate validation and scoped authorization, not an unreviewed
code transplant.

User-visible distinction: upstream speech-to-text and OS typing are separable
from its planner/executor. A transcription working by itself is not proof of
computer control. On this project, the Live tool proposal still needs exact
local human objective review, and the independently scoped broker performs
only authorized supported actions and checks their results. There is no claim
of automatic voice-to-action, universal application control, actual Gemini
acceptance, physical microphone/Windows latency, or Skydive parity.
