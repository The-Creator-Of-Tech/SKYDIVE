# Final language intent regression (31 December 2026)

The previous development candidate `3446141e16f6eae36b454f2282def5e24cba467d`
accepted four of ten owner regression scenarios incorrectly: the two tests
for missing or substituted Hinglish requested language, and two follow-ups
where the only new requirement could disappear. Independent baseline runs
reported six passing, four failing. The new correction uses the existing
locally registered ISO language labels plus adjacent language qualifiers
in ordinary English/Hindi/Hinglish word orders. It preserves the explicitly
requested exact typed hard language predicate and refuses omissions or
substitutions before a modern pending draft or report is admitted. Ambiguous
coordinated or explicit negative language conditions still require
clarification; unsupported composition is never silently changed.

The exact visible Library test rendering was placed at
`tests/test_skydive_language_intent.py` (5,918 ASCII bytes, SHA-256
`da0c521702ad6d007b4613bc799b6d9153f9438334e01534b9f208f4102583f8`).
The metadata reported a 5,919-byte original; selected binary transfer was
denied, so this records the 135-line visible extraction, not a verified
original-binary identity. None of the ten rendered assertions was weakened.
All 10 now pass, and the previous 34 owner regression assertions remain
unchanged and pass. Additional generic suffix, availability, substitution,
and unsupported-language-composition checks cover unrelated ISO labels.

Independent reviewer froze 23 additional synthetic language-intent probes
([corpus](semantic_language_intent_v1.json), SHA-256
`a7a5d83bebb733fac0c6505ecf61a104e1fd522f8ca1759497755a22dbf38692`;
[runner](semantic_language_intent_fixture.py)). Baseline was 9/23; after
the first correction 15/23; after the missed generic patterns were
disclosed and fixed, 23/23. This is a regression retest after disclosure,
not fresh blind model accuracy. The portable complete standard suite
independently ran 1,154 cases: 1,061 executed pass, 93 skipped. The initial
read-only attempt could not create required test temporary directories;
the permitted full rerun passed without altering the tests.

Optional prior historical synthetic runners are not represented as all
passing: `semantic_blind_workflow_fixture.py` has two unchanged baseline
failures; Q01's initial "Pick two ..." selection is conservatively rejected
under the newer distinct recommendation-cardinality contract, and Q34's
untyped report no longer recommends without independently qualifying
predicates. `semantic_constraint_fixture.py` retains one unchanged baseline
expectation mismatch (seven other tests pass): one of the two requested
subjects independently qualifies, so the stricter candidate-count policy
suppresses the old expected model recommendation while the report is saved
with the correct shortage. These historical assertions remain intact and
their failure is disclosed, not relabelled PASS. `semantic_sequence_fixture.py`
had a temporary-directory permission failure in the read-only environment;
the permitted exact rerun passed 8/8. These remain synthetic boundaries
and are not proof of actual desktop acceptance.

These are synthetic provider-schema and actual local production-validator
tests, not a live provider or physical microphone test. A known named
language, one of the recognized qualifier patterns, and an appropriately
typed reviewed criterion are required. The code does not infer arbitrary
language semantics, measure ASR accuracy, or replace explicit local review.
The installed full-causal release gate remains BLOCKED until an authorized
ordinary interactive Windows session, privately configured actual free
Gemini API, and appropriate microphone/test context are available. Refer to
[CONSOLIDATED-ACCEPTANCE.md](CONSOLIDATED-ACCEPTANCE.md) for the exact
standalone owner request and other independent acceptance procedures.
