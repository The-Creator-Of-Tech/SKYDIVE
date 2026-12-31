# Independent bounded compound sequence QA

The broad 10-case unseen corpus was frozen before being told the implementation
design. After the narrower standalone-Chrome design was identified, but before
new source was inspected, QA appended five additional held-out tasks targeting
that capability contract. Combined corpus: **15 tasks**, with compact
canonical UTF-8 JSON SHA-256:

`de0afe524845bd82eff9c2fc456e76488443947be6072b3914eccbf1e39747fd`

The original 10 broad cases remain unchanged. The five supplemental cases do not
represent general-purpose unbiased task coverage. Prompts and synthetic expected
response fixtures are stored in separate files; fixture responses were authored
after the blind prompts were frozen and are not actual model inference.

## Reproduce

```
python qa/semantic_sequence_fixture.py
```

This requires a normal writable temporary directory for one synthetic Notepad
editor test, which creates/cleans only its own temporary fixture file. It never
contacts Gemini, invokes real Chrome/Notepad or Windows filesystem APIs, and
uses no real credentials. The actual product's semantic decoder, canonical
sequence compiler, scope admission, sequence orchestrator and receipt checks
are exercised with synthetic external boundaries.

## Actual independent result

- 15 frozen adapter cases: **5 ready** structured sequences, **9 unsupported**
  reference responses, **1 privacy preflight** rejection with no synthetic
  transport. These are fixture-envelope compatibility diagnostics, NOT
  measured model generalization or intent accuracy.
- All five supported held-out sequences executed through the production
  runner using synthetic browser/model evidence:
  - G01: search → third organic result → source-bound summary → exact named
    direct file (mock output boundary).
  - S01: explicitly open Chrome → search → fourth organic result → summary.
  - S02 (Hindi): search → first organic result → summary → exact direct file
    (mock output boundary).
  - S03 (Hinglish): search → second organic result → summary → synthetic
    Notepad editor broker; actual portable temporary-file bytes independently
    read back, **not actual Windows UI/Notepad**.
  - S04: search → first result → verified back → third result → summary bound
    to the new source, not stale prior result.
- **8 independent lifecycle/runner tests passed**, covering those five
  workflows plus:
  - same original sealed sequence permit consumed one command; replay denied;
  - worst-case budget/order preflight, missing search dependency, missing or
    stale summary, forged native receipt, unsupported app rejected;
  - stale voice revision, cancellation, changed visible source and an
    out-of-grant ordinal destination stopped later action and prevented output;
  - no-save, multi-source draft and invented Notepad filename rejected;
  - local default leaf filled before trusted review, initial collision selected
    one exact numbered leaf; a destination colliding before execution stops
    without opening/searching browser or attempting native output;
  - simulated cancellation after output boundary reports possible file
    uncertainty, with exactly one output call and no retry.
- Tested payload boundaries: text-only semantic proposal never receives local
  output root/opaque workspace key/screen data; later source summary planner
  receives canonical summary request and exact visible fixture, no chosen
  filename or output path. The separate allowed public frame transfer is still
  scoped to the existing permission. Real provider transport and physical
  privacy behavior were not exercised.

The standalone-only design rejects cross-application structural compound
sequences, generic annotations, prior-result-only sequences without its own
search, mixed private/external actions and unsafe or ambiguous objectives. It
does not implement unrestricted multi-application planning. A model could
misinterpret a natural instruction or omit unsupported intent; exact local
numbered-plan review remains necessary, and actual semantic accuracy is
unmeasured. A completed sequence proof is bounded to its native receipts, not
factual truth of generated summaries.

Actual external Chrome/Notepad UI, human microphone, real Gemini, general
compound task completion and functional parity remain **unverified** by this
QA. Windows native CI evidence is reported separately by the release engineer.
