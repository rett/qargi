# Git-flow

A project that follows `gitflow` is driven by the lead with `qargi feature` and `qargi release`
(the `/qargi-flow` skill has the full process). Every merge is `--no-ff`, made in temporary
worktrees: your checkout is never touched, a branch moves only after every merge succeeded, and a
refusal changes nothing.

1. `qargi feature start NAME --purpose "..."` cuts `feature/NAME` from develop. A feature is a broad
   theme; `qargi feature list` shows the open ones and the files two of them both change.
2. Tasks run on `agent/<slug>` (`/qargi-task ... --base feature/NAME` in Claude Code, `qargi local prepare ... --base feature/NAME`
   from any lead) with targeted checks only.
   - Per task: `qargi review check RUN/out` and `qargi review apply RUN`. The apply puts the series on `agent/<slug>`; the author
     of each commit is reset to yours: the answer `git.author`, a string `Name <email>`, else the repository's `user.name` and
     `user.email`. `review.keep_author` `true` keeps the member's. The member's author is recorded in the ref journal and the audit log.
     The patches go in with `git am --keep-cr`, so a line that ends in CRLF keeps its CR and every file is the member's, byte for byte.
   - The apply ends with [the task check](task-check.md): qargi's own run of the task's DONE on the tip of `agent/<slug>`, in a sandbox.
     `feature merge` and `feature finish` refuse work without a pass; `qargi review done RUN` runs the check again after a fix.
     For an `agent/<slug>` without a run (cloud work, or made by hand) name its check: `qargi review done --branch agent/SLUG --done COMMAND`.
   - A project can declare a take-in scrub. `qargi review check` runs it after the series check passes, and `qargi review apply`
     runs it again before it applies anything, unless a passing check recorded the same series. The record, in your state directory,
     holds a hash of the patches and of the declared scrub. When it matches, apply prints
     `scrub: skipped (review check passed it for this series)`; a changed patch, `review.scrub` or `review.trailer_policy` runs the
     scrub again; a failing scrub refuses the apply with nothing applied.
   - The scrub is set by two answers. `review.scrub` names a command (one command line, or a list of words), run with the lead's
     rights in a throw-away checkout of the applied series (`BASE..tip`, the commit the run's base branch had when it was prepared,
     then the patches with `git am --keep-cr`), with the range in `QARGI_SCRUB_BASE` and `QARGI_SCRUB_TIP`. `review.trailer_policy` is `none`
     (default) or `reject`, which fails any commit whose message carries a `Co-Authored-By` or `Generated with` style trailer. Under
     `reject` the finishing verbs hold the lead's own commits to the same rule ([Attribution lines](#attribution-lines)).
     `review.reject_trailers` adds trailer keys to those two under `reject` (a list such as `["Signed-off-by", "Change-Id", "X-*"]`:
     letters, digits and hyphens, `*` for any run of them; a list while the policy is not `reject` is refused when it is set). A
     failing verdict names the commit, the line of its message and what matched, for example
     `scrub: FAIL review.reject_trailers names Signed-off-by: 1a2b3c4d5e6f line 5 of its message carries "Signed-off-by: ..."`.
   - The scrub output gains one line, `scrub: ok` or `scrub: FAIL` with the first lines of what the command (or the policy) said,
     and a failing scrub fails the check (exit 1). Nothing is made in your repository: no branch, tag or worktree entry is left
     behind. With neither answer set, nothing changes. Both answers are the run's own copy taken at `local prepare`, as `git.author`
     is, so a change applies to the runs prepared after it. A series that fails the check itself is not scrubbed (the output says
     so), and a report-only run has no series to scrub.
   - A member's guard refuses `project set` of both answers, as the command is the lead's. A member's own `review check` (the
     member mark that `qargi local run` sets is in its environment) does not run the scrub or make the checkout and prints
     `scrub: not run (a member's check; the lead's check runs it)`; that does not fail the check.
   - A patch outside the SCOPE you gave `local prepare` fails `review check`. When that SCOPE was too narrow, accept the path with
     `qargi review widen RUN --scope PATH [--scope PATH]... --why TEXT`: it appends a record (who, when, the old and the new scope,
     the reason) to the run's line in your registry and never writes `RUN/task.md` or the member's manifest. `review check` and
     `review apply` then accept the path and print `scope widened by WHO at WHEN: added PATHS; why: TEXT`. It only adds paths, and it
     refuses a member, a run that is applied, closed or cleaned, a pattern, a path inside, naming or (by name or in the run's base
     tree) holding a skills or agents directory the guard protects, and an empty reason. The base tree of a run prepared with
     `--repo-url` is read in the repository of the run's project, whose `repo.url` must be the run's URL; a base tree that cannot
     be read refuses the widening, and nothing changes. When the audit line cannot be written after the record is made, the
     widening stays recorded: the verb prints the record on standard error with that warning and exits 1. `review check` fails a path of the series
     that is inside SCOPE only through a widened path and lies in such a directory, so a widened directory never takes a new one.
   - Then `qargi feature merge NAME BRANCH`, `qargi local clean RUN`, and `qargi branch prune --agents` to delete merged `agent/*`
     branches (at once, no token: see Pruning merged branches). Run `qargi local verify RUN` on every returned run before merging any of them. Verify and clean accept and name
     qargi's own moves (`develop moved by qargi feature finish`, a fetch, the parking branch fast-forwarded to develop), so a run
     whose work is merged need not be cleaned before the next `feature finish`.
   - A run that drafts a skill or a tool for the library (`qargi capability brief`) writes only under `.qargi-drafts/`, and that draft is
     never merged: `qargi feature merge` refuses a branch that adds or changes a path there, into a feature or a detached branch, and
     `qargi feature finish` refuses a feature that carries one, before its plan (`draft-not-mergeable`, exit 1, the paths named, nothing
     changed; a branch that deletes its draft again merges). `qargi release push` refuses a release head that carries one the same way,
     before its plan and again right before the push, so a release fix commit never sends a draft to origin. After `qargi review apply`, the draft enters the library by
     `qargi skill|tool import --from-run RUN`, with its own review, plan and approval ([Authoring through a member](../skills-tools-and-memory/finding-tools.md#authoring-through-a-member)).
   - A branch you make or push yourself while a run is out is accepted once you journal it with
     `qargi ref note BRANCH origin/BRANCH` (a ref that existed before the run still has to be explained). Note a hand move of a branch
     (a detached one such as `gh-pages` too) before the next `local prepare`: a move made after an earlier note and before a prepare can never be
     journaled afterwards, because verify accepts a moved ref only through a chain of journal lines from the value seen at prepare, and a note starts
     where the earlier note left the ref. When that was missed, re-prepare the runs prepared since (`qargi local clean RUN --discard`, then prepare
     again). A branch you delete with
     git (`git branch -D`, `git push --delete`) is journaled with `qargi ref record --deleted BRANCH OLD --why "<reason>"` (OLD is the
     commit it was at; `origin/BRANCH` names a branch of origin, asked live; a long-lived branch is refused); a run prepared before then
     verifies and cleans with the deletion named as `qargi ref deleted`. A branch deleted and made again with the same name is
     `ref record --deleted`, then `ref note`, whose line starts at absent. A branch you reword by hand with the same tree
     is `qargi ref record --rewrite BRANCH OLD NEW --why "<reason>"`, for an `agent/*` branch and also for a `release/*` or `hotfix/*`
     branch that origin does not have yet (asked live), never a long-lived or a feature branch. The harness's own
     `worktree-bridge-*` branches are left out, as are the refs you declare a runtime's own with the answer `runs.owned_refs`
     (glob patterns such as `refs/heads/foo-*`; verify and clean name the pattern).
   - The answers a run is checked and applied by (`runs.owned_refs`, `repo.long_lived`, `repo.parking_branch`, `git.author`,
     `review.keep_author`) are the copy `local prepare` took into your registry: change one and the runs prepared after it follow,
     not the ones already out. One exception: a plain `qargi local clean` also accepts changed refs outside `refs/heads`, `refs/tags`
     and `refs/remotes` that today's `runs.owned_refs` names, for a finished run that `qargi local run` started and that passed verify,
     while the answer equals the approved copy `qargi project set` recorded in your state (`qargi help local clean` has the exact rule).
     An answer set before that copy existed, or changed by an import (which removes the copy), counts only once you set it again.
     An edit of the answers file by hand counts for the runs prepared after it, as `local prepare` freezes what the file says; clean of
     an older finished run needs the approved copy as well, because a member without the sandbox, or an import, can change the file too.
     For clean such an edit only suspends the approval until the file says again what you approved: withdraw an approval
     with `qargi project unset PROJECT runs.owned_refs` or replace it with `project set`.
   - `feature finish` is refused while a run of the feature is open. The message names each open run and the exact command that
     closes it; a read-only run, an advisor or a review that returned a `report.md` and no patches, closes with a plain
     `qargi local clean RUN`. A run whose patches you applied by hand (`git am`) is closed with
     `qargi local close RUN --applied-by-am`. Finish also refuses when the open-run registry is unreadable or malformed,
     or the runs cannot be enumerated; inspect the registry and resolve the error before retrying.
   - A read-only member whose runtime refuses its file tool for `report.md` writes the text under another name in OUT and runs
     `qargi local report RUN --from NAME` itself: that writes `OUT/report.md` and a minimal `manifest.json` and nothing outside OUT,
     refuses a build run, a run your registry does not name and, with the member mark set, any run but its own. A member whose
     writes are all refused returns the report as its final message, and you store it with `qargi review save RUN < MESSAGE`.
   - Keep `--scratch` on disk (prepare warns about a tmpfs, which a reboot empties). A passing verify also saves the run's output in
     `<state>/runs/`, and `qargi review apply --from-saved ID` applies it when the run directory is gone (`local list` shows such
     a run as directory gone).
   - `qargi local list --scratch DIR` shows each run's role, slug, age, whether it is applied and merged, and its STATE: `prepared` (no
     `qargi local run` has started it: a run of an in-session member is always this), `waiting` (its runner waits for a sign-in lane),
     `running`, `ended` (it finished, or its runner is gone) or `unknown`. The STATE is for your eyes only: it is read from the run's
     `dispatch.json` and the runner's process (its pid and start token; nothing is signalled) and decides nothing that verify, clean or apply
     do. `--json` prints the same list as one document of the draft kind `qargi-local-list` (its fields are in
     [JSON output](../reference/json-output.md#draft-kinds): the run, its role, slug, age in seconds, applied, merged, runtime, state, the
     whole seconds it waited for a lane and the repository path your registry recorded for it), and with `--lanes` the lanes in place of
     the runs.
   - `qargi local verify` and `qargi local clean` record the seconds of each phase in the run's registry line and print one `timings:` line
     when you give `--timings` (one for all the runs of `verify --mine`, `clean --applied` and `clean --stale --yes`, which also ask the
     origin for its refs once for all of them, never again in the next call).
   - `qargi local clean --applied --scratch DIR` cleans the runs that are applied and merged and keeps the rest, one line for each kept run; over hundreds
     of run directories both verbs read the registry once and ask the repository's refs once for all the runs. A legacy run (made before
     the lifecycle) that is kept because its refs changed since it was prepared gets a line with the one command to run next: when its work
     is merged, `qargi local clean RUN --discard`, which archives it first. `qargi local clean --applied --legacy --scratch DIR` does both
     for every such run: it prints a plan (the runs, their sizes) and a token; with `--plan TOKEN` it archives each run's
     `out/` (and its records, bundle and saved copy) to `<state>/runs-archive/NAME.tar.gz`, reads the archive back and checks its size and
     its list of files, and only then removes the run. A run that is open (not applied, not merged), has a member alive or has a lifecycle
     is not in the plan. `qargi local clean --stale DAYS --scratch DIR`
     lists the finished runs older than DAYS days, and `--yes` cleans them (a run whose work is not applied and merged is kept).
   - `qargi local clean --orphans [--days N]` lists the `qargi-run.XXXXXX` directories under `/dev/shm` (or `QARGI_RUN_TMP`) that
     no run of your registry names, with their age; it prints a plan and a token and removes nothing until `--plan TOKEN`,
     and then only the unnamed directories older than N days (default 2), each archived first.
   - `qargi local clean RUN --discard` drops a run whose work nobody merged. It first writes `<state>/runs-archive/ID-DIGEST.tar.gz`: what the run
     returned, its clone with the commits and the uncommitted, untracked and ignored files, and the saved copies. The archive is read back and compared
     before anything goes, and the output names it and the command that restores it. It does not hold the run's TMP, its bare copy of your repository or its home, which
     holds copies of sign-ins. A run over 512 MiB, or one that cannot be read, archived or read back, stays: the verb prints a plan, and only `--plan TOKEN --approved
     WORDS` with your words removes it without an archive (`clean-archive-failed`). qargi never removes an archive.
   - Every `qargi local clean RUN` (also by `--applied` and `--stale`) also removes the saved scrub record of the run that
     `qargi review check` keeps in the state, so a run that was checked and never applied leaves none behind.
3. When the feature is complete (no open runs, no further tasks): `qargi feature sync NAME` (merges develop in), the advisor
   sign-off of exactly that head (`qargi feature review NAME`, [below](#the-sign-off-of-a-feature)), `qargi feature verify NAME` (the one whole-suite run per
   feature), then at once `qargi feature finish NAME`, the only merge into develop. The sign-off comes before the run because a
   pass counts only for the tree it ran on: a change that the review asks for after the run makes the run void. A finish
   without the owner's words needs both ([Without your words](#without-your-words)); one with them asks for the passing run only.
   Before it takes the slot of the queue (and, with `--on`, before anything is sent) `feature verify` makes the checks of
   `feature finish` that need no run, in finish's order: no open run of the feature, no graft file, no work of a run without a
   passing [task check](task-check.md) and no failed one that nothing cleared, no draft (a diff that cannot be
   listed fails the check, as it stops finish), no duplicate changelog numbers, develop inside the head (read with replace objects
   off), origin's develop inside develop (asked with `ls-remote`; an origin that cannot be asked is a note), no history of a
   detached branch, and no replace ref of the head. While a finish that was cut off waits to be completed, only the graft file and
   the replace ref, as its completion makes; the record of a finish that stopped before anything reached origin is stale (finish
   removes it and makes all of its checks), and all the checks are made. A check that fails refuses the run
   (`verify-not-finishable`, exit 1), each one named with what clears it, and nothing is run, queued or recorded, no lock is
   taken and no waiver is spent. `--checkpoint` makes it a deliberate checkpoint: the same lines are a note and the run goes on;
   its pass is an ordinary pass, and `feature finish` makes all of its checks again.
   `verify`, `status` and the plan of `finish` also print whether the head has a sign-off, and the newest review entry of the history whose base is the feature
   (`review: accept at COMMIT by SLUG, N commit(s) behind (a note: no sign-off, refuses nothing)`, or that there is none). It is a note: a review entry without the mark is evidence, not
   a sign-off.
   `qargi feature status NAME` shows commits ahead and whether the whole-suite run is
   current (when it is not, it says which merge or sync moved the head), and for each open feature that holds a pass at its head
   whether develop is still inside that head (when it is not, a sync and a new run are due). `verify` warns when another suite may be running, and a
   failed one ends with the failing tests and the path of the log. After a failed run, look at the failure first. The lead may run
   the suite again on the same head: qargi does not refuse it and asks for no new commit. A changed head needs its affected checks
   and a review of the new head. `feature finish` needs a passing run at the current head, and so does a release that needs a run of
   its own (`qargi release verify`). Whole-suite runs of one user never overlap on a host: before its suite
   starts `verify` (and `release verify`) waits its turn in a first-in, first-out queue, prints one line naming the holder and its place when
   they change, and records the wait as `queue_wait_s` in the history (it is not in the seconds of the suite); `--queue-wait SECONDS` bounds
   the wait and refuses at the bound with `suite-queue-busy` (see the [queue reference](../reference/suite-queue.md); `qargi suite run -- COMMAND` puts a suite run by hand in the same queue).
   The run can be made on another host that has the project and the same qargi: `qargi feature verify NAME --on DEST` asks it over `ssh`, sends
   the exact head as a git bundle and pushes nothing. The pass comes back signed by a key the owner accepted, counts for exactly that commit and
   tree, and only when it left out nothing that this host runs. It counts for `feature finish` and never for a release: finish gives no proof line
   and develop keeps no record, so `qargi release verify VERSION` runs here before `release start`
   ([setup, rules and refusals](../reference/suite-serve.md)).
   The command `verify` runs is the project's `test_command` (for a release, `release.test_command` when set). A project may instead declare
   **gates**, the answer `gates`: an ordered list of `{"name": "...", "command": "...", "tier": "feature" | "release"}` (the command is a
   command line or a list of words, as `test_command`; names are unique and non-empty; `qargi project set` and `project validate` check
   the list). These three answers say what a pass means, so a change of one in `qargi project set` or `unset`, a first value included, takes a plan token and
   the owner's words (`check-answer-unapproved`), and a member run is refused. No import and no `project init --force` changes a stored one, and `project attach
   --force` shows a change in the plan it asks for. `feature verify` then runs the gates of tier `feature` in order and stops at the first failure; `release verify` runs the
   feature gates, then the release gates. Declare the gates of a tier cheapest first (a linter before the long tests): a run stops at
   the first failed gate, so a cheap failure then costs seconds and not the whole run. The order is part of what a run record is
   compared by, so a new order makes the earlier runs stale. Declared gates replace `test_command` and `release.test_command` (a gate with the same command runs
   it; otherwise `verify` notes that it is not run). The verdict line is the same, `full suite: pass|fail at SHA`, so `feature finish`
   and the release steps work as before; the run record lists each gate with its result (`pass`, `fail`, or `not run` after a failure) and
   `feature status` and `release status` show a `gates:` line. A failed run names the failing gate, and when a gate of the same tier that
   ran before it took at least 2 s more and at least twice as long (whole seconds: the margin keeps a gate of milliseconds that reads
   1 s from giving advice), one more line says so: `advice: gate unit (3s) failed after gate e2e (612s) of tier feature, which took
   longer: declare the gates cheapest first, since a run stops at the first failed gate`. The advice changes nothing: the verdict, the
   record and what `feature finish` accepts are those of any failed run. Absent, nothing changes.
   `verify` runs the gates in order; the CI workflow of the scaffold makes each gate its own job and the jobs run in parallel. A feature-tier
   gate's job runs on every pull request; a release-tier gate's job runs only on a pull request from a `release/` or `hotfix/` branch (and
   when the workflow is started by hand), as only `release verify` runs that gate.
   The workflow of the scaffold holds the two lines that the release check on GitHub.com reads (see the release steps below): its `run-name`
   line, and a `# qargi-release-checks:` line that lists the job `test`, or, with gates, the name of every gate as JSON on one line (ASCII only,
   so a quote, a backslash or a letter outside ASCII in a name is escaped and the line reads back as the name of the job). The renderer
   refuses more than 100 gates, as a release reads one page of 100 jobs of a run.
   A feature gate whose check a release gate runs as well (a release gate that builds and tests everything, say) may carry
   `"covered_by": "NAME"`, NAME being a release-tier gate (`project set` and `project validate` refuse any other name). `feature verify` still
   runs the gate; `release verify` lists it as `covered by NAME` and does not run it, and its result in the record and the `gates:` line is
   `covered by NAME` when NAME passed, and `not run` when NAME failed or was not reached because an earlier gate failed.
   A project may also declare **`verify.environment`**: every whole-suite command, the test command or each gate, then starts through
   a launcher that gives it default signals, only the declared descriptors, a session with no terminal, a cgroup scope with the cpu
   controller on, and an environment built from an allowlist. This is stricter than CI and than your shell, a part that cannot be
   applied refuses the run with a code, and a refusal can be waived for one run on the owner's words. Absent, nothing changes. See
   [verify.environment](../reference/verify-environment.md).
   A suite may name the cases it did not run, in the file that `SUITE_SKIPS` names; the record of the run then holds them as `skips`. See
   [Skip report](../reference/skip-report.md). `feature status` and the plan of `feature finish` print how many they are, and the earlier runs of
   the head from the [history](../reference/history.md) (a fail before the pass, say); neither refuses a finish with your words.
   A verify whose record cannot be written (a full disk, say) exits 1 and says so. After a pass the record of an earlier run stays; after a
   fail that record is removed, or emptied where it cannot be removed, so an older pass of the same commit no longer counts.
   The record of the last run (`$STATE/releases/PROJECT-BRANCH.json`) also holds `tree`, the tree of the checkout the suite ran in (read in
   the run's own worktree, made and read with git's replace objects off, and the suite command and every gate run with them off too (`GIT_NO_REPLACE_OBJECTS=1`, which the `verify.environment` launcher sets in every environment it builds,
   after the declaration, and lists in its readback; a `verify.environment` that sets it to another value or passes it is overridden, and the
   verify says so; a test of a project that needs replace objects clears it itself), so a
   replacement below the root tree cannot change the files tested, by the checkout or through `git show`, while the tree id stays the same;
   the suite runs only when `git status` succeeds and reports no tracked change before it starts, so a checkout hook that left a
   tracked file changed, staged or not, or an index git cannot read, makes the verify refuse the run before the suite starts
   (`verify-tree-unknown`, exit 1): nothing is run or recorded, and an earlier record of the branch stays as it was). That check does not see
   untracked or ignored files, a change hidden by an index flag (`assume-unchanged`, `skip-worktree`) or anything that changes the files after
   it, and the entry of `qargi history` records the tree of the requested head whatever the check found; finish reads the record, not the
   history. `run`: `command` when the project's `test_command` ran and `gates` when declared gates did. `feature
   finish` reads them, and in every project writes a **proof line** into the body of its merge into develop when the record is a pass at
   the head, names the tree of the head, matches the project's current test command (or gates) and `verify.environment`, and has a
   well-formed time. The plan and `--dry-run` print it, `proof line: [qargi-proof] v1 tree TREE head HEAD result pass at
   20261129T101500Z seconds 512 qargi 0.3.13 run command suite SUITE env ENV`, or `proof line: none (the reason)`: no record, not a pass
   at the head, `the verify record has no tree (verify again with this qargi)` for a record of an older qargi, another tree than the head's,
   another command, gates or `verify.environment`, a malformed time. `SUITE` is the sha256 of the command that ran (for `run gates`, of
   the gate names, tiers and results in run order), `ENV` the first 16 hex of the sha256 of the `verify.environment` id or `none`. The
   merge message is exactly five lines (the subject, the line, and a closing sentence that says the line proves nothing by itself), written
   from a file with `git merge --no-log --cleanup=verbatim -F`, so `merge.log` and the cleanup mode cannot change it (a project with `merge.log` set gets no shortlog in a merge that carries a line), and it is never a
   trailer; finish compares the stored message with the one planned. When the claim line is as planned the merge stays, with a note
   if anything else changed: an appended line fails CI's shape check, and another edit (the subject renamed to another feature branch, say) is
   decided by the reader's normal rules. When the claim line differs (a field edited, the five-line shape kept), or a hook added a proof line
   where the plan approved none (a record with no tree), finish makes the merge again with the same tree and parents and the subject alone,
   checks the stored bytes against that subject, and only then moves any ref. A hook that refuses the message (a `commit-msg` or `pre-merge-commit` hook that limits the length of a line, say) makes the merge fail without a conflict; finish then makes it again with the subject alone (git's own message, with a `merge.log` shortlog if set), no proof line, and says so in one `note:` line, and a failure of that second merge, or a conflict, ends the finish as for any merge. The same remaking happens when the tree of the merge (read with replace objects off) is not the tree of the feature head, which the line names: git merged a replacement of the head (`refs/replace/`), and the merge keeps no claim it can see is false. An ordinary message, a subject or one with a `merge.log` shortlog,
   is left as git made it. A finish that merges nothing (the feature is develop's own head) leaves develop's tip as it is and does not
   inspect it. The message is read with replace objects off, and a read that fails ends the finish before anything is recorded. The
   plan token covers the claim as it will be emitted (the label `proof`): a changed claim is another plan (a verify run again changes the time
   when it falls in another second), and identical claim bytes keep the token. `release finish`, a hotfix finish and `feature merge` write no line.
   A pass counts only for the exact tree it ran on. `feature finish` reads the whole-suite record of the feature once, and every step
   is held to that one snapshot: it must be a pass at the feature head merged, of the current test command (or gates) and
   `verify.environment` (`finish-suite-unproven`, exit 1), and it is the very record carried to develop, so a run that failed again at
   the same head is never carried. A feature head with a replace ref is refused (`finish-head-replaced`, exit 1), and whether the feature
   holds develop is read with replace objects off. `feature finish` refuses a merge whose tree (read with replace objects off) is not
   the tree the whole-suite run tested: the tree of the feature head and the tree the record holds must agree (`finish-tree-unverified`,
   exit 1, before any ref moves). A record with no tree was written before records held one; it shows no tree the suite ran on, so it
   is refused too (`finish-suite-unproven`): run `qargi feature verify NAME` again. A new `feature verify` never writes such a
   record, since it refuses a checkout whose tree it cannot establish. A finish that was cut off is completed
   by the same command, which runs these gates again, whatever steps the finish had done, before any step that is left (develop moving,
   its record, the deletion of the branch here and on origin). Origin's develop is asked with `git ls-remote` and never fetched, so no ref
   changes before the token and the gates. `--expect-tree TREE` on `feature merge` and `feature finish` (the full id, 40 or 64 hex
   digits, `git rev-parse COMMIT^{tree}`) holds the merge to the tree you name: another tree is refused (`merge-tree-unexpected`, exit 1) and
   nothing moves. The plan shows the tree and the token covers it, so another TREE is another token.
4. `qargi release start VERSION` cuts `release/VERSION` from develop (only from a head that passed the
   suite: the pass of the finished feature counts, unless the project declares a release-tier gate or, with no gates, a
   `release.test_command` that is not its `test_command`; `qargi release verify VERSION` then runs on develop first) and bumps `VERSION` and the changelog date. Like the pushes and merges it prints a plan (the branch, the base, the files
   the bump commit changes) and a token first, and applies with `--plan TOKEN --approved "<your words>"`, which also writes the
   audit log line. `qargi release push VERSION` opens the pull
   request into master so CI runs on the commit to be released. For a GitHub.com project, the repository comes from
   `repo.url`. Both push and `release fix VERSION --push` look for a single open pull request from the release or
   hotfix branch in that repository into master. Pull requests from forks are left out, even when the fork's branch
   has the same name. Two pull requests from the repository's own branch refuse, whatever their targets, and so does
   a list of more than 100, which may be incomplete. An existing pull request must point at the live origin branch tip
   before the push. The plan binds its number and that tip. After the push, qargi confirms the same number at the
   pushed commit. Before opening a new pull request, qargi reads the exact branch ref through the GitHub API
   in the repository named by `repo.url`, which may differ from the push destination. If the ref cannot be
   confirmed at the pushed commit, qargi opens no pull request and leaves the cut's push step incomplete.
   After creation it confirms the new pull request's number and head commit. GitHub can show the old head for a
   moment after a push. While the same open pull request shows the head from before the push and nothing else about
   it changed, qargi looks again for up to 15 seconds. Any other difference refuses at once. If confirmation fails,
   the branch may already be on origin. Check the pull request and plan the push again. Under a cut, run the same
   command again instead: the cut records the head it pushed, and its token covers a retry with the same pull request
   while origin is still at that head. A head that the cut did not push needs the push's own plan.
   If the lookup command fails, the plan
   warns that it can push only the branch. Applying that plan while lookup still fails runs the usual push gates,
   pushes the branch, then exits with a failure because the pull request could not be verified. A successful lookup
   requires a new plan. A cut never authorizes a branch-only push. Use the push's own plan and approval
   when lookup is unavailable or the forge is unsupported. For a repository outside GitHub.com the plan
   of the cut and its next steps say so. Open the pull request yourself after that push. The cut then goes
   on to `release verify VERSION` at the pushed head and `release finish VERSION --ignore-checks "WORDS" --plan TOKEN`, with the cut's token. Push checks the approved addresses again after
   the last lookup. Ambiguous or conflicting identities stop the push before it moves the branch.
   `qargi release finish VERSION`
   merges the release branch into master (`--no-ff`) and tags that merge commit, then merges the tagged master commit into develop
   (`--no-ff`, message `Merge tag 'VERSION' into develop`) and pushes. Master therefore holds no merge commit that develop lacks:
   the release's commits and every earlier master merge reach develop through that one merge, GitHub shows develop not behind
   master, and `git describe` on develop reaches the release tag. History already on master is not rewritten; the first finish
   of this shape brings the earlier master-only merge commits into develop. CI does not run the whole suite again on that push to
   develop when its tree equals the tree that the release pull request into master tested and passed. Every run that has the whole
   suite records the tree it tested and what started it: the job `tree` reads the tree hash of its checkout (the merge ref on a pull
   request, the commit on a push) and the job `tested` has it in its name, `tested tree <40 hex> push`, `tested tree <40 hex>
   pull_request into <branch>` or `tested tree <40 hex> workflow_dispatch`; they hold no permission and nothing waits for them. The
   workflow run object is not used for this: its `pull_requests` lists only pull requests that are open when it is read, so it is
   empty for the release pull request by the time `release finish` has merged it. On a push to develop the `carry` job of
   `.github/workflows/test.yml` (`.github/carry.py`; push only, with `actions: read` and `contents: read`) looks at the commits among
   the ten behind the pushed one that have the pushed tree themselves, asks for their successful runs of `test.yml` and accepts the
   first that is a push run of this repository or a pull request run into master of this repository (no fork, no manual run, no pull
   request into another branch even with the whole suite, no run that was itself carried), at most 7 days old, whose `tested` job
   names exactly the pushed tree and a source that fits the run, and with all six shards and `result` green. A run at a commit that
   has another tree is never read, whatever its jobs say. The shards are then skipped, one job runs the fast tier on the pushed
   commit, and `result` is green with the source run named in its line. When develop moved between `release start` and `release
   finish` the trees differ; a run of an older workflow names no tree; and when `carry` finds no such run, cannot reach the API or
   doubts anything else, the whole suite runs as before; a manual run always runs it. `carry` writes its outputs `carried_from`, `tree` and, last, `carried`, and the workflow takes a carried verdict (the fast tier, and the line of `result`) only when `carried_from` is set too, so a write cut short never selects the fast tier on a verdict with no source. The people who can push to the repository are
   trusted: a branch with a changed workflow could name any tree.
   The proof line of `feature finish` gives a push to develop the fast tier alone. In the same job, before `carry`, the step `python3 -I
   .github/proof.py` (no token, no network) reads the merge commit that was pushed and checks that: the event is a push of develop that
   created nothing and forced nothing, and its `after` is the checked-out commit; the commit has two parents and its `before` is the
   first; the message is the five lines of `feature finish` with a subject `Merge branch 'feature/NAME' into develop`; the line has the
   layout, version 1, the tree and head of this very merge (the first parent is an ancestor of the second, whose tree the merge has),
   `result pass` and `run command`; the digest of its command is one of those in `.github/proof-commands.txt`, a file that is the same
   in the develop before the push and in the pushed commit, so a push that changes it (the one that adds it too) is declined and every
   accepted command is listed on both sides; nothing under `.github/` differs between the first parent and the pushed commit (`ci-changed`: the workflow,
   the reader, `carry.py`, the list or any other file there, so a change to CI itself always runs the whole suite, or the carry decides); and the line is at most 7 days old and at most 10 minutes ahead of the clock. A line that
   says `run gates` is shown and never accepted. The step writes `proof_tree`, `proof_reason` (a fixed code such as
   `suite-unknown` or `policy-changed`) and, last, `proof`, so a write cut short never leaves `proof=true`; the workflow takes the proof side of
   `fast` only from all three. It reads the commit's structural headers as git lays them out (one tree, then the two parents, nothing
   repeated or misplaced), gives git's error text a total byte budget (over it the decision is the error), and prints only fixed text and
   the tree of the checkout, never a byte of the commit message, not even the version. When it is accepted, or a verdict is carried, the shards are skipped, one job runs the fast tier, and `result` is green with the line `fast tier
   only: the merge message of qargi feature finish claims a passing run ... not a CI run` (and the source run when a verdict is
   carried too). A push with no line, or a line CI declines, falls back to the decision of `carry`: a carried verdict with the fast tier,
   or the six shards.
   What this trusts: the line is a claim, not a proof. It says that the verify record of the feature head names this tree, this command
   and a pass, and CI trusts whoever wrote the merge message, which is `qargi feature finish` in the normal case and anyone who can push
   develop otherwise. CI does not check that a suite ran, where it ran or with which tools, and a local run is not hermetic: local tools,
   `/dev/shm`, the home directory or the network can make a test pass there and fail on a clean runner. CI also trusts what develop holds:
   the workflow, `.github/proof.py` and `.github/proof-commands.txt` come from the pushed checkout, so write access to develop is the
   authority over all three and over what a listed command runs; review of a change to them is the guard, not this check. What bounds
   the claim is the release pull request into master, which always runs the whole suite. In the normal online `release finish` those
   checks gate the release; the documented exceptions are checks that cannot be read or that nothing can prove (the states that go on in the
   table below), with `--ignore-checks "<the owner's words>"`, and a repository with no origin. In all of them `release verify` at the released head stands in. A false claim therefore costs a late finding, a test that fails only in CI shows up at the release
   pull request, possibly mixed with other features; the develop commits in between carry a fast-tier verdict only.
   Both finishing verbs (`feature finish`, `release
   finish`) write an intent record under the state (`finish-intent/`) before they push, and remove it when the last
   step is done. If the process dies after the push, run the same command again: it asks origin, and when origin
   holds exactly what the record intended it shows the local steps left (move the branches, delete the branch, the
   audit line) with a plan token, and applies them with `--plan` and `--approved`; when origin still has the old
   values it drops the record and the tag and starts again; when origin holds anything else it refuses and names the
   ref. `review apply` keeps its record in the state too (`apply/RUN-ID.json`): a run is not applied twice though the
   `applied` file of its directory is removed, and a re-run after a death finishes or redoes the apply. `release status` and `release
   verify` work as for features. `release status` shows the checks of the pull request and, after the finish, what
   is left (tag on origin, GitHub release, assets, signatures); `release finish` lists the checks and refuses
   while they have not passed.

   `--ignore-checks "<your words>"` passes over checks only when they cannot be read, or when all of them passed on a
   head without a workflow, and only with a recorded passing `release verify VERSION` at exactly the head that is released. One rule decides at the plan, the apply, the
   final confirmation and the resume of a signed finish:

   | State of the checks | What it means | With words and the local pass |
   |---|---|---|
   | `failing`, `pending` | a check failed or has not ended | refused |
   | `rejected` | the evidence was read and proves no pass: the run or its jobs do not fit this release, no check passed, a check was skipped although the released commit has no workflow, the combined state of such a commit does not cover its checks, gh failed although its rows show a failed or pending check, gh gave the exit status for pending checks (8) with output that is no check list | refused |
   | `nochecks` | none is reported, and the released commit has a file `.github/workflows/*.yml` or `*.yaml` | refused |
   | `nopr` | there is no pull request; `release push` opens one | refused |
   | `nogh`, `noauth` | gh is missing or not signed in | goes on |
   | `unreadable` | a lookup or its decoder failed | goes on |
   | `unsupported` | the repository is not on GitHub.com | goes on |
   | `noci` | none is reported, and the released commit has no such workflow file, so there is nothing to read | goes on |
   | `outside` | on GitHub.com at least one check is reported and every one passed, and the released commit has no such workflow file, so they come from another CI service or an app and qargi cannot prove them | goes on |

   With `outside` checks every reported one must have passed, because no workflow says which of them are required. A failed or cancelled one makes the
   state `failing`, one that has not ended `pending`, and a skipped, neutral or unknown one `rejected`. They refuse whatever words are given, also
   while the other service is down. When the released commit has a workflow file, the state is never `outside`: that workflow has
   to prove the release, and checks of another service that passed do not replace it. Only files in the directory itself
   count: a `.github` or `.github/workflows` that is a symbolic link counts as no workflow.

   `gh pr checks` lists one check for each name, the one that started last, so it can leave out a failed or running check
   of another app. For `outside` finish therefore also reads GitHub's combined state of the released commit, which
   counts the newest run of each check of every app (not the runs of GitHub Actions that belong to no push or pull request), and requires that each one passed. A failed one there makes the state `failing`, one that has not ended `pending` and any
   other result `rejected`. When that lookup fails, the state is `unreadable`, or `rejected` when its output shows
   a state that is no pass. One limit stays: when one app reports a check of the same name again for the commit, GitHub
   counts only its newest run, as for a check that was run again.

   The words count only for the state they were given for. The plan token binds that state with its reason, and the
   record of a prepared finish keeps it. Words given for one state or reason, or while the checks passed, do
   not cover another one later: plan again. Under a cut the state is the one that the call reads first. The merge into
   master must also have the tree of the tested head. It has another one when master holds changes that the
   branch lacks: merge master into the branch, push and verify again.

   A release may remove workflow files, as a project that gives its CI up does. finish does not refuse that. For each
   workflow file that master has and the released head does not, the plan prints a line `warning: master has the
   workflow FILE, and the released head SHA does not`, and the apply, the final confirmation and the resume print it
   again. In a state that words can cover, the reason names the same files, so the plan token binds
   them, the record of a prepared finish keeps them, and the audit line has them beside the words.

   Status and finish read checks by pull request number and confirm the identity before and after reading them.
   Another repository or base, a different branch or commit, or multiple open matches cannot qualify. A fork's
   pull request neither qualifies nor counts as a match, so a branch with only a fork's pull request has none.
   The finish token covers the repository, base, branch, full commit ID and pull request number. Apply checks them
   again with fresh check results after local work and before preparing or tagging. Signed finish does the
   same before sending or retrying its push, and the words of the preparation hold there only for the state recorded with them. Final confirmation requires successful reads of the exact
   release head both locally and on origin, even with `--ignore-checks`. The local branch under
   `refs/heads/` must point directly to the approved commit. A tag or symbolic ref cannot stand
   in for it. A missing or changed branch gives a `release-pr-identity` refusal.
   A read error, including failure to read the origin URL, stops the finish without a refusal code.
   These remote reads cannot prevent changes after the last
   observation. A cut records the target at approval and the pull request identity at push.
   A changed identity requires a new approval. A separately approved push updates the recorded
   identity but leaves the cut's approved target in place.
   Before preparation, `release push` and `release status` point to a separate finish plan if
   they cannot confirm both the approved target and the identity recorded by the push. When the branch has
   commits that the cut's last push did not send, `release status` names that push instead, with the cut's
   token only if the cut covers it, and the refusal of the finish plan says to push. Once prepared,
   follow the signing or recovery instructions. The cut token cannot approve the signed push.
   Once the push has reached origin,
   recovery completes the local steps even if the pull request has closed. Recovery after a signed push
   requires the recorded push address so another destination cannot stand in for origin. Before the push, a confirmed new
   pull request at the prepared head, including one found after service returns, lets the owner give up the
   stale preparation with a separate plan, even while it awaits a signature. Both `finish` and `sign-tag`
   recheck the prepared pull request identity while awaiting the signature. A replacement blocks signing,
   making or renewing a request and accepting a signature. Review both scopes in the `finish` plan.
   Approving abandonment removes any open signature request along with the preparation. Prepare again
   for the new pull request. A failed or ambiguous lookup cannot establish a replacement and leaves the
   preparation and request in place. If the branch or origin is missing, or status is inspecting
   the other branch kind, status withholds signing and push instructions for a remote preparation.
   If the branch moved after the preparation, pushed or not, status names the separate plan that gives
   the preparation up.
   A finish prepared without origin can still proceed locally at the prepared head.

   A built-in evidence adapter must establish the release repository, branch, head, review number and target
   both at the event and in the current association. Each declared job needs its own successful result in
   that run and a matching live check. Qargi reads declarations as data and runs no project validator.

   The GitHub.com adapter needs GitHub CLI read access to Actions
   and repository contents. Qargi reads the latest pull request run of the release workflow for this head,
   checks both repository IDs, the source branch and the pull request association, and matches the target
   recorded when the event fired. The run must have completed successfully. Each required job must have
   succeeded in that attempt and match a passing check by name and job link. The Actions job's `html_url`
   and the check's `link` must identify the same `https://github.com/OWNER/REPO/actions/runs/RUN/job/JOB`
   without a query or fragment. With a missing, empty or ambiguous PR association the evidence is rejected even
   when the title matches. The adapter rejects duplicate JSON fields and nonstandard constants
   (`NaN`, `Infinity`, `-Infinity`) throughout responses and job declarations. Missing or conflicting evidence,
   an incomplete answer (over 1000 runs for that head, pages that do not add up to the total, or over 100 jobs in
   the attempt), and partial reruns without every required job need a fresh complete run. The override does not cover them.

   A run for a fork's pull request at the same commit is no evidence and does not supersede the release's run.
   A later run of the same workflow for another pull request of this repository does. GitHub CLI reads checks by
   commit, so once a fork's run at the release head has started jobs, their results can replace the release's in
   the check list. The checks then do not pass until the release pull request runs again.

   When CI blocks `release finish`, a `release-pr-checks` refusal identifies the phase and the
   observed check state. GitHub CLI can report failed checks with exit 1 and pending checks with
   exit 8. A command error, a failed Actions or workflow lookup, or an unexpected decoder exit
   gives a plain error even if the command printed results before it failed. When those results show a
   failed or pending check, the state is `rejected` and no words pass over it. The same pull request identity rules apply.

   Every project on GitHub.com that has a workflow and finishes releases with its CI has to add two lines to one reviewed
   workflow under `.github/workflows/`. A project without a workflow, whose tests run only on another service, needs none: see `outside` above. The workflow records the event in its run name and declares its
   required job names in one comment at the release commit. Without them the checks are `rejected`
   however green they are, and waiting does not change that. `release status` and the refusal of
   `release finish` give the reason, and the refusal shows both lines. For an open release add them on the
   release branch (`release fix VERSION`), push and wait for the new run. For example, a workflow with a
   job named `build` can use the following lines. The workflow that `project new` and `project adopt` write already has both, for its job `test` or the job of each declared gate.

   ```yaml
   # qargi-release-checks: ["build"]
   run-name: ${{ github.event_name == 'pull_request' && format('qargi release PR {0} into {1} at {2}', github.event.number, github.base_ref, github.event.pull_request.head.sha) || github.ref_name }}
   ```

   Copy the top-level `run-name` line exactly, in place of one the workflow has already. It records the event's
   PR number, base and full head commit even if someone retargets the PR later. The workflow must run on pull
   requests into master. A hotfix starts from master, so until a release has carried the lines there, add them on
   each hotfix branch. Include `edited` in the pull request triggers to get a new run.
   Qargi trusts the repository's workflow authors and GitHub's records. Review changes to the declaration,
   event expressions and what the jobs execute. This repository declares all six shards and `result`
   and schedules CI on pull request edits, including a change of base.

   For repositories outside GitHub.com, push the branch and manage the review on the project's forge. qargi cannot read
   the checks there, so finish needs `release verify VERSION` to pass at the pushed head and explicit `--ignore-checks`
   words. The audit log records the words, the scope and the reason when checks were ignored. The override cannot transfer to a different pull request or resolve conflicting identities.
   Without origin, the local whole-suite requirement still applies.

   The optional answer `release.finish_check` (a command
   line, or a command as a list of words, `{version}` replaced; `QARGI_RELEASE_VERSION` is set) is the project's last word before
   anything moves: the finish plan and the `release plan` cut plan list it, and once the plan is approved `release finish` runs it
   in a copy of the branch, before any merge, tag or push. A non-zero exit refuses with the tail of its output and nothing moved
   (no ref here or on origin, no tag, no record). It is off unless set, and a member may not set it (`project set` refuses every
   `release.*` answer). The section of the version in `CHANGELOG.md` is the one the release branch has, on master and on develop
   alike, and on the open release branch that takes a hotfix, where any difference refuses: `release start` puts the dated heading above the categories that develop still has under the unreleased heading, so an entry
   develop adds to one of them during the release (with the union driver also one at the same place as a release fix) lands under the
   dated heading on the merge back. Before anything is tagged or pushed, `release finish` compares that section in its merges with the
   release branch's, byte for byte (a heading inside a fenced code block, of backticks or tildes as CommonMark reads them, is an example: it neither starts nor ends a section): entries that only develop's merge adds (an entry of more than one paragraph with its blank lines) go
   back under the unreleased heading, each at the end of its category (made at the end of the unreleased section when it is not there),
   in their order, in the merge commit itself, and the finish names them, when taking them out with the blank lines beside them gives
   back the release branch's section exactly; any other difference (a line changed or removed, a blank line added or removed, text that
   is not an entry, any difference on master) refuses with the lines and the remedy, and nothing is merged, tagged, pushed or recorded; a merge resolved by hand (`--resolved`) is held to the same rule, and a merge that drops `CHANGELOG.md` while the release branch
   has the section is refused too. A release branch with a `CHANGELOG.md` that has no dated section of its version (`release start`
   writes it in the first commit of the branch) is refused before the finish plan, as it leaves nothing to hold the merges to. To fix a failed check, `qargi release
   fix VERSION` makes a worktree on the release branch and `release fix VERSION --push` pushes the fix to the open
   pull request; `release fix VERSION --record` journals the commits first and asks nothing (item 6).
   Pushing the tag publishes the GitHub release through the workflow; for a tag that predates it,
   `qargi release publish TAG` creates the release from the changelog section (plan and token). A release on GitHub.com holds at
   most 125000 characters of notes; the workflow and `release publish` shorten a longer section alike, with `lib/release_notes.py`:
   a paragraph that says so and links the section in `CHANGELOG.md` at the tag, every entry that begins with `**Action` under a heading of its own, then the headings and entries in their order up to the last whole entry that fits, and a
   line with how many entries are not shown. The workflow runs the file from its own revision (`github.workflow_sha`), so a
   manual run from develop shortens the notes of an older tag whose tree lacks it. The plan of `release publish` says that the notes are shortened and to how many
   characters, and its token covers the text that is sent; a notes file (`--notes-file`, `release.notes_file`) over the limit is
   never rewritten and refuses the plan (`release-notes-too-long`). The files to attach can be built
   from the tag without touching your checkout: `qargi release assets VERSION` runs the project's `release.assets_command` in a clean
   worktree of the tag, `release sign` signs there, and `release publish` attaches `release.assets` (globs), `--asset FILE` and
   `--asset-dir DIR` from it.
   `release verify` also reads the workflow files of the tree it verifies (`.github/workflows/*.yml` and `*.yaml`, with no YAML library:
   the job ids under `jobs:` and the `name:` line of each job) and warns, on standard error, naming each job whose name and id match no
   declared gate name; a job whose name cannot be read (an expression, a block scalar, a flow mapping) is reported as unknown, a note and
   never a failure. `release verify --strict` refuses, before anything runs, when any job matches no gate name. With no workflow nothing new
   is printed; with workflows and no gates declared one note names all the jobs, instead of a warning each.
   Two optional answers say which jobs are not unmatched. A gate may carry `"ci_jobs": ["job", ...]`, the CI jobs (names or ids) that run its
   check under another name: the scan reports each as a note, `covered by gate NAME`, and does not warn. The answer `ci.not_gates` is a list
   of job names or ids that are aggregate or publish jobs and not gates: the scan leaves them out, so `--strict` does not count them. A name
   listed in either that no workflow has is a warning (it is not shown when a workflow or a job name cannot be read, as the name may be there).
   Two optional answers add generic checks, both warnings and neither a refusal. `release.version_files` is a list of paths
   (relative to the repository) of other files that carry the version, a manifest say: `release start` prints a warning naming the
   ones that do not yet contain the new version (as a whole version, so `0.2.1` is not found in `0.2.10`) and says to bump them on
   the release branch, and `release status` and `release verify` show the same check there; qargi never bumps them. `release.notes_file`
   (a file relative to the repository, `{version}` replaced, the notes `release publish` uses): the plan of `release push` warns of
   the items of the version's changelog section that the file does not mention. An item is a line at the margin that starts with
   `-`, `*`, `+` or a number and a dot; it is mentioned when its leading `` `backticked term` ``, else its first three words, occurs
   in the file, ignoring case and spacing. Without the answer nothing is checked.
   `release.after_steps` lists the project's own steps after a release, and qargi tracks them without running them. A step is a
   one-line string (its text is its name; the lead does it; no evidence is asked) or an object `{"name": "...", "command": "...",
   "who": "lead" | "owner", "evidence": "what shows it was done"}`; `{version}` is replaced and the names are distinct. `release
   finish` records the steps as pending (a file under the state directory) and shows each as `[pending] NAME (WHO): COMMAND`.
   `qargi release step VERSION NAME [--evidence TEXT]` marks one done once it was: it records the time and the evidence text,
   wants `--evidence` when the step's answer has an `evidence`, refuses a name or version the record does not have and a step
   marked done already (unless `--again`), and changes only the record, never running the command. It is the lead's verb: a
   member's guard refuses it. `release status VERSION` then shows `[done] NAME (WHO, TIME, evidence: TEXT)` and, last, the
   pending steps; the owner's read `waits for the owner: run COMMAND`. The record is kept across sessions.
5. A hotfix is the same with `--hotfix`: `qargi release start VERSION --hotfix` (from master), then
   `release push` and `release finish --hotfix` (master is merged and tagged as above; the tagged master commit is then merged
   into the open release branch instead of develop, if there is one). That merge keeps the hotfix's section of `CHANGELOG.md` as the tag has
   it, byte for byte, or the finish is refused with nothing moved: when it conflicts, resolve `CHANGELOG.md` as the release branch's file
   with the section of the hotfix's version from the master merge commit (`git show MERGE_HEAD:CHANGELOG.md` in the worktree) put
   above the sections below the release's own, not as the release branch's file alone (`git checkout --ours`), which drops it; a
   resolution that was refused is kept, and removing its `.done` file lets the next run merge anew. `release.preflight` does not run at the start of a hotfix: it is cut
   from master, which cannot have the content the hotfix brings; the plan of `release start --hotfix` says so, and `release push` runs
   the preflight in a copy of the branch before anything is pushed, so the fix must be committed first. The optional answer
   `release.hotfix_preflight` (a command line or a list of words, `{version}` replaced) is what `release push` runs for a hotfix
   instead of `release.preflight`, for a project whose stored preflight needs more than a hotfix brings or does not suit it; the
   plan of `start --hotfix` and of `push` name the answer that runs. A release (not a hotfix) never runs it.
6. One plan and one approval for the whole cut. `qargi release plan VERSION [--hotfix] [--date D] [--keep]` prints the plan of every
   step (start; push when there is an origin; finish; site when `site.enabled`) with what moves, and one token; `publish` is not in the cut.
   `release plan VERSION --plan TOKEN --approved "<your words>"` records the approval once (the words, the plan, an audit line `release:cut`)
   in `<state>/release/PROJECT-VERSION.cut.json`. Each step is then its own verb with `--plan TOKEN` alone: `release start`, `push`,
   `finish`, `site`; the words are the record's and are on that step's audit line, and each step prints the next. When the cut has a
   `site` step and the repository had an origin when the cut was approved (the approval records `site_push: true`, with the site branch
   and the push addresses of origin exactly, `site_dest`, credentials left out and `.git` kept, which are also in the token of the plan; a cut approved without an origin, or before
   this field existed, records or has none), `finish` does the site step itself, in the same command and under the
   same approval, once its own push (master, the second target and the tag) is made and final (`finish` under a cut is refused, `cut-not-covering`,
   before it merges, tags or pushes anything, when the cut's steps and the repository disagree about origin: a cut planned with no origin whose repository
   has one now, or a cut planned with an origin that has none now; the plan said what is pushed, and that no longer holds): it builds the site of the new tag, commits
   it on the site branch and pushes the site branch to origin as it stands then, with any local commits on it that origin does not have.
   Without that record, `finish` does not run the site step, ends with `next: qargi release site VERSION`, and `release site --plan TOKEN`
   is refused (`cut-not-covering`): the site step takes its own plan and approval, which show the push. The same holds when a later release
   is on the site branch (its `site.json`, or origin's as the last fetch or push left it, records a later version): the site of VERSION
   would replace it, which the cut does not cover, so `finish` does not run the step, says that it takes its own plan, and the next step of
   the cut names `qargi release site VERSION` with its own plan; the plan of the cut says so before the approval. If the site step fails (the build, a missing site branch,
   origin refusing the push), the release is not undone: `finish` says what failed, exits non-zero and names the retry,
   `qargi release site VERSION --plan TOKEN`. The cut's token covers that retry by the same rule: while no later release is on the site
   branch; when one is there by the time of the retry, `release site --plan TOKEN` is refused (`cut-not-covering`) and the site step takes
   its own plan, as above. A `finish` that was cut off after its push resumes the tail and the site step under the cut's token, by that
   rule too, and the site step is not done twice: a site step that the cut has recorded as done is
   refused (`cut-not-covering`, with the recorded result) when its token is used again, so the token of an older release cannot
   build and push its site on top of a later one. A cut that approved the push never records the site step done without it: with no
   origin remote the step stays pending (refused before anything is built, or exit 1 when origin goes away after the commit). The step is
   done only when every push address of origin has the build (each is asked, not the fetch address; one that `url.*.insteadOf` would rewrite
   once more for the question is not asked but pushed to), and a `release site` of its own plan
   approved with no origin, or one that pushed to other addresses than the cut approved, leaves it pending and says so. So does a
   `release site` of its own plan that built or pushed another site branch than the one the cut's record names (`site_branch`), for a cut
   approved without the push of the site branch too, and one that pushed to other push addresses than the record names (`site_dest`)
   exactly (the addresses the push went to, as they were checked right before it, not origin read again after it). A cut approved with no
   origin is completed by a build on its recorded site branch with no origin (a `release site` run again finds a build that is there already
   and plans to record the step only: it builds the site to check it and makes no commit or push). That record-only retry records the step
   for the head of the site branch it read, built and named in its token (`site-head`), and holds the branch there from right before the
   record until the record is written, with an open `git update-ref --stdin` transaction that only verifies the branch at that head (git
   holds the branch's lock meanwhile, so another run's move of it fails); the transaction is aborted afterwards and changes nothing. A branch
   that another run moved after it was read leaves the step pending and refuses (`plan-stale`, `site-head`); a branch at that head whose lock
   another git process holds leaves it pending too, and the verb says so and exits 1. If that `git update-ref` is killed (SIGKILL), it cannot
   remove the branch's lock file (`refs/heads/<site branch>.lock`): the run says so, and the next `release site` stops before it builds
   anything and says that the holder its hold record (`<state>/site-hold-PROJECT-DIGEST.json`, one for each lock file, removed only by the hold that wrote it) names has ended. Another git writer may hold that
   path by then, so the remedy it prints is to stop every git command that writes to the repository and then, if the lock file is still there,
   to remove it (`rm -- PATH`); it never removes a lock file itself. A lock file with no such record is reported the same way, saying that qargi
   cannot tell who holds it. A cut that approved the push but kept only `site_origin` stays pending, because the push addresses
   it approved are unknown. The retry under the cut's token that finds the build on the site branch and on every push address already
   ("nothing to commit") records the step for the head of the site branch it read before the build, and holds the branch there (an open
   `git update-ref --stdin` transaction that verifies it) until the record is written: a branch that another run moved meanwhile leaves the
   step pending (`plan-stale`, `site-head`), and no run moves it while the record is written. A change
   of `site.branch` or of a push address of origin (`/x/site` and `/x/site.git` are two), or an origin added or removed, after the plan needs a new plan: `finish` and `site` refuse
   before anything is merged, tagged, built or pushed, and a record that keeps only `site_origin` (origin's address as the ref journal spells it,
   without `.git`) and no `site_dest` does not cover the push either. The site push names origin, so origin is read again right before it: when
   the push addresses are not the approved ones by then, nothing is pushed, the commit stays on the local site branch and the step stays pending. A step
   runs only when what the plan fixed still holds: `start` finds its own plan as it was frozen, `push` the branch where `start` left it,
   `finish` the branch where `push` left it (the head the checks ran on), master and the second target as planned and `--keep` as planned,
   `site` the tag on the commit `finish` tagged. Otherwise it is refused before anything moves, and the step
   is run with its own plan and approval (a fix committed after `start` that changes a path outside `fix_paths`, below, is pushed
   that way, with `release fix --push`); the cut
   records that and goes on from the new state. `finish` is still the push and tag gate: the approval words are the owner's, and
   `--ignore-checks "<words>"` at the call is recorded; it covers only the states that go on in the table above, with a passing `release verify` at the head. `release plan VERSION` again, and `release status`, show which
   steps ran. `--again` discards the record. When finish is next, reopening the plan points to
   `qargi release status VERSION` (add `--hotfix` for a hotfix) for current pull request and signing
   instructions. If the cut was approved without a push and the repository still has no origin,
   `release start` and `release status` suggest finishing locally with the cut token. If origin was
   added after approval or removed from a cut that requires a push, the next step advises reviewing
   a separate finish plan. The single verbs and their own tokens work as before.
   A fix after `start`, and what the cut's approval covers of it:
   - `qargi release fix VERSION --record` journals the commits you made with git on the release (or hotfix) branch. It is a record of
     fact, like `ref note`: the lead's (exit 2 in a member run), with no plan, no token and no approval, and exclusive with `--push`,
     `--plan` and `--approved` (a usage error, exit 2). A run prepared before the commits then verifies. The head of the branch must
     follow the cut's anchor, the latest of the heads recorded for `fix`, `push` and `start`, along first parents, else it is refused
     with `cut-branch-moved`. It then says where the commits stand.
   - `release plan` prints `fix_paths` and keeps them in the cut record: the paths a fix may change and still go on under the cut's
     approval. They come from the project's answers: the directory of `release.changelog.fragments` (matched by prefix) when set,
     `CHANGELOG.md`, `release.version_file` (default `VERSION`, unless `none`) and each of `release.version_files` (matched by their whole
     name). `docs/` is outside, and so are the manual pages: a manual page is generated from the code. A rename counts on both sides.
   - Every commit since the anchor inside `fix_paths`: `--record` records `fix` in the cut and prints `inside the cut: push goes on under
     its approval`; `release push` (or `release fix VERSION --push`) with the cut's token then passes and records `fix` and `push`. A
     lead who never ran `--record` gets the same answer: push makes the same catch-up and the same check.
   - A commit that changes any other path: `--record` journals it, records nothing in the cut, prints the notice `cut-fix-outside`
     (`outside the cut: push will take its own plan`) and lists the commits that leave the paths (three and `+N`), exit 0. `release
     push --plan CUT` is then refused with `cut-fix-outside` and the same list; `qargi release push VERSION` without the cut's token
     has its own plan, which lists every commit since the anchor, and takes the owner's approval.
   - A push under its own approval records the push in the cut (the head and `own_plan`, its token) and leaves the cut live. The anchor
     is now the pushed head, so the commits before it are no longer counted, and a later fix inside `fix_paths` goes on under the cut
     again.
   - The answer `release.changelog.fragments` (a directory, relative to the repository; lead only) is for a project whose notes are
     files: a fragment is any file in it but `README*` and `.gitkeep`. With it `release start` counts the fragments at the base as
     notes (no `--allow-empty-notes`; the plan says how many are to be folded on the branch), and `release push` and `release finish`
     refuse with `release-fragments-unfolded` while the directory at the branch head holds a fragment, or the released section of
     `CHANGELOG.md` has no notes, is missing, or `CHANGELOG.md` is missing. Fold them in the fix worktree (`release fix VERSION`
     makes it), commit, then `release fix VERSION --record`: the fold is inside `fix_paths`. Without the answer nothing changes, and
     an empty unreleased section refuses with `release-notes-empty`, which names `--allow-empty-notes` and the answer.
   The approval is bound to the lead that recorded it: the record keeps that lead's identity, which is `QARGI_LEAD` when it is set
   and otherwise the instance id of this qargi state (the marshal verbs also honour `--as`; `release` takes no `--as`; the approval
   makes the instance id file when it is missing, for a named lead too, and refuses a moved or malformed one with
   `marshal-instance-moved` or `marshal-instance-invalid` whatever the lead's label), and every step under the cut,
   including a cut-off `finish` that resumes, is refused before anything moves when run by another lead, when the identity cannot
   be determined, or when the record names no lead (a cut approved before this binding). The refusal names the remedy that fits the
   state. While the release has not begun, the cut is approved again (`release plan VERSION --again`, then `--plan` and
   `--approved`). Once it has begun (the release branch or the tag exists, or the record shows start done), approving the cut again is not
   offered: with the branch or the tag there, `--again` would discard the record and then refuse, and when only the record shows
   start done it would plan the cut anew. The step is run with its own plan and approval, which is not bound, and so is every later
   step: nothing writes a lead into an existing record, so each later step under the cut token is refused again. When the refusal is
   for another lead, or for an identity that cannot be determined, the lead that approved the cut runs the step, or the other lead
   asks the owner to approve the step with its own plan. Leads without `QARGI_LEAD` are not told apart: every session of the same
   qargi instance without it is one lead and passes the check, which includes a Codex lead unless its session was started
   with `QARGI_LEAD` (see [Codex as the lead](../members-and-providers/codex.md#codex-as-the-lead)).
   This is defence in depth only:
   `QARGI_LEAD` is not authenticated, so it stops a confused or handed-over lead, not a hostile one; a project with no seat keeps
   that gap until the seat work of 0.3.4 fences it.

Merging into develop or master, starting a release, pushing and tagging each print a plan and a token first; apply it
with `--plan TOKEN --approved "<your words>"`. A merge that conflicts changes nothing and exits 3,
naming a worktree with the merge in progress: resolve and commit there, then run the same command
with `--resolved`. The second merge of `release finish` takes the master merge commit that carries the tag, so its conflict message
names the tag (`merging tag VERSION (the master merge commit abc1234) conflicts`); that commit is kept in a `.master` file beside the
worktree and a run with `--resolved` uses it only when it is a merge of exactly the current master and the release branch head
(any other file is removed and the merge made anew). A finish that fails otherwise (the second merge fails without a conflict, or its
changelog check refuses) removes the file it wrote; one an earlier run wrote stays.

## The sign-off of a feature

`qargi feature review NAME` gets the independent review of a finished feature at exactly its head. It is one command for what a lead did by hand:

1. It writes the brief from git and the records: the head and its tree, the diff stat, the state of the whole suite and the gates, and by name
   every changed file that defines or runs checks (CI definitions, test files, and files that the test command, a gate or a CI definition names).
2. It prepares a report-only run at that head on the profile `advisor`, and starts it when the project's runtime is one that `qargi local run` starts.
   With a runtime that works in the lead's own session it prints the path of the task block and exits 4; the same command, typed again when the
   member is done, takes the report in.
3. It compares the refs (`qargi local verify`), checks the report (`qargi review check`), writes the review entry of the
   [history](../reference/history.md), keeps the report as `STATE/history/signoff/PROJECT-NAME.RUN.report.md` and closes the run.

An `accept` gets the mark `signoff` in its entry, which binds the head, the tree and the commit of develop the review began
at: when develop is moved back behind that commit, the feature brings more than was reviewed and the mark no longer counts. The exit status is 0 only when the head has a sign-off.
`feature status`, `feature verify` and the plan of `feature finish` show it, and a finish [without the owner's words](#without-your-words) needs it.

**CI definitions.** When the feature changes a file that says what the hosting service runs (`lib/check-files.json` holds the patterns: everything
under the directory of a forge except `*.md`, and the files of the common CI services), the report has
a section `# Check definitions` with one heading `## accept PATH` for each such file, both names of a moved one included. Under each stand one line
that the diff adds or removes in that file, copied after `> `, and the reviewer's own words. qargi compares the section with git. A file left out, a
line that is not in the diff, the same words for two files, a heading of another form or a `## revise PATH` makes an accept no sign-off. The brief lists the names
and no line of the diff, so a report that only repeats the brief fails. That is as far as a program can tell: it shows that the reviewer opened each
change, not that it understood it.

**What qargi asks.** In qargi's own repository a feature may change a file that decides what the owner is asked: one on the list `ASKS` of `lib/signoff.py`, as the installed
qargi, develop or the feature has it. The report then has a section `# What qargi asks` in the same form, with `## same PATH` for a file when, with this change, qargi asks the owner no
less and accepts no more than before, and `## looser PATH` otherwise and in doubt. `same` is wrong too when a rule moves to, or begins to depend on, a file off the list, unless the
change adds that file to it. A reviewer writes `## looser PATH` for any other changed file by which qargi asks less or accepts more; silence about such a file asks nothing. The mark keeps each answer with the file's mode and blob. This section never refuses the sign-off: `looser`,
a file left out and a section of another form only mean that the finish asks the owner. When an accept leaves an answer out or unclear, `--again` asks another reviewer, and the last accept counts; a line with the word `looser` that has not the form is not settled that way. Under a title written in another way (a number, a colon, another level, bold) only the word `looser` counts, up to the next heading of the title's level or above that is no `same` or `looser` part (a number before the word, or `name: same`, is still a part; `name: looser` is a doubt, so the finish asks).
Apart from that, when any review of what would be merged said `looser`, or a revise was unclear where it had to answer, the finish asks the owner, whatever changed since and whatever a later review says. The reviews of every stored project of the repository count, and so does a kept report whose entry a `qargi history repair` moved out. Not found is, for example, the review of a commit which was rewritten before the work went on under another branch name, and one of a task branch whose entry a repair moved out. The plan
names the review, its commit and date, the file, and whether the file has changed since. Those reviews are the ones of a commit that only the feature holds, and the ones made for the branch or a
member of a join since a feature of that name was last merged; when they cannot be told or a report cannot be read, the finish asks too. The brief of the next review names such answers. The owner is asked whatever the
report says when such a file is removed, moved or no plain file any more, when the list loses a name or cannot be read, and when two members of a join changed such files.

**What leaves no mark.** A `revise`; a runtime that did not start; a reviewer that died; a report that cannot be read; a head that moved meanwhile. The
refusal (`signoff-not-taken`) says why, and the same command goes on from there: it drops a run without a report, and it closes a run of an older head.
`--again` closes a run whose report cannot be used. Before any run is dropped, what its reviewer wrote is in the history as an ordinary entry of its
commit. When it cannot be written there (a reviewer that died after its report, a report that breaks the form), its text and verdict are kept in
`STATE/history/signoff/`, the verb says so, and a `revise` among them counts like one of the history. So does a report whose verdict cannot be read: the head
is `disputed`, and what ends that is a new commit. When only the form of a report is wrong, have the member of your session correct it
(`qargi local report RUN --force`), then type `qargi feature review NAME` again. Do that before `qargi local verify` or `--again`: each of them takes the report as it stands.

**A reviewer that failed.** A run that ended in failure, as its lifecycle record says (a runtime that broke off, a time limit), and left a text without
a verdict has judged nothing. `--again` keeps the text and asks another reviewer, whose brief quotes it, and the accept of that later review counts.
An accept from before the failure does not. The `sign-off:` lines go on naming the failed reviewer. The head stays `disputed` when any start of the run
ended well, when you stopped the reviewer yourself, when no record says how it ended (a member of your own session) or when a file it left cannot be opened.

`qargi local clean` keeps the same rule: a plain one, `--stale` and `--applied` refuse the run of a review that is not taken in (`clean-review-open`), and
`--discard` keeps the report in `STATE/history/signoff/` and then archives the run, as of any discard, before the run goes; when either fails, the run stays.
`--orphans` and `--applied --legacy` keep what belongs to such a run. A run that `qargi feature review` drops itself is archived too: when no archive can be made,
the verb stops with the plan of that discard, and goes on once the run is removed. `qargi local run --again` refuses such a run too.

**A second review.** A `revise` stands for its head, whoever ran the review (`signoff-revised`). What ends it is a new commit that settles the finding (a
fix, or a text that says why it is none) and the review of that new head, whose brief names the earlier revise, quotes its report and asks for a look at what changed since that head; the verdict is for the whole change. `--again` is refused on such a head, since another review could change nothing; it is for an
open run, and for a second look at a head that is signed off. An accept beside a revise is `disputed`, which is no sign-off (`signoff-disputed`, exit 1).

**A damaged history.** A line of the history that cannot be read may be such a revise, so no head has a sign-off while it is there
(`signoff-history-damaged`). `qargi history repair` moves it to a kept file ([the repair](../reference/history.md#the-repair)). The sign-offs of before count no
more then, and a head that still needs one is reviewed again. A cut-off line that says it is a suite, check or hand run does not count as damage.

**Who can write the mark.** Only `feature review`, for the run it recorded itself. `qargi review check` by hand writes an ordinary entry, a member run is
refused, and an import of a lead-state bundle takes the mark off. For a runtime that `local run` starts, the report counts only as that run left it. For a
member of the lead's own session qargi cannot tell who wrote the report, and `qargi local report RUN --force` can replace it until it is taken in. The history is a file of the lead's own user and the mark is no signature: a
process with the lead's rights can forge it.

**Joins.** A clean join needs no sign-off of its own when each member has one at the head that was merged. It is clean when every commit on its
first-parent line since develop is a merge of a member or of develop, and git makes the same merge without help (`git show --remerge-diff` is empty). The
merge attributes that count are those of the merge itself, never those of what is checked out; with one in `.git/info/attributes` no merge counts as clean. A
conflict resolved by hand, a merge that needs a merge program of the configuration, a changed merge or a commit of its own gives the join work nobody
signed off: it needs a review at its own head, and the `sign-off:` line names that commit. So does a CI definition that is not, byte for byte,
the file that each member's review of it read, because both changed it or develop did: nobody read what the merge made of it.

**For a program.** `python3 -I lib/signoff.py state` prints the answer as JSON: `state` is `accept`, `covered`, `disputed`, `damaged` or `none`, `revise`
lists the reviews that say so, `unread` those whose verdict cannot be read, `failed` those whose reviewer failed before it gave one, `skipped` counts what could not be read, and `open` names a review of the head that nobody took in yet.

## A join of two features

Two features that are both reviewed and waiting may share one whole-suite run and one finish, never more than two.
Start a join feature and merge each into it, then sync, verify and finish the join:

```
qargi feature start pair --purpose "login and audit, one run"
qargi feature merge pair feature/login
qargi feature merge pair feature/audit
qargi feature sync pair && qargi feature verify pair && qargi feature finish pair
```

- The members are read from the history of the join: each merge on its first-parent line since develop whose subject is the one
  `feature merge` writes (`Merge branch 'feature/login' into feature/pair`), its second parent the member's head as merged. No record
  is kept beside the repository, so a join reads the same on every machine. A feature that merged only task branches has no member,
  and every verb behaves for it as before.
- `feature merge` asks the marshal for the member as for the join: no other lead may hold either (a member nobody leads passes,
  and its lease is released when the join lands it). A member's conflict resolved by hand and committed with another subject
  (`--resolved`) is rewritten to the subject `feature merge` writes, its tree, parents, author, committer and message kept, so that
  the join names the member; a signature on that commit is lost, as the rewritten commit is a new one. A third feature, or a join whose own
  members would make more than two, is refused (`join-too-many`, exit 1) and nothing moves. A join that holds work of its own from before
  its first member merge (a task merge or a commit on its first-parent line; a sync with develop is none) counts as one feature itself,
  so it takes one member only; a task merged after the first member is free, as the fix of a failed run of the join. A member that is a join itself, and
  the work of another open feature that would reach the join other than as a member (a task branch based on it, merged into a join),
  are refused (`join-other-feature`, exit 1): finish would neither check nor land that feature. A feature that merged only task
  branches is not a join, and its merges are not checked so.
- `feature status` lists each member with its head (inside the join, moved since it was merged, or without a branch), and
  `feature list` ends the join's line with `[join of feature/audit, feature/login]` and reports no overlap of a join with its member.
- `feature finish` asks the marshal for each member, after the graft file (`finish-graft-file`) so that no ancestry is read through
  a graft, refuses more than two features (`join-too-many`), a member that is a join
  itself or the work of an open feature that is not a member, whatever merge brought it in (`join-other-feature`), an open run of a member
  (`feature-runs-open`, the member named) and a member whose head is not inside the join because it moved after it was merged
  (`join-member-moved`: merge it again, sync, verify, then finish). `feature verify` makes the same checks, the marshal apart,
  before its run (`verify-not-finishable`). The plan lists each member with its head, and the token covers those lines, so one
  finish covers exactly those heads.
- Once develop holds the merge, a member lands only when its current head is the one the plan named and develop holds it: its
  branch is deleted as finish deletes its own (here, and on origin under `branches.delete_merged` `local+remote` when the plan named
  its tip there) and its lease is released. A member that moved meanwhile, for example before a finish that was cut off is
  completed, to a head develop holds or not, is kept with its lease and named on standard error.
- Never hold a ready feature back for a join, and never finish a member on the join's run. A failed run of a join is followed as any
  failed run: a fix is a new commit on the join (or a member merged again) with its affected checks and a review, then verify.
- A clean join of members that each have a sign-off needs none of its own; any other join does
  ([The sign-off of a feature](#the-sign-off-of-a-feature)).

## Without your words

`qargi feature finish NAME --plan TOKEN`, with no `--approved`, merges the feature, pushes develop and removes the branch when all of these hold. The gates of every finish come first, and
refuse with words too: the plan token, a pass of the whole suite at the head, no open run, a passing [task check](task-check.md) for the work of every run and no failed one that nothing cleared, develop and origin where the plan saw them, the tree of the merge, the secret scan.

| Condition | Holds when |
|---|---|
| `review` | the head has a [sign-off](#the-sign-off-of-a-feature): `accept`, or `covered` for a clean join. Disputed, damaged, none and anything unknown do not count |
| `suite` | the history holds a pass of exactly this head made on this host (one of [another host](../reference/suite-serve.md) takes your words), and at most one run of it that did not pass. A run that was cut off counts as one, and so does a damaged line that may be one |
| `skips` | the suite left out no line that develop's last pass on this host ran, by the [skip reference](../reference/skip-report.md#the-reference). With no such list yet, it left out none, or it is a suite that reports nothing |
| `tasks` | the lead replaced the check of no task in the feature ([the task check](task-check.md#a-replaced-check)); the plan shows the old command, the new one and the reason. A failed check of an earlier run of the same task is listed and asks for nothing |
| `paths` | the feature changes no submodule, no path that `ask_paths` names and, in qargi's own repository, no file that decides what is asked (`ASKS` in `lib/signoff.py`) unless the review says `same` of it, and no review of it said `looser` of any file or, as a revise, was unclear where it had to answer ([What qargi asks](#the-sign-off-of-a-feature)) |
| `rule` | `finish` is `auto` and `autonomy` is `act`, as both are built in, for the person and for every stored project of the repository ([the owner's rules](owner-rules.md)) |
| `seat` | no managed seat leads the project |
| `checks` | no other stored project of the repository has another `test_command`, `gates` or `release.test_command`, or a looser `task_check.sandbox` |
| `deploy` | the set-up answer `branches.develop_deploys` is `false`, and no other stored project of the repository says `true` |
| `origin` | origin's develop, asked live, is the develop that the feature is merged into, and every address a push to origin goes to is the repository of the answer `repo.url` |
| `data` | the configuration, the state and the repository are the ones the installed qargi uses: no `QARGI_CONF`, `QARGI_STATE`, `QARGI_HOME`, `HOME` or `GIT_DIR` that leads elsewhere |
| `tool` | the installed qargi runs the finish, not that of another checkout |

- The plan prints each condition with its state and says whether words are needed. The apply reads them again once the token fits, under the lock, and once more after the merge is made and scanned, right before anything moves.
  So a revise, a rule or an answer that arrives after the plan counts.
- Without a sign-off the finish is refused as `finish-needs-review`. That is something to get (`qargi feature review NAME`) and no question to the owner. Anything else that fails refuses it as
  `finish-needs-words`, each reason named. Neither moves anything. The plan says in one line what a yes covers.
- **The owner's words do not replace the review.** With `--approved` none of the other conditions stops the finish, and the audit line names what was not met. A head without a sign-off is refused as
  `finish-needs-review` all the same, a join that needs a review of its own too. Only when the owner said exactly that, a finish without a review, the lead gives `--without-review`, in the plan and in the apply. The plan then
  asks for "a finish without a review", its token covers what was missing (a token of a plan without the option does not serve, and a review that says `revise` after the plan voids the words), and it takes `--approved`.
  On a head with a sign-off the option does nothing.
- When the conditions cannot be read at all, no sign-off is known, also on a head that has one: a finish with the owner's words is refused as `finish-needs-review` and goes only with `--without-review`.
- `paths` compares the head with the commit where the feature parted from develop. Both names of a moved file and a change of mode count; a path that was changed and changed back does not. CI definitions are not on the list, because the sign-off names and accepts each one.
- The set-up answer is asked once, by `qargi project init`, `new` and `attach`. A project stored before that has none, so its first finish without words is refused and names the answer and the command that stores it.
- A separate clone of the same origin is another repository here: a project that is stored for it is not found.
- `review`, `suite` and `paths` say something of the feature alone. `origin` is what keeps everything else from being pushed with it: a commit that was made on develop here and never pushed, develop of an earlier finish
  that said `do not push` (`branches.push_develop` `false`), a repository whose origin has no develop yet. Each takes your words, and the reason names the commits. When origin cannot be asked, nothing is known, so that takes
  them too. The push goes only onto the develop that was asked right before it (a lease): one that moved in between is refused. It sends no tag, no submodule and no push option (`push.pushOption`), whatever git's settings say. The ssh, the
  scp-like and the https form of one address are the same repository, whatever user they name: `git@h:srv/x`, `ssh://git@h/srv/x` and `ssh://a@h/srv/x` count as one, as on a forge, although on a plain ssh server they can be
  different directories. An alias of an ssh configuration is not, nor are `http://` and `git://`, which are not encrypted, and an address that git, ssh and
  the web library could read differently (a `?`, `#`, `%`, a backslash, a blank, a second `@`, brackets, a dot at the end of the host): one of those counts only when it is `repo.url` letter for letter. A branch that would be deleted on origin while develop is not pushed takes words as well.
- In qargi's own repository a change of `lib/feature.sh`, `bin/qargi` or another file that takes part in it takes no words unless a review said `looser`, since most features change one. The brief of the sign-off names each to the reviewer.
- A finish that was cut off before the merge was held, by develop on origin or, when nothing is pushed, by develop here, is a new finish: its record is dropped, and every gate, condition and word is asked for as of any other.
- Once the merge is held, the finish is only completed, whatever a review says since. Without words that takes the line in the audit log that shows that this very finish was begun so.
  Without that line it goes so only while develop here has not moved yet (origin alone holds the merge) and every condition holds now. Else it takes words, and one that was begun with `--without-review` takes the option again too, unless the head has a sign-off by now.
- The audit log has a line before anything moves (`feature:finish-begin`) and one after (`feature:finish`), each with the merge, the head, the merged tree, develop before, the suite run and the review entries (`review none` when there
  is no sign-off). Without words they are empty of them and end `by qargi's rule`. With words they hold them and end with the conditions that were not met (`with the owner's words, unmet deploy,rule`, or `unmet none`).
  A finish with `--without-review` says `with the owner's words for a finish without a review, unmet review`.
  When a finish that was begun with words is completed with the plan token alone, its last line has no words of its own and ends `begun with the owner's words, unmet deploy,rule`: it stays a finish with words, and
  `qargi report approvals` counts it once, as one.
- **Nobody watches CI after the push yet.** A red run on develop is found by whoever looks: look at it yourself before you start other work on develop.
- `qargi prefs set --person finish=ask` brings the question back for every project, `--project NAME finish=ask` for one.

## A dry run before asking the owner

A token dies when what it hashed changes, and a refusal found after the owner approved costs a second approval. So the verbs that
are most often refused late take `--dry-run`: `release start`, `release push`, `release fix VERSION --push` (only with `--push`;
without it `--dry-run` is a usage error, exit 2), `feature finish` and `branch prune`. `QARGI_DRY=1` is the switch the scripts use
inside the verb; do not set it yourself.

- A dry run changes nothing: no ref, no push, no pull request, no audit line, no lock, no file in the state directory (the temporary
  worktree in which `release start` builds its bump commit is removed again, also when the run is interrupted). A helper that would
  write, or a git or `gh` command that is not a read (`gh api` included), ends it with exit 70, a defect of the verb.
- It prints the plan with the token of the plain plan and, last, `invalidated by: ...`, the labels of the plan. With `--plan TOKEN`
  it compares the token with the plan as it is now (`plan-stale` names the labels that moved) and prints each other refusal the
  apply would meet in the normal format, `qargi-refusal/1` line first with `dry=1` first in its `detail`. The first refusal ends it,
  as it ends the apply, except a check that is independent of the others, so several may be listed. Origin is asked with
  `git ls-remote` and never fetched. `feature finish` asks origin's develop that way in the apply too, so the two meet the same
  refusal: a tip of origin's develop that this repository does not have, or that develop does not contain, is refused with
  `finish-develop-behind-origin` (exit 1; fetch and reconcile develop first).
- The last line of standard output is `dry-run: N would refuse; nothing was changed`, and the exit status is what the apply would
  exit with: 0, or 1 when N is not 0.

## Attribution lines

With `review.trailer_policy reject` no commit with an attribution line reaches develop or master through a finish. `qargi review check` has always
read the series members return; the finishing verbs read every commit they would land, the lead's own and the merges they make included, with the
same matcher. A hit is `finish-trailer-rejected` (exit 1): it names each commit, the line of its message, what matched and how to clear it, and
nothing was run, merged, moved or pushed.

| Verb | What it reads, and when |
| --- | --- |
| `feature verify` | the feature's commits, before the suite runs, among the checks of `verify-not-finishable` (a note with `--checkpoint`) |
| `feature finish` | the same, in the plan, the apply and a dry run; then the merge it made and every commit that merge brings, before any ref moves |
| a merge taken with `--resolved` (`feature merge`, `feature sync`, a finish) | the message of the merge you committed, while its worktree is still there to amend it |
| `release verify`, `release push`, `release finish` (`--hotfix` too) | the commits of the release or hotfix branch: before the suite, before the push, before anything is merged; finish then reads both its merges before a file, a tag or a ref is made |

The commits read are those of the branch that no long-lived branch (`repo.long_lived`) holds and, in a fork, not the upstream line
(`upstream.into`) either; the release verbs count master and develop as long-lived whatever the answer says. A clean plan has one more line,
`attribution lines (review.trailer_policy reject): none in the 12 commit(s) of feature/x that no long-lived branch holds`. The token of
`feature finish`, and the own token of `release push` and `release finish`, covers the rule and its keys: a rule changed after the plan is
`plan-stale`. The token of a release cut does not cover it, since the cut is approved before the branch exists: each step under the cut reads the
rule as the answers hold it then, and its plan says so.

**Clearing a refusal.** Only a short-lived branch is ever reworded, never one that is on origin already:

- A feature: clean its runs (`qargi local clean RUN`), `git commit --amend` for the tip or `git rebase -i --rebase-merges develop` with `reword`
  for an older commit (`merge -c` for a merge), then `feature verify` at the new head and finish. A commit that came from a member of a join is
  reworded in the member's own feature, and the join is built again.
- A merge above the reworded commit that was resolved by hand conflicts again. Resolve it to the same content and run `git commit --no-edit`
  before `git rebase --continue`: when the resolution is the branch's own content, `--continue` alone drops the merge, and with it the commits it
  brought, without a word.
- A release or hotfix branch that origin does not have: in the worktree of `qargi release fix VERSION`, with HEAD detached, reword as above, then
  `qargi ref record --rewrite BRANCH OLD NEW --why TEXT`. A cut that stood at a rewritten commit no longer covers the branch: the next step takes
  its own plan and the owner's words. With no origin at all, `release verify` has to pass again at the new head first.
- A release or hotfix branch that origin has: only the commits above the one origin holds can be reworded, on the branch, and pushed plainly. For
  a commit origin already holds (a branch pushed before the rule was switched on, say) qargi offers nothing, since it never force-pushes: the owner
  replaces origin's branch by hand, or the version is abandoned.
- A line you did not write: a `commit-msg` or `prepare-commit-msg` hook, a commit template or a runtime's attribution text added it to the merge
  qargi made. Remove it there (`core.hooksPath`, `.git/hooks`, `commit.template`) and run the verb again.
- A kept merge: a merge from an earlier run (a `.master` or `.done` file of the state directory) is held to the rule too. The refusal names the
  file and the `rm` that lets the next run merge anew.
- Rewording an outside contributor's commit drops their co-author line: name them in the text or the changelog instead.

**A hotfix with a release open** goes into the open release branch and pushes that branch too. `release finish --hotfix` is therefore refused, before
its plan, when a commit of that release branch that origin's copy does not have yet carries a refused line: once pushed it could not be reworded any
more. The refusal names the release branch and how to reword there. A line origin already has there does not stop the hotfix (the finish of the
release itself will be refused for it), and a finish that pushes nothing is not held to it.

**A check that cannot be made is a refusal, never a pass**: a commit that is missing or damaged, no room for temporary files, an answer that cannot be
read, or a message with a NUL byte, which git does not show past. Every verb names the cause and what clears it.

**Never read**, so never refused:

- a commit a long-lived branch holds already, however it got there: made on develop by hand, merged or squashed on the forge and fetched (a
  forge's squash can add a co-author line itself), landed with `qargi gate merge --into`, or older than the rule. Pushed history is never asked to change.
- the upstream line of a fork.
- a finish that is resumed after its push, and a signed release finish that was prepared before the rule was switched on.
- the site commit of `qargi release site`, and the pushes of a feature branch under `branches.push_features`.
- a project of the plain methodology, which has no finish: there only the series of members are read (`project set` says so).

**What the matcher finds.** A line that starts with `Co-Authored-By:` or with the words `Generated with` or `Generated by` (letter case does not
count, and marks before the first word are skipped), and a line that starts with a key of `review.reject_trailers` and a colon. It reads lines, not
meaning. A line of prose that starts with "Generated with" or "Generated by" is refused, so wrap the text another way. `Co-authored by` with a
space, a Unicode hyphen in either form and a tab inside `Generated with` are not found. `Co-developed-by`, `Assisted-by`, `Signed-off-by` and others
are found only when listed.

**Switching the rule off.** Switching it on, or adding a key, is a plain `qargi project set`. Weakening it takes a plan and the owner's own words,
as a wider push answer does: any other value of `review.trailer_policy`, a key out of `review.reject_trailers`, or a branch new in `repo.long_lived`
or `upstream.into`, whose commits would no longer be read. `project set` and `unset` print the four answers and a token and refuse
(`trailer-rule-unapproved`); `project init --force` and `attach --force` refuse such a file; an import keeps the rule that is on here; a member can do
neither direction. The change is audited as `project:trailer-rule-weakened`.

While `review.reject_trailers` holds keys, `project set NAME review.trailer_policy none` is refused before any plan, since keys without the policy are not
valid. The way off with one approval is `review` as a whole, the policy none, the keys left out and its other keys as they are stored, for example
`qargi project set NAME review '{"scrub":"scripts/scrub","trailer_policy":"none"}'`. The refusal prints that command with the project's own values.

Not held, so the owner has to know of them:

- a hand edit of the answers file, and `qargi project remove` (a plan of its own).
- a second project name for the same repository: the rule belongs to a project's answers, not to the repository. After `qargi project init OTHER`
  with the same `repo.path` and without the rule, `qargi feature finish NAME --project OTHER` lands the line.
- another configuration directory (`QARGI_CONF`), which holds answers of its own.
- the lead relaying words that are not the owner's, which qargi cannot tell.

## Detached branches

A long-lived branch that must never meet the git-flow branches, such as a documentation site, is listed in the answers as
`repo.detached` (`qargi project set NAME repo.detached '["docs-site"]'`). qargi then refuses every merge between it and
develop, master, a release, a hotfix or a feature branch, in either direction (`feature merge`, `feature sync`, `feature finish`,
`release finish`), by name and by history: a branch cut from the detached branch cannot be merged into a feature, a branch cut from
develop cannot be merged into the detached branch. `feature start` and the other feature verbs refuse its name. Tasks are cut
from it as from any base (`local prepare --base docs-site`, `review apply`), and the finished `agent/<slug>` branch is merged
into it with `qargi feature merge docs-site agent/<slug>`: a plan, applied with its token alone, local only, nothing is pushed.

When origin accepts the detached branch only through a pull request, the local branch is not where the change lands, so the
lead works on a short-lived branch instead. The lead fetches, cuts `agent/pr-<slug>` from `origin/docs-site` in a worktree of its
own, and prepares the run with `qargi local prepare --base agent/pr-<slug>`. After `qargi review apply` the lead fast-forwards
`agent/pr-<slug>` to the applied `agent/<slug>` in that worktree, pushes `agent/pr-<slug>`, opens the pull request into
`docs-site` and merges it on origin with a merge commit, then removes the worktree. The local `docs-site` is never merged into
and need not be updated. After a fetch, `qargi branch prune` counts `origin/docs-site` as a place a branch is merged into
(the same `--no-ff` rule), so it clears `agent/pr-<slug>` and the applied `agent/<slug>`, and with `--remote` the branch on origin
if the host did not delete it. A pull request merged by squash or rebase leaves no merge commit: delete those branches by hand.

A documentation site kept on such a branch is regenerated when a release ships. With `site.enabled` set to `true` (and
`site.branch`, which defaults to `gh-pages` when `repo.detached` lists it, and `site.config`, default `site/site.json` with the
hand pages in `site/pages/`), a release cut does the site as its last step: `release finish` under the approved cut (see the cut,
above) goes on to `release site VERSION` after its own push, under the cut's one approval, and a `finish` with its own plan ends with
`next: qargi release site VERSION`. That verb builds the site of the
tag with `lib/site.py` to check it, commits the release it built on the site branch (`site.json`; the build's `_site/` is not
committed, because a Pages build needs it empty), behind a plan and token, and then pushes the site branch to origin (a plain
push, no force); the plan, shown before the approval, says so and names the destination, and its token covers the push: whether the
branch is pushed, the branch and the addresses a push to origin goes to (its push URLs, `pushInsteadOf` included, not only the fetch address), exactly as git gives them with only their credentials left out, so a plan made with no origin is refused once origin exists, and one made with an origin
once origin is gone or is another repository (`site` and `site.git` are two). Origin is read again right before the push, which names it; push addresses that are not the approved ones by then are not pushed to. With no origin nothing is pushed. If the push fails, the commit stays on the local
site branch, the verb says so, prints the manual push command and exits 1, and running it again takes a new plan and approval (the token of the plan
that was applied is stale once the commit exists) that pushes that commit (the plan says the build is there and the push is what is left) without making a
new one. Only a push that origin rejected as non-fast-forward (or "fetch first") is called one, with the advice to fetch the site branch and rebase it onto
origin's; a refusal of another kind, a hook of origin for instance, is shown as it is. `release status VERSION` says whether the site of that version is built and pushed;
pushed means what the site step means by it: every push address of origin has the build, each asked live, not the fetch address, so after a push that reached only some of
them the line says `not pushed` and names the address that lacks it; when an address cannot be asked the build is not called pushed either and the
line says why (`origin not checked: ...`), where it went by the last fetch before.
With an origin, `release site` journals its push once it has made it (the ref journal, verb `release:site`, from what origin had, asked live, to the commit it pushed, with origin's address), as every verb that pushes does, because the push moves a ref of origin that a run prepared earlier knew, and the verify of such a run then does not fail with "refs changed". A run prepared before the push, or while it was made, has the line from its own start on and verifies after the push. A push that fails is not journaled: no line is written for it, so nothing in the journal explains a move that was not made. A plain push that origin rejected as non-fast-forward cannot explain a later forced update to the commit it tried to push, and a push of that commit made by hand is not journaled either: run `release site` again, which pushes the commit it made (the plan says the build is there and the push is what is left) and journals the push once it has succeeded. The journal reader takes no line from before the start of a run, and the chain of lines it follows starts at the value in the run's own snapshot, so a line from B to C made before the run does not explain a move from A to C that the run saw start at A. If the journal cannot be written (a full disk), the verb says that the push could not be journaled, and does not say that it was. The same holds if qargi is killed between the push and the journal line: the push stands and the journal has no line for it, so `qargi local verify` refuses a run prepared before it (`ref of origin moved ... not in the lead's ref journal`). Prepare that run again (`qargi local prepare`): its snapshot then has the new value. Running `release site` again does not write the line (origin has the commit already: "nothing to commit"), and `qargi ref note origin/gh-pages` cannot chain the old run from a branch that origin already had, because its line starts at absent. A commit other than the one `release site` made, or a push of the site branch made without `release site`, is not explained by that line. `qargi ref note origin/gh-pages` records a first push of a site branch that origin did not have (the line starts at absent) and each later push of it after your own earlier note, along a fast-forward; a site branch origin already had when the run was prepared is explained only by the line of `release site`, so build and push the site with the verb.

Two optional fields of `site.json` add a line to the footer of every page, the 404 page included. `copyright` is one line of plain text (at most 200
characters, no `<` or `>`, shown escaped), for example `"(c) 2026 Example Author. MIT licensed."`; the forbidden words of `site.json` apply to it.
`license_url` is an `https://` address (no query or fragment) that the words "MIT licensed" in `copyright` link to; without those words it is not
shown and `lib/site.py check` warns. With `copyright` unset the pages are unchanged. The fields of `site.json` are listed in the header of `lib/site.py`.

The generator is not tied to qargi. Three more fields of `site.json` make it build the site of another project. `name` is the project name wherever
the pages show one (every title, the header, the "Checked against" line, the home and 404 pages, the default descriptions; default `qargi`).
`reference` is `true` (the default) or `false`: with `false` the build makes no `/reference/` pages, never imports `lib/commands.py` and checks no
command line, so the source needs only `CHANGELOG.md` (the releases page is made from it, in the Keep a Changelog form with `## [X.Y.Z] - DATE`
sections), `VERSION`, `LICENSE` and `README.md`. `code_words` is a list of program names (default `["qargi"]` when the name is `qargi`, none for any
other name); a command line in a hand page that starts with one of them is checked against the `lib/commands.py` of the source, so it needs
`"reference": true`. A wrong type is refused with the field and what it takes. The generator reads nothing from its own tree but its templates,
stylesheet and script, so a checkout of qargi builds the site of another project:
`python3 -I QARGI/lib/site.py build --release V --source OTHER_SRC --pages site/pages --config site/site.json --out DIR`. The release verb for the site
does the same for a project whose tree has no generator: it runs the installed `lib/site.py` on the tag's tree, so with `site.enabled` true and
`"reference": false` in `site.json` a project with no `lib/commands.py` builds and commits its site.

A hand page is written in a part of Markdown, and the build refuses the rest with the line and what to write instead. It takes a front matter of
`key: value` lines (`title`, which is the page's first heading, and `description` are required), headings from `##` to `####` that skip no level, paragraphs, code fences with a language word, `- ` and `1. ` lists two levels deep, pipe tables,
block quotes, rules, inline code, bold, italic, and links written `[text](url)` to `https://`, `http://`, `mailto:`, a page of the site (`/path/`) or an `#anchor`. It refuses
raw HTML, entities, images, links in angle brackets, reference links, footnotes, underlined headings, indented code, `~~~` fences, `*` and `+` bullets, and a heading in a list or a quote.

## Feature branches on origin

Two answers decide what the flow does with a feature branch on origin. `branches.push_features` is `never` (the default),
`when-shared` or `always`: `feature start`, `feature merge` and `feature sync` push the branch (a plain push, never forced) only
under `always`, or under `when-shared` when origin already has it. Setting it is the standing approval for those pushes; develop,
master and release branches keep their plans and tokens. `branches.delete_merged` is `local` (the default) or `local+remote`: with
`local+remote`, `feature finish` also deletes the branch on origin when origin has it and holds nothing the feature lacks; the plan
shows the deletion and its token covers origin's tip. `branches.push_develop` is `true` (the default) or `false`: `feature finish`
pushes develop to origin, when the repository has one, unless it is `false`. The first line of the finish plan says which
(`push: yes, to origin/develop`, or `push: no, develop stays local` and why) and the next line names the merge destination (`merge into: develop`);
the plans of `release finish` and `release push` carry the same two facts (`merge into: ...`, `push: yes|no, to origin/BRANCH`), and the token covers it.

A lead whose session cannot write to origin asks a program outside for these pushes, and its `feature finish` has two halves, one before
and one after the answer: [Push requests](push-requests.md#the-finish-in-two-halves).

## Pruning merged branches

`qargi branch prune [--remote]` prints the merged `agent/*` and `feature/*` branches of the project (with `--remote`, the same
branches on origin, asked live) and the worktrees qargi made for them, with a token; apply it with `--plan TOKEN`. The token is enough: no
words are asked for, words given with `--approved` are written to the audit log, and a member run is refused. The audit line names each
deleted branch with its tip, so `git branch NAME TIP` brings one back, and `git push origin TIP:refs/heads/NAME` one on origin. A branch is merged when it was merged with `--no-ff` into develop, into a detached branch or its remote-tracking
branch `origin/BRANCH` (after a fetch; `--remote` fetches), or, for an agent branch, into an open
feature; a branch that only sits at the tip of develop or of a feature was never merged and is kept. It never deletes master,
develop, the branches of `repo.long_lived` or `repo.detached`, the parking branch, an unmerged branch, or a branch checked out in a
worktree qargi did not make (the main checkout, the runtime's own worktrees) or in a dirty one; each kept branch is listed with
the reason. A remote branch is deleted as a lease on the tip the plan showed.

A worktree that goes with its branch can hold files git does not keep: ignored ones, or tracked ones that `assume-unchanged` or `skip-worktree` hides. The plan
names their number and size, and the token covers them. They are archived in `<state>/runs-archive` first (`worktree-BRANCH-DIGEST.tar.gz`, private, read back,
at most 512 MiB; the output and the audit line name it), and the worktree goes only when they are still as they were. When they cannot be archived (too large, a directory that cannot be read, a repository in it whose
objects lie elsewhere), the plan lists the branch as kept, with the reason; when they changed since,
the branch and its worktree are kept with the reason, and no words change that: move the files away, or remove the worktree yourself. The files are looked at a last time directly before the removal: an ignored
file that a program still running there writes after that look, while git deletes the worktree, is lost.

Both are kept as well when git would not remove the worktree, or would take more with it: it is locked, a submodule is checked out in it, nothing can be deleted in one of its directories, its `.git` file
is gone (a removal that was cut off late), or another worktree of the repository lies in it. The reason names the command that clears it. The worktree keeps its branch checked out until it is gone, so a removal that fails or is cut off leaves the two together:
a finish cut off there is completed by the same verb, which keeps both when files of the worktree are gone (`git restore .` in it brings tracked ones back, `qargi branch prune` then removes both).
Without its `.git` file git can say nothing of the files, so nothing is removed or archived until `git worktree repair` has written it again, which deletes nothing.

`qargi feature finish` does the same with the worktree of the feature, and of each member of a join, which it removes with the branch: the plan has a `worktree of feature/NAME:` line,
the token covers the files, and they are archived before the worktree goes. When they cannot be archived or changed since the plan, or the worktree cannot go for one of the reasons above, the finish goes through (the merge, and the push of
develop) and that worktree and its branch stay. It says why and names `qargi branch prune`, which archives and removes both once that is cleared. A member that stays keeps its lease.

`qargi branch prune --agents [--dry-run]` is the exception to the plan: it deletes the merged `agent/*` branches of the repository at
once, with no plan token and no approval, because the tip of each stays reachable from the merge that took it in. It prints what it
deletes (each branch, the commit and the branch it was merged into, the worktree qargi made that goes with it, the commits made with
git that the journal takes in, and the branches kept with the reason); for each branch it first journals the commits made with git on
it, so a run prepared before them still verifies, deletes it only while it is at the tip it printed, journals the deletion and writes
one audit line. It is the lead's (a member run, and a call nested in an approved apply, are refused, exit 2). It is local only:
`--agents` with `--remote`, `--plan` or `--approved` is a usage error (exit 2), and the `feature/*` branches and the branches on origin
stay behind the plan and the token above. With `--dry-run` it prints the same lines and deletes nothing.

## Following an upstream repository

A project that is a fork keeps its own changes, the overlay, on top of an upstream repository. The answers name the remote
(`upstream.remote`), the branch it follows (`upstream.branch`) and the local branch that carries the upstream line and nothing
else (`upstream.into`, default `upstream`; put it in `repo.long_lived`); `upstream.overlay_check`, optional, is a command array
that checks the overlay still applies or builds. `qargi upstream status` fetches that one branch of that remote and says how
far the branch is behind and ahead; `qargi upstream review [--limit N]` lists the upstream commits not yet in it with the files
each touches and marks the ones that touch a file develop changed since it parted from the upstream line; `qargi upstream sync`
fast-forwards the branch to the fetched tip from a plan and its token alone (no words are asked for), refuses a branch with commits of its own, pushes nothing and
never merges into develop: the upstream line meets develop only through a feature (`qargi feature start upstream-X`, then
`qargi feature merge upstream-X upstream`), where the overlay is fixed and the feature lands as any other. With
`upstream.overlay_check` set, sync then runs it on a trial merge of the branch into develop in a temporary worktree.

## The backlog

A project can keep its backlog in a markdown file that the answer `backlog.file` names (`qargi project set PROJECT backlog.file PATH`: an
absolute path, `~/...`, or a path relative to the repository). The file may live outside the repository, in a memory store for
instance. An item is a top-level list line written `- [ID] text` (or `* [ID] text`), where ID is a lowercase slug of letters, digits
and hyphens, two characters or more (a task-list box such as `- [x] text` is no id), with the indented lines after it. Any other
top-level list line is an item without an id; headings, paragraphs and fenced code blocks are not items.

Two optional answers shape the file's use. `backlog.section` is the text of a heading of the file (with or without its `#`s; `Now`
or `## Now`): only the list under that heading holds items, up to the next heading of the same or a higher level (a deeper heading
belongs to the section), and a heading the file lacks is an error. `backlog.archive` says where the archives go: a directory
(created when absent; an absolute path, `~/...` or a path relative to the repository) that receives `NAME-archive-YYYY-MM.md`, or a
path ending in `.md` for one archive file whatever the month. Without it the archive is beside the backlog file.

`qargi backlog list [--json]` shows the open items with their ids, an item without an id as unnumbered (`-`) and a duplicated id
flagged. `qargi backlog done ID --evidence "<text>"` prints a plan with a token: the item as written and the archive file it goes
to. With `--plan TOKEN` (the token is enough, no words are asked for) it appends the item, the date and the evidence to `NAME-archive-YYYY-MM.md` in the
directory of the backlog file (`NAME` is the file's name without `.md`; the archive is created when absent), then removes the item
from the backlog, and writes an audit log line. Nothing is deleted without the plan, and an id that is missing or used by more than
one item is refused. `done` takes several ids (`qargi backlog done ID1 ID2 --evidence "<text>"`): one plan lists every item, one
token covers the batch, the same evidence is archived with each id, and an id that is missing, used by more than one item or named
twice refuses the whole batch before any plan is printed.

`qargi backlog add ID "text" [--detail "more words"]` appends the item `- [ID] text` (the detail as indented lines under it) at the
end of the list, of the `backlog.section` list when that is set, and writes an audit log line. It refuses an id that is not a
slug and an id that is already an item anywhere in the file, and then does not touch the file. It adds one line and removes
nothing, so it takes no token. `add` and `done` are the lead's: a member's guard refuses them, and `list` only reads.

`feature finish` and `release finish` add a line to their plans, `backlog items named in these commits: ID, ...`, for the open items
whose id appears (as a whole slug) in the messages of the commits being merged. It is information: it is not part of the token and
nothing is done with it. With `backlog.file` unset, or its file missing, nothing is printed. With `backlog.section` set, only the items under
that heading are looked for (a heading the file lacks names nothing).

`qargi backlog graph check|show|why --graph FILE [--project P] [--json]` reads a
manually edited native graph against the configured open backlog. `why` also
requires `--node REF`. The [public v1 contract](../reference/backlog-graph.md)
defines the closed schema, source digests, reported evidence and conservative
planning projections. Graph identity uses the whole backlog; `backlog.section`
only marks display metadata. Contains edges are structural, features and archives
remain unobserved, and reported state grants no acceptance or execution authority.
The graph branch creates no state or audit records and changes no data. The
public command and direct `backlog.sh graph` calls remain lead-only under the
current guard, which allows members `backlog list` and direct use of the pure
Python reader `lib/backlog_graph.py`. That reader has no write capability. The
graph may observe an absolute configured backlog after its checkout has gone,
while `backlog list`, `add` and `done` require a repository marker at `repo.path`.
Missing, null, empty-string or false section values are unset. The reference
also specifies the bounded differences from shell path expansion.

`qargi flow plan check FILE [--json]` checks a run plan before its tasks are
dispatched: a JSON file with the feature the work merges into and one node for
each task (its role, the paths it may change, its DONE command and the nodes it
comes after). It says whether the plan is valid, lists the nodes in waves (a
wave is the nodes whose `after` are all in earlier waves), and reports two nodes
that `after` does not order and whose scopes can touch the same path, so that
the lead orders them or narrows them before the first `local prepare`. A node
that does not list `CHANGELOG.md`, `man/qargi.1`, `docs/reference/refusals.md`,
`tests/suite.txt` or `tests/durations.txt` in its scope is not assumed to write
it. The check keeps no state and plans and starts nothing; the
[run plan reference](../reference/run-plan.md) has the format and the codes.

## The worktree root

qargi makes the worktrees it creates under one root, `worktrees.root` in the answers (default `<state>/worktrees/PROJECT`), one
per branch at `ROOT/<branch>`. `qargi feature start NAME --worktree` creates `ROOT/feature/NAME` and prints the path. While a
clean worktree of a feature is under the root, `feature merge` and `feature sync` bring it up to date, and `feature finish`
removes it after the merge and then deletes the branch (`release finish` does the same with the worktree of its branch, and keeps both when git cannot remove it); a dirty one stops each of them with its path. `feature list`
and `feature status` flag every other worktree of the project, with the `git worktree move` that fixes it. The main checkout, the
worktrees inside the main checkout (the agent runtime makes its own there, under `.claude/worktrees/` for Claude Code) and qargi's
temporary worktrees are not flagged.

## The parking branch

qargi moves develop and master without touching a working tree, so neither can be checked out in the project's main checkout
(`need_free` refuses and says so). The checkout rests on a parking branch instead: `repo.parking_branch` in the answers, `scratch` by
default. `git -C DIR switch -c scratch develop` makes it; `qargi feature park` refreshes it later: `checkout -B scratch develop` in the
main checkout, refused when tracked files are dirty, a checkout would collide with untracked or ignored files, or `scratch` has commits develop lacks (it lists them: re-implement them with an
agent task based on develop). After `feature finish`, `release finish` and `release finish --hotfix` moved develop, a tracked-clean main
checkout on the parking branch with no commits of its own is fast-forwarded to develop; otherwise one line says why not. The parking
branch is never pushed or merged. Noncolliding untracked and ignored files are preserved; a collision can leave the branch behind with the generic reason `the fast-forward failed`.
The parking branch takes no draft: a develop whose tree adds or changes a path under `.qargi-drafts/` against it is refused by
`feature park` (`draft-not-mergeable`, exit 1, before the branch moves) and is not followed after a finish (the line names the paths).
