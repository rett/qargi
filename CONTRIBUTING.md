# Contributing

Report a security problem in private, not in an issue: [SECURITY.md](SECURITY.md) says how.

## Branching (git-flow)

- `master` holds released versions only; every release is a tag.
- `develop` is the integration branch.
- Work happens on `feature/<name>` branches, with every merge `--no-ff`. Use
  the `qargi feature` commands, which follow the git-flow model: `qargi feature
  start <name>`, `qargi feature merge <name> <branch>` for each verified task,
  and `qargi feature finish <name>` (merge into `develop`, after its review and
  `qargi feature verify <name>`). What each change needs before that is its
  class ([Classes of a change](#classes-of-a-change)).
- A release is `qargi release start <version>` (it prints a plan and a token; apply it with `--plan TOKEN --approved "..."`); the `VERSION` and
  `CHANGELOG.md` update is its first commit, then
  `qargi release verify <version>`, `qargi release push <version>` (the branch and a pull request, so CI
  runs on what will be released) and `qargi release finish <version>`. Fixes to a released version
  use `qargi release start <version> --hotfix` (planned and approved the same way).
- At each qargi release cut, get the owner's go-ahead to rerun the
  [Codex member skill qualification](docs/members-and-providers/codex.md#headless-skill-qualification).
  Run the offline probe first. Confirm the executable and its version before
  running all three arms, which can use up to seven member sessions. Check the
  bundle with `python3 lib/run_evidence.py check BUNDLE_DIR`. Record a new
  qualification only when the arms and bundle check pass. Keep `record.json`
  outside the repository because it contains home paths. Exit status 0 means
  that it passed, 1 that it did not, was interrupted or could not confirm its
  cleanup, 2 that it was refused before anything started and 3 that step zero
  stopped (the client no longer shows its catalog offline, or its sandbox did
  not answer as expected). After a killed run, `--recover` stops what is left
  of it, cleans its runs and removes the scratch directories; it exits 1 when
  it cannot confirm that. This checklist is
  manual and the release commands do not enforce it.

  ```sh
  QARGI_LIVE=1 bash tests/live/codex_qualify.sh --step-zero
  QARGI_LIVE=1 bash tests/live/codex_qualify.sh --arm all
  ```

- Pushing the tag publishes the GitHub release: `.github/workflows/release.yml` takes the version's section of `CHANGELOG.md` as the notes (shortened by `lib/release_notes.py` of the workflow's own revision when it is longer than the 125000 characters a release holds) and attaches the
  source archive of the tag and its checksum. Only an annotated tag on `master`'s history counts, signed by the owner once the owner
  has a key ([Before the first key](docs/flow/owner-keys.md#before-the-first-key)), and an existing release is left alone. A tag pushed before the
  workflow existed is published by running the workflow by hand with that tag.
- Tags are the bare version number, for example `0.1.0`.

## Classes of a change

| Class | What it is | Before `develop` |
|---|---|---|
| light | documentation, the changelog, the manual page, tests, a change proven to touch comments alone | the quick tests and a short review, or it rides along with the next feature |
| normal | everything else, agent instructions and `test.yml` too | the quick tests and one review of the finished feature |
| core | more than 20 changed lines in files that approve, finish, gate, guard, sandbox, sign or scan for secrets (their tables, such as `lib/approvals.json`, too), or in the scripts of `.github/` | as normal, with a review that attacks the change, at most three rounds of review, and a green CI run of all tests at the head |
| release | a release or hotfix branch | the whole suite (`release.test_command`) and the owner's words, as described above |

- The quick tests are `bash tests/run.sh --tier fast`, the `test_command` of this
  project, so `qargi feature verify` runs them. All tests run in CI, started on the
  pushed feature branch by hand (`workflow_dispatch`) when the review starts. Only
  core and release wait for that result.
- A feature gets one review, `qargi feature review <name>` at its finished head, and
  that is the final one. After a rejection, fix what it found; the next review looks
  at the fix, as its brief says, and its verdict counts for the whole change. A core change that three rounds did not settle is
  cut smaller or designed again.
- Accepted means it lands. Small findings on an accepted feature go into the next one.
- A red check is never waived. A red `develop` is repaired before any other merge,
  upgrade or release.
- The finish asks the owner only when one of its conditions does not hold
  ([Without your words](docs/flow/git-flow.md#without-your-words)). A change of a file
  that decides what qargi asks needs no words when the review says that, with it, qargi
  asks no less and accepts no more. When any review of the feature said that it asks less, or
  a revise was unclear where it had to answer, the finish asks, whatever came later. What an
  accept left unclear, the last accept settles.
- The secret scan passes before every push, whatever the class.
- At most two features and three builders at once, and at most one upgrade a day.

## Layout

`bin/qargi` is the single command; `lib/` holds the scripts behind it;
`skills/qargi-*` are the skills (each a short guide that calls the command; the
roles are not skills: each role's text is `roles/<role>/ROLE.md`, which a member
gets with its task block); `agents/member.json` and `agents/member.body.md` are the one neutral
member definition `qargi agent add` renders, through the project's runtime, under the names users
choose; `lib/providers/` holds the shipped runtime definitions and model catalogs; `provision/` the resource and memory
templates; `examples/` sample repository profiles; `docs/` the documentation by topic (`README.md` links to each topic's `README.md`, and
`tests/test_docs_links.py` checks every relative link); `packs/` the baseline packs shipped
with qargi (`baseline.json` and `skills/<name>/SKILL.md`).

To add a baseline pack, write `packs/skills/<name>/SKILL.md` with front matter of
two keys, `name` (the directory name) and `description`, and portable text that names
no qargi verb, then list it in `packs/baseline.json`. The packs test checks both: every
directory is listed and the reverse, and each pack passes the library's review.

## Tests

`tests/run.sh` runs everything and needs no API access and no private data. `tests/suite.txt` is the inventory: one step per
line with its tier (`fast` or `full`), whether it may run beside others, its timeout, its time budget in seconds and,
optionally, the globs of the files it covers. A new `tests/test_*` file gets a line there, and the runner fails when a test
file is not listed or a listed file does not exist. The budget is the time the step takes on the reference machine; a step
that takes more than 1.5 times its budget is reported; a budget is re-recorded from the last whole-suite run, rounded up by a tenth.

- `bash tests/run.sh`: every step, as many at a time as there are CPUs (`-j N`; `-j 1` is the serial run).
- `bash tests/run.sh --tier fast`: the fast tier, about 8 minutes.
- `bash tests/run.sh --only PATTERN`: steps whose command matches the extended regular expression. A selection of no step (a pattern that
  matches none, a shard of 0 steps) fails: `FAILED: no step selected`, exit 1 (`--plan` only prints and is exempt).
- `bash tests/run.sh --shard 2/6 --durations tests/durations.txt`: the second of six parts, balanced by recorded durations (CI).
- `bash tests/run.sh --tier fast --changed-from origin/develop`: the fast tier plus steps covering files changed since develop (exit 2 when
  its `git diff` fails, instead of an empty selection).
- `bash tests/run.sh --shard 2/6 --plan`: print the plan of the six parts and the steps of the second, run nothing.
- `bash tests/run.sh --shuffle SEED --repeat 3`: random order and repeats, to find a test that fails now and then.
- `bash tests/run.sh --keep-going`: run every phase, also after a failed one (a run by hand that wants every failure at once).

The gate of [`qargi gate`](docs/flow/gate.md) (check-record/2) has a conformance suite of its own in `tests/conformance/check-record`, which is not the provider-adapter checks of `tests/conformance.sh`. `bash tests/test_check_record_conformance.sh qargi GROUP` runs one group of its fixtures (a group letter, a comma list or `all`; `CR_JOBS` sets how many fixtures run at once) against this checkout's `bin/qargi gate`, and `suite.txt` has one full-tier step for each group. The step `bash tests/test_check_record_conformance.sh other` runs another implementation, named in `GATE_OTHER_IMPL` by an absolute path, and prints a skip and passes while that is unset (see [Running another implementation](docs/flow/gate.md#running-another-implementation)). The groups need `bwrap` and user namespaces: a sandbox fixture that is skipped on a host where bwrap passes its probe fails the step, and `make doctor` says what the host can do. The unit tests of the gate are `tests/test_check_record.py` (the library and the verdict), `tests/test_gate_sandbox.py` (profiles and the sandbox), `tests/test_gate_refs.py` (the record refs), `tests/test_check_record_verifier.py` (the independent verifier) and `tests/test_gate.sh` (the verbs). The test private keys under `tests/conformance/check-record/keys` are for tests only and protect nothing.

Phases: every run, the whole one, a tier, a shard or a selection, starts its steps in three phases, in order. Phase 1 is the
parallel steps budgeted at 30 s or less; phase 2 the other parallel steps that cover the change (a `covers` glob matches a changed file, or
the command names one); phase 3 the rest, the serial steps last. The change is the files given by `--changed-from` or `--changed-files`,
else the files of the tested tree that differ from its merge base with `develop` (or, without that branch, `origin/develop`), files git does
not track (and does not ignore) included. With neither branch, or outside a git repository, phase 2 is empty (the first line of the run,
`phases: ...`, says so) and its steps run in phase 3. A phase starts when every step of the one before has
started and a slot is free, so the last steps of a phase run beside the first of the next. Once a step has failed, no step of a later phase
starts: the steps of its own phase all run, those of a later phase that are running end, and the run stops. It exits 1, and a line and the
summary name the phases it did not run, or not whole
(`-- phase 1 failed, so the run stops: not run phase 2 (3 of 12 steps), phase 3 (140 steps); --keep-going runs every phase`). A failed
inventory counts as a failure of the first phase that has steps (phase 2 when phase 1 is empty), and the stop line says so. The phases only order the
steps: a run selects the same steps as before, so a green run runs the same steps and the test command, and what a record of it means, stay
the same. A step's phase follows its budget in `tests/suite.txt`, not its recorded duration, so the phases are the same with and without
`--durations`; a step that grew slower is warned about as over budget, and moves when its budget is re-recorded.

Tiers: `fast` is a quick run (about 8 minutes); `full` steps run only in the whole run, or when `--changed-from` matches what they cover. What decides about approvals, finishing, gates, the guard, signing, the sandbox and the secret scan always has a part in `fast`; `tests/test_ci.py` fails when no `fast` step is left for one of them. `-j N` sets how many
steps run at once (default: the CPUs); the verdict is the same at every `-j`, and `-j 1` is the serial run. A step marked `serial` runs
alone after the others. A shard is one of K parts of the selected steps, dealt longest first to the least loaded part by the recorded
duration of a step (`--durations FILE`) or else its budget. Within a phase the steps start longest first, by the durations of `--durations` or else of
`tests/durations.txt` (a budget can be a fraction of what a step takes, and a long step started late runs on alone at the end).

Adding a step: put the test in `tests/`, add a line to `tests/suite.txt` with its tier (`fast` only for a step of a few seconds
that covers an area the other fast steps do not), `par` unless it cannot run beside others, a timeout (several times the budget),
its budget (the seconds it takes on a loaded eight-CPU machine, measured with `bash tests/run.sh --only 'tests/test_x.sh'`, rounded up by a
tenth; it is re-recorded from the last whole-suite run) and the `covers` globs of the files it tests. A pull request runs the fast tier and the
steps whose `covers` match the files it changed (or whose command names a changed file), so a `full` step without `covers` is
checked only in the whole run.

A long file can run as several steps beside each other: a unittest file as one step per group of its TestCase classes
(`python3 tests/test_x.py ClassA ClassB`), a shell file as one step per part it declares in a `PARTS="..."` line and takes as its first
argument (`bash tests/test_x.sh PART`; without one it runs every part). Every name in an `if part NAME` block of such a file is in
`PARTS` (its `part` helper stops the test on any other name). `tests/test_ci.py` fails when such a file has a class or a part that no
step names, or that two steps name, or selects a part `PARTS` does not declare, so a class or a part added to it needs its step.

CI (`.github/workflows/test.yml`) runs the fast tier and the covered steps on a pull request into a branch other than master (the
label `full-suite` on the pull request runs the whole suite), and the whole suite in six shards on a push to develop, on a pull
request into master and on a manual run; there is no scheduled run. Every job that runs tests takes its tools from
`.github/actions/tools`, which also installs bubblewrap and allows unprivileged user namespaces, so the sandbox tests run in all of
them. The time limit of a job is computed from the budgets, as the comment in the workflow shows, and `tests/test_ci.py` fails when
the limit falls below that, so budgets that grow past it show in the same pull request.

A push to develop does not always run the whole suite. A feature finish push whose merge commit carries an accepted proof line runs only the
fast tier; a push whose tree a passed whole-suite run already tested carries that verdict (and runs the fast tier); and the pull request
into master, the release pull request, always runs the whole suite. The rules, and what each of them trusts, are in `docs/flow/git-flow.md`.

`tests/durations.txt` has one line per step, `seconds command`, from a whole run; the CI shards are balanced by it, and
`tests/test_ci.py` fails when the six parts plan more than 1.3 times apart. Regenerate it when steps were added or their time
changed much, from a whole run on a machine with eight CPUs, and commit it:

```sh
T=$(mktemp -d); mkdir $T/h; HOME=$T/h TMPDIR=$T bash tests/run.sh -j 8 \
  --save-durations tests/durations.txt
```

A sharded run ends with `shard i/K: planned Ns, the steps took Ns together`, which shows how far the file is from the runs.

Each step runs in a session of its own with a fresh `HOME`, no standard input and only its output open, and fails when it
exceeds its timeout or leaves a process running. A step prints one block when it ends, so the output is in completion order and
never interleaved; the end of the output has the failed steps, the slowest ten and `total: Ns (passed|FAILED)`, and
`--enforce-budgets` makes a step over budget fail. The linter step runs shellcheck through `xargs`, all CPUs at once.

The suite can say which cases did not run. With `SUITE_SKIPS` naming an empty file, `tests/run.sh` appends one line for each, `STEP COMMAND<TAB>TEXT`, and a last line `end` after the last step; a report without `end` is of a run that was cut off and counts as none. For a python test TEXT is the test's id, a tab and the reason: `tests/hermetic.py` writes what unittest skips. A step that the run did not start, because an earlier phase failed, is one line (one for each step, also with `--repeat`), `STEP COMMAND<TAB>not run: phase 2 was not started (phase 1 failed)`, or `phase 2 was stopped before it` when other steps of that phase had started, before `end`: the report of a stopped run is whole, and says which steps did not run. For every step TEXT is also each line of its log that holds the word skip, in any letter case, but for the name of a case that passed (`ok   NAME`, or the `test_x (...) ... ok` of unittest), so a shell test that leaves a case out prints a line with that word and the reason (`skip: setfacl is not installed`, `ok   (running as root: the case is skipped)`). Two runs are compared line by line, so such a line holds no time, number or name that changes from run to run; a path below the run's temporary directory is written as `TMP`. The count lines of unittest (`OK (skipped=2)`) and of the conformance runners (`# 25 ok, 1 skipped, 0 not ok`, `conformance: codex: 5 ok, 0 FAIL, 2 skip`) are left out, since the cases they count are reported. A test never sees the file of the run: each step has one of its own, and `tests/hermetic.sh` and `tests/hermetic.py` take the variable out of the environment. The report never changes the result of a run. A case that needs the owner's signature tools is marked with `needs_owner_tools` (`tests/owner_sig_harness.py`) or stands behind `owner_tools` (`tests/fixtures.sh`): it is skipped only where qargi itself refuses the tools because uid 0 is not mapped in the user namespace, and `tests/test_owner_tools_skip.py` fails when one is skipped on any other host or on CI.

The runner compiles `lib/`, and the modules of python it uses, once per run into a cache of its own (`tests/bytecode.py`; a few seconds), and the `python3` of the tests reads it: without it every `python3` a test starts compiles the modules it imports again, since tests write no bytecode into the checkout. The cache is outside the checkout, read-only and checked by hash, so an edited source is compiled and never run from an old file; a module python warns about when it compiles (`SyntaxWarning`) is not cached, so the steps see the warning as a test by hand does; a step during which the cache changed fails (`BYTECODE CACHE CHANGED`), and the steps after it run without it. A test started by hand has no cache and is only slower. The `python3` of the tests is that of a virtual environment in the cache, and its start-up names the cache, so it holds for every copy of the tool, however it was made, for a child started with `sys.executable`, and for `lib/prepared_request.py` and `lib/local_run.py`, whose command line `agent for` reads and which therefore take no option. Only a python started with `-S`, or by the full path of the host's python, compiles for itself.

A test is safe to run next to other tests and next to another whole suite: it sources `tests/hermetic.sh` (a python test imports `hermetic`), which gives it a fresh HOME, TMPDIR, config and state, a fixed locale, time zone and umask, and git without the host's configuration, and it works only under `mktemp` directories, starts nothing it does not stop by pid (`spawn_bg`, `kill_bg`), waits for a condition with a deadline and not with a bare `sleep`, and binds port 0. A test that calls a verb which is the lead's does so from its own `mktemp` directory (`cd "$T"`), not from the checkout: a member runs these tests in its clone, and from there those verbs refuse. `tests/test_hermetic.sh` runs `tests/hermetic_lint.py` over the tests and fails on a file that breaks one of its rules; a justified case carries `hermetic: allow RULE (reason)` on its line. The rules are `source` (the file sources `hermetic.sh` or imports `hermetic`), `tmp` (no literal `/tmp`, `/dev/shm` or `/run` path), `pgrep` (no `pkill`, `killall` or `pgrep -f`), `sleep` (no fixed wait outside a loop; the body of a here-document and the inner lines of a quoted string of several lines are text, so a `do` there opens no loop, and a `do` with no `done` counts for a hundred lines at most), `rm` (no `rm -r` of a directory the test did not make), `port` (no fixed TCP port), `lock` (no lock or socket outside the test's directory), `clock` (no difference of two clock readings compared with a constant), `skip` (a shell test says a case it leaves out as `ok "(REASON: the case is skipped)"`, in parentheses, which the skip report lists; the rule reads the text on the line of an `ok`, `echo` or `printf`, also behind `&&` or `||` where no `no` call or later `||` makes it an assertion, so a name in a variable or in a `printf` argument, for example, is not found) and `absent` (a grep that asserts something is absent needs a distinctive pattern: six or more characters, `-w` or `-x`, an anchor, or a character a temporary path does not hold, because a random temporary path in the output can contain a short token). `python3 tests/hermetic_lint.py` prints the findings.

`tests/test_legacy_lint.py` keeps code for earlier versions out of `lib/` (qargi keeps no backwards compatibility): it fails when a file there holds the phrase `older record`, `migrat` or `earlier version`, unless `tests/legacy-allowlist.txt` names the file and the phrase with a reason. That list only shrinks.

`tests/test_owner_first.py` holds the list of the paths that only the owner changes at origin (`tests/owner-first.json`, in the form of `push_request.owner_first`) against what those files run. It fails when a workflow, the installer, an upgrade or a signature check names a program that is neither on the list nor under `known`, and when an entry names nothing any more. A person decides where a new program goes; when the list changes, the project's answer and the program that pushes take the same change.

`tests/test_comment_lint.py` checks the part of the rule on comments (Changes) that a machine can check, in the shell and Python files of `lib/`, `bin/`, `tests/` and `.github/` and in `install.sh`. A file header has at most 800 characters, any other comment or docstring 480, and a file with more than 800 characters of comment is at most 10 percent comment. Words that tell history are refused: a finding or round by number, a date, a commit hash, "it used to". The directives `shellcheck` and `hermetic: allow`, shebangs, a docstring that is printed as usage, docstrings a test reads and the text of here-documents are not counted. The files over a cap are in `tests/comment-budget.txt` with their numbers. Those only shrink: from its first version on `develop` on, no number is raised and no file is added; cut comments instead. A branch that cuts comments leaves the budget alone, so that branches do not conflict in it: a number above its file is a note, not a failure. The lead lowers the numbers after the merges with `python3 tests/comment_lint.py --lower` and commits the budget.

`tests/test_tree_clean.py` keeps what is tracked acceptable to a workplace that lets a lead's commits out only through a check of its own. Such a check refuses, in every commit and not only the last, what could carry a credential out or make the side that takes the commits in read or write elsewhere. The list is that check's, not a rule of this repository, and an entry changes when the check does. It has the starts of one vendor's keys and sign-in data that stand in `MARKERS` of the test, a symbolic link or a submodule, a path element named `.credentials.json`, `active_config` or `.git`, and a file over 4 MiB. It is no search for secrets: every other kind of credential is found by the secret scan alone (`qargi secret-scan`). A test that needs such a text or a link makes it at run time: the text from two parts, the link in its own directory. The same holds for commit messages, which no test reads.

Prompt text is one paragraph per line: in `contract/`, `roles/`, `agents/`, `packs/skills/`, `skills/`, `provision/templates/` and `lib/providers/` a paragraph and a list item are each one physical line (a viewer narrower than a line wraps it whole), and `tests/test_prose_lint.py` fails on a line that continues the one before it or has trailing spaces.

`tests/test_skill_budget.sh` checks the texts a member or a lead loads (`skills/`, `contract/`, `roles/`, `agents/`, `provision/templates/`, `packs/skills/`, the addenda and the notes of the runtimes). It fails on a sentence of 12 words or more that stands in two texts (`tests/skill-dup-allowlist.txt` has the allowed ones), on a `qargi` example whose command or verb does not exist, and on a reference file of a skill that does not start with `Load when ` or that its `SKILL.md` does not send a session to.

Some variables exist for the tests. qargi reads them and never sets them:

| Variable | What it does |
|---|---|
| `QARGI_TEST_FAULT=NAME[,NAME]` | makes a step of the link engine fail: `after-tmp-link`, `after-backup`, `after-aside`, `after-restore`, `after-entry-N`, `after-copy`, or `rollback` for the undo |
| `QARGI_TEST_HOLD=PATH`, `QARGI_TEST_REMOVE_HOLD=PATH` | stops a link, or a `project remove`, between its plan and its act: it writes `PATH.reached` and waits up to 30 s for `PATH.go` |
| `QARGI_MARSHAL_NOW`, `QARGI_MARSHAL_MONO`, `QARGI_LEAD_NOW` | the wall clock and the monotonic clock of the marshal, and the clock of `qargi lead usage` |
| `QARGI_WATCH_INTERVAL` | the seconds between two polls of `qargi watch` (default 30); anything but a number is refused |
| `QARGI_MARSHAL_RENEW_SEC` | the seconds between two renewals of a lease while a verb runs |
| `QARGI_MARSHAL_KEYGEN`, `QARGI_MARSHAL_SIGN_TIMEOUT` | the program the marshal signs with instead of `ssh-keygen`, and the seconds one call may take (default 10) |
| `QARGI_CANON_FIXTURE_DIR` | a directory with `STORE_ID.jsonl` files that stands in for the cloud memory |
| `CARRY_FIXTURES`, `CARRY_API`, `CARRY_MAX_AGE_DAYS` | `.github/carry.py`: a directory of answers instead of HTTP, another API address, and the age a carried run may have (default 7; it counts in CI too) |
| `PROOF_NOW`, `PROOF_MAX_AGE_DAYS` | `.github/proof.py`: the time it takes for now, and the age a proof line may have (default 7; it counts in CI too) |

The tests of the owner's signatures use no variable: `tests/owner_sig_harness.py` gives `sign()` and `accept()` a context with a stand-in key tool, a terminal and test keys, as function arguments.

Test a branch from its own worktree with `bin/qargi`: once `install.sh --user` has recorded the installed copy it is a dev run with its own data under `.qargi/` ([Running a branch checkout](docs/install-and-upgrade/README.md#running-a-branch-checkout)). To test the guard or the hooks, put `<worktree>/bin` first on `PATH`: members call `qargi __guard` from `PATH`, which is otherwise the installed copy.

## Changing the canon

The layout of memory stores is versioned (`canon/CANON.md`, `canon/layout.json`).
A change to it needs a new version, a migration in `lib/canon.py` from the
version before it (only the current version is a target, so none is kept for
older ones), a case in `tests/test_canon.py` (plan, apply in memory, plan again
must be empty, check must pass) and a CHANGELOG entry.

## Versioning

[Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html), with the
version in the `VERSION` file:

- MAJOR: a change to the verb set, option names, registry or tracker file
  formats, or the agent contract that breaks existing use.
- MINOR: new verbs, options or profile keys that keep existing use working.
- PATCH: fixes and documentation.

Before 1.0.0 the minor number may carry breaking changes; the changelog says
so. The registry and tracker files carry a `schema` number once a release
depends on it.

## Changes

A feature has one entry under `## [Unreleased]` in `CHANGELOG.md`: its first
user-visible change adds it in the same commit as the change, and a later one
extends it. Each commit holds one
logical change with its supporting tests, docs and changelog entry, and
builds and passes independently. Concrete changes and dependencies determine
commit boundaries. Directory counts and patch size prompt substantive
cohesion review. Shell scripts must pass
`shellcheck -S warning`. Commit messages state what changed and why; no
private hostnames, addresses, usernames, home paths or credentials appear in
the repository or its history.

Comment only what the code cannot show: a reason, a trap, or a contract a
caller relies on (arguments, exit codes, lock order). Never restate the code,
narrate the change or tell history: that belongs in the commit message. Keep
the directives that a tool of this repository reads: `shellcheck` and
`hermetic: allow`. Nothing here reads `noqa`, `type: ignore` or `pragma`: add
none, and take out one that is left when you change its line. When you change
code, correct or delete its comments in the same commit.

An entry that asks the reader to act (a step to take when upgrading)
begins with `**Action`, for example `- **Action for projects that ...:**`.
When a section is too long for a release page, those entries are kept
whole at the top of the shortened notes (`lib/release_notes.py`).

A feature adds its changelog entry at the end of its category and never
rewrites the entry of another feature. `.gitattributes` merges `CHANGELOG.md`
with git's union driver, so two branches that add entries at the same place
merge without a conflict and both entries are kept. The driver also keeps
both versions of an entry that two branches edited. No check finds that
doubled entry unless the items are numbered (`release.changelog.numbered`,
where `feature finish` refuses a duplicate number). The merge of a release
into develop can also place the dated heading directly under an entry
without the blank line before it.

## Add a runtime with no code

A runtime (an agent CLI, a local model runner) is a data file; you do not change qargi to add one.
This walks through a fictional command-line runtime, `fakecli`. The lead follows the same steps
from the `/qargi-providers` skill.

1. Scaffold it: `qargi provider new fakecli --from command` (a plan and a token; apply it with
   `--plan TOKEN --approved "<your words>"`). The pack is `~/.qargi/config/packs/providers/fakecli/`
   and is unusable until you seal it. `--from minimal`, `hook-cli` or the name of another runtime
   start from other templates.
2. Edit `definition.json`. Four parts decide how qargi uses the runtime:
   - **models**: the pattern a model id must match, the model for each tier (`"*"` for all of
     them) and the effort levels (`null` for none). Write down where each id came from.
   - **render**: how a member becomes the runtime's own file (`agents` and `renderers.agent`),
     or `"agents": null` for a runtime with no agent files.
   - **link**: where its skills, agents, MCP file, settings and memory live (`resources`) and
     whether each is linked as a directory, one link per entry, or copied.
   - **contract addenda** (`resources.contract_addenda`): a runtime's rules about its own
     surface, as plain text files in the definition's directory (at most 16 KB each). A cloud
     agent's prompt carries them after the member contract, and `local prepare` copies those
     of the local runtime into the run's contract directory, so the contract never names a
     runtime. The provider check fails on a file that is missing, is not text or leaves the
     directory; an extension cannot add them.
   - **notes** (`notes`): how the runtime does what a skill asks of it, as topics (a lower case
     name of at most 32 characters, up to 16) with one line of plain text each (at most 2000
     characters), for example `spawn` (how a lead starts a member), `session-model`,
     `exploration`, `skills-dir`, `identity` and `commands`. `qargi provider notes TOPIC` prints
     one for the project's local runtime, so the skills point at a topic and never name a
     runtime's tools. Say in a note what is verified and what is assumed. An extension cannot add
     notes.
   - **dispatch** and **barrier**: the command to run (an argv array, never a shell string), how
     the prompt reaches it, which environment variables it may see, and how a read-only member
     is held (`hook`, `sandbox-args`, `adapter` or `none`).

   ```json
   {
     "schema": 2,
     "kind": "provider",
     "provider": "fakecli",
     "family": null,
     "surface": "local",
     "description": "fakecli, a command-line model runner",
     "models": {
       "pattern": "^fake-.+$",
       "effort": null,
       "tiers": {
         "*": {
           "model": "fake-1",
           "alias": null,
           "verified_on": null,
           "source": "fakecli --list-models"
         }
       }
     },
     "capabilities": {
       "skills": {
         "value": "yes"
       }
     },
     "resources": {
       "skills": {
         "project_dir": ".fake/skills",
         "items": "dir-per-item",
         "entry": "SKILL.md",
         "format": "skill-md",
         "link": {
           "project": "dir-symlink",
           "user": "none"
         }
       }
     },
     "agents": null,
     "dispatch": {
       "mode": "command",
       "argv": [
         "fakecli",
         "run",
         "--model",
         "{model}"
       ],
       "class_argv": {
         "read-only": [
           "--sandbox",
           "read-only"
         ]
       },
       "prompt": {
         "via": "stdin"
       },
       "cwd": "{clone}",
       "env_pass": [
         "FAKECLI_API_KEY"
       ],
       "timeout_s": 1800,
       "output": {
         "format": "text"
       }
     },
     "barrier": {
       "kind": "sandbox-args"
     },
     "session": {
       "render_target": "fakecli"
     }
   }
   ```

   `session.render_target` is the name `qargi packs apply --target` takes for the runtime; without
   it qargi makes no render of the project's skills for it, so there is nothing to link.
   `qargi provider show claude-code` is a runtime with agent files, a hook barrier and
   in-session dispatch; `lib/providers/schema-2.json` is the format.
3. `qargi provider check fakecli` validates it and runs the hermetic cases; `qargi provider seal
   fakecli` approves it as it is; run `check` again to record what is verified. A capability
   counts only when it is claimed and verified. For what no hermetic case can show, such as an
   operating-system sandbox that really holds, `qargi provider attest` records a check you ran,
   asked each time.
4. Point a project at it: `qargi project set P models.provider.local fakecli` (a role's stored
   `model` that does not match the runtime's `pattern` makes it refuse, naming each role; start
   the project with `project attach --provider-local fakecli`, or edit the answers file and
   `project init P --answers FILE --force`). Render its skills
   with `qargi packs apply --target fakecli P` and link them with `qargi project link P`. For a task,
   `qargi local prepare ...` followed by `qargi local run RUN --dry-run` shows the exact command, and
   `qargi local run RUN` runs it.

A pack holds text only: scripts you can read, never a compiled program, an archive or a symlink. A
pack with a script (a renderer, an adapter) needs `--approve-exec` naming it when you seal or import
it, and that script runs with your rights, so read it first. The vendor CLI itself is installed by you
and only named in the definition. To share a runtime, hand over the directory: `qargi provider
import DIR` shows whoever imports it the same review.

## Adding a runtime to qargi itself

A shipped runtime is reviewed data and code in this repository.

1. Write `lib/providers/NAME.json` to schema 2 (`qargi provider show claude-code` is the example),
   and the model catalog it shares in `lib/providers/catalogs/FAMILY.json`. Give every model id the
   `verified_on` date and `source` from the vendor's own current model list; never write an id from
   memory. Set each capability and leave `verified_on` null where you have not tested it.
2. If it needs code, write the adapter, `lib/providers/NAME/adapter`, and list its verbs in
   `adapter_verbs` (`"adapter": null` for a definition that is data only). Implement only those
   verbs; the others exit 3.
3. Add a stub transport and fixtures under `tests/providers/NAME/` and run
   `bash tests/conformance.sh NAME` until it is clean. A fixture is `METHOD_TARGET.json`, with every run of
   characters of the target that are not letters or digits written as one `_`, with none at its ends (`GET /sessions/s1` is
   `GET_sessions_s1.json`), else `default.json`; without one the stub exits 4, a transport error.
   `QARGI_STUB_LOG` names the file each call is logged to, `QARGI_STUB_DELAY` holds an answer back for some
   seconds, and for a command that writes its last message to a file `QARGI_STUB_FINAL_FLAG` is the flag
   that names the file and `QARGI_STUB_FINAL` the file with the text (default `final-message.md`, set and
   empty: nothing is written).
4. Run `qargi provider check NAME` until it is clean, and read what it says degrades.
5. If the read-only barrier is not supported on a surface, say so in the definition. A person accepts
   it per project with `qargi provider accept`; do not default it on.
6. Add a CHANGELOG entry, and run one scratch session on the real runtime with the owner's approval
   before relying on any unverified capability.
