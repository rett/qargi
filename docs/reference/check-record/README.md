# Check records: `check-record/v2`

A check record says: this git commit was tested with this list of checks, and the result was this. It is an [in-toto Statement v1](https://github.com/in-toto/attestation/blob/main/spec/v1/statement.md) in a [DSSE envelope](https://github.com/secure-systems-lab/dsse/blob/master/envelope.md), signed with an SSH key. `qargi gate` writes these records and is the reference implementation. Any program may write and read them.

- [Which page to read](#which-page-to-read)
- [An example](#an-example)
- [How records are used](#how-records-are-used)
- [What other tools can do with a record](#what-other-tools-can-do-with-a-record)
- [Known limits](#known-limits)
- [Version 1 and version 2](#version-1-and-version-2)

## Which page to read

| You want to | Read |
|---|---|
| check a record of somebody else, step by step | [Check a record without qargi](../../start/check-a-record.md) |
| use `qargi gate` in a project | [The exact-tree gate](../../flow/gate.md) |
| know the file, its fields and its signature | [The statement](statement.md) |
| know how a run is made, how records are kept and shared, and when a CI accepts a commit | [Runs, ledger and CI](ledger-and-ci.md) |
| write an implementation or a verifier | both of these, then the [conformance suite](../../../tests/conformance/check-record/README.md) |

The last two pages, the statement and the ledger document, are the specification. Where another text differs from them, they decide.

## An example

This is the statement of a passing record from [`examples/check-record/`](../../../examples/check-record/), without some of its fields and with long hashes cut short. In the file it is one line in base64, beside its signature.

```json
{
  "_type": "https://in-toto.io/Statement/v1",
  "subject": [{"digest": {"gitCommit": "9d0f2693761438b67cd41d1d94d2463fc284ea3b"}}],
  "predicateType": "https://qargi.rettware.com/check-record/v2",
  "predicate": {
    "result": "pass",
    "key": {
      "tree": "498f305b139876d34cecc1cd79c6eaaf88c6af09",
      "base": "6a8b21ce5bfb7fca7154569c6dbf08d9098e3bbc",
      "checksDigest": "c6fcd957...",
      "env": "none"
    },
    "steps": [{"name": "test", "command": "python3 -B test_calc.py", "result": "pass", "exit": 0, "seconds": 0, "reason": null}],
    "runner": {"host": "example-host", "signer": "example-signer", "tool": "qargi-gate/0.3.25"},
    "seq": 1, "prev": "807ab4a5...",
    "ledgerSeq": 3, "ledgerPrev": "807ab4a5...", "treePrev": "807ab4a5..."
  }
}
```

- `subject` is the commit that was tested.
- `key` says what the result counts for: the content (`tree`), the commit it was made on (`base`), the list of checks and the name of the run environment.
- The last two lines name earlier records by their hash, so a record that was taken away shows as long as a later one names it.

To read a record: `jq '.payload | @base64d | fromjson' RECORD.json`.

## How records are used

- A run writes a `pending` record before the first check and a `pass` or `fail` record at its end. When it breaks off before the first check, it ends with `aborted`, which is no verdict.
- A fail is final: in the ledger that holds it, the same content on the same base and run environment is not tested again with the same checks, and no option passes over it. A CI refuses that content, on that base and run environment, once the fail is on the remote.
- The records lie in a directory, the **ledger**. They can be shared through the git remote, under `refs/check-record/2/TREE`.
- A CI accepts a commit only after it has looked at all records of its tree. One file never decides: the signature of a `fail` is as good as that of a `pass`, and one file does not show that another is missing.

## What other tools can do with a record

| | Read the record | Check the signature |
|---|---|---|
| common in-toto and DSSE libraries | yes | no: it is an SSH signature |
| `ssh-keygen`, with the few lines of shell in [The statement, section 4](statement.md#4-the-signature) | no | yes |
| `qargi gate`, and the verifier [`verify-record.py`](../../../tests/conformance/check-record/verify-record.py), which shares no code with it | yes | yes |

Whether a commit may land takes the rules of [Runs, ledger and CI, section 11](ledger-and-ci.md#11-verification-and-the-verdict). A tool that looks only at the signature, the type and the subject takes a failed run for a good one.

## Known limits

- A record proves what the holder of a listed key signed. Whoever has the key can sign a pass for checks that never ran.
- Anyone who can push to the remote can block a commit with a wrong record, and can rewrite the record refs. They cannot get a commit accepted with a record that no listed key signed.
- A fail can go unnoticed when it is taken away together with every record that names it, as long as a pass is left that does not descend from it.
- Two machines that test the same content on the same base without knowing of each other can block it. A new commit with other content is the way on.
- A damaged record of which no copy exists keeps its ledger closed until a person puts its whole `check-record-2` directory aside. [When a record is damaged](../../flow/gate.md#when-a-record-is-damaged) says how, and what that costs.

[Runs, ledger and CI, section 14](ledger-and-ci.md#14-stated-limits) has the whole list.

## Version 1 and version 2

These pages describe version 2, the first one with a published specification. Version 1 had another form and is not readable here. The differences that matter to someone who has records of version 1:

| | Version 1 | Version 2 |
|---|---|---|
| a record | two files, `NNNN.RESULT.json` and its `.sig` | one file, `NNNN.RESULT.json`, with the signature inside |
| the form | JSON of its own | an in-toto statement in a DSSE envelope |
| in the ledger | `check-record-1/` | `check-record-2/` |
| on the remote | `refs/check-record/1/TREE` | `refs/check-record/2/TREE` |
| a line of `allowed_signers` | `namespaces="check-record/1"` | `namespaces="check-record/2"` |

- A record of version 1 is never read, and it blocks: a run, a merge and a CI refuse content that has one for the same base and run environment, whatever its result. Otherwise an old fail would disappear.
- A project that lists signers for version 1 has to set up its list again, in the order of [Runs, ledger and CI, section 9.5](ledger-and-ci.md#95-records-of-version-1).

A later change after which a reader would judge a record differently gets a new version, with another type, another signature namespace and another place in the ledger and on the remote.
