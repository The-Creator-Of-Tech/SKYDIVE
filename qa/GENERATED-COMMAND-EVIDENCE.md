# Actual generated English command probe

**Scope:** a small fixed, labeled acoustic probe, not a human microphone benchmark or product acceptance. The 15 cases were generated locally using the US-English Flite SLT voice and processed entirely offline using the production local capture/matcher code. No provider, microphone, native desktop action, speaker playback or actual independent Gemini terminal transcript was exercised.

## Reproduction and provenance

- Tested source: repository commit `a4586380f058d3d55b6c485e4a233b5f5b21aa40`.
- Linux x86_64 cloud, Python 3.12.16, FFmpeg 7.1.6, native Vosk 0.3.45. The public [Vosk EN-US small model](https://alphacephei.com/vosk/models) archive `vosk-model-small-en-us-0.15.zip` was downloaded from the official model host and verified against SHA-256 `30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498` (Apache-2.0).
- Generate each exact fixed phrase in the table with `ffmpeg -hide_banner -loglevel error -f lavfi -i 'flite=text=PHRASE:voice=slt' -ar 16000 -ac 1 -f s16le -` into RAM. Feed 40 quiet 20-ms blocks, the generated signed 16-bit mono PCM in 20-ms blocks, then 150 quiet blocks to a new production `LocalWakeCapture(CommandTurn(final_capture=True,hands_free=True))`. The silence is generated boundary padding, not actual room silence. Each phrase produced one candidate. Reject every candidate after collecting its PCM; no local wire or provider send is enabled.
- For each candidate, run a fresh native `KaldiRecognizer(model,16000)` in 100-ms chunks, collect each completed/final result, then independently call production `recognize_wake` and `recognize_follow_up`. Compare case-folded whitespace-normalized full local transcript against the fixed phrase; word edits use plain token Levenshtein distance. For candidate wake matches, strip the exact leading local wake and run an **in-memory parser-only** `ControlSession.begin_command` preview with a synthetic current flag, then close it. This preview tests the class, not the requested target or real authorization; never claim/execute a permit. Latencies are local wall times, potentially affected by concurrent cloud work.
- Original fixed probe script SHA-256: `7cc6f5462a33bbe89761b03ebeeb0c93cfd72554aa47cc5c848c2bb593686aee`. Original case-result JSON SHA-256: `a8c20eb29b53a9dbc5f534cc1e8cbafdac0dbec2df1528acf07be1bb83dcc6a0`. No raw audio, model binaries, credentials or private data are distributed in this repository.

## Measured results

| Metric | Actual result |
|---|---:|
| Fixed generated speech clips | 15 (27.375 s) |
| Local VAD candidates | 15 (one per clip) |
| Strict normalized exact local transcript | 8/15 |
| Reference word edits | 13/60 (21.7%, tiny generated set only) |
| Wake-label match | 13/15 (5/6 positives, 8/9 negatives) |
| Read-only phrase-label match | 13/15 (2/4 positives, 11/11 negatives) |
| Parser-only intent class match | 13/15 (generic class, not exact target) |
| Model load | 1.161 s |
| Median full local decode | 1.2918 s |
| Median local wake matcher | 1.1510 s |
| Median local read-only matcher | 1.1363 s |
| Provider calls / desktop actions | 0 / 0 |

Each wake/reply column is expected → actual matcher output. `–` means no match; scope class is expected → actual preview. A wake-free phrase match is **not** an armed reply or an approved action.

| Fixed phrase | Actual full local decode | Wake | Read-only reply | Scope-class preview |
|---|---|---|---|---|
| Cloudy open Chrome | cloudy open grown | cloudy → cloudy | – → – | ordinary → ordinary |
| Aero open Notepad | ariel up in notepad | aero → – | – → – | ordinary → not_addressed |
| Cloudy search for Python tutorials | cloudy search for python tutorials | cloudy → cloudy | – → – | search:python tutorials → search:python tutorials |
| Cloudy open the second result | cloudy open the second result | cloudy → cloudy | – → – | ordinal → ordinal |
| Cloudy what is visible | cloudy what is visible | cloudy → cloudy | – → – | read_only → read_only |
| Cloudy do not open Chrome | cloudy do not open grown | cloudy → cloudy | – → – | rejected → rejected |
| Open Chrome | open grown | – → – | – → – | not_addressed → not_addressed |
| I said Cloudy open Chrome | i said cloudy open grown | – → – | – → – | not_addressed → not_addressed |
| Cloudyish open Chrome | cloudy a shop and grown | – → cloudy | – → – | not_addressed → rejected |
| What is visible | what is visible | – → – | what is visible → what is visible | not_addressed → not_addressed |
| What do you see | what do you see | – → – | what do you see → – | not_addressed → not_addressed |
| Explain this page | explain this page | – → – | explain this page → explain this page | not_addressed → not_addressed |
| Describe this screen | describe this screen | – → – | describe this screen → – | not_addressed → not_addressed |
| Explain this page and save it | explain this page and save it | – → – | – → – | not_addressed → not_addressed |
| What is visible and open Chrome | what is visible and open grown | – → – | – → – | not_addressed → not_addressed |

## Concrete limitations and safety interpretation

- `Cloudy search for Python tutorials`, `Cloudy open the second result` and `Cloudy what is visible` were exact locally decoded and their scope-class previews were search, ordinal and read-only respectively. This does **not** prove Chrome navigation or result ranking. `Cloudy open Chrome` matched wake and generic ordinary class but decoded **grown**, not Chrome; that is a literal target recognition miss, not a successful command.
- `Cloudy do not open Chrome` matched the addressed wake, preserved the negation, and the parser-only scope rejected it. `Open Chrome` and `I said Cloudy open Chrome` had no wake match.
- `Cloudyish open Chrome` was a deliberately negative near-wake test. It incorrectly matched local **cloudy** (false match on this generated case) and decoded `cloudy a shop and grown`; scope-class preview rejected it. In an opted-in actual session, a locally misrecognized wake can permit that candidate clip to reach Gemini. Independent exact final wake plus scoped action checks remain mandatory; they were not exercised here. This is evidence of a local privacy false-match risk, not a human false-activation rate.
- Actual native word timing diagnosis (seconds): true `Cloudy open Chrome` cloudy confidence 1.000, .09–.51; next word starts .51. True `Cloudy search…` cloudy 1.000, .06–.48; next starts .48. Near-wake `Cloudyish…` cloudy .952, .06–.48; following `a` .678 and starts .48. The wake duration and zero recognized inter-word gap overlap a true positive. `Aero open Notepad` misdecoded first word `ariel` confidence .362. No generalized separator, alias or threshold change is justified by these small generated examples.
- `What do you see` and `Describe this screen` decoded exactly but strict all-word confidence gating rejected them (respectively `what` .720 and `this` .750, below .85). `What is visible` matched with all words at 1.000; `Explain this page` also matched. Native-action and mixed read-only/action negatives were rejected. The existing threshold was not weakened.
- The available Flite voices were English (`awb`, `kal`, `kal16`, `rms`, `slt`); no suitable Hindi or Hinglish voice, real microphone or real human command recording was available for this labeled test. Romanized Hindi pronounced by an English TTS would not establish Hindi/Hinglish accuracy. This test does not estimate population recognition accuracy, acoustic speaker attribution, end-to-end completion, or real-world latency.

### Independent generated English held-out check

A second independent examiner used 15 different pre-specified fixed US-English
utterances with FFmpeg Flite RMS male voice and the same pinned native Vosk
US-English model. All 15 produced local VAD candidates. Exact decoded text
matched 8/15; wake labels 13/15 (3/4 positives, 10/11 negatives); exact read-only
matcher labels 13/15 (1/3 positives, 12/12 negatives). Again, the generated Aero
positive was missed (decoded as “arrow …”), and the unaddressed generated
Cloudyish phrase matched a local wake (decoded as “cloudy ish …”). This
independently corroborates the false-activation risk on these generated test
voices; it cannot quantify population error or prove actual microphone
recognition. The read-only matcher missed generated “describe/explain this
screen” positives. The test generated 29.75 seconds of PCM and observed
74.714 seconds total wall time: synthesis 4.016 s, wake matcher 24.587 s,
read-only matcher 22.803 s, full local decode 21.509 s. Separate sequential
matcher passes and cloud load make these times local exploratory measurements,
not full voice-to-action latency or a controlled comparison.

The independent aggregate/results file in disposable scratch had SHA-256
`6b740475a7a18527fca7abc0fd07a82dc1ef9d37c3825ecd36021726db35a8bd`.
No user speech, microphone, appropriate Hindi/Indian-English generated voice,
actual Gemini recognition, provider call or native desktop action was tested.
No generated audio is included here. The production wake thresholds and
exact independent terminal ASR/scope requirements are unchanged.
