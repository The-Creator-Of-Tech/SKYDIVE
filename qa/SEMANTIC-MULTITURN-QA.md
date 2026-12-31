# Independent multi-turn semantic draft QA

A second blind corpus was frozen **before** the structured pending-objective
implementation was inspected: 15 conversations, 44 utterances (6 English,
3 Hindi, 6 Hinglish conversations). Its compact canonical UTF-8 JSON SHA-256 is:

`d5b755075a1871747beaa939a04c634308f2bde386fada64b588c5d81beff94b`

Run offline from repo root:

```
python qa/semantic_multiturn_fixture.py
```

This checks the actual product's semantic proposal decoder, versioned draft,
local filename choice, controller no-save/cancellation path, exact existing
scope admission, and output-boundary behavior. All provider responses,
transcript evidence, filesystem/backend and noninteractive desktop fixtures are
synthetic. Reference model envelopes were authored after the independent
utterance corpus freeze to exercise the implemented contract, not to train or
measure a model. The script verifies the frozen digest and exact result counts.

## Actual results on the reviewed implementation

- **44 turns:** 39 injected provider responses validated (29 clarification,
  5 needs-filename, 3 unsupported, 2 ready); 2 sensitive requests rejected
  before transport; 1 explicit no-save cancellation processed locally; 2
  Stop expectations were deliberately not sent remotely and **voice stop ASR
  was not evaluated**.
- Five needs-filename fixtures proposed a free numbered filename before review
  when the initial leaf collided; all-collision tests failed closed. No extra
  scope grant or command consumption took place during proposal.
- The initial M03 source-count correction was rejected when the reference
  envelope used ordinary `refine`. Re-running with the documented explicit
  `replace` mode preserved former cost/age criteria and accepted the explicit
  count correction. The invalid refine-mode test remains a negative assertion;
  the frozen input corpus was not changed.
- Independent lifecycle tests: stale revision, dropped constraints/criteria,
  topic drift, unasked replacement, inconsistent source count and explicit
  no-save cannot admit stale ready output; local sealed-turn cancellation
  invalidates the previous draft/approval and expires it; simulated exclusive
  output race preserves original bytes and attempts exactly one chosen leaf
  (no retry); invented/unspoken model filename rejected while literally spoken
  filename accepted. All four lifecycle tests passed.
- No local output root, opaque native workspace key, screenshots or
  locally selected filename leaked in structured fixture payloads.
- Existing original frozen 50-task corpus still passed its unchanged
  digest and synthetic diagnostic counts.
- Independently reran 20/20 focused semantic/pending/controller unit tests
  after permitting their temporary-directory usage; read-only sandbox initially
  prevented those tests from creating the required temp folders, not a product
  failure.

A generic safe local filename, an explicit pending draft, and one exact local
review do not confer broad application permissions. A topic-derived custom
filename was requested in one scenario; the generic local default is offered
for review, so this preference remains only partly covered. The implementation
does not support arbitrary compound task execution or independent fact
verification; unsupported/unclear fixture outcomes are intentionally retained.

**Live natural-language inference, human Hindi/Hinglish ASR, actual external
Chrome/Notepad, physical Stop recognition and full Windows task completion are
unmeasured by this suite.** Do not count the 39 authored fixture responses as
model accuracy or 15 completed real tasks. Real provider and standard-user
interactive Windows evaluation remains separate.
