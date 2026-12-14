# Moving the lead's state

A lead that moves to another seat (another machine, another qargi home, or the sandbox of a managed lead) takes its work with it as one
bundle, `qargi.lead-state/1`, and the new seat takes it in step by step. Three verbs do it; all three print one JSON object with `--json`.

| Verb | Does | Writes |
| --- | --- | --- |
| `qargi lead migrate-check [--project P]` | says whether a move now would lose anything; exit 1 while it would | nothing |
| `qargi lead state export --out DIR [--project P]` | writes the bundle into DIR | DIR only |
| `qargi lead state import DIR [--repo CLONE]` | verifies the bundle, then takes it in, step by step | the files and refs the manifest lists, and the record of the import |

## Before the move

`qargi lead migrate-check` exits 1 and lists, each with the command that clears it, what a move would lose: a local run that is open or not
verified (prepared, verified and not applied, applied and not merged), a merge in conflict, a whole-suite run in progress, and a release or
hotfix whose owner-signed finish is `prepared`, `signed` or `push-attempted`. It exits 0 when nothing would be lost. `--json` prints
`{project, ok, lost: [{kind, what, next}]}`, `kind` being `run`, `merge`, `suite` or `release`. An export is not refused while something
would be lost; it says so in one line on standard error.

## The bundle

`qargi lead state export --out DIR` writes into DIR, which must be new or empty and lie outside every repository and the qargi directories
(the rule of `marshal handoff --write`; `lead-state-out-invalid` otherwise). It reads and changes nothing else, and it may be repeated: two
exports of the same state list the same files with the same digests.

    manifest.json   the document of the kind qargi-lead-state (qargi help json qargi-lead-state), written last
    handoff.json    the note of qargi marshal handoff, with --json, and as text in handoff.md
    config/         the project's answers and the pack and provider libraries (their approvals included)
    records/        the marshal's local records, signers and accepted marks; the cut, intent and receipt records of the
                    releases; the history of the whole-suite runs; the ledger of qargi gate
    memory/         the directory memory tiers of the answers below QARGI_HOME/memory, and a backlog file there
    repo.bundle     a git bundle of the local branches (and pending release refs) the remote-tracking refs do not hold

Every path is relative to one of three roots, `QARGI_HOME`, `REPO` and `WORK`, so the bundle resolves inside any sandbox that sets the three;
no absolute path, host name or OS user appears in the manifest, the note or the answers. Each file has an entry `{path, sha256, bytes,
class, root, rel}`: `rel` below `config/` or `state/` resolves through `QARGI_CONF` and `QARGI_STATE`, as every verb resolves them. The
answers say `${REPO}`, `${WORK}` and `${QARGI_HOME}` where they named those places, and an answer that names an absolute path outside the
three roots is refused (`lead-state-unportable`). The records are copied byte for byte: a signed record must still verify, and a fact may
name a path of the machine it was made on. A symbolic link is never copied; it is named under `left_out` with what else was not copied.

`refs` lists every local branch that no remote-tracking ref holds by the same name at the same commit, and the pending release refs.
`bundled` says whether `repo.bundle` carries it; a branch whose commit the remote already holds (a local name for it) needs no bundle, and
the import makes it from the commit the clone has.

### Never copied

A managed lead holds no push key and no hosting token ([lead seat](../reference/lead-seat.md), R101), so the bundle carries no credential of
any kind. `not_copied` repeats this list in every manifest.

| State | Why |
| --- | --- |
| the instance id, `state/marshal/instance.json` | bound to the machine and the user: a copy reads `moved`; the new seat makes its own |
| keys and tokens, `config/credentials/` and `state/credentials/` | new keys on the new seat; its signers line is an owner act and a grant is issued again |
| plans and tokens, `state/plans/` | a plan token never carries over |
| grants and their use ledger, `state/grants/` | bound to the instance and the key; the ledger stays for the owner's review |
| the audit log, `state/audit.log` | it stays with the instance; the manifest holds its sha256 and length (`audit`) |
| the handoff stamp and the env state, `state/handoff/`, `state/env/` | regenerated; the conversation does not transfer |
| the runs and their registry | finished or verified first (`migrate-check`) |

No approval transfers either: a cut record or an intent record is copied as a fact, and the approval in it names the lead that gave it.

## Taking it in

`qargi lead state import DIR` treats the bundle as data. Before it writes anything it checks:

- the manifest against its kind (`lead-state-manifest-invalid`);
- that the repository it imports into holds the bundle's root commit as a commit without parents (`lead-state-project-mismatch`); the
  repository is `--repo CLONE`, else the answer `repo.path` of the project on this seat, else the repository around the current directory;
- every file of DIR: listed in the manifest, a regular file and no link, with its length and sha256 (`lead-state-entry-refused`,
  `lead-state-digest-mismatch`);
- every target: one of the places its class may write (the answers of the project, the pack library, the project's marshal and release
  records, its history and the gate's ledger, the memory below `QARGI_HOME/memory`; never a credentials directory), with no link on the way
  (`lead-state-entry-refused`);
- `repo.bundle`, with `git bundle verify`, and that its heads are exactly the bundled refs (`lead-state-bundle-invalid`);
- every conflict: a different file where a file goes, a ref at a commit that is not an ancestor of the bundle's, or a branch checked out in
  a work tree (`lead-state-conflict`, naming the path or the ref).

Then it runs the steps in order, `repo`, `answers`, `library`, `marshal`, `records`, `release`, `checks`, `memory` and `handoff`, and records
each completed step in its own record, `STATE/lead-state/import-DIGEST.json` (the manifest with the step marked done and when). An
interrupted import, run again, continues with the first step not done and never redoes a done one; a completed import changes nothing
when it is run again. Each step's rule:

| Rule | Steps | What is there already |
| --- | --- | --- |
| fast-forward | repo | a ref is created; one at the same commit is left; one at an ancestor is moved forward unless a work tree has it checked out; anything else is refused |
| create | answers, library, marshal, records, release, memory | a file is written where none is; an identical one is left (the answers compared as JSON); a different one is refused |
| extend | checks | as create, and an append-only log that the bundle's extends is extended |
| report | handoff | nothing is written |

The refs of `repo.bundle` are fetched into a namespace of their own (`refs/qargi-import/`, removed again) by exact refs, with hooks off,
only the file transport, objects checked, no checkout, no filter and no submodule, and nothing is taken into the clone's configuration,
attributes, hooks or alternates. Nothing in the bundle is executed. The answers get this seat's roots in place of `${REPO}`, `${WORK}` and
`${QARGI_HOME}`.

The last step prints what the new session believes: the repository's HEAD, the feature branches, who exported the bundle and when, and what
never carried over. Check it as [qargi-session](../../skills/qargi-session/SKILL.md) says, against `handoff.md` of the bundle, before the
session acts. Who leads after a move is the owner's takeover (`qargi marshal takeover`, with a plan token and the owner's words): the
marshal's succession needs the same instance and work tree, and a moved seat has neither.

## Exit status

| Verb | 0 | 1 | 2 | 70 |
| --- | --- | --- | --- | --- |
| `lead migrate-check` | nothing would be lost | something would be lost | usage, or a project that is not stored | |
| `lead state export` | the bundle is written | refused (the contract line of the refusal first) or failed; nothing is left in DIR | usage, or a project that is not stored | a defect: nothing is written |
| `lead state import` | every step done | refused or failed; the steps done so far stay recorded | usage | a defect |
