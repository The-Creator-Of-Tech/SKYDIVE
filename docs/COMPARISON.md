# Documented observable feature comparison

## Research method

The reference behavior comes only from public product documentation, not binary inspection, proprietary assets, internal APIs, model weights or hidden prompts. Publicly documented functionality is not evidence of hidden architecture. This implementation has its own code, UI, safety design and app behavior. No live Skydive session was available to this development environment; no side-by-side measured benchmark or assertion of exact behavioral parity is made.

Public references (reviewed December 29, 2026):

- [OpenAI: Meet Skydive](https://openai.com/index/meet-skydive/)
- [OpenAI: Using Skydive on Mac and Windows](https://help.openai.com/en/articles/20001745-using-skydive-on-mac-and-windows)
- [OpenAI: system card section](https://deploymentsafety.openai.com/gpt-6-1-terra/skydive)
- [OpenAI public Terms of Use](https://openai.com/policies/terms-of-use/)

The observable product workflow is a user-in-the-loop desktop session combining voice/text and visual context with actions and interruption. The official launch describes optimized streaming inference and high response speed; we do not reproduce or claim to know the implementation details. No production source or protected artifact was requested or accessed.

| Publicly documented reference capability | Independent candidate | Difference / evidence |
|---|---|---|
| User starts and views an interactive desktop session | Native Tk console and separate isolated Win32 window | Real app-owned multiline document workspace with manual import/export; optional restricted new classic Notepad draft, not general desktop |
| View screen context | Explicit selected-window GDI capture and preview; optional consented app-only updates at at most 1 FPS in Live guidance | No general desktop/monitor observation or continuous full-motion video |
| User types a request | Offline grammar or Gemini/OpenAI/local vision-provider inference | Offline mode is deterministic, not AI |
| Speak naturally / real-time audio | Optional local Vosk push-to-talk transcript; separate bounded Gemini Live duplex spoken guidance with microphone/speaker | Editable local transcript for approved action requests. Live guidance can use one selected image or consented sampled app updates; no automatic actions. Live service/hardware not yet verified |
| Switch typed/voice input | Edit typed request or use microphone transcript in same console; separate Live guide | Explicit manual request after transcription; no simultaneous continuous voice-driven actions |
| Custom instructions | Optional per-session user guidance/style preferences included with the request | No persistent account-wide custom instructions or safety override |
| Act on applications | Approved click on Count/Reset and note replacement through native app controls | Real native message interaction in app-owned workspace; optional actual classic Notepad note replacement only. No global input or arbitrary workflows |
| Guide visually / point and text annotations | Highlight proposed control in preview, show bounded normalized AI-suggested points and text | Preview-only highlights and circles; model point accuracy is unverified, not live desktop annotation or executable coordinates |
| Interrupt / pause / resume / stop | Visible pause, stop, resume and Escape; revocation of unapproved actions, media interlock and distinct active/cancelling indicator | Does not retroactively undo an approved action; remote request may continue until timeout |
| User input priority / manual take over | Pause disarms next actions; user can manually edit/click selected app; complete native state/layout check rejects stale approvals | Does not intercept global mouse movement or guarantee the same shared-cursor semantics |
| Configurable cursor speed | Not implemented | Uses vetted direct native control messages, not a moving global cursor; no meaningful cursor-speed slider or reference speed claim |
| Microphone mute / active indicator | Opt-in local voice and separate Live consent, Mute/Stop, persistent media state and cross-session capture exclusion | Network/driver cleanup may take time; no live microphone verification |
| Safety monitoring, consent and capture indicator | Explicit one-action token, complete native state/layout check, exact selected process/controls, action allowlist, separate media consent | Independent bounded strategy; no claim of comparable model-level safeguards |
| High-speed continuous audio/video inference | Not equivalent | Separate snapshot action requests and bounded Live API audio with optional sampled selected-workspace images; no unrestricted continuous video or demonstrated comparative speed |
| Broad application scope | Partial | Real bundled workspace and tested compatible classic Notepad; optional read-only fixed classic Paint/Calc. Modern packaged and arbitrary windows unsupported |
| Supported platforms | Windows first | Linux portable tests only; macOS and Linux desktop builds deferred per user priority |
| Low latency / benchmark performance | Unmeasured | Native hosted test time is not end-to-end inference latency; no equivalent user tasks or live reference access |
| Login, arbitrary file/email actions, consequential steps | Outside automated scope | Manual user-selected .txt open/export only; no other automated file actions |
| Product usage plans, billing, keyboard global shortcuts | Not implemented | No replica of OpenAI product/business services |

## Acceptance gates

1. Source compiles and portable tests pass; report skips separately.
2. On a Windows GUI environment, actual selected client capture is non-uniform, dimensions and exact control target are verified, note text and counter changes read back after explicit approval, and rejection / pause have no side effect.
3. GUI request → actual preview → proposal → approval must work without credentials in offline mode.
4. A live vision-provider test and microphone test require separate working services and hardware; record actual provider/model, conditions, latency and failures before claiming validation.
5. No unrestricted external-app targeting, hidden capture, credential access, persistence or secret in repository.
6. Side-by-side speed and accuracy comparison needs independently authorized access to both products, equivalent tasks, repeated measurements and explicit limits. This candidate's narrowed workspace cannot be meaningfully generalized to the reference's general desktop tasks.

No measured comparative speed or performance result is claimed. Long document text outside the visible editor may not be present in the image; the whole-document digest protects against stale changes but is not sent to the model.
