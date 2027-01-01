# Security

## Reporting a problem

Please report a security problem in private, not in a public issue.

Use GitHub's private report form: on <https://github.com/rett/qargi>, open the security tab and choose
"Report a vulnerability", or go straight to <https://github.com/rett/qargi/security/advisories/new>. You need a
GitHub account. The report is visible only to you and the maintainer.

If you cannot use the form, open a public issue that says only "I would like to report a security problem in
private" and gives a way to reach you. Put no detail in it.

Please include: the version (`qargi version`), what you did, what happened, what you expected, and the smallest set
of commands that shows it. Use a throwaway repository and your own machine; never test against someone else's
systems or data.

## What to expect

- An answer that the report arrived, within 7 days.
- A first assessment within 30 days: whether it is accepted, and what is planned.
- A fix in a new release, a note in the changelog that says it is a security fix, and your name in it if you want.
- Please give us until the fix is released, or 90 days, before you publish. If we do not answer within the times
  above, you are free to publish.

qargi is maintained by one person. There is no bounty.

## Supported versions

qargi is before version 1.0. Only the latest release gets security fixes; the fix for an older release is to
upgrade.

## What counts

- A way for an agent working on a task to change the real repository, to push, or to read the signing key, that
  goes around a barrier qargi documents as holding.
- A way out of the sandbox that check steps run in, other than through what a profile exposes on purpose.
- A record that the independent verifier (`tests/conformance/check-record/verify-record.py`) accepts although it
  was changed, was not signed by a listed key, or belongs to another tree.
- A failed check that can be turned into a pass, skipped or overridden.
- A change that needs a plan and an approval and can be made without them.
- A finding of the secret scan that a commit can hide from it.
- The installer writing outside the paths `--dry-run` lists, or the uninstall removing something it did not write.

## Known limits, which are not reports

qargi says where its protections end. These are documented and are not vulnerabilities by themselves; a way to make
them worse than documented is.

- An agent and a check step run as your own user. The clone without credentials and the disabled push address stop
  an ordinary push; they do not stop every program. See [members and the guard](docs/members-and-providers/README.md).
- What a sandbox profile exposes is reachable by every step. See [the stated limits of the gate](docs/flow/gate.md#stated-limits).
- Anyone who can push to a remote can rewrite or delete the record refs there. A missing record shows only when a
  later record names it.
- A signature says which key signed. Whether to trust that key is the decision of whoever keeps the signers file.
