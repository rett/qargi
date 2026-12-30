---
name: qargi-task
description: Hand a one-off development task (build, write, review or test), with its executable DONE check, to a member that works in its own clone and returns patches. Use when the user asks to dispatch, delegate or run a task through an agent, or to drive the session of a named cloud instance (send, watch, collect, stop, close). Local by default; cloud only when the request names an instance. Taking the patches in is qargi-verify; a team run is qargi-team.
argument-hint: '"<task>" --done "<check>" [--instance NAME] [--base B] [--scope PATHS] | send|start|status|watch|collect|stop|close ...'
---

# qargi-task (dispatch and session lifecycle)

A **role** says what a task is for (`qargi role list`): build, write, review and test ship with qargi; add your own in `~/.qargi/config/roles/NAME/`. Its **class** (write or read-only) is checked by guard-enabled adapters; its text cannot change the stored class. A **member** is a local agent (`qargi-instances`): on an in-session runtime you named it and gave it roles (`qargi agent add`), a command runtime has no member file; an **instance** is a registered cloud agent of one role. All of them obey the member contract (`contract/core.md` and the part of their class): one task, own clone, patches back, never push, no backlog.

## Quick form

`/qargi-task "<task>" --done "<executable check>" [--role ROLE] [--instance NAME] [--base BRANCH] [--scope PATHS]` (without slash commands: the same in words)

If the first argument is not a session verb (`send`, `start`, `status`, `watch`, `collect`, `stop`, `close`: load `cloud.md`), it is a task: dispatch it to the member that serves its role (`qargi agent for ROLE`, whose first word is the member). `--role` defaults to build. Inside a feature, use `--base feature/NAME` and run `qargi marshal check NAME` first; `qargi-flow` owns the rest.

## Hard rules

- **Local is the default.** Load cloud.md only when the user's request names a cloud instance; never choose cloud on your own or fall back between local and cloud: report instead.
- Members are instructed to return patches without pushing. Guard-enabled adapter checks appear in `qargi help guard`. Plan and token rules appear in `qargi help approvals`.
- Every returned series goes through `qargi-verify` before anything is applied.

## Task block

`qargi local prepare` writes `RUN/task.md` with ROLE, TASK, DONE, BASE and SCOPE; never write one by hand. It prints `ROLE`, `CLASS`, `PROFILE`, `CONTRACT` and the paths. BASE defaults to the dispatching session's branch; name it on master or develop. DONE is executable, never prose; the member runs it on final HEAD, and qargi again, without network, on the committed files. A review task's DONE is `qargi review check ../out --lead` (a `revise` verdict is a good report, and exits 1 without `--lead`). Supply passing baseline evidence in TASK with exact BASE_SHA, matching check and input definitions, reference and provenance; the member records it in deviations[], never as gates[] pass. Cloud blocks (cloud.md) have the same sections.

## Profiles

A profile holds a repository's gates, rules and coordinator review steps, in `~/.qargi/config/profiles/<name>.md` (`<name>`: the project's repository directory, else its URL's last part; outside a project, that of `--repo` or `--repo-url`), never in the project. `prepare` inlines it as PROFILE, printing `REPO_PROFILE=` (`qargi project profile check` lints it). `--profile` on `send` and `local prepare` is the role's model profile, not this file. No profile is fine; nothing qargi related is added to a project's committed files.

## Local flow

1. Write the task to a scratch file, then `qargi local prepare --repo <repo> --base <base> --slug <slug> --scratch <dir> --role <role> --task-file <file> --done "<command>" [--scope <path>]... [--profile <profile>] [--runtime <name>]` makes a clone on `agent/<slug>` whose origin points at the run's bare copy with push URL `DISABLED`, an output directory, a credentialless Git wrapper and `RUN/task.md`. The bare copy has no origin. This setup blocks ordinary pushes without guaranteeing isolation across runtimes. Prepare refuses a prose DONE (its first word must be an executable, a builtin or a BASE script) and an empty or linked task file. It prints `TASK_FILE`, `RUN`, `MEMBER`, `MODEL`, `EFFORT`, the paths `CLONE`, `OUT`, `GIT` and `BASE_SHA`, and `RUNTIME` with extra runtimes. Repo-tier memory comes from the committed base. The memory packet lists other configured tiers and instructs the member to avoid tier writes and propose new or changed notes in its report for the lead to file. For a private repository not checked out here, use `--repo-url URL --credential-file FILE` in place of `--repo`.
2. Start the member as the run's runtime says (`qargi provider notes spawn --run RUN`), handing it the path of `RUN/task.md`: read it and follow it.
   - **In-session runtime.** Take MEMBER, MODEL and EFFORT from step 1 (or `qargi agent for <role> [--profile NAME]`). Spawn it as `qargi provider notes spawn` says, with that brief alone: paths are inside. No member serves the role: ask the user to add one (`qargi agent add NAME --roles <role> --project P`), never use another agent type. A member `qargi agent list` shows `STALE` or `DRIFT` is out of date: tell the user, and `qargi agent refresh NAME` only with their go-ahead.
   - **Command runtime** (`dispatch.mode` is command: a headless CLI): load `local-run.md`.
3. When it reports, run `qargi local verify <RUN>` first: a failed ref comparison means stop and report the evidence to the user.
4. Then `qargi-verify` on `OUT`.

## Parallel tasks

Split a change into tasks whose paths do not overlap and dispatch them together (each with its own `prepare`, member, `--slug`, `SCOPE` and `TMP`). Give each task the narrowest executable `DONE` (a test file or a script, not the suite) with bounded parallel jobs: a check that takes every CPU can fail a whole run beside it. You run the whole suite once, after the merges and the advisor sign-off (`qargi-flow`). Tasks on one file run in turn, each based on the last merge.
