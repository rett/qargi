# Architecture

How qargi is put together, for someone who changes it. Every statement here can be found in the code; the paths are the ones
to grep. See [CONTRIBUTING.md](../../CONTRIBUTING.md) for the workflow and [Help, manual page and completion](../reference/README.md#help-manual-page-and-completion)
for what is generated from the command table.

## Where each kind of record lives

User-installation configuration and state default to `~/.qargi`. Development runs can use `<checkout>/.qargi`.
`QARGI_HOME` replaces the root, and `QARGI_CONF` and `QARGI_STATE` name the two halves separately
(`lib/paths.py`, `lib/lib.sh`). Qargi creates these directories with mode 700. Repo-tier memory can be committed
in the project, and shared marshal records are commits on its remote as described below.

Configuration (`config/`), what you set up and rarely change:

| Path | Holds |
|---|---|
| `install.json` | the tool root `install.sh --user` recorded, with its version and whether it is linked or copied; decides installed run or dev run |
| `install.d/` | the install manifests (`runtime-NAME`, `shared`, `project-N-NAME`): every path `install.sh` wrote, for `--uninstall` |
| `install.lock` | held by `install.sh` while it reads or changes the manifests |
| `projects/NAME.json` | a project's stored answers (repository, branches, models, gates, release, ...) |
| `instances.json` | the registered cloud instances |
| `agents.json`, `agents/PROJECT/` | the named members and the canonical copy of each one's render |
| `credentials/` | token files, mode 600 |
| `packs/` | the library of skills, tools and providers, with `accepted.json` |
| `roles/`, `methodologies/` | your own roles and methodologies, beside the ones the tool ships |

State (`state/`), what the commands write as they run:

| Path | Holds |
|---|---|
| `audit.log` | one JSON line per action that calls `audit_log`, containing time, verb, detail and supplied `--asked` and `--approved` words, with command-specific coverage |
| `local-runs.jsonl` | the lead's registry of local runs, written by `local prepare`; the only record `verify`, `clean` and `review apply` believe about a run; `review widen` appends to a run's line the paths the lead adds to its SCOPE |
| `runs/ID/` | the lead's copy of a verified run's output, so `review apply --from-saved ID` works after the run directory is gone |
| `run-owners/` | which agent of the lead's session works in which run (`lib/run_owner.py`), written by the hook of a member and removed by `local clean` |
| `apply/ID.json` | the record that a run was applied, and how far the apply got |
| `task-checks/TREE/` | the verdict and the log of each [task check](../flow/task-check.md), by the tree and the sha256 of the command |
| `scrub_ok/ID` | the hash of a series whose take-in scrub passed |
| `approved/owned-refs.json` | per project, the `runs.owned_refs` the lead gave to `project set`, with the project id, the common Git directory and the configuration directory it was given for (`lib/owned_approval.py`); a plain `local clean` uses the stored answer of today only while it equals this copy; a member's guard refuses a write there, and in `attempts/` |
| `lead-state/` | the record of each import of a lead's state bundle (the steps done, which a resumed import skips), its lock and the release records it archived as facts; a member's guard refuses a write there |
| `finish-intent/` | the intent of a `feature finish` or `release finish`, so a re-run after a death completes it; also a [finish that waits for origin](../flow/push-requests.md#the-finish-in-two-halves) |
| `push-requests/PROJECT/` | the [push requests](../flow/push-requests.md) as they were sent, the state of each and the answers to it |
| `conflicts/` | the kept worktree of a merge that conflicted, to resolve and resume |
| `suite-logs/` | the last whole-suite log, gate list and [skip reports](../reference/skip-report.md) of each project and branch |
| `history/` | the [history](../reference/history.md) of each project, one file; `history/signoff/` holds the record of an open `feature review`, its lock, the reports it took in and those `review check` read, and a `.kept.json` for each report that could not be written to the history (`lib/signoff.py`); `history/repaired/` holds what `qargi history repair` moved out |
| `suite-queue/` | the queue of the whole-suite runs: the lock the slot is a `flock` on, the record of the holder and a file for each waiter (`lib/suite_queue.py`) |
| `ref-journal.jsonl` | lead branch and tag moves used in snapshot comparisons. The `repo` field holds the absolute, resolved Git common directory shared by all worktrees. A push also records origin's URL key in `url`. Readers also read a line whose `repo` is of the older form, the resolved path of a directory that is a work tree of the same repository now (`lib/journal_keys.py`); a line of a path that is gone or belongs to another repository is not read. |
| `features/`, `marshal/` | the marshal's local records, and per project its switch and trusted signers |
| `sessions.json` | the tracker of cloud sessions (role, profile, model, effort, state) |
| `run-events/`, `runs.json`, `nudges.jsonl`, `supervisor.log` | `qargi supervise`: one small file of events for each agent (ids, times, a tool's name and a hash of its input, never content), what the last tick made of them, the nudges it prepared and what it reported |
| `campaigns/UUID/` | declaration objects, the publishing head and permanent local writer lock (`lib/campaign_store.py`) |
| `render/`, `providers/`, `env/` | rendered packs, provider verification records, environment records |

With the shared marshal backend the records of open features are also commits on `refs/qargi/r2/features/NAME`, and finished ones
on `refs/qargi/r2/done/NAME`, of the project's remote (`lib/marshal_refs.py`). Before 0.3.11 they lived under
`refs/qargi/features/` and `refs/qargi/done/`; see [the marshal](../flow/marshal.md).

## The layers

- `bin/qargi` is the dispatcher. It answers `help`, `version`, completion and the guard itself, wraps `--json`, runs a
  preamble (`lib/help.py`: dev-run banner, the project implied by the current directory) and then `exec`s the script of the command.
- `lib/commands.py` is the one description of the commands, verbs and options. Help, the manual page and completion are generated from it.
- `lib/campaign.py` routes native campaign reports; its member-safe `check --spec` imports no store or configuration. State commands are lead-only. `lib/campaign_doc.py` owns the pure closed schema, normalization and parent-relative transitions; `lib/campaign_store.py` owns private local storage, CAS publication, durability outcomes and bounded ancestry proofs. See [Campaign records v1](../reference/campaign-records.md) for the normative contract.
- `lib/setup_project.py` (`qargi setup`) runs `project attach`, `project set` and `agent add` under one plan and one token; it stores nothing itself.
- `lib/*.sh` are the verbs. Each takes its arguments, calls `lib/lib.sh` helpers (state paths, `audit_log`, `need_plan`, locks) and git.
- `lib/*.py` are the engines that need real parsing or data structures: the guard, the marshal, packs, the provider and
  render machinery, the take-in check, help, the site generator.
- Providers are data: `lib/providers/NAME.json` describes a runtime (its tools, hook protocol, barrier, dispatch, renderers).
  Code reads the definition; the adapter of a runtime (`lib/providers/claude-code/adapter`) is the code for what data cannot say.
  The prepared stand-in of `qargi try` (`lib/first_task.py`) is one more definition, `lib/first-task/stand-in.json`, which `lib/provider.py` knows only in a data directory that verb made.
- Packs are skills and tools with a content hash, imported, sealed and linked by scope. `packs/` ships eleven skills, including opt-in [release documentation review guidance](../../packs/skills/release-docs-review/SKILL.md). Distribution and informational proposal hints leave activation to the existing approval workflow.
- A methodology (`methodologies/NAME/methodology.json` and `scaffold/`) is data read by `project new|attach|adopt`; see
  [Flow](../flow/README.md#methodologies) for what it configures.
- `skills/`, `roles/`, `contract/` and `agents/` are prompts: the lead's skills, the role texts, the member contract (a core
  and a part per class, write or read-only, which the task block carries) and the neutral member definition. They are text, tested for size and duplicated sentences (`tests/skill-budget.txt`).

## The life of a local run

`lib/member_skills.py` implements default-off canonical role-specific command snapshots. Direct project set/unset of `packs.member_skills` refuses; whole-file enabling or boolean changes also refuse, while unchanged input and removal/narrowing remain supported. Members cannot mutate the dedicated flag through its public verb or helper. The enable plan inventories currently dispatchable known work roles, including library roles without project entries, excludes coordinator lead and distinguishes invalid metadata; it does not freeze future role configuration. Prepare freezes bounded nofollow copies inside exclusive private lifecycle authority. Only included compatible skills require approval and passing current review; excluded bodies confer no authority. `prepared.skills` is a closed manifest reference/hash beside the unchanged prepared request; bodies stay outside lifecycle JSON/stdin. Preflight checks current request/composition, review and selection drift read-only. Save, verify and saved-copy retrieval instead prove original manifest identity, full bytes, normalized modes and lifecycle generation, independently of current configuration or review rules. No snapshot adds no new current-configuration dependency at verification. Integrity grants no launch permission.

After native attempt begin, allocation and partial copying occur through held descriptors inside the controller-only lifecycle directory. An allocation intent records the original private and delivery parents before mkdir; the exclusive private subtree owns partial allocation recovery, never a directory discovered in RUN. Persisted identity precedes atomic no-replace publication onto the same filesystem. Validate the published identity before launch. Cleanup requires recorded process-group quiescence, holds the original parents and directory descriptors, records intent, stages back into private authority and checks the staged identity before one-filesystem deletion. An absent delivery under its identity-matched original parent can retire the record after begin; read-only dry-run never retires it. Interrupted copy, staging, deletion and retirement retain recoverable private phases. Foreign/replaced delivery or staged-identity mismatch preserves data and evidence and refuses with inspection/re-prepare guidance. This cooperative Linux boundary trusts controller-only private state and the OS, excludes escaped process groups, arbitrary hostile same-user/root mutation and device/inode reuse as an independent proof. Delivery and private state must share a filesystem and support atomic no-replace rename; select `--scratch` accordingly. RUN mirrors confer no authority. See [the delivery contract](../../skills/qargi-packs/member-skills.md) for bounds and upgrade boundaries. Generic dispatch stays provider-neutral; structural support and actual loading qualification remain separate.

1. `local prepare` makes a bare copy of the repository and removes that copy's origin. It clones the bare copy into the run directory, leaving the clone's origin pointed at the bare copy with push URL `DISABLED`. It supplies a credentialless Git wrapper, records the run in `local-runs.jsonl`, snapshots the real repository's refs and writes the task block (`lib/local.sh`).
2. A member works in the clone under its runtime's configured protections. Write members deliver patches and a manifest in `OUT`. Report-only runs return a report without patches. For command runtimes using `{final_message}`, the lead's controller publishes the final message as `OUT/report.md`. For a registered read-only run with an ok outcome, a published report and no patches, it also writes a report-only manifest from lead-owned records (`lib/local_run.py`). The member follows its runtime's output rules, which can forbid writing even to `OUT`.
3. `local verify` compares snapshots of the real repository's local refs and origin's heads and tags, excluding `refs/qargi/`, and saves passing output. Initial strict comparisons accept differences including journaled lead moves, remote-tracking refs following origin, fetched tags, parking-branch fast-forwards to develop and qualifying bridge branches. The full set of cases is implemented in `lib/local.sh`'s `compare`. Runtime-owned ref patterns (`runs.owned_refs`) are frozen in the lead's registry at prepare and apply in either phase, subject to the matcher restrictions. A plain `local clean` of a run whose lifecycle record holds an ended dispatch and a passing verify also accepts today's answer for refs outside `refs/heads`, `refs/tags` and `refs/remotes`, while it equals the approved copy (`live_owned`); `verify` and `close` never read it. After the first passing verify, comparisons against the verified snapshot also accept unjournaled fast-forwards of develop, master and `agent|feature|release|hotfix/*` branches, and new branches in those slash namespaces. These comparisons cover the recorded destinations and observation times. Transient pushes and activity at other destinations require separate evidence.
4. `review check` reads the series and the manifest (the shape of the patches and the commits, paths against SCOPE, the scrub when the project has one); a review run returns a report instead and is checked for its findings and verdict line.
5. `review apply` puts the series on `agent/<slug>` and runs the task check there ([the task check](../flow/task-check.md)); with a pass, `feature merge` brings it into the feature branch.
6. `local clean` removes the run and its temporary directory; `feature verify` and `feature finish` end the feature.

A cloud run replaces step 1 and 2 with `start` and a session of an instance (`lib/session.sh`) and is collected with `collect`.

The wrapper uses a run-specific home, disables global and system Git configuration, clears inherited credentials and disables Git SSH transport and prompts. Together with the disabled push URL, these protections block ordinary pushes through the supplied setup. They do not prove that a push is impossible. Runtime sandbox and guard behavior has its own qualified scope, described for [members and providers](../members-and-providers/README.md) and [Codex](../members-and-providers/codex.md).

The task block (`RUN/task.md`, written by `taskblock_write` in `lib/local.sh`) puts the text that is the same for every run of a role first, so a
runtime can cache it, and holds no path of the run there: the contract's core, the part of the run's class (`contract/write.md` or `contract/read-only.md`) and
the runtime's contract addenda, then `ROLE` with `ABILITY` (the role's text) and `PROFILE`. The part of the run follows: `CARD`, the base and the run's
paths (said once; a command runtime's prompt names the class after the block and points at those lines instead of repeating them when the lines before
`TASK:` carry the contract of the run's class and the paths, one line for each path field and no other, and gives any other block the run's contract before it and the recorded paths after it), `SUBMODULES`, `NOTES`,
`MEMORY`, `TASK`, and last `DONE`, the line `qargi review check` compares the manifest with. The core tells the member to read the repository's agent
instructions first, the profile's rule as well.

TODO: make that read order runtime-aware (a runtime that loads the instruction file itself need not read it again) once the instruction files of the
managed projects fit the runtimes' budgets; until then a file over the budget loses its tail (`qargi local prepare` warns), and the read is the only way
a member gets it.

The memory packet uses the clone's committed repo tier as its base and directs members to avoid tier writes and propose new or changed notes in the report for the lead to file. It lists the other tiers that exist and their locations. Filesystem permissions depend on the runtime and run class. A write member can have a writable clone. `lib/tiercontext.py` reports tier availability and uncommitted repo-tier changes. Tier precedence and locations are described in the [memory tiers documentation](../skills-tools-and-memory/memory.md#memory-tiers).

## What is advice and what is checked

- Campaign records have declarations-only authority: source observation is not performed, acceptance is not recorded, measurements are not computed and invalidation policy is undecided. Briefings and evidence links remain supplied claims and unresolved pointers. Fresh actual-dependency review is required before merge acceptance, but these records do not enforce it. The store qualifies cooperating local writers, not orchestration or a provider adapter.
- The member guard (`lib/guard.py`) is a best-effort text check of a member's tool calls. It is advice that refuses the ordinary
  ways. A member runs as the lead's operating-system user, so the guard provides no operating-system isolation. The [Codex runtime](../members-and-providers/codex.md#platform-and-sandbox) uses a sandbox with separately qualified limits.
- The checks are what run after the member: `local verify` (refs), `review check` (series, SCOPE, manifest, scrub),
  `feature verify` and `release verify` (the project's gates or test command, run by qargi), and the lead's own re-run of the DONE command.
- A plan token binds the plan the person saw to the apply (a hash of the state the plan describes); `--approved` words are
  recorded in `audit.log` and never verified, so they show that a plan was applied, not that a person read it.
- The marshal is advisory: the flow verbs ask it before they act, but when it cannot be asked they say so and go on. Integrity (signed records) is off by default.
- The audit log is appended by the verbs that call `audit_log`; it is not signed and the same user owns the file.

## What is neutral data and what is per platform

- Neutral, in data: the command table, provider definitions (hook protocol, tool names, render targets, dispatch argv, barrier
  kind), pack content and `compatible_providers`, methodology files, role and contract text, the guard's decisions (they see a
  neutral call built from the hook data).
- Per platform, in code: the adapter of the `claude-code` runtime; the `claude-platform` cloud surface, which most cloud verbs
  still call directly through the vendor CLI (`ant`), so a second cloud provider cannot be added as data yet (`tests/neutral-allowlist.txt` lists what is left).
- Per host: Linux and GNU tools throughout (`readlink -f`, `sha256sum`, `flock`, `/proc`, `stat -c`, `date -d`); state is per machine under the home directory.
