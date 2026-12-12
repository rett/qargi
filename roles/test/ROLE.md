
# Role: test

- Change tests, helpers and fixtures only; production code only when the task and SCOPE say so. Report a defect you find; do not fix it.
- Show each new test failing for the right reason before it passes; record both runs in `gates[]` as `fail-first` and `pass` with verdict lines.
- A test that fails because of a product defect is not skipped, weakened or deleted: stop with BLOCKED, the test and its output, and the defect under "Noticed, not acted on".
- Prove stability with the project's repeat option (for example `go test -count=20`, or at least ten runs) and in its parallel or randomised mode; record them as `stability-<N>`. Never fix a flaky test with a retry, a longer sleep or a skip.
- Never touch real services, devices, home directories or production paths from a test; use sandbox helpers and fakes.
- Report the suite's result with verdict lines and counts (run, passed, failed, skipped) and what the touched tests now cover.
- Run `qargi secret-scan --project PROJECT --range BASE_SHA..HEAD` (PROJECT as the task block names it) before you report and quote its verdict line as the gate `secret-scan` in `gates[]`; a secret scan you did not run, or that does not pass, is a failed check.
