# Owner signers file

The file of the owner's public keys, the verb that shows it and the codes of the owner signature checks. Why it exists, where it lives and how it is used are in [Owner keys](../flow/owner-keys.md). The code is `lib/owner_sig.py`, the one place that accepts the owner's keys.

## The file

`/etc/qargi/owner_signers` when it exists (root-owned, with every directory above it), else `owner_signers` in the qargi home (unprotected). No answer and no variable moves `/etc/qargi/owner_signers`; the fallback follows the qargi home, which is `QARGI_HOME` when that variable is set (else `~/.qargi`), so `QARGI_HOME` moves it. One line per key; blank lines and lines starting with `#` are skipped:

```
PRINCIPAL namespaces="NS[,NS]"[,valid-before="YYYYMMDD"] TYPE BASE64 [COMMENT]
```

- The options are one comma-separated field, as OpenSSH reads it. `PRINCIPAL` and each namespace are literal words: no `*`, `?`, `!` or pattern list.
- A namespace is `git`, `qargi-release-file/1` or `qargi-grant/1`. `qargi-grant/1` takes only security keys.
- `TYPE` is `sk-ssh-ed25519@openssh.com`, `sk-ecdsa-sha2-nistp256@openssh.com` or `ssh-ed25519`. A certificate, `webauthn-sk-ecdsa-sha2-nistp256@openssh.com` and any other type are refused.
- `valid-before` is a calendar date and means 00:00:00 UTC of that day. A key removed from the file is `currently unlisted` whatever its date.
- Refused, and with it the whole file: `cert-authority`, any other option or an option twice, a key on two lines, non-ASCII or control characters, and a key that is also a key of an automated signer qargi reads on this host: a public key under `credentials/` of the configuration (`*.pub`: the marshal's key, a grantee's key), a key of a marshal allowed signers file (`marshal/*.signers` of the state) or of the signers accepted for whole-suite runs on another host (`marshal/*.suite-signers`) and, where a repository is known (the project's repository for the release verbs, the work tree around the working directory for `owner signers status`), a key of its `.check-record/allowed_signers` (the gate's signers). The render signers (the `render.owner` pin and the render gate's own key) are not compared.

What each namespace takes:

| Namespace | Signs | Key types | A security key must report |
|---|---|---|---|
| `git` | the release tag and the bootstrap commit | all three | touch and PIN |
| `qargi-release-file/1` | the files of a release | all three | touch and PIN |
| `qargi-grant/1` | grants | the two security key types | touch |

OpenSSH accepts a security key's signature without these flags, so qargi reads them from the signed bytes and refuses a signature that lacks one (`sig-flags`). They say what the key reported; they do not prove that a PIN was typed for that signature. A software key reports none, and its receipt says so.

## The repository variables

The `release` and `owner-trust` workflows of a repository that uses an owner-signed release read two repository variables, as data and never run; [Owner keys](../flow/owner-keys.md) describes how each is set, checked and changed. Only the repository's admins can edit them, and `qargi owner signers status` reads neither.

- `OWNER_SIGNERS`: the text of the signers file (public keys, not a secret), which the workflows verify the owner's tag and bootstrap commit against ([The repository variable OWNER_SIGNERS](../flow/owner-keys.md#the-repository-variable-owner_signers)). An invalid value fails every run (`signers-check`), and so does a missing or empty one, except [before the first key](../flow/owner-keys.md#before-the-first-key).
- `OWNER_BOOTSTRAP`: the pins of the bootstrap commits, one full commit id per line (40 lower-case hex digits, 64 in a sha256 repository; blank lines are ignored, unset or empty is no pin). `owner-trust` accepts a pinned commit by its id, whichever key signed it and whether that key is still listed, so that retiring the key that signed the bootstrap does not fail every later run; the commit must still have one parent and add the three trust files and nothing else. A line that is not a full id fails every run of `owner-trust` (`pins-check`). `release` only sees whether the variable is blank: a pin ends the state [before the first key](../flow/owner-keys.md#before-the-first-key). A signed bootstrap that is not pinned verifies, with a notice (`Pin the owner bootstrap`) that names the id to pin ([Pinning the bootstrap commit](../flow/owner-keys.md#pinning-the-bootstrap-commit)).

## `qargi owner signers status`

```
qargi owner signers status [--project PROJECT] [--json]
```

Shows the file as qargi reads it and changes nothing: no file, no audit line, no key asked.

```
location: /etc/qargi/owner_signers
protection: protected (root-owned, under /etc/qargi: this user cannot rewrite it)
sha256: <digest of the bytes read>
checked at: <UTC time>
lines: 1
project: PROJECT (a line counts only for owner.principal, and an sk key only for the application its row asks for)

line 1: qargi-owner  sk-ssh-ed25519@openssh.com
  key: SHA256:<fingerprint>  application ssh:qargi-owner
  namespaces: git, qargi-release-file/1   valid-before: none
  accepted for git: yes
  accepted for qargi-release-file/1: yes
  accepted for grants: no (the line does not list the namespace qargi-grant/1)
```

The home file reads `protection: unprotected: not protected from this user ...`; a software key's line reads `(software key: no touch or PIN)`. `sha256` is the digest every owner receipt carries.

Without `--project` the principal and the application are not checked, and the output says so. With it, a line counts only for `owner.principal` and an sk key only for `owner.application` (`git` and `qargi-release-file/1`) or `owner.grant_application` (grants). A line is accepted for a namespace when it lists it, its key type is one the namespace takes (a software key never signs a grant) and `valid-before` has not passed; the reason is printed when it is not.

`--json` prints one object of the kind `qargi-owner-signers-status` (schema 1): `path`, `protected`, `sha256`, `checked_at`, `project`, `answers_checked` and `lines`, each with `line`, `principal`, `key_type`, `key_fingerprint`, `application`, `software_key`, `namespaces`, `valid_before` and `accepted` (for `git`, `qargi-release-file/1` and `grants`: `namespace`, `accepted`, `why`).

Exit status: 0 the file was read; 1 it is refused (nothing on standard output; the code and the reason on standard error); 2 a wrong call or a project that is not stored.

## Codes

The owner signature checks print their code in the message (`qargi owner signers status: refused: CODE: reason`; `the owner signature is refused [CODE]`). Every code, with its rule, why it exists, the verbs that print it and what to do next, is in the catalogue of [Refusals](refusals.md): the class `owner-signature` holds the codes of the signers file (`signers-*`), of a signature (`sig-*`), of signing (`sign-*`, `owner-key`, `owner-key-unprotected`), of the objects that are verified (`object-*`) and of the tools (`keygen-*`, `git-*`); `sign-context` (a member run, a nested call or a coordinator session asked for an owner signature), which the signing verb refuses with exit 2, is alone in the class `owner-context`; it is not a member guard's refusal. The change of an owner answer is refused with `owner-answer-unapproved` (class `project-rule`), and `tag-foreign`, `push-dest-multiple` and `push-uncertain` belong to an owner-signed release finish.

A receipt of a verified signature (schema `qargi.owner-sig-receipt/1`) names the principal, the namespace, the key fingerprint and type, the application, the flags it reported and the flags required, the line of the file, the digest of the file, whether it was unprotected and the time. A release's receipt is `PROJECT-VERSION.owner.json` in the state's `release` directory.

Its fields are `schema`, `principal`, `namespace`, `key_fingerprint`, `key_type`, `application`, `flags`, `flags_required`, `counter`, `software_key`, `note`, `line`, `valid_before`, `message_sha256`, `signers_path`, `signers_sha256`, `unprotected` and `verified_at`. A receipt of a tag or a commit also has `object_id`, `object_type`, `object_format`, `tag_name`, `target`, `tree` and `parents`; a signature that was made on another machine and taken in also has `origin` `request`. The record of a release keeps only some of these fields.

**The state of a tag.** `qargi release status`, the release plans and `qargi upgrade` show what the signature of a tag is on this host:

| Shown as | When | Codes |
|---|---|---|
| `not checked` | the check itself could not run; never read as another state | `usage`, `object-read`, `object-trust`, `git-missing`, `git-unsafe`, `keygen-missing`, `keygen-unsafe`, `error` |
| `unsigned` | a lightweight tag, or an annotated tag without a signature | `lightweight`, `annotated` |
| `does not verify` | a signature that fails, or an object that is not the tag asked for | the other `object-*` and the `sig-*` codes |
| `no key in use` | there is a signature, and this host has no key for it | `signers-*`, `no-git-key` |
| `signed` | a key that the signers file lists now signed the tag | none |

A tag whose only listed key has expired reads `does not verify`, with `sig-expired`.

**Before the owner is asked to sign.** The verbs that sign check first that this is no member run, nested call or coordinator session, that the code is the installed qargi, that there is a terminal, that the key file is a regular file of yours, and that the key is listed for the namespace and is not the key of an automated signer. A software key must also have a passphrase, mode 600 or stricter and no second name (a hard link), and lie outside every repository, run and qargi directory. Then the verb shows what is signed. `ssh-keygen` runs with a small environment that qargi sets, without an agent, and asks for the PIN or passphrase itself; the result is verified at once. A signature made elsewhere passes the same verification.

`qargi upgrade` prints what the signature of a tag is by this file, and with the owner's rule `upgrade_signed` at `required` it goes only to a tag that verifies ([Upgrading the installed tool](../install-and-upgrade/README.md#upgrading-the-installed-tool)).

`qargi doctor` has a check `owner-sk`, and `make doctor` a line, for whether the `ssh-keygen` that verifies the signatures verifies a security-key signature; see [Checking the host](../install-and-upgrade/README.md#checking-the-host).
