Load when a feature is complete, before its last `qargi feature sync`, and when its whole-suite run failed.

# The checkpoint of a feature (sign-off, the one run, finish)

The order is close, sync, sign-off, verify, finish: a pass counts only for the tree it ran on, so a change the review asks for voids an earlier run.

## Before the sign-off

1. Close the feature: no open run (`qargi local list --scratch DIR`; `qargi-verify` says what open means) and no further task. Later work goes into another feature.
2. `qargi feature sync NAME`. If it merged anything, run the covering checks of the merged head (what the feature changed and what came in, never the whole suite), and fix a red one before the sign-off.

## The advisor sign-off

1. Write to a scratch file: the head (`git rev-parse feature/NAME`), the diff stat from `qargi feature status NAME`, each task's report line, the verdicts of the gates run so far, and the lines "the whole suite runs after your verdict, so there is no suite verdict yet" and "do not run the whole suite, and run no tests while a feature verify is running". Write the diff to a file too.
2. Prepare a review run (`qargi local prepare --role review --profile advisor --base feature/NAME`, then as `qargi-task` says). The `BASE_SHA` it prints must be the head you will verify.
3. Dispatch it with a full task block: TASK "review this diff for the risk", the paths of the brief and the diff, `--done 'qargi review check ../out --lead'` (run from the clone).
4. Take it in with `qargi review check OUT --lead`, read its verdict, close the run with `qargi local clean`.

The verdict is advice only: it neither passes a failed check nor fails a passing one. Quote it verbatim in the message that asks the owner for the finish, never in `--approved`: that field holds only the owner's own words. Fix what you accept before the run: the new head needs its covering checks and a sign-off of the fix (on the diff since the signed-off head).

## Before the run

- `feature/NAME` is still the head signed off, and develop has not moved past it: `feature finish` refuses a feature behind develop. Otherwise sync, check and sign off again.
- Give the run a quiet host: the queue keeps only whole-suite runs apart, so start or keep no member there that builds or tests in bulk.
- Two features that are both reviewed and waiting may share one run: merge each into a join feature, sync, verify, finish. Never hold a ready feature back, and never finish a member on the join's run.
- The run may be made on another host: `qargi feature verify NAME --on DEST` (docs/reference/suite-serve.md). Its pass serves `feature finish` only; `qargi release verify VERSION` runs here before a release.

## After the run

- **Pass**: `qargi feature finish NAME` at once. A merge into develop in between costs you a sync, a sign-off and a run.
- **Fail**: the verify names the failing tests and the log. Look at the failure first; you may run the same head again. A fix (a task, taken in like any other) is a changed head: it needs its affected checks and a review of the new head, then verify again. The finish needs a passing run at the current head.
- **Refused before the suite started** (`suite-queue-busy`, a `verify.environment` part): nothing ran; clear the cause, verify the same head.
