Load when a feature is complete, before its last `qargi feature sync`, and when its whole-suite run failed.

# The checkpoint of a feature (sign-off, the one run, finish)

The order is close, sync, sign-off, verify, finish: a pass counts only for the tree it ran on, so a change the review asks for voids an earlier run.

## Before the sign-off

1. Close the feature: no open run (`qargi local list --scratch DIR`; `qargi-verify` says what open means) and no further task. Later work goes into another feature.
2. `qargi feature sync NAME`. If it merged anything, run the covering checks of the merged head (what the feature changed and what came in, never the whole suite), and fix a red one before the sign-off.

## The sign-off

`qargi feature review NAME` writes the brief, gets an independent report on exactly this head, records the verdict and closes the run.

- **Accept** (exit 0): verify, then finish. Small findings go into the next feature, not into another round.
- **Revise** (exit 1): read the report it names. Settle each finding in a new commit (a fix, or a text that says why it is none), run the covering checks of the new head and review that, for the fix alone. Nothing else clears a revise, or a report whose verdict cannot be read (`signoff-disputed`): `--again` is refused on such a head. Only a reviewer that itself failed without a verdict may be replaced with `--again`.
- **Exit 4**: the reviewer is a member of your own session. Hand the task block it names to a new agent, then repeat the command.
- **`signoff-not-taken`**: there is no sign-off; do as it says.
- **`signoff-history-damaged`**: look at the lines it names, then `qargi history repair` and review again.
- **A join** needs a sign-off of its own only when a conflict was resolved by hand or work was added on it, or both members changed the same CI definition in different ways. A clean join of signed features needs none, and `qargi feature status JOIN` says which it is.

The verdict passes no failed check and is no approval: never put it in `--approved`, which holds only the owner's own words.

## Before the run

- `feature/NAME` is still the head signed off, and develop has not moved past it: `feature finish` refuses a feature behind develop. Otherwise sync, check and sign off again.
- Give the run a quiet host: the queue keeps only whole-suite runs apart, so start or keep no member there that builds or tests in bulk. `qargi suite quiet` shows whether this host waits for a quiet host before a run starts (docs/reference/suite-queue.md, "Quiet start").
- Two features that are both reviewed and waiting may share one run: `qargi feature start JOIN`, `qargi feature merge JOIN feature/A` and `feature/B`, sync, verify, finish (docs/flow/git-flow.md, "A join of two features"). A feature that holds work of its own takes one member only. Never hold a ready feature back, and never finish a member on the join's run.
- The run may be made on another host: `qargi feature verify NAME --on DEST` (docs/reference/suite-serve.md). Its pass serves `feature finish` only; `qargi release verify VERSION` runs here before a release.
- `qargi feature status NAME` does not show a run on another host that is in flight or was left behind: before a whole run, ask the other host (`ssh DEST qargi suite status`) whether a run of this head is in flight there.

## After the run

- **Pass**: `qargi feature finish NAME` at once, then `--plan TOKEN` alone. `finish-needs-review`: get the review. Ask the owner only at `finish-needs-words`, naming its reasons; otherwise finish and report afterwards. In qargi's own repository the finish also asks when any review of the feature said `looser`, or a revise left a due answer unclear. A yes to the finish replaces no review: `--without-review` only when the owner said exactly that. A merge into develop in between costs you a sync, a sign-off and a run.
- **Fail**: the verify names the failing tests and the log. Look at the failure first; you may run the same head again. A fix (a task, taken in like any other) is a changed head: it needs its affected checks and a review of the new head, then verify again. The finish needs a passing run at the current head.
- **Refused before the suite started**: nothing ran; clear the cause, verify the same head.
  - `suite-queue-busy`, a `verify.environment` part: clear what the refusal names.
  - `verify-not-finishable`: fix what the gate names, or verify with `--checkpoint` for a deliberate early run.
  - `suite-host-busy`: wait, or change the bound with `qargi suite quiet`.
  - `remote-verify-unreachable`, `remote-verify-refused`, `remote-verify-host-unknown`, `remote-verify-differs`, `remote-verify-no-reference`: follow the setup of docs/reference/suite-serve.md.
- `qargi history stats` counts the whole runs of the project, their hours, the reruns and the superseded passes (a pass that a later pass of the same feature followed on another head).
