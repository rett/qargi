# The plain methodology

`plain` is the methodology for a project whose output is documents: a note, a report, a handbook, a set of pages. Nothing is released, so there are no
release branches, no tags, no version file and no changelog. It keeps what qargi does for every project (a task is a run in its own clone, its result
comes back as patches, the lead checks them, applies them on a branch of its own and merges them) and drops the git-flow shape around it.

| | `gitflow` | `plain` |
|---|---|---|
| long-lived branches | `master`, `develop` | `main` |
| work branches | `feature/NAME`, `agent/SLUG`, `release/VERSION`, `hotfix/VERSION` | `agent/SLUG` |
| tags, `VERSION`, `CHANGELOG.md`, CI workflow | yes | none |
| `qargi feature`, `release` (hotfixes too), `branch prune`, `upstream`, `changelog renumber` | the flow | refused (`methodology-no-flow`) |
| `qargi local`, `review`, `backlog` | yes | yes, with `--base main` |
| `qargi review merge` | refused: `feature merge` does it | a task branch into `main` |

## Start a project

```sh
qargi project new notes --methodology plain --url https://github.com/me/notes --provider PROVIDER
qargi project new notes --methodology plain --url https://github.com/me/notes --provider PROVIDER --plan TOKEN --approved "..."
```

`--provider PROVIDER` names the runtime the project uses (one name for both surfaces; `--provider-local` and `--provider-cloud` set one each). It
is optional for the project itself, but a review run, which is looked up through the project's provider, needs `models.provider` set first
(`qargi project set notes models.provider PROVIDER`) when the project was made without it.

The plan lists the branch `main` and six files: `README.md`, `CONTRIBUTING.md`, `AGENTS.md` (the rules, then the Development environment
section), `CLAUDE.md` (the one line `@AGENTS.md`, so a runtime that reads `CLAUDE.md` gets the same instructions), `artifacts/.gitkeep` and
`BACKLOG.md`. The documents go under `artifacts/`. With `--url` the answers are stored too: the methodology `plain`,
`main` as the only long-lived branch and `BACKLOG.md` as the backlog file. `--json` prints the plan and its token as one object, and that token
approves the same plan. `qargi project template NAME --methodology plain` prints answers with `main` in place of `master` and `develop`.

`qargi project validate` refuses a `methodology` answer that `qargi methodology check` does not pass, and says why.

An existing repository attached with `--methodology plain` gets the files it lacks from `qargi project adopt NAME`, on a branch of their own;
no existing file is changed. A `CLAUDE.md` of the repository's own is kept as it is, and the `AGENTS.md` written beside it holds the
Development environment section alone: the rules stay with the repository's own instructions.

## Work on a document

A task is a run cut from `main`. The check that says it is done is set with the task and is mechanical: the file exists, its format parses, its
length and headings are right, its links resolve. The `--scope` is a hard limit: a series that changes a path outside it fails `review check` and is
not applied.

```sh
qargi local prepare --repo DIR --base main --slug first-note --scratch DIR2 \
  --task-file task.txt --done 'test -s artifacts/a.md' --scope artifacts/
qargi local verify RUN
qargi review check RUN/out
qargi review apply RUN            # agent/first-note, cut at main; then the --done check on it
qargi review merge agent/first-note                                  # prints the plan
qargi review merge agent/first-note --plan TOKEN --approved "..."
qargi local clean RUN
```

A read-only review run on the applied branch (`qargi local prepare --role review --base agent/first-note`) returns a report with findings and a
verdict, and `qargi review check` reads it as it reads any review.

`qargi review merge` takes a branch `agent/SLUG` whose run has a passing verify and whose content has a passing [task check](task-check.md). It makes a
`--no-ff` merge on this machine and pushes nothing. No whole-suite run follows in a plain project, so the branch must contain the tip of `main`: what is
merged is then exactly what the check ran on. When `main` moved on (`review-merge-behind`), merge `main` into the task branch in a worktree of your own,
then `qargi review done RUN` for the new content. When `main` is checked out, the refusal prints the commands that free it.

A merge made by hand with git works too: `local verify` and `local clean` accept a fast-forward or a merge of `main`, the one long-lived branch of a plain
project, as they accept one of `develop` and `master` in a git-flow project. `local clean` then asks for the verdict that the merge did not
(`task-check-missing`), and `qargi report` lists such a run until its content has a pass.

## The methodology file

A methodology says `"flow": "plain"` in its `methodology.json` (without `flow` it is `gitflow`). `qargi methodology check` then requires exactly one
long-lived branch and a `task` pattern with `{slug}`, and refuses `branches.feature`, `release`, `hotfix` and `tag`, `after_release`, `release`
and `versioning`, each with its reason. The shipped `plain` is under `methodologies/plain/`; yours can live beside it under
`~/.qargi/config/methodologies/NAME/`. The optional `work` is a list of steps, each a non-empty line of text. A `flow` that is not one of `gitflow` and
`plain` (a misspelling, a list, `null`, a `methodology.json` that cannot be read) fails the check, and the flow verbs refuse such a project as they
refuse a plain one; they never run it as git-flow. A project of a plain methodology has exactly one long-lived branch in `repo.long_lived`, and
`qargi project validate` says so otherwise.
