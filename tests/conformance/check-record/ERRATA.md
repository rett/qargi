# Errata of the check-record/1 conformance suite

The suite is `fixtures-plan.md` (revision 2, frozen) run against `spec.md` (revision 2, frozen). An erratum here changes how the suite reads or reports a fixture. It never changes a frozen file.

Rules for every entry:

- It names the frozen text it narrows.
- It states that it adds no new pass path: after the erratum, every run that the frozen text called not conformant is still not conformant, or is reported as `conformant without sandbox`, which does not qualify an implementation to write records that CI accepts.
- Errata only narrow. A widening needs a revision of the spec and of the plan.
- This file has its own sha256 in `ERRATA.sha256`. A change to an entry changes the hash, and the owners of the suite review both together.

## E1 (R1): a host that cannot overlay

Agreed with the lead of the second implementation on 2026-12-10.

**Frozen text it narrows.** `fixtures-plan.md` section 1, the bullet "Sandbox capability": "Fixtures run under `default` need unprivileged user, mount, pid and network namespaces. On a machine without them those fixtures are reported `skip`, and the suite's result reads 'conformant without sandbox'." The bullet names missing namespaces as the one cause of a capability skip. This erratum extends the clause to a host that has namespaces but cannot make an overlay bind (fixture Z05 and the profile `cache-ov` of section 12), and it fixes what "every sandbox fixture ran" means. It narrows the result `conformant`: a run that was `conformant` under the frozen text can be `conformant without sandbox` under this erratum (never the reverse).

**Conditions**, all binding:

1. A skip for want of overlay is decided by a capability probe, a real overlay bind under bwrap, never by a version string. The skip line prints the probe's reason: `skip Z05: bwrap cannot overlay (probe: <stderr>)`. Namespaces blocked by AppArmor or by a sysctl fall under the existing namespace clause, with the probe's reason in the skip line.
2. On such a host an implementation refuses a run whose profile needs an overlay: exit 2, no ledger change, no degraded bind (ro, rw or none) in its place (the no-fallback rule of T19). A new fixture checks this. It is scored where the implementation documents a way to make overlay unavailable (qargi: a test-only switch that forces the overlay probe to fail).
3. "Every sandbox fixture ran" means zero skips in groups Z and T and in every fixture that uses a sandbox profile. One overlay skip gives `conformant without sandbox`.
4. This file has its own sha256 in `ERRATA.sha256`. Each erratum names the frozen text it narrows and states that it adds no new pass path. Errata only narrow; a widening needs a revision.

**No new pass path.** Before the erratum, a host without overlay either failed Z05 (`not ok`) or, if its implementation skipped the fixture, reported `conformant` with a skipped sandbox fixture. After it, such a host reports `skip` with the probe's reason and the result is `conformant without sandbox` at best. No fixture that failed before passes now, no skip that counted before stops counting, and the result that qualifies an implementation (`conformant`, with every sandbox fixture run) needs strictly more than before.

Where the harness realises it: `lib.sh` (`cr_probe`, `need_overlay`, `skip_cap`) and `run.sh` (the final line). The reading of skips the frozen text leaves open is in `README.md`, section "Skips and the result".

## E2: the owner policy of the bootstrap rule (`bootstrap --policy qargi-owner`)

Part of qargi's owner hardware-keys work: CI verifies the commit that first establishes `.check-record/` with the reference verifier from a trusted revision, under qargi's owner rules.

**Frozen text it narrows.** `spec.md` section 10.4 item 3 (the commit carries an SSH signature, namespace `git`, by a key of the owner signers file, an OpenSSH allowed signers file held outside the repository) and `fixtures-plan.md` section 15 (group Y). The frozen text admits any principal of the file, any key type OpenSSH verifies, any option OpenSSH reads, and does not read the authenticator flags of a security key. This erratum adds an opt-in mode of the reference verifier that reads item 3 more strictly, and fixtures Y08 to Y24 that test it. It narrows: a commit the mode accepts satisfies items 1 to 3 as the frozen text words them.

**Conditions**, all binding:

1. `verify-record.py bootstrap` without `--policy` reads the frozen text unchanged, and Y01 to Y07 keep their outcomes. `--principal` and `--application` without `--policy` are usage errors (exit 2).
2. `bootstrap --policy qargi-owner --principal P --application A` applies items 1 and 2 unchanged and, for item 3, all of the following; a refusal is `bootstrap rejected: item 3: policy qargi-owner: CODE: why`, with the refusal codes of qargi's `lib/owner_sig.py`:
   - the commit is named by its full object id; its bytes are read with replacement objects off and hashed again, and a repository with a grafts file is a usage error (the commit verified is the object C, whatever the repository's configuration);
   - one fixed principal P: a key listed only for another principal does not sign (`sig-principal`, `sig-key`); there is no loop over the principals the file lists;
   - the key is `sk-ssh-ed25519@openssh.com` or `sk-ecdsa-sha2-nistp256@openssh.com` whose application is A and whose signature shows touch and PIN (`flags & 0x05 == 0x05`; `sig-application`, `sig-flags`), or a software `ssh-ed25519` key (no flags; the accepted line says `software key: no touch or PIN`). Certificates, WebAuthn and every other kind are refused by name (`sig-kind`);
   - the signature is parsed whole before ssh-keygen sees it: SSHSIG version 1, namespace `git` (`sig-namespace`), every length bounded and every level consumed (`sig-malformed`), the algorithm equal to the key type (`sig-mismatch`);
   - the owner signers file holds only lines `PRINCIPAL namespaces="NS[,NS]"[,valid-before="YYYYMMDD"] TYPE BASE64 [COMMENT]`: literal principal and namespaces (no `*`, `?`, `!` or list), owner namespaces only (`git`, `qargi-release-file/1`, `qargi-grant/1`), one comma-separated options field with `namespaces` and `valid-before` only, a calendar date that ends the line at 00:00:00 UTC, each key once, no software key for `qargi-grant/1`; any other line refuses the whole file (`signers-grammar`). A line whose date has passed does not sign (`sig-expired`);
   - no key of the owner signers file is a key of the commit's `.check-record/allowed_signers` (`signers-not-distinct`: an owner key is never an automated signer's key);
   - ssh-keygen verifies the same bytes for P in namespace `git` against the same file at the current time.
3. The verifier stays standalone: the mode reimplements these rules and imports nothing of qargi. `tests/test_check_record_verifier.py` (qargi's suite, not this one) checks that `lib/owner_sig.py`'s fixed vectors, mutated signatures and the refusal matrix of the signers file give the same outcome and code in both.
4. Fixtures Y08 to Y24 call no implementation: they score the verifier `CR_VERIFY` names (the reference one by default; a second implementation's own bootstrap verifier can be named there). Their sk signatures come from `skforge.py`, whose two test-only credentials are derived from public labels; ssh-keygen authenticates them. They are `fx_unsandboxed`.

**No new pass path.** No fixture was removed or relaxed: a run that was `not conformant` stays so, and Y08 to Y24 can only add `not ok` lines. The mode without `--policy` is unchanged. The policy mode accepts a commit only when items 1 and 2 hold as before and its own signature (the object C's, which a replacement ref cannot substitute) verifies for one principal of the owner signers file in namespace `git`, which is item 3 as the frozen text words it; every rule above only refuses more.

## E3: pinned bootstrap commits in the owner policy (`bootstrap --policy qargi-owner --pins FILE`)

Part of qargi's owner hardware-keys work. The policy mode of E2 verifies the bootstrap commit's signature at the current time against the owner signers file as it is now. CI verifies every bootstrap commit in the history on every run, so the day the owner retires the key that signed the bootstrap (its line removed, or its `valid-before` passed) every later run would refuse a commit that was the owner's. A signature carries no trusted time, so the commit cannot be told "signed before the retirement" from its own bytes. The owner's choice is a pin: after the bootstrap commit has verified once, its full object id is listed in a pins file kept beside the owner signers file, outside the repository, by the same people.

**Frozen text it concerns.** `spec.md` section 10.4 item 3 (the commit carries an SSH signature, namespace `git`, by a key of the owner signers file) as E2 reads it in the policy mode, and `fixtures-plan.md` section 15 (group Y). The mode without `--policy`, and the policy mode without `--pins`, read item 3 exactly as before.

**Conditions**, all binding:

1. `--pins FILE` belongs to `--policy qargi-owner`; without `--policy` it is a usage error (exit 2).
2. FILE holds one full commit id per line in the repository's object format (40 lower-case hex digits for sha1, 64 for sha256); blank lines (empty, or spaces and tabs only) are ignored. An abbreviated id, an id of the other object format, a pattern, a comment, upper case, white space around an id, a CR line end, bytes that are not ASCII or a file over 65536 bytes is a usage error (exit 2). A file that is empty or holds blank lines only pins nothing.
3. Items 1 and 2 apply to a pinned commit unchanged (one parent; it adds the three trust files and nothing else; they are valid).
4. Item 3 is met by the pin when C, the object read with replacement objects off and its id computed again from its bytes (as E2 reads it), is listed: acceptance is `bootstrap accepted pinned=C policy=qargi-owner pins=sha256:...` (the sha256 of FILE), and the signature is not checked. A commit that is not listed is decided by its signature as E2 says; the pin of another commit changes nothing for it, also when a replacement ref shows that commit in its place.
5. Fixtures Y25 to Y28 test it: a pinned commit whose key was removed, or whose line's `valid-before` passed, is accepted, and refused without the pin (Y25); a pin does not lift items 1 and 2 (Y26); a pin of another commit does not help, under a replacement ref either (Y27); what a pins file may hold, and `--pins` without `--policy` (Y28). Like Y08 to Y24 they call no implementation and score the verifier `CR_VERIFY` names, and they are `fx_unsandboxed`.

**Pass paths.** For the result of the suite there is no new pass path: no fixture was removed or relaxed, Y25 to Y28 can only add `not ok` lines, and they score the verifier, not an implementation. For the bootstrap decision this erratum is not a narrowing, and it says so: with `--pins`, the policy mode accepts a pinned commit whose signature does not verify against the owner signers file as it is now, which neither the mode without `--policy` nor the policy mode without `--pins` accepts. What bounds it: the option is opt-in and off by default; FILE is a trust input of the same standing as the owner signers file (held outside the repository, editable by the people who can already list a key of their own); a pin names one object by its content hash, so no key, stolen or not, makes another commit pass by it; and items 1 and 2 still hold. The owners of the suite review this entry against the rule above that errata only narrow.
