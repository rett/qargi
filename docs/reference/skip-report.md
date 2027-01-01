# Skip report

A test suite leaves out cases that the host cannot run: a tool is not installed, the user is in one group only, a directory cannot be written. The suite still passes, and its exit status does not say what it left out. The **skip report** is how a suite tells qargi: `qargi feature verify` and `qargi release verify` give every suite command a file to write the names of those cases into, and keep them in the record of the run.

The report is optional, and it changes no result: a run passes or fails by the exit status of its commands, whatever the report says. A suite that knows nothing of it works as before.

## What a suite writes

The environment variable `SUITE_SKIPS` holds the absolute path of an empty file. Each suite command has a file of its own: the test command, or each [declared gate](../flow/git-flow.md) that runs. The command

1. appends one line for each case it did not run, and
2. writes a last line `end` when it is done.

```sh
if [ -n "${SUITE_SKIPS:-}" ]; then echo "test_acl: setfacl is not installed" >> "$SUITE_SKIPS"; fi
...
if [ -n "${SUITE_SKIPS:-}" ]; then echo end >> "$SUITE_SKIPS"; fi
```

- A line is the case and the reason, in words that are the same each time: no time, process number or temporary path in it. The lines are compared as they are.
- A case that is left out twice is two lines.
- `end` is written once, after everything else, by the part of the suite that knows that all of it ran. A suite with nothing to report writes `end` alone.
- A suite that runs parts at the same time writes each line with one append, or collects the lines and writes them at the end.
- A suite that starts another suite as a test of its own unsets the name for it, so that the inner one does not write into the report of the outer one.

## What is a report

qargi reads the file after the command. It is a report only when its last line is `end` and that line is complete (it ends with a line feed). A suite that was cut short therefore leaves no report. Neither is it one when the file was removed or replaced by a link, or when another line `end` stands before the last: two suites then wrote into one file, and nobody can tell whether both were done. Empty lines are ignored.

## What qargi does with it

The record of the run (`$STATE/releases/PROJECT-BRANCH.json`) gets a member `skips`, the lines in the order written, repeats included, **only when every command of the run left a report**:

```json
"skips": ["test_acl: setfacl is not installed", "test_group: the user has one group"]
```

- With declared gates each line starts with the name of its gate and a colon (`unit: test_acl: setfacl is not installed`). One gate without a report means that the record has no `skips`. A gate that did not run, because an earlier one failed or another gate covers it, has no report to leave: the `skips` of a failed run are those of the gates that ran.
- `"skips": []` says that every case ran. No `skips` says that this is not known.
- `feature status` (for a run at the head) and the plan of `feature finish` print how many lines the report has: `lines not run: 2 (the suite's own report)`. The number is of lines and not of cases: a suite may report more than one line for a case, or, as qargi's own does, every line of its log that holds the word skip and is not the name of a case that passed. qargi's own suite stops after a phase that failed (see `CONTRIBUTING.md`), and its report then holds one line for every step it did not start (`STEP COMMAND<TAB>not run: phase 2 was not started (phase 1 failed)`), then `end`: the report of such a run is whole, the count includes those steps, and a pass never has such a line.
- `feature finish` carries the record, with its `skips`, to develop.
- The files of the last run of a name stay in `$STATE/suite-logs/PROJECT.feature-NAME.skips/` (`PROJECT.release-VERSION.skips/`), beside its log: `suite` for the test command, `gate-000`, `gate-001` and so on for the gates in the order declared. The next run of that name replaces them.
- Under [verify.environment](verify-environment.md) the launcher sets `SUITE_SKIPS` whatever the declaration says, and lists it in the readback.
- When the file cannot be made, the command runs without `SUITE_SKIPS` and there is no report. A value that the caller of qargi has in its environment is never passed on.

## The reference

qargi also keeps the cases that this host leaves out as of the last pass on develop: the **skip reference**, `$STATE/releases/PROJECT.skips-ID.json`, with `sha` (the commit of develop), `at`, `command`, `environment_id` and `skips`. It is written when a run becomes the record of develop: by `feature finish`, and by `release verify` when it runs on develop.
A pass that left out more than the list has does not become the list by itself: that takes a finish with the owner's words.

- There is one file for each identity, which is what makes two runs comparable: the test command (or the gates and their commands) and the id of `verify.environment`. `ID` is made from the two. A run under another identity writes a file of its own and leaves the others as they are.
- Only a pass that has `skips` writes it. After a fail, or a pass without a complete report, the reference stays what it was.
- A pass is held to the list in one way, wherever it was made. It does not count when a line is not in the list or comes more often than there, when it left no complete report, or when more than half of the lines
  of the list are missing from its report, since a report that lost its lines cannot show what was skipped. The list has to be of a commit that the feature holds.
- **A pass of this host** that does not count takes the owner's words at the finish (the condition `skips`, [Without your words](../flow/git-flow.md#without-your-words)). A suite that ran in a sandbox leaves
  out cases that the same host runs elsewhere, and it passes all the same: run it again where those cases run (`qargi feature verify NAME`), or show the owner the lines.
- **Without a list** nothing says which lines are not run here. A pass that ran every line counts and becomes the list. One that left lines out takes the owner's words once, and the plan names the lines. A suite
  that writes no report is not held to anything, since nothing can be said of it; once the project has a list, of this identity or of another, a run without a report does not count.
  There is no way out of that today for a project that moves for good to a suite without reports: every finish takes the owner's words, since a run without a report writes no list and no verb removes the old
  one. It ends when the suite reports again.
- **The list grows only with the owner's words.** The plan of such a finish says that the lines become the list of develop, and its token covers them. The words are for those lines and no others: when the report changed since, or a finish with words was cut off and the
  feature was verified again before it was completed, the list stays what it was. A pass that lands on develop otherwise (`release verify`, or a finish without
  words) replaces the list when it counts by the rule above, so a list can lose lines by itself. When it does not count, a `note:` names the lines and the list stays what it was.
- [`qargi feature verify NAME --on DEST`](suite-serve.md) holds the report of a run on another host to it: a line that is not in the list, or that comes more often than there, was not run on that host although this one runs it, and the pass does not count. So a line that a feature adds or rewords needs one local run, which becomes the list when the feature is finished; and a line must be the same on every host and in every run, without a path, a time or a number that varies. A pass from another host never writes the list.
- No release verb reads it.
