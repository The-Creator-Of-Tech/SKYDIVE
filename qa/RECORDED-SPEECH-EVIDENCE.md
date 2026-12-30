# Recorded speech: actual offline exploratory gate probe

**Measured 2026-12-30, Linux cloud CPU environment; no Azure, no Windows,
no Gemini, no real microphone, and no desktop input.** The production source
under evaluation was the verified product revision
[eae398c154a6a175f9f6e323efc312242905c7c3](https://github.com/The-Creator-Of-Tech/SKYDIVE/commit/eae398c154a6a175f9f6e323efc312242905c7c3).
Native Vosk Python runtime version 0.3.45 was installed in isolated disposable
scratch and imported successfully. This is a bounded exploratory acoustic
probe, not an end-to-end acceptance result.

## Source and actual sample

The official [OpenSLR SLR104 Hindi-English test data](https://www.openslr.org/104/)
is CC BY-SA 4.0, published for the [MUCS 2021 challenge](https://navana-tech.github.io/MUCS2021/).
It contains human-recorded tutorial/technical speech, not a labeled
desktop-assistant command or wake-word dataset. The public official mirror
[Hindi-English_test.tar.gz](https://openslr.trmal.net/resources/104/Hindi-English_test.tar.gz)
responded to bounded HTTPS downloads. The complete 443,929,204-byte archive
could not be obtained within the transfer limit; the sequential prefix was
145,538,512 bytes, and several bounded suffix requests timed out or returned
HTTP 503. Complete aligned reference segments were not available in that
prefix. **No WER was computed.** Do not substitute the prefix digest for a
complete archive checksum.

The actual prefix SHA-256:
`ac36f894029ab978236ccc63156ffe35be8f6cbefc6b34c049c9f122998a62d5`.

Selection: first six complete WAV recordings in the official received
archive prefix having 16 kHz, 16-bit, mono PCM and at least 12 seconds;
two deterministic 4-second excerpts at 25% and 75% of each recording.
The 12 selected excerpts contain 48 seconds of human-recorded speech.
Their sample *inventory* SHA-256 (recording member name, start frame,
frame count, not a raw PCM checksum) is
`f496f9d0f39d2c89088e865d529647230ed11e6810fa815f501e183977a43abc`.
The exact prefix digest binds the underlying source bytes.

The production `LocalWakeCapture` processed these clips with synthetic
silence only around each excerpt; human speech was not synthesized.
It formed 13 finite VAD candidates. Each of three actual native Vosk models
processed those same candidate buffers through the production
`recognize_wake` and `recognize_follow_up` functions (26 native recognizer
passes per model). This offline probe did not release candidate audio to
a provider or execute any desktop operation. The clips have no verified
wake/intent labels or aligned reference transcripts; the language content
of each excerpt was not independently classified.

## Actual measured aggregate

| Official Vosk model (Apache-2.0) | Load wall time | Two matcher passes, wall time | Incidental leading wake matches | Incidental exact read-only reply matches |
|---|---:|---:|---:|---:|
| `vosk-model-small-en-us-0.15` (bundled) | 1.042 s | 44.899 s | 0 / 13 | 0 / 13 |
| `vosk-model-small-en-in-0.4` | 0.856 s | 34.520 s | 0 / 13 | 0 / 13 |
| `vosk-model-small-hi-0.22` | 0.763 s | 44.882 s | 0 / 13 | 0 / 13 |

These wall times are measurements of sequential local matcher processing
on the same limited candidate buffers in this run. They are not end-to-end
response latency, a representative performance benchmark, or a statistically
supported language accuracy ranking. Zero incidental matches are observations
from a small **unlabeled** sample; they are **not** a measured population
false-positive rate or proof that the system recognizes wanted commands.
No correct-command recall, mixed-language WER, semantic intent accuracy, or
real voice-to-action result can be inferred from these counts. Live ambient,
echo, replay, and speaker identity were not evaluated.

The complete source model archives were obtained from the
[official Vosk model catalogue](https://alphacephei.com/vosk/models) and
actually hashed. The US English model matched the existing reviewed pinned
digest. Indian English and Hindi are observed download digests, not independently
published vendor checksums:

- EN-US: `30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498`
- EN-IN: `20663dcac4d5cb783a579c54d98339344a688e4ec6e1b4a4b059fd1235454cc7`
- HI: `7c50a10866889f0ac21d912c20537a055a597ed09fc1d3e5bcd798f9f0017e48`

The original aggregate-only JSONL result in disposable scratch had SHA-256
`eba42abff359fcf5550c542355f7f261bf1970d793ea7eaddb81d135c3a99af6`.
No corpus, recordings, raw transcripts, or model archives are redistributed.

## Reproduce locally, if the exact inputs are available

`recorded_incidental_gate.py` implements the actual measured selection and
local matcher route with explicit local archive/model paths and SHA-256 checks,
no downloader. After the measurement, its selection and model tree/digest
validation were actually checked against the same local files, reproducing
the exact 12-excerpt inventory and all three source model tree bindings.
The entire decode was not repeated simply to make a new log.

Example (paths are placeholders for explicitly obtained local files):

```sh
python qa/recorded_incidental_gate.py \
  --prefix /local/official-test-prefix.tar.gz \
  --prefix-sha256 ac36f894029ab978236ccc63156ffe35be8f6cbefc6b34c049c9f122998a62d5 \
  --model vosk-model-small-en-us-0.15 /local/vosk-model-small-en-us-0.15 /local/en-us.zip 30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498 \
  --model vosk-model-small-en-in-0.4 /local/vosk-model-small-en-in-0.4 /local/en-in.zip 20663dcac4d5cb783a579c54d98339344a688e4ec6e1b4a4b059fd1235454cc7 \
  --model vosk-model-small-hi-0.22 /local/vosk-model-small-hi-0.22 /local/hi.zip 7c50a10866889f0ac21d912c20537a055a597ed09fc1d3e5bcd798f9f0017e48
```

The separate `recorded_benchmark.py` is a reference-aligned aggregate-only
runner supplied for when the complete official archive and references are
available. Its normalization/alignment and bounds have portable policy tests,
but its SLR104 WER run remains **BLOCKED** by the incomplete source transfer.

## Product status

This probe provides small-sample real human acoustic evidence independent of
a generated SAPI voice. It does not replace the successful installed Windows
SAPI/Vosk generated-speech checks or the still-blocked ordinary-user
Windows+real microphone+Gemini native desktop workflow. The default
bundled recognition model is unchanged; no model switches, lower confidence
thresholds, or expanded action authority follow from this experiment.
