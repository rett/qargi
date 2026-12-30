# Queue of the whole-suite runs

Running two whole suites at once can cause timeouts. For the same user on the same host, participating runs share one **slot** across projects when they use the same effective state directory and its `suite-queue/lock` file. The queue serves runs first in, first out. Runs outside this queue may overlap, including suites started directly or under a different lock.

- `qargi feature verify` and `qargi release verify` take the slot just before the suite starts. After the suite ends, they read the available outputs (log, gate list and launcher reports), then release the slot before finishing the command. A project without declared gates need not produce a gate list. On both commands, `--queue-wait SECONDS` bounds the wait for the slot (`suite-queue-busy` at the limit).
- `qargi suite run -- COMMAND` puts a command in the same queue, waits without a time limit and holds the slot only while the command runs. With `--at REV` it is a [check of a commit](#a-check-of-a-commit): the command runs on the tree of REV as `feature verify` runs its suite.
- `qargi review done`, and `qargi review apply` in its last step, take the slot for a [task check](../flow/task-check.md) whose command is, as the same text, the `test_command` or a declared gate of the project. Any other task check starts at once, and a verdict that is stored is printed without a wait.
- `qargi suite serve` takes the slot for a run that [another host asks for](suite-serve.md), as `feature verify` does; it is listed with the verb `suite serve` and the name of the feature.

`qargi suite quiet` sets the [quiet start](#quiet-start) of this host: a bound of the load and the free space that a verify waits for, once it has the slot, before its suite starts.

`qargi suite status [--json]` shows who holds the slot, who waits, and when each is expected to end or start (see [Expected ends and starts](#expected-ends-and-starts)). Checks a member runs in its clone stay outside the queue (see [Lead side only](#lead-side-only)).

## Where it is

| What | Where | Mode |
| --- | --- | --- |
| the queue directory | `$QARGI_STATE/suite-queue/` | 700 |
| the lock the slot is a `flock` on | `suite-queue/lock` | 600 |
| the record of the holder | `suite-queue/holder.json` | 600 |
| one file for each run that waits | `suite-queue/wait.PID.START` | 600 |

A nonempty `QARGI_STATE` names the state directory. Otherwise, a nonempty `QARGI_HOME` gives `$QARGI_HOME/state`. The usual default is `~/.qargi/state`. The [development checkout rule](../install-and-upgrade/README.md#running-a-branch-checkout) selects `<checkout>/.qargi/state` when `QARGI_STATE`, `QARGI_HOME` and `QARGI_CONF` are all unset or empty and `~/.qargi/config/install.json` records a tool root whose real path differs from the checkout's. The queue records are advisory. **The kernel `flock` controls the slot** even if a record is missing or wrong.

## How the slot is taken

- **A kernel lock.** The shell of the run opens `lock` and keeps the descriptor only while the suite runs and the verb reads what it left; `lib/suite_queue.py` takes the `flock` on that descriptor and exits, and the lock stays with the shell's open file description. A lock held by the kernel cannot be left behind: it is freed when the last process that has the descriptor ends, however it ends.
- **Who has the descriptor.** The shell of the verb and the subshell that waits for the suite. What the suite starts never has it (it is closed for the suite, and a program that is started with `exec` keeps no copy), so a daemon that a test leaves behind cannot keep the slot. A verb that is killed while its suite runs therefore leaves the slot taken until that suite has ended, and not a moment longer: the suite is still on the machine. Nothing is ever held for the whole verb (the lease, the busy mark and the worktree are, the slot is not), and the lease renewer of a feature verify, which is started first, never has the descriptor.
- **First in, first out.** A run that wants the slot writes a waiter file (its pid, the start token of that process, the project, the verb, the name, the commit and the time it came, in nanoseconds) and only the first of the live waiters tries the lock; the others look again. So the order is the order of arrival and not whoever polls first. A waiter file of a process that is gone (or of a pid that was given to another process: the start token, field 22 of `/proc/PID/stat`, differs) is ignored and removed by the next waiter. This is the shape of the lane of a sign-in (`qargi local list --lanes`), which `lib/suite_queue.py` reuses for the start token, the atomic write and the reading of `/proc/locks`; the lane has no order, this queue has.
- **The record of the holder** is written, atomically (a new file renamed over the name), once the lock is held, and removed before it is let go: `pid` (the shell of the verb) and its start token, `project`, `verb`, `name`, `head` and `started`, and the expected length when it is known ([below](#expected-ends-and-starts)). A record whose process is gone names nobody: `status` reads the lock from `/proc/locks`, so the record of a killed holder is not shown. Where `/proc/locks` cannot say (the device it names cannot be compared with `stat`'s, as on btrfs, or it cannot be read), the lock file is probed with a shared `flock` that does not wait, on a descriptor of its own, which is let go and closed at once; a refusal of it means held. An entry of the lock file always means held. No entry means free in the initial pid namespace of the host only: in a container, or any other pid namespace, the kernel leaves out a lock whose taking process has ended or is outside, so the lock file is probed there too. Everywhere else no lock is taken. The probe is never kept, does not follow a link and does not block on a FIFO put in the place of the lock file (anything but a regular file is refused). A run that takes the slot uses a descriptor of its own and, when the probe was there at that moment, tries again three times, 20 milliseconds apart, also at the end of its `--queue-wait` (also `0`), before it is refused as `suite-queue-busy`; the refusal is therefore never the probe's. `qargi local run --wait N` (also `0`) makes the same tries before it refuses as `lane-busy`. The state is `unknown` only when the lock file cannot be opened. Every field read from these files is cut to plain characters before it is printed.

## What a waiting run prints

One line on standard error, again only when the holder or the place changes (no spinner):

```
qargi: suite queue: position 2, holder is app feature verify dots (running 4m), starts about 14:32
```

The last part is the expected start of the run that waits ([below](#expected-ends-and-starts)), in local time; it is left out when it is not known, and a line is not printed again because the estimate changed.

`position 1` is the run that is served next. **A hand-over is not a line.** When a holder lets go, its record is removed a moment before its shell closes the descriptor, and a new holder has the lock a moment before it writes its record, so for a few milliseconds the lock is held and no record names anybody. A waiting run does not print that: with no record at all (not even one of a holder that was killed) it says nothing until it has seen the same answer for one second (`GRACE` in `lib/suite_queue.py`, read from the clock of the wait; polls are 0.2 s apart), and a record that appears before then ends the doubt, the line that names the new holder being the one that is printed. The order of the release stays (record first, descriptor second): closing first would let a successor write its record between the check of the pid and start token and the removal, which would then remove the successor's record for as long as it runs. A holder that is still not recorded after the second is printed as `holder is not recorded`. A run whose bound runs out inside that second is refused without the line; the refusal names the holder or says `unknown`. When the verb of the holder has been killed but its suite still runs, the line says so (`whose verb is gone (its suite still holds the slot)`). The verify verbs keep the lease of the feature and their busy mark while they wait (so with `verify.environment` on, a second verify of the same name is refused while the first waits, as while it runs), and they let the slot go only after they have read the log, the gate list and the reports of the launcher of the run, which are named by the feature or the version: the next run of that name rewrites them as soon as it has the slot. A busy mark, a `tests/run.sh` below the shell of a run in the queue, is no longer warned about as an unexplained busy run: the queue names it.

**A run started from inside the suite that holds the slot is refused, not waited for.** A test command that itself runs `qargi suite run -- ...` or `qargi feature verify` would wait for the slot of its own parent for ever. When the holder is a parent of the run that waits (the parents of the shell of the run, read from `/proc`), the run stops at once with a plain error (exit 1, nothing run or recorded, nothing left in the queue) that names the holder. It is not a refusal of the catalogue and has no bound option; the check sees a holder whose verb is alive, not a suite that a killed verb left running.

The wait is **not** part of the seconds of the suite. `feature verify` and `release verify` start the clock of their record when the slot is taken, and the entry they add to the [history](history.md) has the whole seconds waited, rounded up, as `queue_wait_s` (0 for a run that did not wait).

## Expected ends and starts

So that work can be planned around a run, the queue says how long a run is expected to take. **The figure is advice.** No order, bound, lock or dropped record depends on it or on a clock: a holder past its expected end keeps the slot, and a short run does not pass a long one.

**The length of a run** is worked out once, by the verb that enters the queue, before it is in line, and is kept in its own record (`expected_s`, whole seconds, and `expected_approx`):

- `feature verify` and `release verify` read the [history](history.md) of the project, as `qargi history` does. The length is the median of the seconds of the last three passes with the same command and the same `verify.environment` id.
- With fewer than three such passes, it is the median of the last three passes of the project under any command (or of as many as there are; of two, the lower), and it is **approximate**.
- Only runs of this host count: an entry that names another `host` is left out.
- With no pass at all, or a history that cannot be read, it is **unknown**. The run goes on all the same.
- `suite run --expect MINUTES` states the length of a command run by hand. Without `--expect` it is unknown.

A record without the fields reads as unknown: that is also what a record of an older version of qargi says, and an older version ignores the fields.

**The times** are added up by the reader. The holder ends at its start plus its length. The first waiter starts when the holder ends, and each next one when the one before it has started and taken its length; with the slot free, the first starts now. In text they are local times (`HH:MM`, with the date when they are a day or more away):

- `~` marks an approximate length and every time that builds on it.
- `?` is a time that is not known. After a run of unknown length every later start is `?`; so are all of them when the holder is not recorded.
- A holder past its expected end says by how many minutes (rounded up): `ends about 14:05, 7 min past`. The waiters then count from now, marked `~`.

They are shown here:

- `qargi suite status`, in the column `EXPECTED`.
- The line of a waiting run (above).
- `feature verify` and `release verify`, which print the expected length when they have the slot: `expected length: 12 min (the median of the last three passes of this command)`, or the same with `~`, or `unknown`. Lengths are whole minutes, rounded up.
- `qargi local run`, which prints one note on standard error when the slot is held as it starts: `a whole-suite run holds this host until about 14:05: checks of this member run beside it`. It never waits or refuses because of it.

## `--queue-wait SECONDS`

`qargi feature verify NAME` and `qargi release verify VERSION` take `--queue-wait SECONDS`, a whole number. Without it the wait has no bound. At the bound the run is **refused** as the catalogue code `suite-queue-busy` ([refusals](refusals.md#suite-queue-busy); exit 1), which names the holder and the seconds waited. The refusal comes before anything is run, claimed or written: no history entry, no record of the branch, no log, no attempt counted, no waiver of `verify.environment` spent, and no file of the run left in the queue. `--queue-wait 0` refuses at once when the slot is not free, and also when it is free and another run is ahead of this one.

## Quiet start

A whole run on a host that other work keeps busy, or whose scratch filesystem is nearly full, can fail for the host and not for the change. The quiet start holds such a run back before its suite starts. It is a setting of this host and this user, unset by default:

```
qargi suite quiet                                         print it
qargi suite quiet --load 0.5 --wait 300 [--free-mib 4096] set it
qargi suite quiet --off                                   remove it
```

- `--load L` is the bound of the 1-minute load divided by the CPUs of the host (a number above 0 and at most 64, with at most two decimals). `--wait SECONDS` (0 to 86400) is how long a run waits for the load to fall to it. On a host that runs whole suites back to back, give it at least 120: the 1-minute load is an average that the kernel decays over about a minute, so it stays high for that long after the previous run or check ended, and a shorter wait refuses the next run for the load the queue's own last run left. `--free-mib N` is the least free space, in MiB, of the scratch filesystem of the run: the directory `TMPDIR` names when it is a directory, else `/tmp`.
- It is kept in `suite-queue/quiet.json` (mode 600), beside the queue, and never in a repository or in the answers of a project. A lead-state bundle does not carry it, as it does not carry the queue: each host sets its own.

**What a run does with it.** `feature verify`, `release verify` and `suite serve` read it once they have the slot, before the suite starts:

1. With a free space set and less free than it names, the run is refused at once.
2. With the load above the bound, it prints one line on standard error and reads the load again every second:

   ```
   qargi: suite host: the 1-minute load is 0.82 per CPU, above the 0.5 of qargi suite quiet: this run waits for it to fall, until 14:37:05 at the latest
     loading this host (advice): feature verify login of app (pid 4242), the member run fix-parser
   ```

   The end of the wait has its date before the time (`2026-12-24 00:12:05`) when it falls on another day. The second line is advice on what loads the host, and
   decides nothing: the other whole-suite runs of the verify verbs and the member runs (`qargi local run`) that this user's qargi knows to be running, from the
   marks of the runs in progress (`busy/` of the state; a `feature verify --on` that waits for another host is not one) and the registry of local runs whose
   runner is alive; when there is none, `no other whole-suite or member run of qargi; the commands that use the most CPU now: NAME, NAME, NAME`, the three
   commands that used the most CPU over half a second, by their names only, never their arguments. When neither is known the line is left out. Under the
   stand-in of the load of the tests (`QARGI_TEST_LOAD`) the commands are the words of the file `QARGI_TEST_TOP`, and without it none.

   It goes on as soon as the load is at or below the bound. When the wait runs out it is refused (with `--wait 0`, at once and without the lines). An interrupt
   during the wait (`SIGINT` or `SIGTERM`, the exit status 130 or 143 of the check) ends the verb with that status, as an interrupt of a run ends it elsewhere:
   the slot is given back and nothing is run, recorded or spent.

The refusal is [`suite-host-busy`](refusals.md#suite-host-busy) (exit 1), with a `more:` line that says what was found and the bound. It is made as `suite-queue-busy` is: the slot is given back first, and nothing is run, recorded or counted as an attempt, with no history entry, no record of the branch, no log and no waiver of `verify.environment` spent. A file that `qargi suite quiet` did not write (a link, other JSON, a value out of range) stops the run with an error and nothing run, so a host that set a bound is never run as one without it.

**Unset**, the verbs find no file and go on: their output, the record of the branch and the history are those of a run without the feature. `qargi suite run`, a run by hand, is never held back. `feature verify --on HOST` asks another host: the setting of the host that runs the suite applies there, through its `suite serve`, and the refusal comes back as the reason of the run (`gone`, code `suite-host-busy`); the setting of the asking host does not apply to it.

**Who sets it.** The lead of this host, or the person who owns the host: `qargi suite` is the lead's under the member guard, which also refuses a member a write into `suite-queue/`. Setting or removing it takes no plan token and no owner's words, unlike a loosening of `verify.environment`, because it changes neither what a pass means nor what is accepted: a pass is still a pass of the exact commit and tree under the same command and environment id, `feature finish` and `release start` read the same records and accept the same ones, and nothing in a record or a history entry says whether the setting was on. All it decides is whether a run starts now or is refused before it has started; a refused run leaves nothing that anything later reads.

## `qargi suite run [--expect MINUTES] -- COMMAND [ARGS...]`

Takes a slot (waiting its turn, with no bound), runs COMMAND with its standard input, output and error as they are, lets the slot go and exits with the status of COMMAND (127 or 126 when it cannot be run). What follows `--` is the command's own, a `--json` or a `--help` of it included. The one option of `suite run` stands before the `--`: `--expect MINUTES`, a whole number from 1 to 1440, says how long COMMAND is expected to take ([above](#expected-ends-and-starts)); it stops nothing when the time is over. In a stored project (the one in effect: `QARGI_PROJECT`, else the one whose repository holds the current directory) it leaves **one line of kind `hand`** in the [history](history.md) of the project when COMMAND ends: what the queue showed, the command (each word quoted as the shell reads it), `pass` for an exit status of 0 or `fail` for any other, the exit status, the times, the wait in the queue and the load; `interrupted` when the run is stopped while COMMAND runs. A run that never had the slot leaves none, and outside a project nothing is written. The line is evidence, so that a rehearsal of the whole suite is seen in `qargi history stats`; it is **no verdict**: no record of a branch is written, no verb reads the line, and `feature finish`, `release start` and `release finish` refuse a head with only such lines as they refuse one with no run. A line that cannot be written is a warning, and the status is COMMAND's. The queue shows it as the verb `suite run`, named by the command and, when it is a word and not an option, its first argument (`bash run.sh`), never the rest of the line.

## A check of a commit

```
qargi suite run [--expect MINUTES] --at REV -- COMMAND [ARGS...]
```

COMMAND runs on the tree of the commit REV names (a branch, a tag or a commit of the repository of the project in effect: `QARGI_PROJECT`, else the one whose repository holds the current directory), **by the path of `feature verify`, with nothing added**:

- a detached temporary worktree of the commit, made and removed as a verify makes and removes its own, without git's replace objects (also for COMMAND, which gets `GIT_NO_REPLACE_OBJECTS=1`); the main checkout and what is uncommitted there play no part;
- the `verify.environment` launcher when the project declares it, with the same attempt before the run; COMMAND is one command, as the test command is run (`bash -c` of its words, each quoted as the shell reads it), never the declared gates;
- the skip report (`SUITE_SKIPS`) and the log, shown as it comes and kept as `suite-logs/PROJECT.check-COMMIT.log` and as the log of its history entry;
- the slot of the queue, taken after the worktree is made and held until the log is read. The queue lists it as `suite run`, named `COMMAND at REV`, with its commit.

It prints `running a check of REV at COMMIT (tree TREE) in a temporary worktree: COMMAND`, the output of COMMAND, and as its last line `check: pass at COMMIT (REV), exit status 0: evidence, no verdict (no record of a branch was written; feature verify and release verify make the runs that count)`, with `fail` and the failure report of a verify (the failing tests, the log) when COMMAND ends with another status. It exits with the status of COMMAND.

It leaves **one line of kind `check`** in the [history](history.md) and **no record of a branch**. A check is evidence and never a verdict: `feature finish`, `release start` and `release finish` refuse a head that only checks have run exactly as one with no run, and the record of a branch is the same, byte for byte, before and after. It is the way to run the gates and the DONE check of a task at take-in, and the failed checks of a run after a fix, under the conditions of the official run without running the whole suite.

Refused, with nothing run and no line written (exit 1, the refusal [`suite-check-refused`](refusals.md#suite-check-refused) with its cause and a `more:` line that says what is wrong): a REV that names no commit (`rev-unknown`), a check outside a stored project (`no-project`), and a part of `verify.environment` that the launcher's attempt refuses (`environment`, the codes of the parts in the `more:` line). **A check takes no waiver**: the waiver of a part is the owner's, for one run of a verify. A run that the launcher refuses (`launcher`) or that leaves no report (a failure, not a refusal) has no result and leaves no line, as for a verify, and so does a checkout whose tree cannot be established (the refusal [`verify-tree-unknown`](refusals.md#verify-tree-unknown), as for a verify). A check that is stopped while COMMAND runs leaves a line with the result `interrupted`.

It shares the functions of `feature verify` (`lib/gitflow.sh`) and no code of [`suite serve`](suite-serve.md), which builds a clone of its own for a run another host asks for.

## `qargi suite status [--json]`

```
suite queue: held
POSITION  PROJECT  VERB            NAME    HEAD      AGE  PID    EXPECTED
holder    app      feature verify  dots    9f3c1a07  4m   20311  ends about 14:32
1         app      release verify  0.3.10  4be2d6c0  2m   20418  starts about 14:32
2         -        suite run       make    -         1m   20502  starts about ~14:58
3         app      feature verify  lines   77ab01fe  9s   20533  ?
```

The holder first, then the waiters in the order they will be served. The status is a snapshot, so it says `holder not recorded` when that is what it sees; for a moment during a hand-over between two runs that is normal (see [What a waiting run prints](#what-a-waiting-run-prints)) and a second look names the new holder. It only reads: no lock is kept (the probe above is the one moment a lock is taken), nothing is removed, no process is signalled. With `--json` it prints one document of the draft kind `qargi-suite-queue` (`qargi help json qargi-suite-queue`): `state` (`free`, `held` or `unknown`), `holder` (null when nobody holds the slot, or when the lock is held and its record is missing or names a process that is gone) and `waiting` (each with its `position`, `pid`, `project`, `verb`, `name`, `head` and `waiting_seconds`). The [expected times](#expected-ends-and-starts) are fields too. Both have `expected_seconds` (the length, null when unknown) and `expected_approximate` (a boolean); the holder has `ends_at` (UTC) and `overdue_seconds` (0 before that time), a waiter `starts_at` (UTC) and `starts_approximate`. A time that is not known is null and its boolean false. The document is checked against its registry file before it is printed; exit 0 after a complete document, 1 for a queue that cannot be read, 2 for a wrong call, 70 for a document that fails its registry file (nothing is printed). [JSON output](json-output.md#draft-kinds) says what a draft is.

## Lead side only

`qargi suite` is the lead's under the current member guard, as `qargi backlog graph` and `qargi history` are: a member is refused the verb, `lib/suite.sh`, `lib/suite_queue.py`, `lib/suite_serve.sh` and `lib/suite_remote.py` of the tool in any use, and a write into the `suite-queue/` directory of the state (reading stays allowed). A coordinator (a session with a label) may run `suite status`; `suite run` and `suite serve` take a slot and are not in its list.

## What it does not do

- **Moving a run forward is not offered.** The order is the order of arrival; there is no priority, no jumping the line and no `--first`. A run that should not wait is stopped and run later.
- It is not a gate and decides nothing about a verdict: the record of the branch and the history say what ran, never the queue.
- It is one queue for each user and state directory on one host. It does not span hosts or users (another user's suite, and a `tests/run.sh` that is run by hand outside the queue, are still only warned about), and it does not queue the checks a member runs in its clone.
- It does not stop a suite that is running, and it does not time one out, also when it is past its expected end.
