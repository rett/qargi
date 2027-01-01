# Flow

How the work is named, who does it, how a project is developed and released, and how several sessions share the lead.

- [One feature, start to finish](#one-feature-start-to-finish): the commands of the feature loop
- [Naming convention](#naming-convention)
- [Roles and members](#roles-and-members)
- [Methodologies](#methodologies)
- [The project id](#the-project-id)
- [The plain methodology](plain.md): a project whose output is documents, with one branch and no releases
- [Git-flow](git-flow.md): features, tasks, releases, hotfixes, detached branches, feature branches on origin, pruning, following an upstream repository, the worktree root, the parking branch
- [Feature marshal](marshal.md): who leads which open feature, the lead's context, sharing the records, signing
- [The owner's rules](owner-rules.md): `qargi prefs`, the rules that last: the keys, which change asks less and who may store it, how a session gets them
- [Owner keys](owner-keys.md): the owner's hardware and software keys, the root-owned signers file, the principal and application, the signing of a release tag by request on the owner's laptop, or with a key on the host, the `OWNER_SIGNERS` variable the workflows need, the drill for losing both keys and the limits; [the first sitting with the keys](owner-keys-sitting.md) is its checklist, and [signing on the owner's laptop](owner-signing-laptop.md) is the laptop's side: prerequisites, the checker that tests a request against the public remote, the same check by hand and the notes per system
- [Moving the lead's state](lead-state.md): `qargi lead move-check`, the bundle `qargi.lead-state/1` that `qargi lead state export` writes (its roots, what is never copied) and how `qargi lead state import` verifies it and takes it in step by step
- [Push requests](push-requests.md): for a lead that cannot write to origin: `qargi push-request`, the form of a request, the checks before it, the words of the answers and what each asks for
- [The task check](task-check.md): the check of a task (`--done`) run by qargi on the commit to be merged, in a sandbox; the profile that shows a project's tools, the record
- [The exact-tree gate](gate.md): `qargi gate`, the checks of one exact tree run in a sandbox with a signed record that a fail never leaves, the trust set, the sandbox profiles, the ledger and its record refs, `gate merge`, and how another implementation runs the conformance suite

## One feature, start to finish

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

Start cuts `feature/dots` from develop; the member works in its own clone and returns patches, and review apply puts the checked patches on `agent/<slug>` and runs the task's check on them, in a sandbox ([the task check](task-check.md)); without a pass nothing is merged. Verify runs the whole suite once (`test_command`, or the declared gates of tier feature). Finish is the only merge into develop and names the open backlog items its commits mention. Backlog list shows the open items of the backlog file (the answer `backlog.file`).

## Naming convention

Every name follows from the project, so resources are identifiable at a glance.

| Thing | Name | Example |
|---|---|---|
| project | one lower-case token (letters, digits) | `myproject` |
| role | `build`, `write`, `review`, `test` or `lead` | `build` |
| member (local agent) | any kebab-case name you choose | `forge` |
| instance (registry) | `<project>-<role>` | `myproject-build` |
| cloud agent (role) | `<project>-<role>` | `myproject-build` |
| cloud agent (base) | `<project>-worker` (write class), `<project>-reviewer` (read-only) | `myproject-worker` |
| environment (shared by the roles) | `<project>-environment` | `myproject-environment` |
| deployment | `<project>-deployment-<role>` (a base: `-worker`, `-reviewer`) | `myproject-deployment-build` |
| memory stores (project-level) | `<project>-memory` (recipes), `<project>-reference` | `myproject-memory` |
| memory folders | `shared/`, `roles/<role>/` | `roles/build/` |
| session | `<instance>-<task-slug>` | `myproject-build-dots-in-usernames` |
| session on a base | `<project>-worker-<task-slug>`, `<project>-reviewer-<task-slug>` | `myproject-worker-dots-in-usernames` |
| branch (in the agent's clone) | `agent/<task-slug>`, the same slug | `agent/dots-in-usernames` |

Memory belongs to the project, not the instance: every instance of a project
mounts the same recipes store and reference store (read-only), so what one agent
learns serves the next. Agents write to the recipes store only under their own
`roles/<role>/` folder; `shared/` is curated and a note reaches it by promotion
(`qargi canon promote --approved`) or by the person. Provisioning attaches existing stores of
that name and creates them only for a new project. `qargi instances normalize
NAME` renames an existing instance's resources to match, and `instances show`
lists the deviations. The role list can be extended with `QARGI_ROLES`.

## Roles and members

A role is named by its activity. Each of the four work roles is defined by the text
of its role, `roles/<role>/ROLE.md`, the single source: a member gets that text with the
task block (`qargi local prepare` writes it, as `qargi role prompt ROLE` prints it) and a
cloud agent of that role carries it in its prompt. A member keeps the Skill tool for the
packs attached to it, not for its role:

| Role | Defined by | What it does |
|---|---|---|
| `build` | `roles/build/ROLE.md` | changes the code with its tests, manual page, help and changelog |
| `write` | `roles/write/ROLE.md` | writes the operational documentation on its own branch |
| `review` | `roles/review/ROLE.md` | reads a change, runs its checks and reports a verdict; changes no file |
| `test` | `roles/test/ROLE.md` | writes and repairs tests, proves them failing first and stable |
| `lead` | `/qargi-team` | runs a team of members on one task |

The members are yours to name: `qargi agent add forge --roles build,test --project P` renders
the one member definition qargi ships through the project's local runtime into that runtime's own
file (for Claude Code `forge.md`, in the repository's agents directory, hidden from git, or in the
project's member render once `qargi project link` is applied), with the roles it serves (all
four by default; `worker` and `reviewer`, the two base names, default to their base's roles). Every member belongs to a project: `agent add` requires `--project NAME`, and the runtime is that project's `models.provider.local`; with none, `agent add` refuses, and so does a runtime that keeps no agent files. Nothing is written to the runtime's user-level directory (for Claude Code `~/.claude/agents`). `agent list` and `agent models` flag a member `STALE` when the definition, the model catalog or the renderer changed since it was written and `DRIFT` when its file was edited by hand; `agent refresh NAME` writes it again. Two base members cover
the two guard classes: `worker` (build, write and test; write class) and `reviewer` (review; read-only). Models and efforts
come from profiles, not from more members (see [Choosing models](../members-and-providers/models.md)). `qargi agent for build` prints one line,
`MEMBER MODEL EFFORT PROFILE`, and dispatch spawns that member with that model and effort; `qargi agent list`, `rename`,
`refresh` (re-render from the current definition) and `remove` manage the members. Dispatch resolves only the project's base
members: a member named otherwise serves nobody, and `qargi agent models` flags it.

A role is a directory with `role.json` (its class, write or read-only, and a description) and
`ROLE.md` (its instructions). The four above ship with qargi; `review` is read-only. Add your own
under `~/.qargi/config/roles/NAME/` (one lower-case token, never `lead`). The class decides what the
guard allows; the text of a role cannot change it. `qargi role list` shows the roles and where they
live, `role show NAME` prints one, `role prompt NAME` prints its instructions as a task block carries
them, and `role check [NAME]` validates one role or all. `qargi local prepare --role ROLE` prepares a
local run for that role (default `build`): a read-only role keeps the clone unchanged.

## Methodologies

A methodology file describes the way a project is developed and released: its branches, versioning and
changelog, test tiers, CI, release steps, deployment options and the generic files a new project
starts with. Two ship, `gitflow` and [`plain`](plain.md) (for a project whose output is documents); add your own under `~/.qargi/config/methodologies/NAME/`
(`methodology.json` and a `scaffold/` directory). `qargi methodology list` shows them, `show NAME`
prints one, and `check [NAME]` validates one or all. These verbs only read.

Methodologies are not pluggable in behaviour yet. What a methodology file sets today is the scaffold: the files
and parameters (`test_command`, the task runner, CI timeout, the first version) that `project new` and `project adopt`
write, the integration branch `project attach` looks for (the last of `branches.long_lived`), the release and hotfix
branch name patterns that `release` reads, and the `after_release` steps that `release finish` and `release status` print. What it does not set is the flow itself: the
`feature`, `release` and `branch` verbs name `develop`, `master` and the `feature/` and `agent/` prefixes literally,
so a second methodology can change the files a project starts with and those patterns, not how features and releases
merge. Until the verbs read the branch roles from the file, `gitflow` is the only flow qargi runs for a project that has releases. The key `flow` of
`methodology.json` names the one other shape, `plain` (one long-lived branch, no feature, release or hotfix branches, no tags): on such a project
the `feature`, `release`, `branch prune`, `upstream` and `changelog renumber` verbs refuse (`methodology-no-flow`, exit 2, nothing changed), and
the `local`, `review` and `backlog` verbs work with `--base` set to its branch.

**The templates of a scaffold.** `{{name}}` stands for the parameter of that name; a `required` parameter without a value is an error, and an optional one gives its default or nothing. A name is lower-case letters and `_`; one that is not declared is refused, and other double braces, such as `${{ x.y }}`, are left alone. A parameter may have a `pattern`, a regular expression its whole value must match. The gates of the project have markers of their own, each block marker alone on its line:

| Marker | Gives |
|---|---|
| `{{#gates}}` ... `{{/gates}}` | the lines between, when the project declares gates |
| `{{^gates}}` ... `{{/gates}}` | the lines between, when it declares none |
| `{{#gate}}` ... `{{/gate}}` | the lines between, once for each gate, the feature tier first |
| `{{gate_id}}`, `{{gate_name}}`, `{{gate_tier}}`, `{{gate_command}}` | inside the loop: `gate1` and so on, and the gate's own texts |
| `{{gate_name_quoted}}` | the name as a quoted YAML text |
| `{{gate_name_code}}`, `{{gate_command_code}}` | the text as inline code of Markdown |
| `{{gate_names_json}}` | anywhere: the names of all gates as one line of JSON |

An entry of the scaffold may say `"env": "section"` (the file holds the Development environment section) or `"env": "targets"` (it holds the bootstrap and doctor targets). `project attach` and `project adopt` then count the entry as present when the repository has that part elsewhere: such a section in `AGENTS.md` or `README.md`, or any task runner file (targets that it lacks are shown as gaps).

- `qargi project new NAME [--dir DIR] [--param test_command='make test'] [--url URL]` starts a new
  project on the methodology's branches with its generic files.
- `qargi project attach [DIR]` reads an existing repository, shows the answers it would store and the
  gaps against the methodology, and changes nothing in the repository. A repository without an `origin` remote is stored with an empty
  `repo.url`: a project of this machine only. It cannot name a cloud runtime, and the verbs that need the URL (`provision`, `start`,
  `send`, `credential`, `lead grant`, `release publish`) refuse it (`project-no-url`) until `qargi project set PROJECT repo.url URL`.
- `qargi project adopt PROJECT` closes the safe gaps of an attached repository: it creates the missing long-lived
  branches locally and writes the missing methodology files as one commit on `agent/adopt-<methodology>` for you to review.
  It never overwrites a file or pushes; changelog format, tag format and CI content stay yours. What the project
  declares is not a gap: `release.version_file none`, and a versioned unreleased heading right after a release ("no
  unreleased section yet; the last release is X"), are printed apart as "noted, not gaps". The environment gaps are
  measured against the effective environment (`env.bootstrap_command`, `env.doctor_command` in the answers close the
  target gaps), and a file it writes never names a bootstrap, dry-run or doctor command the repository lacks. The
  changelog sentence of `AGENTS.md` and `CONTRIBUTING.md` and the heading of a new `CHANGELOG.md` follow
  `release.changelog.unreleased` and `release.changelog.numbered`. A repository with its own `CLAUDE.md` or `AGENTS.md`
  gets a list of what adopt does about each (it edits neither; with a `CLAUDE.md` and no `AGENTS.md` it writes
  `AGENTS.md` with the Development environment section only, and the `@AGENTS.md` import line in `CLAUDE.md` is yours
  to add; with an `AGENTS.md` and no `CLAUDE.md` the gitflow rules reach agents through `CONTRIBUTING.md` only, and the
  list says so). `qargi project adopt PROJECT --show` prints everything the plan token covers: the refs, the branches, and the
  full content of each file to write.

  A deviation you accept on purpose is recorded by the lead in the answer `methodology_accepted`, a list of
  `{gap, reason, date}` with the gap written as attach prints it (`file: CONTRIBUTING.md`, `branch: develop`, `env: doctor
  target`): `qargi project set NAME methodology_accepted '[{"gap":"file: CONTRIBUTING.md","reason":"the workflow is in the
  wiki","date":"2026-11-10"}]'`. A member run may not set it. `project attach`, `project adopt` and `marshal handoff` print the
  accepted deviations apart from the open gaps; adopt writes no accepted file and creates no accepted branch; an accepted
  deviation whose gap is gone reads "accepted, no longer applies".

- `qargi project remove NAME` retires a project: it removes the stored answers, the project's members (what
  `qargi agent remove` takes away for each: the member file, the copy of its render in the configuration directory and its entry
  in `agents.json`), the approved `verify.environment` declaration the state keeps for it, so that a project made later under
  the same name is not compared with it, and the signers the owner accepted for its whole-suite runs on another host (`qargi marshal signers add --suite`), so that the acceptance does not pass to such a project. The plan lists exactly those files and a token; the apply needs `--plan TOKEN --approved
  "<the owner's words>"`; it reads what could hold the removal back once more and the approved declarations, writes the audit line `project:remove` with the
  words before the first removal (`begun`) and a last one when it is done (`removed`), and touches the repository only through the member files the plan lists: no branch,
  no checkout, no git operation that changes anything. The marshal records, the audit log, the project's memory, the rendered
  packs and member render under `~/.qargi/state`, and the stored plans stay; the plan lists the files of the marshal that are there
  (the switch file of a project on the local backend, the allowed signers) as `stays:` lines. A removal that fails part way (a file that cannot be removed) leaves what was already
  removed removed and the stored answers in place, writes an audit line that says after how many members it stopped, and exits 1; a new
  plan lists what is left, and the apply of it finishes. A hold that appears between the plan and the apply refuses the apply as it
  refuses the plan. The token covers the project, the hash of the answers
  file, the approved declaration, the hash of the project's raw record in `agents.json`, the hash of the suite signers file and each member, and nothing that could hold the removal back, so it stays good after a
  refusal. It is refused (exit 2, nothing changed, with the plan as with the apply) when something still names the project, each
  refusal naming the one command that clears it:

  | Refusal | When | Clear it with |
  | --- | --- | --- |
  | `project-remove-unknown` | no stored answers for the name | `qargi project list` |
  | `project-remove-feature` | a branch `feature/*` of the repository is open | `qargi feature finish FEATURE` |
  | `project-remove-run` | a run of the project is not cleaned or closed | `qargi local clean RUN` |
  | `project-remove-lease` | a marshal record has a lead that renewed it less than `marshal.lease_minutes` ago (a record that cannot be read counts) | `qargi marshal release FEATURE --project NAME --note TEXT`, from the session that leads it (another lead's lease is released from that lead's session or waited out) |
  | `project-remove-release` | a release cut record has not reached `finish` | `qargi release finish VERSION --project NAME` |
  | `project-remove-linked` | `project link` left a link in the repository's checkout or in one of its work trees | `qargi project unlink NAME`, run inside that work tree |
  | `project-remove-cloud` | the project has a cloud binding (the answer `cloud`) | `qargi cloud unset NAME` |
  | `project-remove-instances` | `instances.json` has an entry named `NAME-...` | `qargi instances remove INSTANCE` |
  | `project-remove-unreadable` | something that could hold it back exists and cannot be read: the stored answers (not JSON, not an object), git in the repository (`for-each-ref`, `worktree list`), the plan of `project unlink` in a work tree, `instances.json`, the registry of runs (the file or a line of it), the `features/` or `release/` directory of the state, and the marshal of a project on the shared refs backend (its switch file `marshal/NAME.enabled` is there: the leases are in refs of the remote, which the records of this machine do not hold) | the command or file the refusal names (for the refs backend: `qargi marshal release FEATURE --project NAME`, then `qargi marshal disable --project NAME`) |

  When several hold it the first of these is the refusal and a note names the others. A member never runs it (its guard refuses
  it, and so does the verb in a member's run directory), and a coordinator session (`QARGI_ACTOR`) may not.

Each prints a plan and a token; they write only when you apply it with `--plan TOKEN --approved "<your
words>"` (`qargi help approvals`, which also lists what is asked each time and why, from `lib/approvals.json`). With `--json` on any of these (or any other gated verb) the plan comes as one JSON object,
`{"verb", "plan", "token", "apply", "exit"}`, so a lead reads the token and the command that applies it instead of scraping the text; `apply`
holds the call without `--json` plus `--plan TOKEN --approved "<the user's go-ahead>"`, and the words are the person's to fill in (a plan of `qargi upgrade` that needs no words has
no `--approved` there). A call with
no plan token (it ran, or refused) gives `plan` and `token` as `null` and the text in `output`; the exit status is the verb's. `--json` never
supplies `--plan` or `--approved`.

## The project id

The answers of a project hold one answer that no one writes, `id`: 32 lower-case hex characters that qargi makes once, when it first
stores the project (`project init`, `project new` with `--url`, `project attach`). `qargi project id NAME` prints it. A project stored
before 0.3.12 has none, and the same verb makes it and stores it (an audit line `project:id`); every later call prints the same value,
also two calls at once, because the answers are read again under the lock. A member run refuses the verb (exit 2). `project validate`
refuses an `id` that is not 32 lower-case hex characters, `project template` has none, and `project show` prints it. The documents of
`marshal status` and `check` (the kinds `qargi-marshal-status` and `qargi-marshal-check`, schema 4) carry it as `project_id` (null until the project has one).

What it is: the name of one stored project, so that a later project of the same name (after `project remove`) is another project. What it is
not: a credential, and a fact of the repository (a root commit can change, repeat or be shared by two projects). It is not published on the
marshal remote: two machines that set a project up separately have two ids, and only export and import carry one.

No route changes it once stored:

- `project set NAME id` and `project unset NAME id` are refused with `project-id-change` (exit 1, nothing changed).
- A whole answers file stored over the answers keeps the stored id: `project init --force` and `project attach --force` give a file without `id` the
  stored one and refuse a file with another (`project-id-change`); `qargi import` does the same in every mode (merge, overwrite and replace), and
  refuses the whole import when one of its answers files carries another id.
- Where no id is stored (no stored project, or stored answers without `id`), `project init` refuses a file that carries an `id`
  (`project-id-change`: only qargi makes one), so `project show a | jq '.project="b"'` cannot start a second project with the id of `a`; only
  `qargi import` keeps an archive's id there, and refuses it (`project-id-taken`, exit 1) when another stored project holds the same id.
- `project init --force` and `project attach --force` onto stored answers without an id leave the id unset; only `qargi project id NAME` makes it.
- `project remove` removes the answers, so a project stored again under the name is a new project with a new id.

Every route that reads the stored answers of a project and writes them back holds an exclusive lock on `~/.qargi/config/projects/.NAME.lock` from
the read to the write, so none can write back a copy that lacks an id made at the same moment. The routes: `project id`, `set`, `unset`,
`init` and `attach --force`, `new`, `import`, `project remove` (so a `project id` that runs beside it cannot write the answers back and bring the
project back), `cloud set` and `cloud unset`, and the stores behind `provider enable`, `provider disable`, `provider accept` and `packs member-skills`.
Each reads the answers again once it has the lock, and takes it before any other lock of the verb (the lock of `verify.environment`).
The lock file is never removed, not by `project remove` either: it stays, empty, because a waiter on a deleted lock file and a process that makes it anew would both
hold "the lock". The same goes for the import lock file. Neither kind of lock file travels in an export.

`import` takes one more lock before the answers locks of the projects it writes: `~/.qargi/config/projects/.import-ids.lock`, one for the whole
machine. It covers the last check of the ids and the writes after it, so two imports that run at once cannot both store one id under two names
(the second is refused with `project-id-taken`), and the check runs on the archive's own answers: a project stored when the plan was made and
removed before it is applied comes back as the archive has it, not with the id it had. No other verb takes the import lock, so the order cannot
make two verbs wait on each other. `project init`, `new`, `attach` and `id` make a fresh random id, which no archive carries, and need no import
lock.

Because no route changes an id, two machines that each made an id for the same project can never import each other's answers: the
import is refused with `project-id-change`. The way out is `qargi project remove NAME` on one of them and an import of the other's
export. At the upgrade to 0.3.12 make the id on one machine (`qargi project id NAME`), export, and import on the others before they run
`project id` themselves.
