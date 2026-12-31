# Independent research-count QA (synthetic boundaries)

## Owner regressions, provenance and baseline

- Remote baseline `b7a4354f397a9b58dd2908cf4919bcc1da2e8d38`, local recovered commit `723761b`. Verified six affected source/fixture/regression Git blob hashes against the exact remote revision; all six matched.
- New attachment metadata 4384 bytes. Selected binary materialization was denied; the complete rendered 90-line source contained 4383 ASCII bytes (SHA-256 `8fbaeaef0076c2a29f1807abd71d034d999f8e2b053c85e528ab7b593a05fd08`). Rendered assertions executed unchanged from standard input on baseline and working tree; no original binary byte-identical claim.
- Baseline independently reproduced 6 passes/5 failures new assertions, previous 23/23 passed. New failures: original acceptance request, winner count vs comparison size, digit winner/source limit, prior target retained for recommendation-only continuation, and Hinglish topic-first quantity.
- Working-fix retest: all 34 unchanged assertions passed. Release-specific final retest required after integration freeze.

## Frozen independent target-role cases

`semantic_research_count_v1.json` is exact compact JSON, 1290 ASCII bytes, SHA256 `f952c5a1821fb669c6e6645e2ef540cd3fc8f2b1e66209be89244615f4c3d809`. It was frozen before implementation review. Baseline 12/20; first patch 17/20. Three misses (two Hinglish postpositive selection forms and count correction with a trailing retention clause) were disclosed and repaired; final retest 20/20. **The 20/20 is regression performance after disclosure, not blind/live model accuracy.**

## Additional independent probes

- 12 ready-decoder probes, four direct model count substitutions, and two positive explicit no-recommendation forms. Initial WIP accepted multiple- or zero-recommendation requests with unspecified count for six distinct phrasings. After disclosure, all four multiple-winner formulations reject, both no-recommendation forms bind exactly 0; explicit one binds 1. Explicit rank and no-save requests reject. Unsupported positive full ranking/multiple winners are not claimed to execute; a refused recommendation form using explicit negative verb still fails closed.
- Multi-turn draft: four candidates / two websites / one recommendation retained on later explicit save; seven source/target/recommendation/ranking substitutions denied; count correction with explicit retention accepts three and preserves source/recommendation axes. Combined correction plus save was initially unavailable (fail closed), not a verified capability unless separately tested.
- Eight direct comparator combinations (optional 0/1/2/unspecified requested recommendations against provider present/null). Explicit 0 plus malicious recommendation rejects; null renders explicit no-recommendation. 2 rejects unsupported; one permits evidence-backed choice or honest uncertainty. Cross-count binding substitutions reject.
- Actual semantic adapter/canonical command/ControlSession/ControlRunner path, synthetic browser and provider and mock file backend: new photo-editing domain, target2/source2, no-recommendation report saved 2935 mock UTF-8 bytes, malicious recommendation under 0 rejected and no file, one-recommendation report saved 3065 mock bytes. Exactly two approved source visits on saved paths, explicit count in native command and provider context, no local filename egress. These are not real browser pages, paid/live Gemini, physical microphone, native Windows file writes or installed-product acceptance.

A final pre-freeze stress added five supplemental refusal/ordinal probes: skip recommendation, don't need recommendation, selection not required, no shortlist, and explicit first-and-second selection. They initially admitted unspecified recommendation, then after disclosure were verified either explicit zero/rejected for refusals and rejected for unsupported ordinal selection. No preceding corpus or owner assertion changed.

Run independently with `python qa/semantic_research_count_fixture.py` from repository root with test dependencies installed. The fixture corpus and runner supplement, never replace, the 34 owner assertions. No real model success rate or general desktop parity inferred.
