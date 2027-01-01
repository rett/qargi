# The task check

A task has a check that says it is done: the command given to `qargi local prepare` with `--done`. The member runs it while it works, and what it reports
is a claim. The task check is qargi's own run of that command, on the commit that would be merged. No branch `agent/SLUG` is merged without it.

## What is run

- **The command** is the one `local prepare` wrote to the lead's registry. A line edited later in the run directory does not change it.
- **The files** are those of the commit at the tip of the task branch, in a new clone. Nothing uncommitted is there: no build output, no installed
  packages, no file that the member left beside its commits. A tree with submodules has empty directories in their place, and a file kept in Git LFS is
  the pointer that the commit holds, since no filter runs. When the files in the clone are not those of the commit there is no verdict: in a partial
  clone the message names the command that fetches what is missing, and when line endings are the cause, `git add --renormalize .` and a commit cure it.
- **The verdict** is the exit status of the command, 0 or not, as `bash -c` gives it. In `a; b` only `b` decides: join commands with `&&`, or start the
  line with `set -e;`. In `a | b` only `b` decides: start the line with `set -o pipefail;`. `qargi review check` and `local prepare` say so when a line has
  one of these forms. `a || true` always passes, and nothing says so: read the command. Files that the command writes do not fail it, and a
  process it leaves running is killed and named. There is no time limit.

A verdict belongs to the tree of the commit, the command and the sandbox profile. A second run of the same three prints the stored verdict and starts
nothing, so **a fail is final**: a commit with other content gets a new run, and a commit with another message only does not. A run
that was stopped, a sandbox that could not start or a log that could not be written gives no verdict, and nothing is stored.

The check finds its shell and tools with your `PATH`, or the one that the sandbox profile sets. A `PATH` with an empty or relative entry (such as `.`), or an
entry inside the repository, a worktree of it or a run, or one that leads through `/proc`, is refused before anything is written (`task-check-path`): a file `bash` of the task would be the shell.

A command that is the project's `test_command` or a declared gate, as the same text, waits its turn in the [suite queue](../reference/suite-queue.md). Any
other starts at once.

## Which command a branch has

| The branch `agent/SLUG` | Its check |
|---|---|
| comes from a run | the run's DONE, in the registry; `qargi review apply` ends with it, `qargi review done RUN` runs it alone |
| comes from a run prepared before the task check existed | you name it: `qargi review done RUN --done 'COMMAND'` |
| is cloud work, or was made by hand | you name it: `qargi review done --branch agent/SLUG --done 'COMMAND'` |

`qargi feature merge` refuses all three without a pass, and `feature finish` and `feature verify` refuse the work of a run that got in without one. The branch
of a run is the one it was applied to, whatever its name, and a branch with another name that holds the work of a run needs the pass on its own tip. Patches
that you applied by hand count too: `qargi local close RUN --applied-by-am` records where they ended, or you name it with `--at`.

A branch with another name (`lead/fix`) that holds no run is asked for no check, since it may be a small fix of your own: `feature merge` prints
`no task check`. You can give it one with `--branch` all the same.

After a failure the way on is a fix. When it comes as another run, on a branch that contains the first one, the first run still has its failure. Run its own
check where the fix is: `qargi review done RUN --at agent/NEW`, or `--at feature/NAME` once the fix is merged. It takes a branch or commit that contains the
work of the run, and the command stays the one of the run. The refusal of a merge names this command.

When the command itself is wrong, such as a file name that never existed, no rework can pass it. Replace it at the place where the fix is:
`qargi review done RUN --at BRANCH --done 'COMMAND' --why TEXT`. It works before the merge, and on `feature/NAME` after a merge by hand.

### A recorded failure

A failure belongs to the content, not to the run or the branch that it was found on. `feature merge`, `review merge`, `feature verify` and `feature finish`
look at every commit that comes in. So do `release verify` and `release finish`, for the commits of the release or hotfix branch since
`release start` made it, also when it was merged into develop by hand meanwhile; what develop had before is not looked at again. For a branch that `release start` did
not make, they look at the commits that develop (for a hotfix, master) does not have, and the plan says so; a release cut does not cover that. When a check failed on the files of one, and the same check
passed neither on it nor on a later commit that comes in too, they refuse (`task-check-failed`), also when

- another run brought the same content with another check,
- the branch was renamed, or its commits were reworded,
- the work was merged by hand with git.

Fix it where it is now and run the check that failed there; the refusal names the command. It takes a feature too:
`qargi review done --branch feature/NAME --done 'COMMAND'`.

A new run of the same task (the same slug) may have changed content and another check. When the check of the run before it failed and never passed, that
refuses nothing, but `feature merge` prints a note with both commands, and so does the plan of the finish.

### A replaced check

You may replace the check of a run, with a reason: `qargi review done RUN --done 'COMMAND' --why TEXT`. The registry and the record keep the old command, the
new one and the reason, and `feature merge` and the plans of `feature finish` and `release finish` say `check replaced by the lead: OLD -> NEW (REASON)`. After a check failed, no
other command stands in for it on the same content (`task-check-kept`): commit a fix, which is new content, and check that. Every exit status but 0 is
such a failure, also one that the sandbox caused: when the check needs a tool or a cache, show it with a profile, as below. The same goes for 127 and 126,
with which the shell says that a program was not found or could not be run: the message says so, and it counts as a failure, since a program of the task can
end the same way. A typing error in a check therefore costs a commit with other content, and the owner's words at the finish, also for cloud work:
[try the command first](#try-a-command-first). A reason is recorded with the verdict or not at all: `--why` is refused for a command that passed on the same content without one.
These are the lead's acts; a member is refused.

A replaced check counts as a weaker one, also when the new command passed and the content had changed. So `feature finish` of a feature that holds such a
task is never automatic: it takes the owner's words (the condition [`tasks`](git-flow.md#without-your-words)), and the plan shows the old command, the new
one and the reason. It takes none for it once the run has its first command again (`--done` with that command, `--why`) and passed it. For a branch without
a run, another command after a failed one needs `--why` too, and counts the same until the first command passes on a later commit that comes in too. The approval of a [release cut](git-flow.md) does not cover it either:
`release finish` then refuses the cut's token (`cut-not-covering`) and takes its own plan and the owner's words.
`qargi review merge` on a plain project always takes the owner's words.

In a project without features (the [plain](plain.md#work-on-a-document) methodology) `qargi review merge` asks for the pass. A merge by hand is caught
afterwards: `qargi local clean` refuses a run without a verdict, and `qargi report` lists the runs whose work is in the long-lived branch without a pass.

Some merges do not ask for the task check, since the work in them comes from elsewhere or passes another check: `qargi gate merge` asks for the signed record
of its own gate, and a commit made by hand on a feature, release or hotfix branch rests on the whole-suite run.

## The sandbox

The check runs in the [sandbox of the gate](gate.md#steps-and-the-sandbox), always. In it are the programs of the system, the clone, an empty home
directory and an empty `TMPDIR`; there is no network, and no file outside the clone, that home directory and `TMPDIR` can be changed. Hidden are your home directory, the temporary and runtime directories (`/tmp`, `/run` and
their like), qargi's own state and configuration, and the work trees of the repository. A file that lies elsewhere (`/srv`, a second disk) and that your user
can read can be read by the check too. A check that needs more has to be made to run there:

| The check needs | What to do |
|---|---|
| the network | make it run offline: fill the cache beforehand and show it, as below, or leave the part that downloads out of the check |
| tools or a module cache in the home directory | show them read-only with a sandbox profile, as below |
| files that a build makes | let the check build them: the clone has the committed files only |
| a terminal | nothing: the check can make pseudo-terminals of its own |

### Try a command first

A command that passes in your shell can fail in the sandbox, and that verdict is final for the content. Try it on a scratch branch whose one commit has
other content than the task, in the repository of the project:

```sh
git worktree add -b lead/try ../try feature/NAME
cd ../try
git merge --squash agent/SLUG        # only when the task has work already
date > try.txt
git add try.txt
git commit -m "Try the check"
cd -
qargi review done --branch lead/try --done 'COMMAND'
git worktree remove --force ../try
git branch -D lead/try
```

The verdict belongs to that content and says nothing about the task's. The task's work is squashed so that the try holds none of the commits of the run:
where a check failed on one of them, another command would need `--why` and be recorded as a replaced check. For another try after a failure take another
branch name (`lead/try2`): on the same one a new command needs `--why`.

### A profile for the project

A [sandbox profile](gate.md#sandbox-profiles) is a file `NAME.json` in `check-record/profiles` of qargi's configuration (`~/.qargi/config`). This one shows
a Go toolchain and the module cache, both read-only. The home directory in the sandbox is empty, so Go is told with `env.set` where the cache is:

```sh
mkdir -p ~/.qargi/config/check-record/profiles
python3 - > ~/.qargi/config/check-record/profiles/go.json <<'PY'
import json, os
home = os.path.expanduser("~")
profile = {
    "schema": "check-record-sandbox/1", "id": "go", "network": "loopback", "unshare": ["ipc", "net", "pid"], "terminal": "private",
    "binds": [{"mode": "ro", "path": home + "/go/pkg/mod"}, {"mode": "ro", "path": home + "/sdk/go"}],
    "env": {"pass": [], "set": [{"name": "GOMODCACHE", "value": home + "/go/pkg/mod"}, {"name": "GOPROXY", "value": "off"},
                                {"name": "PATH", "value": home + "/sdk/go/bin:/usr/bin:/bin"}]},
}
print(json.dumps(profile, sort_keys=True, separators=(",", ":")), end="")
PY
qargi project set PROJECT task_check.sandbox go
```

The owner approves the content of the file, not only its name: the answers keep its sha256, and after a change of the file no check runs until
`project set` was asked again. The file must lie in that directory, whatever `CHECK_RECORD_PROFILES` says to the gate, and may not have the name of a
built-in profile.

The profile decides what a check can see, so the answer is one of the project's checks: `project set` prints a plan and asks for the owner's words, as for
`test_command`. The plan shows what the profile gives a check: each folder with its mode, the variables with their values, and the terminal. So put no secret
into `env.set`. For a folder that is a link it shows where the link leads now as well: the approval does not cover that, and a link changed later gives the check
another folder without a new question. A built-in profile that shows no more than the stored one (`default` for `terminal`, or either in place of a profile of yours, unless
that one is stricter) needs neither a plan nor the words. A member cannot set it.

`binds` are sorted by path, `env.set` by name, and the file is one line without spaces, as the command writes it. Every path must exist. Without the answer
`task_check.sandbox` the built-in profile `terminal` is used; `none` is refused.

Another profile, or another content of its file, makes every earlier pass void: run `qargi review done RUN` again, in the new profile. A change to a built-in
profile (`terminal`, `default`) gives no second run after a fail, since it may take no words: a fail in any profile, one of your own included, is the verdict
there too, also where the check passed before. That holds as well when a later qargi changes the content of a built-in
profile. Commit other content. For a check that needs a terminal and failed in `default` you can also use a profile of
your own. After a change to a profile of your own, which the owner approves, a check that failed can run again. Until it passes there the fail keeps other
commands out and stops the merge, unless you replace the check on other content with a reason. The refusal of a merge says when there is a verdict for another
profile only.

The approval covers the file: which directories are shown, not what is in them. A directory that a member can write, such as a module cache, can then
decide a check. Show directories that members only read.

## The record

`STATE/task-checks/TREE/COMMAND.PROFILE.json`, named by two sha256, holds the result, the exit status, the commit, the branch, the run, the
command, the profile, the times and the sha256 of the log beside it (`.log`). It is written once and never changed, and with a project the run is also an
entry of kind `check` in the [history](../reference/history.md). When the series changed a file that the command names, the record and the output say
`the check's own files changed in this series: PATH`: a task may add tests, and somebody should read what they test.

The record is unsigned. It is the lead's own note, kept from members by their guard and sandbox, and proves nothing to anybody else. For a record that others
can verify use [the exact-tree gate](gate.md).

## Limits

- What was never checked and came in with plain git cannot be told from your own commits: cloud work or work made by hand that you merged, cherry-picked or
  rebased yourself, or merged from a branch with a name outside `agent/`. For the commits of a run it holds as soon as they are rewritten. Only a failure
  recorded for the same files is found.
- After a failed check, a branch without a run whose commits were amended and which was renamed too is not known to be the same one.
- `gate merge` does not look for recorded failures. Nor does a release finish that the owner signs once it is prepared: it looked before that.
- The merge of a task into a [detached branch](git-flow.md#detached-branches) takes its plan token and no words of the owner, also when the plan shows a
  replaced check. When the detached branch is changed by a pull request on the server, qargi makes no merge, so no task check is asked for: run
  `qargi review done` yourself before you open it.
- The check says that the command passes on this commit, on this machine. A branch that moved on meanwhile is covered by the whole-suite run before
  `feature finish`, not by this check.
- A machine without a working sandbox gives no verdict, and there no task is merged, and no release or hotfix is finished that holds a task without a
  pass. The row `task-check` of `qargi doctor PROJECT` says what is missing, and
  [Install and upgrade](../install-and-upgrade/README.md#when-the-sandbox-cannot-be-set-up) what to do.
- The logs are kept until you remove them.
