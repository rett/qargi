# Check a record without qargi

qargi runs a project's checks on one exact version of its files and writes down what happened, with a signature. That note
is a **record**. This page shows how to check a record without installing qargi, with git, OpenSSH and one Python script.

- [What a record is](#what-a-record-is)
- [What you need](#what-you-need)
- [Check the example](#check-the-example)
- [What the two checks prove](#what-the-two-checks-prove)
- [What neither proves](#what-neither-proves)
- [In your own CI](#in-your-own-ci)
- [SLSA provenance and in-toto attestations](#slsa-provenance-and-in-toto-attestations)

## What a record is

A record is two files: a JSON file, and beside it a signature of that file's bytes. Here is the passing record of the
example below. The file itself is one line; here it is split over several, and long values are cut short with `...`.

```json
{"schema":"check-record/1","result":"pass",
 "key":{"tree":"92c5031c...","base":"fb29a38d...","checks_digest":"6a0da13c...","env":"none"},
 "subject":{"commit":"bdebbec5...","object_format":"sha1","parents":["fb29a38d..."]},
 "checks":{"file_sha256":"2d97d606...","ignored_paths":[],"pins":[]},
 "steps":[{"name":"test","command":"python3 -B test_calc.py","exit":0,"result":"pass","seconds":0}],
 "runner":{"signer":"example-signer","sandbox":{"id":"default","sha256":"aa0e0418..."},"tool":"qargi-gate/0.3.24"},
 "seq":1,"prev":"206c6a56...","ledger_seq":3,"ledger_prev":"206c6a56...","tree_prev":"206c6a56..."}
```

The record claims this: the steps of this checks file ran on this tree, made on top of this base, in this sandbox, and all
of them passed.

| Field | Meaning |
|---|---|
| `tree` | git's id for one exact set of files. Change one byte of one file and the id changes. |
| `subject` | the commit that was checked, and its parents. When qargi merges after the check, it makes a new commit with the same files and parents, so your branch shows another commit id. |
| `base` | the commit the change was made on top of. It is the first one in `parents`. The commit that `qargi try` checks is a merge, so its record lists two parents: the first is the base (`main` before the merge), the second is the change. |
| `checks_digest`, `file_sha256` | hashes of the **checks file**, the list of commands to run. |
| `env` | the **environment name**: a name the project chose for the kind of machine, `none` when it does not tell them apart. |
| `signer` | the name of the key that signed. |
| `sandbox` | the closed-off place the commands ran in: no network, and most of the machine hidden or read-only. Its **sandbox profile** is the file with these rules; the record holds the name and hash of that file. |
| `seq`, `prev`, `ledger_seq`, `ledger_prev`, `tree_prev` | links to earlier records, each by number or by hash. Together they form a chain. The **ledger** is the directory that holds all of a project's records. |

Before the checks start, a `pending` record is written, so that a run that dies leaves a trace. The run ends with a `pass`
or a `fail` record, or with `aborted` when it broke before the first check started.

## What you need

- git, `ssh-keygen` (part of OpenSSH) and python3 3.11 or newer, on Linux or a similar system with the usual shell tools.
- One script from this repository:
  [`tests/conformance/check-record/verify-record.py`](../../tests/conformance/check-record/verify-record.py). It is the
  **verifier**. It uses no code of qargi, only Python's standard library, `git` and `ssh-keygen`. Read it before you run
  it: it is about 1,900 lines, and the text at its top says what it checks.

Get the files with `git clone https://github.com/rett/qargi && cd qargi`. Cloning runs none of the project's code.

## Check the example

[`examples/check-record/`](../../examples/check-record/) is a small project that does not use qargi. It holds:

- `make-repo.sh`: plain git commands that build a repository of three commits. The dates and authors are fixed, so the ids
  are the same on every machine. Branch `good` adds a function. Branch `broken` adds it and breaks another one.
- `checks.txt`: the checks file, one test command.
- `allowed_signers`: the public keys you accept. `sandbox_profiles` and `envs`: the sandbox profiles and environment names
  you accept.
- `records/`: the records of one failed run (`broken`) and one passing run (`good`).

The records were signed with a key that was made for this example and then thrown away; only its public half is here, in
`allowed_signers`.

Run the blocks below in order, in one shell, from the top of your clone. They write only to temporary directories.

**1. Build the repository the records speak of.**

```sh
cd examples/check-record
repo=$(mktemp -d)
sh make-repo.sh "$repo"
```

```text
broken fba67353e5c838939ba2fcc7d321a6080102fd1a
good bdebbec5f65870b480d6cb5a468148db8052fd5d
main fb29a38dfa81bdf5ffdf839cc51803dfcec3c6fa
```

**2. Check the signature of the passing record.** The record's path holds long ids, so let the shell find it.

```sh
pass=$(find records -name '*.pass.json')
ssh-keygen -Y verify -f allowed_signers -I example-signer -n check-record/1 -s "$pass.sig" < "$pass"
```

```text
Good "check-record/1" signature for example-signer with ED25519 key SHA256:eFkMqka6...
```

The last value, the fingerprint of the key, is cut short here; yours is longer.

**3. Check the record against the repository and the checks file.** The verifier reads all records of one run's directory.

```sh
python3 -I ../../tests/conformance/check-record/verify-record.py key "$(dirname "$pass")" \
  --repo "$repo" --require-objects --trust . --checks checks.txt
```

```text
ok 0000.pending.json
ok 0001.pass.json
verdict pass
```

`--require-objects` makes a commit that is missing from the repository an error. `--trust .` names the directory that holds
the three lists of what you accept: `allowed_signers`, `sandbox_profiles` and `envs`. Here that is the current directory.

The lines that `qargi try --verify-lines` prints have no `--trust`. The verifier then reads the lists from the project itself,
from `.check-record/` in the base commit. `qargi try` made that project, its lists and the signing key a moment before, so
that check shows only that the record fits together, not that somebody you trust signed it.

**4. Do the same for the failed run.** The record is genuine, and what it says is `fail`.

```sh
fail=$(find records -name '*.fail.json')
python3 -I ../../tests/conformance/check-record/verify-record.py key "$(dirname "$fail")" \
  --repo "$repo" --require-objects --trust . --checks checks.txt
```

```text
ok 0000.pending.json
ok 0001.fail.json
verdict fail
```

**5. Check the chain across all records.**

```sh
python3 -I ../../tests/conformance/check-record/verify-record.py audit records
```

```text
audit intact 4
```

**6. Change one character.** Work on a copy. Here the step's exit status `0` becomes `1`.

```sh
work=$(mktemp -d)
cp -R records "$work/"
copy=$(find "$work/records" -name '*.pass.json')
sed 's/"exit":0/"exit":1/' "$pass" > "$copy"
python3 -I ../../tests/conformance/check-record/verify-record.py key "$(dirname "$copy")" \
  --repo "$repo" --require-objects --trust . --checks checks.txt || echo "the verifier exits with status $?"
ssh-keygen -Y verify -f allowed_signers -I example-signer -n check-record/1 -s "$copy.sig" < "$copy" >/dev/null 2>&1 ||
  echo "ssh-keygen refuses the signature too"
```

```text
ok 0000.pending.json
invalid 0001.pass.json: step test is pass but its exit is not 0, it has a reason, or it has no seconds; a pass record has a step that is not pass with exit 0
verdict invalid
the verifier exits with status 1
ssh-keygen refuses the signature too
```

**7. Remove the temporary directories.**

```sh
rm -rf "$repo" "$work"
```

## What the two checks prove

**`ssh-keygen`** proves that these bytes were signed by a key listed in `allowed_signers` under the name you gave, for this
purpose (`check-record/1`) and no other. It does not read the record.

**The verifier**, called as above, also checks that:

- the record is well formed;
- its tree and base are those of the commit in your repository;
- the checks file you hold has the hash the record names, and the same steps;
- each record of the run follows the one before it;
- the signer, the sandbox profile and the environment name are on your lists.

`audit` checks that the chain across all records in the directory has no gap and no changed link. Neither program runs the
checks again.

## What neither proves

- That the checks are good ones. A test that tests nothing passes.
- That the machine that ran them was honest. Whoever holds the signing key can sign a false record, and can name a sandbox
  that was never used.
- That no record was held back. A deleted record shows only when a later record names it.
- That you should trust the signer. That is what `allowed_signers` says, and the file is yours to keep. In this example the
  list comes with the records, so the check shows only that they fit together. In a real project, take the list from a
  revision you already trust, not from the change you are checking.

## In your own CI

What exists today:

- `qargi gate run --remote` sends a tree's records to your remote, under `refs/check-record/1/TREE`, outside your branches.
- The verifier has a `ci` mode, which reads those records and decides whether to accept a commit.
- There is no ready-made CI job, and qargi's own commands for finishing a branch do not read records yet.

[The exact-tree gate](../flow/gate.md) describes the records, the trust lists and the ref. The rules a record must meet are
tested by the [conformance suite](../../tests/conformance/check-record/README.md).

## SLSA provenance and in-toto attestations

An **attestation** is a signed statement about a piece of software.
[in-toto](https://github.com/in-toto/attestation/blob/main/spec/v1/statement.md) defines a common form for one: a
**subject** (what the statement is about, named by hash) and a **predicate** (what is said about it).
[SLSA](https://slsa.dev/spec/) is a framework for supply-chain security that defines predicates of its own.

| | check record | in-toto [test result](https://github.com/in-toto/attestation/blob/main/spec/predicates/test-result.md) | SLSA [build provenance](https://slsa.dev/spec/v1.2/build-provenance) | SLSA [verification summary](https://slsa.dev/spec/v1.2/verification_summary) |
|---|---|---|---|---|
| says | declared checks ran on a git tree and passed or failed | tests ran on a subject, with their result | how an artifact was built | a verifier checked an artifact or a source revision against a policy |
| subject | a git tree, with its parent commit | named by hash; `gitTree` and `gitCommit` are [defined hash names](https://github.com/in-toto/attestation/blob/main/spec/v1/digest_set.md) | the built artifact | the artifact, or the source revision |
| what was run | hash of the checks file and pinned files; each step's command and exit status | `configuration` | `buildDefinition` | `policy` names what was applied |
| result | `pass`, `fail` | `PASSED`, `WARNED`, `FAILED` | none | `PASSED`, `FAILED` |
| signature | an SSH signature of the file's bytes, in a file beside it | an [envelope](https://github.com/in-toto/attestation/blob/main/spec/v1/envelope.md) around the statement | an envelope | an envelope |

A record also holds what these three define no field for: the parent as part of what was checked, and the chain to earlier
records. qargi adds the rule that a fail is final: the same tree, parent and checks are not run
again.

- A check record is not SLSA provenance. Nothing is built and no artifact is named. It does not describe a build platform,
  and qargi claims no SLSA level for a project that uses it.
- Its nearest relative is an in-toto statement whose subject is the git tree and whose predicate is a test result. A record
  has what such a statement needs. It also has things the predicate has no field for, and a translation would lose them.
- qargi writes no in-toto statement today. The record's signature cannot be carried over: the recommended envelope,
  [DSSE](https://github.com/secure-systems-lab/dsse/blob/master/protocol.md), signs the statement's type together with its
  bytes, not the bare bytes of a record. A translated record has to be signed again, by someone who checked the original
  first.
