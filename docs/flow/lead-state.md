# Moving the lead's state

A lead that moves to another seat (another machine, another qargi home, or the sandbox of a managed lead) takes its work with it as one
bundle, `qargi.lead-state/1`, and the new seat takes it in step by step, under a plan the owner approves. Three verbs do it; all three print
one JSON object with `--json`. All three are the lead's: the guard refuses `lead state export` and `lead state import` to a member
(`member-lead-verb`), and `qargi lead` or `lib/lead.sh` through `xargs` with no verb on the line, or with a replacement string (`-I`,
`-i`, `--replace`, or an option the guard cannot read as one) that may stand in the verb, whose verb would come from the input; `qargi`
through `xargs` with no area on the line, or a replacement string that may stand in it, is refused for the same reason. It leaves a
member `lead move-check`, which only reads.

| Verb | Does | Writes |
| --- | --- | --- |
| `qargi lead move-check [--project P]` | says whether a move now would lose anything; exit 1 while it would | nothing |
| `qargi lead state export --out DIR [--project P]` | writes the bundle into DIR | DIR only |
| `qargi lead state import DIR [--repo CLONE]` | verifies the bundle and prints the plan of its import and a plan token | nothing |
| `qargi lead state import DIR [--repo CLONE] --plan TOKEN --approved WORDS` | takes the bundle in as that plan says, step by step | an audit line, the files and refs of the plan, and the record of the import |

## Before the move

`qargi lead move-check` exits 1 and lists, each with the command that clears it, what a move would lose. `--json` prints
`{project, ok, lost: [{kind, what, next}], left_out: [{what, why}]}`; the kinds:

| Kind | What would be lost |
| --- | --- |
| `run` | a local run that is open or not verified (prepared, verified and not applied, applied and not merged) |
| `merge` | a merge in conflict |
| `suite` | a whole-suite run in progress |
| `release` | a release or hotfix whose owner-signed finish is `prepared`, `signed` or `push-attempted`, or an approved cut with steps not done: its approval stays on this seat; or an open request for the owner's signature, `STATE/sign-requests/PROJECT-VERSION-tag/` (next: `qargi release sign-tag VERSION --signature FILE`, with `--hotfix` for a hotfix) or `PROJECT-VERSION-files/` (next: `qargi release sign VERSION --signature FILE`): its signature is taken in on this seat only. A request is open only while the record that verb reads holds it unused (no `used_at`) and unexpired: for the tag, `.request` of the finish's record in `STATE/finish-intent/`, whose state is `prepared`; for the release files, `STATE/release/PROJECT-VERSION.sign-request.json`. A directory with no such record is none; a record that cannot be read is listed as `not checked:`, never passed over |
| `finish` | a `feature finish` that [waits for origin](push-requests.md#the-finish-in-two-halves) |
| `dirty` | uncommitted changes in a work tree of the repository |
| `stash` | a stash |
| `tag` | a tag the project's remote does not hold at that commit |
| `ref` | any other ref (a record ref, say) the remote does not hold at that commit; a bundle carries only branches and pending release refs |
| `remote` | a remote-tracking ref the remote has moved since the last fetch, or a remote that cannot be asked (the remote is asked with `git ls-remote`) |
| `memory` | a directory memory tier, or the backlog file, outside `QARGI_HOME/memory` and the repository |
| `ledger` | the ledger of `qargi gate` outside the state directory (`GATE_LEDGER`), or a place in the ledger that stops the export ([Taking it in](#taking-it-in)): a directory that cannot be listed or is a link, a record that cannot go along, a missing `HEAD` |

A record or request counts for the project when its name is the project's name, a hyphen and a version as `qargi release` takes it
(`MAJOR.MINOR.PATCH`): those of a project whose name continues after a hyphen (`app-web` for `app`) are not the project's.

It exits 0 when nothing would be lost. Either way it then lists what a bundle never carries although it is the seat's state (`left_out`):
the ref journal, the suite queue, the capability, research and provider verification records, the approved `verify.environment`
declaration, the open requests for the owner's signature (`state/sign-requests`), the marshal's fetch stamp, the saved copies of runs, the scrub marks, the roles, methodologies and profiles of the machine,
the secret-scan allowlists and the check-record trust set, the instance and agent registries. The new seat makes its own, or the owner
copies one by hand. It lists too, each by its path, a log of the gate's ledger that no record names (`NNNN.log` of a run that is still going or
was killed, or of an aborted or interrupted run: only the record `NNNN+1` of its run could name it): an export leaves it out and names it, so one
stray log never takes the honest ledger around it out of a bundle. An export is not refused while something would be lost; it says so in one
line on standard error. There are two exceptions. `finish`: a merge may land at origin while its record is under way, so the export is refused
(`finish-request-waits`). And `ledger`, when a record of `qargi gate` could stay behind unseen, as [below](#taking-it-in).

## The bundle

`qargi lead state export --out DIR` writes into DIR, which must be new or empty and lie outside every repository and the qargi directories
(the rule of `marshal handoff --write`; `lead-state-out-invalid` otherwise). It reads and changes nothing else, and it may be repeated: two
exports of the same state list the same files with the same digests.

    manifest.json   the document of the kind qargi-lead-state (qargi help json qargi-lead-state), written last
    handoff.json    the note of qargi marshal handoff, with --json, and as text in handoff.md
    config/         the project's answers and the pack and provider libraries (no medium or generator, no transaction file)
    records/        the marshal's signers, switch and accepted marks and its local records; the cut, intent and receipt
                    records of the releases; the history of the whole-suite runs; the ledger of qargi gate (no lock, append.lock
                    or dot file, and no log that no record names)
    memory/         the directory memory tiers of the answers below QARGI_HOME/memory (no dot file), and a backlog file there
    repo.bundle     a git bundle of the local branches (and pending release refs) the project's remote does not hold at the same commit

Every path is relative to one of three roots, `QARGI_HOME`, `REPO` and `WORK`, so the bundle resolves inside any sandbox that sets the three.
Each file has an entry `{path, sha256, bytes, class, root, rel}`, and a file of the pack library its `mode` (`0700` for an executable file,
`0600` otherwise, which the import keeps): `rel` below `config/` or `state/` resolves through `QARGI_CONF` and `QARGI_STATE`, as every verb
resolves them.

The answers are written in their portable form:

- a path answer (`repo.path`, `memory.tiers.project|shared|system|repo.path`, `backlog.file`, `backlog.archive`) is stated as `${REPO}`,
  `${WORK}` or `${QARGI_HOME}` where it names those places; one an import would refuse is refused (`lead-state-unportable`), by the one
  rule of both sides (`path_answer_ok`): a `..` component anywhere, an absolute repo tier path, and an absolute path that is not below
  `QARGI_HOME/memory` or the repository, by its written form and its real path; a relative one travels as it is;
- any other answer, a command line for one, is the project's own and travels as written (`make -C /dev/null check` included); where it
  names a root, that root becomes its placeholder. `placeholders` lists every string the export wrote a placeholder into, and an import
  expands those and no other, so a literal `${REPO}` the project wrote in a command stays literal. An answer that holds both a root and a
  literal placeholder is refused, since an import could not tell them apart; one that still names a path of the machine (the home
  directory, the tool) is refused too;
- left out, each named under `left_out`: the seat marker `marshal.seat` (only the broker writes it, lead-seat R16), the push grant
  `lead.push` (a managed lead holds no push key, R101), a value whose key names a secret (token, secret, password, authorization,
  credential: the rule of `qargi export`'s scrub) and the user information of a URL.

The records, the history and the ledger are copied byte for byte: a signed record must still verify. They are facts and may name paths, the
host and the user of the seat that made them; `left_out` says so in every manifest. No absolute path, host name or OS user appears in the
manifest, the note or the answers. A symbolic link, a special file, a file over the size limit, a medium or a generator, a dot file of a
memory tier and the state a bundle does not carry are named under `left_out`.

`refs` lists every local branch and pending release ref that the project's remote (the one whose URL is the answer `repo.url`, else `origin`)
does not hold by the same name at the same commit. The export asks the remote with `git ls-remote` and builds `repo.bundle` against the
commits it advertises: `remote` names the remote, says it was asked (`verified`), and lists the bundle's `prerequisites`, the commits it
needs and does not hold. When the remote cannot be asked, its remote-tracking refs stand in, `verified` is false, and `left_out` and a line
on standard error say so. `bundled` says whether `repo.bundle` carries a ref; a branch whose commit the remote already holds needs no
bundle. `repo.bundle` is hashed as a stream, whatever its size.

Before the bundle is complete, its files pass the secret scan (`lib/secret_scan.py`, gitleaks with qargi's rules and an empty allowlist).
A finding, or a scan that did not run, refuses the export (`lead-state-secret`) and removes everything it wrote; the verdict line names the
rule, the file and the line, never the secret. A plan token (twelve hex digits of a sha256) is no secret, but under a key named `token`
it can read as one, so the scan reads the release records with the token of each field that holds one masked, by its exact place: a
cut record's `token`, `start_token` and the `own_plan` of each done step, a finish intent's `ctx.prep_token` (the owner's receipt holds
none). A record is masked only when one of the layouts qargi writes (jq's, compact or one space) gives back its exact bytes from the
parsed object; any other record (another layout, a key given twice, whose first value a parse drops) is scanned as it is, unmasked, so a
masked view never hides a byte. Every other byte is scanned, the same value in any other field included, and the records travel byte for
byte: their own bytes are written once the scan has passed.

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
| the runs and their registry | finished or verified first (`move-check`) |

What `left_out` names is not in the bundle either. For the [sign-off](git-flow.md#the-sign-off-of-a-feature) of a feature that is the record of an open review and each
report kept beside the history, with its commit and its verdict, and the text of each review, by its file name: a sign-off counts on the seat that made it, so the new seat reviews the head again.

## Taking it in

The manifest is not signed: its digests prove only that the bundle agrees with itself. So an import is a planned verb, under the rules of
`qargi import`: nothing that carries authority comes in unless this seat holds it already, and the owner reads the plan and approves it.

`qargi lead state import DIR` without `--plan` verifies the bundle, writes nothing, and prints the plan and its token (`--json`: the plan
object every gated verb prints, `{verb, plan, token, apply, exit}`). The plan names the bundle's digest, who exported it and when, the
repository it imports into, and for each step what each file does: written (none is there), merged, already there, kept (this seat's file
differs; it is never written over) or withheld. Text the bundle chose (a name, a path, a link, a signer line, an answer) never starts a line
of its own or reorders one: every line of the plan and of the report is printed without control characters (a newline, a carriage return,
a tab, C1), format characters (the bidi controls, zero-width and tag characters) and line or paragraph separators, and the command a withheld
signer line or switch gives to paste quotes every value the bundle chose as one word of the shell (`shlex.quote`). It shows every item that
carries authority:

| Item | In the plan | Taken in |
| --- | --- | --- |
| a signer line of `state/marshal/P.signers` | each line | withheld unless this seat holds the same file; trust it here with `qargi marshal signers add` |
| the marshal switch `P.enabled` | its remote and integrity | withheld unless the same; make it here with `qargi marshal enable` |
| the accepted marks | their number | withheld unless the same; this seat accepts the shared records again under its own signers |
| a link of `config/packs/links.json` | each link to add | merged: this seat's links stay, the bundle's that it lacks are added |
| the approval of a skill or tool record | each one | withheld (no `sha256`) unless this seat's record has the same; approve it here with `qargi skill\|tool seal` |
| the seal of a provider pack | each one | the record comes in unsealed unless this seat's is sealed with the same hash; `qargi provider seal` |
| a file added to a pack this seat holds approved or sealed (a skill's or a provider pack's directory, a tool's file) | each one, as `left out` | never written into what was approved: add it by hand and approve or seal the pack again |
| an acceptance of `config/packs/accepted.json` | their number | withheld unless this seat holds the same; `qargi skill accept` |
| the origin of a pack record | their number | marked restored, as `qargi import` does |
| an owner answer (`owner`, `grants`, `release.tag_sign`) or a gated answer | each key | this seat's value stays (or none), the bundle's is not taken |
| a push answer (`branches.push_features`, `branches.push_develop`, `branches.develop_deploys`: what the flow pushes to origin without the owner being asked) | each key whose value in the bundle is not this seat's, as `held: PATH (a push answer: ...)` | this seat's value stays (or none), the bundle's is not taken, also where the bundle lacks the key: only `qargi project set` changes it, a widening with a plan token and the owner's words, so a new seat gets no grant from a bundle |
| an answer of the attribution rule (`review.trailer_policy`, `review.reject_trailers`, `repo.long_lived`, `upstream`) while the rule is on at this seat | each key held, as `held: PATH (the attribution rule is on here: ...)` | this seat's value stays: the two `review` answers always, the other two where the bundle's would keep a branch's commits from being read; where the rule is off here the bundle's are added as any other |
| a check of the project (`test_command`, `gates`, `release.test_command`, `task_check.sandbox`) when the project is stored at this seat | each key whose value in the bundle is not this seat's, as `held: PATH (a check of the project: ...)` | this seat's value stays (or none): only `qargi project set` and `unset` change it, with a plan token and the owner's words; a seat that does not hold the project takes the bundle's, as its first set-up |
| the seat marker `marshal.seat` | when the bundle holds one | never taken |
| the push grant `lead.push` (every push answer below it), a value whose key names a secret, the user information of a URL | each one, as `dropped` | never taken: the import applies the rule of the export to the bundle's answers (one function for both), so a crafted bundle cannot bring them either |
| an answer the guard keeps from a member (`lib/guard.py` `member_kept_answer`, the one predicate by which `qargi project set` refuses a member: the answers a lead executes, `test_command`, `gates`, `env`, `release`, `upstream`, `site`, `backlog`, `ci`, `methodology_accepted`, `verify`, `render`; the scrub and identity answers `review.*` and `git.*`; `repo.long_lived`; `runs.*`, `packs.*`, `models.*`, `profiles.NAME.runtime` and `roles.ROLE.tools`) and a path answer (`memory.tiers.NAME.path` of every tier, `backlog.file`, `backlog.archive`) | each one the import adds or changes, as `guarded answer` or `path answer`, with its whole value (a character a line never shows written as an escape), with no cap, on a fresh seat and a used one | as the merge says: this seat's value stays, the bundle's is added where this seat has none |
| any other answer | each one the import adds, by its dotted name, with no cap | added where this seat has none |
| the project id | | a bundle whose id differs from this seat's is refused (`project-id-change`), one another project holds too (`project-id-taken`) |

`qargi lead state import DIR --plan TOKEN --approved WORDS` takes the import's own lock, the answers' import lock and the project's lock
(`lib/answers_lock.py`) and, when the library is written, the library's lock, then makes the plan again: a different token is refused
(`plan-stale`; `--approved` without `--plan` is `plan-missing`). It writes the audit line `lead-state-import` with the bundle's digest, the
plan token and the owner's words first, before anything of the bundle enters the repository; then it removes what a killed import left (the
temporary files `NAME.qargi-import.PID` next to the files of the plan and `import-DIGEST.json.PID.tmp` of its record, each named, and the refs
of its fetch namespace), fetches the bundle, checks the refs again with every commit present, and only then writes.

Before anything is written, the plan checks:

- the manifest against its kind, a manifest that carries a plan or a token, and placeholders anywhere but the answers and the switch
  (`lead-state-manifest-invalid`);
- that the repository it imports into holds the bundle's root commit as a commit without parents (`lead-state-project-mismatch`); the
  repository is `--repo CLONE`, else the answer `repo.path` of the project on this seat, else the repository around the current directory;
- that neither DIR, the repository, nor the state or configuration directory is a member run's (`lead-state-member-run`);
- every file of DIR: listed in the manifest, a regular file and no link, with its length and sha256 (`lead-state-entry-refused`,
  `lead-state-digest-mismatch`); the bytes are checked again right before they are written;
- every target: one of the places its class may write (the answers of the project, the pack library, the project's marshal and release
  records, its history and the gate's ledger, a memory tier below `QARGI_HOME/memory`; never a credentials directory, another project's
  memory or a dot directory), with no link on the way; an executable mode only in the library (`lead-state-entry-refused`);
- the notes of the memory tiers: they go only where this seat's stored answers place a tier, never where the bundle's answers point one: the
  project tier (where the answers place it, else its default place), the shared and system tiers only where the answers place them, and the
  backlog file they name there; a fresh seat, or one whose answers place no tier, takes notes into its project tier alone. A note no tier of
  this seat holds is left out, named in the plan (`left out`) and in the record (`import.left_out`); a target outside the project tier is
  named in the plan by its path. On a fresh seat whose bundle places the project tier elsewhere than its default place, one more line of
  the plan says how many of its notes are left out, why, and where in the bundle to copy them from by hand once the answers are stored;
- the marshal's local records (`state/features/P-NAME.json`): each one must be a record by the store's own rules (`lib/marshal_store.py`
  `local_r2` and `sane`: record 2, a lead with an instance and no user or host, a known status; a feature name), since the marshal's record
  has no kind of `lib/kinds`; the plan names each record with its lead id and status as the bundle has them and what it does (`record NAME (lead ID, status
  STATUS): write`), and one that is not a record is left out
  and named. A record whose lead is this seat's lead (the lead id, `QARGI_LEAD` or the instance id, or the instance id) comes in without its
  lead and lease (`lead` null, no `renewed_at`): an import never makes this seat the lead of a feature;
- the ledger of `qargi gate` comes in whole or not at all, since it is one chain under its `HEAD` and a part of it stops the gate: its
  records, the logs and `HEAD` are written as one directory (staged beside it and renamed into place, so no partial ledger can
  result) only when this seat holds no ledger (no `STATE/check-records/check-record-2`, or one that holds no file but locks (`lock`, `append.lock`), which the import takes, each with an exclusive
  flock that does not wait, and removes before it renames the ledger into place: a lock that another process holds, a gate run say, is a
  conflict (`lead-state-conflict`) and nothing is removed; only a lock whose descriptor the import holds, still the file it holds (its
  device and inode), is unlinked, and a lock, file or directory that appears or is replaced after the locks were taken is a conflict too,
  left as it is; a gate run that opened a lock before the import unlinked it sees after its flock that the path no longer names its file,
  and opens it again; and no `GATE_LEDGER` elsewhere) and the
  whole ledger verifies: every key directory holds only records and logs, and every record verifies as the gate verifies a key
  directory (`lib/check_record.py` `verify_keydir`: its form, its chain, the profile and env it names and its signature) against
  `CHECK_RECORD_TRUST`, else the `.check-record/` of the record key's base commit, which counts only when this repository held it before the
  bundle was fetched: a ref the bundle does not name reaches it (a commit the bundle brought is never trusted, even once the bundle's ref is
  here); each log `NNNN.log` is the one the `log` field of its key's record `NNNN+1` names, by sha256 and length (a log no record names is
  no part of the ledger: an export leaves it out and names it, and a bundle that carries one was not made by an export, so its whole ledger is
  left out); then the chain of the whole ledger and its `HEAD` pass the gate's audit. The plan names each record (`ledger record ...`). Otherwise
  the whole ledger is left out with one line of the plan that says why and points at `qargi lead move-check` and [the gate](gate.md#the-ledger),
  whose own means move and verify a ledger; when this seat holds one, the line says what it holds (its directory, the number of records, `HEAD`,
  other files). A ledger whose key has a base commit that only the refs the bundle brings reach is left out whole
  too, since without `CHECK_RECORD_TRUST` no trust set is read from a commit the bundle brought: name the directory of the trust set in
  `CHECK_RECORD_TRUST` and the ledger is verified against it, whatever the base commit, or fetch the base commit from the remote first, so
  this repository holds it before the bundle is fetched, and plan again. A file outside the layout of the ledger, and the lock of a key
  directory, are left out and named on their own;
- the files of version 1 beside the ledger (`check-records/check-record-1`, see [Records of version 1](gate.md#records-of-version-1)) come in one
  by one, whether the ledger comes in or not. Nothing here can verify them, and the plan says so with their number. They can only refuse a key,
  since the gate goes by their names, so leaving one out could hide a fail. A file this seat has under the same name stays as it is. Where
  `GATE_LEDGER` names a ledger elsewhere, the plan says that you have to copy `check-record-1` there before the next gate run.
  For this directory and for the ledger itself (`check-record-2`), the export stops, makes no bundle and names the place when a directory there
  cannot be listed or is a link, or when a record or the ledger's `HEAD` cannot go along (a link, a file that cannot be read or is too large). It
  also stops when `STATE/check-records` cannot be listed or is a link to nothing, when it or a ledger directory in it is a regular file, and
  when the ledger has records but no `HEAD`. Do not delete a record: make it readable, or put the file or directory itself in the place of the
  link. What is no record can be moved away.
  `qargi lead move-check` names the first such place too;
- the history: each line must be an entry of the kind `qargi-history-entry` of this project; any other line is left out and named by its
  number. An entry with the mark of a sign-off (`signoff`, [the sign-off of a feature](git-flow.md#the-sign-off-of-a-feature)) comes in
  without the mark and is named too: a sign-off counts on the seat that made it, unless this seat holds the very line already;
- the path answers (`memory.tiers.*.path`, `backlog.file`, `backlog.archive`): one with a `..` component anywhere, a repo tier path that is
  absolute, and an absolute one that is not below `QARGI_HOME/memory` or the repository imported into, by its written form and by its real
  path (a link out of them does not count), are refused (`lead-state-entry-refused`, `answer-path`); a relative one names a place in the
  repository; `repo.path` is the repository imported into, whatever the bundle says, and stored answers that name another repository are
  refused (`lead-state-conflict`);
- the pack library by the rules of `qargi import` (`lib/transfer.py`): a skill or tool name another kind holds on this seat or in the bundle,
  a pack record or `accepted.json` the import cannot read, and a library that cannot be locked at one published generation are refused
  (`lead-state-library-refused`, with `name-clash`, `record-invalid`, `acceptances-invalid` or `lock`, after the rule's own message): a
  stop of those rules is always a refusal of this class, never another exit, and what the rules wrote on standard error is printed, cleaned,
  however their call ends;
- `repo.bundle`, with `git bundle verify`, its heads exactly the bundled refs and its prerequisites the ones the manifest lists, each a
  commit of the repository (`lead-state-bundle-invalid`);
- every ref: one at a commit that is not an ancestor of the bundle's, one checked out in a work tree, and a branch the bundle's commit would
  make unrelated to the remote-tracking branch of its name are refused (`lead-state-conflict`, naming the ref).

Then it runs the steps in order and records each completed step in its own record, `STATE/lead-state/import-DIGEST.json` (the manifest with
the step marked done and when, the plans applied, and what was kept and withheld). An interrupted import continues with the first step not
done, under a new plan (the record changed, so the old token is stale), and never redoes a done one; a completed import changes nothing when
it is run again. A member's guard refuses a write below `STATE/lead-state/` (its records, its lock and the archived release records): a
step marked done there is a step the next import skips. Each step's rule:

| Rule | Steps | What is there already |
| --- | --- | --- |
| fast-forward | repo | a ref is created; one at the same commit is left; one at an ancestor is moved forward unless a work tree has it checked out; anything else is refused |
| merge | answers, library | the answers: this seat's values stay, the ones it lacks are added, the held keys keep this seat's value; `links.json`: the links it lacks are added; any other file of the library as create, with the approvals, seals and acceptances withheld |
| withhold | marshal | nothing is written unless this seat holds the same file; the plan shows each item with the owner verb that makes it here |
| create | records, memory | a file is written where none is; an identical one is left; a different one is kept and named in the record; a note outside this seat's tiers is left out and named |
| archive | release | the cut, intent and receipt records go below `STATE/lead-state/imported/DIGEST/`, where no release verb reads them: no cut, approval or finish carries over |
| extend | checks | the history gets the lines this seat lacks, appended in the bundle's order under the history's lock; the gate's ledger whole, where this seat holds none, or not at all |
| report | handoff | nothing is written |

The refs of `repo.bundle` are fetched into a namespace of their own (`refs/qargi-import/`, removed again, and removed at the start of every
import, so one a killed import left does not stay) by exact refs, with hooks off, only the file transport, objects checked, no checkout, no
filter and no submodule, and nothing is taken into the clone's configuration, attributes, hooks or alternates. A ref is moved with
`git update-ref` against the value it had. Nothing in the bundle is executed.

The last step prints what the new session believes: the repository's HEAD, the feature branches, who exported the bundle and when, what was
withheld and kept, and what never carried over. Check it as [qargi-session](../../skills/qargi-session/SKILL.md) says, against `handoff.md` of
the bundle, before the session acts. Who leads after a move is the owner's takeover (`qargi marshal takeover`, with a plan token and the
owner's words): the marshal's succession needs the same instance and work tree, and a moved seat has neither.

## Exit status

| Verb | 0 | 1 | 2 | 70 |
| --- | --- | --- | --- | --- |
| `lead move-check` | nothing would be lost | something would be lost | usage, or a project that is not stored | |
| `lead state export` | the bundle is written | refused (the contract line of the refusal first) or failed; nothing is left in DIR | usage, or a project that is not stored | a defect: nothing is written |
| `lead state import` | planned, or every step done | refused or failed; the steps done so far stay recorded | usage | a defect |
