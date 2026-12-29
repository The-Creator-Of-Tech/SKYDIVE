# Gemini Live same-key compatibility diagnostic (0.3.3)

Physical user report: v0.3.1 voice worked, v0.3.2 closed during setup with
WebSocket 1008 on the same key. This is not an independently observed provider
response. The only new setup field in audio-only speech-review mode is
`inputAudioTranscription: {}`. The endpoint, model, API-key header, system
instruction and audio response modality are unchanged. Google's public
Gemini Live documentation explicitly supports this field. Therefore the
close category alone does not establish its cause.

Choose **Live → Voice only — compatibility (no speech transcript)** to test the
exact audio-only setup used by v0.3.1. No screen or input transcription is
included. Listen for a response. Stop before making another controlled test.

Choose **Voice + reviewed spoken tasks (input transcription)** to test the
documented transcription profile separately, after explicit additional
consent. A spoken task still requires user review and selected-app task
authorization. No silent retry, model substitution, account or key rotation.
Typed tasks are available with the compatibility voice profile; spoken task
review is not available in that profile.

The status reports a fixed profile name plus sanitized setup/stream stage and
finite error category. Provider raw close reason, API key, screenshots and
audio are never written to logs. WebSocket 1008 during setup is a broad
provider policy close; no particular account/model/region cause is inferred.
A provider inactivity timeout after connection isn't the same as this setup
rejection. Actual same-key connection and voice behavior must be tested by
the user on their Windows device.

Optional **Settings → Check configured key access (no audio)** sends one
explicitly initiated authenticated Google model metadata GET. A 200 response
only confirms metadata visibility, not access to a Live session. It never
opens microphone, sends a prompt or automatically retries. No key is logged.

Public API references:
- https://aistudio.google.com/docs/models/gemini-live-1
- https://aistudio.google.com/docs/live-api/capabilities#audio-transcription
- https://aistudio.google.com/api-reference/live#websocket-close-codes
