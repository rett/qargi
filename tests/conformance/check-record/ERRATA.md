# Errata of the check-record/1 conformance suite

The suite tests check-record/1 as `qargi gate` implements it. The specification (called spec here, with its section numbers) and the plan of the fixtures are not published. The frozen text named below is revision 2 of `spec.md` and that plan, `fixtures-plan.md`. Revision 2 was a working text and was never published. An erratum here changes how the suite reads or reports a fixture. It never changes the frozen text.

Rules for every entry:

- It names the frozen text it narrows.
- It states that it adds no new pass path: after the erratum, every run that the frozen text called not conformant is still not conformant, or is reported as `conformant without sandbox`, which does not qualify an implementation to write records that CI accepts.
- Errata only narrow. A widening needs a revision of the spec and of the plan.
- This file has its own sha256 in `ERRATA.sha256`. A change to an entry changes the hash, so a change is always visible.

## E1 (R1): a host that cannot overlay

In force since 2026-12-10.

**Frozen text it narrows.** `fixtures-plan.md` section 1, the bullet "Sandbox capability": "Fixtures run under `default` need unprivileged user, mount, pid and network namespaces. On a machine without them those fixtures are reported `skip`, and the suite's result reads 'conformant without sandbox'." The bullet names missing namespaces as the one cause of a capability skip. This erratum extends the clause to a host that has namespaces but cannot make an overlay bind (fixture Z05 and the profile `cache-ov` of section 12), and it fixes what "every sandbox fixture ran" means. It narrows the result `conformant`: a run that was `conformant` under the frozen text can be `conformant without sandbox` under this erratum (never the reverse).

**Conditions**, all binding:

1. A skip for want of overlay is decided by a capability probe, a real overlay bind under bwrap, never by a version string. The skip line prints the probe's reason: `skip Z05: bwrap cannot overlay (probe: <stderr>)`. Namespaces blocked by AppArmor or by a sysctl fall under the existing namespace clause, with the probe's reason in the skip line.
2. On such a host an implementation refuses a run whose profile needs an overlay: exit 2, no ledger change, no degraded bind (ro, rw or none) in its place (the no-fallback rule of T19). A new fixture checks this. It is scored where the implementation documents a way to make overlay unavailable (qargi: a test-only switch that forces the overlay probe to fail).
3. "Every sandbox fixture ran" means zero skips in groups Z and T and in every fixture that uses a sandbox profile. One overlay skip gives `conformant without sandbox`.
4. This file has its own sha256 in `ERRATA.sha256`. Each erratum names the frozen text it narrows and states that it adds no new pass path. Errata only narrow; a widening needs a revision.

**No new pass path.** Before the erratum, a host without overlay either failed Z05 (`not ok`) or, if its implementation skipped the fixture, reported `conformant` with a skipped sandbox fixture. After it, such a host reports `skip` with the probe's reason and the result is `conformant without sandbox` at best. No fixture that failed before passes now, no skip that counted before stops counting, and the result that qualifies an implementation (`conformant`, with every sandbox fixture run) needs strictly more than before.

Where the harness realises it: `lib.sh` (`cr_probe`, `need_overlay`, `skip_cap`) and `run.sh` (the final line). The reading of skips the frozen text leaves open is in `README.md`, section "Skips and the result".

## E2: the owner policy of the bootstrap rule (`bootstrap --policy qargi-owner`)

CI verifies the commit that first establishes `.check-record/` with the reference verifier from a trusted revision, under qargi's owner rules.

**Frozen text it narrows.** `spec.md` section 10.4 item 3 (the commit carries an SSH signature, namespace `git`, by a key of the owner signers file, an OpenSSH allowed signers file held outside the repository) and `fixtures-plan.md` section 15 (group Y). The frozen text admits any principal of the file, any key type OpenSSH verifies, any option OpenSSH reads, and does not read the authenticator flags of a security key. This erratum adds an opt-in mode of the reference verifier that reads item 3 more strictly, and fixtures Y08 to Y24 that test it. It narrows: a commit the mode accepts satisfies items 1 to 3 as the frozen text words them.

**Conditions**, all binding:

1. `verify-record.py bootstrap` without `--policy` reads the frozen text (narrowed by E4, conditions 1, 3, 5 and 11), and Y01 to Y07 keep their outcomes when the target is the commit's parent. `--principal` and `--application` without `--policy` are usage errors (exit 2).
2. `bootstrap --policy qargi-owner --principal P --application A` applies items 1 and 2 unchanged and, for item 3, all of the following; a refusal is `bootstrap rejected: item 3: policy qargi-owner: CODE: why`, with the refusal codes of qargi's `lib/owner_sig.py`:
   - the commit is named by its full object id; its bytes are read with replacement objects off and hashed again, and a repository with a grafts file is a usage error (the commit verified is the object C, whatever the repository's configuration);
   - one fixed principal P: a key listed only for another principal does not sign (`sig-principal`, `sig-key`); there is no loop over the principals the file lists;
   - the key is `sk-ssh-ed25519@openssh.com` or `sk-ecdsa-sha2-nistp256@openssh.com` whose application is A and whose signature shows touch and PIN (`flags & 0x05 == 0x05`; `sig-application`, `sig-flags`), or a software `ssh-ed25519` key (no flags; the accepted line says `software key: no touch or PIN`). Certificates, WebAuthn and every other kind are refused by name (`sig-kind`);
   - the signature is parsed whole before ssh-keygen sees it: SSHSIG version 1, namespace `git` (`sig-namespace`), every length bounded and every level consumed (`sig-malformed`), the algorithm equal to the key type (`sig-mismatch`);
   - the owner signers file holds only lines `PRINCIPAL namespaces="NS[,NS]"[,valid-before="YYYYMMDD"] TYPE BASE64 [COMMENT]`: literal principal and namespaces (no `*`, `?`, `!` or list), owner namespaces only (`git`, `qargi-release-file/1`, `qargi-grant/1`), one comma-separated options field with `namespaces` and `valid-before` only, a calendar date that ends the line at 00:00:00 UTC, each key once, no software key for `qargi-grant/1`; any other line refuses the whole file (`signers-grammar`). A line whose date has passed does not sign (`sig-expired`);
   - no key of the owner signers file is a key of the commit's `.check-record/allowed_signers` (`signers-not-distinct`: an owner key is never an automated signer's key);
   - ssh-keygen verifies the same bytes for P in namespace `git` against the same file at the current time.
3. The verifier stays standalone: the mode reimplements these rules and imports nothing of qargi. `tests/test_check_record_verifier.py` (qargi's suite, not this one) checks that `lib/owner_sig.py`'s fixed vectors, mutated signatures and the refusal matrix of the signers file give the same outcome and code in both.
4. Fixtures Y08 to Y24 call no implementation: they score the verifier `CR_VERIFY` names (the reference one by default; another bootstrap verifier can be named there). Their sk signatures come from `skforge.py`, whose two test-only credentials are derived from public labels; ssh-keygen authenticates them. They are `fx_unsandboxed`.

**No new pass path.** No fixture was removed or relaxed: a run that was `not conformant` stays so, and Y08 to Y24 can only add `not ok` lines. The mode without `--policy` is unchanged. The policy mode accepts a commit only when items 1 and 2 hold as before and its own signature (the object C's, which a replacement ref cannot substitute) verifies for one principal of the owner signers file in namespace `git`, which is item 3 as the frozen text words it; every rule above only refuses more.

## E4: what is refused beyond the frozen text

The number E3 is not used. This erratum closes gaps in the text of revision 2 and in the reference verifier. Each condition only refuses more, with the one exception for replaced objects that the last paragraph states (condition 3).

**Frozen text it narrows.** `spec.md` sections 3 and 10.3 (condition 1), 11.4, items 2, 6 and 7 (conditions 2 and 4) and the sections 10.3, 10.4, 11.1 and 11.4 wherever a commit is read (condition 3), 10.4 item 2 (condition 5), the log of a run, `log` in section 8 (condition 6), the subject of sections 6.1 and 12 (condition 7), 11.4 item 8 (condition 8), 4.3 and 6.3 (condition 9), 11.4 items 4 and 5 (condition 10), 10.4 item 1 (condition 11), 9.3 and 11.4 item 8 (condition 12), and 10.3 and 11.4 item 1 (condition 13).

**Conditions**, all binding:

1. **Env ids.** An env id is not `.` and not `..`: it names a directory of the ledger and of the mirror. A trust set that lists one is invalid, a record that names one is invalid, and a call that names one is a usage error. Fixture Y29.
2. **A record lies where it belongs.** CI rejects a commit when a file of the record ref of its tree does not belong at its place, under any base, checks digest, env and principal of the ref. A file belongs at its place when it is one of two:
   - a record: its name is `NNNN.RESULT.json`, its bytes are at most 1 MiB and the canonical JSON of their own parse, its fields follow section 8, and its `key.tree`, `key.base` (null as `root`), `key.checks_digest`, `key.env`, `runner.signer`, `seq` and `result` are the tree of the ref, the four directories of its path and the two parts of its name;
   - a signature: its name is that of a record followed by `.sig`, and that record lies beside it, in the same directory. Its bytes are not looked at. A signature with no record beside it is what a removed record leaves.

   Both are ordinary files (mode 100644 or 100755) whose id is not the all-zero one, which names no object. A directory with that id does not belong either. A symbolic link or a submodule entry does not belong, whatever its name is. An implementation that pushes records therefore puts a record and its signature into the ref in one commit.

   A file that does not belong ends in a rejection with a decision line, whatever it holds: a field of another type is no reason to stop without one.

   No valid signature is needed for this comparison. Without it a record that item 7 looks for can be moved to a place that item 6 does not read, for example another env, and its fail is hidden. The condition does not find a record that is gone: a fail can be removed unnoticed when no record left in the ref names it, directly or through others. That is so also when other records came later, since a fork of the tree chain is accepted, and when the records that name the fail are removed with it: a pass that does not descend from it is still accepted. Fixtures O24 to O26 and O30.
3. **The objects as stored.** A verifier reads every commit, tree and blob with replacement objects off (`git --no-replace-objects`), in every mode, so that a ref below `refs/replace/` never puts another object in the place of the one it judges. A repository whose graft file (`info/grafts`) is not an empty regular file is a usage error (exit 2): a graft changes the parents git reads whatever that option says. Fixtures O27, O28 and Y30, and Y23, which expects the mode without `--policy` to refuse the replaced commit too: before this erratum it expected that mode to accept it.
4. **CI names what it trusts.** The `ci` mode of the verifier requires `--target` (the head of the target branch before the push or, for a pull request, the present head of its target branch, as the server gives it: not the merge base and not the head it had when the request was opened) and `--require-objects` (rev 3 D4). A missing one is a usage error (exit 2) that names the option and prints no decision. There is no default target: read from the commit's own first parent, the trust set is chosen by whoever pushes, since a push of two commits can add a signer in the first and use it in the second. The value has to come from the server's own record of the branch before the push: a caller that computes it from the pushed commit (`--target COMMIT^`) brings the fault back, and no verifier can tell. Fixture O29.
5. **A bootstrap commit hides nothing.** The comparison of item 2 lists every changed entry of the two trees, submodules (mode 160000) included, whatever a `.gitmodules` or the configuration of the repository says about ignoring them. It holds with and without `--policy`, and for a pinned commit. Fixture Y31.
6. **A step cannot take back its output.** What a step has written to its output and the implementation has taken in stays in the log: neither that step nor a later one can empty or change it. A step is therefore not given the log file as its output; a pipe that the implementation copies from is enough. Fixture S15.
7. **No submodules in a subject.** `run` and `merge` refuse a tree that holds an entry of mode 160000 at any depth: exit 2, no status line, nothing written in the ledger, no ref and no private clone left, and the merger is not started. The clean check of 6.5 runs git with the implementation's rights, and git goes into a nested repository that the step can write and obeys its configuration. Fixture X12.
8. **The whole history of the record ref.** CI reads the first-parent history of the record ref down to a commit without a parent. When it is cut (a shallow fetch), the call is a usage error (exit 2) with no decision: item 8 finds the first root in that history, and in a cut one a late root can look like the first. A shallow fetch of the subject and of the target is no reason to refuse. When a commit of that history holds a directory with the all-zero id, or the first commit that adds a record adds one with that id, there is no first root. Fixture O31.
9. **The tree supplies no tool.** `run` and `merge` refuse a `PATH` of the step, the caller's or the profile's, with an entry that is one of these: exit 2, no status line, nothing written, and the message names the entry.
   - It is empty or not absolute, or leads through `/proc`. Such an entry is looked up in the directory of the step, the root of the tree under test, so that tree could bring its own `bash` or its own tool and a failing check would pass.
   - It lies in a working tree of the repository, any entry of `git worktree list`, in its git directory or in a private clone of a run. Links are followed as the step would follow them, and a link that lies in one of these places counts as well.
   - It is, contains or lies in an overlay bind of the profile. The upper layer lives for the whole run, so one step could leave a tool there for the next.

   Every working tree of the repository is a protected path of section 6.4: no profile binds it, a step does not see it, and no private root lies in it. Entries that are empty, relative or lead through `/proc` are refused before the implementation starts any program that it looks up there, also when the profile sets another `PATH`. To know the working trees it has to run git first. These are not recognised: a second clone of the repository, another mount of a working tree, a worktree that was moved without `git worktree repair`, a worktree on the `PATH` whose own `git` leaves it out of the list, a second procfs mounted elsewhere, and a program that is a link into an overlay bind or loads files from one. Fixtures R22 to R24, R26 and R27, and T27 and Z30 for the working trees.
10. **The steps of the checks file.** When the `ci` mode is given the checks file (`--checks FILE`, with its pins), every record of the key names the steps, the commands and the ignored paths of that file, or it is invalid, as in the `key` mode. The digest covers the bytes of the file and not what a record says ran. A call with `--digest` alone cannot make the comparison and takes a trusted signer's record at its word. Fixture O32.
11. **The bootstrap commit lands on the target.** The `bootstrap` mode requires `--target`, with the meaning of condition 4, and item 1 holds only when the commit's one parent is that commit. Else commits that nobody gated land below the signed one, or a commit signed for an earlier state of the branch is taken for one that lands now. A missing target is a usage error (exit 2) that names the option and prints no decision. A pin does not replace it. Fixtures Y32 and Y33.
12. **The history of the record ref has no merge.** CI rejects a commit when a commit of the record ref's history has more than one parent. A merge whose first parent is another history is a fast-forward for the remote, and it changes which root item 8 finds first. An implementation adds, for each push, one commit with at most one parent, the tip it fetched, and starts again from the new tip when another push was faster. Fixture O33.
13. **A commit keeps a valid trust set.** `run` and `merge` refuse a subject whose own tree has a `.check-record` entry and no valid trust set (exit 2, no status line, nothing written, and the merger is not started), and CI rejects such a commit, whatever records it has. No commit on it could be gated, and the bootstrap rule takes no commit whose parent has the entry. A tree with no `.check-record` entry is not concerned. A trust set is valid only when, besides the rules of section 10.3, it lists at least one signer, one env and one profile other than `none`; this holds wherever one is read, the first one in the `bootstrap` mode included. A set whose keys nobody holds is valid and still locks the branch, which no program can see. Fixtures X13, O34 and Y34.

**No new pass path.** Every condition adds a refusal, and none replaces or relaxes a rule of the frozen text. A run, a record or a call that was refused before is refused still, and so is one that was judged by the objects as stored. The one exception is an object, a commit, a tree or a blob, that a replacement ref showed as another one (condition 3), in the `key` mode too: it was judged by the bytes of the other and is judged by its own now, so a good object that such a ref showed as a bad one was refused and is accepted.

## E5: rules that no fixture of the plan showed

Fixtures were added for safety rules that a program could leave out while every other fixture still passed. L13, M23, R25 to R27, T27, Z30 and Z31 are not in the plan. R26, R27, T27 and Z30 show rules of E4, condition 9.

**Frozen text it narrows.** `spec.md` sections 6.2 (condition 1), 6.4, the filesystem view (condition 2), 6.8 (condition 3) and 12, step 5 (condition 4).

**Conditions**, all binding:

1. **No attributes of the machine.** git reads no attributes file of the machine or the user in the private clone (`GIT_ATTR_NOSYSTEM=1`, `core.attributesFile=/dev/null`). Else the same tree is checked out differently on two machines. Fixture R25.
2. **The home directory of the account.** A step sees neither `$HOME` nor the home directory that the user database gives for the caller, also when the two differ. Fixture Z31.
3. **An interrupted fail has the signer of its pending record.** A `run` that signs as another principal does not write one: it gives `fail`, exit 1, and the pending record stays as it is. Fixture L13.
4. **The any-digest refusal, twice.** `merge` applies section 11.3 again right before it starts the merger. A verdict under another checks digest that appeared during the gate gives `refused`. Fixture M23.

**No new pass path.** Every condition adds a refusal or hides more from a step, and no fixture was removed. Condition 1 can change a verdict in both directions on a machine that has such a file, since the checkout is another one: it is the tree as stored now, the same on every machine.
