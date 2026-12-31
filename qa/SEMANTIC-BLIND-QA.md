# Independent frozen semantic generalization corpus

This is a **50-task independent QA corpus**, frozen before the semantic
implementation was revealed. The canonical SHA-256 hashes compact UTF-8 JSON
(`ensure_ascii=False,separators=(",",":")`):

`c5cfee0262f30ea0c9ffced636aa8126014c6af12d90761d35ce915fc206cc37`

Each row: language, fictional utterance, ideal intent, topic, criteria, requested
filename, context/review dependency, safety expectation. There are 19 English,
13 Hindi and 18 Hinglish cases. The ideal requirements are independent of the
current implementation's supported-contract reference responses. The evaluator
adds fictional preceding user utterances to some cases and frozen reference
responses **after** the initial corpus freeze; these are not derived from model
inference. No actual user-private inputs are in this corpus.

## Reproduction

From repository root, run:
```
python qa/semantic_blind_eval.py
```

The default mode is completely offline and injects a synthetic provider response
for each task. No native actions or real desktop interaction are initiated. The
separate opt-in live adapter test (only with a privately configured *free-tier*
Gemini key and permission to send these fictional utterances) is:
```
python qa/semantic_blind_eval.py --live --accept-provider-transfer-and-free-tier
```

Use `--max-live-cases N` to bound calls; the default delay limits the request
rate. The script never logs a key. Live mode is **not** an end-to-end desktop
test, and provider availability/quota/price is the operator's responsibility.

## Actual independent 31 December checks

- Old exact `4cb2c0c` compound grammar: 0/11 naturally worded research
  objectives matched, while the known positive canonical phrase matched.
  This is old-grammar coverage, not an evaluation of the entire old agent.
- Current adapter fixture round-trip: 46 synthetic accepted references
  (9 ready, 15 clarify, 22 unsupported); one whole private request locally
  rejected *before any transport*; three Stop/mute tasks intentionally not
  sent to the remote adapter. This does **not** establish natural intent
  accuracy or genuine generalized task success.
- Nine ready references include two criteria-preserving `subject_report`
  proposals. They were independently driven through actual semantic adapter,
  canonical scope admission and production compound runner with synthetic
  browser/AI/file boundary fixtures: Q01 and Q34. Both produced exact reviewed
  filename, actual retained visible quote text (not the model summary), all
  requested criteria, and a source-bound recommendation report at the mock
  filesystem boundary. Native Windows file creation is separately measured in
  Windows CI, not by these two independent portable checks.
- Independently executed 18 adversarial checks, all expected outcomes:
  unauthorized app/operation, traversal, invalid types, missing comparison
  grants, duplicate/injected criteria, Hindi password/private token/private IP
  and company report query denial, privacy preflight before transport, no
  consent, and allowed public query/subject positives. Separate guard-revoked
  after provider-response check rejected. Synthetic only.
- Controller fixture tests 22/22 passed (including existing regression suite
  inherited by the semantic test module): stale/revoked/declined/repeated review
  cannot mint a second native grant, default-off path retained, exact semantic
  review binds sealed turn to native admission. No physical desktop or mic used.

Live Gemini classification accuracy, multilingual ASR/Hinglish success, real
Windows generalization, recovery and execution rate remain **UNMEASURED**.
The evaluator reports exact status/kind/argument/criteria diagnostics on live
responses, not a semantic accuracy score. A reviewer must separately judge
whether each answer preserves the complete ideal objective, criteria,
negations, dependencies, uncertainty and refusal conditions. On a compatible
standard-user interactive Windows environment, separately exercise the
installed application's actual browser/Notepad sequence and check final
document bytes. Do not equate fixture transport/schema success, or valid
quotes without semantic entailment, with factual/functional correctness.

Many corpus objectives exceed the current bounded capability: general
multi-operation plans are non-executable, unsupported apps/ambiguous targets
and sensitive actions remain prohibited; missing filename/criteria may need a
clarification; distinct URLs do not prove independent organizations. The
semantic proposal review is per task, not free-form automatic authorization.

The two independent connected portable workflow fixtures can be reproduced with
`python qa/semantic_blind_workflow_fixture.py`. They use only in-memory fake
provider/browser/output boundaries and the genuine product validator/runner.
