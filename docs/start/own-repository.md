# Your own repository

`qargi setup` reads your repository, shows what it found, and stores it after you approve. Then you give an agent its first
task.

- [Before you start](#before-you-start)
- [Set up](#set-up)
- [Approve](#approve)
- [The first task with Claude Code](#the-first-task-with-claude-code)
- [The first task with Codex](#the-first-task-with-codex)
- [The same by hand](#the-same-by-hand)

## Before you start

- qargi is installed ([step 1 of the first task](first-task.md#1-install)).
- The sandbox works, which `qargi try` shows. Without it you can set a project up, but no task can be checked or merged
  ([what to do then](../install-and-upgrade/README.md#when-the-sandbox-cannot-be-set-up)).
- Your project is a git repository with at least one commit.
- The command of an agent program is on your `PATH`: `claude` (Claude Code) or `codex` (Codex). Each needs its own account.

## Set up

Run this in your repository:

```sh
qargi setup
```

It changes nothing yet. This is the output for a repository called `notesapp`, with a `Makefile` that has a `test` target,
on a machine with Claude Code. Your paths and your token differ.

```text
qargi setup: read /home/you/src/notesapp. Nothing is changed yet.

found
  name            notesapp            the directory's name                                --name NAME
  branches        main                plain: tasks start from main                        --flow gitflow
  test command    make test           Makefile has a test target                          --test 'COMMAND'
  agent program   claude-code         the only one on PATH                                --agent NAME
  remote          none                a local repository is fine; cloud agents need a URL  --url URL
defaults, changeable later (qargi project show notesapp)
  agents never push: they return patches, and you apply them; cloud agents are off
to know
  An agent started on this machine can read what your account can read. Its copy of the repository stops an
  ordinary push; that is an obstacle, not a proof. See docs/members-and-providers/README.md.
  Before a task is merged, qargi runs its check itself, in a sandbox without network. See docs/flow/task-check.md.
  These pages are in /home/you/qargi
the plan: one approval for these 3 commands
  qargi project attach /home/you/src/notesapp --name notesapp --methodology plain --provider-local claude-code
      stores these answers in /home/you/.qargi/config/projects/notesapp.json, outside the repository (run alone, it prints them in full)
  qargi agent add worker --project notesapp
      build, write, test; writes .claude/agents/worker.md here, hidden from git (.git/info/exclude)
  qargi agent add reviewer --project notesapp
      review, read only; writes .claude/agents/reviewer.md here, hidden from git (.git/info/exclude)
plan token: 67c3855b0b99   (apply with: qargi setup --plan 67c3855b0b99 --approved "your go-ahead, in your own words")
```

- **found** is what qargi read. The last column is the option that changes a line.
- A **member** is an agent that works on one task. Here `worker` builds and `reviewer` reviews.
- The **plan** lists every command that your one approval stands for.
- The **token** ties your approval to this plan. When the repository or the plan changes, the old token is refused.

If qargi cannot decide something, for example when it finds both programs, it lists it under `needed` and gives no token.
Run it again with the option it names, such as `qargi setup --agent codex`.

With Codex the plan has one command, `qargi project attach`, and no member files.

## Approve

Copy the line at the end of your own output, and put your own words in the quotes:

```sh
qargi setup --plan 67c3855b0b99 --approved "set it up"
```

What this adds:

- your project's answers, its member list and a log of the approval, in `~/.qargi`;
- with Claude Code, two files in your repository: `.claude/agents/worker.md` and `.claude/agents/reviewer.md`. They are
  listed in `.git/info/exclude`, so git does not show them and does not commit them;
- with Codex, nothing in your repository.

## The first task with Claude Code

The command answers:

```text
stored: project notesapp (approved: set it up)
your first task, with claude-code: open it in this repository and type
  /qargi-task "Describe one small change here." --done 'make test'
```

Open a new Claude Code session in the repository and type that line, with your own change. The text after `--done` is the
task's own check.

The skill tells your session to hand the task to `worker`, which works in its own copy and returns patches, to verify
what comes back, and to ask you before it merges into your main branch. These are instructions to the session, so read
what it reports.

If qargi says that its skills are not installed, run the line it prints.

## The first task with Codex

A member signs in on its own, not with your sign-in. Sign in once:

```sh
mkdir -p ~/.codex-members && chmod 700 ~/.codex-members && CODEX_HOME=~/.codex-members codex login
```

Describe one small change in a file, `~/task.md`. Then run, with your own repository path and test command:

```sh
RUN=$(qargi local prepare --repo /home/you/src/notesapp --base main --slug first --role build --task-file ~/task.md --done 'make test' | sed -n 's/^RUN=//p')
qargi local run $RUN && qargi local verify $RUN
qargi review check $RUN/out && qargi review apply $RUN
```

`qargi setup` prints these lines for your repository. The patches are now on the branch `agent/first`, and your own checkout
has not moved. The last command ended with the task's check: qargi ran `make test` itself on that branch, in a sandbox
without network. A test that needs more than the committed files and the programs of the system
[has to be made to run there](../flow/task-check.md#the-sandbox).

After a pass, merge it. The first line prints the plan and a token; the second one approves it:

```sh
qargi review merge agent/first
qargi review merge agent/first --plan TOKEN --approved "merge it"
```

In a repository with `develop` and `master` a task is merged into a feature instead: [git-flow](../flow/git-flow.md).

## The same by hand

`qargi setup` stands for the commands below. You can run them one at a time.

Attach an existing repository (or use `qargi project new myproject`). Each prints a plan and a token to apply with `--plan TOKEN --approved "<your words>"`; `--provider-local` names the members' runtime. Add a worker and a read-only reviewer:

```sh
qargi project attach ~/src/myproject --name myproject \
  --provider-local claude-code
qargi agent add worker --project myproject
qargi agent add reviewer --project myproject
```

For Codex, attach with `--provider-local codex`. It keeps no member files, so `agent add` refuses it; each task is a run: `qargi local prepare --task-file F --done C ...`, then `qargi local run RUN`.

```sh
qargi project attach ~/src/other --name other --provider-local codex
```
