# Gemini Live P0 — standalone audio conversation (0.3.1 candidate)

The prior v0.3 Live button refused to start without a selected app and local
preview. That was a local prerequisite, not a verified Gemini authentication
or WebSocket failure. This update removes it: Live defaults to audio-only.

1. Open Settings and configure your own Gemini API key locally (process
   memory only; no key committed, printed or put in the URL).
2. Click **Live**, leave **Voice only** selected, and review explicit consent.
   No app, screenshot, native control or screen capture is needed.
3. Choose the maximum session duration, default 120 seconds. Voice-only
   local budget 30–300 seconds; optional separately approved selected-app
   screen budget 30–120 seconds. Stop earlier anytime. No automatic renewal,
   retry after quota or paid-model fallback.
4. Speak naturally. Actual mic PCM and Gemini PCM reply drive the displayed
   activity; no fabricated voice or waveform. Visible status remains until
   microphone/socket/frame cleanup actually completes.
5. If it fails, Details/Activity opens to a sanitized stage-specific diagnostic
   rather than a generic error or hidden screen prerequisite. Check the reason
   before retrying; quota, account/model access and network failures may need
   different remedies. Stop disarms new capture; an in-flight network packet
   cannot be recalled.

Only if desired, select a supported app and View its local preview before
starting an optional voice + selected-app guidance session. Screen sharing
is off by default, at most one frame/sec on current authorized foreground
app; changing target/scope stops it. Standalone voice never calls the desktop
capture adapter. Voice guidance and ordinary desktop action tasks remain
separate in this P0 fix; concurrent voice correction/action and broader
authorized continuous desktop vision are subsequent priorities.

## Public protocol / quota
Official Google sources: [Gemini Live 1 model](https://aistudio.google.com/docs/models/gemini-live-1),
[Bidi WebSocket API](https://aistudio.google.com/api-reference/live/bidi-generate-content),
[Live capabilities](https://aistudio.google.com/docs/live-api/capabilities),
[session duration](https://aistudio.google.com/docs/live-api/session-management),
[rate limits](https://aistudio.google.com/docs/rate-limits#gemini-live-1),
[API key guidance](https://aistudio.google.com/docs/api-key).
The fixed public model is gemini-live-1 via the official v1beta
BidiGenerateContent WSS endpoint; API key sent only in official auth header.
Audio input is PCM16 little-endian mono 16 kHz and output PCM16 mono 24 kHz.
Free tier is documented for eligible projects; actual account/model access,
regional availability, quotas and usage charges depend on the user's project.
Google's free-tier content may be used to improve products. No paid fallback,
credential rotation, quota bypass or silent provider substitution.

## Verification boundaries
Portable tests exercise the actual controller routing and strict protocol
with explicitly mocked transport/audio devices. The hosted installed lifecycle
test exercises the real Live button without selected app or key and verifies
the distinct local missing-key diagnosis, not a network or audio success.
Actual Win11 two-way conversation, account entitlement and physical mic/playback
must be tested with the user's own locally entered key and consent. P0 is
**not resolved** until that real test succeeds; no simulated speech counts.
