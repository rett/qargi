# Owner signers file

The file of the owner's public keys, the verb that shows it and the codes of the owner signature checks. Why it exists, where it lives and how it is used are in [Owner keys](../flow/owner-keys.md). The code is `lib/owner_sig.py`, the one place that accepts the owner's keys.

## The file

`/etc/qargi/owner_signers` when it exists (root-owned, with every directory above it), else `owner_signers` in the qargi home (unprotected). One line per key; blank lines and lines starting with `#` are skipped:

```
PRINCIPAL namespaces="NS[,NS]"[,valid-before="YYYYMMDD"] TYPE BASE64 [COMMENT]
```

- The options are one comma-separated field, as OpenSSH reads it. `PRINCIPAL` and each namespace are literal words: no `*`, `?`, `!` or pattern list.
- A namespace is `git`, `qargi-release-file/1` or `qargi-grant/1`. `qargi-grant/1` takes only security keys.
- `TYPE` is `sk-ssh-ed25519@openssh.com`, `sk-ecdsa-sha2-nistp256@openssh.com` or `ssh-ed25519`. A certificate, `webauthn-sk-ecdsa-sha2-nistp256@openssh.com` and any other type are refused.
- `valid-before` is a calendar date and means 00:00:00 UTC of that day. A key removed from the file is `currently unlisted` whatever its date.
- Refused, and with it the whole file: `cert-authority`, any other option or an option twice, a key on two lines, non-ASCII or control characters, and a key that is also a key of the marshal, the gate or a render signer.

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

The owner signature checks print their code in the message (`qargi owner signers status: refused: CODE: reason`; `the owner signature is refused [CODE]`). They are not in the catalogue of [Refusals](refusals.md) except `tag-foreign`, `push-dest-multiple` and `push-uncertain` of an owner-signed release finish.

| Group | Codes |
|---|---|
| the signers file | `signers-missing` (neither place has one), `signers-unsafe` (a directory or the file is not root's or the user's, is writable by others or is not a regular file), `signers-grammar` (a line breaks the grammar: the number is given), `signers-not-distinct` (an owner key is also an automated key) |
| a signature | `sig-armor`, `sig-malformed`, `sig-kind`, `sig-mismatch`, `sig-namespace`, `sig-reserved` (the namespace `git` is for tag and commit objects only), `sig-type`, `sig-principal`, `sig-key` (the key is not listed), `sig-expired`, `sig-application`, `sig-invalid`, `sig-flags` (a security key did not report the touch or the PIN its namespace needs) |
| signing | `sign-checkout`, `sign-terminal`, `sign-context` (a member run or a nested call), `sign-payload`, `sign-failed`, `owner-key` (the file is not an owner key), `owner-key-unprotected` (a software key that is not passphrase-encrypted, 0600 and outside the repositories and qargi's directories) |
| objects and tools | `object-read`, `object-id`, `object-grafts`, `object-type`, `object-shape`, `object-target`, `object-tag-name`, `object-sig`, `object-trust` (the tag or commit is not the one that was asked for, or its trust inputs lie inside the repository), `keygen-missing`, `keygen-unsafe`, `git-missing`, `git-unsafe` (the tool is not root's in a fixed system path) |

A receipt of a verified signature (schema `qargi.owner-sig-receipt/1`) names the principal, the namespace, the key fingerprint and type, the application, the flags it reported and the flags required, the line of the file, the digest of the file, whether it was unprotected and the time. A release's receipt is `PROJECT-VERSION.owner.json` in the state's `release` directory.

`qargi doctor` has a check `owner-sk`, and `make doctor` a line, for whether the `ssh-keygen` that verifies the signatures verifies a security-key signature; see [Checking the host](../install-and-upgrade/README.md#checking-the-host).
