# JSON output

A program that reads what qargi prints needs two things: to know which document it has, and to know what may change under it. This page is that contract. `qargi help json` prints the short form and `qargi help json KIND` the fields of one kind; the shapes themselves are data, one registry file for each kind in `lib/kinds/`.

A **document** is one JSON object that a verb prints for a program to read. A **kind** is the name of a document's shape (`qargi-marshal-status`). The **schema** is the integer version of one kind. A kind is **pinned** when its registry file, its fixtures and the lint that compares them exist together and the changelog of a release names it. Every other `--json` output of qargi is unpinned and may change without notice.

## The rule

- **Two fields name a document.** `schema` is an integer of 1 or more, `kind` is a string of the form `qargi-NAME` (lower case, digits, hyphens). The number belongs to the kind: `qargi-marshal-status` at 2 says nothing about `qargi-handoff`. A nested field may also be called `kind` (an item of a plan's `lines`, for one); only the top-level field names the document. A `kind` without the prefix `qargi-` (`provider`, `catalog`, `extension`) names a definition file that a person writes, not an output document.
- **What raises the integer.** A field is removed or renamed; a field's type changes (also: it may now be null where it could not, or the type of an array's items changes); a field's meaning or unit changes; an enum loses a word or a word changes meaning; a field that was required becomes optional or absent in some case; the order of an array changes where the registry says the order has meaning (`x-ordered`); a bound is loosened that a reader may rely on. At any depth of the document.
- **What does not.** A new field (always optional for a reader for good: the registry records the version of qargi that added it, and never lists it as required); a new kind; a bound made tighter. A new word of an enum is not additive unless the registry declares the field open (`x-open`: a reader treats an unknown word as `unknown`).
- **A reader** checks `kind`, then `schema`. On a kind it does not expect or a schema it does not know, it stops. It ignores fields it does not know. It never parses a text field (`detail`, `note`, a warning, a task's `state`: the registry marks them `x-text`).
- **Integers.** Every number in a pinned document is a JSON integer: digits with an optional leading minus, no fraction, no exponent. `1.0`, `1e3`, `"1"`, `NaN` and `Infinity` are invalid. The value lies within plus or minus 9007199254740991 (2^53 - 1), so a reader that holds numbers as 64-bit floats loses nothing. A fraction or a quantity that can exceed the bound is not a number in a pinned document: it is an integer in a named unit. An identifier that looks like a number (a hash, a token) is a string. This is a duty of qargi's writers, which refuse to print a document that breaks it; a reader whose parser turns every number into a float cannot tell `3.0` from `3` and need not.
- **Other values.** `generated_at` of a handoff is a string in UTC, `YYYY-MM-DDTHH:MM:SSZ`, and its registry file enforces that pattern; every other time field (`renewed_at`, `finished_at`, a lead's `since`, the `at` of a run) is text as the record holds it, which the registry does not check and a reader does not parse. An absent value is `null` in a field the registry marks nullable. No key is written twice. Output is UTF-8, one document, ended by one newline. The order of keys has no meaning.
- **A consumer's own counters** may be decimal strings, as an event format of a program that counts past 2^53 may choose. qargi's are JSON integers, and none of them comes near the bound. The two never need to be the same type: a reader of a qargi document reads integers, a program that writes its own events writes what its format says.

## The exit rule

- **Exit 0 means a document.** A verb of a pinned kind exits 0 only after it wrote one complete, valid document to standard output. The writer checks the document against its registry file before it prints it: a document that fails the check (a hand-edited local record that holds a float where an integer is declared, say) is exit 70 with one line that names the rule and the path, never exit 0. Nothing but the document goes to standard output; warnings and advice go to standard error. A write that fails (a closed pipe, a full disk) is exit 1 with one plain line and no traceback. So is the file of the handoff verb's `--json --write FILE` when it cannot be made after the document was printed: exit 1, one plain line on standard error, no refusal line (a file that is refused before anything is printed, because it exists, its directory is missing or not writable, or it is inside a git work tree, is a refusal with an empty standard output).
- **A rule that stops the verb is a refusal.** Standard output stays empty, standard error carries the `qargi-refusal` line (the kind below) and its block, then the sentence the verb printed before, and the exit status is the refusal's, never 0. A reader acts on the `code` and the `exit` of the line and never on a sentence.
- **Other non-zero exits carry no document and no promise of a line**: exit 2 (a wrong call), exit 70 (a defect), and the stops of the layers in front of the verb (the gate of a coordinator label, the check that a profile matches). A reader that gets a non-zero exit and no refusal line reports "failed, cause unknown" and does not read standard output.
- **The exit classes of a refusal** are 1 (a refusal), 2 (a guard's deny, or a verb that does not apply to the project), 3 (a refusal that a retry may cure: a fetch of the remote of the shared records failed, code `marshal-remote-unreachable`, class `marshal-remote`; nothing was changed; a read that fetches nothing and has no fetch to lean on is not this: it is exit 1, code `marshal-remote-unfetched`, because repeating it never cures it) and 77 (a refusal of the lead seat, which is not built). The `exit` of the line is the exit status of the process.

## The pinned kinds

| Kind | Schema | Verbs | Stream |
| --- | --- | --- | --- |
| `qargi-marshal-status` | 4 | `marshal status [NAME] [--all] --json` | standard output |
| `qargi-marshal-check` | 4 | `marshal check [NAME] --json` | standard output |
| `qargi-handoff` | 2 | `marshal handoff [NAME] --json` | standard output |
| `qargi-refusal` | 1 | every verb that stops on a rule of the catalogue | standard error, one line |

Schema 2 of `qargi-marshal-status` and `qargi-marshal-check` (0.3.10) adds the required `integrity` described below, and in a check the warnings below are objects, where they were strings. A new required field raises the integer, so a reader of schema 1 stops on a document of schema 2, as the reader rule says, and `tests/fixtures/json/KIND/v1/` stays for it.

Schema 3 of `qargi-marshal-status` and `qargi-marshal-check` and schema 2 of `qargi-handoff` (0.3.11) change the lead and add the instance fields described under [The instance id and the lead](#the-instance-id-and-the-lead): a lead is `{id, instance, since, worktree?, succeeds?}` where it was `{id, user, host, since, worktree?, succeeds?}`, and the top-level `instance` and `instance_state` (and, in a status and a check, `instance_bind` and `old_records`) are required. A reader of the older integer stops on the new one; `tests/fixtures/json/qargi-marshal-status/v3/`, `qargi-marshal-check/v3/` and `qargi-handoff/v2/` are the files of the new integers and the older directories stay.

Schema 4 of `qargi-marshal-status` and `qargi-marshal-check` (0.3.12) adds four required top-level fields that say when an answer was made and from what, described under [Where an answer comes from](#where-an-answer-comes-from): `observed_at`, `snapshot`, `fetched_at` and `project_id`. A reader of schema 3 stops on a document of schema 4, as the reader rule says; `tests/fixtures/json/qargi-marshal-status/v4/` and `qargi-marshal-check/v4/` are the files of the new integer, and v1 to v3 stay. The registry files are in registry format 2 (`writes` per form and `forms`, below), which is no schema change: it is the envelope, not the document.

What each verb writes. This is the `writes` field of the registry file (registry format 2), and a program that decides whether it may call a verb (a freeze allow-list, say) reads that field, not the word "read only" in a help text. `writes` is an object with one entry for each **form** of a verb, that is, each string of `verbs`: a form names only the options that change what is written (`marshal status NAME --json --no-write`), and the `verbs` of a kind only grow.

- **The keys** of `writes` are exactly the strings of `verbs`: every form has an entry and nothing else has one.
- **A value** is an array of `{target, when}` (both keys, nothing else) or the string `"emitter"`. The targets of one form are distinct and listed in the order of the table below; `when` is one line that says under which condition the target may be written.
- **A list is an upper bound.** The form writes nothing outside it, in any context (the backend, the integrity setting, a member run, a dry run, a fresh state). The list does not promise a write: a target is written when its `when` holds. A member run writes none of the refs targets but the lock file, and the bound holds all the same.
- **`[]` means the form writes nothing**: no file, no directory, no ref, no lock, no audit line and no network write. `--no-write` is an option of `marshal status` and `marshal check`: with it the call writes nothing (not even the directories that the first load of qargi makes) and fetches nothing, it answers as the call that writes would (a record whose branch is gone is shown abandoned, with no lead, and is not stored), and `remote` says `not-asked` on the shared refs backend.
- **`"emitter"`** means that the string is no form of its own: the document is printed by other verbs, and what was written is the emitting verb's, declared in that verb's kind. Only `qargi-refusal` has it; the lint refuses it on a kind whose `verbs` are command lines.
- **From a call to its key** (`forms`, an envelope key `{"ignore": [...], "precedence": [...]}`): a consumer drops every option of `ignore` with its value, keeps of the options of `precedence` that the call carries the one that comes first in `precedence` and drops the rest; what is left, with NAME and FILE as the form writes them, is the key. For a status `ignore` is `--all`, `--history`, `--brief`, `--project` and `--as`, and `precedence` is `--no-write`, `--no-fetch`. For a check `ignore` is `--project` and `--as`, and `precedence` is `--no-write`, `--no-fetch`, `--assume-unreachable-ok`, so `check NAME --json --no-fetch --assume-unreachable-ok` is the key `marshal check NAME --json --no-fetch` (a check that does not fetch makes no temporary file for an override either). For a handoff `ignore` is `--project` and `--as`, and `precedence` is `--write`. The lint holds every key to its own normal form: it carries no option of `ignore`, no more than one of `precedence`, and no option that `precedence` lacks but `--json`.

The targets are a closed vocabulary (`WRITE_TARGETS` of `lib/jsonkind.py`):

| Target | What is written |
| --- | --- |
| `marshal-record` | $QARGI_STATE/features/PROJECT-NAME.json and its .lock (local backend) |
| `refs-cache` | the repository's local refs under refs/qargi/ that a fetch updates, and the stamp $QARGI_STATE/marshal/PROJECT.remote after a fetch that worked |
| `observation-cache` | $QARGI_STATE/features/.observed-PROJECT.json and the lock file $QARGI_STATE/features/.refs-PROJECT.lock |
| `acceptance-marks` | $QARGI_STATE/features/.accepted-r2-PROJECT.json (integrity advisory or strict) |
| `audit-log` | one line of qargi's audit log |
| `named-file` | the file the form names (FILE): mode 600, never overwritten |
| `handoff-stamp` | $QARGI_STATE/handoff/PROJECT.json |
| `qargi-setup` | what qargi's setup makes when it is missing: the first load of lib/lib.sh makes the directories $QARGI_CONF and $QARGI_STATE (and the qargi root when neither is set), mode 700, and the files $QARGI_CONF/instances.json, $QARGI_STATE/sessions.json and $QARGI_CONF/agents.json, mode 600; project_load makes the directory $QARGI_STATE/releases (not under QARGI_DRY=1); the first run of a packs verb makes the packs library $QARGI_CONF/packs (skills/, tools/ and links.json), which the render check of a handoff runs |
| `temp-file` | a temporary file under $QARGI_STATE that the verb removes before it exits (for example .marshal-override.XXXXXX of --assume-unreachable-ok) |
| `capability-record` | $QARGI_STATE/capabilities/PROJECT.jsonl (mode 600, in a directory of mode 700, written whole beside itself and renamed over) and its lock file $QARGI_STATE/capabilities/.PROJECT.lock |
| `noticed-events` | a disposition line appended to $QARGI_STATE/events.jsonl, the events of the noticed notes |
| `research-cache` | $QARGI_STATE/research/cache/ (the typed values of each page fetched) and the request log $QARGI_STATE/research/fetch.log, mode 600 in directories of mode 700 |

The forms of every kind, pinned and draft, with what each may write (`qargi help json KIND` prints the same with the `when` of each target):

| Kind | Form | Writes (at most) |
| --- | --- | --- |
| `qargi-marshal-status` | `marshal status --json` | `marshal-record`, `refs-cache`, `observation-cache`, `acceptance-marks`, `qargi-setup` |
| `qargi-marshal-status` | `marshal status NAME --json` | `marshal-record`, `refs-cache`, `observation-cache`, `acceptance-marks`, `qargi-setup` |
| `qargi-marshal-status` | `marshal status --json --no-fetch` | `marshal-record`, `observation-cache`, `acceptance-marks`, `qargi-setup` |
| `qargi-marshal-status` | `marshal status NAME --json --no-fetch` | `marshal-record`, `observation-cache`, `acceptance-marks`, `qargi-setup` |
| `qargi-marshal-status` | `marshal status --json --no-write` | nothing |
| `qargi-marshal-status` | `marshal status NAME --json --no-write` | nothing |
| `qargi-marshal-check` | `marshal check --json` | `marshal-record`, `refs-cache`, `observation-cache`, `acceptance-marks`, `qargi-setup` |
| `qargi-marshal-check` | `marshal check NAME --json` | `marshal-record`, `refs-cache`, `observation-cache`, `acceptance-marks`, `qargi-setup` |
| `qargi-marshal-check` | `marshal check --json --no-fetch` | `marshal-record`, `observation-cache`, `acceptance-marks`, `qargi-setup` |
| `qargi-marshal-check` | `marshal check NAME --json --no-fetch` | `marshal-record`, `observation-cache`, `acceptance-marks`, `qargi-setup` |
| `qargi-marshal-check` | `marshal check --json --no-write` | nothing |
| `qargi-marshal-check` | `marshal check NAME --json --no-write` | nothing |
| `qargi-marshal-check` | `marshal check --json --assume-unreachable-ok` | `marshal-record`, `refs-cache`, `observation-cache`, `acceptance-marks`, `audit-log`, `qargi-setup`, `temp-file` |
| `qargi-marshal-check` | `marshal check NAME --json --assume-unreachable-ok` | `marshal-record`, `refs-cache`, `observation-cache`, `acceptance-marks`, `audit-log`, `qargi-setup`, `temp-file` |
| `qargi-handoff` | `marshal handoff --json` | `qargi-setup` |
| `qargi-handoff` | `marshal handoff NAME --json` | `qargi-setup` |
| `qargi-handoff` | `marshal handoff --json --write FILE` | `named-file`, `handoff-stamp`, `qargi-setup` |
| `qargi-handoff` | `marshal handoff NAME --json --write FILE` | `named-file`, `handoff-stamp`, `qargi-setup` |
| `qargi-refusal` | `every verb that stops on a rule of the refusal catalogue (lib/refusals.json)` | the document is printed by other verbs; what was written is theirs |
| `qargi-run-plan` | `flow plan check FILE` | nothing |
| `qargi-run-plan-check` | `flow plan check FILE --json` | nothing |
| `qargi-history` | `history --json` | nothing |
| `qargi-history-entry` | `history show ID --json` | nothing |
| `qargi-local-list` | `local list --json` | `qargi-setup` |
| `qargi-local-list` | `local list --lanes --json` | `qargi-setup` |
| `qargi-suite-queue` | `suite status --json` | `qargi-setup` |
| `qargi-capability` | `capability show CAP --json` | nothing |
| `qargi-capability-list` | `capability list --json` | nothing |
| `qargi-research-report` | `discover research ID --json` | nothing |
| `qargi-packs-outdated` | `packs outdated --json` | `qargi-setup` |
| `qargi-skill-check` | `skill lint DIR --json` | nothing |
| `qargi-checkout-inventory` | `packs check PROJECT --json` | `qargi-setup`, `temp-file` |
| `qargi-discover-search` | `discover search QUERY --json` | nothing |
| `qargi-discover-search` | `discover search QUERY --json --online` | `audit-log`, `research-cache` |
| `qargi-discover-entry` | `discover show ID --json` | nothing |
| `qargi-discover-entry` | `discover show ID --json --online` | `audit-log`, `research-cache` |
| `qargi-discover-recommend` | `discover recommend PROJECT --json` | `qargi-setup` |
| `qargi-capability-transition` | `capability need TEXT --json` | `audit-log`, `capability-record`, `noticed-events` |
| `qargi-capability-transition` | `capability interpret CAP --json` | `capability-record` |
| `qargi-capability-transition` | `capability interpret CAP --json --online` | `audit-log`, `capability-record`, `research-cache` |
| `qargi-capability-transition` | `capability decide CAP --json` | `audit-log`, `capability-record` |
| `qargi-capability-transition` | `capability close CAP --json` | `audit-log`, `capability-record` |
| `qargi-capability-transition` | `capability supersede CAP --json` | `audit-log`, `capability-record` |
| `qargi-capability-brief` | `capability brief CAP --json` | nothing |
| `qargi-pack-manifest` | `packs manifest --json` | nothing |
| `qargi-pack-manifest` | `packs manifest PROJECT ROLE --json` | nothing |

`qargi-setup` is on every form whose script loads `lib/lib.sh` without `DA_NOSETUP`, or runs the project load of the flow without `QARGI_DRY=1`: that is every form above but the `--no-write` ones, which set both, the refusal line, and the verbs that run natively in Python (`flow plan check`, `history`). A marshal handoff reads the shared records like a dry run does, from the cache this machine holds: it makes no lock file, no observation cache and no acceptance marks, so on a machine whose cache no `marshal status` has touched it leaves nothing behind but what the setup makes. That includes the packs library, which the render check of the packs in the note (`qargi packs check`) makes when it is missing, as any packs verb does.

The text form of each verb is not changed by any of this. `qargi marshal handoff --json --write FILE` prints the document first and flushes it, then creates the file, then says on standard error that it wrote the file: a standard output that cannot take the document leaves no file, and a failure after the document was written is a non-zero exit, which a reader answers by not reading standard output.

Nine fields tell a reader how far to trust an answer, and a program that builds on a status or a check (a lease it shows, a lock it takes) reads them first. Five are described here (`integrity`, `backend`, `remote`, `lease_clock` and the handoff's `backend_fallback`) and four, which a status and a check have, under [Where an answer comes from](#where-an-answer-comes-from) (`observed_at`, `snapshot`, `fetched_at`, `project_id`):

- `integrity` is `off`, `advisory` or `strict`: the integrity setting of the project (a closed enum, a required top-level field of a status, a check and a handoff). With `off` the records are unsigned by design: no row has the fields `integrity`, `integrity_note` or `signer`, and their absence says nothing about a signature. With `advisory` or `strict` every row has them, and a record without a signature says `unsigned`. Read the setting before you read a field about a signature that is not there.
- `backend` is `local` or `refs`: where the records are.
- `remote` is `none` (the local backend has no remote), `checked` (the fetch ran and worked), `unchecked` (the fetch was tried and failed: the answer is from the cache this machine fetched last, and exit 0) or `not-asked` (nothing was fetched: `--no-fetch`, `--no-write` or a member run). A handoff never fetches, so it says `not-asked` on the shared refs backend and `none` on the local one.
- `lease_clock` is `wall` (local records: the wall clock, whole minutes since `renewed_at`) or `observed-here` (shared records: how long this machine saw the record's commit unchanged on its own monotonic clock; two hosts can give different answers for one record, and a first read on a machine says 0). `lease` and `minutes_since_renewal` mean what it says. `minutes_since_renewal` is a whole number of minutes on both backends.
- `backend_fallback` of a handoff is true when the shared records could not be read and the note was made from the local records of the host; `backend` then says `local`.

### Where an answer comes from

A status and a check (schema 4) say when they read and from what. All four fields are required; none is a lease time.

- **`observed_at`** is this machine's wall clock when the call began reading, UTC (`QARGI_MARSHAL_NOW` holds it where a test fixes the clock). The lease values of the answer were worked out at this time. It is the time of this call and says nothing of the age of a record.
- **`snapshot`** is the sha256 (64 hex characters) of what the answer was computed from: the sorted, distinct lines that name each input, each ending in a newline. On the refs backend the inputs are every ref of the cache under `refs/qargi/r2/features` and `refs/qargi/r2/done` with its oid, valid or ignored (`ref REF OID`), the refs of the shape before 0.3.11 (`old REF`), each local record file the call read (`local FEATURE DIGEST`), the observation cache as the call used it (`observed DIGEST`) and, with integrity on, the acceptance marks and the allowed signers (`marks DIGEST`, `signers DIGEST`, `-` for no file). The marks are the file as the call leaves it, not as it found it: the first call on a machine with no marks file makes one, and a digest of the file before that would make the first two calls with no change differ. On the local backend they are the record files the call read, `-` for a file that was not there. A record file is read once for each call and every parse of it uses those bytes, so the digest is of what the row was made from. A git that cannot list the refs of the cache ends the call with exit 70 and no document, so the digest of the empty input (`e3b0c442...b855`) means only an empty store.
  - **It means:** equal values mean that the answer was computed from the same inputs. It is equality only, with no order.
  - **It does not mean:** that the derived fields (`branch`, `ghost`, `tasks`, `agent_branches`, `worktrees`, `overlap`: they come from git and the registry of local runs) or the clock (equal snapshots at another `observed_at` can give other `lease` and `minutes_since_renewal`) are the same; that two backends can be compared; that a status of one feature and a status of all are comparable on the local backend (the digest covers what the call read); or that unequal values prove a record changed (with `--no-write`, a member run or a handoff, which write no observation cache, a record the cache does not hold yet gets a new timer start in every call, so two such calls on the refs backend can differ with nothing changed). With `--no-write` on the local backend a ghost transition applied only in memory is not in the digest: it is of the file as read.
- **`fetched_at`** is, on the refs backend, when this machine last fetched the shared records successfully, UTC; null on the local backend. It equals `observed_at` when this call checked the remote (`remote` is `checked`; also under `QARGI_DRY=1`, where the stamp is not written) and is the time of the stamp otherwise (`unchecked`, `not-asked`: `--no-fetch`, `--no-write`, a member run, a fetch that failed). On the refs backend it is never null in a document: a machine with no fetch yet is refused before any document (`marshal-remote-unfetched`, or `marshal-remote-unreachable` on a first fetch that fails). It is when the remote was last confirmed, not how new the cached refs are (a dry fetch writes no stamp and this machine's own pushes move the cache), not the age of a record and not a lease time.
- **`project_id`** is the id that qargi makes once for a stored project (`qargi project id NAME`) and keeps in the project's answers as `id`: 32 lower-case hex characters, or null while the answers hold none (a project stored before 0.3.12, until that verb has run once). Once non-null it never changes for that stored project, and no two projects stored on one machine share it. It is not shared through the marshal remote (two machines that set a project up separately have two ids, and only export and import carries one) and it is not a credential. A hand-edited value that is not 32 hex characters makes the verb exit 70 with no document. `--no-write`, `--no-fetch` and a member run only read it.

### Warnings and their severity

Each warning of a `qargi-marshal-check`, in the top-level `warnings` and in the `warnings` of a row, is an object `{text, severity}`, where a string stood at schema 1. `text` is the sentence the text form prints after `qargi: warning: ` (`x-text`: a reader never parses it). `severity` is a closed enum, so a reader acts on it and on nothing else of the warning:

- `damaging`: the warning means that the evidence of the record cannot be trusted as stated, so a program that builds on the record (a lease it shows, a lock it takes) must not rely on what the record says until a person has looked.
- `info`: every other warning. It tells a reader something about the work, and what the record says is still what it says.

The warnings are made in one place, `warnings_for` of the marshal, for a feature row: the feature was abandoned and its branch is gone; the lead is stale (and, with it, that this session looks like the restarted session of that lead); the feature has no lead; and, for each other open feature, files that both change (the same fact as the `overlap` of a status row, which is a map and no warning, so it has no severity). These are `info`. One warning is `damaging`: with integrity `advisory` or `strict`, the shared ref of a feature (`refs/qargi/r2/features/NAME`) is gone from the remote and no `done/NAME` record ends the record this machine accepted, so it was deleted or rewound and the record this machine still shows cannot be trusted as stated. The row of that feature (and the document of `marshal check NAME`) carries it after its other warnings, and the text form prints it on standard error once, as it did before the document carried it. A feature that has no row (its branch is gone as well) has no document to carry it: the line on standard error is all there is. The other doubts about a record itself are not warnings of the check, they are the `integrity` and `integrity_note` of its row. A `marshal status` row has no warnings at all (the registry file of `qargi-marshal-status` has no such field), so the word is a matter of `marshal check` only. A reader handles both words as defined above, and a later release can make another damaging warning without raising the integer.

### The instance id and the lead

A lead says where it runs by the id of a qargi instance (one qargi state on one machine), not by an OS user and a host name. The id is an identifier, not a credential: it is published with the records, and only a signature says who wrote one.

- **`lead`** (a row's, which is null when the feature has no lead, and the `lead` of a check, which is the stale lead when the `answer` is `free-stale` and null otherwise, an answer `yours` included) is `{id, instance, since, worktree?, succeeds?}`. `user` and `host` are gone. `id` is the lead's own id (a session id, or what `--as` gave). `instance` is required: a string of 1 to 128 characters of `A-Z a-z 0-9 . _ @ : + -` (the registry enforces the pattern; the id qargi makes is 32 lowercase hex, but `QARGI_INSTANCE` may set any such string). **A lead is the pair `(instance, id)`**: two leads are one only when both are equal, and an `id` alone says nothing (two instances can each have a lead called `op`). A reader that must tell its own lead from another compares both fields with the top-level `instance` and its own lead id; the `yours` of a check `answer` means exactly that.
- **`worktree`** is optional: a salted digest of the work tree's path, comparable only within one instance (the salt belongs to the instance, so the same path gives another digest on another one). Every qargi writer of 0.3.11 emits it; a record written by another tool may lack it, so a reader never requires it, and it is no part of the identity of a lead. `succeeds` is optional too: the id of an earlier lead of the same instance and work tree that this lead continues.
- **`instance`** (top level) is this machine's instance id (`QARGI_INSTANCE` when it is set), with the same pattern, or null when `instance_state` is not `ok`. With null, no lead is the caller's.
- **`instance_state`** is a closed enum: `ok` (`instance` holds this machine's id), `none` (this machine has no instance id yet: a read never makes one, so `instance` is null and no lead is yours until a verb that writes a record has run) or `moved` (this qargi state was copied from another machine or another OS user: `instance` is null and no lead is this machine's until the owner removes the instance file; a read still answers).
- **`instance_bind`** (a status and a check; required) is `machine` (the instance file is bound to this machine and OS user, so a copied state reads `moved`), `none` (no machine fingerprint was found when the file was made: moved detection is off, and `ok` then does not mean checked) or null (there is no instance file). A reader that builds on `ok` reads this word as well.
- **`old_records`** (a status and a check; required) is the integer count of records of the shape before 0.3.11 that the project holds and this read ignored, for every feature, not only the one asked for (they are not rows, whatever the backend). A machine that still runs 0.3.10 may lead them, so a feature this release shows as unled may be led there. Under `--json` the warning line that the text form prints for them is not printed on standard error: the count is the only place a program finds them.
- **`where.instance`** of a handoff is optional: this machine's instance id, present when it has one. `where.host` and `where.user` stay in a handoff, which is a local note that is never pushed.

## Draft kinds

A kind whose registry file says `status: draft` is registered, so that `qargi help json` shows its fields, but it is not pinned: it has no fixtures yet, its integer may be raised without a release naming it, and the exit rule above is not promised for it. Four verbs print draft kinds so far. `qargi flow plan check` exits 0 for a valid plan and 1 for an invalid one, and in both cases it prints the document of the kind `qargi-run-plan-check` (`valid` says which); a file that cannot be read is exit 2 with one line on standard error and no document, and a document that fails the check of its own registry file is exit 70, also with no document. `qargi history --json` exits 0 after it printed a complete document of the kind `qargi-history` (also when nothing matched), 1 when the history cannot be read, 2 for a wrong call and 70 for a document that fails its registry file; `qargi history show ID --json` prints one entry, of the kind `qargi-history-entry`, which is also what each line of the history file is. A draft kind that a verb only reads (the plan file) has `stream` `none`: `qargi help json KIND` then says "Read by:" instead of "Printed by:", and a pinned kind never has it. [The run plan reference](run-plan.md) describes the first two kinds and [the history reference](history.md) the other two. `qargi local list --json` prints the kind `qargi-local-list` and keeps the exit rule: exit 0 only with one complete document that its registry file accepts, exit 70 with one line and no document for a document that does not, exit 2 for a wrong call. `qargi suite status --json` prints the kind `qargi-suite-queue` (the slot, its holder and the runs that wait; [the queue reference](suite-queue.md)) and keeps the same rule, with exit 1 for a queue that cannot be read.

The document of `qargi-local-list` has `mode` `runs` (the key `runs`, one row for each run in the order of the text list: the runs that exist, then the runs whose directory is gone) or, with `--lanes`, `lanes` (the key `lanes`, one row for each lock file a runtime of a stored project declares; `--lanes` takes no other option but `--json`). A row of `runs` has `run`, `role`, `slug`, `age_seconds` (null when the start time is not a number), `applied` (`yes`, `no` or `closed`), `merged` (`yes`, `no`, `unknown` or `none`), `runtime` (null for a run prepared before the project had extra runtimes), `state`, `lock_wait_s`, `repo_path_lead_stated`, `directory_gone` and `saved_copy`. Two of them need a word:

- `state` is `prepared` (no `local run` has started the run), `waiting` (its runner is alive and waits for a sign-in lane), `running` (its runner is alive), `ended` (it finished, or its runner is gone) or `unknown` (the record cannot be read, the runner cannot be compared with a process, or the directory is gone). It is display only: it comes from the run's `dispatch.json` and from the runner's process (pid and start token; nothing is signalled), and nothing that verify, clean or apply do depends on it. A reader treats a word it does not know as `unknown` (`x-open`).
- `repo_path_lead_stated` is the repository path your registry recorded when the run was prepared. It is what the lead stated then, read from the registry and never from the run directory, and it is not checked again when the list is made; it is null for a run of a repository URL. `lock_wait_s` is the whole seconds the runner waited for a lane, rounded up (0 when it did not wait or no record says).

The draft is not pinned: it has no fixtures, and its integer may be raised without a release naming it.

| Kind | Schema | Verbs | Stream |
| --- | --- | --- | --- |
| `qargi-run-plan` | 1 | `flow plan check FILE` reads it; nothing prints it | none (read, never printed) |
| `qargi-run-plan-check` | 1 | `flow plan check FILE --json` | standard output |
| `qargi-history` | 1 | `history --json` | standard output |
| `qargi-history-entry` | 1 | `history show ID --json`; each line of `history/PROJECT.jsonl` | standard output |
| `qargi-local-list` | 1 | `local list --json`, `local list --lanes --json` | standard output |
| `qargi-suite-queue` | 1 | `suite status --json` | standard output |
| `qargi-capability` | 1 | `capability show CAP --json` | standard output |
| `qargi-capability-list` | 1 | `capability list --json` | standard output |
| `qargi-research-report` | 1 | `discover research ID --json` | standard output |
| `qargi-packs-outdated` | 1 | `packs outdated --json` | standard output |
| `qargi-skill-check` | 1 | `skill lint DIR --json` | standard output |
| `qargi-checkout-inventory` | 1 | `packs check PROJECT --json` | standard output |
| `qargi-discover-search` | 1 | `discover search QUERY --json`, `discover search QUERY --json --online` | standard output |
| `qargi-discover-entry` | 1 | `discover show ID --json`, `discover show ID --json --online` | standard output |
| `qargi-discover-recommend` | 1 | `discover recommend PROJECT --json` | standard output |
| `qargi-capability-transition` | 1 | `capability need TEXT --json`, `capability interpret CAP --json`, `capability interpret CAP --json --online`, `capability decide CAP --json`, `capability close CAP --json`, `capability supersede CAP --json` | standard output |
| `qargi-capability-brief` | 1 | `capability brief CAP --json` | standard output |
| `qargi-pack-manifest` | 1 | `packs manifest [--all] --json`, `packs manifest PROJECT ROLE --json` | standard output |

Six draft kinds of 0.3.21 are printed by the verbs of the table above: `qargi-capability` and `qargi-capability-list` (the capabilities of a project, `capability show` and `list`), `qargi-research-report` (the signals of research on one candidate, with no text a source wrote, `discover research ID --json` from the stored report), `qargi-packs-outdated` (`packs outdated`, offline from the last online check), `qargi-skill-check` (`skill lint DIR --json`, the check of a skill's front matter alone on standard output) and `qargi-checkout-inventory` (`packs check PROJECT --json`, what the runtimes read in a checkout). A verb that describes `--json` for itself in `lib/commands.py` prints its own document; the others of the research and pack verbs take the flag as any verb does and give the wrapper's object. Like every draft they have no fixtures until they are pinned.

Five draft kinds of 0.3.22 give the other verbs of discover and capability a document of their own. `discover search QUERY --json` prints `qargi-discover-search` (the entries found, best first, with the words of the query and the filters given), `discover show ID --json` prints `qargi-discover-entry` (one entry, an online one by its typed values only) and `discover recommend PROJECT --json` prints `qargi-discover-recommend` (for each role the entries recommended, whether the role has each, and the entries the project's provider cannot use, with why); `--json` does not go with `--dry-run`. `capability need|interpret|decide|close|supersede --json` print `qargi-capability-transition`: what the call did (`changed`, `audit_completed`, the note of `need --from-noticed`) and the capability whole after it, as `capability show CAP --json` prints it; `capability brief CAP --json` prints `qargi-capability-brief`, the task with its role, DONE check and scope. A refusal prints no document. The text of a summary, a reason, a next step or a task line is for reading: a reader never parses a field marked `x-text`. The capability verbs write their record (`capability-record`), the audit log and, for a note, the events of the noticed notes (`noticed-events`); an online form writes the research cache (`research-cache`) and the audit lines of the operation.

What the verbs of the draft kinds write is in the table of forms above: `local list` and `suite status` make what the setup of qargi makes where it is missing and read everything else (the registry, the run directories, the lane records and /proc, the queue directory, a waiter file of a process that is gone, which is not removed; the lock file of the queue is only probed), and `flow plan check` and `history` write nothing. See [History](history.md) for the entries of the history, which `feature verify`, `release verify` and `review check` write.

### The pack manifest

`qargi packs manifest [PROJECT ROLE | --all] --json` prints the draft kind `qargi-pack-manifest` (schema 1, since 0.3.22): `scope` (`library`, or `role` with `project` and `role` set, null otherwise) and `packs`, a row for each pack, skills before tools, each in the order of their names. Without arguments, or with `--all`, the rows are every pack of the library; with PROJECT ROLE they are the packs that `skill effective` and `tool effective` print for the role, read from `links.json`, the role's `packs_off` and each pack's record through descriptors (no record is opened by its path, so a pipe there blocks nothing); a `links.json` or answers that are not what qargi writes, or a link whose pack is no `KIND:NAME`, fail the verb (exit 1, no document). A row has `name`, `pack_kind` (`skill` or `tool`), `compatible_providers` (the record's list, or null), `content_hash` (the 16-hex hash that approval stores), `content_sha256`, `files`, `origin` and `approval` with `drift`:

- **`content_sha256`** is the SHA-256, in 64 lower-case hex digits, of one text: a line for each regular file that was read, sorted by the bytes of its path, `<exec bit> <sha256 of the file> <path>` and a newline. The exec bit is `1` when the file's mode has an execute bit (user, group or other), else `0`. The path is relative to the pack's directory, with `/` between its parts; the sha256 is of the file's bytes. The top-level `.pack.json`, the record that holds the approval, is not a file of the pack. For a tool pack the one file is its JSON file, under its own name. A pack with no file hashes the empty text.
- **`files`** has, for each file, `path`, `sha256`, `exec` and `size`, sorted as above. A symbolic link and a file that is no regular file are never followed or read: they are listed with `refused` set (`symlink`, `not-regular`; also `unreadable`, `unsafe-name` for a name that is no valid UTF-8 or holds a control character, whose path is written with the bytes escaped, `too-deep`, and `changed` for an entry, or the directory it is in, whose fstat changed while it was read), `sha256` and `size` null and `exec` false. A refused entry is no line of the text above: a pack with one is not described whole by `content_sha256`, and a reader looks at `refused` before it trusts the hash. The registry marks `refused` as open: a word a reader does not know is a refusal. `refused` is null for a file that was read.
- **`approval`** is `approved` (the record holds an approval and the content hash matches it), `drift` (it does not), `unapproved` (the record holds none) or `unverified` (the content hash could not be computed from what was read), the answer of `skill check` and `tool check` where it has one; `drift` is true exactly when `approval` is `drift`. Each pack is read once, through directory descriptors and without following a link (the library's `skills` and `tools` directories, the pack and its record included), and the files, `content_sha256` and `content_hash` all come from that one collection, never from a second read. `content_hash` is null, and the approval `unverified`, when the pack's own path or its record is refused, or when an entry the hash needs was refused (`unreadable`, `unsafe-name`, `too-deep`, `changed`).
- **`origin`** is null when the record names none, else an object of `type`, `url`, `ref`, `commit`, `path`, `id` and `version` (each a string or null) and `restored` (boolean). A URL with a user or a password is null. It says where the pack came from, never that the origin was checked: `packs outdated` does that.

The verb only reads. No file content, no credential and no path outside the library are in the document, and it writes nothing: no plan, no audit line, no lock, no file, not the library, which a configuration that has none does not get (the text form says `no packs`). A member may run it. It exits 0 whatever the approvals say, 2 for a wrong call and 70 for a document that fails its registry file.

## The refusal codes of the three verbs

| Code | Class, exit | When |
| --- | --- | --- |
| `marshal-feature-unknown` | `marshal`, 1 | the feature has no branch and no record |
| `marshal-feature-held` | `marshal`, 1 | another live lead holds the feature (`marshal check`) |
| `marshal-handoff-file` | `marshal`, 1 | the file of `--write` is refused, or cannot be written in a call that has printed no document |
| `marshal-remote-unreachable` | `marshal-remote`, 3 | the fetch of the remote of the shared records failed (`marshal check` without `--assume-unreachable-ok`; also `marshal status`, which fetches, on a machine that has never fetched from that remote, because there is no cache to answer from) |
| `marshal-remote-unfetched` | `marshal`, 1 | a `marshal status` or `marshal check` that fetches nothing (`--no-fetch`, `--no-write`, a member run) on a machine that has not fetched the switch's remote since the marshal was enabled: there is no cache to answer from, and repeating the call never cures it. The handoff does not refuse: it falls back to the local records, with `backend_fallback` true and a note line |
| `marshal-instance-invalid` | `marshal`, 1 | `QARGI_INSTANCE` is not a valid id, or the instance file of the state is malformed |
| `marshal-switch-old` | `marshal`, 1 | the marshal switch of the project was written before 0.3.11 and has to be enabled again |
| `marshal-remote-absent` | `marshal`, 1 | the repository has no remote of the name the switch keeps the shared records on |
| `marshal-refused` | `marshal`, 1 | every other rule of the marshal that stops one of the three verbs; the sentence that follows says which |

The catalogue is [Refusals](refusals.md); `qargi help refusal CODE` prints one entry. An exit status of 1 from a marshal verb with no refusal line is not a refusal of the marshal: it is one of the stops in front of it.

### The seven words

A consumer may group failures into a few words. Where a pinned verb has a code for the word, the code is the stable form; no second field repeats it.

| Word | Code of the catalogue |
| --- | --- |
| `conflict` | `marshal-feature-held` |
| `not-found` | `marshal-feature-unknown` |
| `unauthorized`, `stale`, `incomplete`, `unknown-outcome`, `unsupported-schema` | none yet: no pinned verb raises one. A word gets a row here, with a code of the catalogue, when a verb needs it |

`marshal-remote-unreachable` is none of the seven: it says that the question could not be asked and that nothing was changed, and its exit status 3 says that asking again may work. `marshal-remote-unfetched` is none of them either, and its exit status 1 says the opposite: the same call, repeated, gets the same answer until one call that fetches has run (`marshal status` without `--no-write` or `--no-fetch`).

## The manifest of the registry files

`lib/kinds/MANIFEST.json` lists every registry file of `lib/kinds/`, pinned or draft: `{"manifest": 1, "kinds": [{"kind", "status" (`pinned` or `draft`), "schema" (the integer), "sha256" (of the bytes of `lib/kinds/KIND.json`), "frozen" (the sha256 of the bytes of each frozen copy `tests/fixtures/json/KIND/vN/registry.json`, keyed by N; empty for a draft)}]}`, sorted by kind. It is not a registry file and names no kind. `python3 lib/jsonkind.py manifest` prints it and `python3 lib/jsonkind.py manifest --check` says whether the committed file is what the registry files and the frozen copies make now; `tests/test_json_registry.py` (point 7) fails when it is not, so a change of a registry file and its manifest travel in one commit. The live file of a kind may differ from the frozen copy of its integer in its envelope (the registry format added `writes` per form and `forms` without a new schema integer), and the two hashes tell a consumer so; the `document` of the two is the same apart from what the additive rules allow within one integer (a field added with an `x-since`, a word added to an `x-open` enum), which the lint checks: nothing else of the `document` may differ, and a change of any other kind is a new integer and a new frozen copy.

The release archive is `git archive` of the release tag, so `lib/kinds/MANIFEST.json` and the registry files are in it (`qargi-TAG/lib/kinds/`), and the lint fails on a file of `lib/kinds/` that `.gitattributes` marks `export-ignore`. A consumer pins the **sha256 of the manifest file of a release**:

- Take the digest of the release it qualified against: `tar -xzOf qargi-TAG.tar.gz qargi-TAG/lib/kinds/MANIFEST.json | sha256sum` (the archive itself is checked against `qargi-TAG.tar.gz.sha256` of the same release). An installed qargi prints the digest of its own manifest in the last lines of `qargi help json`.
- At run time, compare the digest of the installed manifest with the pin. Equal: every registry file, and so every schema integer, is the one the consumer qualified. Different: read the installed manifest, which says for each kind its `status`, its `schema` and the `sha256` of its file, so the consumer sees which kind changed and takes `tests/fixtures/json/KIND/vN/` of the new integer to qualify again.
- A consumer that reads some kinds only pins the `sha256` of those entries instead, or the `schema` of each; the digest of the whole file moves with every kind, a draft included.

## Qualifying a reader

`tests/fixtures/json/` is a plain tree that a consumer copies and needs nothing else of this repository for. For each kind it holds a directory for each integer (`qargi-handoff/v1/`) with the registry file as it was at the pin (`registry.json`, never changed afterwards, and in the registry format of the day it was frozen: it is judged by its `document` alone, so a reader reads its `document` and no other key), real output of qargi (`valid.json`, `valid-minimal.json` with the required fields only, and more), a file with a field the registry does not name (`valid-unknown-field.json`), one file for each way to break a document (`broken/RULE.json`) and `cases.json`, which lists every file as `{file, expect, rule, applies}`. `rules.json` gives each rule id a sentence.

- A **reader** qualifies when it accepts every file whose `expect` is `valid` and rejects every file whose `expect` is `invalid` and whose `applies` is `reader` or `both`.
- A **writer** qualifies when it prints no file whose `expect` is `invalid`. The files whose `applies` is `writer` (a number written `1.0` or `3.0`, an integer beyond 2^53 - 1, `NaN`, a key written twice) are the ones most parsers take without a word, so a reader may accept them and qargi never prints them.
- `broken/enum-unknown.json` puts a word outside a **closed** enum. A word outside an `x-open` enum is not a break (a reader treats it as `unknown`), so no file closes one: the lint fails on a fixture that does.
- The files of `qargi-refusal` are the whole line with its prefix (`qargi-refusal/1 {...}`); two broken files break the prefix.
- When a kind changes in a way that raises its integer, the old directory stays and a new one is made, so that a reader of the old integer keeps qualifying. The lint holds the old directory to the registry file frozen in it, so it cannot drift. A new `registry.json` is the live file of its integer copied byte for byte (`python3 tests/test_json_registry.py --freeze` writes it where there is none and never rewrites one), and the live `document` of that integer is its `document` plus only what the additive rules allow (a field with an `x-since`, a word of an `x-open` enum), for as long as the integer lasts; the live file may differ from it in its envelope only, and the manifest lists the hash of each.

qargi's own checks are `python3 tests/test_json_registry.py` (the registry files are well formed, every fixture, of the live integer and of each older one, is what `cases.json` says and none closes an `x-open` enum, the live registry is the frozen copy plus additions that keep the integer, every field is in a fixture, the frozen copies equal the ones at the last release tag, the manifest is what the registry files make now) and `bash tests/test_json_live.sh`, which runs every pinned verb on both backends of the marshal and validates its real output against the registry.
