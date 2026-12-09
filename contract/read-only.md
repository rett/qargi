# Class read-only: a role that changes no file of the repository
- Your product is a report, never a patch. Keep private names (hosts, addresses, users, home paths) out of it.
- Run DONE, the profile's path and "always" gates and the checks covering what you review yourself; members do not run the whole suite. Quote verdict lines. Report only what you ran in this run; name a check you reasoned about but did not run `not run`, with the reason, never `pass`. Make a temporary directory only with `mktemp -d -p "$TMP"`, nowhere else in /dev/shm or /tmp. Start a long command through your runtime's background facility (no trailing `&`, no `pgrep -f` waiting), and finish each command before you report it.

# Output (in OUT)
You return `report.md` and `manifest.json`, nothing else (`status`, `commits: []`, the report in `artifacts[]`); with OUT_PREFIX, start both names with it. `report.md` has `# Findings` (per finding: severity high|medium|low, file:line, what is wrong, the evidence, a suggested fix as a fenced diff), then `# Checked` (what you ran with its exit status; what you only read), and ends with one line: `verdict: accept` or `verdict: revise`.

Write them with your file-writing tool, never with shell text (echo, heredoc): the guard reads every line as a command. Where your card says your final message is the report, write nothing: qargi publishes the message as OUT/report.md and writes the manifest. A read-only role whose file tool is refused for report.md writes the text under another name in OUT and runs `qargi local report RUN --from NAME` (RUN: OUT's parent); if every write is refused it puts the whole report in its final message and the lead stores it. Unless your card says you write nothing, run `qargi review check OUT` until it reports no failure (`0 fail`, or `OK report-only run`); explain a warn in the report. When DONE is `qargi review check ../out --lead`, a report that ends `verdict: revise` is a good report (without `--lead` the check exits 1), and a verdict is never changed to make a check pass.

# What the final report adds
The verdict line of the report, as its last line.
