# Contributing to {{project}}

## Branches

The branching model is git-flow, as its author described it.

- `master` holds production releases: every commit on it is a release and is tagged with its version. `develop` is the integration branch, holding the latest delivered changes for the next release.
- Work happens on a feature branch cut from `develop`. A feature can be as broad as a theme and live as long as the work takes; related tasks are merged into it with `--no-ff`. When the feature is complete it is merged back into `develop` with `--no-ff` (a merge commit, so the feature's commits stay grouped) and deleted. `develop` therefore sees one merge per feature.
- When `develop` reflects what the next release should contain, cut `release/<version>` from `develop`. Its first commit bumps the version and dates the changelog; only minor fixes follow, never new features.
- A pull request from the release branch into `master` runs CI on the commit that will be released. When it passes, merge the release branch into `master` with `--no-ff`, tag it (`git tag -a <version>`), merge it into `develop` with `--no-ff`, and delete the release branch.
- The two lines at the top of `.github/workflows/test.yml`, after `name`, are what the check of that pull request reads: the comment that lists the names of the jobs that must have passed and the `run-name` line. Keep `run-name` as it is, and the list the same as the names of the jobs (one for each declared gate, else `test`); a workflow without them cannot finish a release.
- A critical bug in production gets a `hotfix/<version>` branch cut from `master` and finished the same way; if a release branch is open, the hotfix merges into it instead of `develop`.
- A `master` created as a snapshot of the code (one commit with no parent) has no merge base with `develop`, and git refuses to merge a release into it ("refusing to merge unrelated histories"). Join the histories once, on the release branch before it is pushed: merge `master` into it with `git merge -s ours --allow-unrelated-histories master`, which keeps the release's tree and only records the history, and check that the tree is the same before and after. The pull request then runs CI on the joined head and merging into `master` is an ordinary `--no-ff` merge.

## Tests

- While working on a task, run the targeted check that covers your change.
{{^gates}}
- When a feature is complete, run the whole suite once on it before it is merged into `develop`: `{{test_command}}`.
{{/gates}}
{{#gates}}
- When a feature is complete, run the whole suite once on it before it is merged into `develop`: the declared gates of the feature tier, in order, stopping at the first failure. A release also runs the gates of the release tier.
{{#gate}}
  - {{gate_name_code}} ({{gate_tier}}): {{gate_command_code}}
{{/gate}}
- In CI each gate is its own job and the jobs run in parallel, not in order; a job of a release-tier gate runs only on a pull request from a `release/` or `hotfix/` branch (or when started by hand).
{{/gates}}

## Changes

- Every user-visible change gets a changelog entry {{changelog_entry}}, in the same commit as the change.
- One logical change per commit; no private names (hosts, users, home paths) in files or commit messages.
