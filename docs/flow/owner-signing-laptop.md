# Signing on the owner's laptop

The owner signs with a hardware key on their own laptop, from a request file. The host writes the request and verifies what comes back; the key, its PIN and the touch never reach it, and no agent connection is forwarded. This page is the laptop's side: what it needs, the checker that tests a request against the public remote, the same test by hand, the check of the release files and the notes per system. The host's side (the verbs, the files, the refusals) is [Signing a release tag](owner-keys.md#signing-a-release-tag) in [Owner keys](owner-keys.md); the first enrolment is [the first sitting](owner-keys-sitting.md).

- [What the laptop does](#what-the-laptop-does)
- [Prerequisites](#prerequisites)
- [Checking the laptop](#checking-the-laptop)
- [The checker](#the-checker)
- [Signing a tag](#signing-a-tag)
- [What the tag check proves, and what it does not](#what-the-tag-check-proves-and-what-it-does-not)
- [The same check by hand](#the-same-check-by-hand)
- [The release files](#the-release-files)
- [Per system](#per-system)

## What the laptop does

1. The host writes a request directory (`qargi release sign-tag VERSION --request`) holding the **payload**, a plain file whose bytes are exactly the bytes the host verifies later, and the **request** beside it, which is not signed and holds what a checker needs to test the payload against the public remote.
2. You copy the directory to the laptop, check it there, and sign the payload with `ssh-keygen -Y sign`. Nothing else is needed for the signing step itself: a laptop with only OpenSSH can sign.
3. You copy the `.sig` file back and the host verifies it exactly as it verifies a signature made on the host (`qargi release sign-tag VERSION --signature FILE`).

Both copies are started **on the laptop**, with agent forwarding off, so that nothing on the host can reach the key. The host prints the line, with its own path:

```
scp -o ForwardAgent=no -r HOST:DIR .
scp FILE.sig HOST:DIR/
```

A project can make this the only way. With the owner answer `owner.signing` set to `request` (a plan token and the owner's words, like the other owner answers), the host refuses signing with a key on the host, for the tag and for the release files, with `sign-on-host-off`, and only `--request` and `--signature FILE` sign; see [Owner keys](owner-keys.md#signing-with-a-key-on-the-host).

Both files of a request are ASCII with LF line ends. The host prints the sha256 of the payload when it writes the request, the checker prints it on the laptop, and `--signature` prints it again; that is a transport check only. A request is open for 72 hours: the checker refuses an expired one, and so does the host. The time the payload itself states, which is signed (the tagger time of a tag, the created time of a list), bounds a signature too: the checker refuses one over 72 hours old or ahead of the laptop's clock, and the host takes a signature in only within 72 hours of it (`sign-request-expired`), whatever the request's `expires` says, since that line is not signed.

## Prerequisites

| Need | Minimum | Why |
|---|---|---|
| OpenSSH client tools (`ssh-keygen`) | 8.4; use the newest the system offers | 8.2 added `sk-ssh-ed25519@openssh.com` keys and `ssh-keygen -K`; 8.4 added `-O verify-required`, and the release keys are verify-required. `-Y sign` is older (8.1). |
| FIDO support in that OpenSSH | built in, or a provider library | Without it `ssh-keygen` knows the key type but cannot talk to the device. |
| A key whose firmware has Ed25519 | most current keys do | Otherwise make the key with `-t ecdsa-sk`, which qargi accepts. |
| git 2.38 or newer, Python 3.8 or newer | for the checker only | The checker uses `git merge-tree --write-tree`. Signing itself needs only `ssh-keygen`. |

USB only: OpenSSH cannot use the key over NFC, as far as is known.

## Checking the laptop

All on the laptop, with the key plugged in. The resident credentials were made with `-O resident`, so the laptop needs no file from the host: `ssh-keygen -K` writes the key's handle files again from the device, with the PIN.

```
ssh -V                               # OpenSSH_8.4 or newer
ssh -Q key | grep '^sk-'             # sk-ssh-ed25519@openssh.com is listed: the client knows the type
mkdir -m 700 ~/owner-keys && cd ~/owner-keys
ssh-keygen -K                        # asks for the PIN; writes the handle files of the resident credentials
ssh-keygen -l -f id_ed25519_sk_rk_qargi-owner.pub     # the fingerprint the host's signers file lists
```

`ssh -Q key` shows only that the type is compiled in. The real probe is `ssh-keygen -K` succeeding, and then one scratch signature whose flags the checker reads:

```
printf 'scratch\n' > s.txt
ssh-keygen -Y sign -f id_ed25519_sk_rk_qargi-owner -n qargi-scratch s.txt
qargi-sign-check inspect s.txt.sig
```

It must show `touch yes, PIN yes` on its `flags` line. A signature in the namespace `qargi-scratch` is valid for nothing in qargi. `-f` names the handle file, not the `.pub`: with a `.pub`, `ssh-keygen` asks an agent (`qargi-sign-check sign` refuses a `--key` that ends in `.pub` for the same reason).

The names `-K` writes include the application's suffix (`ssh:qargi-owner` gives `..._rk_qargi-owner`); the exact name is from memory, so read it from the directory. A handle file is a handle, not the secret; keep it at mode 0600 outside any repository, and never copy it to the host. If the scratch signature does not show both flags, the host refuses every release signature from that laptop (`sig-flags`), and the answer is another key or machine, not a weaker rule.

## The checker

`qargi-sign-check` is one Python file that uses only the standard library, `git` and `ssh-keygen`. It imports nothing from qargi, never checks out a work tree and never runs anything from the repository: the clone it makes is bare, in a new temporary directory, and every `git` and `ssh-keygen` it runs has that directory as its working directory, never one of yours. The request directory holds the payload, its request and, once signed, the `.sig`, and nothing else: the checker refuses a directory that holds any other file or directory, so copy each request into a directory of its own and keep your own files out of it.

```
qargi-sign-check check DIR --remote URL [--branch NAME] [--signers FILE [--principal P]] [--compare FILE]
qargi-sign-check sign DIR --remote URL --key STUB [--branch NAME] [--signers FILE [--principal P]] [--compare FILE]
qargi-sign-check inspect FILE.sig
```

- `check` tests a request directory and signs nothing. Exit 0 is a pass; 1 is a failure, printed as `FAIL: ...` and `do not sign`; 2 is a usage error; 3 is `not checkable: ...` (no remote branch, no `merge-tree`): signing without the check is then trust in the host alone, and the checker says so.
- `sign` does the same check, shows what it found, asks `sign? [yes/NO]` and only on `yes` runs `ssh-keygen -Y sign -f STUB -n NAMESPACE` on a private copy of the very bytes it checked, without an agent. It writes `PAYLOAD.sig` into the directory and prints the signature's key, namespace and flags. `STUB` is the handle file from [the checks](#checking-the-laptop), not its `.pub`.
- `inspect` shows the key fingerprint, the namespace and the flags (touch, PIN) of a signature file, and verifies nothing.

`--remote URL` is the public repository, given by you on the laptop (a shell alias per project is enough). It is never read from the request: the request's `push-to` is shown and compared with it as text, and a difference is reported and nothing more.

### Where the checker comes from

Never from the host and never from the request directory. Take `bin/qargi-sign-check` out of a release tag that you verified on the laptop yourself (`git verify-tag` with your own signers file), and copy it once to a directory on your `PATH`. The request format is versioned (`qargi-sign-request/1`), so the copy changes rarely. The first copy has no earlier trusted tag: read it once, which is why it is small and imports nothing.

## Signing a tag

```
qargi-sign-check sign DIR --remote URL --key STUB
```

The checker runs these steps, in order; any failure stops with `FAIL: ...` and `do not sign`:

1. The request parses: exactly the lines of the format, in order, ASCII, bounded lengths, `kind release-tag`, `namespace git`, a lifetime of at most 72 hours that has not passed, and a created time not ahead of the laptop's clock (five minutes of slack).
2. The payload's sha256 is the request's `payload-sha256`, and the payload is byte for byte `object TARGET`, `type commit`, `tag VERSION`, a tagger line, an empty line and `VERSION`, with TARGET and VERSION of the request. The request cannot describe one thing and the payload another. The tagger time is at most 72 hours old and not ahead of the laptop's clock.
3. The request's `target-commit` (the raw bytes of the merge commit, which is local on the host until the push) hashes to `target`. From here on the bytes of the commit that the tag names are known.
4. That commit has exactly two parents, `master-before` then `release-head`, and no header but tree, parent, parent, author, committer (and an encoding).
5. The request's `release-branch` is the branch of its version: `RELEASE-KIND/VERSION` from the request's `release-kind` and `version` (`release/1.2.3`, or `hotfix/1.2.4` for a hotfix). A project whose release branches are named otherwise is checked with `--branch NAME`, the name you give on the laptop; the request is never trusted for it. Any other branch is `FAIL`: the pull request whose checks you read is the one of that branch. A fresh bare clone of `--remote` into a new temporary directory then shows `refs/heads/master` at `master-before` and that branch at `release-head`.
6. The commit's tree is the one `git merge-tree --write-tree master-before release-head` computes in that clone. Equal to the tree of the release head, the checker says `content: identical to the release head of BRANCH (the tree the pull request's checks ran on)`, the usual case for a git-flow release. Equal to the clean merge but different from the release head, it lists the paths that differ and you decide. Not equal, or the merge has conflicts, is `FAIL`: a release merge resolved by hand is not signed. Resolve the conflict on the release branch so that the merge is clean, and prepare the finish again.
7. It prints the commit's author, committer and message (escaped; a message over 20 lines ends with `... N more lines`), the number of commits and the diffstat of `master-before..release-head`, the tagger and its age, `expires`, a line that the merge into the second branch (`second`) is not covered by your signature (the push plan on the host covers it), and a closing paragraph of what the check does not establish.
8. `PASS`, the payload's sha256 and the command it runs for you: `ssh-keygen -Y sign -f STUB -n git PROJECT-VERSION.tag`.

Then read, in your own browser session, the release pull request: its head is the report's `release-head` and its checks should be green. Copy `PROJECT-VERSION.tag.sig` back to the host (see [above](#what-the-laptop-does)) and the lead or you runs `qargi release sign-tag VERSION --signature FILE`.

## What the tag check proves, and what it does not

If the checker passes and the laptop is sound, then whatever the host is or does, the signed tag names a commit whose content is fully determined by two commits the laptop fetched itself from the public remote, plus commit metadata you read. The host cannot slip in a tree: a tree that is not the mechanical merge fails step 6, and a commit with other parents fails step 4. The signature is useless for any other commit or tag name.

It does not establish:

- That the release head is good. The laptop sees that it is public and what it changes; its quality is the pull request's checks and review, which you read on the hosting service. The host's agents pushed that branch.
- That the host will push what was signed, or push at all. It can only use the signed tag for that commit; it can still withhold it. The push has its own plan and the owner's words.
- The merge into the second branch (develop in git-flow): shown, not signed, not checked.
- That the remote is honest. The checker trusts the hosting service and the URL you gave.
- A project with no origin, or whose release branch is not pushed: exit 3. You can still sign from the payload alone; that is then trust in the host.
- The laptop itself, and the checker's own copy.
- What happens between the check and `qargi release finish`: the remote may move, and the host's push leases and its resume plan handle that.

The checker names `refs/heads/master` as the branch the release merges into, and `RELEASE-KIND/VERSION`, or your `--branch NAME`, as the branch the release comes from.

## The same check by hand

For a laptop without Python. The clone goes beside the request directory, never inside it: the request directory holds the request alone (the checker refuses one that holds anything else). `D` is the request directory as you copied it; `B` is the release branch, `RELEASE-KIND/VERSION` from the request's `release-kind` and `version` (`release/1.2.3`, or `hotfix/1.2.4` for a hotfix), or the name your project gives its release branches, which you know without the request:

```
D=~/PROJECT-VERSION-tag; B=release/VERSION                     # the request directory and the release branch, as you know them
grep -x "release-branch $B" "$D/PROJECT-VERSION.tag.request"   # the request names that branch; no line printed: do not sign
git clone --bare URL ~/chk && cd ~/chk                          # a new directory, outside D
git rev-parse refs/heads/master "refs/heads/$B"                # = master-before, release-head of the request
awk '$1=="target-commit"{print $2}' "$D/PROJECT-VERSION.tag.request" | base64 -d > c
git hash-object -t commit c                                    # = target = the "object" line of the payload
head -3 c                                                      # tree T, parent master-before, parent release-head
git merge-tree --write-tree MASTER_BEFORE RELEASE_HEAD         # = T
```

Compare the printed ids with the lines of the request (`master-before`, `release-head`, `target`) and with the payload (`cat "$D/PROJECT-VERSION.tag"`), and `sha256sum "$D/PROJECT-VERSION.tag"` with `payload-sha256`. The tagger line of the payload ends with its time in seconds and its zone; `date -d @SECONDS` must be within the last 72 hours. A repository with the sha256 object format has 64-digit ids throughout. Then sign the payload yourself; `ssh-keygen` writes `PROJECT-VERSION.tag.sig` beside it, in `D`:

```
ssh-keygen -Y sign -f STUB -n git "$D/PROJECT-VERSION.tag"
```

The by-hand check covers steps 2 to 6 of the checker; it does not read the request's other lines for you. Reading the commit's author, committer and message (`cat c` after the first blank line) and the pull request is yours. Remove `~/chk` afterwards.

## The release files

With the checksum list ([Owner keys](owner-keys.md#signing-the-release-files)), the same directory shape holds `PROJECT-VERSION.SHA256SUMS` as the payload (namespace `qargi-release-file/1`) and its request, `kind release-files`. The checker's test is smaller:

1. The request and the list parse, the list has its six header lines (project, version, tag object, commit, created: each the request's, the created time too) and one line per file, sorted by name, and the list's sha256 is the request's.
2. A fresh clone with tags shows `refs/tags/VERSION` as the tag object the list names, an annotated tag whose commit is the one the list names. With `--signers FILE` (your own public lines on the laptop) the tag's signature is verified with `ssh-keygen -Y verify`, which confirms that the list belongs to the tag you signed. The principal it is verified for is yours, never the request's: `--principal P`, else the one principal FILE lists (a file that lists more than one, or a pattern, is a usage error that asks for `--principal`). Without `--signers` the report says `NOT VERIFIED` and ends with a `WARNING: NOT VERIFIED` line, and `sign` refuses to sign a list (exit 2): give it your signers file.
3. The entries are printed. With `--compare FILE`, any sha256sum list you got independently (for example the checksum file the release workflow builds from the tag, downloaded on the laptop from the hosting service's release), each name is `same`, `differs` (a failure) or `only here`.

**The honest gap.** The digests are the host's statement about files the host built, and git cannot confirm them. A digest compared with one made elsewhere is confirmed, for the entry it covers; files only the host builds stay the host's claim, and the checker ends with that sentence. Whether the host's archive is byte for byte the workflow's is not assumed. Rebuilding on the laptop would run the project's build on the signing machine, which is not recommended. So the signature of the list means: the owner saw this list, for this tag, at this time. It is weaker than the signature of the tag.

For a laptop without the checker, `sha256sum -c LIST` skips the `#` lines and checks files in the current directory; `ssh-keygen -Y verify` is the check of the signature.

## Per system

Written from the design, not from a run on a device: no step of this page has been tried against a key or a second machine yet. The owner's laptop runs Linux, which the notes below weigh most.

- **Linux.** The OpenSSH of Arch, Fedora and current Debian and Ubuntu is built with FIDO support. The FIDO library it uses must be installed (on Arch it is an optional dependency of `openssh`; the package name varies). The device node must be accessible to your user: systemd 252 or newer marks FIDO devices itself; older systems need a device access rule from the key's maker or a FIDO device package of the distribution. If `ssh-keygen -K` fails, check this first.
- **macOS.** From memory, unchecked: the OpenSSH that the system ships has, in the versions known, no FIDO support, and `ssh-keygen -t ed25519-sk` fails with a provider error. The usual answer is a newer OpenSSH from a third-party package manager, called by its full path (not `/usr/bin/ssh-keygen`). The state of the newest release is unknown; the checks above decide. Whether `shasum -c` skips comment lines is unchecked.
- **Windows.** From memory, unchecked: the native OpenSSH of version 8.9 or newer uses the system's WebAuthn API, not a FIDO library, with the system's own PIN and touch prompts. To be tested before relying on it: whether `ssh-keygen -K` works without an elevated prompt, whether a verify-required signature made this way carries both flags, and whether `-Y sign` writes LF or CRLF (the host normalises the armour). A Linux subsystem does not see USB devices without extra setup. If the scratch signature does not show both flags, the host refuses every release signature from that laptop, and the answer is another machine.
