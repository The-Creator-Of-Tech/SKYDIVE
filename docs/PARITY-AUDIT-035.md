# SKYDIVE independent reference parity audit
**Candidate:** [622d421975a18edf791e52979343ecf87df01c0c](https://github.com/The-Creator-Of-Tech/SKYDIVE/commit/622d421975a18edf791e52979343ecf87df01c0c), v0.3.5 Aero Workbench.
**Method:** independently compare observable public product specification with exact candidate source and GitHub Actions results. This is not a reverse-engineering claim about private OpenAI technology. No access to a physical user laptop or a live reference account. No proprietary source/assets were accessed or copied.

## Evidence basis

References (official, public):
- **R1:** [Meet Skydive, OpenAI, December 14; Windows update December 18](https://openai.com/index/meet-skydive/). Published real-time interaction description, comparative action speed and OSWorld 2.1 evaluation, safety disclosures.
- **R2:** [Using Skydive on Mac and Windows, OpenAI Help](https://help.openai.com/en/articles/20001745-using-skydive-on-mac-and-windows). Controls, permissions, interruptions, settings and usage.
- **R3:** [Skydive, ChatGPT Learn](https://learn.chatgpt.com/docs/features/skydive). Observable controls, interactive walkthrough, settings.
- **R4:** [Official introductory video](https://www.youtube.com/watch?v=OA4coY6IbQ4), and [Meet Skydive video](https://www.youtube.com/watch?v=PTuBIC_1tmc). Official descriptions include live sign-language captioning, games, video editing. Video frames not independently extracted or measured in this review.
- **R5:** [Skydive safety system card appendix](https://deploymentsafety.openai.com/gpt-6-1-terra/introducing-skydive). Public safety evaluation context, not an independent security audit.
- **R6:** [Gemini Live capabilities](https://aistudio.google.com/docs/live-api/capabilities), [model](https://aistudio.google.com/docs/models/gemini-live-1), [tools](https://aistudio.google.com/docs/live-api/tools), [limits](https://aistudio.google.com/docs/rate-limits#gemini-live-1). Provider API, not proof of actual account capability or equivalent intelligence.

The remote SHA was fetched from GitHub. The local audit checkout e0c972e5c87ead94a52354160d9cde88f41da03a had identical Git blob SHAs to the remote for README and nine modules: live_guidance, desktop_native, desktop_runner, concurrent_controller, floating_bar, desktop_guide, session_coordinator, vision_session, desktop_broker. The remote commit diff and docs/LOCAL-VERIFICATION-035.md confirmed the single reviewed local task/accessible controls changes. Source inspection is evidence of implementation, not proof of native hardware function.

## Status definitions

VERIFIED MATCH = the stated narrow behavior is evidenced in the exact candidate and corresponds to an observed/documented reference capability; not general equality. PARTIAL MATCH = narrower or implemented but missing a substantial dimension. MISSING = intended behavior not implemented. BLOCKED = an actual verification attempt could not complete because of a documented environment or access blocker. UNVERIFIED = no adequate comparable execution/measurement. A successful portable test is not a successful physical interaction or a measure of parity.

## Feature-by-feature comparison

| Feature | Reference expectation | Candidate status | Exact candidate evidence / remaining gap |
|---|---|---|---|
| Windows desktop app starts | Native desktop availability R1/R3 | VERIFIED MATCH | Exact Windows packaging run passed installed GUI startup; unsigned installer, support only verified on runner. |
| macOS native application | macOS 26+ R2 | MISSING | Windows-first, no macOS runtime adapter. |
| On-demand launcher/shortcut | Launcher and hotkey R2/R3 | PARTIAL MATCH | Installed Start-menu Controls shortcut verified; emergency and controls shortcuts implemented; reference launch affordance/experience not independently compared. |
| Compact floating assistant | Screen-edge floating interface R2/R3 | PARTIAL MATCH | Native topmost Tk bar, drag, primary screen clamping, expandable controls. No exact reference dimensions or side-by-side measurement. |
| Visual design details | Shape, typography, spacing, colors, shadows, translucency | UNVERIFIED | Original Segoe UI/rounded polygon design; official frames not measured. No pixel parity assertion. |
| Expansion/collapse | Text and waveform controls R2/R3 | PARTIAL MATCH | Native panel and history/preview expansion; no comparable transition-duration or focus UX test. |
| Listening/thinking/speaking animation | Visible reaction to activity R3 | PARTIAL MATCH | Phase-driven status, elapsed and PCM-derived level; no visual motion-physics or latency benchmark. |
| Audio-reactive waveform | Visible voice state R3 | PARTIAL MATCH | Real PCM RMS, no fake waveform; hardware waveform/render behavior not tested exact release. |
| Typed instructions | Text request R1/R2 | PARTIAL MATCH | Exact known Chrome public search and Notepad draft commands, scoped planner path; general task interpretation absent. |
| Natural two-way voice | Real-time mic/audio R1/R3/R4 | PARTIAL MATCH | Genuine PCM16k/24k WebSocket implementation, synthetic PCM tests, prior user-reported voice success; exact candidate live account and physical audio not verified. |
| Microphone mute/stop listening | Mic icon R2 | PARTIAL MATCH | Stop cancels session and disables input/playback, no validated seamless within-session mute/unmute parity. |
| Voice and text switching | Same-session switch R1/R3 | PARTIAL MATCH | Both lanes provided; text can be reviewed while Live exists, no seamless general conversational handoff demo. |
| Hindi/English/Hinglish | User requirement; general language capability, R6 provider docs | UNVERIFIED | Hinglish lexical aliases, natural spoken-language prompt. Actual multi-speaker mixed-language recognition and task success not measured. |
| Persistent screen understanding | Full desktop video R1 | PARTIAL MATCH | Authorized one-window PNG snapshots <=1 FPS, exact foreground/identity, paused on revoked state. Not video, not desktop-wide or continuous perception. |
| Multiple-monitor awareness | User requirement | MISSING | UI clamps to primary screen. No multi-monitor capture/coordinate verification. Reference details beyond public claims unknown. |
| Real-time multimodal intelligence | Audio+screen stream R1 | PARTIAL MATCH | Gemini Live sees optional scoped frames with audio; actual semantic understanding and timing unmeasured. |
| Listen/see/act concurrently | Streaming while acting R1/R3/R4 | PARTIAL MATCH | Independent media/action leases, guarded frame ticket, reviewed task proposals. Actual concurrent native run + live speech not verified. |
| Starts action before full instruction | R1/R3 | MISSING | Requires explicit transcript and exact human review, then authorization. No speculative early native dispatch. |
| Genuine Chrome search | Cross-app interaction R1 | BLOCKED | Exact hosted browser elevated/not verified blank; actual native test failed. No general URL/result-link navigation. |
| Genuine Notepad literal draft | Native editing R1 | BLOCKED | No compatible verified modern Notepad in hosted desktop, real external native test skipped. Exact broker simulated hardware unit test passed; no physical pass. |
| Genuine Notepad Save As | Native editing R1 | BLOCKED | Same incompatibility. Native path/readback/bytes hash verified by broker contract only in test double on this release. Not a shadow-export claim. |
| Real keyboard and mouse input | Click/type/scroll R3 | PARTIAL MATCH | Actual Windows UIA and guarded SendInput in narrow adapter; exact external task failed/skipped. No arbitrary generic mouse. |
| Dynamic unfamiliar app operation | Complex everyday software R3/R4 | MISSING | Only fixed Notepad/Chrome affordances; other apps rejected. |
| Cross-application workflows | Work through apps R1/R3 | MISSING | Cannot transfer work between arbitrary apps; explicitly scoped one-app task only. |
| Autonomous multi-step reasoning | R1/R3 | PARTIAL MATCH | Bounded observe/propose/verify loop and exact deterministic runner; no general unfamiliar multi-step task demonstrated. |
| Real-time instruction changes | User redirects in progress R2/R3 | PARTIAL MATCH | New provider input revokes action generation; review/re-authorize rather than smoothly steer. Delay/echo/speaker ambiguity. |
| Immediate Stop | Stop button / keyboard R2/R3 | PARTIAL MATCH | Native global shortcut registration and actual broker invalidation tests; real stop-to-last-input timing unknown; in-flight input cannot be recalled. |
| Human takeover | Physical input priority R2/R3 | PARTIAL MATCH | Passive physical-vs-injected flag guard disarms, never logs key text or clicks; actual takeover latency unknown. No automatic resume. |
| Pause/resume | Take over then continue R2/R3 | PARTIAL MATCH | User Stop/review renewed scope; no live adaptive auto-resume by design. |
| Interactive teaching | On-screen explain/point R2 | PARTIAL MATCH | Selected-app guidance and typed explanation; static/1fps optional, general teaching parity untested. |
| Visual pointer/highlight | Native pointer and drawing R1/R2 | BLOCKED | Selected external marker test failed because Chrome not verified; legacy guide Windows tests independently failed. Not evidence of full visual match. |
| Freeform screen drawing and caption text | R1/R4 | MISSING | Only local point/marker or limited preview text; no general multi-shape/freeform screen drawings or live caption overlay. |
| Clear annotations | R2 | PARTIAL MATCH | Temporary marker expires, hides on stop/focus, explicit close; no conversational arbitrary drawing removal. |
| Overlay text/background customization | R1 | MISSING | No voice customization of overlay style. |
| Adjustable action/mouse speed | Deliberate/Balanced/Fast R2/R3 | MISSING | Fixed native action behavior and safety gates; no verified user speed selector. |
| Adjustable model speed | Default/Fastest R2/R3 | MISSING | One fixed Live model, optional configured providers in historical mode; no comparable tiers. |
| Keep focus in assistant | Focus settings R3 | PARTIAL MATCH | Topmost bar, ordinary accessible panel, strict foreground scope; no equivalent concurrent keyboard focus setting. |
| Custom instructions | Persistent preferences R2/R3 | PARTIAL MATCH | Historical per-session guidance preferences; no equivalent primary-controller durable scoped instructions. |
| Contextual conversation memory | Session context / memory reset R3 | PARTIAL MATCH | In-session Gemini conversation and bounded review buffers/session history, no persistent person/context memory or reference-equivalent reset/compression. |
| Natural follow-up conversation | R1/R3 | PARTIAL MATCH | Genuine live voice transport, repeated transcript review reset and bounded interaction. Physical multi-turn success not validated. |
| Intelligent error recovery | User requirement, reference waits on apps R1 | PARTIAL MATCH | Stage-specific diagnostics; fail-closed on stale/invalid, no automatic alternate app or resilient general recovery. |
| Independent result verification | User requirement | PARTIAL MATCH | Exact app identity/state, literal readback, exact query, save path/hash checks; native external receipts not established on exact release. |
| Model reports executed result honestly | User requirement/R5 | PARTIAL MATCH | Provider task tool acknowledges pending/rejected only; real native receipt shown in local UI. No verified spoken completion channel. |
| Review of consequential actions | R1/R5 | PARTIAL MATCH | Explicit whole task authorization and local broker. Consequential external actions intentionally not supported, not general alignment parity. |
| Privacy indicators and permission control | R1/R2 | PARTIAL MATCH | Visible mic/app privacy state, separate consent, pre-send scope and cancellation; provider free-tier data-use differs, not zero provider retention. |
| No raw screen/audio recording | R1 declared policy | PARTIAL MATCH | No local raw recording storage in audited path; provider terms/account differ. No guarantee about external provider retention. |
| Usage/limits visibility | R2 | PARTIAL MATCH | Local bounded duration, typed quota/access errors; no project-quota dashboard equivalence. |
| Sign-language live captioning | R4 official demo | MISSING | No tested real captioning/video-to-overlay pipeline. |
| Real-time gaming | R4 official demo | MISSING | No authorized adaptive game-control adapter, no action loop latency evidence. |
| Video editing complex workflow | R4 official demo | MISSING | No general editing/rendering app adapter, no task outcome. |
| Screenshot/video-based UI comparison | User requirement | UNVERIFIED | Exact candidate packaging test exists; no verified side-by-side reference captures, dimensions or pixel/motion comparison. |
| Resource use and long-running stability | User requirement | UNVERIFIED | No CPU, RAM, GPU, network, sustained live+action measurements. |

## Exact execution evidence and regression blockers

Observed remote runs (at review time; retry may later change):

- [Independent checks 52546023891](https://github.com/The-Creator-Of-Tech/SKYDIVE/actions/runs/52546023891) **FAIL**.
  - Portable: 263 tests total, 27 skipped; 236 completed successfully (4.277 s entire suite, not task latency).
  - Windows native install test: 263 tests total, 15 skipped, 1 failure and 1 error (246 successful). The specific legacy overlay tests failed hit-test transparency (0 vs -1 / HTTRANSPARENT) and safe display on focus loss. Native follow-ups skipped after installation test failure. This is an actual failure, not a pass or a confirmed host-only issue.
  - External desktop native: 18 tests total, 3 skipped, 1 error. Chrome isolated launch did not expose verified blank window; runner elevated apps rejected. Real Notepad modern window unavailable/skipped. Separate selected Chrome guide: 5 tests total, 1 skipped, 1 error (same Chrome prerequisite). These are real blocked external tests.
- [Windows installable candidate 52546023921](https://github.com/The-Creator-Of-Tech/SKYDIVE/actions/runs/52546023921) **PASS**. Actual installed frozen GUI lifecycle and scoped uninstall; no native external search/draft or Live account inference claimed. CI-generated unsigned executable SHA-256 recorded in package log: b0974baf2a1f5b496315fb4c57e5b1b24a61c1a2e072cedde246c4464ee77220.
- [Independent retry 52546543851](https://github.com/The-Creator-Of-Tech/SKYDIVE/actions/runs/52546543851) was queued at review time. A later result must be recorded separately.

All 27 portable skips have documented classes: Windows native app lifecycle/control/readback, classic Notepad/Paint/Calculator opt-in, selected Chrome/modern Notepad/native guide and vision, native emergency shortcut, native floating controls, actual overlay behavior, native activity registration, and native document workflow. Some executed on Windows, others remained skipped because opt-in or unavailable; the 15 Windows skip reasons include non-Windows-only tests, opt-in external/legacy apps, selected vision, and Windows symlink privileges. Do not sum dissimilar jobs as one pass rate. No physical Windows user account used here.

## Side-by-side benchmark evidence

| Dimension | Reference public evidence | Candidate measurement |
|---|---|---|
| Action response latency | R1 reports 17x/26x improvement (Default/Fastest vs same GPT‑6.1 Terra previous computer use), not absolute independent latency. | UNKNOWN. No matched timing trial. |
| Unfamiliar task completion and execution accuracy | R1 reports OSWorld 2.1 similar accuracy and roughly 2 vs 11 minutes/task against its prior system. | UNKNOWN. Narrow deterministic adapters, no equivalent benchmark or live success. |
| Continuous vision | R1 reports full desktop video feed. | 1 FPS cap in source; actual delivered FPS/latency UNKNOWN. |
| Voice | R1/R4 demonstrates real-time voice. | Physical response/word error/Hinglish accuracy/echo UNKNOWN. |
| Interruption and input priority | R2/R3 describe steering/takeover. | Safety unit/registration tests; actual millisecond latency UNKNOWN. |
| Error recovery | R1 acknowledges app load delays. | Rejection and cleanup regressions; actual recovery duration/success UNKNOWN. |
| Context retention | R3 memory settings. | Bounded local buffers and live session limits, no comparative memory benchmark. |
| UI/animation quality | R3 walkthrough and R4 video. | No side-by-side actual rendered timing or image measurement; UNKNOWN. |
| Resource consumption/power | No matched public measurement found. | UNKNOWN (CPU/RAM/GPU/network/battery). |
| Reliability | R5 public evaluation context. | Exact independent CI failure; no physical multi-hour stability evidence. |

The reference performance figures are vendor-reported under its own conditions; neither a ratio against this candidate nor evidence that the candidate has parity. Source constants (5 min audio-only cap, 2 min screen cap, 1 FPS maximum, 20 s transcript freshness, bounded 32 tool call IDs) describe design limits, not measured throughput. A raw test-suite runtime is not a user task performance result.

## Highest-priority engineering and acceptance implications

1. Resolve actual native gate failures and secure compatible remote standard-user Windows desktop testing. Do not weaken elevation, target identity or input guards to turn CI green. Investigate legacy overlay separately; no automatic skip-as-success.
2. Verify at least one genuine independently authorized Notepad draft/save and public Chrome search with readback and file SHA/query receipt. Demonstrate exact known actions without a redundant model request. Record actual timestamped receipts, sanitized screenshots, installer hash, failure and retry details.
3. Next generalizable feature: a bounded **read-only semantic discovery and guidance** lane for user-selected ordinary unfamiliar applications; enumerate only the selected foreground accessible control tree, verify app identity and fresh location, show original annotations, keep screen contents untrusted. Then add small allowlisted, user-approved semantic operations and verified results for new benign tasks; never turn arbitrary model coordinates or app text into execution authority. This reduces dependence on handcrafted demo affordances while preserving privacy. Benchmark unfamiliar tasks with known objective and independent checker before extending writes.
4. After local reliability, implement reviewed spoken result receipt channel (provider tool response status only, explicit consent, exact active lease/call identity). Then measure actual speech correction, latency and sustained voice/task concurrency. Optional higher-speed capture or hybrid model/provider experiments only within disclosed session consent/free limits and tested exclusions; no paid service activation.
5. Consolidate README: its opening practice workspace and 30-second Live instructions are historical and misleading for the default real-desktop 0.3.5 entrypoint; make active candidate workflow primary and archive historical 0.2 descriptions. Update matrix and tests as outcomes change, do not declare full parity.

**Verdict:** real candidate software and working packaged GUI exist; current source meaningfully implements narrow building blocks. Exact independent native gate did not pass, the broad reference capabilities and comparative performance remain mostly partial/missing/blocked/unverified. It would be misleading to describe candidate as full Skydive parity, a production-ready assistant, or evidence that it generalizes to arbitrary tasks. This audit is an actual evidence snapshot, not a claim of completed development.
