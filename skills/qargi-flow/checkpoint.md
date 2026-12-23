Load when a feature is complete, before its last `qargi feature sync`, and when its whole-suite run failed.

# The checkpoint of a feature (sign-off, the one run, finish)

The order is close, sync, sign-off, verify, finish. The review comes first because a pass counts only for the tree it ran on: a change the review asks for makes an earlier run void.

## Before the sign-off

1. Close the feature: no open run (`qargi local list --scratch DIR`; `qargi-verify` says what open means) and no further task. Later work goes into another feature.
2. `qargi feature sync NAME`. If it merged anything, run the covering checks of the merged head: the targeted checks of what the feature changed and of what came in, never the whole suite. Fix a red one before the sign-off.

## The advisor sign-off

1. Write to a scratch file: the head (`git rev-parse feature/NAME`), the diff stat from `qargi feature status NAME`, each task's report line, the verdicts of the gates run so far, and the lines "the whole suite runs after your verdict, so there is no suite verdict yet" and "do not run the whole suite, and run no tests while a feature verify is running". Write the diff to a file too.
2. Prepare a review run (`qargi local prepare --role review --profile advisor --base feature/NAME`, then as `qargi-task` says). The `BASE_SHA` it prints must be the head you will verify.
3. Dispatch it with a full task block: TASK "review this diff for the risk", the paths of the brief and the diff, `--done 'qargi review check ../out --lead'` (run from the clone).
4. Take it in with `qargi review check OUT --lead`, read its verdict, and close the run with `qargi local clean`.

The verdict is advice only: it neither passes a failed check nor fails a passing one. Quote it verbatim in the message that asks the owner for the finish, never in `--approved`: that field holds only the owner's own words. Fix what you accept now, before the run: a new commit is a new head, which needs its covering checks and a sign-off of the fix (the same recipe with the diff since the head signed off).

## Before the run

- `feature/NAME` is still the head signed off, and develop has not moved past it: `feature finish` refuses a feature behind develop. Otherwise sync, check and sign off again.
- The run gets a quiet host. The queue keeps only whole-suite runs apart, so start no member that builds or runs tests in bulk on that host while it runs, and let such members end first.
- The one run may be made on another host: `qargi feature verify NAME --on DEST` (setup and rules: docs/reference/suite-serve.md). Its pass serves `feature finish` only; `qargi release verify VERSION` runs here before a release.

## After the run

- **Pass**: `qargi feature finish NAME` at once. Another merge into develop in between costs you a sync, a sign-off and a run.
- **Fail**: the verify names the failing tests and the log. Look at the failure first; you may run the same head again. A fix (a task, taken in like any other) is a changed head: it needs its affected checks and a review of the new head, then verify again. The finish needs a passing run at the current head.
- **Refused before the suite started** (`suite-queue-busy`, a `verify.environment` part): no run took place. Clear the cause and verify the same head.
