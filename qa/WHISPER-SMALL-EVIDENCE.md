# Offline Whisper Small: comparative follow-up

**Exploratory evidence, not production adoption or complete voice-to-action testing.**
Same fixtures and selection as [tiny](WHISPER-ALTERNATIVE-EVIDENCE.md) and
[base](WHISPER-BASE-EVIDENCE.md). No microphone, Windows desktop execution,
provider inference, speaker authentication, or new computer-control authority.

Verified [Systran multilingual faster-whisper-small](https://huggingface.co/Systran/faster-whisper-small),
MIT license, exact model revision `536b0662742c02347bc0e980a01041f333bce120`,
483,546,902 weight bytes, SHA-256
`3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671`.
Config, tokenizer and vocabulary matched expected pinned Git blob IDs.
Actual faster-whisper 1.2.1/CTranslate2 4.9.5 Linux CPU int8 local model,
two threads, single worker, greedy auto-language, temperature 0, no
previous text conditioning, no decoder VAD, 96-token generation cap
(same as base, different from tiny). No network model inference,
model weights or raw audio published.

## Same 15 fixed generated US-English fixtures

| Metric | Vosk | Whisper tiny | Whisper base | Whisper Small |
|---|---:|---:|---:|---:|
| Normalized exact transcript | 8/15 | 9/15 | 11/15 | 9/15 |
| Word edits / 60 reference tokens | 13 | 12 | 9 | 8 |
| Correct wake label | 13/15 | 11/15 | 11/15 | 12/15 |
| Correct exact read-only label | 13/15 | 15/15 | 15/15 | 15/15 |
| Scoped intent preview | 13/15 | 11/15 | 11/15 | 11/15 |

Whisper wake/read-only labels are textual probes, not calibrated production
acoustic gates. Small rejected the previous shared false local wake match:
“Cloudyish open Chrome” became “Claudia Schopen-Grohm”, not the leading
wake. But it missed 3/6 genuine addressed phrases (Aero→Arrow,
Cloudy→GLaDi, Cloudy→Bloody), leaving only 3/6 true positives. All nine
negative labels were rejected. Both-gate intersection with Vosk still had
12/15 correct wake labels (Vosk alone 13/15) and 13/15 correct read-only
labels. It would introduce additional missed routine requests. No inference
from one near-wake fixture to general robustness.

Model load 1.692s, median full decode wall 7.281s, CPU 14.595s, peak
RSS 639.2 MB. Separate English/Hindi jobs overlapped on the same cloud
host; timing is contended, not production end-to-end latency.
Result SHA-256
`6404dea82b5f82857cfb38f0a957891a6d1bc45ec13e33bd3e7efeafb57e0f9c`;
probe SHA-256
`ba57dc4b5cbf2e97fccd2f7245989f5c29a442667092d2124fa2d7e1a2f01b88`.

## Same 5 human-recorded Hindi derivative clips

Source SHA-256 for all five WAVs matched both preceding runs exactly,
same rows 0, 1, 6, 31, 40 of the declared CC BY-SA 4.0
[Trelis/vistaar-hi-mucs-test](https://huggingface.co/datasets/Trelis/vistaar-hi-mucs-test)
public derivative; read speech, not commands or code-switched Hinglish.
28.26 s, 56 Devanagari reference words, NFC punctuation-separated word
edit distance; no raw data saved or published.

| Row | Ref words | Small hyp words | Edits | Detected |
|---:|---:|---:|---:|---|
| 0 | 12 | 10 | 12 | hi |
| 1 | 12 | 11 | 8 | hi |
| 6 | 7 | 6 | 3 | hi |
| 31 | 11 | 10 | 4 | hi |
| 40 | 14 | 11 | 9 | hi |
| Total | 56 | 48 | 36 | 5/5 hi |

Small 0/5 exact, 36 edits/56 reference words (64.3% sample edit rate),
versus base 55/56 and tiny 159/56; Hindi language detection 5/5 vs base
and tiny 4/5. Median wall 10.498s, peak RSS 639.8 MB, concurrent
environment. Actual improvement but still not reliable command
transcription. No Vosk Hindi comparison, representative language
population or actual Hinglish claim.
Result SHA-256
`a675baddfce54448c5e9fff7807696290753eb6e52c7ccb7ea60f92a2bbebc03`;
probe SHA-256
`b177f6b7a753b8655bcdd17f114dafa52856a1be78736a3f04bfee6778396acb`.

**Decision:** Small offers evidence of better word edit rate in this
sample, and rejected one shared false wake, but it misses half the six
positive wakes, is substantially slower/larger, and does not prove
reliable multilingual desktop-command recognition. No automatic gate
replacement, required dual gate, package expansion, or new action
authority on this evidence. An explicitly requested offline transcript
preview remains experimental and would require direct user validation,
safe output caps, genuine multilingual command fixtures and acoustic
testing on target hardware before production release.
