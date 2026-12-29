# Historical archive — retired practice instructions, not the active product

These instructions describe the old practice fixture and are preserved only as historical evidence. Use the current README for installation and actual selected-app controls.

# Aero Workbench — independent desktop-assistant candidate

A Windows-first, local-first exploration of publicly documented computer-assistance workflows. This is **original, unaffiliated software**, not OpenAI Skydive, a fork, a copy of its model, or an official OpenAI product. The repository name reflects the research subject.

**Scope:** An actual native, app-owned practice workspace with an editable non-sensitive multiline scratch document (up to 8,000 characters) and counter. It does not provide general desktop/browser automation, arbitrary files, email, settings or payment workflows. An optional restricted target supports a newly launched compatible classic Notepad blank draft, not existing documents. You can still use the scratch workspace manually. The native actions are delivered directly to verified Windows controls (button activation and note replacement), not global mouse/keyboard injection. Nothing is automatically executed by a model.

## Quick start (Windows 11 / supported Windows 10)

1. Install official [Python 3.12 for Windows](https://www.python.org/downloads/) with the Windows Python launcher. No administrator rights are needed for this project.
2. Clone or download this repository and open PowerShell in its folder.
3. Run:

    .\install.ps1
    .\start.ps1

   The installer creates a local virtual environment, installs core dependencies and runs actual tests. If PowerShell policy prevents launching scripts, review the scripts and run the equivalent commands yourself rather than disabling policy:

    py -3.12 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    .\.venv\Scripts\python.exe -m unittest discover -s tests -v
    .\.venv\Scripts\python.exe -m skydive_assist

4. Select workspace. A separate visible native Windows app opens.
5. Capture preview. Only that app's client surface is captured. Inspect it.
6. In offline mode type "click count", "click reset", or "type hello".
7. Request a suggestion. Optional session guidance preferences (for example, language/style) are sent with AI requests, not persisted and never override the control boundary. The highlighted control and precise action are shown; guidance-only responses can include preview-only points. Nothing happens without action approval.
8. Approve the action, then Capture preview again to inspect the result. Each approval is single-use, expires after 20 seconds, and is rejected if the target, known native note/counter state or control layout changed. Harmless caret/focus painting does not invalidate otherwise identical known native state.
9. Pause / take over lets you operate the workspace directly; Escape or Stop invalidates pending actions and disarms microphone capture. Re-select / resume and capture again to continue.
10. Close the console to close its ephemeral workspace. To work with a real local document, click Open text (manual), choose a non-sensitive UTF-8 .txt file, and confirm replacement of the current note. After editing, click Save new text (manual) and choose a new .txt filename. These file operations are entirely user-initiated; the model cannot call them. Existing files will not be overwritten. The session pauses for file dialogs; resume and capture again afterwards. Without manual export, workspace content is discarded on close.

## Optional actual classic Notepad text control

Click New classic Notepad and review the consent to launch a **new blank English classic Notepad**. This is a separate genuine Windows system application, not the bundled workspace. The app attaches only to the exact newly launched process, one plain writable native Edit control, and the original blank-document title (with at most its unsaved marker). Only approved whole-note replacement is supported, with undoable native Edit replacement, text readback and modified-state verification. Count/reset click actions do not exist in this target.

Do not use Notepad Open, New or Save while this target is attached; Stop/detach first, then save manually in Notepad. Modern packaged Notepad, localized titles, existing or restored documents, modal dialogs and unsupported editor controls fail closed. The console never attaches arbitrary windows or closes/automatically saves Notepad; the draft remains yours. A title alone cannot fully establish document provenance if the user manually navigates inside the same app, which is why the workflow is explicitly restricted to the new blank draft and each action requires review. The app-owned workspace remains the primary supported mode.

## Optional read-only visual guidance of compatible Windows apps

Open a non-sensitive compatible English classic Paint blank canvas or classic Calculator window yourself, then click "Guide selected app". The selection list shows only fixed-title metadata from verified same-user, same-session, non-elevated system executable windows. Modern packaged apps, saved Paint filenames, modal/disabled/minimized/ambiguous windows and unrelated applications are not accepted. Selecting a target does not capture pixels. Click Capture preview explicitly, inspect the actual selected client-area screenshot, then choose Gemini (or another configured visual provider) and approve its separate transmission prompt. Only guidance text can result; no write, click, type, menu action or file operation is available for these windows. A blank Paint canvas may still contain user-pasted content: preview carefully and never share sensitive images. This is not full-monitor or arbitrary desktop observation.

## Actual AI inference (Google Gemini preferred, optional)

Offline mode is deterministic and works without an account. The screenshot may show only the visible portion of a long note; it is not whole-document AI analysis. It is not claimed to be AI or to support arbitrary natural-language requests.

- **Google Gemini Developer API:** Obtain your own API key from official [Google AI Studio](https://aistudio.google.com/api-keys), configure GEMINI_API_KEY in your local environment, choose Provider = gemini, and use the suggested configurable model ID gemini-3.5-flash-lite (check model availability for your project). For eligible projects, certain models have a limited free tier; no unlimited or guaranteed-free claim is made. Check [Google pricing](https://ai.google.dev/gemini-api/docs/pricing) and [rate limits](https://ai.google.dev/gemini-api/docs/rate-limits). Google's free tier can use submitted content to improve its products. The app requires explicit consent for the single app-only screenshot and prompt before every official generateContent API request. No key is stored in this repository. Suggest action is snapshot inference with optional local speech transcription. The separate Gemini Live guidance mode below is for spoken guidance, not automated actions. Example ephemeral PowerShell setup (type the API key at the secure prompt, never paste it into a chat or code file):

    $secret = Read-Host "Enter your Gemini API key" -AsSecureString
    $env:GEMINI_API_KEY = [System.Net.NetworkCredential]::new("", $secret).Password
    .\start.ps1
    Remove-Item Env:\GEMINI_API_KEY

- **Local Ollama:** Install Ollama separately from its official distribution, start its service on localhost and obtain a vision-capable model compatible with its documented chat endpoint. Choose Provider = ollama and enter the model's exact name. The exact app-only snapshot and request are sent to 127.0.0.1:11434. The application accepts only one JSON suggestion, validates it locally, and waits for approval. An unsupported model or connection failure is shown as an error. There is no fallback model or fabricated output.
- **OpenAI public API:** Set your own OPENAI_API_KEY environment variable outside this app and choose an image-capable, JSON-output-capable model enabled for your API account. Choose Provider = openai. A confirmation describes the exact snapshot and text being sent to api.openai.com and possible API charges. Do not send sensitive or personal content; select the isolated practice workspace only. No key is saved by this project. A ChatGPT subscription does not imply API entitlement.
- Model output is treated as untrusted, not authority. Only the three defined practice controls can be operated, after explicit human review and approval. Guidance-only results are display text and execute nothing.

See [Gemini official API reference](https://ai.google.dev/api/generate-content), [image understanding](https://ai.google.dev/gemini-api/docs/image-understanding), [public OpenAI API documentation](https://platform.openai.com/docs/guides/images-vision) and [Ollama chat API documentation](https://docs.ollama.com/api/chat). Live provider quality, response time and particular model compatibility require the user's configured service; portable tests use injected test responses explicitly identified as test doubles. No live provider credential is embedded or required for offline mode.

## Optional Gemini Live spoken guidance

Run .\install.ps1 -LiveVoice to install local audio support (core dependencies include the WebSocket client). Set GEMINI_API_KEY as described above. Capture the app-owned practice workspace and explicitly enable mic. Click "Gemini Live guidance (30 sec)" and review the separate media consent. The application uses the official documented Gemini Live BidiGenerateContent API with model gemini-live-1, where eligible. By default it sends **one approved snapshot**, streams microphone PCM for up to 30 seconds (including connection setup), and plays the returned spoken audio. For the app-owned workspace only, explicitly check "Live app screen updates (~1 FPS)" and approve the separate continuous-media disclosure to include changing app-only snapshots, at most one per second. Every sample revalidates the exact target identity and control layout, and focus must remain within the selected workspace or console at each sample (other-window focus, changes or timeout stop streaming). The latest approved app capture can be shown in the console without enabling actions. No background, full-screen or other-window capture is available. Static Live guidance can also use an explicitly approved compatible read-only window or fresh classic Notepad draft. These sampled updates are not continuous video or a duplicate of Skydive inference.

Live guidance pauses all action approvals and blocks target changes, resume, capture and file dialogs until its worker has closed. A separate persistent microphone indicator shows when a media worker is active or being cancelled. It has no tools or desktop controls. Stop, Pause or Mute cancels pending media work and playback; resume and capture again for separately reviewed action suggestions. No audio files are saved. Use headphones because there is no echo cancellation. Driver operations may delay cleanup; a native capture already in progress may finish after Stop but its late result is discarded, never transmitted, and subsequent capture/stream attempts are blocked until it returns. No data can be recalled after authorized transfer. Check model availability, microphone/speaker permissions, Google pricing and data-use terms. Real provider/account and speaker/mic testing require authorized hardware and credentials; protocol and cancellation tests use test doubles, explicitly not a live-provider pass.

Official [Gemini Live API](https://aistudio.google.com/api-reference/live/bidi-generate-content).

## Optional local speech-to-action input

Run .\install.ps1 -Voice to add local speech dependencies. Obtain an appropriate language model from the official [Vosk models list](https://alphacephei.com/vosk/models), unpack it locally, and select its directory. Enable mic, press Record 5 sec, then inspect/edit the actual local transcript. Nothing is submitted until you click Suggest action. Mute or Stop cancels pending recording; no audio files are saved or sent. Requires an available microphone, a matching model and OS audio permissions. Live microphone/model performance is not verified by the cloud suite.

## Tests and limitations

    python -m unittest discover -s tests -v

Portable unit tests exercise immutable action proposals, cancellation, replay prevention, stale captures, provider request shape, remote consent, and strict input handling, and real local UTF-8 file roundtrip with no overwrite. Windows-only integration tests launch the actual native fixture, capture real pixels, use native Windows messages on the selected controls, and read back real state. A separate console integration test exercises the installed application entry path through its UI methods. Windows tests are skipped on Linux; a skip is not a pass. Separate opt-in external classic Notepad and read-only Paint/Calculator native tests run in hosted Windows CI; unsupported classic UIs skip explicitly rather than passing. No support claim may rely on a skip.

The feature comparison and acceptance gates are in [docs/COMPARISON.md](docs/COMPARISON.md). The control boundary and threat model are in [docs/SECURITY.md](docs/SECURITY.md). This is a bounded engineering candidate. It is neither a full-purpose desktop automation platform nor a parity or production-readiness claim.

To uninstall, close the app and delete the cloned project folder (including its .venv). Optional speech models/Ollama are separate installations; remove them separately only if you do not use them for other work.

### Windows packaged candidate (0.2.0)

The isolated Windows packaging workflow builds an unsigned x64 per-user setup
executable, including Python and the native workspace runtime, so a successful
artifact needs no separately installed Python. The workflow tests fresh install,
installed frozen GUI, verified native document revisions/export, exit, and
scoped uninstall before uploading an artifact. **Do not assume a passing
installer until the exact workflow run is green.** Use only the successful
run's artifact; do not bypass SmartScreen. The setup wizard can continue offline
or accept your own Gemini key for this process only. The Vosk model is separate.
See [Windows acceptance matrix](docs/ACCEPTANCE-WINDOWS.md).

## Real selected-desktop candidate (0.3.0)

The new isolated candidate uses the actual floating desktop task controller,
not the practice workspace, as the default installed and source entrypoint.
See the [real desktop task scope, consent, verification and limitations](docs/REAL-DESKTOP-CANDIDATE.md).
The earlier 0.2 proof is historical; this candidate requires its own exact
native, package and physical workflow results. Do not claim full Skydive parity.

### P0 standalone Gemini Live repair (0.3.1 candidate)

The Live button now defaults to a separately consented **voice-only** session:
no selected app or screenshot prerequisite. Optional screen attachment needs
an explicitly reviewed local preview. See [Live setup, diagnostics and test
boundaries](docs/GEMINI-LIVE-P0.md). This removes the earlier local gate, but
real two-way speech on Windows with the user's own key is required before
declaring P0 resolved.
