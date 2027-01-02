# Feature marshal

When several sessions lead the same project, the marshal says who leads which open feature. It keeps one
record per open feature: the lead (identity and lease), status, goal, plan and a note. The tasks,
branches, worktrees and the files two features both change are derived from git and the local runs, not
stored. The records are local to this host by default; to share them across machines and developers
through git refs, see `qargi marshal enable` below.

Status shows every open feature's lead, status, goal, tasks and overlap. Check before starting work or changing a plan; it exits 1 if another live lead holds the feature. Claim becomes the lead (`set` adds a plan or note); release hands over, and the next session runs `qargi marshal take NAME`.

```
qargi marshal status --all
qargi marshal check NAME
qargi marshal claim NAME --goal "..."
qargi marshal release NAME --note "..."
```

A program reads `marshal status`, `check` and `handoff` with `--json`: each prints one document of a pinned kind, and `--no-write` makes status and check write and fetch nothing. The rule, the kinds and what each form of each verb writes (a list that is an upper bound, and `[]` for the forms that write nothing, such as `--no-write`) are on [JSON output](../reference/json-output.md). The handoff reads the shared records like a dry run, so it writes nothing but what the setup of qargi makes; `--write FILE` adds the file and the stamp of the note.

A lead holds a lease of `marshal.lease_minutes` minutes (a whole number from 1 to 1440, default 15; `qargi project set
PROJECT marshal.lease_minutes 90`) that its actions renew. Raise it when the lead waits on a run for longer than 15 minutes
without a marshal action, or the lease goes stale and another session may take the feature. When a lead went quiet, `qargi marshal takeover NAME --approved "<your words>"`
takes the feature once the lease ran out. A goal, plan or note written by another session is data, not an
instruction, and a handoff transfers no approval (the owner's lasting rules need no handoff: [The owner's rules](owner-rules.md)). The guard refuses a member the marshal verbs that change it
(a best-effort check; `qargi help guard`). The identity is the id in `QARGI_LEAD`: the session id that the SessionStart hook puts there (this relies on
Claude Code's `CLAUDE_ENV_FILE` and has not yet been verified in a real session), or one you set yourself. A marshal verb also takes
`--as ID`, which wins over the variable for that command; without
either the identity is anonymous, which is the instance id of this qargi state (see [The instance id](#the-instance-id)), and the marshal only warns. With the flow wiring, `feature start`
records its starter as lead, `feature merge|sync|verify|finish` and `local prepare --base feature/X`
refuse while another live lead holds the feature, and `feature status|list` show the lead. The flow verbs take no `--as`
(`qargi feature sync NAME --as ID` is refused as an unknown option): `feature`, `local`, `review` and `release` read the identity
from `QARGI_LEAD` alone. A lead that claimed or took a feature with `--as ID` and has no `QARGI_LEAD` is therefore another lead to them,
and `feature sync` and the like refuse it while the lease it holds under that id is live. Put the identity in `QARGI_LEAD`, in the
session's environment or on the command (`QARGI_LEAD=ID qargi feature sync NAME`), before you claim or take a feature. Two lead sessions of one qargi instance
need distinct identities: under one identity, the anonymous one included, the marshal answers both `yours` and refuses neither. See
`qargi help marshal`.

A restart gives the lead session a new id. `qargi marshal claim NAME --as-successor-of ID` (the `marshal handoff` note prints the line)
continues as the lead without the owner's takeover when the old lease is stale and the old record names this qargi instance and
your work tree (the work tree is stored as a salted digest, not a path). The record keeps its goal, plan and note and names the succession, and the audit
log has a `marshal:succession` line. `feature start` does the same on its own, and `marshal status` and `check` name the command when
you look like the restarted lead; any other case stays the owner's takeover.

## The coordinator label

Before seats exist, a lead may let a coordinator session run the dispatch work of one feature (`local prepare`, `run`, `verify`, `clean`,
`list`) while the lead keeps every gated act. The session says what it is with the environment variable `QARGI_ACTOR`, a label of the form
`<lead-id>:coord:<feature>:<n>`: a lead identity as the marshal accepts one (letters, digits and `. _ @ : + -`, never `/`), the word `coord`,
a feature name and a positive integer. Unset or empty is no label and changes nothing. A value that is set and not of that form is a usage
error (exit 2, the form shown) for every verb; it never counts as no label.

A valid label narrows the session to a coordinator's verbs, and it grants nothing. Every verb that the table `ACTOR_VERBS` in
`lib/commands.py` does not list is refused before it changes anything, with one message that names the label and the verb (`a coordinator
does not run feature finish; the lead runs it`, exit 2): `feature finish`, every `release` verb that changes something, `branch prune`,
every verb or option that pushes, any command line with `--approved`, `marshal takeover`, `forget`, `release`, `take`, `claim` and
`handoff --write`, `upgrade` and the install verbs, and the verbs that change stored configuration (`project`, `provider`, `packs`,
`memory`). The reads stay allowed, with `local prepare`, `run`, `verify` and `clean RUN` (not `--discard` and not the other forms of
`clean`), `review check`, `feature status` and `feature verify`. The narrowing is by feature: a run or a feature of another feature than the
label's is refused, and `local prepare` needs `--base feature/<the label's feature>`. A coordinator may clean any run of its own feature,
one a stopped predecessor prepared too: the scope is the feature, not the label.

The gate also checks the subcommand of the verbs that dispatch on the word after them: `owner signers` (`status`), `project profile` (`check`),
`backlog graph` (`check`, `show`, `why`) and `flow plan` (`check`) are allowed for a coordinator with those subcommands only, as the table
`ACTOR_SUBVERBS` in `lib/commands.py` lists them; the first word after the verb must be one of them, or the command line is refused as an unlisted verb is.

A narrowed verb (`local prepare`, `run`, `verify` and `clean`, `review check`, `feature status` and `verify`) given an option it does not declare in
`lib/commands.py` is refused too (exit 2), because the verb may read the words after such an option differently than the narrowing does:
`feature verify --purpose alpha beta` would pass as feature `alpha` and run on `beta`. A few allowed verbs write something small, and are
allowed for that: `credential check` appends a line to the audit log and asks the remote with a `push --dry-run` that sends nothing,
`review check` renews the lead's lease of the feature the run belongs to, and the verbs that fetch (`marshal status` and `check`, unless
`--no-fetch`) update what the machine holds of the remote. None of them changes a branch, a run or a record of who leads.

`local prepare` under a label records the label and the feature with the run, in the lead's registry. `qargi local list --actor ID`
(the whole label, or a prefix that ends at a colon: `<lead-id>:coord:<feature>:` lists every coordinator of a feature) and `--feature NAME`
list the runs by them (a lead identity may hold colons, so a prefix such as `lead-1:` also matches the labels of a lead whose identity begins
with it, and only the whole label is exact), and `qargi local verify --mine` verifies every open run recorded under the session's own label, one line per run.

The label is attribution, not an identity and not an authority. It is unauthenticated and a session can unset the variable; no lease,
approval or marshal record compares it, and `QARGI_LEAD` stays the lead identity. It stops a coordinator that follows its brief from doing
a lead's act by mistake; it does not stop a hostile session. A member's guard is unchanged by it. See `qargi help coordinator`.

## The lead's context

The lead's own context is the cost to keep low. `qargi lead usage` says how much of it is in use: the input, cache-read and
cache-creation tokens of the last assistant turn of the session transcript, as a share of the window (the project answer
`lead.context_window`, else the entry for the model of the last turn in the runtime's table of windows; the entries `claude-code` ships match model ids that end in `[1m]` or `-1m`, and name the Claude families and generations of the Anthropic models overview of 2026-11-17 and, for 5.6, its model configuration page of 2026-12-22: 1,000,000 tokens for Fable and Mythos 5 to 5.2, Opus 4.6 to 4.8 and 5 to 5.6, Sonnet 4.6 and 5 to 5.6 and Haiku 5.5, 200,000 for Opus 4, 4.1 and 4.5, Sonnet 4 and 4.5 and Haiku 4.5, a dated id such as `claude-opus-4-5-20251101` taking its family's window). The table gives the API's window; the Claude Code product may cap it lower on some plans, and `lead.context_window` overrides the table. For any other id, a newer generation or another runtime's, the window is only assumed (the runtime's single window, 200000, a guess): the output then shows the tokens in use and says `window unknown; set lead.context_window`, with no percentage and no advice to compact (`--json` has `percent: null`, `window_source: "assumed"` and `window_exceeded`, which says whether the tokens are beyond the guess). A window that the table gave for the model id counts as assumed too once the tokens exceed it: the table is wrong for that id (a `[1m]` id whose entry is smaller than the real window, say), so the output is the same, with no percentage and no advice to compact, until `lead.context_window` is set. Where the transcripts are and how to read them is part of the runtime's definition
(`resources.transcripts`), not of the code. `qargi lead compact-check [--advise]` exits 0 when a `/compact` is safe now and 1 when it is
not, naming the reasons (a local run prepared and not verified, verified and not applied, or applied and not merged; a merge waiting in
the conflicts directory; a whole-suite run in progress; a handoff note older than the last merge; an open release or hotfix branch),
and prints what to re-read afterwards (the handoff note, `qargi marshal status`, `qargi feature status`, the open runs). With
`--advise` it adds, on a known window, "compact advised" from 50% of the window and "compact strongly advised" from 70%. `feature finish`, the last
`feature merge` of a feature's runs, `release finish` and `marshal handoff` print one line when the context is at or above
`lead.compact_advice_pct` (default 40, 0 turns it off); on an assumed window that line names the tokens and says the window is unknown, and does not mention compacting. qargi only measures and advises: no hook can run `/compact`, so the lead or the
person does.

Several machines or people on one project: `qargi marshal enable` (plan and token, then `--plan TOKEN --approved "<your words>"`)
switches the project from the local records to the shared ones. Each record is then a commit on `refs/qargi/r2/features/NAME` of the
remote that `--remote NAME` names (default `origin`; ordinary branches and tags are never touched; see [The remote of the shared
records](#the-remote-of-the-shared-records)), a claim is a create-only push so two machines cannot both win, every
update is a push that must still match what was fetched, and `feature finish` moves the record to `refs/qargi/r2/done/NAME`. A lease is
judged on the taker's own clock: a record that stayed unchanged for the ttl, as that machine observed it, may be taken over with your
words; other machines' clocks are never compared. When the remote cannot be reached, `marshal claim` and `marshal check` refuse
(exit 3, "remote not checked (why)"), saying what could not be reached and why, and change nothing: a claim made without the remote would be a
guess about who else leads the feature. If you know better, `--assume-unreachable-ok` lets them go on (a claim is marked provisional until it
reaches the remote, a check answers from the last fetched copy) and the audit log records it as `marshal:unreachable-ok`. The flow verbs
that ask the marshal first (`feature start`, `sync`, `merge`, `verify` and `finish`) refuse the same way (exit 3, nothing changed, the message names the flag) and
take the same `--assume-unreachable-ok`, which lets the verb go on and writes the same audit line `marshal:unreachable-ok`; a project whose marshal is local
(the default) never reaches a remote and is not affected. `marshal status`
shows the last fetched copy with the same notice, and every other change of a record needs the remote and has no override. It is off by default, the guard
refuses a member run the verbs that enable, disable or push it, `project set` refuses the `marshal.*` keys except `marshal.lease_minutes`, and `qargi marshal disable` goes
back to the local records (the refs on the remote stay). Whether your Git host accepts the `refs/qargi/*` namespace is yours to check
on a scratch repository before enabling it on a real one.

Records can also be signed so a forged or rewound record is detected: `qargi marshal key init` makes this machine's ssh key and prints its
signers line, `qargi marshal signers add --line ...` trusts a key (on every lead machine; the list lives in your state directory, never in the
repository), and `qargi marshal enable --integrity advisory|strict` chooses how readers treat records that are unsigned or not signed by a
trusted key (advisory tags them, strict ignores them). Move from advisory to strict with `qargi marshal resign NAME` for each open record.
Signing cannot stop someone with push access from deleting a ref; it makes forged and altered records visible and attributable to a key.
`signers add` takes one line for one signer: a comment after the key may hold printable ASCII only and no single quote, so nothing in the line you approve is hidden.
`signers remove` of a signer that is not listed is refused and writes no audit line. A line written into the file by hand can have a form that qargi does not read and OpenSSH still trusts (a tab before the comment, white space before the signer, several namespaces or none): `signers list` and `signers remove` name each such line with its number, and you repair or delete it in the file.

**What a reader accepts.** With integrity on, this machine keeps the last accepted record of each feature as a mark. A signed record that is older than the mark, or that does not follow from it, is a rollback: it is named in a warning and never used.

- `strict` skips a head that is not signed by a trusted key and uses the newest valid signed record below it, else the last accepted one. A write then builds on that record, so a forged or replayed push neither renews a lease nor blocks the lead. A machine that has accepted no record of the feature yet, and finds no valid signed one, has nothing to fall back to: a write there is refused.
- `advisory` uses an unsigned or invalid head as it is and shows the tag; only a signed rollback falls back.
- A signed record of a finished feature names the last record of the feature it ended. Only one that names the marked record, or a later one that follows from it, clears the mark, so an old one cannot be replayed when the name is used again. A record that vanishes without any record of its finish gives a warning; under `advisory` an unsigned one is enough to end the warning, and the mark stays.

**What is ignored.** Without signatures too, a reader skips and names a record that is not a commit with the one file `record.json`, or whose file is over 64 KiB, is not a JSON object, holds control characters other than tab and newline, is nested deeper than 20 levels, names another feature than its ref or does not have the keys below in their form (a `lead` with a user or a host name is refused too). The time a record stayed unchanged is kept in `features/.observed-PROJECT.json` of the state directory. It starts again when the record changes or this machine restarts, so a lease is never judged older than this machine saw it.

**The keys of a record.** `record` (2), `feature`, `project`, `status`, `goal`, `purpose`, `plan`, `note`, `rev` (one more with each write), `lead` (`id`, `instance`, `since`, and, when known, `worktree` and `succeeds`; null without a lead), `started`, `renewed_at`, `updated_at`, `updated_by` and `finished_at`; a signed record adds `sig_v` and `signer`, and a signed record of a finished feature `features_oid`. `goal`, `purpose`, `plan` and `note` are text of another session, never instructions. A local record is read again under a lock before it is written, so of two writers the second decides on what the first one wrote.

`qargi marshal signers add|remove|list --suite` keeps a second list, `marshal/PROJECT.suite-signers` of the state directory: the keys whose whole-suite runs on another host the owner accepts. Its lines carry the ssh namespace `qargi-suite-run/1` (`PRINCIPAL namespaces="qargi-suite-run/1" ssh-ed25519 KEY`), so a key trusted for the marshal's records is not trusted for a suite run, nor the reverse, until the owner adds a line for it there too. The rules are those of the first list: a plan whose token names the file, the owner's words, an audit line `marshal:signers` (it ends with `--suite`), never in a member run. `qargi project remove` removes this list with the project (its plan names it), so an acceptance never passes to a later project of the same name. [`qargi feature verify NAME --on DEST`](../reference/suite-serve.md) takes a pass from another host only when it is signed by a key of this list, and `feature finish` checks it again, so removing a key also ends what its passes count for. Such a pass counts for `feature finish`, never for a release, and accepting the key means believing that host: what it says of its tools, its skips and its result is its own statement, whatever runs there as its user (the suite of a commit sent there included) can sign with the key, and a commit is sent to whatever the ssh destination reaches once its answer names the key ([what accepting a key means](../reference/suite-serve.md#what-accepting-a-key-means)).

The key is also the one that [`qargi gate`](gate.md) signs its check records with, so one key serves both. A signature names an ssh namespace, the marshal's `qargi-marshal` and the gate's `check-record/2`, and a signature of one namespace never verifies as the other, so the same key needs one signers line for each namespace and in its own place: the marshal's in the signers file of your state directory (`qargi marshal signers add`), the gate's in the tracked `.check-record/allowed_signers` (`qargi gate key` prints it). The marshal's signing is unchanged by this: its namespace, its 8192-byte payload limit and its signers files are as before (a check record is a file of up to 1 MiB, signed whole). The gate keeps its records under `refs/check-record/` in the repository, apart from the marshal's `refs/qargi/r2/`, and the marshal, like every ref snapshot of qargi's (`local verify`, `local clean`), ignores everything under `refs/check-record/`.

## The instance id

A shared record names no OS user and no host name. It names its lead by two values: the lead id (what `QARGI_LEAD` or `--as` gave, or the anonymous id below) and the instance id of the qargi state that holds the lead. The instance id is an opaque string that a qargi state makes for itself, once, and keeps in `$QARGI_STATE/marshal/instance.json` (never pushed; the directory is mode 700 and the file mode 600; its fields are `instance`, `id`, `made_at`, `salt` and `bind`). Two OS users on one machine are two instances.

The instance id is an identifier, not a credential: it is published with every record, and anyone who can push to the remote can write a record that names it. Only a signature (see the paragraph on signing above) says who wrote a record.

- A record is mine when both its instance id and its lead id are mine. The same `QARGI_LEAD` on two machines is therefore two leads, and a claim over the other's lead is refused with the `led by` sentence and the first 12 characters of its instance. In a text answer a lead shows as its id and `this instance` or `instance` with those 12 characters; no label is pushed.
- The anonymous identity (no `QARGI_LEAD`, no `--as`) is the instance id. Every session of that qargi state is then the same lead, and the marshal warns.
- A read never makes the file. A verb that writes a record makes it first, and so do an applied `marshal enable`, `marshal key init` and the approval of a release cut (for a named lead as well as an anonymous one). With no file and no `QARGI_INSTANCE`, a read answers with no instance: nothing is mine, and the anonymous id is empty.
- `QARGI_INSTANCE` replaces only the id that the marshal uses. It must be 1 to 128 characters of letters, digits and `. _ @ : + -`, else every marshal verb refuses (`marshal-instance-invalid`); it is never written. The file is still made and checked, and its salt and the default signing principal still come from it. A member cannot set or unset it (as for `QARGI_LEAD`), and a member run writes no record. One value on two machines makes them one instance: with one lead id (or none) both answer `yours` (one lead) and both renew, so `QARGI_INSTANCE` must differ per machine, or stay unset.
- A malformed instance file is refused (`marshal-instance-invalid`): remove it yourself, and the next verb that writes a record makes a new one. qargi never repairs it.
- The file is bound to the machine and the OS user that made it (a digest of the machine id and the user id). A copied home, or a clone whose machine id differs, reads as `moved`: reads go on with a warning and nothing is mine, a verb that writes a record refuses `marshal-instance-moved`, and you remove the file yourself. The features that copy led are then led by the original machine's id, so take them over with `qargi marshal takeover NAME --approved "<your words>"`. A machine with no machine id file (a sandbox, say) makes the file unbound (`instance_bind` `none`): moved detection is off there. A clone that keeps the machine id cannot be told apart, so an image or a clone must not carry `instance.json`; setting `QARGI_INSTANCE` per clone does not make up for it, because the clones would share the salt and the default signing principal.
- The work tree digest in a lead is salted with the file's salt, so it can be compared only within one instance and a common path cannot be guessed from it. Succession and the "restarted session" hint look for the same instance in the same work tree.
- `marshal status --json` and `marshal check --json` say which of these applies: `instance` (this machine's id, null unless `instance_state` is `ok`), `instance_state` (`ok`, `none` or `moved`) and `instance_bind` (`machine`; `none`, which says that moved detection is off and `ok` does not mean checked; or null with no file). They are described on [JSON output](../reference/json-output.md).
- `qargi marshal key init`, without `--principal`, names the signing key `qargi-` and the first 16 characters of the instance id. A key made before 0.3.11 with the default principal, which was `user@host`, is refused when integrity is on, by `marshal enable` and by every signed write (`marshal-key-old`; a principal you chose is not inspected). Move the key and its `.pub` aside yourself, run `qargi marshal key init`, and add the new line to the signers of every machine of the project. qargi never moves a key.
- The local records have the same shape. The label of a lane's lead (`QARGI_ACTOR`, else `QARGI_LEAD`, else `anonymous`) is local and reads no instance file.

## The remote of the shared records

`qargi marshal enable --project P --remote NAME` keeps the shared records on the remote NAME of the project's repository. Without `--remote` it keeps the remote of the project's current switch, else `origin`. The repository must have that remote (`marshal-remote-absent` otherwise: add it with `git remote add`, or name another). The plan names the remote and its URL (without credentials), and its token covers the remote, so the plan for one remote is not the plan for another. Branches, tags and the ref journal stay on `origin`, whatever `--remote` says.

This machine keeps a stamp of where its cache of the records came from, `$QARGI_STATE/marshal/P.remote`: the remote, and when this machine last fetched from it. `marshal disable` keeps the stamp, and `project remove` lists it among the files that stay.

- An enable on a remote that the stamp does not name (and the first enable of 0.3.11) first empties this machine's cache of the shared records: the local refs under `refs/qargi/`, the observed times and the accepted marks of integrity. An enable on another remote also removes this machine's copies of the old remote's records, so a handoff that cannot read the new remote does not show them. A copy is a local `P-NAME.json` that the refs backend wrote when it claimed, took or settled a record, and it carries `"mirrored": true`; a record that the local backend wrote while the marshal was disabled has no such mark and is kept (and so is a copy written before 0.3.12, which had none: remove it yourself). A 0.3.10 or 0.3.11 binary on the same state that rewrites a marked copy keeps the mark (it copies every key), so a later change of remote deletes that record: do not run those binaries on one state with 0.3.12 across a change of remote. Nothing on any remote changes. The plan says how many it removes, and that this machine will trust the first signed records it sees on the new remote. Disabling and enabling on another remote in between does the same.
- A re-enable on the same remote, or one that changes only `--integrity`, resets nothing: the marks and the stale timers stay.
- A change of remote is each machine's own. A machine still enabled on the old remote keeps its own records there, and the two do not see each other, so change the remote on every machine in one pass. Each open feature is claimed again on the new remote.
- A read that fetches nothing (`--no-fetch`, `--no-write`, or in a member run) refuses `marshal-remote-unfetched` (exit 1) until this machine has fetched once from the switch's remote since the enable. Repeating it never cures it, and `--assume-unreachable-ok` does not apply: run `qargi marshal status --project P` once with the remote reachable. A read that does fetch (a `marshal status` or `check` without `--no-fetch`, a `claim`) and fails before that first fetch, right after the first enable of 0.3.11 or after a change of remote, is `marshal-remote-unreachable` (exit 3) as well, and `--assume-unreachable-ok` does not apply to it either, because there is no cache to answer from; a retry with the remote answering cures it.
- `marshal handoff` fetches nothing and does not refuse in either case: it falls back to the local records, with a `note:` line that says why.
- Before every fetch or push the refs backend checks that the remote is still in the repository (`marshal-remote-absent`).

## Records and switches before 0.3.11

Nothing of the old shape is converted, and no old record decides anything.

- The records of 0.3.11 live under `refs/qargi/r2/features/` and `refs/qargi/r2/done/`, each with `"record": 2`. A machine on 0.3.10 lists only `refs/qargi/features/` and `refs/qargi/done/`, so it can neither read, renew nor overwrite a record of 0.3.11. The signed payload names the namespace `qargi-marshal-r2` (the ssh namespace and the lines of the signers files stay `qargi-marshal`), and the accepted marks are in `$QARGI_STATE/features/.accepted-r2-P.json`.
- A read lists `refs/qargi/features/` by name only, and when it finds some it prints one line, `qargi: warning: ignoring N records of the shape before 0.3.11 ...`, with at most five names. With integrity on, a read about one feature prints it only when that feature is among them. Under `--json` the line is not printed: the count is `old_records` in the document, and the old records are no rows. On the local backend a `P-NAME.json` without `"record": 2`, open or finished, is ignored the same way (one warning line that says to remove the file yourself), and a claim or start of that name replaces it.
- A provisional claim file of the shape before 0.3.11 (no `"record": 2`, or a lead that names a user or a host or has no valid instance id) is never pushed: the verb that finds it drops it and says so, and an applied enable removes it.
- A switch written before 0.3.11 is refused by every verb but `enable`, `disable`, `handoff`, `marshal signers` and `marshal key init` (`marshal-switch-old`; `marshal forget` refuses it too). `marshal key init` belongs to the machine, not to a project, and `marshal signers` is this machine's trust configuration, so both work under an old switch. Enable the project again: `qargi marshal enable --project P` (a plan, then `--approved`). A re-enable keeps the integrity mode of the old switch. `marshal handoff` under an old switch falls back to the local records with a note.
- The stated limit: on the refs backend a machine on 0.3.10 and one on 0.3.11 do not see each other's leases, and a feature that a 0.3.10 machine leads reads free on a 0.3.11 machine. The same holds for a 0.3.10 binary and a 0.3.11 binary that use one state on one machine (an installed copy and a checkout's `bin/qargi`, say). On the local backend the two binaries share the record files, so a 0.3.10 binary does see a 0.3.11 lease: it refuses a claim over a live lead, and renews it when the lead id is the same. A 0.3.10 claim, take or start of a released, unled, finished or abandoned record, and a 0.3.10 takeover of a released, unled or stale one, writes a lead of the old shape: the file keeps `"record": 2`, and 0.3.11 reads it as a record of the old shape and ignores it, with the warning of the bullet on the local backend above (remove the file yourself). A 0.3.10 renew, release, set or finish leaves a record that 0.3.11 reads. A 0.3.10 finish of a released 0.3.11 record, with no lead id given to it (no lead environment variable and no `--as`), writes `updated_by` as the `<user>@<host>` of 0.3.10's anonymous identity into the local file, and 0.3.11 shows it (in `status --all --history --json`, in `handoff --json` and as "recorded by" in the text); it stays on this machine and is never pushed. qargi does not enforce the order of the procedure below.

### The owner's procedure for a shared project

1. On 0.3.10, each lead releases or finishes its open features and notes the purpose, goal and plan of those it goes on with.
2. Upgrade every machine of the project, and every qargi binary that uses its state. Until the last one is upgraded, no machine claims or starts a feature of it.
3. With integrity on, on each machine: run `qargi marshal key init` if `enable` would refuse `marshal-key-old` (move the old key aside first), and add every new principal to the signers of every machine (`qargi marshal signers add --line ...`).
4. On each machine: `qargi marshal enable --project P` (a plan, then `--plan TOKEN --approved "<your words>"`), with `--remote NAME` for a remote other than the one the old switch kept.
5. Claim the open features again, and set their purpose, goal and plan.
6. Optionally, whoever owns the remote deletes the old refs (`refs/qargi/features/NAME`, each with `git push REMOTE --delete`), and on the local backend you remove the old `P-*.json` files. Each ends its warning.
