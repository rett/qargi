# Owner keys

The owner's keys sign what qargi must not do alone: the release tag, the release files and the commit that first adds the check-record trust set. This page says what the keys are, where qargi reads them, how a tag is signed and what none of it can promise. The first enrolment is a checklist in [The first sitting with the keys](owner-keys-sitting.md); the file format and the status verb are in [Owner signers file](../reference/owner-signers.md).

- [What each key signs](#what-each-key-signs)
- [The owner signers file](#the-owner-signers-file)
- [Hardware keys and software keys](#hardware-keys-and-software-keys)
- [The principal and the application](#the-principal-and-the-application)
- [Signing a release tag](#signing-a-release-tag)
- [The repository variable OWNER_SIGNERS](#the-repository-variable-owner_signers)
- [Pinning the bootstrap commit](#pinning-the-bootstrap-commit)
- [Retiring a key](#retiring-a-key)
- [Losing the keys](#losing-the-keys)
- [Stated limits](#stated-limits)

## What each key signs

| What | Namespace | Hardware key | Software key |
|---|---|---|---|
| Release tag (`release sign-tag`) | `git` | touch and PIN | allowed, passphrase-encrypted |
| Release files (`release sign`) | `qargi-release-file/1` | touch and PIN | allowed, passphrase-encrypted |
| The commit that first adds `.check-record/` (the trust bootstrap) | `git` | touch and PIN | allowed, passphrase-encrypted |
| Grants | `qargi-grant/1` | touch only | never |

**Touch and PIN** means the key was made verify-required (`ssh-keygen -O verify-required`) and qargi requires both flags the key reports (user presence and user verification) in the signature. OpenSSH itself checks neither flag, so qargi reads them from the signed bytes. The flags say what the key reported; they do not prove that a PIN was typed for that very signature.

**Grants are not built.** The row is the policy the signers file already enforces, so that a key enrolled now needs no change later; there is no `qargi grant` command, and nothing is enrolled for grants at the first sitting.

## The owner signers file

The public keys qargi trusts for the owner are one file at a fixed place:

- `/etc/qargi/owner_signers` when it exists. It and every directory above it must be owned by root and not writable by group or others, or the file is refused. It is changed with `sudo`; no qargi verb and no project answer changes it, and the user qargi runs as cannot rewrite it.
- else `owner_signers` in the qargi home (`~/.qargi`). It is **unprotected: not protected from this user**, because anything that runs as this user can rewrite it, and qargi says so. `qargi owner signers status` says it on its `protection:` line. Every release verb that verifies an owner signature against it prints, once, `warning: the owner signers file PATH is unprotected: not protected from this user (...)` with the verification: `release sign-tag`, the plan of the push of `release finish` (and its apply), `release sign`, `release publish` (its plan and its apply), `release status`, and `release assets` and `release site` under `release.tag_sign`. A verb whose verification is refused prints the refusal instead, without the warning. The receipts record it as `unprotected: true`. The file is for a host that has no `/etc/qargi/owner_signers`; changes to it are detected (the sha256 in every receipt, the repository variable), not prevented.

No answer names another path, and no variable moves `/etc/qargi/owner_signers`. The fallback follows the qargi home: `$QARGI_HOME/owner_signers` when `QARGI_HOME` is set, else `~/.qargi/owner_signers` of `HOME`. So on a host without the root-owned file, a verb started with `QARGI_HOME` set reads the file of that directory (its path and digest are in the plan, the warning and the receipt); on a host with it, no variable changes which file is read. Each verification reads the file once (a verb that verifies twice, such as `release publish` of an owner-signed tag, reads it twice), without following links, and a refusal reads `signers-missing`, `signers-unsafe`, `signers-grammar` or `signers-not-distinct`.

An owner key may not also be the key of an automated signer that qargi knows: a public key under the configuration's `credentials` directory (the marshal's key, a grantee's key), a key of a marshal allowed signers file of the state (`marshal/*.signers`), or a key of the repository's `.check-record/allowed_signers` (the marshal's and the gate's keys). The release verbs read the project's repository for it (the release asset worktree of the tag, when `release status` and `release publish` check release files built there), `qargi owner signers status` the work tree around the current directory, if there is one. Such a file is refused (`signers-not-distinct`). The render signers' keys (the `render.owner` pin, the render gate's key) are not compared with the owner keys. `qargi owner signers status` shows what was read ([reference](../reference/owner-signers.md)).

## Hardware keys and software keys

The owner's daily key and its backup are hardware security keys, `sk-ssh-ed25519@openssh.com` (or `sk-ecdsa-sha2-nistp256@openssh.com`), made resident and verify-required. They need OpenSSH 8.2 or newer for `ssh-keygen`; `qargi doctor` and `make doctor` probe it (`owner-sk`, see [Checking the host](../install-and-upgrade/README.md#checking-the-host)).

A **software key** (`ssh-ed25519`) has no touch and no PIN, and qargi says so in every receipt and status line (`software key: no touch or PIN`). Its protection is its passphrase and where its file lives. qargi signs with it only when the private key file

- is encrypted with a passphrase (an unencrypted file is refused),
- is a regular file of this user with one link and mode 0600 or stricter,
- lies outside every git repository and work tree, every member run directory and every qargi directory (the home, the configuration, the state, the tool's own directories),

or else `owner-key-unprotected`. The passphrase is asked by `ssh-keygen` on your terminal and never passes through qargi. A software key never signs a grant.

## The principal and the application

Every owner line of the signers file names the principal `qargi-owner`, and the keys' application is `ssh:qargi-owner`; the release and owner-trust workflows accept only these two. Set the project's answers to the same words:

```
qargi project set PROJECT owner.principal qargi-owner
qargi project set PROJECT owner.application ssh:qargi-owner
qargi project set PROJECT release.tag_sign true
```

Each of these is an owner answer: the first run is refused with a plan token (`owner-answer-unapproved`, exit 1, nothing changed) and applies with `--plan TOKEN --approved "the owner's words"`. A member cannot set them (exit 2). With `release.tag_sign` true a release finish is signed by the owner; with it false or unset, release finish is unchanged.

## Signing a release tag

With `release.tag_sign` true a release or hotfix finish has two parts, and the tag is signed between them. The owner does this at their own terminal; an agent never does, and a lead should not ask one to.

1. `qargi release finish VERSION` (with its plan token and the owner's words, or under the approved cut) checks everything, builds the merges and holds them under `refs/qargi/pending/VERSION/`. It moves no branch, makes no tag and pushes nothing, and stops with exit 4:

   ```
   finish of release VERSION of PROJECT is prepared and awaits the owner's signature (release.tag_sign): ...
   next: the owner, at their own terminal: qargi release sign-tag VERSION --key FILE; then qargi release finish VERSION shows the plan of the push, ...
   ```

   Run again, it changes nothing and exits 4 again. `qargi release status VERSION` shows the same state.
2. `qargi release sign-tag VERSION --key FILE` (add `--hotfix` for a hotfix; `FILE` is the key's handle file, or a passphrase-encrypted software key). It first shows the project, the version, the full id of the commit the tag names, the two merges and where the push goes, then `ssh-keygen` asks for the touch and PIN (or the passphrase) on your terminal. It verifies the tag object by its id against the signers file, records it (state `signed`, with a receipt in the state's `release` directory) and makes the tag ref create-only. It moves no branch and pushes nothing.
3. `qargi release finish VERSION` again. It verifies the tag by its object id, prints the plan of the push with a new token that covers the exact tag object, the push address and the signers, and needs `--plan TOKEN --approved "the owner's words"`: neither the first token nor the cut's covers the push. It checks the branch, the pull request's checks and the remote again and makes one atomic push of master, the second target and the tag, each leased to the id it expects. A push whose answer was lost is settled by asking the remote before anything is pushed again.

`sign-tag` is refused (exit 2) in a member run, in a nested call, and when `release.tag_sign` is not true; it runs only from the installed qargi, never from a checkout (`sign-checkout`), and only with a terminal (`sign-terminal`). It refuses a key that is not the owner's or not listed for the namespace `git`, and nothing is signed. A tag of the same name that is not the signed one is never used or deleted (`tag-foreign`). With `release.tag_sign`, an origin with more than one push address is refused (`push-dest-multiple`), and an unknown outcome is `push-uncertain`; see [Refusals](../reference/refusals.md). `release publish`, `site`, `assets` and `sign` take the tag by its object id and refuse any other.

Which files carry the owner's signature: only those `qargi release sign` signed. The archive and checksum the release workflow builds carry none; for them the signed tag is the evidence.

## The repository variable OWNER_SIGNERS

The `release` and `owner-trust` workflows verify the owner's signatures against the repository variable `OWNER_SIGNERS`, which holds the text of the signers file (public keys, not a secret). Set it before the first push of a signed tag, or both workflows fail with `signers-check` on every event. A missing, empty or invalid value fails; so does a value that lists no key of `qargi-owner` for the namespace `git`.

- `release` runs on a pushed release tag (and by hand): it publishes the GitHub release only for an annotated tag signed by a listed key, whose commit is on master.
- `owner-trust` runs on pushes and pull requests to master and develop (and by hand): the commit that first adds `.check-record/` must be signed by a listed key, or pinned by its id in the second variable, `OWNER_BOOTSTRAP` ([below](#pinning-the-bootstrap-commit)).
- Both read the verifier from a trusted revision (master or the base), never from the change under test.

These checks are advisory. They stop a mistake (an unsigned tag, a tag signed by another key), not someone who can already write a tag or a protected branch or edit the workflows; the tag ruleset and the branch rules are the control over who writes. Only the repository's admins can edit the variable. `qargi owner signers status` does not read it: compare by hand, for example the digest on the workflow's `signers-check: ok` line with the digest of the status.

## Pinning the bootstrap commit

The pin is check-record spec revision 3, change D9, in the owner policy of the reference verifier (`bootstrap --policy qargi-owner --pins FILE`). The verifier cannot enforce the two operating rules below, so they are yours.

`owner-trust` checks every commit that first adds `.check-record/` on every run, against the signers as they are now. A signature carries no trusted time, so once the key that signed the bootstrap is retired its signature no longer verifies, and every later run would fail. A pin prevents that. The repository variable `OWNER_BOOTSTRAP` lists bootstrap commits by their full ids, and a listed commit is accepted by its id (`bootstrap accepted pinned=ID`), whichever key signed it. It must still have one parent and add the three trust files and nothing else. A commit id is a hash of the commit's content, so no key, stolen or not, can make another commit pass by a pin.

Pin right after the first green `owner-trust` run that verifies the bootstrap commit:

1. The run's log has the line `unpinned: bootstrap transition ID verifies by its signature and is not in OWNER_BOOTSTRAP`, and its summary has a notice, `Pin the owner bootstrap`, that names ID. The run stays green either way; the notice repeats on every run until the id is pinned.
2. Check that ID is the bootstrap commit you signed (the commands are under [After a suspected compromise](#after-a-suspected-compromise)).
3. A repository admin sets the variable, one id per line (the command replaces the whole value, so give every id that is to stay):

   ```
   gh variable set OWNER_BOOTSTRAP --repo OWNER/REPO --body "ID"
   gh workflow run owner-trust.yml --repo OWNER/REPO
   ```

4. The new run shows `bootstrap accepted pinned=ID` for that transition, `pins-check: ok: 1 pinned bootstrap commit(s)` and no notice.

The variable reaches the workflow through `env:` only and is read as data, never run. Unset or empty means no pins, and blank lines are ignored. Any other line that is not a full commit id of the repository's object format (40 lower-case hex digits, 64 in a sha256 repository) fails every run with `pins-check`: an abbreviated id, a comment, a pattern or white space around the id. Only the repository's admins can edit it, the same people as `OWNER_SIGNERS`. Whoever can edit one could already list a key of their own, so a pin gives no one more than they have. Like the rest of `owner-trust` it is advisory.

Operating rules (D9):

- **(a) Pin only after a green run.** A pin is added only after a green `owner-trust` run that verified that exact commit by its signature (`bootstrap accepted signer=...`, with the notice naming its id). The workflow proposes the id in that notice and never writes `OWNER_BOOTSTRAP` itself; only a repository admin does, by hand.
- **(b) Review each pin after a suspected compromise.** Every pin is reviewed one by one ([below](#after-a-suspected-compromise)). The key that signed a pinned commit is read from the commit's own signature, which stays in the commit, so nothing but the id is kept beside the pin. A pin is removed by deleting its line from `OWNER_BOOTSTRAP`. From then on `owner-trust` is red for that commit, until you sign a new bootstrap commit or pin it again.

## Retiring a key

A key is retired by removing its line, or by setting `valid-before="YYYYMMDD"` on it (the line ends at 00:00:00 UTC that day). Before either:

1. Check that the bootstrap is pinned: `gh variable get OWNER_BOOTSTRAP --repo OWNER/REPO` lists every id a `Pin the owner bootstrap` notice named, and the latest `owner-trust` run shows `pinned=` for each transition and no notice.
2. Change the line in `/etc/qargi/owner_signers` (`sudoedit`) and in `OWNER_SIGNERS`.
3. Run `owner-trust` by hand (`gh workflow run owner-trust.yml --repo OWNER/REPO`). It stays green. From now on a transition signed by the retired key that is not pinned fails with `sig-key` (line removed) or `sig-expired` (date passed), and the run says that its id is not in `OWNER_BOOTSTRAP`.

Tags signed by a retired key are treated as in [Losing the keys](#losing-the-keys): new actions on them refuse.

### After a suspected compromise

Pins stay valid after a compromise too: a pin names one commit, and a stolen key cannot make another commit with that id. But a key you no longer control may have signed a bootstrap commit that went green and was pinned without your noticing. So after you remove the key's lines, review each pinned commit and keep only those you recognise. For each ID in `OWNER_BOOTSTRAP`, in a clone of the repository:

```
git --no-replace-objects show --stat --format=fuller ID
git --no-replace-objects show ID:.check-record/allowed_signers
git --no-replace-objects branch -r --contains ID
```

To read which key signed the commit, take the key from the commit's own signature (it stays in the commit, so no signers file is needed) and compare its fingerprint with those of the keys you know (`ssh-keygen -l -f KEYFILE`, one key each):

```
D=$(mktemp -d)
git --no-replace-objects cat-file commit ID > "$D/commit"
sed -n '/^gpgsig /,/^ -----END SSH SIGNATURE-----/{s/^gpgsig //;s/^ //;p}' "$D/commit" > "$D/sig"
awk '/^gpgsig /{s=1;next} s&&/^ /{next} {s=0;print}' "$D/commit" > "$D/payload"
ssh-keygen -Y check-novalidate -n git -s "$D/sig" < "$D/payload"
```

The last command prints `Good "git" signature with ... key SHA256:...`, the fingerprint of the key that signed ID.

Keep the ID only when all of these hold:

- the key that signed it is one of yours (the fingerprint above), or you know why another key signed it;
- it has one parent, and its only changes are the three added files `.check-record/allowed_signers`, `sandbox_profiles` and `envs`;
- its author, date and message are those of the bootstrap you made;
- `allowed_signers` lists only keys you know (the marshal's and the gate's);
- it is on the branches where you put it.

Then set `OWNER_BOOTSTRAP` to the ids you kept (`gh variable set`, as above; a pin is removed by deleting its line) and run `owner-trust` by hand. A transition whose pin you dropped fails from then on, until you sign a new bootstrap commit or pin it again. That commit is still in the history of the branch, and the failing run is the sign that it needs looking into; the check does not remove it.

## Losing the keys

Losing one key: check that the bootstrap is pinned ([Retiring a key](#retiring-a-key), step 1), remove the key's lines from `/etc/qargi/owner_signers` (with `sudo`) and from `OWNER_SIGNERS`, then enrol a replacement. If the key may be in someone else's hands, also review the pins ([After a suspected compromise](#after-a-suspected-compromise)).

Losing both is a written drill, and there is no standing recovery key:

1. Enrol a new hardware key as in [the first sitting](owner-keys-sitting.md#1-enrol-the-keys).
2. On the host, with `sudo`, replace the lines of the lost keys in `/etc/qargi/owner_signers` with the new key's line (`sudoedit /etc/qargi/owner_signers`).
3. Replace the lines in the repository variable `OWNER_SIGNERS` (a repository admin).
4. Run `qargi owner signers status` and compare its digest with the workflow's.
5. Review the pins of `OWNER_BOOTSTRAP` ([After a suspected compromise](#after-a-suspected-compromise)) and run `owner-trust` by hand. A bootstrap that was pinned stays valid; one that was not fails until you have checked it and pinned it.

Tags signed by the lost keys then no longer verify against the current file (`currently unlisted`): `release publish`, `site`, `assets` and `sign` refuse them. The receipts under the state's `release` directory keep what was verified at the time, and `release status` reads them: when the receipt of the version records the same tag object, it says `verified at T by KEY, currently unlisted`, with the time and key of the receipt's latest verification; otherwise it warns that the tag is not the owner's signed tag. That line is display only, from this host's own receipt, never from a date in the tag.

## Stated limits

- Members, the lead and the owner's shell run as one operating-system user on today's host. A terminal check, the guard and a minimal environment prevent mistakes and substituted helpers; they are not authentication. The authentication is the device's touch and PIN. A software key has only its passphrase.
- Only the root-owned signers file resists a hostile process of the same user. The home file is detected, not protected.
- The release and owner-trust checks are advisory (above). The release files carry the owner's signature only when `release sign` made it.
- A device can report verification it was not asked for, so what a key really prompts is recorded at the sitting.
