# Offline multilingual ASR alternative: actual exploratory evidence

Status: **experimental benchmark only**, not a shipped command gate or provider
integration. Neither microphone, native Windows execution, Gemini, speaker
authentication nor complete end-to-end desktop operation was tested here.

## Runtime and provenance

- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) 1.2.1,
  CTranslate2 4.9.5, CPU int8, two threads, single worker; Linux x86_64,
  Python 3.12.16; FFmpeg 7.1.6. Model loaded from verified local files only.
- [Systran multilingual Whisper tiny](https://huggingface.co/Systran/faster-whisper-tiny)
  MIT license, pinned revision
  `d90ca5fe260221311c53c58e660288d3deb8d356`; 75,538,270 weight bytes,
  SHA-256
  `dcb76c6586fc06cbdac6dd21f14cfd129cc4cdd9dce19bf4ffa62e59cbe6e6d1`.
  Config, tokenizer and vocabulary matched their pinned Git blob IDs.
  No account, billing or cloud transcription. No models or audio committed.
- Auto-language transcription, greedy beam 1, temperature 0, previous-text
  conditioning disabled, decoder VAD disabled; input already bounded by
  production local VAD on generated command cases. Processing is offline.
  The PyAV 19.1 compatibility failure for file-like audio decode was worked
  around with FFmpeg memory conversion to mono 16-kHz PCM.

## Same 15 previously labeled generated English clips

The fixtures, fixed Flite SLT US-English voice and previous Vosk evaluation are
defined in [GENERATED-COMMAND-EVIDENCE.md](GENERATED-COMMAND-EVIDENCE.md).
This rerun used 27.375 seconds of generated speech, each sealed candidate
passed to the actual model. Text matching uses the existing leading-wake
and exact read-only-phrase matchers, **not** the production Vosk acoustic
confidence gate. No action or provider upload; classification preview only.

| Metric | Previous Vosk | Whisper tiny |
|---|---:|---:|
| Normalized exact transcript (edge punctuation removed, case folded) | 8/15 | 9/15 |
| Word edit operations / reference tokens | 13/60 | 12/60 |
| Correct wake label including negatives | 13/15 | 11/15 (text only) |
| Correct read-only phrase label including negatives | 13/15 | 15/15 (text only) |
| Offline intent-class preview correct | 13/15 | 11/15 |
| Median full decode wall seconds | 1.292 | 1.174 |
| Median full decode CPU seconds | not measured in comparable form here | 3.059 |

Whisper model load 0.692 s; RSS before/after load 73.7/145.5 MB; peak process
RSS 273.1 MB (Linux RSS, decimal bytes). Its literal exact score is 0/15
because terminal punctuation differs from fixtures; the normalized score is
the more useful comparison. These are single-environment small-fixture times,
not population accuracy or latency estimates.

Important failures: Cloudyish open Chrome became “Cloudy a showpin' grown.”
and **both** algorithms matched the wake. The genuine “Cloudy search for
Python tutorials” became “Blowdy search for Python tutorials”, and Aero became
Arrow. Both-gate intersection remains 11/15 wake-label correct and 13/15
read-only-label correct, so requiring agreement does not remove the observed
false wake and rejects additional genuine requests. In contrast, “Cloudy open
Chrome” was correctly transcribed by Whisper where Vosk's full transcript
had “grown”.

Aggregate scratch result SHA-256
`c918165224526eb87cbd43c7267e7cebae935207d9f6272aacde53fab72c990e`;
probe script SHA-256
`989caedfb35e3cc4635c0eb6073f4256a926e46eb3e0a385ecb3ab2fbc606c2e`.

## Human-recorded monolingual Hindi exploratory check

Public [Trelis/vistaar-hi-mucs-test](https://huggingface.co/datasets/Trelis/vistaar-hi-mucs-test)
derivative declares CC BY-SA 4.0 and Hindi speech; it is not the official
original benchmark and its source attribution is taken from that public card.
Used its publicly accessible test rows API, selected the first five distinct
Devanagari references in row order with actual duration 1–12 seconds
(rows 0, 1, 6, 31, 40), decoded audio bytes in memory; no audio or reference
transcripts persisted. This is read speech, not commands or code-switched
Hinglish. NFC, punctuation-separated whitespace/token edit distance preserves
the original script. No agent-side action matching used as a success metric.

| Row | Duration s | Ref words | Hyp words | Edits | Detected language | Decode wall s |
|---:|---:|---:|---:|---:|---|---:|
| 0 | 6.02 | 12 | 12 | 12 | hi | 1.698 |
| 1 | 5.24 | 12 | 112 | 112 | hi | 2.282 |
| 6 | 3.80 | 7 | 10 | 10 | hi | 1.168 |
| 31 | 4.32 | 11 | 9 | 11 | ur | 1.022 |
| 40 | 8.88 | 14 | 11 | 14 | hi | 1.375 |
| Total | 28.26 | 56 | 154 | 159 | 4/5 hi | median 1.375 |

Exact 0/5; 159 edits/56 reference tokens (can exceed 100% because
insertions count); peak RSS 277.8 MB. The extreme 112-word hypothesis on a
5.24s clip illustrates unsafe overgeneration. Tiny has not demonstrated
reliable multilingual command understanding. The sample is tiny, limited to
available public derivative rows and not representative of a language
population. It is not compared to a Hindi Vosk model here. No claim of
Hinglish accuracy: locally available Flite voices are English only; official
OpenSLR mixed-language data/reference access was incomplete in the prior
bounded attempt; gated derivative access was not bypassed. No real mic or
provider credentials used.

Aggregate scratch result SHA-256
`84e59984e07087cacf3de0811a312887732ef64c1fc450c143d1a4bae3e645e1`;
probe script SHA-256
`b1b995978beaa7dd1395bfda293ab27526a5155104433699fcf6c498091cd667`.

## Decision

Do not replace the production local wake/read-only gate or add a mandatory
dual gate on this evidence. It misses deliberately spoken wakes and shares
the false local candidate recognition (which can cause clip egress), while
Hindi overgeneration makes direct command authority inappropriate. An
optional explicitly requested, isolated offline transcript *preview* could
eventually assist users without provider access, but it must never create
computer-control authority or alter the existing deliberate-capture and
independent terminal-ASR boundary. More representative recorded positive and
negative utterances, accents, noise, bilingual switching and real Windows
microphone/latency evaluation are required before selecting a production
alternative.
