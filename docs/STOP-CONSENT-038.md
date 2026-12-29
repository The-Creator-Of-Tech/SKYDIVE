# Stop/authorization race correction (0.3.8 candidate)

Independent QA reproduced in an actual controller-method test with a
test-only native adapter: generation 1, a confirmation dialog open,
emergency Stop increments generation to 2, old dialog returns Yes, and
old code could restart a worker at generation 3, issuing a synthetic
replace-text action. No physical user-input event was executed. This
is nevertheless a material human-control failure, not a harmless UI error.

Correction: capture the original controller generation before the modal
review begins. Recheck after consent and, critically, under the same
dispatch lock used by emergency Stop. A consumed UI stopped-status flag
cannot restore the old generation. The concurrent controller invalidates
the generation first when globally stopping; independent media-start
lease creation is also checked under that lock. A canceled media lease
cannot start a provider session. After this race, new work requires a
fresh review, not a click in the old dialog.

Regression tests force Stop while launch, exact local task, verified-draft
Save As, Live or ordinary-app consent is pending; assert no adapter/provider
dispatch. Also test stale dispatch after the UI has consumed the stop flag,
and that a genuinely new review can still start. Additional normal suite
coverage tests unchanged native/Live architecture. Boundary tests are not
physical Windows or real Gemini acceptance.

Historical v0.3.7 and older diagnostics must not be relied on for action or
Live acceptance. No new product features are claimed in this correction.
