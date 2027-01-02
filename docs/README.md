# qargi documentation

**A gathering place for agent work: dispatch, review, remember.**

*Qargi* is the Iñupiaq word for the traditional community house, where a village
gathered to make and mend its tools, decide together and hand knowledge on. Here the
work of agents gathers in the same way: tasks go out, patches come back for review,
and what was learned is kept in memory.

Qargi is a CLI and a set of skills that dispatch one-off, task-scoped development
tasks to agents and take the work back as reviewable patches. An agent
works on one task in its own clone, whose git has no credentials and whose only remote is
a copy with its push URL disabled, so an ordinary push has nothing to reach or authenticate
with. That is what qargi supports, not a proof that no push can happen: the dispatching session compares selected before/after
ref snapshots under the documented exclusions and acceptance rules, verifies the result
and applies it. Claude Code and Codex are the leads and local runtimes qargi ships definitions for
([what is verified of Codex](members-and-providers/codex.md)); another runtime is defined as data.

Two kinds of agent do the work, each on a **runtime** the project names for that surface (see
[Providers and runtimes](members-and-providers/providers.md); there is no default):

- **local**: a **member**, an agent you name, run by the project's local runtime in a scratch clone:
  a Claude Code subagent (`claude-code`), a Codex process (`codex`, see
  [Codex as lead and as member](members-and-providers/codex.md)), or a command-line runtime you define as data.
- **cloud**: a hosted agent of one role, registered as an instance; today a Claude Managed Agents
  deployment (`claude-platform`) driven through the `ant` CLI.

The **lead** is the agent session you work in: it loads qargi's skills, runs the `qargi`
command, and dispatches, verifies and merges. `install.sh` installs the skills for a Claude Code
lead, or with `--runtime codex` for a Codex lead (see
[Codex as the lead](members-and-providers/codex.md#codex-as-the-lead)); the skills directory
comes from the runtime's definition, never from a path built into qargi. On one task a lead can also
coordinate several members (a team): your session, a cloud lead or a lead started in the console.

Local is the default. Cloud is used only when the user asks for it in that
request.

## Start here

- [The first task, step by step](start/first-task.md): no account needed; see a false report caught.
- [Your own repository](start/own-repository.md): `qargi setup`, the approval and the first real task.
- [Check a record without qargi](start/check-a-record.md): what a signed record of checks says, and how to check one with git,
  OpenSSH and one script.

## Topics

| Topic | Contents |
|---|---|
| [Install and upgrade](install-and-upgrade/README.md) | Install, where the data lives, running a branch checkout, upgrading the installed tool, cloud profiles per project, export and import |
| [Flow](flow/README.md) | Naming convention, roles and members, methodologies, git-flow (features, releases, hotfixes, detached and parking branches), the feature marshal, the [exact-tree gate](flow/gate.md) (`qargi gate`: signed records of the checks run on one exact tree), [owner keys](flow/owner-keys.md) (the signed release tag) |
| [Members and providers](members-and-providers/README.md) | Members and the guard, choosing models, providers and runtimes, Codex as lead and as member |
| [Skills, tools and memory](skills-tools-and-memory/README.md) | The skills and the command, skills and tools in a local session, baseline packs, medium and generator packs, the artifact store, memory tiers, splitting, merging and moving memory, finding tools |
| [Reference](reference/README.md) | Help, the manual page, completion, command conventions |
| [Development](development/README.md) | Setting up a checkout, tests, contributing, the [architecture](development/architecture.md) |

The task-oriented guides are on the documentation site, <https://qargi.rettware.com/>.

## What else qargi does

- A read-only report on how backlog items depend on each other: [backlog graph](reference/backlog-graph.md).
- A check of one feature's task plan before anything is dispatched: [run plan](reference/run-plan.md).
- A history of whole-suite runs and review reports, with what the runs cost: [history](reference/history.md).
- One first-in, first-out queue for whole-suite runs on a host: [suite queue](reference/suite-queue.md).
- Signed records of the checks run on one exact tree: [the exact-tree gate](flow/gate.md), and the [specification of the records](reference/check-record/README.md).
- What agents need beyond a plain checkout, from the need to a closed record: [capabilities on demand](skills-tools-and-memory/finding-tools.md#capabilities-on-demand).
