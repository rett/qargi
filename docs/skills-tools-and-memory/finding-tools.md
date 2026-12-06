# Finding tools

`qargi discover` finds, recommends and installs tools for the roles of a project: skills, MCP servers, packages for the sandbox and built-in tools of the agent.

- `qargi discover sources` lists what is searched, in order: the reviewed catalog, your library and the registries and skills indexes that `catalog/sources.json` names, the last with `--online` only.
- `qargi discover search QUERY [--kind K] [--role R] [--online]` searches the reviewed catalog (`catalog/tools.json`) and your library; `--online` adds those registries and indexes. Online results are marked as not reviewed.
- `qargi discover recommend [PROJECT] [--role R]` ranks the catalog for each role by the stack it sees in the repository (Go, shell, bats, man pages, Actions, ...) and marks what the role has already.
- `qargi discover show ID` prints an entry: its risk, what it installs and what was verified.
- `qargi discover install ID` asks where it should reach (`user`, `user-role`, `project`, `project-role`) and then uses the existing gates: a skill or an MCP server is imported with its review and your approval of exactly that content, linked at the scope and offered to the cloud agents it reaches (the plan is shown first). A package is added to the role's `apt` list in the project answers; a built-in tool is added to the definitions of the members it reaches. An MCP server from the registry does not list its tools, so you get a draft pack to complete; nothing found online is installed on trust. A skill whose source is a repository URL needs `--online`, whatever its ID, because its import fetches that repository; one in a local directory does not.
- `qargi discover research ID --online` researches one online entry before you import it ([Research on an online entry](#research-on-an-online-entry)).

## Capabilities on demand

A capability is something the agents of a project must be able to do that a plain checkout does not give them. The lead takes it from the need to a closed record in five verbs; none of them installs, links or imports anything by itself, and only you approve what changes the library.

1. `qargi capability need "TEXT" --project P --role R --terms "w1 w2"` records it. The project questionnaire records its answers the same way (`--source init`), and a member's noticed note becomes one with `--from-noticed NOTE`: the note is evidence, and the need is the TEXT you write, then or by the same command later (`capability brief` refuses until it has your words). The terms are typed, at most six words of letters, digits and hyphens: they are the only words research ever sends out, never taken from the text.
2. `qargi capability interpret CAP` lists the candidates in a fixed order: your library, the catalog, the registries (only with `--online`), what you named with `--candidate`, and last the option to author one. Each shows whether every runtime the role uses on the project's surfaces can use it, what each role already has, and its risk.
3. `qargi capability decide CAP --candidate ID --action link|install|import|author|package|agent-tool|decline --why "..."` records your choice, once; the action has to fit the candidate (`capability-action`).
4. The lead carries it out with the gates that exist: `skill|tool link`, `discover install`, an import with its review and plan token, or an authored draft (below). Give `--capability CAP` to the import, the update or `discover install` so that the closure looks at that pack.
5. `qargi capability close CAP` checks every role on every runtime and surface: is the pack linked and not disabled for the role, may that runtime use it, with an approval that matches, and has it been delivered (`yes`, `no` or `unknown`, printed and never a condition). A role on a runtime that cannot use it is refused (`capability-not-met`, naming the runtime) and the capability stays decided until it is fixed and closed again.

`qargi capability list` and `show` read the record, which is a working record in the state directory (`capabilities/PROJECT.jsonl`), not exported. A member cannot run the other verbs or anything with `--online`.

## Research on an online entry

Every verb that asks a registry or index needs `--online`; without it the answer comes from the local cache or the verb refuses (`research-online-needed`). `--dry-run` with `--online` prints what would be requested and fetches nothing. Qargi connects only to the hosts a source lists, over https, to public addresses, with no credential, and within 25 requests, 8 MB and 90 seconds; each request is written to a log. It connects directly and never through a proxy: where a mandatory proxy is the only way out, research fails closed, and says so, and nothing is fetched.

`qargi discover research ID --online` prints a report of signals read from the entry and the public pages of its repository: maintenance, adoption, advisories, licence, whether a secret is needed, and a fixed list of flags (archived, no licence, stale, young, single release, open advisory, look-alike of a pack you have, needs a secret, instruction-shaped text, source unreachable). A page that was not read says `unknown`. There is no score. The report is stored, named by its digest, and a report older than seven days says it is stale.

Text a source wrote is untrusted. The report holds none of it: the text is kept as bounded quotes, and the report shows only their count and, for text that looks like an instruction to an agent, its class and the quote's index. To read the quotes yourself, run `qargi discover research ID --quotes` in your own terminal: it writes them to a private file and prints its path. An agent is never given them. `--research DIGEST` on an import, an update or `discover install` binds the report to the plan; a report of another entry is refused (`research-entry-mismatch`). Research is evidence, never approval.

## Authoring through a member

When no candidate fits, `qargi capability decide CAP --candidate author:new --action author --why "..."` and `qargi capability brief CAP --name NAME --kind skill|tool` print the task for a member: it drafts only under `.qargi-drafts/` and is checked by `qargi skill lint` or `qargi tool lint --draft`, which a member may run. The member pack `skill-authoring` teaches the format. A tool draft starts with no `vault_ids`, no `write_ok` and every policy `always_ask`; you raise them afterwards by an edit and a `seal`, and the review shows the change. After `qargi review apply`, `qargi skill|tool import --from-run RUN --path .qargi-drafts/...` takes the draft from the run you verified, with its own review, plan and approval; the record says it was authored, by which member, runtime and model. A draft is never merged into a branch ([Git-flow](../flow/git-flow.md)).

## Keeping imported packs current

A pack imported from a git repository or a directory records where it came from, the commit and the files as fetched. `qargi packs outdated [PROJECT] --online` is the one command that asks whether an origin has moved on; without `--online` it prints the last answer with its age and what the library itself shows (drift, a pack you changed, an origin that is not confirmed). It never runs by itself: there is no timer or reminder. `qargi skill|tool update NAME` fetches the new commit and shows the files that changed, the review of the new content with what is new marked, and the diff, and applies it only with its plan token and your words; links are kept. A pack you changed needs `--replace-local`, one made before origins were recorded has `origin unknown`, and one brought back by `qargi import` is `restored` (the archive's origin is a hint, never contacted), until `qargi skill|tool update NAME --set-origin URL --ref REF` fetches that tree, compares it with your copy and confirms it, changing no content.

What qargi writes in a checkout, and what each runtime reads there, are in [The checkout rule](local-session.md#the-checkout-rule).
