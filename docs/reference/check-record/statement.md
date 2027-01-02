# check-record/2: the statement

This predicate type says: on this git commit, a declared list of checks started, passed, failed or broke off. The statement is an [in-toto Statement v1](https://github.com/in-toto/attestation/blob/main/spec/v1/statement.md) in a [DSSE envelope](https://github.com/secure-systems-lab/dsse/blob/master/envelope.md), signed with an SSH key. [The introduction](README.md) shows an example.

This page describes the file, its fields and its signature. How the checks run, how the files form a ledger, and when a CI accepts a commit is in a second document, [runs, ledger and CI](ledger-and-ci.md), called the **ledger document** here. Its section 6 defines how a run is made and its section 11 what counts as a pass. A single file never does: read section 5 before you decide anything with one.

MUST, MUST NOT, SHOULD, SHOULD NOT and MAY are normative. What is marked *informative* is not.

## 1. Terms

- **TYPE**: the predicate type of this version, `https://qargi.rettware.com/check-record/v2`. It is a name. Checking a record never needs to fetch it.
- **oid**: a git object id in lowercase hex, 40 characters in a sha1 repository and 64 in a sha256 one.
- **hex64**: 64 lowercase hex characters, a sha256.
- **printable ASCII**: the bytes 0x20 to 0x7E, the space included.
- **statement**: the exact bytes that the envelope carries as its payload.
- **record**: one envelope file with its statement. **The hash of a record** is the sha256 of its statement, never of the file.
- **principal**: the name of a signer. It matches `[A-Za-z0-9][A-Za-z0-9._+@-]{0,127}`.

## 2. The file

A record is one file with exactly these bytes, in one line and with no newline at its end:

```
{"payload":"PAYLOAD","payloadType":"application/vnd.in-toto+json","signatures":[{"keyid":"","sig":"SIG"}]}
```

- PAYLOAD is the base64 of the statement. SIG is the base64 of the armored signature (section 4). Both use the standard alphabet (`+` and `/`), with padding, without line breaks, and with the unused bits zero: encoding the decoded bytes again gives the same text.
- `keyid` is always the empty string. DSSE treats it like a missing one, and some libraries do not load an envelope without the field. The signer is named in the statement.
- The statement is at most 1048576 bytes, so the file is at most 1398616.
- A reader MUST refuse every other file: another or an additional field, another order, whitespace, a second signature, the URL-safe alphabet. DSSE allows these. They are refused here because the envelope is not signed: bytes that anyone can change would give one record many files.
- A reader MUST decode PAYLOAD once, verify the signature over these bytes, and parse the same bytes.

### 2.1 Canonical JSON

The statement is JSON in one byte form:

- the keys of every object sorted bytewise, and no key twice;
- separators `,` and `:`, with no whitespace;
- ASCII only, with `"` and `\` escaped as `\"` and `\\`. Every string of a valid statement is printable ASCII, so no other escape occurs;
- integers from 0 to 9007199254740991 only, without a leading zero, a sign, a fraction or an exponent;
- no newline at the end.

A statement that differs from the canonical form of its own parse is not valid.

## 3. The statement

An object with exactly these four fields:

| Field | Value |
|---|---|
| `_type` | `"https://in-toto.io/Statement/v1"` |
| `subject` | `[{"digest":{"gitCommit":OID}}]`: a list with exactly one entry, which has only the field `digest`, which has only the field `gitCommit`. OID is the commit that was checked. |
| `predicateType` | TYPE |
| `predicate` | the object of section 3.1 |

*Informative:* the tree and the base stand in the predicate and not in the subject. A subject matches when any of its digests matches. With the tree there, another tool would take a pass for every commit with that tree, whatever it was made on.

### 3.1 The predicate

An object with exactly these fields. All of them are always there; a field without a value is `null`. A reader MUST refuse a predicate with another field.

| Field | Type | Meaning |
|---|---|---|
| `result` | `"pending"`, `"pass"`, `"fail"` or `"aborted"` | `pending`: the run started. `pass` and `fail`: it ended. `aborted`: it broke off before the first step, which is no verdict. |
| `key` | object | `{"tree": oid, "base": oid or null, "checksDigest": hex64, "env": string}`: what the result counts for. `base` is the first parent of the commit, null for a root commit. `env` is the name that the project gave to the run environment; it matches `[A-Za-z0-9._-]{1,64}` and is neither `.` nor `..`. |
| `parents` | list of oid | all parents of the commit, in their order |
| `checks` | object | `{"fileSha256": hex64, "pins": [{"name": string, "sha256": hex64}, ...], "ignoredPaths": [string, ...]}`: the checks file, the files outside the tree that the steps ran, and the paths where the steps may leave ignored files |
| `steps` | list | one object for each step, in the order of the checks file: `{"name": string, "command": string, "result": "pass", "fail" or "not-run", "exit": int from 0 to 255 or null, "seconds": int or null, "reason": string or null}` |
| `failedStep` | null or string | the name of the step that failed |
| `reason` | null or string | why the run failed or broke off |
| `ignored` | list | the ignored files that were there after the last step: `{"path": string, "type": "file" or "symlink", "sha256": hex64}` |
| `runner` | object | `{"host": string, "sandbox": {"id": string, "sha256": hex64}, "shell": string, "signer": principal, "tool": string}` |
| `runId` | 32 lowercase hex characters | the same in all records of one run |
| `seq` | int, 0 to 9999 | position in the chain of the key |
| `prev` | null or hex64 | the hash of record `seq` - 1 of the same key |
| `ledgerSeq` | int | position in the ledger that holds the record |
| `ledgerPrev` | null or hex64 | the hash of the record before it in that ledger |
| `treePrev` | null or hex64 | the hash of the latest record for the same tree that the writer knew |
| `startedAt` | string | when the run started, `YYYY-MM-DDTHH:MM:SSZ` in UTC. The later records of a run repeat the value of its `pending` record; a reader does not check that. |
| `endedAt` | null or string | when the run ended, in the same form. In an interrupted fail (section 3.3) it is when that record was written. |
| `log` | null or object | `{"sha256": hex64, "bytes": int}` of the log of the run |

### 3.2 The checks digest

`key.checksDigest` is the sha256 of these bytes, with no newline at the end:

```
{"file_sha256":"HEX","pins":[{"name":"NAME","sha256":"HEX"},...],"schema":"check-record/2"}
```

The values are `checks.fileSha256` and `checks.pins`. Without pins the list is `[]`. The field names here are the ones shown, not those of the predicate.

Example. The checks file is `# example\n!ignored build/\nbuild make build\ntest "$GATE_PINS/run-tests.sh"\n`, with the sha256 `1c79dfe7a1e8e76f93c656fde8968a1800f711514e18567ce11d66d92cf46667`. The one pin `run-tests.sh` is `#!/bin/sh\nexec make test\n`, with the sha256 `4ce958798e7a2b471a52ec3041c1e854f38ea0a17a9ee864d9ae1fef0e767347`. The checks digest is `11c6e27d3ea35e4eedeeac73f8a1c1ba9143a0fde7a0f225b1758182713acb6d`.

### 3.3 Rules between the fields

A statement that breaks one of these is not valid.

**All records**

- Every oid has the length of `subject[0].digest.gitCommit`.
- `key.base` is the first entry of `parents`, or null when that list is empty.
- `key.checksDigest` is the digest of section 3.2.
- The names in `pins` match `[A-Za-z0-9._-]{1,128}`, are sorted bytewise, and none is there twice.
- `steps` has at least one entry. The names match `[A-Za-z0-9._-]{1,64}`, and none is there twice. A command is not empty, is printable ASCII and does not start with a space. `steps` and `ignoredPaths` have the order of the checks file, and `ignoredPaths` keeps repeated entries.
- A path in `ignoredPaths` is one or more bytes from 0x21 to 0x7E. It does not start with `/` or `./`, is not `.`, and holds none of `..`, `//`, `*`, `?`, `[` and `\`. It **covers** a path P when P equals it without its trailing `/`, or starts with that value followed by `/`.
- `ignored` is sorted bytewise by `path`, and no path is there twice. A path is printable ASCII and not empty.
- `runner.shell` is `bash -e -o pipefail -c` or `sh -e -c`.
- `runner.host` is an opaque id: printable ASCII, no space, not empty. It SHOULD be random and kept for each machine. It MUST NOT be a host name or a user name.
- `runner.tool` is `NAME/VERSION`: printable ASCII, no space, no `/` in NAME, neither part empty.
- `runner.sandbox.id` matches `[A-Za-z0-9._-]{1,64}`. Id and sha256 name the sandbox profile (ledger document, section 6.4).
- `prev` is null exactly when `seq` is 0, and such a record is `pending`. `ledgerPrev` is null exactly when `ledgerSeq` is 0.
- `treePrev` is never the hash of the record itself, and it is null only in a record with `seq` 0.
- Times are real dates of the years 0001 to 9999, with seconds from 00 to 59. No rule compares `startedAt` with `endedAt`, or either with a clock.

**Steps**

- `not-run`: `exit`, `seconds` and `reason` are null.
- `pass`: `exit` is 0, `seconds` is set, `reason` is null.
- `fail`: `reason` is one of `no-containment`, `exit`, `left-processes`, `worktree-changed`, `ignored-outside`, `ignored-special`, `repo-changed`, `error` (ledger document, section 6.3). When it is `exit`, the field `exit` is neither null nor 0. For the other reasons no rule ties the two together.

**By result**

| | `pending` | `pass` | `fail` | `aborted` |
|---|---|---|---|---|
| steps | all `not-run` | all `pass` | up to the failed one `pass`, then one `fail`, then `not-run` | all `not-run` |
| `failedStep` | null | null | the name of the step that failed | null |
| `reason` | null | null | the reason of that step | `infrastructure` |
| `ignored` | `[]` | each path covered by a path of `ignoredPaths` | any | `[]` |
| `endedAt` | null | set | set | set |
| `log` | null | set | set | set or null |

One `fail` differs: with the `reason` `interrupted` it closes a run that died. All its steps are `not-run`, `ignored` is `[]`, and `failedStep` and `log` are null.

## 4. The signature

The signature is an SSH signature ([SSHSIG](https://github.com/openssh/openssh-portable/blob/master/PROTOCOL.sshsig)) in the namespace `check-record/2`, by an `ssh-ed25519` key. Hardware keys (`sk-...`) and certificates are refused, because an automatic gate cannot ask for a touch; allowing them would be a new version. What is signed is the statement in DSSE's pre-authentication encoding (PAE), not the statement alone:

```
DSSEv1 28 application/vnd.in-toto+json LENGTH STATEMENT
```

There is one space between the parts, LENGTH is the number of bytes of STATEMENT in decimal, and no newline follows.

SIG decodes to the 310 bytes of this text, which OpenSSH 10.6 writes for such a key. A writer MUST bring the output of its tool into this form.

- the line `-----BEGIN SSH SIGNATURE-----`, the base64 of the signature blob in lines of 70 characters (the last one shorter), and the line `-----END SSH SIGNATURE-----`, each with a newline;
- the blob is 184 bytes: the six bytes `SSHSIG`, the version 1 as a uint32, and then five SSH strings, each a uint32 length and its bytes. They are the public key (51 bytes, itself the strings `ssh-ed25519` and the 32 key bytes), the namespace `check-record/2`, an empty reserved string, the hash name `sha512`, and the signature (83 bytes, itself the strings `ssh-ed25519` and 64 bytes). The last 32 bytes, read as a little-endian integer, are the number S of the signature, which MUST be below the group order 2^252 + 27742317777372353535851937790883648493 ([RFC 8032](https://www.rfc-editor.org/rfc/rfc8032), section 5.1.7).

A reader MUST compare this form itself. `ssh-keygen -Y verify` also accepts other line lengths, text after the last line and a reserved string that is not empty, and none of these is covered by the signature.

**Verifying.** The reader has a list of the signers it trusts, from a place that whoever made the record cannot change. It is an OpenSSH allowed signers file. Each line that is not blank and does not start with `#` has this form, where KEY is the standard base64 of the 51 bytes of the public key, and no KEY is there twice:

```
PRINCIPAL namespaces="check-record/2" ssh-ed25519 KEY
```

The signature is good when the public key in the blob is a KEY that the file lists for `runner.signer`, and the 64 bytes verify with it over the signed data of SSHSIG, for the PAE and this namespace. Verification is that of RFC 8032 without the cofactor, with R compared as bytes, as OpenSSH does it.

By hand, with `jq`, `base64` and OpenSSH:

```sh
jq -j '.payload | @base64d' RECORD.json > body
jq -j '.signatures[0].sig | @base64d' RECORD.json > sig
{ printf 'DSSEv1 28 application/vnd.in-toto+json %d ' "$(wc -c < body)"; cat body; } > pae
ssh-keygen -Y verify -n check-record/2 -f ALLOWED_SIGNERS -I "$(jq -r .predicate.runner.signer body)" -s sig < pae
```

This looks at the signature only. A file in another form is not a record, even when these commands succeed.

**Signing.** `env -u SSH_AUTH_SOCK ssh-keygen -Y sign -n check-record/2 -f KEY pae` writes the armored text to `pae.sig`. With `ssh-keygen`, the same key and statement always give the same file. Another program that holds the key can make a second good signature, and a principal can have two keys. Both files then hold the same record, since the hash names the statement.

The namespace and the PAE keep signatures apart: one made for another purpose, or over the bare statement, never verifies as a record, and the reverse.

## 5. What a record says, and what it does not

- It says what the holder of the key signed. It does not show that the checks ran, nor that they are good checks.
- **The result has to be read.** The signature, the type and the subject of a `fail` are as good as those of a `pass`. A tool that looks at these three only would take a failed run for an accepted one.
- **A record can be missing.** in-toto advises policies in which leaving out a statement never turns a refusal into an acceptance. These records do not work like that: a `fail` is there to stop a commit, so a deleted or withheld `fail` matters. The links `prev`, `ledgerPrev` and `treePrev` exist to make a missing record show, and do so only when a record that is left names it. The decision about a commit therefore needs all records of its tree and the rules of the ledger document, section 11.
- **The subject is narrower than the key.** A result counts for the key: tree, base, checks digest and environment name. The CI rules judge by the key and accept a commit with the same tree and the same first parent whose records name another commit, when they find that commit. By the subject alone, a tool matches fewer commits. It does not see the other reasons for which those rules refuse one, for example a fail under other checks.
- **Other tools.** The file is a valid DSSE envelope and in-toto statement, so tools that load these can read it. The signature is not of a kind that they verify by themselves: that takes `ssh-keygen` or another program that knows SSH signatures.

## 6. Versions

- TYPE holds the major version. A change after which a reader of this page would judge a record differently, or refuse it, gets another type, another namespace and another place in the ledger and the refs.
- Unlike in-toto's general advice, a reader does not ignore a field that it does not know, so an added field is such a change too.

## 7. Example files

[`tests/conformance/check-record/golden/check-record-2/`](../../../tests/conformance/check-record/golden/check-record-2/) holds a ledger of six records in two directories, one for each key, with a signers file, the predicate type, and `check.sh`, which does the check by hand of section 4. In the order of `ledgerSeq`:

- `pass/0000.pending.json`, `pass/0001.pass.json`: a run that passed. Its checks file is `a true\n`, and its log is empty.
- `fail/0000.pending.json`, `fail/0001.aborted.json`: a run on another commit that broke off before its first step.
- `fail/0002.pending.json`, `fail/0003.fail.json`: the next run of that key, whose second step failed. It has the checks file and the pin of section 3.2, two ignored files, and a commit with two parents.

The objects that the records name are not part of the example. The key is a published test key: never trust it.
