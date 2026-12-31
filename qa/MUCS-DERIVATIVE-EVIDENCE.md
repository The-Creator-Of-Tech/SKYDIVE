# Labeled human Hinglish — bounded offline evidence (2026-12-31)

**Actual offline native Vosk inference on new human-recorded labeled
Hindi-English clips; not generated speech, not physical mic, not Windows
desktop, not Gemini, not voice-to-action acceptance.**

## Data and measured selection

- Original dataset: [OpenSLR SLR104 / MUCS2021 Hindi-English
  test data](https://www.openslr.org/104/) — human-recorded technical spoken
  tutorials and aligned segments, CC BY-SA 4.0.
- Public derivative:
  [dianavdavidson/MUCS-Hinglish](https://huggingface.co/datasets/dianavdavidson/MUCS-Hinglish).
  Its card declares CC BY 4.0; the upstream CC BY-SA 4.0 restrictions are
  honored. No raw audio, transcript, speaker identifier, downloadable
  signed asset URL or corpus derivative is published in SKYDIVE.
- The public dataset viewer returned 3,136 rows in the test split. No
  credentials or paid API, no training rows or full corpus download. Fixed
  offsets 0, 800, 1600, 2400; scanned at most 15 rows per offset and selected
  the first three with mixed Devanagari/Latin reference tokens (3–30 words)
  and actual 1.5–9 s, mono PCM WAV at 16 kHz/16-bit. The selected test rows
  were 0, 2, 3; 800, 801, 802; 1600, 1602, 1604; 2401, 2402, 2403.
- **12 complete human recordings, 4 distinct declared speakers, 68.325
  seconds of speech, 144 normalized reference tokens.** WAV byte and
  normalized-reference SHA-256 values recorded per row in
  [recorded_mucs_derivative.py](recorded_mucs_derivative.py); these are
  observed viewer asset digests, not upstream vendor-signed checksums.
- The derivative isn't assumed to reproduce the previously incomplete
  official archive. It is a new bounded **labeled** test, not a repetition
  of the prior unlabeled [OpenSLR prefix](RECORDED-SPEECH-EVIDENCE.md) probe.

## Runtime

Linux x86_64, kernel 6.18.64, Python 3.12.16, actual Vosk 0.3.45 native
runtime. The exact currently bundled English wake model
[vosk-model-small-en-us-0.15](https://alphacephei.com/vosk/models) (Apache-2.0)
was downloaded into disposable scratch. Verified archive SHA-256
`30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498`
matched the existing production pin, then its complete tree was verified
against the archive; tree digest
`7135df8b02129ae4f474da8140c4c52048991100d210bd258a23fa57eda29cb7`.
No model installation into the product or gate logic change.

The actual new measurement used `qa.recorded_benchmark.aggregate` with
the selected labeled PCM samples and real native model. Normalization is
NFC, casefolded word tokens with punctuation separation, **strict script,
no transliteration**. The same finite clip bytes were also passed through
the real production `load_wake_model`, `recognize_wake` and
`recognize_follow_up` functions, without VAD re-framing or remote audio
egress.

## Measured results

| Metric | Actual |
|---|---:|
| Exact word matches | 12 |
| Substitutions | 132 |
| Deletions | 0 |
| Insertions | 47 |
| Strict-script corpus WER ((132 + 0 + 47) / 144) | **124.31%** |
| Devanagari reference words matched | 0 / 102 |
| Latin reference words matched | 12 / 41 |
| Other/mixed reference words matched | 0 / 1 |
| Reference action-word proxy preserved | 0 / 4 |
| Unmatched hypothesis action-word proxy | 1 |
| Reference negation/stop-word proxy | 0 |
| Unmatched hypothesis negation/stop-word proxy | 3 |
| Reference leading wake words | 0 / 12 |
| Actual local wake matcher acceptances | 0 / 12 |
| Actual exact read-only follow-up matcher acceptances | 0 / 12 |
| Offline model load | 1.338 s wall |
| Unbiased finite recognition | 47.466 s wall |
| Recognition real-time factor (wall/audio) | 0.695 |
| Load + decode CPU | 49.428 s |
| Process peak RSS (includes input preparation) | 236,748 KiB |
| Separate gate model load + both matchers | 98.006 s wall |

Critical-token proxy uses the existing aggregate runner's fixed token
lexicon and minimum edit alignment. It does **not** evaluate actual command
semantics. There were no labeled addressed assistant commands, no positive
wake samples, no true stop command, no replay/echo/ambient test. Zero gate
acceptances are observations on these 12 finite recordings, not a population
false-positive rate. Strict-script WER penalizes cross-script
transliteration; rates are also not representative of a population.
Timing measured on a shared cloud CPU while other development was active,
not production latency or a benchmark comparison against the prior samples.

This makes the limitation concrete: the English Vosk gate model is not a
reliable general Hinglish text transcriber. It remains only a narrow local
gate in the product; the model should not acquire greater command authority.
The configured independent final speech recognizer and live provider would
need separate actual labeled, addressed multilingual tests.

## Reproduction and scope

The new opt-in reproducer fixes the 12 measured row IDs, re-fetches only
those public audio assets after explicit `--allow-public-dataset-fetch`,
checks each WAV/reference digest before decode, and aborts instead of
substituting changed data. It runs only QA, not on application startup. Data
and references stay in memory; only aggregate JSON is printed. No raw clips
or transcripts are persisted.

Example (tester-supplied verified ordinary local paths):

```sh
python qa/recorded_mucs_derivative.py \
  --model /local/vosk-model-small-en-us-0.15 \
  --archive /local/vosk-model-small-en-us-0.15.zip \
  --allow-public-dataset-fetch
```

The actual measurement was executed via the corresponding in-memory
selection/aggregation and gate calls prior to freezing the reproducer.
The new script's local model-only validation was executed successfully
(no network or inference). Its full pinned replay is intentionally not
repeated solely to regenerate the same result.

No hardware microphone capture was attempted: the authorized cloud Linux
environment has no `/dev/snd`; the PulseAudio source query could not connect.
The personal Windows laptop was not used. Actual microphone acceptance
remains blocked until an explicitly authorized interactive Windows environment
with real mic and licensed/consented labeled utterances is available. The
new labeled mixed-speech result complements, rather than replaces, previously
measured [generated English](GENERATED-COMMAND-EVIDENCE.md) and
[human Hindi read speech](WHISPER-SMALL-EVIDENCE.md). It does not resolve
live Gemini, Windows browser, or unfamiliar desktop objective acceptance.
