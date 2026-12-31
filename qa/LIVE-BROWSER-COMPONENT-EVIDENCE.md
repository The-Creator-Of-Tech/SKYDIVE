# Live browser component evidence (2026-12-31)

**Boundary:** real independent Dot Cloud Chrome navigation and rendered public
DOM/accessibility inspection, followed by an offline replay through the actual
SKYDIVE portable browser policy. This is **not** installed SKYDIVE action
execution, owned Windows Chrome, native UI Automation, an isolated Chrome
profile, a provider-generated plan, or an end-to-end voice workflow. No
operating-system protection or launch-token guard was changed. The exact tested
product revision was remote `b7a4354f397a9b58dd2908cf4919bcc1da2e8d38`,
local tracked recovery `723761b71405f96ba1e053672486df91de18e5e1`; the
`public_browser.py` Git blob matched GitHub
`1c0d9efa4fe1b5aae4759a7e998f9bd44ebca585`.

## Actual browser steps

1. Cloud Chrome (browser service, exact browser version not exposed in this
   recorded session) navigated to the public Google search
   `https://www.google.com/search?q=beginner+networking+course`. Actual result
   DOM contained exactly one each of `cnt`, `center_col` and `rso`. The
   results column had 21 direct DOM children, including empty spacer elements,
   an AI result block and repeated Web results headings. Public accessibility
   tree exposed an ordinary result title and About this result control, then
   intervening AI Overview and a later group with a second Read more link.
2. Captured the eight heading-bearing public result hrefs read-only. Exact
   first result URL has `?courseLang=en-US`; the Coursera category result
   has a search query, and a later Udemy href has a tracking query. Do not
   strip query parameters or skip a denied preceding result just to force an
   ordinal. These observations demonstrate real-world availability limitations
   of the deliberately conservative URI policy and strict organic prefix.
   DOM and cloud accessibility structure do not establish Windows UIA shape
   or viewport completeness. No actual ordinal was asserted.
3. Navigated the actual public observed plain Microsoft Learn result URL
   `https://learn.microsoft.com/en-us/training/modules/network-fundamentals/`
   through Cloud Chrome (not through SKYDIVE). AX title and heading
   Fundamentals of computer networking verified; source DOM showed Beginner,
   six units, 47 minutes and prerequisites None. Clicked the exact visible
   Introduction link using the browser service. The resulting real browser URL
   was `https://learn.microsoft.com/en-us/training/modules/network-fundamentals/1-introduction`,
   title Introduction - Training | Microsoft Learn, and AX main content
   displayed the Introduction lesson and learning objectives. No sign-in,
   purchases, downloads, personal-data captures, or provider calls performed.
   Web page content is untrusted data, not authority.

The Google browser session was signed in, so we did not export its full
accessibility tree, account controls, location, screenshot, or profile content.
Only public hrefs and relevant result structure are recorded; opaque tracking
identifier redacted in the reproducible fixture. No claim of anonymous search
or unbiased global ranking.

## Actual product policy checks

From repository root, run:

```
PYTHONDONTWRITEBYTECODE=1 python -m qa.live_browser_boundary_replay
PYTHONDONTWRITEBYTECODE=1 python -m unittest -q tests.test_public_browser
```

Observed: public query and exact search-source gate accepted; 8/8 recorded
destination verdicts matched the strict policy (5 allowed, 3 denied); 4/4
exact-title replay checks matched (fresh authorized, unapproved, stale,
ambiguous duplicate). Before redaction the exact tracked href also returned
False. Title replay uses actual public title and destination, with synthetic
DesktopFrame identity, geometry, bytes and timestamp solely for offline
policy testing. All 19 existing public-browser portable tests separately
passed. No navigation or network occurs in the replay.

Actual Linux desktop browser executable could not be exercised locally: the
installed `/usr/bin/chromium` launcher exited because
`/usr/lib/chromium/chromium` is missing. The Cloud Chrome service was therefore
the independent real browser surface. An actual authorized ordinary-user
interactive Windows Chrome run is still needed to validate exact UIA card
detection, selectable results, native navigation and installed app integration.
