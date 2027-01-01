# qargi

**Hand a task to a coding agent. Check what comes back before it is merged.**

A coding agent says "done, the tests pass". Do not take its word. It works in its own copy of your repository and returns
patches. qargi runs the task's check itself, in a sandbox, before it merges, and no option overrides a failure.
A further step is a [signed record](docs/flow/gate.md) of the result, whose signature shows any later change.

## Try it first, without any account

You need Linux and git, on a system that lets ordinary users make the namespaces of a sandbox. Ubuntu and most containers
restrict that: [what to do](docs/install-and-upgrade/README.md#when-the-sandbox-cannot-be-set-up).

```sh
git clone https://github.com/rett/qargi
./qargi/install.sh --user --dry-run    # lists every path it would write
./qargi/install.sh --user
```

It never calls `sudo`. When a tool is missing (jq, bubblewrap, python3 3.11+, gitleaks 8.27+) or `PATH` needs a
change, it prints lines: type them and run it again. Then type `qargi try`: a stand-in (a script that plays the agent)
returns two prepared patches and reports both as passing. One is broken. The check stops it, lets the good one
through, and you get a signed record. `qargi try --verify-lines` shows how to [check it without qargi](docs/start/check-a-record.md).

To remove it: `qargi try --clean`, then `./qargi/install.sh --user --uninstall`. Your data stays in `~/.qargi`.

## Use it on your own repository

```sh
cd your-repository && qargi setup
```

It shows what it found and would store. Your repository is unchanged until you approve; with Claude Code it gets two
agent files, hidden from git. Real tasks need a coding agent of your own: Claude Code, Codex or another.

## What it does not do

- The agent's copy stops an ordinary push. That is no proof: the agent runs as your user.
  [Safety and its limits](docs/members-and-providers/README.md#what-the-guard-is).
- The task check runs without network, and sees nothing of your home directory but the committed files
  ([how to make a check run there](docs/flow/task-check.md#the-sandbox)).
- A passing record says that your declared checks passed on exactly the recorded files, no more.
- Before version 1.0 commands can still change ([changelog](CHANGELOG.md)).

## Read more

[The first task](docs/start/first-task.md), [Check a record](docs/start/check-a-record.md), [Install and upgrade](docs/install-and-upgrade/README.md),
[All documentation](docs/README.md), [Security](SECURITY.md), [Contributing](CONTRIBUTING.md)

MIT license, see [LICENSE](LICENSE). Copyright (c) 2026 Everett C. Haimes III
