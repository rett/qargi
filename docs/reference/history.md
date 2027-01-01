# History of suite runs and review reports

`qargi history` lists the **history** of a project: one line for each whole-suite run of `qargi feature verify` and `qargi release verify`, one for each run of `qargi suite run` (a check or a hand run), and one for each report that `qargi review check` read from a report-only run. The history is **evidence, not a gate**. No verb decides anything from it (`qargi feature review` reads it to see whether a head has its sign-off already): what a verify means is still the record of the branch (`verified()` and the per-branch record in the state's `releases/` directory, which `feature status` and `release status` read), and a missing, damaged or removed history changes no verdict and refuses nothing. What the history adds is something a record of the last run cannot be: a run you can cite by an id, with the commit and the tree it ran on, the command it ran, the gates, the failing tests and the log, and an earlier run that a later run did not overwrite.

## Where it is

| What | Where | Mode |
| --- | --- | --- |
| the history of a project | `$QARGI_STATE/history/PROJECT.jsonl` | file 600, directory 700 |
| the log of a suite run or a check | `$QARGI_STATE/suite-logs/runs/ID.log` | file 600, directory 700 |
| the last run of a name (as before) | `$QARGI_STATE/suite-logs/PROJECT.feature-NAME.log`, `PROJECT.release-VERSION.log` | 600 |

The state directory is `~/.qargi/state` unless `QARGI_STATE` says otherwise. The file is a list of lines, each one JSON object of the draft kind `qargi-history-entry` (`qargi help json qargi-history-entry` shows its fields; [JSON output](json-output.md#draft-kinds) says what a draft is).

## How it is written

- **Append only.** An entry is written once, by one write on a descriptor opened with `O_APPEND`, under an `flock` on the file itself, and is fsynced. Nothing in the file is ever rewritten, renamed or removed by qargi: the bytes before an append are the bytes after it. A line that a crash left without its newline keeps its bytes, and the next entry starts on a line of its own.
- **Tolerant to read.** A line that cannot be read (a torn last line is the one to expect) is skipped, with one warning on standard error and the number of lines skipped (`skipped` in the document); it is never an error. [`qargi history repair`](#the-repair) moves such lines out.
- **Never a failure of a verb.** If an entry cannot be written (a full disk, a file that is a link), the verb says so on standard error and goes on with the verdict it has.
- **Attempt.** The `attempt` of a suite entry is 1 plus the number of earlier suite entries of the project with the same head, tree, command and `verify.environment` id. It is worked out under the same lock as the append, so two runs at once get two numbers.
- **Logs.** Each run's log is kept as `suite-logs/runs/ID.log`, besides the last-run file, and so is the log of each check. A project keeps the logs of its newest 20 runs and, apart, of its newest 20 checks, so that checks never push out the log of a failed run; the oldest are removed as a new entry is appended, except the log of the latest pass of each branch. An entry whose log was removed keeps its `log` path, and `qargi history show` says so after the path (`(the file is gone)`).
- **Lead side only.** The writers are the lead's verbs, and a member's guard refuses `qargi history`, the script behind it and a write into the state's `history/` and `suite-logs/` directories.

## What is recorded

A **suite entry** (`entry_kind` `suite`) is added when a `feature verify` or a `release verify` ends, pass or fail, and also when the verb is stopped by a signal after the suite started (`result` `interrupted`; the per-branch record is not written then, as before). A run that the `verify.environment` launcher refused, or that left no report, is no suite run: nothing is recorded for it, and it does not count as an attempt.

| Field | Meaning |
| --- | --- |
| `id` | 16 random hex digits |
| `project`, `verb`, `name`, `branch` | the project; `feature verify` or `release verify`; the feature name or the version; the branch whose head ran |
| `host` | the principal of the host the run was made on, **only when that is another host** than the one that keeps this history; an entry without it is a run of this host |
| `head`, `tree` | the commit and its tree |
| `command`, `environment_id` | the command identity `verified()` compares: the test command (or the identity of the declared gates) and the id of `verify.environment` (null when off) |
| `gates` | each declared gate in order: `name`, `result` (`pass`, `fail`, `not run`, `covered by NAME`), `seconds` |
| `result` | `pass`, `fail` or `interrupted` |
| `started`, `ended`, `seconds` | UTC times, and the whole seconds the run took. For a run of another host they are the times of that host, and `time` says when its result was taken here |
| `queue_wait_s` | the whole seconds, rounded up, that the run waited in the [queue of the whole-suite runs](suite-queue.md) before its suite started (0 when it did not wait); not counted in `seconds`. An entry written before the queue has no such field |
| `failing_tests`, `failing_total` | the failing-test lines the failure report prints (`FAIL ...`, `FAIL: ...`, `--- FAIL: ...`), each once, at most 200 (each cut at 300 characters), and how many there were |
| `load_start`, `load_end` | the first field of `/proc/loadavg` at the start and at the end, as text (`"0.52"`: a document holds integers only), null when it cannot be read; `load_end` is null for a run of another host |
| `attempt` | see above |
| `log` | the path of the kept log |

A **check entry** (`entry_kind` `check`) is added when `qargi suite run --at REV -- COMMAND` ends: COMMAND ran on the tree of the commit REV names, in a temporary worktree and through the `verify.environment` launcher as a verify runs its suite (see [a check of a commit](suite-queue.md#a-check-of-a-commit)). It has `name` (REV as it was given), `head`, `tree`, `command` (the words after `--`, each quoted as the shell reads it), `environment_id`, `result`, `status` (the exit status of COMMAND, null when the run was interrupted), the times, `queue_wait_s`, the load, `failing_tests` and `failing_total` as a suite entry has them, and the `log`. A **hand entry** (`entry_kind` `hand`) is added when a plain `qargi suite run -- COMMAND` ends in a project (the one in effect: `QARGI_PROJECT`, else the one whose repository holds the current directory; outside a project there is no history to write to and nothing is written). It has `name` (what the queue showed), `command`, `result`, `status`, the times, `queue_wait_s` and the load; it names no commit and keeps no log, since COMMAND ran where it was started, with its output as it is. For both, `pass` means an exit status of 0 and `fail` any other.

**Entries of kind check and hand are evidence; no verb accepts them as a verdict.** Neither has a verb, a branch, gates or an attempt; neither writes or reads the record of a branch, so `feature finish`, `release start` and `release finish` refuse a head that has only check or hand lines exactly as they refuse one with no run, and a check is no attempt of a verify (the `attempt` of a suite entry counts suite entries only).

A **review entry** (`entry_kind` `review`) is added by `qargi review check` of a report-only run that the lead's registry names, when the report is read to its verdict (a report that fails the check, a member's own structural check, one made with the current directory in a run or in its TMP (a member in the lead's own session has no member mark) and a series of patches add nothing). It holds the run (`run`, `slug`), the `verdict` word (`accept` or `revise`, each time the report is checked), the `report_sha256` of the bytes of the report and never its text (which is kept beside the history, in `STATE/history/signoff/`, on this host only and with mode 600: the finish and the next review read there what it says), the `base` branch and `base_sha`, the reviewer's `role` and `class`, and the `profile`, `runtime` and `model` as the registry records them: the profile the run was prepared with (the role's name when none was chosen), the runtime it was prepared for, and the model asked for at prepare, never one a runtime reported. Each of the three is always written, for a project with one runtime too, and is the word `unknown` when the registry records none (a review that asked for no model has `model` `unknown`). `qargi history show` prints `unknown` for an entry that lacks one of them or has null in it, and `--json` prints the entry as it is stored. `vendor` is the family name that the descriptor of the runtime gives (`family`), or null when the runtime is unknown, there is no descriptor or it names none. `tests_run` is what the reviewer's manifest records under that key (a list or a count), or null.

The entry that `qargi feature review` writes for an `accept` has one more field, `signoff`: the `head` and the `tree` it signs off, the `base` (the commit of develop the review began at) and `ci_files`, the changed CI definitions its report named and accepted, and, in qargi's own repository, `asks`: for each changed file that decides what qargi asks, and any other that the report calls `looser`, its `path`, its `blob` (mode and object id) and the `answer` of the report, `same`, `looser` or `unclear`, and one `unclear` without a path for a line with the word `looser` that has not the form asked for ([The sign-off of a feature](../flow/git-flow.md#the-sign-off-of-a-feature)). The list shows such an entry as `accept (sign-off)`. No other verb writes the field, and `qargi lead state import` leaves it out of the entries it takes in.

## The verb

```
qargi history [--project P] [--kind suite|review|check|hand] [--head SHA] [--base BRANCH] [--limit N] [--json]
qargi history show ID [--project P] [--json]
qargi history stats [--project P] [--since DATE] [--json]
```

The list is newest first, at most `--limit` entries (default 20, at most 1000). `--head` is a prefix of 4 to 64 hex digits and matches the head of a suite or check entry and the base of a review entry. `--base` is the whole name of a branch (`feature/NAME`) and matches the base of a review entry; every filter is applied before the limit, so `--kind review --base feature/NAME --limit 1` is the newest review entry based on that feature however many entries follow it. The text has one row for each entry:

```
TIME                  KIND    NAME         HEAD      TREE      RESULT  SECONDS  ATTEMPT  ID
2026-11-27T09:20:51Z  hand    bash run.sh  -         -         pass    2104     -        5a0e9c3b17d24f68
2026-11-27T09:14:02Z  suite   dots         9f3c1a07  4be2d6c0  pass    412      2        0c5d83a1f6e24b97
2026-11-27T09:01:13Z  check   agent/fix-x  9f3c1a07  4be2d6c0  fail    38       -        e7b2c4d90a1f3586
2026-11-27T08:51:40Z  review  fix-x        77a0be12  -         accept  -        -        d1e3a40b7c9825f6
```

With `--json` the verb prints one document of the draft kind `qargi-history` (`project`, `matched`, `skipped` and `entries`, each of the kind `qargi-history-entry`), checked against its registry file before it is printed. It exits 0 after a complete document, also when nothing matches; 70 when the document fails its registry file (nothing is printed), 1 when the history cannot be read or `show` names no entry (or more than one) and 2 for a wrong call. `show ID` takes the whole id or a prefix of 4 digits or more, prints every field of the entry (a command or a test name with a control character is shown escaped), and with `--json` prints the entry as it was stored.

Lead only under the current member guard, as `qargi backlog graph` is.

`qargi feature status` and the plan of `qargi feature finish` print the runs of the head of the feature from the history, when there is more to say than the record of the branch, which holds the last run only:

```
  runs of this head, oldest first: fail (ran 2026-11-27T08:40:11Z; took 398s), pass (ran 2026-11-27T09:07:10Z; took 412s)
```

At most the newest ten are listed (`the newest 10 of 14`). A run of another host says `on HOST`, and a run of another command or `verify.environment` than the current one says `another command or environment`. A single pass or fail of this host gets no line. The line is for the reader: a pass after a fail of the same commit counts as before, and nothing is refused because of it.

## The repair

```
qargi history repair [--project P]
```

A line that cannot be read may be a review that says `revise`, so while one is there no head has a [sign-off](../flow/git-flow.md#the-sign-off-of-a-feature). `repair` moves to a kept file below `STATE/history/repaired/` each line that is no entry, each review entry without a verdict and each unreadable record beside the history (`STATE/history/signoff/*.kept.json`, `STATE/history/repaired/*.json`). It prints what it moved, writes a line to the audit log, and says so when there is nothing to do. It needs no token and no words of yours: nothing is lost. It is the lead's, so a member and a coordinator are refused.

It holds the lock of the file, copies the lines first and then writes blanks of the same length over them. The file is not replaced, so an entry that another verb appends meanwhile stays, and a repair that was cut off is simply run again. **When a moved line may have been a review, the sign-offs the history holds at that moment count no more** (they are listed in the record of the repair): that review may have been a `revise` of the same head. A line whose readable start says that it is a suite, check or hand entry is moved too and voids nothing.

## The figures

```
qargi history stats [--project P] [--since DATE] [--json]
```

`stats` says what the whole-suite runs cost and how many of them were of use, in figures worked out from the suite entries of the history; it also counts the check and hand entries of `qargi suite run`, apart from those figures, as evidence and never as verdicts (below). It is as read-only as the list: it reads the same file, with the same skipped lines (counted in `skipped` and warned about on standard error), the same project (`--project`, else the one in effect) and the same member guard, and it writes nothing at all: no record, cache, ref, lock file or directory. The figures are evidence like the entries: no verb decides from them, and they say nothing about what was merged.

What is counted:

- **Suite entries only** (review entries are not, and check and hand entries are counted apart, below), **each id once**: a line whose id an earlier line already has is left out (`duplicate_ids`), and the first line counts.
- **`--since DATE`**: only the entries whose `started` is at or after DATE, a UTC date `YYYY-MM-DD` (its midnight) or a UTC time `YYYY-MM-DDTHH:MM:SSZ`; the entry that started at exactly that time is in. The default is all. An entry whose `started` cannot be read cannot be placed against the date: it is left out and counted in `without.started`. `--since` belongs to `stats`; the list and `show` refuse it, as `stats` refuses `--head`, `--limit` and `--kind` and an ID.

The figures:

| Figure | What it is |
| --- | --- |
| results | the runs, the hours and the median seconds of the passes, the fails, the interrupted runs and all the runs together; and the hours of **queue wait** (`queue_wait_s`, which is not part of `seconds`) |
| names | for each verb and name (a feature or a release): runs, passes, fails, interruptions and hours; in text the 10 with the most hours and a line that says how many are left out, in `--json` all of them |
| superseded passes | a pass of a verb and name that a **later** pass of the same verb and name follows **on another head**, with their hours: a pass that cannot have been the last one of its name. The history does not know whether a pass was merged, so the last pass is not called used, and a superseded pass is not called wasted either; two names that share a head do not supersede each other |
| reruns | the runs of a key that **already had a fail**, and how many of them passed. The key is the head, the tree, the command and the `verify.environment` id; the same figure is given by tree, with the key tree, command and environment id, where two heads with one tree are one content. Every later run of such a key counts, whatever its result |
| interruptions per head | the heads with more than one interrupted run, with their number |
| commands | for each command identity and environment id, the passes (those with whole seconds), the median and the 90th percentile of their seconds, and the seconds of the last three of them, the newest last. The command can be long: text cuts it at 60 characters, `--json` has it whole |
| gates | for each declared gate that passed or failed in a counted run: the passes, the fails and the median seconds (over both); and the **late fails**, the fails of a gate that ran after a slower gate had already ended in the same run, with the seconds the gates before it had taken. A run stops at the first failed gate, so such a fail is what a cheaper-first order of the gates would have reached sooner |

Hours have one decimal in text; `--json` has whole seconds. A median is the 50th percentile and a percentile is the **nearest-rank** one: of the n values sorted, the one at the position `ceil(p * n / 100)` counting from 1, so every figure is one of the values and the median of an even number of values is the lower of the middle two.

**The runs of `qargi suite run`** are counted apart and in no other figure, so that a rehearsal of the whole suite and a check of a commit are seen without being taken for runs of a verify: for check and for hand entries, each id once and from `--since` on, the runs, hours and median seconds by result and in total (`evidence` in `--json`; `unplaced` counts those whose start cannot be placed against `--since`). The text adds them after the other figures, also when there is no suite entry:

```
runs of qargi suite run (evidence, no verdict: not in the figures above):
  check (--at REV): 4, 0.2 hours; pass 3, fail 1, interrupted 0
  hand (without --at): 2, 1.3 hours; pass 1, fail 0, interrupted 1
```

An entry that lacks a field a figure needs (an older version may lack `environment_id`, `gates`, `tree` or `queue_wait_s`; a `seconds` or a `result` can be missing or odd too) is **left out of that figure and counted in `without`**, one count for each figure, and the text names the figures that have one: nothing is guessed. A history with no suite entry (none at all, or none since DATE) prints `no suite entries of PROJECT` and exits 0; with `--json` it is a document with every count 0.

With `--json` the verb prints one document of the draft kind `qargi-history-stats` (`qargi help json qargi-history-stats` shows its fields), checked against its registry file before it is printed. Its exit statuses are those of the list: 0, 1 for a history that cannot be read, 2 for a wrong call and 70 for a document that fails its registry file.

## What it does not do

- It is not a gate and not a cache: no verdict comes from it, and it does not say whether a branch may merge or be released. A verify reads it for one thing, the [expected length](suite-queue.md#expected-ends-and-starts) it shows, which decides nothing; an entry with `host` is left out of that length, so the durations of two hosts are not mixed (the figures of `stats` count it like any other run).
- It does not store the text of a report, a log's content in the file, or anything a secret scanner would look for: a log is a file of its own, as the last-run log always was.
- It is not pruned: only the logs are capped. The file grows by one line for each run; remove it by hand if it is not wanted (the next run starts a new one).
