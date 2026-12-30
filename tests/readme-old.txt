@@ docs/README.md
= A gathering place for agent work: dispatch, review, remember.
**A gathering place for agent work: dispatch, review, remember.**
@@ docs/README.md
= task-scoped development tasks to agents
= whose git has no credentials
= ordinary push has nothing to reach or authenticate
~ verifies the result and applies it
~ Cloud is used only when the user asks for it
~ another runtime is defined as data
Qargi is a CLI and a set of skills that dispatch one-off, task-scoped development tasks to agents and take the work back as
reviewable patches. The skills are instructions for the lead, the agent session you work in, which runs the `qargi` command: Claude Code
and Codex are the leads and local runtimes qargi ships definitions for ([what is verified of Codex](docs/members-and-providers/codex.md)),
and another runtime is defined as data ([Providers and runtimes](docs/members-and-providers/providers.md)). An agent works on one task in its own clone, whose git has no credentials and whose only remote is a copy with its push URL disabled, so an ordinary push has nothing to reach or authenticate with; that is what qargi supports, not a proof that no push can happen, so the dispatching session compares selected before/after ref snapshots under the documented exclusions and acceptance rules, verifies the result and applies it. Local
members are the default and cloud agents are used only when you ask for them in that request; each runs on a runtime the project names for that surface.
@@ docs/install-and-upgrade/README.md
= nothing checks the platform before a verb runs, so another system is not supported
= the secret scan reads a merge commit as its remerge diff
= `make doctor` checks the tools of a checkout.
Requirements: Linux with bash, GNU coreutils (including `timeout`) and findutils, git 2.36 or newer (the secret scan reads a merge commit as its remerge diff), jq, python3 3.11 or newer, `flock` (the locks), `ssh-keygen` (the marshal's and the gate's signed records), `ssh` (only for a whole-suite run on another host, `qargi feature verify --on`), `gitleaks` (the secret scanner of `qargi secret-scan`: without it the scan fails, never passes or skips) and, for `qargi gate`, `bwrap` (bubblewrap, the step sandbox). qargi uses GNU options throughout and nothing checks the platform before a verb runs, so another system is not supported. `make doctor` checks the tools of a checkout.
@@ docs/install-and-upgrade/README.md
= ./install.sh --user
= ./install.sh --user --runtime codex
## Quick start

Choose the installation for your lead's runtime. Both user installations put the command in `~/.local/bin`. For a Claude Code lead, install skills in `~/.claude/skills`:

```sh
./install.sh --user
```

For a Codex lead, install skills in `~/.codex/skills` ([setup](docs/members-and-providers/codex.md)):

```sh
./install.sh --user --runtime codex
```
@@ docs/start/own-repository.md
= Each prints a plan and a token to apply with `--plan TOKEN --approved
= qargi agent add reviewer --project myproject
= qargi project attach ~/src/other --name other --provider-local codex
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
@@ docs/flow/README.md
= qargi feature finish dots
= Finish is the only merge into develop
The lead drives the feature loop from an agent session in the repository:

```sh
qargi feature start dots --purpose "..."
/qargi-task "<task>" --done "<check>" --base feature/dots
qargi review apply RUN
qargi feature merge dots agent/<slug>
qargi feature verify dots
qargi feature finish dots
qargi backlog list
```

Start cuts `feature/dots` from develop; the member works in its own clone and returns patches, and review apply puts the checked patches on `agent/<slug>`. Verify runs the whole suite once (`test_command`, or the declared gates of tier feature). Finish is the only merge into develop and names the open backlog items its commits mention. Backlog list shows the open items of the backlog file (the answer `backlog.file`).
@@ docs/reference/backlog-graph.md
~ manually declared relationships
For read-only planning reports, `qargi backlog graph check|show|why --graph FILE` reads a manually declared graph against the configured open backlog. It pins reported evidence to item revisions and leaves feature and archive state unobserved. Reports grant no acceptance or execution authority. The [backlog graph reference](docs/reference/backlog-graph.md) gives the schema, examples, limits and current lead-only public-command guard policy.
@@ docs/reference/run-plan.md
~ says whether it is valid and in which order its nodes can run
`qargi flow plan check FILE [--json]` checks a run plan, one feature and the task nodes that merge into it, before anything is dispatched: it says whether the plan is valid, in which waves its nodes can run, and which unordered nodes could change the same path. It keeps no state, plans nothing and starts nothing. The [run plan reference](docs/reference/run-plan.md) gives the format, the finding codes and what the checker does not do.
@@ docs/reference/history.md
~ one line for each whole-suite run
`qargi history [--kind suite|review] [--head SHA] [--json]` lists the history of a project: one entry for each whole-suite run of `feature verify` and `release verify` (the commit and tree, the command, the gates, the failing tests, the attempt, the log) and for each report `review check` read, newest first, and `qargi history show ID` prints one. `qargi history stats [--since DATE] [--json]` prints figures of the suite runs, read only: the hours they cost by result and by feature or release, the passes that a later pass on another head superseded, the reruns after a fail, and the seconds of each command and each gate. The history is append-only evidence that a run can be cited by, never a gate. The [history reference](docs/reference/history.md) says what is recorded and where.
@@ docs/reference/suite-queue.md
~ The queue serves runs first in, first out
For the same user on the same host, participating whole-suite runs share one [first-in, first-out queue](docs/reference/suite-queue.md) across projects that use the same effective state directory and its `suite-queue/lock` file. `qargi feature verify` and `qargi release verify` take the single slot just before the suite starts. They release it after reading the available outputs when the suite ends. On both commands, `--queue-wait SECONDS` limits the wait (`suite-queue-busy` at the limit). `qargi suite run -- COMMAND` joins the same queue and holds the slot only while the command runs. Runs outside this queue may overlap. `qargi suite status [--json]` shows who holds the slot, who waits, and when each is expected to end or start.
@@ docs/flow/gate.md
~ A fail is final
~ refs/check-record/1/TREE
~ tests/conformance/check-record
`qargi gate run --repo . --commit REV --checks FILE` runs the declared checks of a project on one exact tree, in a private clone and a bubblewrap sandbox with no network, and keeps a signed record of the result under the key (tree, base, checks digest, env). A pass counts only for that key, the first failed step stops the run, and a fail is final: no option reruns, skips or overrides it. `gate check` prints a verdict without writing anything, `gate merge` lands a merge only on a pass of its exact tree, and the records can be pushed fast-forward to `refs/check-record/1/TREE` and nowhere else. The command line is that of the check-record/1 specification, and `tests/conformance/check-record` is the suite that any second implementation runs. See [The exact-tree gate](docs/flow/gate.md).
@@ docs/skills-tools-and-memory/finding-tools.md
~ none of them installs, links or imports anything by itself
When the agents of a project need something a plain checkout does not give them, `qargi capability need` records it, `interpret` lists what could serve it (your library, the catalog, with `--online` the registries, or a pack a member drafts), `decide` records your choice and `close` proves that every role on every runtime can use the pack. Nothing is installed on the strength of research: it runs only with `--online`, its report holds signals and none of the text a source wrote, and every import, update or seal is a plan you approve. Qargi hides what it writes in a checkout through the repository's exclude file, `qargi packs check PROJECT` lists what each runtime reads there, and `qargi packs outdated --online` is the one command that asks whether imported packs have moved on ([Finding tools](docs/skills-tools-and-memory/finding-tools.md#capabilities-on-demand), [the checkout rule](docs/skills-tools-and-memory/local-session.md#the-checkout-rule)).
@@ docs/skills-tools-and-memory/README.md
= another lead loads that skill by name or runs the verbs
= `/qargi-task` is the Claude Code slash command of the `qargi-task` skill
`/qargi-task` is the Claude Code slash command of the `qargi-task` skill; another lead loads that skill by name or runs the verbs
it describes (`qargi local prepare`, `qargi local run`, `qargi local verify`); a Codex lead's setup is in
[Codex as the lead](docs/members-and-providers/codex.md#codex-as-the-lead).
@@ docs/README.md
~ Install, where the data lives, running a branch checkout
~ https://qargi.rettware.com/
## Documentation

| Topic | Contents |
|---|---|
| [Install and upgrade](docs/install-and-upgrade/README.md) | Install, where the data lives, running a branch checkout, upgrading, cloud profiles, export and import |
| [Flow](docs/flow/README.md) | Naming convention, roles, methodologies, git-flow, the feature marshal, the exact-tree gate |
| [Members and providers](docs/members-and-providers/README.md) | Members and the guard, choosing models, providers and runtimes |
| [Skills, tools and memory](docs/skills-tools-and-memory/README.md) | The skills and the command, packs in a local session, the checkout rule, memory tiers, moving memory, finding tools and capabilities on demand |
| [Reference](docs/reference/README.md) | Help, the manual page, completion, command conventions |
| [Development](docs/development/README.md) | Setting up a checkout, tests, contributing, the [architecture](docs/development/architecture.md) |

The overview of the documentation is [docs/README.md](docs/README.md). Task-oriented guides are on the documentation site, <https://qargi.rettware.com/>.
@@ docs/reference/README.md
~ `man qargi` is the complete reference
`man qargi` is the complete reference (`qargi help` lists the commands by task; `qargi help --man | man -l -` if the page is not installed).
