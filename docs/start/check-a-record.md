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

A record is one file: an **envelope** in JSON that holds a **statement** and a signature over it, both in base64. The
statement has the form of an [in-toto Statement](https://github.com/in-toto/attestation/blob/main/spec/v1/statement.md),
and the envelope is the one of [DSSE](https://github.com/secure-systems-lab/dsse/blob/master/protocol.md). The type of the
statement, `check-record/v2`, is qargi's own and no common
standard. Its [specification](../reference/check-record/README.md) is part of this repository.

Here is the statement of the passing record of the example below. In the file it is one line; here it is split over
several, without all of its fields, and long values are cut short with `...`.

```json
{"_type":"https://in-toto.io/Statement/v1",
 "subject":[{"digest":{"gitCommit":"9d0f2693..."}}],
 "predicateType":"https://qargi.rettware.com/check-record/v2",
 "predicate":{"result":"pass",
  "key":{"tree":"498f305b...","base":"6a8b21ce...","checksDigest":"c6fcd957...","env":"none"},
  "parents":["6a8b21ce..."],
  "checks":{"fileSha256":"2d97d606...","ignoredPaths":[],"pins":[]},
  "steps":[{"name":"test","command":"python3 -B test_calc.py","exit":0,"result":"pass","seconds":0}],
  "runner":{"signer":"example-signer","sandbox":{"id":"default","sha256":"aa0e0418..."},"tool":"qargi-gate/0.3.25"},
  "seq":1,"prev":"807ab4a5...","ledgerSeq":3,"ledgerPrev":"807ab4a5...","treePrev":"807ab4a5..."}}
```

The record claims this: the steps of this checks file ran on this tree, made on top of this base, in this sandbox, and all
of them passed.

| Field | Meaning |
|---|---|
| `tree` | git's id for one exact set of files. Change one byte of one file and the id changes. |
| `subject` | the commit that was checked. When qargi merges after the check, it makes a new commit with the same files and parents, so your branch shows another commit id. |
| `base` | the commit the change was made on top of. It is the first one in `parents`. The commit that `qargi try` checks is a merge, so its record lists two parents: the first is the base (`main` before the merge), the second is the change. |
| `checksDigest`, `fileSha256` | hashes of the **checks file**, the list of commands to run. |
| `env` | the **environment name**: a name the project chose for the kind of machine, `none` when it does not tell them apart. |
| `signer` | the name of the key that signed. |
| `sandbox` | the closed-off place the commands ran in: no network, and most of the machine hidden or read-only. Its **sandbox profile** is the file with these rules; the record holds the name and hash of that file. |
| `seq`, `prev`, `ledgerSeq`, `ledgerPrev`, `treePrev` | links to earlier records, each by number or by the hash of the statement. Together they form a chain. The **ledger** is the directory that holds all of a project's records. |

Before the checks start, a `pending` record is written, so that a run that dies leaves a trace. The run ends with a `pass`
or a `fail` record, or with `aborted` when it broke before the first check started.

## What you need

- git, `ssh-keygen` (part of OpenSSH) and python3 3.11 or newer, on Linux or a similar system with the usual shell tools.
- One script from this repository:
  [`tests/conformance/check-record/verify-record.py`](../../tests/conformance/check-record/verify-record.py). It is the
  **verifier**. It uses no code of qargi, only Python's standard library, `git` and `ssh-keygen`. Read it before you run
  it: it is about 2,000 lines, and the text at its top says what it checks.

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
broken 33659c98d50b567937c310238cd2c35b2762af52
good 9d0f2693761438b67cd41d1d94d2463fc284ea3b
main 6a8b21ce5bfb7fca7154569c6dbf08d9098e3bbc
```

**2. Check the signature of the passing record.** The record's path holds long ids, so let the shell find it. The signature
covers the statement behind a short header with its type and length, so the small script takes the envelope apart and writes
both into files: `pae`, what was signed, and `sig`, the signature.

```sh
pass=$(find records -name '*.pass.json')
parts=$(mktemp -d)
cat > "$parts/open.py" <<'EOF'
import base64, json, sys
record, out = sys.argv[1:]
envelope = json.load(open(record))
statement = base64.b64decode(envelope["payload"])
header = b"DSSEv1 28 application/vnd.in-toto+json %d " % len(statement)
open(out + "/pae", "wb").write(header + statement)
open(out + "/sig", "wb").write(base64.b64decode(envelope["signatures"][0]["sig"]))
EOF
python3 -I "$parts/open.py" "$pass" "$parts"
ssh-keygen -Y verify -f allowed_signers -I example-signer -n check-record/2 -s "$parts/sig" < "$parts/pae"
```

```text
Good "check-record/2" signature for example-signer with ED25519 key SHA256:f7pVrFn+...
```

The last value, the fingerprint of the key, is cut short here; yours is longer. To read the statement, print `pae`:
`cat "$parts/pae"`.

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

**6. Change one character.** Work on a copy. Here the step's exit status `0` becomes `1`, inside the statement, and the
envelope keeps its signature.

```sh
work=$(mktemp -d)
cp -R records "$work/"
copy=$(find "$work/records" -name '*.pass.json')
cat > "$parts/change.py" <<'EOF'
import base64, json, sys
text = open(sys.argv[1]).read()
payload = json.loads(text)["payload"]
changed = base64.b64decode(payload).replace(b'"exit":0', b'"exit":1')
open(sys.argv[1], "w").write(text.replace(payload, base64.b64encode(changed).decode()))
EOF
python3 -I "$parts/change.py" "$copy"
python3 -I ../../tests/conformance/check-record/verify-record.py key "$(dirname "$copy")" \
  --repo "$repo" --require-objects --trust . --checks checks.txt || echo "the verifier exits with status $?"
python3 -I "$parts/open.py" "$copy" "$parts"
ssh-keygen -Y verify -f allowed_signers -I example-signer -n check-record/2 -s "$parts/sig" < "$parts/pae" >/dev/null 2>&1 ||
  echo "ssh-keygen refuses the signature too"
```

```text
ok 0000.pending.json
invalid 0001.pass.json: the step test passed, and exit is not 0, seconds is missing or a reason is there
verdict invalid
the verifier exits with status 1
ssh-keygen refuses the signature too
```

**7. Remove the temporary directories.**

```sh
rm -rf "$repo" "$parts" "$work"
```

## What the two checks prove

**`ssh-keygen`** proves that this statement was signed by a key listed in `allowed_signers` under the name you gave, for this
purpose (`check-record/2`) and no other. It does not read the statement, and a `fail` has as good a signature as a `pass`.

**The verifier**, called as above, also checks that:

- the envelope, the statement and the signature have the one form that a record may have;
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

- `qargi gate run --remote` sends a tree's records to your remote, under `refs/check-record/2/TREE`, outside your branches.
- The verifier has a `ci` mode, which reads those records and decides whether to accept a commit.
- There is no ready-made CI job, and qargi's own commands for finishing a branch do not read records yet.

[The exact-tree gate](../flow/gate.md) describes the records, the trust lists and the ref. The rules a record must meet are
in the [specification](../reference/check-record/README.md) and tested by the [conformance suite](../../tests/conformance/check-record/README.md).

## SLSA provenance and in-toto attestations

An **attestation** is a signed statement about a piece of software.
[in-toto](https://github.com/in-toto/attestation/blob/main/spec/v1/statement.md) defines a common form for one: a
**subject** (what the statement is about, named by hash) and a **predicate** (what is said about it). A check record has
this form, with a predicate type of qargi's own. [SLSA](https://slsa.dev/spec/) is a framework for supply-chain security that
defines predicates of its own.

| | check record | in-toto [test result](https://github.com/in-toto/attestation/blob/main/spec/predicates/test-result.md) | SLSA [build provenance](https://slsa.dev/spec/v1.2/build-provenance) | SLSA [verification summary](https://slsa.dev/spec/v1.2/verification_summary) |
|---|---|---|---|---|
| says | declared checks ran on a git tree and passed or failed | tests ran on a subject, with their result | how an artifact was built | a verifier checked an artifact or a source revision against a policy |
| subject | a git commit; the predicate names its tree and its parents | named by hash; `gitTree` and `gitCommit` are [defined hash names](https://github.com/in-toto/attestation/blob/main/spec/v1/digest_set.md) | the built artifact | the artifact, or the source revision |
| what was run | hash of the checks file and pinned files; each step's command and exit status | `configuration` | `buildDefinition` | `policy` names what was applied |
| result | `pass`, `fail` | `PASSED`, `WARNED`, `FAILED` | none | `PASSED`, `FAILED` |
| signature | an SSH signature in an envelope around the statement | an [envelope](https://github.com/in-toto/attestation/blob/main/spec/v1/envelope.md) around the statement | an envelope | an envelope |

A record also holds what these three define no field for: the tree and the parent for which the result counts, and the chain to
earlier records. qargi adds the rule that a fail is final: in one ledger, the same tree, parent and checks are not run again.

- A check record is not SLSA provenance. Nothing is built and no artifact is named. It does not describe a build platform,
  and qargi claims no SLSA level for a project that uses it.
- Its nearest relative is in-toto's test result. The predicate of a record is another one, because it has things that the test
  result has no field for.
- **Other tools can load a record, and that is not enough.** A tool that reads in-toto statements finds the commit, the type
  and the result. It does not know this signature, which takes `ssh-keygen`. It does not look for a later `fail` or a missing
  record either: that takes the verifier and all records of the tree.
