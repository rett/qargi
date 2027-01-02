# The exact-tree gate

`qargi gate` runs the declared checks of a project on one exact tree and keeps a signed record of the result. The record format, the run rules and the sandbox are `check-record/2`, a specification that any program may implement: `qargi gate` is its reference implementation and `tests/conformance/check-record` is the suite that any other implementation has to pass. [The specification](../reference/check-record/README.md) has an introduction, a page on the file and a page on runs, the ledger and CI. Where this page differs from it, the specification decides. Records of version 1 are not read: [what that means for you](#records-of-version-1).

In this version the gate is a verb of its own. The flow verbs (`feature verify`, `feature finish`, `release`) still run the whole suite and read their own records; they do not read or write check records yet.

- [The rules](#the-rules)
- [The key of a record](#the-key-of-a-record)
- [The checks file](#the-checks-file)
- [The signing key and the trust set](#the-signing-key-and-the-trust-set)
- [Steps and the sandbox](#steps-and-the-sandbox)
- [Sandbox profiles](#sandbox-profiles)
- [The record file](#the-record-file)
- [The ledger](#the-ledger)
- [Records of version 1](#records-of-version-1)
- [Record refs](#record-refs)
- [Gate merge](#gate-merge)
- [Verdicts and exit codes](#verdicts-and-exit-codes)
- [Running another implementation](#running-another-implementation)
- [Stated limits](#stated-limits)

## The rules

- A pass counts only for the exact key it ran on.
- The first failed step stops the run, and no later step starts.
- A fail is final: there are no reruns, and no review, flag or decision turns a fail into a pass. The way forward is a different key, which means a new commit (a new tree) or another base.
- No verb has a force, skip, retry, keep-going or override option, and an unknown option is a usage error (exit 2).

## The key of a record

A record belongs to one key, `(tree, base, checks digest, env)`:

- `tree` is the tree of the subject commit and `base` is the subject's first parent (`root` for a root commit). For a merge commit the base is the target branch's head before the merge, so a pass on one base does not count on another.
- The checks digest is the sha256 of the checks file and the pins (below).
- `env` is the id of the declared run environment, `none` when the project declares none. It must be listed in the trust set. A call gives it with `--env`; qargi's flow uses the id of the project answer `verify.environment`.

The commit id, the branch names, the time, the host and the sandbox profile are not part of the key.

The tree, the base and the trust set are read from the objects as stored. Every git command of the gate runs with `--no-replace-objects` (the caller's `GIT_*` variables are removed first), so a replace ref (`git replace`) never puts another commit, tree or blob in place of the subject's. A graft file changes the parents git reads whatever that setting says, so every verb refuses a repository whose graft file (`.git/info/grafts`) is not empty, with exit 2 and nothing written, as `qargi feature finish` does.

The gate's git calls on your repository and its remote run no hook and never ask at a terminal: a remote that wants a password fails instead of waiting. One call takes at most 120 seconds. Your git configuration stays in force for the remote, its address and its sign-in included. A fetch goes to a private ref below `refs/check-record/fetch/`, which is deleted again before the call returns, and fetches no tag and no submodule.

## The checks file

One step per line, `NAME COMMAND`, with `#` comment lines and `!ignored PATH` lines. The file is printable ASCII and LF only, at most 65536 bytes, with at least one step and unique step names. A step runs as `bash -e -o pipefail -c COMMAND` (`sh -e -c COMMAND` where there is no bash), with its working directory at the root of a private clone. The shell's `-e` does not apply inside `if`, `&&` and the like, so a check that needs certainty is a script that tests each status itself.

```
# checks.txt
!ignored build/
build make build
test "$GATE_PINS/run-tests.sh"
```

- `!ignored PATH` declares a path (a file, or a directory when it ends in `/`) under which a step may leave ignored files. An ignored file anywhere else fails the step (`ignored-outside`), and so does an ignored entry that is neither a regular file nor a symlink (`ignored-special`).
- `--pin FILE` names a file outside the tree that a step runs as `"$GATE_PINS/NAME"`. A pin is copied, made read-only and hashed. Give `--pin` once for each file.
- The checks and the pins are copied into a private directory first, and everything (the hash, the parse, the run) uses the copies, so what ran is what was hashed.

## The signing key and the trust set

A record is signed with an ed25519 key with no passphrase, in a regular file with no group or other permission bits (`ssh-keygen -Y sign`, with no agent). qargi reuses the marshal's key, `$QARGI_CONF/credentials/marshal_ed25519`, which `qargi marshal key init` makes. `--key FILE` or `CHECK_RECORD_KEY` names another. `qargi gate key` prints the resolved path, the principal (the comment of the key, `qargi-` and 16 characters of the instance id) and the line to put in the project's signers file, `PRINCIPAL namespaces="check-record/2" ssh-ed25519 KEY`.

The marshal and the gate sign in different ssh namespaces (`qargi-marshal` and `check-record/2`), so a signature of one is never a signature of the other. One key therefore needs one signers line for each namespace, in two places: the marshal's line goes to `$QARGI_STATE/marshal/PROJECT.signers` (`qargi marshal signers add`), which never goes into the repository, and the gate's line goes to `.check-record/allowed_signers`, which is tracked.

The trust set is three tracked files under `.check-record/`, read from a revision the verifier already trusts and never from the subject's own tree: the base commit for `run` and `check`, the target branch head for `merge`.

| File | Lines |
|---|---|
| `allowed_signers` | `PRINCIPAL namespaces="check-record/2" ssh-ed25519 KEY` |
| `sandbox_profiles` | `ID SHA256`: a profile id and the sha256 of its canonical bytes; one id may have several lines, one for each machine layout |
| `envs` | one env id on each line |

Each of the three is an ordinary file of at most 1 MiB, never a symbolic link, also in a directory that `--trust` or `CHECK_RECORD_TRUST` names. Blank lines and `#` lines are ignored, a repeated line makes a file invalid, so does a KEY that stands on two lines of `allowed_signers`, also under two principals, and a line for `none` must carry the sha256 of the built-in profile. A signers line of version 1 (`namespaces="check-record/1"`) makes the set invalid. A change to the trust set is gated by the trust set already in place. The commit that first adds it cannot be gated, since no trusted revision holds one: it lands outside the gate, and `verify-record.py bootstrap` accepts it only when the owner signed it and its one parent is the commit given as `--target`, the head of the branch before the push. Without that tie, commits that nobody gated could land below the signed one. Until a trusted revision holds a valid trust set, `run`, `check` and `merge` exit 2 and write nothing. A valid set lists at least one signer, one env and one profile other than `none`. A commit that breaks its own trust set, a tree with a `.check-record` entry and files that are missing or not valid, is refused by `run` and `merge` (exit 2) and by CI: no commit on it could be gated, and the owner's signature cannot repair it, since that path is only for a parent with no `.check-record` entry. A set that lists only keys that nobody holds locks the branch in the same way, and no program can see it: look at a change of the trust set before you land it. `--trust DIR` (or `CHECK_RECORD_TRUST`) names a directory with the three files instead; a root commit needs it. With `--remote`, a valid trust set of the base has to list the signer, the env and the profile as well, else `run` and `merge` exit 2 and make nothing: CI reads the set of the base, and records that it cannot verify would block the tree there. A base with no valid set does not stop `run`, but it stops `merge`, whose commit CI would refuse. A base commit that the repository does not have, as in a shallow clone, stops both: fetch it first.

A project whose records go to CI lists `default` and its own profiles in `sandbox_profiles` and should not list `none`, since CI never accepts a record written under it.

## Steps and the sandbox

Every step runs in a private clone of the repository (`git clone --shared`), never in the repository or one of its worktrees, with an environment built from an allowlist: `PATH` of the caller, a private empty `HOME` and `TMPDIR`, the `env.set` and `env.pass` entries of the profile, and `GATE_COMMIT`, `GATE_TREE`, `GATE_BASE`, `GATE_FROM`, `GATE_PINS`, `GATE_ENV` and `GATE_STEP`. The output of a step reaches the log through a pipe that the gate reads, so a step can add to the log and never empty or change it; when the log takes no more (a full disk), the step fails with the reason `error`, or with its own reason when it has one, and the loss is noted in the log, or on standard error when the log does not take the note. When the command of a step ends, every process it left behind is killed, and the gate goes on when they are gone and hold no lock, port or open file any more (see below for the profile `none`). After each step the gate checks that no process of the step was left, that the tracked and untracked files and the index are unchanged, that no ignored file lies outside the declared paths and that the clone's own configuration, hooks and refs are unchanged. The first check that fails ends the run and gives the step's reason (`exit`, `left-processes`, `worktree-changed`, `ignored-outside`, `ignored-special`, `repo-changed`, `no-containment` or `error`).

`PATH`, the caller's or the one a profile sets, must not let the tree under test, or a step, choose the shell or a tool. Else the tree could bring its own `bash`, and a failing check would pass. `run` and `merge` exit 2, name the entry and write nothing when an entry

- is empty (`:/usr/bin`, a trailing `:`) or relative: it is looked up in the working directory of the step, which is the tree under test,
- leads through `/proc`, where `/proc/self/cwd` names that directory too,
- lies in the repository, in any of its worktrees or in the private clone of a run,
- is, contains or lies in an overlay bind of the profile: what one step writes there is there for the next.

Links are followed, and one that lies in such a place counts as well. So start the gate from a shell whose `PATH` holds no `node_modules/.bin` or `.venv/bin` of a worktree. Tools that a step needs are installed outside the repository and its worktrees, or the step builds them in its clone and calls them by their path. Every verb of the gate checks the caller's `PATH` for the first two before the gate itself starts git or ssh-keygen, also when the profile sets a `PATH`, and `check` checks for the worktrees too. To know the worktrees the gate has to run git first, the one that `PATH` finds. An unset `PATH` is allowed. The command `qargi` has by then started bash, `readlink`, `dirname` and `python3` through the same `PATH`: such a `PATH` is unsafe for any command, and the refusal only keeps the gate from going on with it.

The gate does not recognise these, so keep them off the `PATH`:

- a second clone of the repository, or a worktree that is mounted at another place too,
- a worktree that was moved without `git worktree repair`: the list of git has its old path, so it is not hidden from the steps either,
- a worktree with a `git` of its own that leaves the worktree out of the list,
- a second procfs that is mounted elsewhere,
- a directory with a program that is a link into an overlay bind or loads files from one. The gate judges the entry, not what lies in it.
- a directory below an area that a step sees empty (`$HOME`, the home directory of the account, `/tmp`, `/var/tmp`, `/dev/shm`, `/run`), such as `~/.local/bin`: the step can make it and put a program there, which the later commands of the same step then find. It is gone for the next step. Put the command that runs code of the tree and the tool that judges it in two steps, or give the profile a `PATH` without such entries.

Those checks run git outside the sandbox, with the gate's rights, in a working tree the step could write. For a submodule git status would go into the nested repository at its path and run git there with that repository's configuration, so the gate refuses a tree that holds a gitlink (a submodule entry, mode 160000): `run` and `merge` exit 2 and write nothing. For `merge` the merged tree decides, so a merge that removes the last submodule of its target is gated.

Under every profile but `none` a step runs in bubblewrap, in new user, mount, pid and network namespaces, and sees this:

- `/` read-only, a new `/proc` and a minimal `/dev`, without a terminal unless the profile has one of its own (`terminal`, below).
- An empty tmpfs over `$HOME`, `/tmp`, `/var/tmp`, `/dev/shm`, `/run`, `/var/run`, `/run/user` and `$XDG_RUNTIME_DIR` (when set), and over the signing key's directory, the ledger, the profiles directory, qargi's state and configuration, the private directory and the repository's working tree and git directory, wherever each lies. Every other worktree of the repository is hidden as well, the main one and the linked ones. Only the paths a profile lists in `expose` come back, read-only.
- The repository's object directories, read-only, and the private clone: its working tree writable and its `.git` read-only.
- The run's private `HOME` and `TMPDIR`, the pins read-only at `$GATE_PINS`, and the profile's `ro` and `overlay` binds.

Before a step starts, a helper inside the sandbox checks the view. It refuses (`no-containment`) when a mount outside the writable parts is read-write, and names every such mount: `PLACE (TYPE) is mounted read-write and is not a writable part of the view`. Bubblewrap below 0.13, or a kernel below 5.12, leaves a host mount read-write when another mount lies over it, for example the automount of `/proc/sys/fs/binfmt_misc`. The helper passes over such a mount only when it lies under a mount that the view itself made (its new `/proc`, or the new tmpfs of a hidden area), one that covers the root of the mount itself or of a mount above it, and the kernel does not lead to it by path. A mount of the host that lies over it does not count, not even one without propagation: the host can unmount it while the step runs, and the mount below would then be in reach. With such a stack of host mounts outside the hidden areas, bubblewrap below 0.13 cannot run a step. If a process of the view holds a file, a working directory or a root under there, the helper refuses with `PLACE (TYPE) is mounted read-write under another mount and a process of the view holds a file under that mount`. It also refuses when it cannot read what it needs for this check: `the mount table of the view cannot be read`, `the mount of an open file cannot be read` or `the open files of the helper cannot be listed`. The member sandbox makes the same check.

The step has no capability (every set is empty, `no_new_privs` is set), runs as the caller's own uid and gid and no other, and cannot call `setgroups`. A caller of uid 0 is refused (exit 2). Nested user namespaces are disabled, so `unshare -r` and a `mount` in a step fail (`mount` with `EPERM`), and a `chown` to another id fails with `EPERM` or `EINVAL` and changes nothing. The network namespace is private, with the loopback interface up and nothing else: a step has no network, and a unix socket (an abstract one included) of the host is out of reach. A profile that asks for the host network is refused. A check that needs downloaded modules or a toolchain reads them from a `ro` or `overlay` bind of a cache that was filled beforehand. The sandbox is tied to the gate's life: when the gate dies, bubblewrap kills every process of it. A process that is still there 30 seconds after it was killed, for example in an uninterruptible sleep on a dead network mount, is not waited for any longer: the step fails with the reason `error`, and the log says `a process that was left behind is still there 30 seconds after SIGKILL`.

Under the profile `none` there is no sandbox. A step runs in a new session, and the leftovers of its session are killed with SIGKILL. The gate waits for them to be gone, for about two seconds. The step then runs with the gate's rights and can read the signing key, so a record written under `none` is for local use only and CI never accepts one.

`bwrap` (the package `bubblewrap`) is installed by `make bootstrap`. What it can do on a host is found by probe, never by its version number: `qargi doctor` and `make doctor` print `ok` or `expected` lines (see [Checking the host](../install-and-upgrade/README.md#checking-the-host)). Where unprivileged user namespaces are restricted (an AppArmor setting, for example) the gate refuses every profile but `none` with exit 2 ([what to do](../install-and-upgrade/README.md#when-the-sandbox-cannot-be-set-up)). Where bwrap cannot overlay, it refuses only a profile with an overlay bind, and it does not bind the path read-only or read-write in its place.

## Sandbox profiles

A profile is the canonical JSON (sorted keys, no whitespace, ASCII only) of an object with the fields `schema` (`check-record-sandbox/1`), `id`, `network` (`loopback`), `unshare` (names from `cgroup`, `ipc`, `net`, `pid`, `uts`, which must hold `pid` and `net`), `binds`, `env` and, optionally, `expose` and `terminal`. Its sha256 is the sha256 of those bytes, and the record names it as `runner.sandbox = {id, sha256}`.

- `binds` lists `{"mode": "ro" | "overlay", "path": PATH}`, sorted by path. An overlay's upper layer is a new directory of the run, thrown away at its end, and the host directory is unchanged.
- `env.set` lists `{"name", "value"}` entries and `env.pass` names variables to pass on from the caller (at most 16). `HOME`, `TMPDIR`, `GATE_LEDGER`, `SSH_AUTH_SOCK`, `XDG_RUNTIME_DIR` and every name that starts with `GATE_`, `GIT_` or `CHECK_RECORD_` is refused, and `PATH` can be set but not passed. Other variables can load code into a step as well (`BASH_ENV`, `LD_PRELOAD`, `PYTHONPATH`), and a relative value names the tree under test: give them an absolute one, and look for them in a profile before you list it.
- `expose` lists at most 16 absolute paths under `/run`, `/var/run`, `/tmp` or `$XDG_RUNTIME_DIR`, sorted by path, that the step sees read-only through the tmpfs over those roots. A path that is a whole root, a protected path and a path that is or contains `$XDG_RUNTIME_DIR` (one inside it is allowed) are refused. The field is part of the canonical bytes and the sha256, and is left out when empty (a file that holds `"expose":[]` is refused as not canonical).
- `terminal` has the one value `private`: the step can make pseudo-terminals (`/dev/ptmx`), on a `devpts` that is made for the step and goes with it. No terminal of the machine has a name in there, `/dev/tty` opens only a terminal that the step made itself, and the step has no controlling terminal at its start, so it can neither read, write nor push input into the caller's. The helper refuses a `/dev/pts` that is not new and empty. The field is part of the canonical bytes and the sha256. A profile without it keeps its bytes, its sha256 and its meaning: no pseudo-terminal.
- A path in `binds` or `expose` must be absolute and exist, and must not be `$HOME` or an ancestor of it, or be, contain or lie inside a protected path.

`none`, `default` and `terminal` are built in: `default` is `{"binds":[],"env":{"pass":[],"set":[]},"id":"default","network":"loopback","schema":"check-record-sandbox/1","unshare":["ipc","net","pid"]}`, sha256 `aa0e0418cd815b7c944d3867bbac32955381b8f62da30f0f14046e976fc8afac`, and `none` has sha256 `e0f4ffffdc359d08112fb67a09518d70567589025308356e9b83ab89fbc5c9fe`. `terminal` is `default` with its own id and `"terminal":"private"`, sha256 `013d356fac1db3d3f8d953afef435a206e338ca42f618763715f63b99e93b843`; a project whose checks need a pseudo-terminal lists it in `sandbox_profiles` and runs them with `--sandbox terminal`. Every other profile is a file `ID.json` in the profiles directory, `--profiles DIR`, else `CHECK_RECORD_PROFILES`, else `$QARGI_CONF/check-record/profiles`. A file `none.json` is refused. `--sandbox ID` selects the profile and defaults to `default`; the gate never falls back to another profile, `none` least of all. The id and sha256 must be listed together in `sandbox_profiles`. Paths are machine-specific, so a project with a toolchain bind lists one line for each machine layout. `tests/conformance/check-record/profile.py write` writes a profile in canonical form and prints its sha256.

## The record file

A record is one file: an [in-toto Statement v1](https://github.com/in-toto/attestation/blob/main/spec/v1/statement.md) in a [DSSE envelope](https://github.com/secure-systems-lab/dsse/blob/master/envelope.md), with the signature inside. [The statement](../reference/check-record/statement.md) describes every field. The subject is the commit that was tested. The result, the key, the steps and the links to other records are in its `predicate`.

- The hash of a record, which `prev`, `ledgerPrev` and `treePrev` hold, is the sha256 of the statement (the decoded `payload`), not of the file.
- The signature covers the statement in DSSE's pre-authentication encoding: `DSSEv1 28 application/vnd.in-toto+json LENGTH STATEMENT`. It is an SSH signature, so a tool that reads DSSE and in-toto can load the file, but `ssh-keygen` has to verify it.
- There is one form of the file, byte for byte. The gate refuses every other one, such as a second signature, whitespace, the URL-safe alphabet or another armor, because nobody signs these bytes.
- **Read the result.** The signature, the type and the subject of a `fail` are as good as those of a `pass`. A tool that looks at these three only takes a failed run for a good one. And one file never shows that no other record is missing: the decision about a commit takes all records of its tree.

To read a record: `jq '.payload | @base64d | fromjson' RECORD.json`. To check its signature by hand:

```sh
jq -j '.payload | @base64d' RECORD.json > body
jq -j '.signatures[0].sig | @base64d' RECORD.json > sig
{ printf 'DSSEv1 28 application/vnd.in-toto+json %d ' "$(wc -c < body)"; cat body; } > pae
ssh-keygen -Y verify -n check-record/2 -f ALLOWED_SIGNERS -I "$(jq -r .predicate.runner.signer body)" -s sig < pae
```

## The ledger

The records are files in the ledger, `--ledger DIR`, else `GATE_LEDGER`, else `$QARGI_STATE/check-records`:

```
LEDGER/check-record-2/
    append.lock  HEAD
    <tree>/<base or root>/<checks digest>/<env>/
        lock
        0000.pending.json  0000.log
        0001.pass.json
```

- A run writes a signed pending record before it makes the clone, and a signed `pass` or `fail` record at its end. Any error between the pending record and the first step (the log, the clone, its clean check, the view of the sandbox, a defect of the gate itself) writes an `aborted` record, which is no verdict, and the key starts again. An error after the first step has started is a final fail. A gate stopped by SIGTERM, SIGINT or SIGHUP leaves its pending record, which the next run of the key turns into a fail with the reason `interrupted`. When it was stopped after its last record, that record holds and the message names it. With `--remote` the message also says that the records did not reach the remote, or may not have: the same call again pushes them, except after a pass. A key that has its pass pushes nothing, so the next `run --remote` that writes a record of the same tree does it then, for example a passing one with another checks file. A key that has its fail writes nothing either, but a `run --remote` of it pushes the records of the tree when the remote lacks one of this key.
- A record file is never overwritten or removed. Every record also names the previous record of the whole ledger (`ledgerSeq` and `ledgerPrev`, with `HEAD` naming the last), and the previous record of its tree (`treePrev`), so a deleted record shows when a later one names it.
- The gate writes no record while a record file of the ledger, under any key, cannot be read, or a directory of it cannot be listed or is a link to nothing: what such a file says, and where it stands in the chain, is not known. The word is `invalid`, or `error` for a directory. The message names the file and the way on: [When a record is damaged](#when-a-record-is-damaged). A directory has to be made readable again, or put back in the place of the link. A link to nothing with a name that is not in the layout above stops a write too; only what was never a part of the ledger can be moved away. A key that has its verdict keeps answering it.
- A run holds an exclusive lock on the key directory, so two runs of one key never run together (`busy`), and the wait for the ledger-wide append lock is bounded at 60 seconds.
- `check` reads the ledger and verifies every record (canonical form, fields, chains, signature against the trusted signers, the profile and env on their allowlists, the subject and the digest). It writes nothing, not even a lock file.
- `gc-subjects` removes the subject refs `refs/check-record/subject/RUN` of runs that ended. A run keeps its subject reachable under that ref for as long as it runs, so a prune cannot take the objects; a run that died leaves the ref, and `gc-subjects` removes it once the run has an ending record. It does not look at [records of version 1](#records-of-version-1), so it keeps the subject ref that a dead run of version 1 left, with the line `the run has no ending record`. Such a ref does no harm: it keeps the objects of one commit from being pruned. To remove one by hand, no gate of version 1 may be running, and a file of that version has to name the run. RUN is the last part of the ref's name, and OID the commit it points at. The ledger is only read:

  ```sh
  grep -rlF '"RUN"' LEDGER/check-record-1 && git update-ref -d refs/check-record/subject/RUN OID
  ```

### When a record is damaged

A record that cannot be read can be a fail, so the gate writes nothing in that ledger until the record is readable again. Never delete the file, and never write over it. (For a directory or a pipe under the name of a record, see [the end of this section](#a-directory-or-a-pipe-under-the-name-of-a-record).) Go on in this order, and take the next step only when the one before it does not help:

1. **Make the file readable.** The cause can be a wrong owner or permission, a link in the place of the file, or a disk that is not mounted. The message gives the path and the reason.
2. **Bring back a copy.** It has to be the exact file, byte for byte, at the same path. Look in a backup and on another machine that holds a copy of the ledger. If the records of the tree were pushed, the file is in the record ref on the remote, with the signer's name as one more directory. `TREE/BASE/DIGEST/ENV/NAME` is the path of the file below `check-record-2`, and SIGNER is the principal that `qargi gate key` prints, if this machine signed the record:

   ```sh
   git fetch REMOTE refs/check-record/2/TREE
   git show FETCH_HEAD:BASE/DIGEST/ENV/SIGNER/NAME > copy.json
   ```

   Then move the damaged file out of `LEDGER` and keep it, and put `copy.json` in its place.
3. **If there is no copy anywhere, start a new ledger.** Stop every gate that uses the ledger, and put the whole directory `LEDGER/check-record-2` aside, out of `LEDGER`. Never delete it, and never take out the damaged record alone. Leave `LEDGER/check-record-1` where it is. The next run makes a new `check-record-2`.

The third step has a cost, so a person decides on it:

- This machine forgets every fail of the old ledger, and every run that died. Content that failed there can be tested again and pass. A fail that was pushed still stops CI and `gate merge --remote`, but not `gate run`, `gate check` or a `gate merge` without `--remote`. `find OLD -name '*.fail.json'` lists the fails that the old directory OLD still names; the damaged record may have been one too.
- Records of the old ledger that were not pushed never reach the remote, so CI does not see a fail among them.
- The records on the remote stay, and CI goes on reading them. For content that has some there, the gate runs the checks again but cannot push its new records under the same names, and CI keeps judging by the old ones. Change the content there. Another base helps only as long as the new ledger has no record that the remote has under the same name, because every push takes all records of the tree.

Afterwards, or after a copy is back, `python3 tests/conformance/check-record/verify-record.py audit LEDGER` in a checkout of qargi has to say `audit intact`.

The order is the same when `HEAD` is missing or does not fit the records, or when a directory of the ledger is lost. `HEAD` and the logs are never pushed, so only a copy of the ledger has them. Never put an older copy of the whole ledger in the place of a newer one: the fails written since would be lost.

#### A directory or a pipe under the name of a record

The gate writes neither. It may stand where a record was, so look before you go on:

1. Stop every gate that uses the ledger. Move the directory or the pipe out of `LEDGER` and keep it, with everything in it.
2. Before the next run, `python3 tests/conformance/check-record/verify-record.py audit LEDGER` in a checkout of qargi has to say `audit intact`. Then no record is missing, and nothing else is to do: no copy, no new ledger.
3. When it says anything else, a record may be missing, and it can be a fail. Put back what you moved, so that the gate goes on refusing to write, and take the steps above from the second on: the exact file from a copy goes in the place of the directory or the pipe.

## Records of version 1

Releases before this one wrote records in another form: two files, `NNNN.RESULT.json` and its `.sig`, in `LEDGER/check-record-1/` and under `refs/check-record/1/TREE`. This version does not read them, and a fail among them must not disappear by that. So `run`, `check` and `merge` are `refused` (exit 1, nothing run, recorded, pushed or landed) while there is a record of version 1 for the same tree, base and env:

- in `LEDGER/check-record-1/`, under any checks digest, or
- with `--remote`, in the history of `refs/check-record/1/TREE` there: also when a later commit took the file away.

Only the name of the file counts, never what is in it, so a pass or an unfinished run of version 1 counts like a fail. The message names the place. The way on is a commit with other content, or another base; either gives a new key. No option passes over such a record, and the gate never changes or removes one. When the look cannot be completed (a directory that cannot be listed, a ref that is no commit, a history that is cut), the word is `error`, and after the steps of a merge `refused`. Whoever copies or moves a ledger takes `LEDGER/check-record-1/` along; `qargi lead state` does.

A project whose trust set is one of version 1 changes in this order:

1. On every branch that the CI guards, gate and land the removal of the whole `.check-record` entry, with the program and the CI of version 1. Keep a version 1 program until this is done: this version cannot gate on a base with a version 1 set (exit 2).
2. Change the CI to this version. When the verifier and the job are files of the guarded branch itself, put their new versions into the commit of step 1: the CI of version 1 still judges that commit, and the next one is judged by the new CI. As a commit of its own between 1 and 3 the change is refused.
3. On each of these branches, land a commit that adds the three files again, with the line that `qargi gate key` prints now. It cannot be gated; the owner signs it ([the trust set](#the-signing-key-and-the-trust-set)).

After step 3, rebase the open branches that began before it: `qargi gate run` stops on a commit whose first parent has no set or the old one (exit 2), and merging the target into the branch does not change that parent.

Between 1 and 3 no version accepts a record on such a branch, as long as the CI of version 1 is given its `--target`. A project that changed its CI first has to land the removal outside the gate. A CI that stays on version 1 accepts what version 1 says for as long as the target has a set of version 1.

A program of version 1 knows nothing of version 2. It can still run a key that failed here when the commit has no `.check-record` entry and it is given a trust set with `--trust`, and the record that it writes then blocks the key here for good. The two share no lock: a run of version 1 that starts after `merge` has looked for the last time is not seen.

## Record refs

`--remote REMOTE` makes a run fetch `refs/check-record/2/TREE` from the remote before it reads the verdict, so that every record names the latest known record of the tree, and push the records after its last record. It fetches `refs/check-record/1/TREE` too, only to look for [records of version 1](#records-of-version-1).

A run with `--remote` that has no verdict yet is `refused` (exit 1) when the record ref or its own ledger has a record of another commit with the same tree, base and env. Nothing is run, recorded or pushed. CI looks for the commit of every record, so records of both commits would make it refuse both, unless it has both. Go on with the commit that the message names, or make a commit with another tree or on another base. A commit whose message was changed after an aborted run is refused for the same reason: the aborted record names the old commit, and CI looks for that one too.

One case is allowed: the other commit is part of the one you gate. A branch that is up to date with the target and was gated itself gives a merge commit with the same tree and base. With the ledger that has the pass of the branch commit, `gate run --remote` on the merge commit answers `pass` and writes nothing, and CI accepts the merge commit on that record when it is on the remote. When the branch was gated without `--remote` it is not, and this call does not push it: a passing `gate run --remote` with a checks file that has no verdict yet does. With another ledger, checks file or env it runs the checks and records the merge commit. CI then refuses the branch commit alone until the merge commit is on the server. The repository has to have the branch commit: fetch it first when the call says so. `gate merge` still refuses this case (below).

The push takes along every record of the tree, so a link in the place of a directory of the ledger stops it: what lies behind the link, a fail too, would be missing on the remote. A record of the tree that [cannot be read](#when-a-record-is-damaged) stops it for the same reason. A run that has no verdict yet, with `--remote` or without, ends with `error` and names the link, and nothing is run, recorded or pushed: its record could not name one behind the link in `treePrev` either. Put the directory itself in the place of the link. When the link appears while the steps run, the run keeps its word and its records, and with `--remote` the message says that nothing was pushed. After a fail the same call pushes them once the directory is back. The same holds for a link in the place of the tree's own directory. One at `check-record-2` or above it is followed.

The push looks once more. When a record of another commit reached the ref while the checks ran, the run keeps its records in the ledger and says so; the word and the exit code stay. When the other commit is part of the one it gated, it pushes them if CI accepts its commit with them. A fail, a run without an end, or a record that names a missing one is pushed all the same, unless a link that appeared while the checks ran stops the push: the records then stay in the ledger, and standard error says so. So is the end of a run whose pending record is on the ref already, as when another run of the same ledger pushed it: CI counts that run as a fail until its end is there, so it accepts nothing for this tree, base and env, and the push can take nothing away there.

This look protects only the base and env of the commit you gate. Every push takes all records of the tree that the ref lacks, so it can add records under another base or env of the same tree, and CI can then refuse a commit there that it accepted before.

The standing rule, which no verb relaxes: the gate may push signed check records to `refs/check-record/2/TREE` at any time without asking, and only there. It never pushes a branch or a tag, and never forces: each push is a fast-forward of that one ref, retried at most five times on a non-fast-forward rejection, or when another push holds the lock of the ref. Whatever the push does is reported on standard error and never changes the status line or the exit code. A pull request, a branch or a tag still needs the owner's words.

- The ref points at a commit whose tree holds `<base or root>/<digest>/<env>/<principal>/NNNN.RESULT.json`, byte for byte as in the ledger. Logs, locks and `HEAD` are never pushed. The push builds the union of the fetched tree and the ledger's records; when a path would get other bytes it pushes nothing and says so.
- The remote's own branch and tag rules do not cover `refs/check-record/*`, so anyone who can push to the remote can rewrite or delete the ref. A deleted record shows when a later record names it in `treePrev`; nothing prevents it, and a record that no record left in the ref names is missed by nobody (see [Stated limits](#stated-limits)).
- CI refuses the tree when any file of the ref does not belong at its place: a record whose own tree, base, checks digest, env, signer, seq or result differs from its path, a file that cannot be read as a record, a symbolic link or a submodule entry, or any other name. No valid signature is needed for that, so a record cannot be hidden by moving or damaging it.
- The CI check, `verify-record.py ci`, needs `--target`, the head of the target branch before the push or, for a pull request, the present head of its target branch, `--require-objects`, and the two refs, `--record-ref` and `--old-record-ref`. Without the first the trust set would come from a commit that the pusher chose, without the second a record's subject commit would go unchecked, and without the refs one that nobody fetched, or an old copy of it, would hide a fail. So a missing one is a usage error (exit 2), and so is a ref of the repository that is not at the given id. `--target` and `--commit` take full object ids, never the name of a branch or a tag (exit 2). Take the target from the server's own record of the branch before the push (the old id a hook is given, or the head that the target branch has now: not the merge base, and not the head it had when the pull request was opened). Never compute it from the pushed commit: its first parent as the target makes the check useless, since a push of two commits can add a signer in the first and use it in the second, and the verifier cannot tell where the value came from. Both record refs must be fetched with their whole history: a shallow one is a usage error too, since a late root could not be told from the first, or a record of version 1 could be out of sight. The branch itself may be shallow, but CI needs the commit of every record under the base and env: for the merge commit of a branch that was gated itself, that is a commit of the branch, so `--depth 1` is not enough and `--depth 2` is when the branch has one commit. A commit with more than one parent in that history makes CI refuse the tree, since a merge can put another history in the place of the first; the gate only ever adds commits with one parent. `gate run --remote` warns on standard error of such a commit, and of an entry in the ref's history that git does not write, which CI refuses as well.
- The values of the two refs are the ids that `refs/check-record/2/TREE` and `refs/check-record/1/TREE` have on the server, or the word `none`. Ask for both in one call of `git ls-remote`, stop when it fails, and compare the whole name: the command also prints a branch whose name only ends in the one asked for. This does all three. COMMIT and TARGET are full commit ids, never names. URL is the address of the remote, the directory is a clone that has COMMIT, TARGET and the commits of the records, and PATH and FILE come from the target:

  <!-- ci-job -->
  ```sh
  set -eu
  tree=$(git rev-parse --verify "COMMIT^{tree}")
  new=refs/check-record/2/$tree old=refs/check-record/1/$tree
  listed=$(git ls-remote URL "$new" "$old")
  id() { printf '%s\n' "$listed" | awk -v ref="$1" '$2 == ref { oid = $1 "" } END { print oid == "" ? "none" : oid }'; }
  new_id=$(id "$new") old_id=$(id "$old")
  [ "$new_id" = none ] || git fetch -q URL "+$new:$new"
  [ "$old_id" = none ] || git fetch -q URL "+$old:$old"
  python3 -I PATH/verify-record.py ci --repo . --commit COMMIT --target TARGET --checks FILE --env none \
    --require-objects --record-ref "$new_id" --old-record-ref "$old_id"
  ```

- CI refuses the commit when a tree in the history of either ref holds an entry with a file mode that git does not write (any but 100644, 100755, 120000, 160000 and 40000) or one name twice, because git shows such an entry as another one, or only one of the two.
- CI refuses a commit too when the history of `refs/check-record/1/TREE` has a record of version 1 for its tree, base and env.
- A decision of the CI check holds for exactly that commit on that target, with these two ids. A record that arrives later is not in it. The branch has to move from the target to that commit, with a compare-and-swap against the target. A merge, squash or rebase commit that a hosting service makes afterwards is another commit with no decision, and when the target has moved the decision is void.
- Everything that decides comes from the target or from a setting that a push cannot change, never from the pushed commit: the checks file and its pins, the env (`--env`: name the project's own, `none` when it has none, and never try the listed ones until one is accepted), the verifier program, the job definition that calls it, the owner signers file and the repository that the record ref is fetched from.
- Give `verify-record.py ci` the checks file with `--checks FILE` and its pins with `--pin FILE`, from the target and not from the pushed commit. The records of the key must then name the steps, the commands and the ignored paths of that file. With `--digest` alone the verifier knows only the hash of the file, and a signer that is trusted and does not follow the rules can sign a record that says other steps ran.
- A machine that runs without fetching first starts a second root for the tree. CI treats that root as late and refuses every pass that descends from it for good, which is intended: always give `--remote` where the project has one.
- The ref snapshots of `qargi local verify` and `qargi local clean` leave out the refs under `refs/check-record/`, as they leave out `refs/qargi/`, and the marshal reads only its own refs under `refs/qargi/r2/`, so what a gate writes into a repository never changes what they see. A ref under `refs/check-record-x/` is still compared.

## Gate merge

`qargi gate merge --repo DIR --into BRANCH --from BRANCH --checks FILE [--message-file FILE] -- MERGER...` makes the merge commit, tests it, and lands exactly that commit:

1. It reads both branches, the message and your git identity, and checks the configuration as `run` does.
2. It merges the source into the target in a temporary worktree with hooks off, and makes the merge commit M from the tree of that merge. A conflict, or a source already merged, is `refused` and records nothing. A ref `refs/check-record/preview/ID`, with an id of this call, keeps M until the verb exits.
3. It refuses the merge when there is a [record of version 1](#records-of-version-1) for its tree, base and env (`refused`), and when they have a fail under any checks digest (`fail`), else an invalid (`invalid`) or a running (`busy`) key. It also refuses it when any record of them, an aborted one included, names another commit than M (`refused`). Nothing is run or recorded.
4. It runs M as `run` does, with its own key, and applies the refusal of another commit once more under the lock of the key. With `--remote` it applies it to the record ref too, as just fetched: when somebody else gated the same merge, the call stops before a check runs or a record is written, so CI still accepts the commit that was there first.
5. With `--remote`, it asks what CI will say (below). Then it reads both branches again, verifies the verdict again and applies every refusal of step 3 again. A branch that moved, or a verdict other than `pass`, is `refused`.
6. It runs the merger command after `--`, outside the sandbox, with the caller's environment minus every `GIT_*` and `CHECK_RECORD_*` variable. Every `{expect-commit}` argument is replaced by M and every `{expect-base}` by the head of the target that M was made on.
7. It confirms that the target is M. `merged` is exit 0, also when the merger moved the branch and then failed, which a line on standard error says. A merger that failed and moved nothing is `refused`. Anything else is `mismatch`, exit 1, and the message says what the branch holds: a commit with another tree, with other parents, or a second commit with the same tree and parents, which no record names.

**The merge commit.** M is fixed by the two heads, the message and your identity, so the same call makes the same commit again, at any time and on any machine where the merge gives the same tree. Its parents are the target and the source. Author and committer are you, as `git var GIT_COMMITTER_IDENT` gives it from the git configuration; without `user.name` and `user.email` the call is exit 2. Both dates are the later committer date of the two heads, in UTC; a head with no date, or a negative one, counts as 0. The message is the bytes of `--message-file` (1 MiB at most, no NUL byte, a newline at the end), else `Merge branch 'FROM' into INTO`. It is not signed, no commit hook runs for it, and nothing is added to the message. The merge is `refused` when the source is dated more than a day ahead of the clock, or when the target has a date that git cannot write.

**The merger** builds nothing. It moves the target from `{expect-base}` to `{expect-commit}` with a compare-and-swap and exits non-zero when it moved nothing. Both arguments are required. For a branch that is checked out nowhere this is enough:

```sh
qargi gate merge --repo . --into develop --from feature/x --checks c.txt -- git update-ref refs/heads/develop {expect-commit} {expect-base}
```

When the target is checked out, the working tree is the merger's to look after: refuse when it has changes, before the branch moves, and bring it to the new commit after the move. The merger of `qargi try`, `lib/first-task/merge.sh`, does that. `qargi feature merge` and `qargi feature finish` make a merge of their own, so they are no mergers for this verb: a gitflow finish and the exact-tree gate are not joined yet. Their option `--expect-tree` holds that merge to a tree.

**When the merge did not land**, because the merger refused or a push failed, call it again: it makes the same commit and lands it on the pass that is there. With another message or identity, or when somebody else gated the same merge, the records name another commit and the merge is `refused`, since CI looks for the commit of every record. The message names that commit. You can land it by hand when it passes the check of the next section. Otherwise a commit that changes the content, or any commit on the target, gives a new key.

**When the source is up to date and was gated itself**, its commit has the tree and the base that the merge commit would have, and the merge is `refused`: this verb lands only a commit that it tested itself.

Before you move the target by hand, check the commit with the checks file that you would merge with. A pass of other checks does not count, and a record can name your checks file and say that other steps ran; both checks below find that. COMMIT and TARGET are full commit ids, and TARGET is the present head of the target. Without a remote, this has to say `pass`, and print no line that a record names another commit, `not COMMIT` (one that is part of COMMIT is fine):

```sh
qargi gate check --repo . --commit COMMIT --checks FILE
```

`gate check` looks at one checks digest, the one of FILE, so it can say `pass` where `gate merge` answers `fail` because the same tree and base failed under another checks file; do not land the commit then. Add the `--pin`, `--env`, `--ledger` and `--trust` of the merge. With a remote, ask the CI verifier instead, in a new repository that holds only the commit and the records: in your own one it can find commits that CI does not have. It has to say `ci accepted`. Add the `--pin` and `--env` of the merge:

```sh
git init -q --bare ../ci.git
git push -q ../ci.git COMMIT:refs/heads/ci
cd ../ci.git
```

There, run the lines of [Record refs](#record-refs) that ask for the two refs, fetch them and call the verifier.

Then `git update-ref refs/heads/INTO COMMIT TARGET` lands it. The commits to look at, and what to do when the check says no:

- The source commit. When its pass is one of other checks, gate it with yours first.
- A merge commit that you make with `git merge --no-ff` on a branch of its own at the target and gate with `gate run`. With `--remote` this does not help when the ledger or the record ref has a record of the merge commit that `gate merge` made: CI looks for that one too.
- The merge commit that `gate merge` made, when the record ref names it, for example after a merge whose merger refused. CI refuses the source commit then.
- When the pass was made without `--remote`, it is not on the remote. A passing `gate run --remote` on the same commit (`--commit`) with another checks file, one that has no verdict yet, pushes it. When the ledger has records of the merge commit that `gate merge` made, do this on that commit, and land that one.
- When the record ref names a commit that is none of these, make a commit that changes the content, or any commit on the target: it gives a new key. This works in every case.

Give `gate run` the options that you give the merge: `--pin`, `--env`, `--ledger`, `--key`, `--trust`, `--sandbox` and, except where another checks file is named, `--checks`.

**With `--remote`** the gate pushes the records of the tree that the remote lacks, also when this call wrote none, fetches both record refs again and decides as `verify-record.py ci` does, with the target as the target and this call's checks and env. The trust set is the one of the target, whatever `--trust` says. Every record of the ref under this tree, base and env has to name M: a commit that only your repository holds does not count. When CI would refuse, or the push or the fetch fails, the merge is `refused` before the merger starts, and the message says why. CI accepts no pass under the profile `none`, so `gate merge --remote` does not either: leave out `--remote`, or use a sandboxed profile.

When CI accepts M already, for example because somebody else gated the same merge commit, records of this ledger could make it refuse M, such as an older pass that was made without `--remote`. The gate then pushes nothing, lands M, and names the records that it held back, one on a line. A fail, a run without an end, or a record that names a missing one is pushed all the same, and the merge does not land: CI has to see that evidence. When somebody else's merge commit of the same branches reached the ref while the checks ran, the gate holds its records back as well, and the merge is `refused`: CI still accepts the commit that was there first. A later `gate run --remote` that writes a record of this tree still pushes what was held back, and CI then refuses M.

A signal that stops the gate before it has pushed its records leaves them in the ledger; the message says so and names the call that pushes them. A signal that stops the gate while the merger runs (exit 128 plus the signal) can leave the target moved. The gate then says where the target is and confirms nothing: look at the target before you go on.

A gate that is killed (`kill -9`, a power cut) leaves its preview ref, and no verb removes it. It is harmless: it keeps the objects of one merge commit from being pruned, and no other call reads it. When no `gate merge` runs in the repository, `git for-each-ref refs/check-record/preview/` lists what is left and `git update-ref -d REF` removes one.

## Verdicts and exit codes

| Verb | Who | Does |
|---|---|---|
| `qargi gate run` | the lead | runs the checks on one commit and records the result, unless the key already has a verdict |
| `qargi gate check` | anyone, a member included | prints the verdict of a key; writes nothing |
| `qargi gate merge` | the lead | gates a merge and lands it |
| `qargi gate gc-subjects` | the lead | removes the subject refs of ended runs |
| `qargi gate key` | the lead | prints the signing key's path, principal and signers line |

`run`, `merge`, `gc-subjects` and `key` sign with, or touch the records of, the lead's key, so a member's guard refuses them (`member-lead-verb`).

A [record of version 1](#records-of-version-1) for the same tree, base and env comes before every verdict: the word is `refused`. Else the verdict of a key is the first row that holds: `fail` (a valid fail record, whatever else the directory holds), `invalid` (a record that is not valid, or a name that is not one), `busy` (an unfinished pending record whose lock is held), `fail` (an unfinished pending record whose lock is free: a dead run), `pass` (the last record is a valid pass), `none` (no record, or the last is `aborted`). `invalid` is no verdict: a person inspects the ledger.

A pass names the commit that was tested. When another commit has the same tree and base, for example after its message was changed, `run` and `check` give it the same `pass`, and a line on standard error names the tested commit. CI looks for that one, so land it, or make a new commit with another tree or on another base.

On exit 0 or 1 the last line of standard output is `check-record/2 WORD tree=TREE base=BASE|root digest=DIGEST env=ENV`, with a word of `pass`, `fail`, `busy`, `none`, `invalid`, `refused`, `error`, `merged` or `mismatch`.

| Exit | Meaning |
|---|---|
| 0 | `pass` (`run`, `check`) or `merged` (`merge`) |
| 1 | any other word |
| 2 | no key could be formed, or the call or its configuration is wrong: nothing is written and no status line is printed |
| 128 plus the signal | the gate was stopped by SIGTERM, SIGINT or SIGHUP; no status line, unless the signal came while or after it was printed, and then it holds |

## Running another implementation

The conformance suite is `tests/conformance/check-record`: fixtures for the rules that a command line can show, in groups C to Z, run against any program that provides the verbs and the command line of [the specification](../reference/check-record/ledger-and-ci.md#13-command-line-and-exit-codes). It needs bash, git, `ssh-keygen`, python3, `timeout` and `setsid`, and the user, mount, pid and network namespaces for the sandboxed groups. Run it as a normal user: a caller of uid 0 is refused by every sandboxed run, so as root only fixture T24 means anything.

```sh
GATE_IMPL='sh /abs/path/gate.sh' bash tests/conformance/check-record/run.sh -j 4
```

- `GATE_IMPL` is the command prefix, and its path must be absolute: the suite runs each fixture in a directory of its own, so a relative path finds nothing. Each fixture calls `$GATE_IMPL VERB ...` with the options of the specification and nothing else, and the suite removes `GATE_OTHER_IMPL` from the environment of every call.
- `--group C,D` and `--only C05` select fixtures, `--list` prints their ids and needs no implementation, and `--selftest` checks the harness itself (the repositories, the digest, the profile hashes, the hooks).
- `GATE_NO_OVERLAY_ENV=NAME=VALUE` names the implementation's switch that makes its overlay probe fail (qargi's is `QARGI_GATE_TEST_NO_OVERLAY=1`), and `CR_PASS_ENV=GATE_NO_OVERLAY_ENV` passes it on to the fixtures. Fixture Z29 needs it; without it Z29 is skipped and the skip counts.
- Fixtures Z06 and Z30 need a directory that a step could see, so that only the rule they test hides what lies there. The sandbox hides `/tmp`, `/var/tmp`, `/dev/shm`, `/run`, the runtime directory, `$HOME` and the home directory of the account anyway. When the scratch directory lies in one of these, they take the suite's own directory, and when that does too, a scratch directory that `bwrap` mounts at an empty directory such as `/mnt`, for the implementation alone. Where none of the three can be had, both are skipped, and the skips count.
- Every record an implementation writes is also read by the independent verifier `tests/conformance/check-record/verify-record.py`, and the ledger is audited.
- The last line is `result: conformant`, `result: conformant without sandbox` or `result: not conformant (N)`, and only the last exits 1. `conformant` is necessary and not enough: the `README.md` of the suite names the rules that it cannot test. A fixture that needs a missing capability (namespaces, overlay) is skipped, not failed, with the probe's reason, and any skip in a sandboxed fixture gives `conformant without sandbox`, which does not qualify an implementation to write records that CI accepts. C02 (needs a user that is not root) and T24 (needs root) exclude each other, so a skip of one of them never counts.

Inside qargi's own suite, `bash tests/test_check_record_conformance.sh qargi GROUP` runs one group against `bin/qargi gate` (one step of `tests/suite.txt` for each group) and fails when bwrap passes its probe on the machine but a sandbox fixture was skipped. Another implementation is run through the same wrapper, which prints a skip and passes when the variable is not set:

```sh
GATE_OTHER_IMPL='sh /abs/path/gate.sh' bash tests/run.sh --only 'check_record_conformance.sh other'
```

## Stated limits

- A fail can be removed unnoticed when no record left in the ref names it, directly or through others. The record refs can be rewritten by anyone who can push, and CI sees only the records that are there and those they name. A later record is no protection by itself: two runs that did not know each other's records make a fork of the tree chain, which CI accepts. So a fail, or a fail with every record that names it, can go as long as a pass is left that does not descend from it.
- Anyone who can push to the remote can block a tree. One file in its record ref that does not belong there makes CI refuse every commit with that tree, and the `reject:` line names the file. The gate never removes a file from the ref, so a person has to, by hand: a commit on top of the ref whose tree lacks the file, pushed to the same ref. That is not enough in three cases. When a run has fetched a planted record meanwhile and named it in `treePrev`, the tree stays refused. And the ref can lose its first root, the record that every pass has to descend from: when the planted file is a record that came with the first commit of the ref that adds one, or when a commit of the ref's history holds a directory with the all-zero id. No pass counts then. A commit with more than one parent in that history blocks the tree in the same way. CI says that the ref has no first root, or, when the planted record is itself the first root, only that each pass descends from a late root. The ref has to be deleted on the remote and pushed again, first by the seat whose ledger holds the first record of the tree, the one that the records of the others descend from; in another order the passes stay refused. A commit with another tree is a way out in every case. CI chooses to refuse here, since the other choice would let a fail be hidden.
- Anyone who can push can also block a tree, under one base and env, with one file in the history of `refs/check-record/1/TREE`. A commit on top does not help there: the ref has to go, or the commit gets another tree. A ref named `refs/check-record/2` makes the server refuse every push of records until somebody deletes it there.
- A fail is final in the ledger that holds it. A run with another ledger or another principal starts afresh, also when it fetched the record refs: it takes no verdict from there. Only CI, and `gate merge --remote`, which asks what CI will say, see both.
- A record states what the holder of a listed key signed. Whoever has the key can sign a pass for checks that never ran. The env id is a name the caller chose, and the version of the tools on the host is in no record: neither is measured.
- The log holds what the gate read from a step. A step can hold back output, or read its own pipe and take back output that the gate has not read yet. Under the profile `none` it can also write to the ledger's files, the log included.
- Everything of the host outside the hidden areas is readable to a step, for example `/etc` and `/opt`: a secret that the user can read there, a step can read and print into the log.
- The clean check lists files. An empty directory that a step leaves in the working tree is not seen, and a later step finds it.
- A step runs as the same user as the gate. Under a sandbox profile the key, the ledger, qargi's state, the repository (but its objects), `$HOME` and the caller's environment are out of its reach, and it holds no capability. What remains is an escape through a fault of the kernel or of bubblewrap, and whatever a profile binds or exposes.
- A step keeps the caller's supplementary groups, which an unprivileged user namespace cannot drop. A path that is left visible in the view and that a group grants access to, a file or a socket, stays reachable. A read-only bind does not stop `connect()` to an exposed socket, so `expose` is the only way to reach a socket under `/run`, `/var/run`, `/tmp` or `$XDG_RUNTIME_DIR`, and a profile that exposes one gives it to every step.
- There is no step timeout: a hanging step hangs the run, and killing the gate leaves an interrupted fail.
- A pass under one allowlisted profile counts for every profile, and a record under `none` takes the key. Checks should depend only on the tree, the base, the pins and the environment.
- The cpu part of `verify.environment` runs in a systemd scope, which cannot run inside the sandbox.
- A machine fault that stops the sandbox from being set up after the availability check passed is a final fail with the reason `no-containment`. A commit that changes the content, or any commit on the target, gives a new key; a merge commit that contains the failed one does not.
- The private clone runs no filter driver and reads no attributes file of the machine or the user (`/etc/gitattributes`, `core.attributesFile`), so a tree whose files need a smudge filter is checked as stored.
- A tree with a submodule cannot be gated.
- `merged` is not CI's decision. CI can still refuse the commit when a record reaches the record ref after `gate merge --remote` looked, when the server's branch has moved, or when CI is given other checks or another env. Without `--remote`, `gate merge` knows its own ledger only: the records may be missing on the remote, another principal may have gated the same merge or left a run without an end, and one key may hold the records of two principals, which CI cannot follow.
- Two people can gate the same tree on the same base at the same moment with two commits, by a merge or a run. The one that ends later holds its records back, and CI still accepts the first commit. What is left: a fail or an unfinished run of the later one is pushed, and CI then refuses the first commit too. So does a later `gate run --remote` from that ledger on the same tree with another base, or an implementation that does not look before it pushes.
- A push takes every record of the tree in the ledger, also the pending record of a run that is still going on, on another base or in another env. When that run then ends without `--remote`, CI counts it as a fail until the ledger is pushed again. Such a record also makes `gate merge --remote` push what it would hold back, and the merge is then `refused` for good: it takes a commit that changes the content, or any commit on the target. A merge commit that contains the refused one does not help here.
- Records that a signer whom the base does not list made without `--remote`, with `--trust`, are pushed by a later `gate run --remote` of a listed signer from the same ledger, and CI then refuses the tree under that base and env. `gate merge --remote` pushes them too, unless CI accepts the merge commit already.
- `gate merge` runs no commit hook, does not sign, and gives the merge commit the date of its newest parent. A project that relied on a hook or on `merge.verifySignatures` for its merges puts that check into the checks file or into the merger.
- A merger that moves the branch without comparing it with `{expect-base}` can take commits off it that landed after the last look at the branches. The gate cannot see that.
- A pass that did not land stays a pass. Anyone who can push to the target can make the merge commit again from the same values and land it, and CI accepts it while the target is at the same base.
