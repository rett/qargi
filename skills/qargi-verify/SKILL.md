---
name: qargi-verify
description: "Take in the patches a member or cloud agent returned: verify every open run, scrub, apply on a scratch branch, re-run the gates and the DONE check yourself, report, and merge what the approval rules allow. Use when a dispatched run has finished or the user asks to review, apply or merge returned work."
argument-hint: <run directory with patches/ and manifest.json>
---

# qargi-verify (you are the coordinator)

Gates come from the repository's profile (`~/.qargi/config/profiles/<repo>.md`), else its own documented checks. An **open** run is a `qargi local prepare` run still unverified, unapplied, or applied and not merged; a read-only run is open until cleaned; a cloud collect is never open.

## 1. Verify every open run before applying any

For each run:

1. `qargi local verify RUN_DIR`. An unaccepted observed ref difference fails verification: stop and report its evidence. A pass arms merges.
2. `qargi review check RUN_DIR/out` (or a cloud collect directory): one patch per commit, manifest and `series.md` matching, paths inside SCOPE. A DONE needs `done.command`, `done.exit_code` 0 and no `fail` gate; otherwise the member reports BLOCKED. Return failures to the agent; accept a path outside a SCOPE you set too narrowly with `qargi review widen RUN_DIR --scope PATH --why TEXT`. A `revise` verdict fails unless `--lead`. A read-only run returns its report in its final message (`qargi review save RUN_DIR` stores it) or with `qargi local report`.
3. `manifest.json`: base SHA equals the current base; `done.command` is the DONE of `RUN_DIR/task.md`, with `done.exit_code`; gate verdict lines; status DONE.
4. Read each commit diff and the advice: one logical change with tests, docs and changelog entry. Run the profile's private-name or secret scrub on patches and commit messages, check trailers (`git interpret-trailers`); refuse on a hit.

## 2. Apply and check

- Local: `qargi review apply RUN_DIR` makes `agent/<slug>` (the slug it prints) in a temporary base worktree. Cloud: `git am --3way --keep-cr` the patches in name order on a scratch base checkout (no `agent/SLUG`: rerun there without `--at`).
- Rebuild the profile's generated files and commit them on `agent/SLUG`: `qargi suite run --at agent/SLUG -- COMMAND` reruns the gates and DONE on its committed tree, queued, as the official run does, with a history line. Trust only verdict lines; DONE is `RUN_DIR/task.md`'s, verbatim. Check each commit builds.
- No whole-suite run here: `feature verify` is the one (`qargi-flow`).
- Anything the profile marks for a second-model review gets one first.

## 3. Report, then merge

Report DONE or BLOCKED, evidence, deviations and the agent's `noticed_not_acted_on` notes (`qargi noticed list`, `resolve`). Pushes by hand, and merges to a long-lived branch, follow `qargi help approvals`.

Once verified, a run of an open feature needs no token and no approval: `qargi feature merge NAME agent/<slug>`. It wants a pass of the task check; for an `agent/` branch without a run name one: `qargi review done --branch agent/SLUG --done 'CMD'`. A rework in another run clears the first one with `qargi review done RUN --at agent/NEW`. A plain project merges with `qargi review merge agent/<slug>`. A cloud collect, or a project with no open feature, still needs the user's approval: then apply the series with `git am --keep-cr` onto the branch the user names (authors reset to the user), or split a mixed commit by file yourself. Apply the profile's coordinator steps and strip trailers. Colliding changelog numbers: `qargi changelog renumber`, then commit. **Never squash**: keep the agent's separate commits; send back one that mixes changes.

## 4. Clean up, after the merge

`qargi local clean RUN_DIR` refuses unmerged work, failed ref comparisons, dirty clones and missing manifests. A read-only report (`report.md`) needs no manifest. Preserve untracked files, tracked edits and evidence outside RUN and TMP first. Ask the member to commit and collect wanted changes. Never run Git in a member's clone. `--discard` archives the run (not TMP) before it goes. For legacy runs, first establish process safety independently. `qargi local clean --applied --scratch DIR` removes applied, merged runs (`qargi local list --scratch DIR` lists them). Then `qargi branch prune`. Close a run applied by hand (`git am`) with `qargi local close RUN --applied-by-am`. Before a reboot, apply verified runs or rely on their current verified saved generation (`qargi review apply --from-saved ID`); after a failed save, re-verify the run. Never delete in /dev/shm by pattern; only a run's own TMP. Cloud: `qargi mark SID applied|rejected [--why CODE]` (ask the user for the reason code of a rejection or rework; `--help` lists them), then `qargi close SID`.

## Never

- Apply any run before every open run is verified.
- `qargi local clean` before its merge is confirmed.
- `qargi feature verify`, `feature finish` or a commit while any run is open (a verified task's `feature merge` into its own feature is allowed).
- Go on with a loop over runs past a failure: stop at the first, before any `qargi local clean`.
