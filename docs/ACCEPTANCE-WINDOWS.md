# Windows acceptance matrix — candidate 0.2.0

This is a bounded independent Windows workbench, not an OpenAI product, nor a
claim of general desktop parity. Actual first-phase hosted CI is recorded in
run 52515113997 (main b59687f). Initial candidate hosted packaging run 52517354241 passed actual install,
frozen GUI/native workflow and scoped uninstall. Native run 52517354138 passed
the actual document workflow and five of six overlay checks; the topmost
style check failed and the corrected candidate requires a fresh hosted run. A unit test is
not equivalent to completing a real end-to-end user acceptance case.

| Case | Status | Evidence / limit |
|---|---|---|
| 01 Notepad open/type/save | PARTIALLY WORKING | Phase 1 actual compatible classic blank Notepad typing/readback passed; user manually saves, modern Notepad unsupported. Candidate separately saves app-owned document. |
| 02 Chrome search/summarize | BLOCKED | No browser actions or external browsing adapter. |
| 03 Identify app/explain visible content | PARTIALLY WORKING | Real selected workspace capture; remote analysis requires own key and live provider verification. Not arbitrary desktop. |
| 04 Actual desktop highlight | PARTIALLY WORKING | Actual native overlay focus/expiry/close/layout/coverage tests passed, topmost style failed on initial hosted run. Corrected implementation pending rerun. Restricted to owned workspace. |
| 05 Spoken Hinglish | NOT TESTED | Actual Google Live service and microphone not tested; no claim of language quality. |
| 06 Switch apps/transfer text | PARTIALLY WORKING | Explicit compatible target selection; no autonomous cross-app transfer. |
| 07 Interrupt and change objective | PARTIALLY WORKING | Phase 1 stale response and pause tests passed; not arbitrary multi-step agent. |
| 08 Recover unexpected dialog | PARTIALLY WORKING | Fail closed; no general dialog handling. |
| 09 Create folder/organize files | BLOCKED | No arbitrary filesystem automation. |
| 10 Guide unfamiliar app | PARTIALLY WORKING | Vision guidance on supported targets only; live provider unverified. |
| 11 Emergency shortcut | PARTIALLY WORKING | Esc/Stop in console; not global system-wide shortcut. |
| 12 API disconnect fail closed | PARTIALLY WORKING | Tested failure boundaries using transport doubles; live account/network disconnect not verified. |
| 13 Varied resolution/DPI | NOT TESTED | Native DPI-aware implementation; physical multi-resolution testing pending. |
| 14 Manual takeover | PARTIALLY WORKING | Native phase 1 pause/stop/revocation; user controls actual workspace. |
| 15 Verify completed task | PARTIALLY WORKING | Phase 1 native action/readback; actual candidate multi-revision file byte/hash verification passed (52517354138 and packaged 52517354241). |
| 16 Maintain task context | PARTIALLY WORKING | Candidate document task purpose and revision context; no general persistent conversation memory. |
| 17 Reject webpage injection | BLOCKED | No webpage ingestion; provider results treated as untrusted and only bounded schema eligible. |
| 18 Clean Windows install/operate | PARTIALLY WORKING | Actual initial hosted x64 installer, frozen GUI, native edit/save, exit and scoped uninstall/unchanged PATH passed (52517354241). Physical Windows 11 and hardened final candidate pending. |

Packaging workflow creates an unsigned per-user x64 installer using PyInstaller
and the pinned, signature-validated vendor Inno Setup compiler. It includes
Python/Tk and optional audio dependencies (Vosk recognition model is separate).
A user-controlled first-launch wizard accepts an optional Gemini key only in
process memory; no automatic provider call, no persistent credential file.
Eligible Google free quota is account-dependent. Review vendor data handling
before sharing a screenshot/microphone. No service credentials are included.
Do not disable Windows security features to install.
