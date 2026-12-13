# What a managed lead reads, writes and must not reach

A managed lead runs in a sandbox that the supervising layer builds (the [lead seat contract](lead-seat.md), its Roots and R101).
`qargi paths` gives that layer what it needs from qargi as data, so that a sandbox profile and a network allow-list are not written
from the code: what qargi reads, writes and runs for a project, which network destination it contacts and what must not be reachable.
The lead seat itself is not built; the verb reads its marker and its assignment as the contract describes them.

## qargi paths

`qargi paths --json [--project PROJECT]` prints one document of the kind `qargi-paths` (`lib/kinds/qargi-paths.json`, a draft;
`qargi help json qargi-paths`). Without `--json` it prints the same data as text. It writes nothing and contacts nothing: every value
is read from the environment, the project's answers, the seat's assignment, the install record and the lead's registry of runs, and
git is asked only for what it reads locally. The document is validated against the kind before it is printed.

The document has these sections:

- `roots`: `QARGI_HOME`, `TOOL` (the running tool), `REPO` (the repository; the clone of the assignment on a seated project), `WORK`
  (the work tree the call runs in, else the repository), `TMP` (`TMPDIR`, else `/tmp`) and `SYSTEM` (`/`). Every path is stated
  against the root qargi resolved it against; a location moved away from its root (by `QARGI_CONF`, `QARGI_STATE`, an answer or the
  assignment) is stated against `SYSTEM`.
- `paths`: one entry per path, with its role, type, access (`read`, `write`, `read-0600` or `execute`), whether the sandbox must
  provide it, the directory entry it lies `within`, and its `writers`. The configuration is listed file by file and never as one
  directory, and nothing below its credentials directory is listed. `instances.json` and `agents.json` of the configuration and
  `sessions.json` of the state must exist before a read-only bind: qargi's setup makes them when they are missing, and a read-only
  bind refuses that write.
- `programs`: the programs qargi starts, whether each is required, and the path it resolves to here. The owner's signatures are
  checked with a `git` and an `ssh-keygen` of a fixed list of system paths, never from `PATH`.
- `network`: on a seated project nothing, since a managed lead fetches from the seat's mirror; on a project without a seat at most
  the one remote of the origin's fetch URL, when it is an https address, read only and with no credential (a credential in the
  address is removed); without `--project` nothing.
- `forbidden`: what must not be reachable in a managed lead, one entry for each id, with the check of lead-seat R101 that it makes
  (its `qualification`).

The entries come from one table, `lib/paths_doc.py`, and from the code's own resolution of each directory: `lib/paths.py` (and
`lib/lib.sh`, which resolves the same places), the defaults of `qargi gate`, the owner signers file as `lib/owner_sig.py` finds it,
the resources of each runtime the project uses (its skills and agents directories in the work tree, and the link target of its
memory tier), the exclude file git reads, and the directories of the registered runs. `tests/test_paths_json.py` runs qargi's verbs
in a scratch qargi home and checks that every path they make lies at or below an entry.

`writers` are the verbs of the owner's class (lead-seat R51) that write the path, from one table of the module, `OWNER_WRITES`: a
sandbox that keeps the path read only refuses them. The test holds the table against `lib/commands.py`: every verb in it is a verb,
and every verb that takes `--approved` is either in it or named as one that writes no entry a sandbox binds read only.

A project is seated when its answers hold the seat marker `marshal.seat` (lead-seat R1, R16). Its document then has the entries of
the assignment directory and the projection directory (from the marker), the mirror (the field `mirror` of the seat's assignment,
R19) and the spool (R32). A marker that is present and invalid is never read as unseated, and an assignment that cannot be read or
names no mirror leaves the mirror unknown: both are refused.

| Exit | Meaning |
| --- | --- |
| 0 | printed |
| 1 | the project's answers, its seat marker, the seat's assignment or a runtime's definition cannot be read; nothing is printed |
| 2 | a usage error, or a project that is not stored |
| 70 | the document does not validate against the kind (a defect); nothing is printed |
