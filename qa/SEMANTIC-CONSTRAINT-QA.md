# Independent hard-constraint and correction QA

## User-supplied regression provenance and exact observed results

User attachment: `test_skydive_constraints.py`, Library metadata size 6,004
bytes, 137 rendered lines. Exact binary materialization was blocked; the
complete Library text read had no continuation and yielded **6,003 UTF-8
bytes**, SHA-256
`3774b031301a821d31af367447692ec20d69e13cac5cf1e45a29c97f583138be`.
The one-byte binary discrepancy is not explained or reconstructed. This is
the unchanged extracted source; all nine assertions were preserved. Do not
call its digest the verified original attachment binary digest.

Independently checked the six relevant source module Git blobs in isolated
local snapshots against their respective exact GitHub commits
`ccb7530f749d9b6223e81bc2b772ede0124879c4` and
`fa7c4a1456871c62e7a5cb0aa3c69f7bf5eaccc7`; all six per revision matched
the remote blobs. Independently ran unchanged extracted regression in both
isolated snapshots: **5 passed, 4 failed per revision**.

The failures were actual local parser/revision failures: a paid course,
English-only course and experts-only course were incorrectly accepted as
recommended candidate, and an explicit Hindi-to-English targeted change was
incorrectly rejected. After the implementation repair, the same extracted
source digest was checked again and all **9/9 passed**. No real AI/provider,
desktop or native save participates in these nine tests.

## Additional independent frozen requirements

Before reviewing the new implementation, QA froze 12 unseen broader
requirements/decision/correction prompts (5 English, 4 Hinglish, 3 Hindi),
canonical compact UTF-8 JSON SHA-256:

`29aea4eea31e3f6d333ebd60089eb95ef90d48bfb57f2b088912f2dbc6e48382`

Run from repository root:

```
python -m unittest -v tests.test_skydive_constraints
python qa/semantic_constraint_fixture.py
```

The second suite exercises the genuine parser, typed constraint/revision
validator and production report runner with authored synthetic model responses
and fictional exact source evidence. No network/provider call, microphone,
external Windows desktop or real output file occurs in this QA script. Expected
structured fixtures were authored after the blind prompts were frozen. This is
not model accuracy, ranking quality or semantic generalization measurement.

**Final actual offline results: 8/8 independent test groups passed.**

- Eight held-out cross-domain eligibility pairs (C01/C02/C03/C06/C07/C08/C09/C12):
  invalid candidate recommendation rejected in all eight; eligible alternative
  accepted in all eight when exact explicit evidence supports every hard or
  excluded predicate. Domains include open-source/offline apps, language and
  course difficulty, vegetarian ingredients and exclusions, Sunday availability,
  accessibility and closures, product properties, and numeric cost.
- C10: model omitted conflicting literal Friday/Saturday deadline evidence on an
  unconstrained criterion. Independent scan found both candidate-bound source
  quotes, blocked recommendation of the conflicted candidate and rendered the
  unresolved differing claims. Eligible alternative remained acceptable.
- Eleven additional adverse typed claims rejected as not established eligible:
  decimal threshold, same-sentence contradiction, free trial, Hindi subtitles
  only, indirect negation, closed Sunday, offline unavailable, wheelchair access
  prohibited, explicit waterproof=no, unknown price. Explicit egg-free exclusion
  correctly satisfied; contains egg violated. Model inference alone does not
  grant eligibility.
- C04 multi-sentence English rather-than correction and C11 Hinglish weekday
  replacement, plus Hindi/Hinglish literal language corrections, preserve all
  unrelated criteria, constraints and typed requirements. Negated, conditional,
  silent removal and unrelated deletion fail closed.
- C05 stronger free restriction can be added while preserving a redundant
  previously reviewed budget; unsupported change of predicate/relation does
  not silently remove the older bound. This is a conservative limitation.
- Recognizable omitted unmarked eligibility requirement cannot be bypassed by
  supplying only one typed hard rule. Explicit locally reviewed soft preference
  remains distinct from strict hard-only language.
- Held-out C01 actual product path: natural semantic fixture clarification,
  versioned typed requirements, follow-up exact save, canonical independent
  scope admission and subject comparison transport. Valid eligible selection
  produced 2,972 UTF-8 bytes at the synthetic output boundary; model selecting
  a trial-only candidate was rejected with zero output calls. The exact reviewed
  requirement list reached the comparator; filename/path was not supplied to
  the later source planner/comparator.
- Existing independently frozen 50-task and 15-conversation suites and old
  two connected report fixtures passed again. Reports now contain added
  eligibility/disagreement disclosure, so report text lengths may change;
  previously frozen prompts and outcome assertions were not altered.

## Limits

Typed hard/soft/exclusion rules bind to reviewed criterion IDs and exact
candidate evidence. Unknown and conflicting hard requirements block
recommendation. Independent literal comparison is deliberately conservative
and cannot infer arbitrary semantic entailment, aliases, all language
paraphrases, unlabelled attributes or factual truth of public claims. Exact
quotes and structured status do not prove the claims themselves are true.
Models can propose requirements and conclusions; explicit local review remains
necessary, and unknown/unsupported cases must clarify or refuse rather than
invent evidence. Explicit reviewed soft preferences are not hard exclusions.

Real Gemini intent or recommendation quality, real public-page interpretation,
human multilingual ASR, actual Windows Chrome/Notepad and general-purpose
desktop agent functionality remain **UNMEASURED by this QA**. Native Windows
CI results are separate evidence, reported independently by release engineer.
