# Actual validation record (Windows-first)

## Published baseline, 29 December 2026

The exact public [main commit ea38c96](https://github.com/The-Creator-Of-Tech/SKYDIVE/commit/ea38c96b986ead559671f4d291db40229f7bc15e), tree 0878cb263173c32841ff0eb2d655daf625836836, was independently tested and ran the actual hosted [GitHub Actions checks](https://github.com/The-Creator-Of-Tech/SKYDIVE/actions/runs/52513623951).

- Cloud Linux and independent QA: 68 tests, 62 passes, six platform/opt-in skips.
- Windows hosted core install script: 68 tests, **67 passed**, one classic Notepad test skipped by default because it is opt-in.
- Separate actual Windows native test suite: **5/5 passed**. The test creates visible real native Windows controls, captures actual client pixels, checks one-action consent, performs genuine native button clicks to count/reset, updates a multiline edit control, reads resulting native state, verifies closure and rejection, exercises console approval and performs user-directed text import/export.
- Separate hosted optional classic Notepad test suite: **3/3 passed**, including an actual newly launched compatible native external Notepad edit, verified note state and detach.
- Both CI jobs passed. Two earlier Windows attempts exposed actual startup-PID and transient-image approval issues; fixes were reviewed and the baseline rerun passed. No failed attempt was counted as a pass.

This evidence applies to the specified immutable baseline, not every Windows configuration. In particular, Windows 11 modern packaged Notepad/Paint/Calculator compatibility is not inferred from classic app tests. The bundled native workspace is the primary supported target. The actual provider account, optional voice microphone/speaker behavior, and comparative Skydive speed have not been verified on live production services or the user's physical machine.

Later candidate additions must pass their own exact CI. A skipped native test remains unverified.
