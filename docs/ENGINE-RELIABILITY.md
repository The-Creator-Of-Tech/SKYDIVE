# Local desktop interaction reliability

This feature branch adds conservative selected-window metadata normalization, local addressed clip recognition without an idle Live socket, and explicitly typed/voiced ordinary navigation requests bound to the reviewed window and native postconditions. It retains the existing local consent, sensitive operation review, cancellation and native verification gates. Only a confirmed integer zero returned by UI Automation without a default can corroborate a null non-root HWND; root/foreign/stale metadata cannot become new authority. Failed no-input preflight allows another deliberate request, whereas uncertain state or dispatch requires renewed review.

The public source excludes experimental alternate-search integration. The optional longer local-clip session has explicitly described scope and request limits; separately authorized Live frame streaming remains short-lived.

## Cloud tests
The active suite on Linux completed 1,309 cases: 1,225 passed, 84 skipped, zero failures or errors. A separate focused 33-scenario headless comparison of a private evaluation baseline and corrected candidate identified 5 repaired failures; all 33 candidate assertions passed. Those synthetic boundaries are not actual Windows desktop, microphone, provider or installation acceptance. No full Skydive parity claim. The included matrix script runs named test assertions individually and records expected behavior, before/after status and actual output. Use an isolated copy with the same test assertions in both versions for meaningful regression comparisons.

## Research
- [Microsoft UI Automation element properties](https://learn.microsoft.com/en-us/windows/win32/winauto/uiauto-automation-element-propids)
- [Retrieving UI Automation properties without defaults](https://learn.microsoft.com/en-us/windows/win32/winauto/uiauto-propertiesforclients)
- [Native UI Automation control patterns](https://learn.microsoft.com/en-us/windows/win32/winauto/uiauto-controlpatternsoverview)
- [Python ctypes representation](https://docs.python.org/3/library/ctypes.html)
- [Gemini Live session management](https://ai.google.dev/gemini-api/docs/live-session)

## Windows gate
Before a product release, test the exact executable with an ordinary Windows user, a freshly selected benign window, actual verified before/after UI state, two deliberate audio commands (and a typed command) in one session, cancellation, and expiry. Never substitute a synthetic boundary or an app launch for actual action verification.

## Absolute consent deadline and cleanup regression
Local addressed sessions now enforce the absolute monotonic consent deadline at the device and recognition worker boundaries, independent of periodic owner wake-up. Stop and gate closure still immediately revoke admission; no extra permissions or retries. Cleanup errors cannot bypass asynchronous worker cancellation. See [Python time](https://docs.python.org/3.12/library/time.html) and [asyncio tasks](https://docs.python.org/3.12/library/asyncio-task.html). Four new synthetic scenario comparisons: three baseline failures repaired and one unchanged PASS. Combined 37/37 compared scenarios, 8 repairs; public Linux active suite 1,313 cases, 1,229 passed and 84 skipped. Native Windows and microphone acceptance remains pending.

## Typed local-only route isolation
A typed navigation envelope now requires exact local object identity plus its existing shared revision. The typed route discards stale evidence when selected app or pending objective changes, rejects provider-planning entry independently, and excludes typed text from future semantic context. See [Python data-class value equality](https://docs.python.org/3.12/library/dataclasses.html) and [object identity](https://docs.python.org/3.12/reference/expressions.html#is-not). Eight new synthetic controller/consent scenarios: six baseline failures repaired, two unchanged passes. Combined 45/45 compared scenarios and 14 repairs. No native desktop or provider acceptance claimed.

Public Linux active suite after route isolation: 1,321 cases, 1,237 passed, 84 skipped; zero failures/errors.
