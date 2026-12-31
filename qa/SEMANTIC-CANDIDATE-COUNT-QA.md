# Independent candidate-count and source-budget QA

Frozen before inspecting the implementation: 12 multi-domain evidence/candidate scenarios, compact UTF-8 SHA-256 `9b2514ca35e282dffab6e0d8cfd788c2e1b9036b64f12a86399bef6f9f1a3d1f`. Seven independently frozen semantic budget/target proposal probes: `f46881b8d8c2de6c48659636a223eb509f60aa627a60aacae7331cfcba2d466e`. Run from repository root:

```sh
python -B qa/semantic_candidate_count_fixture.py
```

All source claims, capability/model/provider responses, browser/native and output boundaries in this fixture are synthetic. No real Gemini, mic, Chrome, network or Windows native persistence tested here.

## Evidence ledger

11 reports parsed and validated; D05 strict Hindi-original/translation distinction remains explicitly blocked. Observed qualifying counts / requested (fixture sources):
- D01 0/3 (3); extremely short literal candidate names remain conservatively unverifiable.
- D02 0/3 (3); same model with two different prices is conflict, other candidate has insufficient RAM.
- D03 1/2 (3); conflicting price/language for another candidate.
- D04 1/3 (3); one unknown breakfast and one over-price.
- D05 blocked, no recommendation or report.
- D06 0/2 (3); nested Luma/Luma Pro names conservatively ambiguous; two true SKU identities cannot be established here.
- D07 0/3 (3); duplicate case/repost identity conservative ambiguity.
- D08 2/3 (2); user-requested candidate count is not source budget; exact shortage 1.
- D09 1/2 (3); free trial and unknown price do not count.
- D10 2/2 (3); duplicate same-title source not counted twice; threshold boundary included.
- D11 0/3 (3); conflicting learner-level evidence.
- D12 2/2 (2); both distinct candidates appear in the *same* source, second source is generic context.

These are safety maxima and exact arithmetic assertions, not unrestricted successful generalization. Ambiguous/short names and conservative conflicting-value rules intentionally under-count some genuine candidates; no padding or exhaustive real-world search claim. Independently validated source-count, count binding and target shortfall in every accepted report.

## Recommendation and immutable binding

Five tests: eligible recommendation suppressed when target unmet (D03, D08); ineligible recommendation rejected (D03 bad choice); valid full-target recommendation retained (D10, D12). Result independently revalidates against exact target; changing target causes validation failure.

## Semantic boundary and connected fixture

The initial WIP accepted an adversarial proposed third website despite explicit user limit of two. Both direct-ready and vocabulary guards were fixed, then all seven held-out semantic probes matched expected: two valid English/Hinglish ready; five malformed/unrequested count, over-budget or out-of-range proposals rejected. The direct-ready legacy research mode and search-only downgrade of an explicit candidate objective are refused.

Connected production semantic adapter → canonical command → native control scope → guarded runner test used a *synthetic* browser with three available sources. Exactly two approved source opens occurred; three requested, two eligible, shortfall one. One new report, 3312 mock bytes, was written through synthetic output evidence. The provider-facing planner never received local filename. The comparator's otherwise eligible recommendation was suppressed. Result message explicitly states target unmet, no further browsing authorized, and no overall recommendation claimed. A fixture query initially used a misleading adjective that conflicted with the legacy language parser; correcting that synthetic query (no frozen user prompt or expected result changed) produced the valid connected run above.

## Final source freeze

The exact saved runner was rerun after the last generic no-mandatory-predicate safeguard: same 11 validated + 1 blocked ledger outcomes, 5 recommendation and 7 semantic checks pass. Connected report now 3431 synthetic output bytes (new qualification/disclaimer wording); same two source opens, target 3, shortfall 1, no recommendation. Runtime result states distinct names qualified only under independently checked **reviewed mandatory predicates**, not verified full natural-language intent. Prior 23 user assertions plus subject-count/intent unit suites: 42/42 pass in the independent run.

Additional no-hard-predicate direct probe: “Find two vegan restaurants”, two captured menu claims containing beef and eggs, model omits all mandatory constraints. The initial ledger falsely counted both as qualified. Final frozen code yields zero qualified names, two unknown, exact shortfall 2, with and without an injected recommendation (suppressed). Exact parsed result revalidates. Existing local review is still essential: this does not prove that the AI correctly extracted every generic user-language constraint when it only supplies a partial set of reviewed rules. No further provider, browser or mic acceptance claim.
