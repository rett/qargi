# The first sitting with the keys

A checklist for the owner's first enrolment of the physical keys; the background is in [Owner keys](owner-keys.md). Run it at your own terminal, never in an agent session. Steps 0 to 2 run on your **laptop**, the machine that signs ([Signing on the owner's laptop](owner-signing-laptop.md)): the PIN is typed there and only the public lines travel to the host. Steps 3 to 5 run on the host. `OWNER/REPO`, `PROJECT` and the file names are examples. No key material belongs in a repository, a chat or a note: the public lines go into the signers file only.

Three keys: keys 1 and 2 are yours (daily and backup), key 3 is a test key that is wiped at the end. Grant credentials are not enrolled: grants are not built.

## 0. Before

On the laptop, with a key plugged in, the checks of [the laptop](owner-signing-laptop.md#checking-the-laptop) that come before enrolment:

```
ssh -V                               # OpenSSH_8.4 or newer: -O verify-required is not in older versions
ssh -Q key | grep '^sk-'             # sk-ssh-ed25519@openssh.com is listed
mkdir -m 0700 ~/owner-keys
cd ~/owner-keys
```

On the host, `qargi doctor` shows an `owner-sk` line that is ok: the host's `ssh-keygen` verifies sk signatures. The host only verifies, so it needs no key and no PIN.

Set the PIN of each key with the maker's tool, and read its free resident-credential capacity with that tool. Each of keys 1 and 2 holds one credential here.

## 1. Enrol the keys

On the laptop, plug in key 1 only. Give the PIN and touch the key when `ssh-keygen` asks.

```
ssh-keygen -t ed25519-sk -O resident -O verify-required -O application=ssh:qargi-owner -C "qargi owner key 1" -f qargi-owner-1
ssh-keygen -l -f qargi-owner-1.pub
```

Repeat with key 2 only (`-C "qargi owner key 2" -f qargi-owner-2`). If a key does not support `ed25519-sk`, use `-t ecdsa-sk`; qargi accepts both.

Check that a resident credential can be recovered from key 1 alone. This is how the laptop gets its handle files again later, with no file from the host:

```
mkdir recover && cd recover
ssh-keygen -K
ssh-keygen -l -f FILE.pub      # for the file ssh-keygen wrote; the fingerprint is the one of key 1
cd .. && rm -r recover
```

A key that was enrolled on the host before the request flow existed left handle files there. They are handles, not the secret, but they do not belong on the host: delete them.

## 2. Key 3, the test key

On the laptop, plug in key 3 only, with its own application so that it can never stand for the owner:

```
ssh-keygen -t ed25519-sk -O resident -O verify-required -O application=ssh:qargi-scratch -C "qargi scratch key" -f scratch-3
printf 'scratch\n' > scratch.txt
ssh-keygen -Y sign -f scratch-3 -n qargi-release-file/1 scratch.txt
ssh-keygen -Y check-novalidate -n qargi-release-file/1 -s scratch.txt.sig < scratch.txt
```

Write down what the key asked for (touch, PIN). Then wipe it: remove the credential from key 3 with the maker's tool (or reset the key), and

```
rm scratch-3 scratch-3.pub scratch.txt scratch.txt.sig
```

Key 3 is never listed in the signers file.

## 3. Install the signers file

Copy the two `.pub` files (public lines only) to the host; nothing else leaves the laptop. Then, on the host:

```
printf 'qargi-owner namespaces="git,qargi-release-file/1" %s\n' "$(cat qargi-owner-1.pub)" > owner_signers.new
printf 'qargi-owner namespaces="git,qargi-release-file/1" %s\n' "$(cat qargi-owner-2.pub)" >> owner_signers.new
sudo install -d -m 0755 -o root -g root /etc/qargi
sudo install -m 0644 -o root -g root owner_signers.new /etc/qargi/owner_signers
```

From now on `owner_signers` in the qargi home, if there is one, is not read.

## 4. Set the CI variables and the project's answers

```
gh variable set OWNER_SIGNERS --repo OWNER/REPO --body "$(cat /etc/qargi/owner_signers)"
gh workflow run owner-trust.yml --repo OWNER/REPO
gh run list --workflow owner-trust.yml --repo OWNER/REPO --limit 1
```

The run fails with `signers-check` if the variable is invalid, and it fails while master does not yet hold the workflow's scripts: set the variable after the release that brings them. If it passes with `nothing was verified`, the variable is not set ([Before the first key](owner-keys.md#before-the-first-key)).

After the first green run that verifies the bootstrap commit (the commit that first adds `.check-record/`), pin that commit so that it stays valid when a key is retired. The run's summary has a notice, `Pin the owner bootstrap`, and its log a line `unpinned: bootstrap transition ID ...`; check that ID is the bootstrap you signed ([how](owner-keys.md#after-a-suspected-compromise)), then:

```
gh variable set OWNER_BOOTSTRAP --repo OWNER/REPO --body "ID"
gh workflow run owner-trust.yml --repo OWNER/REPO
```

The new run reads `bootstrap accepted pinned=ID` and gives no notice. If the run says `no bootstrap transition`, the history holds no bootstrap commit yet: pin it after the first run that verifies it ([Pinning the bootstrap commit](owner-keys.md#pinning-the-bootstrap-commit)).

Then set the three answers of [Owner keys](owner-keys.md#the-principal-and-the-application), each with the plan token its first run prints and `--approved "..."`.

## 5. Check

```
qargi owner signers status --project PROJECT
```

Expect `protected (root-owned, under /etc/qargi ...)`, two lines, `accepted for git: yes` and `accepted for qargi-release-file/1: yes` on both, and `accepted for grants: no`. Its `sha256` is the digest the workflow prints on its `signers-check: ok` line.

`status` reads the file; it does not verify a signature. The flags of a real signature are checked by the first `qargi release sign-tag --signature` (or `release sign --signature`), and on the laptop before that by the scratch signature of [the laptop's checks](owner-signing-laptop.md#checking-the-laptop), whose `qargi-sign-check inspect` shows `touch yes, PIN yes`: a key that reports no touch or no verification is refused on the host (`sig-flags`) and nothing is signed or pushed. Record, for each key, what it asked for at that signature.
