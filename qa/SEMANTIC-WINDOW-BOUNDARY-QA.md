# Independent reviewed-window intent regression QA

## Provenance

User attachment `test_skydive_window_intent(1).py` metadata reports 4,500 bytes. One selected attachment materialization attempt returned a fresh-workspace-directory reservation denial; no retry or alternative binary download was attempted. Complete Library-rendered text (109 lines, 4,499 ASCII bytes, without a trailing newline) was saved unchanged for logic verification. Its SHA-256 is `9ded32a4ded241cbaa6ce8204aa00dee4113ad650eee663751d401fd6477e1a0`. The one-byte discrepancy means exact original binary identity was not established; all 14 visible assertions are unchanged.

Baseline was the retained local tree f344e2d corresponding to published 0e7f6ca87fa2f77e7a237970894779d8b18932ca. The eight relevant Git blob hashes (fixture, corpus, semantic, controller, session, structural, selected pair, unified runner) were independently fetched from GitHub and matched 8/8 exactly.

Run: `python -B -m unittest -v tests.test_skydive_window_intent`.

Baseline: **6 pass, 8 fail**. Failures matched reported explicit exclusion good/bad, only-extra target, reversed order, wrong Hindi and Hinglish target, and negative Hinglish compare good/bad. This tests proposal reviewability, not live model, microphone, Windows desktop execution or file saving.

## Frozen supplemental proposals

24 further prompts frozen before reading new implementation. Canonical compact UTF-8 JSON digest: `ba11de79882a59b8224149a655cd96a164095494b727f95c312fe478c8090498`. Reproduce with `python -B qa/semantic_window_boundary_fixture.py`.

A corpus design defect was identified after initial run: the existing fixture exposes numbered pins 1–3 and named current, not pin 4. Cases A01, A02, A09, A10, A11, A13 and A14 conflate nonexistent pin 4 with a fourth approved alias. Frozen prompts, expected labels and runner remain unchanged. Do **not** count these seven as valid evidence of exact reviewed-set behavior; raw totals shown only for reproducibility.

Baseline raw 24: 5 positive supported, 4 positive blocked, 10 negative rejected, 5 negative reviewable. Valid 17 subset: 5/6 positive supported, 6/11 negative rejected, 5/11 negative reviewable. All calls inject synthetic model proposals; no actual screen, provider or actions, and each case checks provider decoder reached, no native actions or review budgets consumed.

## Fixed-source run before final freeze

User window tests: **14/14 PASS**, prior user eligibility/constraint assertions **9/9 PASS**, unchanged SHA-256 for both rendered extractions. The generic order, source-set, exclusions and negative-comparison fixes subsequently yielded **17/17 expected outcomes on the valid supplemental subset** (6/6 supported positive proposals; 11/11 unsafe-to-intent negative proposals rejected). Raw 24 = 6 positive supported, 3 positive blocked (invalid fourth-pin cases), 15 negative rejected, 0 negative reviewable. Frozen JSON and expected labels remain unchanged. The raw runner intentionally exits nonzero because its three confounded positives retain their original labels; this is not a success-rate claim for that invalid subset.

The independent review also probed a single-source request with extra sources, wrong active source, omitted required source, single-step degradation, omitted save, and explicit no-save. These proposal checks cannot prove actual model inference, full application control, human microphone recognition, actual Windows execution, or external browser/Notepad acceptance.

## Final freeze rerun

Exact source hashes rechecked; user window 14/14 and earlier user constraint 9/9 passed. The unchanged frozen supplemental raw result remained 6 supported positives, 3 blocked positives (invalid alias fixture), 15 rejected negatives and no negative reviewable; valid subset 17/17. Previous selected-session integration lifecycle 8/8 passed. An additional direct production proposal check verified that an explicit “Ignore pinned window 2” denies the extra source and allows the proper pair, that single switch plus deletion is refused (no deletion performed), and that an ordinary switch is reviewable. One novel elliptical “all reviewed windows but pinned window 3” correct proposal was conservatively blocked in the integrated probe, so unrestricted natural-language coverage is not asserted. No provider or native action was dispatched by these boundary probes.
