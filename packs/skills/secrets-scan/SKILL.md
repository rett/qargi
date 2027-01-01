---
name: secrets-scan
description: Run qargi secret-scan over your commits and quote its verdict line as the gate secret-scan.
---
# Secret scan

- Run `qargi secret-scan --project PROJECT --range BASE_SHA..HEAD`. Quote its verdict line as the gate `secret-scan`.
- A scan not run, skipped or not passing is a failed check, never `not run` or `pass`: report BLOCKED.
- A hit: rewrite your commits not handed back, taking the secret out; report that and its kind, never its value.
- Never allowlist a finding: reword the text that raised the false alarm.
- A pass is a hint. The lead scans again.
