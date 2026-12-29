# The task check

A task has a check that says it is done: the command given to `qargi local prepare` with `--done`. The member runs it while it works, and what it reports
is a claim. The task check is qargi's own run of that command, on the commit that would be merged. No branch `agent/SLUG` is merged without it.

## What is run

- **The command** is the one `local prepare` wrote to the lead's registry. A line edited later in the run directory does not change it.
- **The files** are those of the commit at the tip of the task branch, in a new clone. Nothing uncommitted is there: no build output, no installed
  packages, no file that the member left beside its commits. A tree with submodules has empty directories in their place.
- **The verdict** is the exit status of the command, 0 or not, as `bash -c` gives it. In `a; b` only `b` decides: join commands with `&&`, or start the
  line with `set -e;`. `qargi review check` and `local prepare` say so when a line has that form. Files that the command writes do not fail it, and a
  process it leaves running is killed and named. There is no time limit.

A verdict belongs to the tree of the commit, the command and the sandbox profile. A second run of the same three prints the stored verdict and starts
nothing, so **a fail is final**: a commit with other content gets a new run, and a commit with another message only does not. A run
that was stopped, or a sandbox that could not start, gives no verdict, and nothing is stored.

## Which command a branch has

| The branch `agent/SLUG` | Its check |
|---|---|
| comes from a run | the run's DONE, in the registry; `qargi review apply` ends with it, `qargi review done RUN` runs it alone |
| comes from a run prepared before the task check existed | you name it: `qargi review done RUN --done 'COMMAND'` |
| is cloud work, or was made by hand | you name it: `qargi review done --branch agent/SLUG --done 'COMMAND'` |

`qargi feature merge` refuses all three without a pass, and `feature finish` and `feature verify` refuse the work of a run that got in without one.

You may replace the check of a run, with a reason: `qargi review done RUN --done 'COMMAND' --why TEXT`. The registry and the record keep the old command, the
new one and the reason, and the plans of `feature merge` and `feature finish` say `check replaced by the lead: OLD -> NEW (REASON)`. After a check failed, no
other command stands in for it on the same content (`task-check-kept`): commit a fix, which is new content, and check that. Every exit status but 0 is
such a failure, also one that the sandbox caused: when the check needs a tool or a cache, show it with a profile, as below. These are the lead's acts; a
member is refused.

In a project without features (the [plain](plain.md#work-on-a-document) methodology) `qargi review merge` asks for the pass. A merge by hand is caught
afterwards: `qargi local clean` refuses a run without a verdict, and `qargi report` lists the runs whose work is in the long-lived branch without a pass.

## The sandbox

The check runs in the [sandbox of the gate](gate.md#steps-and-the-sandbox), always. In it are the programs of the system, the clone, an empty home
directory and an empty `TMPDIR`; there is no network, and nothing of your files can be read or changed. A check that needs more has to be made to run there:

| The check needs | What to do |
|---|---|
| the network | make it run offline: fill the cache beforehand and show it, as below, or leave the part that downloads out of the check |
| tools or a module cache in the home directory | show them read-only with a sandbox profile, as below |
| files that a build makes | let the check build them: the clone has the committed files only |
| a terminal | nothing: the check can make pseudo-terminals of its own |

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

`binds` are sorted by path, `env.set` by name, and the file is one line without spaces, as the command writes it. Every path must exist. Without the answer
`task_check.sandbox` the built-in profile `terminal` is used; `none` is refused.

Another profile, or another content of its file, makes every earlier verdict void, a pass as well as a fail: run `qargi review done RUN` again, in the new
profile. The refusal of a merge says when there is a verdict for another profile only.

## The record

`STATE/task-checks/TREE/COMMAND.PROFILE.json`, named by two sha256, holds the result, the exit status, the commit, the branch, the run, the
command, the profile, the times and the sha256 of the log beside it (`.log`). It is written once and never changed, and with a project the run is also an
entry of kind `check` in the [history](../reference/history.md). When the series changed a file that the command names, the record and the output say
`the check's own files changed in this series: PATH`: a task may add tests, and somebody should read what they test.

The record is unsigned. It is the lead's own note, kept from members by their guard and sandbox, and proves nothing to anybody else. For a record that others
can verify use [the exact-tree gate](gate.md).

## Limits

- The check says that the command passes on this commit, on this machine. A branch that moved on meanwhile is covered by the whole-suite run before
  `feature finish`, not by this check.
- A machine without a working sandbox (`qargi doctor` says what is missing) gives no verdict.
- The logs are kept until you remove them.
