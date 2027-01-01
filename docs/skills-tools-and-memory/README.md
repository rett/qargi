# Skills, tools and memory

The skills and the one command behind them, the packs a session loads, how memory is kept in tiers and moved, and how tools are found.

- [Skills and command](#skills-and-command)
- [Answers and verbs the lead reaches for](#answers-and-verbs-the-lead-reaches-for)
- [Skills and tools in a local Claude Code session](local-session.md), with [the checkout rule](local-session.md#the-checkout-rule) and the baseline packs
- [Memory](memory.md): memory tiers; splitting, merging and moving memory
- [Media and medium packs](media.md): output beside code as data, the three states checked, judged and accepted, `qargi medium`
- [The artifact store](artifacts.md): a medium's binary items by content on the lead's side, the text pointer in git, `qargi artifact`
- [Generator packs](generators.md): a media service as data, its enforced unit, its estimated prices and its rights decision, `qargi generator`
- [Rendering through the broker](rendering.md): the lead's render gate, the envelope you sign, the receipts it verifies and the outputs it fetches, `qargi render`
- [Finding tools](finding-tools.md): `qargi discover`, [capabilities on demand](finding-tools.md#capabilities-on-demand), research, authoring through a member, keeping imported packs current

## Skills and command

Eleven skills, all prefixed `qargi-`, drive one `qargi` command. A lead loads a skill by its name; Claude Code also offers each as a slash command, which is how the table writes them (`/qargi-task`). `qargi-task` dispatches work; the roles are defined by their texts (see [Roles and members](../flow/README.md#roles-and-members)), not by skills; the others configure and manage:

| Skill | Covers |
|---|---|
| `/qargi-task` | dispatch (`/qargi-task "<task>" --done "<check>"`) and session lifecycle: `send`, `start`, `status`, `watch`, `collect`, `stop`, `close` |
| `/qargi-project` | the one-time project questionnaire: repository, roles, per-role push policy, the runtime of each surface, models, what the agents need beyond a plain checkout, skills, budget, memory, the members; `project link` |
| `/qargi-instances` | `init`, `list`, `show`, `remove`, `normalize` |
| `/qargi-provision` | `plan`, `apply`, `add-reference` |
| `/qargi-packs` | skills and tools in one library, attached by scope (user, user-role, project, project-role), declared compatible with the runtimes that may use them, reviewed at import, checked for drift, updated from their origin; the companions for a need, its research and authoring a pack |
| `/qargi-providers` | the lead's guide to runtimes: add one with data only, review and seal it, verification and `attest`, extensions, the runtime of each surface |
| `/qargi-memory` | `lint`, `get`, the canon (`check`, `plan`, `apply`, `promote`), the session-start autoload |
| `/qargi-verify` | the coordinator's procedure for verifying and applying returned patches |
| `/qargi-flow` | the lead's git-flow process: features, tasks, releases, hotfixes and resolving conflicts |
| `/qargi-team` | a team on one task: a lead coordinating members for build, write and review; led by this session, a cloud lead, or a lead started in the console |
| `/qargi-session` | the lead's handoff to a fresh session: `qargi marshal handoff` writes the note from stored state, the new session reports what it believes before it does anything |

`/qargi-task` is the Claude Code slash command of the `qargi-task` skill; another lead loads that skill by name or runs the verbs
it describes (`qargi local prepare`, `qargi local run`, `qargi local verify`); a Codex lead's setup is in
[Codex as the lead](../members-and-providers/codex.md#codex-as-the-lead).

## Answers and verbs the lead reaches for

The skills drive the verbs above; these answers and verbs are the lead's too (a member's guard refuses them), and their pages hold the detail:

- **Project answers.** `qargi project set PROJECT PATH VALUE` stores one and `qargi project unset PROJECT PATH` removes one (it prints `was: OLD`, and refuses a key that is not set or an answer the project needs). `methodology_accepted` is a list of `{gap, reason, date}`, the deviations from the methodology you accept ([Methodologies](../flow/README.md#methodologies)). `qargi project adopt PROJECT --show` prints everything the plan token covers, and changes nothing. `qargi project remove NAME` retires a project: a plan and a token, then the stored answers and the members go, the repository only through the member files the plan lists (a runtime that keeps them in the checkout), and it is refused while a feature, run, lease, release cut, linked work tree, cloud binding or instance names the project ([Methodologies](../flow/README.md#methodologies)).
- **Backlog.** `backlog.section` limits the items to the list under one heading of the backlog file and `backlog.archive` says where the finished ones go. `qargi backlog add ID "text"` appends an item and `qargi backlog done ID [ID...]` finishes several in one plan ([The backlog](../flow/git-flow.md#the-backlog)).
- **Review and release.** `review.reject_trailers` adds trailer keys that the scrub refuses besides `Co-Authored-By` and `Generated-with`. `ci.not_gates` lists the CI jobs that are not gates, so `release verify` does not count them unmatched. `qargi release plan VERSION` gives one plan and one approval for the whole release cut ([Git-flow](../flow/git-flow.md)).
- **Reports.** `qargi local report RUN` is a read-only member's own way to put its report into OUT when its file tool is refused for `report.md`; `qargi review save RUN` is the lead's, for a report that came back in the final message.
- **Waiting for a cloud session.** `qargi watch` exits 0 when the session no longer runs, 2 on its time limit (and on a usage error), 3 when the sign-in is gone and 4 on `budget_tight`.
- **Resources made by hand.** `qargi provision` does not take over an agent or a deployment made in the Console or with `ant beta:... create`: it makes new ones. It attaches an environment and memory stores that already have its names, and `--memory-store` and `--reference-store` name other stores.
