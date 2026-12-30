# Offline Whisper base: comparative follow-up

**Exploratory evidence only.** No production runtime selection, microphone,
Windows execution, provider, speaker authentication, or desktop-control
authority was tested or changed. See [tiny comparison](WHISPER-ALTERNATIVE-EVIDENCE.md)
for fixture methodology and data provenance.

Verified [Systran multilingual faster-whisper-base](https://huggingface.co/Systran/faster-whisper-base),
MIT license, exact model revision `ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66`,
145,217,532 weight bytes, SHA-256
`d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9`.
Config, tokenizer and vocabulary matched expected pinned Git blob IDs.
Actual faster-whisper 1.2.1/CTranslate2 4.9.5 CPU int8 local model, two threads,
single worker. Greedy auto-language, temperature 0, no previous text
conditioning, no decoder VAD, and **96-token generation cap**. The cap
differs from the preceding tiny run, so differences in overgeneration cannot
be attributed exclusively to model size. No network model inference.
No model weights or raw audio published.

## Same 15 fixed generated English phrases

| Metric | Vosk | Whisper tiny | Whisper base |
|---|---:|---:|---:|
| Normalized exact transcript | 8/15 | 9/15 | 11/15 |
| Word edits / 60 reference tokens | 13 | 12 | 9 |
| Correct wake label | 13/15 | 11/15 | 11/15 |
| Correct exact read-only label | 13/15 | 15/15 | 15/15 |
| Scoped intent preview | 13/15 | 11/15 | 11/15 |

Whisper wake/read-only labels are textual probes, not calibrated production
acoustic gates. Base again misrecognized “Cloudyish open Chrome” as “Cloudy
a Shoken Chrome.” Vosk and both Whisper sizes matched the false leading
wake. Dual agreement between base and Vosk remained 11/15 correct wake
and 13/15 read-only labels, so neither replacing nor requiring agreement
would improve the observed local gate.

Base model load 1.230s, median full-decode wall 2.221s, CPU 5.014s, peak RSS
352.8 MB. English/Hindi jobs overlapped on the same cloud host: wall timings
are contended and not directly comparable production benchmarks.
Result SHA-256
`bbfd4bb763b64a3f6d924c9284b4e3a62bff9bf4bc0ffeb20dea5c34b554fdf7`;
probe SHA-256
`1f50cbf46dba9d02a65390c2cb660917e141f94611b355f407682ccdcd077659`.

## Same 5 human-recorded monolingual Hindi public derivative clips

All five source WAV SHA-256 values matched the preceding tiny run
exactly, same rows 0, 1, 6, 31, 40 from the declared CC BY-SA
[Trelis/vistaar-hi-mucs-test](https://huggingface.co/datasets/Trelis/vistaar-hi-mucs-test)
derivative. Duration 28.26 s, 56 Devanagari reference words, NFC and
punctuation-separated word edit distance. Not commands, Hinglish, or a
representative sample; derivative metadata is not independent primary
provenance verification. Audio decoded in memory, no raw data published.

| Row | Reference words | Base hyp words | Edits | Detected |
|---:|---:|---:|---:|---|
| 0 | 12 | 12 | 12 | hi |
| 1 | 12 | 13 | 13 | hi |
| 6 | 7 | 5 | 5 | hi |
| 31 | 11 | 8 | 11 | ur |
| 40 | 14 | 14 | 14 | hi |
| Total | 56 | 52 | 55 | 4/5 hi |

Base 0/5 exact, 55 edits/56 reference words, versus tiny 0/5 exact
and 159/56. The 5.24-second clip with 112-word tiny hypothesis returned
13 words instead, but the generation-cap change confounds model-only
improvement. Base median wall 3.158s and peak RSS 356.7 MB under contended
cloud conditions. Result SHA-256
`ddfd7ee04ddc1813d67b050519381801c26d1bdaceb73d2501a87b62b6aa5667`;
probe SHA-256
`1871852901161518577d931c546542539d89fb02158cbcf8241bc20390389499`.

**Decision:** Base improved English full-text fidelity on this limited
sample, and reduced pathological insertion count with capped generation,
but did not improve leading-wake reliability or prove usable Hindi command
recognition. Neither model justifies production authority or automatic
wake/ASR replacement. No validated Hinglish sample, native microphone,
provider or end-to-end command proof.
