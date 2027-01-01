# qargi

**Hand a task to a coding agent. Check what comes back before it is merged.**

A coding agent says "done, the tests pass". Do not take its word. It works in its own copy of your repository and returns
patches. qargi runs the task's own check itself, in a sandbox, before it merges the task, and no option overrides a failure.
A further step is a [signed record](docs/flow/gate.md): a file with the result, whose signature shows any later change.

## Try it first, without any account

Linux only. You need git, jq, bubblewrap, python3 3.11+ and gitleaks 8.27+. Run the installer first: it says how to
get the missing ones.

```sh
git clone https://github.com/rett/qargi && ./qargi/install.sh --user
qargi try
```

In `qargi try` a stand-in (a script that plays the agent) returns two prepared patches and reports both as
passing. One is broken. The check stops it and lets the good one through, and you get a signed record to
[check without qargi](docs/start/check-a-record.md).

`./qargi/install.sh --user --dry-run` first lists every path the installer would write. It never calls `sudo` itself.

## Use it on your own repository

```sh
cd your-repository
qargi setup
```

`qargi setup` shows what it found and would store, and names what it could not decide, with the option for it.
Your repository is unchanged until you approve; with Claude Code it then gets two agent files, hidden from git. Real
tasks need a coding agent of your own: Claude Code and Codex are included, and another is added as data.

## What it does not do

- The agent's copy stops an ordinary push. That is an obstacle, not a proof: the agent runs as your user.
  [Safety and its limits](docs/members-and-providers/README.md#what-the-guard-is).
- The task check runs without network, and sees nothing of your home directory but the committed files
  ([how to make a check run there](docs/flow/task-check.md#the-sandbox)).
- A passing record says that your declared checks passed on exactly the recorded files, and nothing about other checks.
- qargi is before version 1.0: commands can still change between releases ([changelog](CHANGELOG.md)).

## Read more

[The first task](docs/start/first-task.md), [Check a record](docs/start/check-a-record.md), [Install and upgrade](docs/install-and-upgrade/README.md),
[All documentation](docs/README.md), [Security](SECURITY.md), [Contributing](CONTRIBUTING.md)

MIT license, see [LICENSE](LICENSE). Copyright (c) 2026 Everett C. Haimes III
