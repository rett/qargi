# check-record/2: runs, ledger and CI

A gate runs a declared list of checks on one exact git tree and writes a signed record of the result. The file, its fields and its signature are described in [the statement](statement.md), called the **statement document** here. This document says how a run is made, how records are kept and shared, and when a CI accepts a commit. `qargi gate` is the reference implementation, and [`verify-record.py`](../../../tests/conformance/check-record/verify-record.py) is the reference verifier. Any program that follows both documents may write and read these records.

MUST, MUST NOT, SHOULD, SHOULD NOT and MAY are normative. What is marked *informative* is not.

## 1. Rules

These hold everywhere, and nothing below relaxes them:

- **R1.** A pass counts only for the exact key it ran on (section 3).
- **R2.** The first failed step stops the run. No later step starts.
- **R3.** A fail is final. There are no reruns. No review, flag or human decision turns a fail into a pass.
- **R4.** There is no override. An implementation MUST NOT offer a force, skip, retry, keep-going or override option for any verb.

## 2. Terms

The terms oid, hex64, statement, record, principal and **hash of a record** (the sha256 of its statement, not of its file) are those of the statement document.

- **subject commit**: the commit being gated, `subject[0].digest.gitCommit` in a record.
- **tree**: `SUBJECT^{tree}`. **base**: the subject's first parent, or none for a root commit. Where a path or a line needs a word for none, it is `root`.
- **merge commit**, M: the commit that `merge` makes, tests and lands (section 12).
- **real repository**: the repository named by `--repo`. **private clone**: the clone of it in which the steps run (section 6.2).
- **checks file**: the file that declares the steps (section 4). **pin**: a file outside the tree that a step runs, named on the command line (section 5).
- **env id**: the name of the declared run environment. `none` means that no environment is declared.
- **sandbox profile**: the description of the sandbox a step runs in (section 6.4).
- **trust set**: the three files under `.check-record/` that a verifier reads from a trusted revision (section 10.3).
- **ledger**: the directory that holds the records (section 9). **record ref**: `refs/check-record/2/<tree>`. **mirror**: the tree of the commit that a record ref points at (section 9.3).
- **run id**: 32 lowercase hex characters drawn at random by `run` for one run.
- **private root**: the directory under which each run makes its private directory (section 5).
- **CI**: a verifier that decides, from a record ref and a repository, whether a commit may land (section 11.4).
- **implementation**: a program with the verbs `run`, `check`, `merge` and `gc-subjects` (section 13).

### 2.1 Objects as stored

- Every commit, tree and blob MUST be read as it is stored, with replacement objects off (`git --no-replace-objects`), in every verb and every mode of a verifier.
- A graft file (`info/grafts` in the common git directory) changes the parents that git reads all the same. A repository whose graft file exists and is not an empty regular file MUST be refused with exit 2.

## 3. The key

A record belongs to exactly one key: (tree, base, checks digest, env).

- The tree is read from the subject commit, and the private clone is checked to hold it before the first step (section 6.5).
- For a merge commit, the base is the target branch's head before the merge. A pass on one base does not count on another.
- The checks digest is defined in the statement document, section 3.2.
- The caller gives the env id with `--env`, and the trust set MUST list it. It is `none` when no environment is declared. It is a name, not a measurement (section 14).

The commit id, branch names, times, the host and the sandbox profile are never part of the key.

## 4. The checks file

### 4.1 Refusals

An implementation MUST refuse the checks file with exit 2, and MUST create nothing in the ledger, when it is any of these:

- missing;
- unreadable;
- not a regular file after symlinks are resolved (a directory, a FIFO, a device);
- empty;
- larger than 65536 bytes;
- holding a byte outside LF (0x0A) and 0x20-0x7E (this refuses TAB, CR, NUL and every non-ASCII byte);
- holding no step line;
- holding a line that matches no rule of section 4.2.

It MUST read and validate the private copy (section 5), never the original path a second time.

### 4.2 Grammar

The file is split on LF. A final line without LF is a line. Each line is exactly one of these:

```
line        = blank / comment / ignored / step
blank       = ""                                   ; empty line only
comment     = "#" *(%x20-7E)                       ; "#" in the first byte
ignored     = "!ignored " path
step        = name " " command
name        = 1*64( ALPHA / DIGIT / "." / "_" / "-" )
command     = %x21-7E *(%x20-7E)                   ; non-empty, first byte not a space
path        = 1*( %x21-7E )                        ; no space
```

Further rules:

- A line that starts with a space is refused. A line of spaces is not blank, so it is refused.
- A line starting with `!` that is not `!ignored ` followed by a valid path is refused. This reserves `!` for future directives.
- `path` MUST NOT start with `/`, MUST NOT contain the substring `..`, `//`, or any of `*?[\`, and MUST NOT be `.` or start with `./`.
  - A path ending in `/` declares a directory.
  - A path not ending in `/` declares a file and everything under a directory of that name.
- Step names MUST be unique in the file. A duplicate is refused.
- There MUST be at least one step.
- Steps run in file order. `!ignored` lines may appear anywhere, and apply to every step.

### 4.3 Shell

Each `command` runs as `bash -e -o pipefail -c COMMAND` when `bash` is on the step's `PATH` (section 6.3), and as `sh -e -c COMMAND` otherwise. The string used is recorded in `runner.shell`.

*Informative:* qargi looks for `bash` among the files of the host, before the sandbox is set up. When the only `bash` lies in a directory that the sandbox hides, the step does not find it and fails. That fail is final like any other.

*Informative:* `-e` is ignored inside `if`, `while`, `&&` and `||` contexts and inside command substitutions. A check that needs certainty should be a script (pinned or in the tree) that tests each status itself.

## 5. The private directory and its copies

**Hash once, run what was hashed.** Before it computes anything, the implementation MUST:

1. create a new private directory of mode 0700 inside the private root. The private root is `--private-root DIR`, or else `CHECK_RECORD_TMP`, or else `$TMPDIR`, or else `/tmp`. It MUST be an existing directory, and MUST NOT be or lie inside the ledger, a working tree of the real repository (any entry of `git worktree list`) or its common git directory, compared with symlinks resolved; otherwise the verb exits 2. The private directory holds the checks and pin copies, the private clone, the run's private `HOME` and `TMPDIR`, and every overlay upper directory. Inside a sandbox (section 6.4) it is hidden, and only the parts named there are bound back.
2. copy the checks file into it;
3. copy each `--pin FILE` into `PRIVATE/pins/NAME`, where NAME is the file's basename. NAME MUST match `[A-Za-z0-9._-]{1,128}`, and two pins with the same NAME are refused (exit 2). A pin that is missing, unreadable or not a regular file is refused (exit 2).
4. make the pins read-only.

All hashing, parsing and execution MUST use these copies only. A step runs a pin as `"$GATE_PINS/NAME"`. The checks digest is taken over these copies (statement document, section 3.2). It covers the `!ignored` lines, which are part of the checks file, and not the sandbox profile.

## 6. Run semantics

### 6.1 Order of a run

`run` MUST do the following, in this order:

1. Parse the arguments and resolve the subject to a commit. Exit 2, with nothing created in the ledger, when the revision is unknown, when the tree of the subject holds a submodule entry (section 6.5), or when it has a `.check-record` entry and no valid trust set (section 10.3).
2. Make the private copies, validate the checks file and compute the digest (sections 4 and 5).
3. Check the configuration. Any problem is exit 2, with nothing created in the ledger:
   - the signing key (section 10.1);
   - the trust set at the trusted revision: there and valid, and the key's public half listed for its principal (section 10.3);
   - the env id: listed;
   - the sandbox profile: found, valid (section 6.4), and its id and sha256 listed together;
   - for a profile other than `none`: the sandbox can be set up on this machine (section 6.4, Availability), and the caller's uid is not 0;
   - the host path of every bind exists and is a directory, and every `expose` path exists;
   - the step's `PATH` has no entry that section 6.3 refuses. The caller's `PATH` is judged earlier, as that section says;
   - the value of `--remote`, when given: a remote name, a URL or a path, not empty, at most 4096 characters, with no control character and not starting with `-`;
   - with a remote and a trust set of the caller's: the trust set of the base (section 10.3).
4. Compute the key, create the key directory and take the per-key lock (section 6.7).
5. With `--remote REMOTE`, fetch `refs/check-record/2/<tree>` from it into a private ref of the real repository, and `refs/check-record/1/<tree>` for section 9.5. A ref that does not exist is no failure. Any other failed fetch ends in `error`, exit 1, with nothing written.
6. Look for old records (section 9.5). When there is one: `refused`, exit 1.
7. Read the verdict of the key (section 11.2):
   - `pass`: print it and exit 0 without running.
   - `fail` or `invalid`: exit 1 without running.
   - an unfinished pending record, which is dead, since this process holds the lock: write the `interrupted` fail when this run signs as the same principal (section 6.8), then exit 1.
   - `none`: with a remote, look for a record of another commit (section 9.6), and stop with `refused`, exit 1, when that section says so. Otherwise continue.

   Before a run writes its first record, the interrupted fail included, and with or without a remote, it looks at the ledger's directories of the tree (section 9.4). When they cannot be looked at: `error`, exit 1, with nothing written or pushed.
8. Create the run's subject ref in the real repository (section 6.2). A failure is an infrastructure error with nothing written (section 6.9).
9. Write and sign the pending record (sections 6.8, 9.2 and 9.4).
10. Open the run's log, create the private clone (section 6.2), check that it is clean (section 6.5), and take the first snapshot (section 6.6).
11. Run the steps in order, each in its sandbox (sections 6.3 and 6.4). After each step, run the containment check, the clean check and the snapshot check. The first failure stops the run.
12. Read the key directory again. If a record other than this run's pending record has appeared, write no pass: print the key's verdict, which cannot be `pass` because this run's pending record is unfinished, and exit 1. A run that failed still writes its fail record when the next `seq` is free.
13. Write and sign the final record, `pass` or `fail`, chained to the pending record.
14. Delete the run's subject ref. Remove the private directory with everything in it, and release the lock.
15. With a remote, and when this run wrote a record, or the key already had a final fail and the record ref as fetched lacks a record of this key, push the records of the tree (sections 9.3 and 9.7). The outcome of the push does not change the word or the exit code.

### 6.2 The private clone

- The steps MUST run in a private clone of the real repository, never in the real repository or in a worktree of it.
- The clone MUST be made with `git clone --shared --no-checkout REPO CLONE`, in a new directory inside the private directory that no earlier run used. Its `objects/info/alternates` then names the real repository's object directory.
- The implementation MUST then, in the clone, create `refs/check-record/subject` pointing at the subject commit, and check out that commit detached. The subject MUST stay reachable from `refs/check-record/subject` for the whole run. The ref is covered by the snapshot (section 6.6), so a step that moves or deletes it fails.
- **The run's subject ref.** Before it writes the pending record, `run` MUST create `refs/check-record/subject/<run id>` in the real repository, pointing at the subject commit, where `<run id>` is 32 lowercase hex characters drawn at random for this run. It MUST keep the ref until the run's last record is written, and MUST then delete it, with a compare-and-swap against the subject oid. The subject is then reachable in the real repository for the whole run, and a prune there cannot remove its objects. An implementation MUST NOT create the ref with a run id that exists, and MUST NOT delete another run's ref. A ref left by a run that died keeps its objects alive and is harmless; the verb `gc-subjects` removes it once the run has an ending record (section 13.1). The gate phase of `merge` holds this ref like `run`, in addition to the preview ref (section 12).
- **Gate refs in the real repository.** The gate writes refs under `refs/check-record/` in the real repository at any time: subject refs, preview refs, fetched and local record refs. An implementation MUST ignore every ref under `refs/check-record/` that it did not write itself for the current call (`gc-subjects`, section 13.1, reads the subject refs on purpose): such a ref never fails, refuses or changes a call.
- Every git command the implementation runs on the clone, the clone command included, MUST run with every environment variable whose name starts with `GIT_` removed, with `GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_NOSYSTEM=1` and `GIT_ATTR_NOSYSTEM=1`, with `--no-replace-objects`, and with `-c core.hooksPath=/dev/null -c core.fsmonitor=false -c core.untrackedCache=false -c core.excludesFile=/dev/null -c core.attributesFile=/dev/null`. No user or system configuration, attributes file, hook, filter driver or fsmonitor takes part. Only the tracked ignore rules and the clone's `info/exclude`, which section 6.6 snapshots, decide what is ignored.
- Every git command the implementation runs on the real repository MUST run with `--no-replace-objects`, with `-c core.hooksPath=/dev/null` and with every `GIT_*` variable removed.
- One clone serves every step of the run. Ignored files under declared paths carry over from step to step (for example, `build` then `test`).

### 6.3 A step

Each step MUST run:

- with its working directory at the clone's root;
- with stdin from `/dev/null`, and with stdout and stderr going to the run's log in the way described below;
- contained: in the sandbox of the selected profile (section 6.4), or, under the profile `none`, in a new session (`setsid`) whose session id is recorded before the command starts;
- under the shell of section 4.3, with the command taken from the private copy;
- with an environment built from an allowlist, under every profile, `none` included. The step's environment holds exactly these variables, and nothing else from the caller:
  - `PATH`: the caller's value, unless the profile's `env.set` names `PATH`. Some entries are refused (see below);
  - `HOME` and `TMPDIR`: the run's private home and temporary directories. Each is created empty before the first step, is shared by the run's steps, and is removed when the run ends;
  - every `env.set` entry of the profile (section 6.4), with its value;
  - every `env.pass` name of the profile that is set in the caller's environment, with the caller's value; a name that is not set there stays unset;
  - these variables:

| Variable | Value |
|---|---|
| `GATE_COMMIT` | the subject commit oid |
| `GATE_TREE` | the tree oid |
| `GATE_BASE` | the base oid, or `root` |
| `GATE_FROM` | the subject's second parent, or empty |
| `GATE_PINS` | the private pins directory |
| `GATE_ENV` | the env id |
| `GATE_STEP` | the step name |

**The log.** What a step has written to its output and the implementation has taken in MUST stay in the log: neither that step nor a later one can empty or change it. A step is therefore not given the log file as its output. A pipe that the implementation copies from is enough. When the log takes no more (a full disk), the step fails with the reason `error`, or with its own reason when it has one.

**The `PATH`.** The shell and every tool of a step are looked up in `PATH`. If the tree under test, or an earlier step, could put a program there, a failing check could pass. `run` and `merge` MUST therefore exit 2, write nothing and name the entry on stderr, as it stands in the `PATH`, when the step's `PATH`, the caller's or the profile's, has an entry that is one of these:

1. It is empty or not absolute, or it leads through `/proc`. Such an entry is looked up in the directory of the step, which is the root of the tree under test.
2. It lies in a working tree of the real repository (any entry of `git worktree list`), in its common git directory, or in a private directory (section 5) that any run made in the private root of this call.
3. It is, contains or lies in an `overlay` bind of the profile (section 6.4). The upper layer lives for the whole run, so one step could leave a tool there for the next.

- Links are followed as the step would follow them. A link that itself lies in one of these places counts as well.
- The caller's `PATH` MUST pass the first two rules also when the profile sets another one, because the implementation looks up git and ssh-keygen there. The first rule MUST be applied before the implementation starts any program from that `PATH`. For the second it has to run git first, to know the working trees.
- An unset `PATH` has no entry and is allowed.
- The words of the message are free. The entry is set apart from the text around it, for example by quotes. An empty entry has no name, so there the message says that an entry is empty.
- Section 14 names the cases that this rule does not find.

A step fails, and the run stops with that step as `failedStep`, when any of the following holds. The first condition of this table that holds gives the reason:

| Reason | Condition |
|---|---|
| `no-containment` | the step's sandbox, or under `none` its session, could not be established |
| `exit` | the step's exit status is not 0. A step that a signal ended has the status 128 plus the signal. |
| `left-processes` | after the step's leader exited, a process the step started remains (section 6.4). The implementation MUST kill every such process whatever the step's status. |
| `worktree-changed` | the clean check (section 6.5) found a tracked, untracked or index change |
| `ignored-outside` | an ignored file lies outside every declared path |
| `ignored-special` | an ignored entry under a declared path is neither a regular file nor a symlink, or its path holds a byte outside 0x20-0x7E |
| `repo-changed` | the snapshot (section 6.6) differs from the one taken before the first step |
| `error` | the implementation could not complete one of these checks after the step started, could not write the step's output to the log, or could not end a process that the step left |

The containment check, the clean check and the snapshot check MUST run after every step that was executed, including a step that exited non-zero. Each step records the first reason that applies.

### 6.4 The sandbox

**Profiles.** A sandbox profile is the canonical JSON (statement document, section 2.1) of an object with exactly these fields, of which only `expose` and `terminal` are optional:

| Field | Value |
|---|---|
| `schema` | `"check-record-sandbox/1"` |
| `id` | matches `[A-Za-z0-9._-]{1,64}` |
| `network` | `"loopback"`. The built-in profile `none`, and only that one, has `"host"`. |
| `unshare` | a list of distinct names from `cgroup`, `ipc`, `net`, `pid`, `uts`, sorted bytewise |
| `binds` | a list of `{"mode": "ro" or "overlay", "path": PATH}`, sorted bytewise by `path` |
| `env` | `{"pass": [NAME, ...], "set": [{"name": NAME, "value": VALUE}, ...]}`: `pass` sorted bytewise, `set` sorted bytewise by `name` |
| `expose` | optional: a list of 1 to 16 paths, sorted bytewise, each strictly below `/run`, `/var/run`, `/tmp` or `$XDG_RUNTIME_DIR`. The step sees each of them read-only (see the view below). |
| `terminal` | optional: `"private"`. The step can make pseudo-terminals of its own (see the view below). The profile `none` MUST NOT have it. |

- A profile that exposes nothing has no `expose` field. A file that holds `"expose":[]` is not canonical and is refused.
- The profile's sha256 is the sha256 of these exact bytes, so it covers the binds, the exposed paths, the network, the namespaces and the step environment's `env` part. The record names the profile as `runner.sandbox = {"id": ID, "sha256": SHA256}`.
- Three profiles are built in:
  - `none`, whose bytes are `{"binds":[],"env":{"pass":[],"set":[]},"id":"none","network":"host","schema":"check-record-sandbox/1","unshare":[]}`, with sha256 `e0f4ffffdc359d08112fb67a09518d70567589025308356e9b83ab89fbc5c9fe`. It means that no sandbox is used.
  - `default`, whose bytes are `{"binds":[],"env":{"pass":[],"set":[]},"id":"default","network":"loopback","schema":"check-record-sandbox/1","unshare":["ipc","net","pid"]}`, with sha256 `aa0e0418cd815b7c944d3867bbac32955381b8f62da30f0f14046e976fc8afac`.
  - `terminal`, whose bytes are `{"binds":[],"env":{"pass":[],"set":[]},"id":"terminal","network":"loopback","schema":"check-record-sandbox/1","terminal":"private","unshare":["ipc","net","pid"]}`, with sha256 `013d356fac1db3d3f8d953afef435a206e338ca42f618763715f63b99e93b843`. It is `default` with pseudo-terminals.
- Every other profile, and a replacement of `default` or `terminal`, is a file `ID.json` in the profiles directory, whose bytes are the profile's canonical JSON and whose `id` is ID. The profiles directory is given by `--profiles DIR` or `CHECK_RECORD_PROFILES`. Otherwise it is implementation-defined. A file `none.json` is refused.
- `--sandbox ID` selects the profile. The default is `default`. An implementation MUST NOT fall back to another profile on its own, and in particular never to `none`.
- A profile MUST be refused (exit 2) when:
  - its file is larger than 1048576 bytes or is not the canonical JSON of its own parse, or its fields differ from the table;
  - its id is not `none` and `unshare` lacks `pid` or `net`, or `network` is `host`: a sandboxed step never has the host's network;
  - a path of `binds` or `expose` is not absolute, is `/`, ends in `/`, holds a byte outside 0x21-0x7E, or holds `//`, a `.` component or a `..` component;
  - two paths of `binds` and `expose` together are equal, or one lies inside another;
  - `expose` holds more than 16 paths, or a path that is `/run`, `/var/run` or `/tmp` itself, or that does not lie below one of its four roots;
  - an `env` name does not match `[A-Za-z_][A-Za-z0-9_]{0,63}`, a value holds a byte outside 0x20-0x7E or is longer than 4096 bytes, `pass` holds more than 16 names, a name appears twice, or a name is in both `pass` and `set`;
  - an `env` name is `HOME`, `TMPDIR`, `GATE_LEDGER`, `SSH_AUTH_SOCK` or `XDG_RUNTIME_DIR`, or starts with `GATE_`, `GIT_` or `CHECK_RECORD_`; or `pass` names `PATH` (the caller's `PATH` is always passed, and only `set` may replace it);
  - a path is `$HOME` or an ancestor of it;
  - a path is, contains or lies inside a **protected path**: the directory holding the signing key, the ledger, the profiles directory, the implementation's state and configuration directories, the private directory, every working tree of the real repository (each entry of `git worktree list`, wherever it lies), its common git directory, or `$XDG_RUNTIME_DIR`. When the working trees cannot be listed, the verb exits 2. There is one exception: an `expose` path may lie inside `$XDG_RUNTIME_DIR`. It must not be that directory or contain it.
- The path rules that depend on the machine are applied to each path as written and with its symlinks resolved.
- Worked example: a profile `build` with a read-only toolchain, an overlay cache, `LANG` set and `TZ` passed through is `{"binds":[{"mode":"ro","path":"/opt/toolchain"},{"mode":"overlay","path":"/var/cache/build"}],"env":{"pass":["TZ"],"set":[{"name":"LANG","value":"C.UTF-8"}]},"id":"build","network":"loopback","schema":"check-record-sandbox/1","unshare":["ipc","net","pid"]}`, with sha256 `24a3a036f40cea409ca9b8ce1ddba58e15a205555a601772fb181381109fe036`. The paths are absolute and machine-specific, so a project lists one line per machine layout in its allowlist (section 10.3).

**Filesystem view.** Under a profile other than `none`, each step MUST run in new user, mount and pid namespaces, plus the namespaces named in `unshare`, with this view. Each item is mounted over the ones before it:

1. `/`, read-only, with everything mounted below it.
2. A new `/proc` for the step's pid namespace, and a minimal `/dev`: the devices `null`, `zero`, `full`, `random` and `urandom`, the links to the step's own descriptors, and an empty `/dev/shm`. When the profile has `terminal`, `/dev` also holds `ptmx`, `tty` and a new, empty `devpts` made for this step. No terminal of the host is reachable there, and the step starts without a controlling terminal.
3. An empty tmpfs over each of these that exists: `$HOME`, the home directory that the user database gives for the caller, `/tmp`, `/var/tmp`, `/dev/shm`, `/run`, `/var/run`, `/run/user`, `$XDG_RUNTIME_DIR`, and every protected path (above) that is not already under one of them.
4. The profile's `expose` paths, each read-only at its own path.
5. The real repository's object directory, read-only at its own path, and every alternate object directory it names, transitively, read-only at its own path.
6. The private clone: its working tree read-write, its `.git` directory read-only.
7. The run's private `HOME` and `TMPDIR`, read-write.
8. The pins directory, read-only at `GATE_PINS`.
9. The profile's binds:
   - `ro`: the host directory, read-only at its own path;
   - `overlay`: an overlay at the path, whose lower layer is the host directory and whose upper layer is a new directory of this run, discarded when the run ends. The host directory MUST be unchanged by the run.

Anything under the tmpfs areas of item 3 that items 4 to 9 do not name is invisible to the step.

No mount of the host that a step can reach may be read-write. An implementation that cannot make a mount read-only, or cannot tell, MUST NOT start the step: the reason is `no-containment`.

**Identity and privileges.** Under a profile other than `none`:

- The user namespace MUST map exactly one uid and one gid: the caller's own uid to the same uid, and the caller's own gid to the same gid. No other id is mapped, and `setgroups` is denied. The step never runs as uid 0 inside the namespace. When the caller's uid is 0, `run` and `merge` exit 2 at step 3 of section 6.1.
- Before the step's command starts, the implementation MUST drop every capability from the bounding, permitted, effective, inheritable and ambient sets, and MUST set `no_new_privs`.
- A step's `mount` therefore fails with `EPERM`. A `chown` to another id fails with `EPERM` or `EINVAL` and changes nothing on disk.
- A step MUST NOT be able to make a user namespace of its own, in which it would hold capabilities again. The implementation MUST establish this with a trial, never from a version number.

**Caches.** A shared build or module cache MUST be bound `ro` or `overlay`, never read-write. Checks SHOULD NOT rely on cached test results. A cache SHOULD hold only inputs, such as downloaded modules and toolchains.

**Network.** Under a profile other than `none`, each step MUST run in a new network namespace whose loopback interface is up and which has no other interface. An abstract unix socket of the host is therefore out of reach as well.

**Processes.**

- The sandbox MUST be bound to the gate's life: when the gate process dies, every process of the sandbox MUST be killed (a parent-death signal on the namespace's init).
- The new pid namespace hides every process outside it, the gate's included, from `/proc` and from ptrace.
- A process the step leaves behind, in the background, after `setsid`, or after a double fork, stays in the namespace. After the step's leader exits, the implementation MUST check whether any process remains in the namespace other than its init and the implementation's own helper. If one does, the reason is `left-processes`. The implementation MUST then kill every process of the namespace, and MUST NOT go on before they are gone. When one of them cannot be ended within a bounded time, the step fails with the reason `error`, or with its own reason when it has one.

**Availability.** When a profile other than `none` is selected and the sandbox cannot be set up on this machine, `run` and `merge` exit 2 at step 3 of section 6.1 and write nothing. A profile with an `overlay` bind is refused in the same way on a machine that cannot make an overlay: no read-only, read-write or missing bind takes its place. Both are found out with a trial, never from a version number.

**The profile `none`.** Steps run without a sandbox, under the session rules of section 6.3:

- The implementation MUST find a step's leftover processes by session id (for example, field 6 of `/proc/PID/stat`), not only by process group, and MUST kill them with SIGKILL.
- An implementation SHOULD also contain each step in a cgroup.
- The limits of section 14 apply in full. CI never accepts a record written under `none` (section 11.4).

Every record that CI accepts MUST come from a run under a profile other than `none`. Every other run SHOULD use one as well.

### 6.5 The clean check

The clone is clean when all of these hold:

1. `HEAD` in the clone is the subject commit, and `HEAD^{tree}` is the tree.
2. `git status --porcelain=v1 -z --untracked-files=all --ignored=matching` reports no entry other than `!!` (ignored).
3. `git ls-files -v` reports no entry with a lowercase tag (assume-unchanged) or an `S` tag (skip-worktree).
4. Every ignored entry is covered by a declared path. Directories that status reports are expanded recursively to the files and symlinks under them. An entry E is covered by a declared path D when E equals D with any trailing `/` removed, or when E starts with that value followed by `/`.

- These commands run under the git settings of section 6.2.
- **No submodules.** These commands run with the implementation's own rights. For a submodule entry in the index, git goes into the nested repository at that path, which the step can write, and obeys its configuration. `run` and `merge` therefore MUST refuse a tree that holds an entry of mode 160000 at any depth: exit 2, no status line, nothing written in the ledger, no ref and no private clone left, and the merger is not started.
- Before the first step, the fresh clone MUST be clean by this check, not only by the exit status of the checkout, and MUST hold no ignored entry at all. Otherwise it is an infrastructure error (section 6.9).
- After each step, the implementation MUST compute the ignored listing. The listing of the last executed step is recorded in `ignored`. Each entry:
  - a regular file is listed as `{"path","type":"file","sha256"}`, with the sha256 of its content;
  - a symlink is listed as `{"path","type":"symlink","sha256"}`, with the sha256 of the link text, not followed;
  - the list is sorted bytewise by path;
  - empty directories are not listed;
  - an entry that gives the reason `ignored-special` is not listed;
  - the list is empty when the check gave `worktree-changed`, or could not be completed.

### 6.6 The snapshot

Let C be the clone's git directory. The snapshot is the sorted set of these lines. It stays inside the implementation, so only its content matters, not its spelling:

- one line `file PATH SHA256` for every regular file under `C/config`, `C/info/`, `C/hooks/` and `C/objects/info/` (recursive), with PATH relative to C;
- one line `link PATH SHA256-OF-TARGET-TEXT` for every symlink there, and one line that names the path and the kind of every other entry there that is not a directory;
- one line `ref REFNAME OID` for every ref of the clone (`git for-each-ref` with no pattern), `refs/check-record/subject` included.

The snapshot taken after every step MUST equal the one taken before the first step. No ref of the clone is excluded. The real repository is not snapshotted: nothing outside the gate writes to the clone, and changes to the real repository during a run do not affect it.

*Informative:* under a profile other than `none`, the clone's `.git` is read-only, so a step's write there fails the step with reason `exit`. The snapshot is kept as a second line of defence, and is the main one under `none`.

### 6.7 The per-key lock

- Every `run`, and the gate phase of `merge`, MUST hold an exclusive, non-blocking `flock` on `KEYDIR/lock` from before the fetch (step 5 of section 6.1) until the final record is written or the run ends.
- If the lock is held, the verb reports `busy` and exits 1. It writes nothing.
- The lock MUST be released by the operating system when the holder dies. A lock that survives its holder, such as a directory used as a lock, does not conform.
- A pending record whose key lock can be taken is dead.
- An implementation that holds the per-key lock MAY take the ledger's append lock (section 9.2). It MUST NOT wait for a per-key lock while holding the append lock.

### 6.8 Pending, aborted and interrupted records

- The pending record (`result: "pending"`) MUST be written and signed before the private clone is created.
- The pending record stays in the ledger permanently. It is the `prev` of the record that ends its run.
- Each pending record is followed, in the key's chain, by exactly one of:
  - a final record (`pass` or `fail`);
  - an `aborted` record, after an infrastructure error (section 6.9);
  - nothing, while the run is going on or after it died.
- A pending record with no record chained to it, whose lock is not held, is dead, and counts as a fail (section 11.2).
- When `run` finds a dead pending record under the lock, it MUST write a fail record chained to it, with:
  - the reason `interrupted`, in the form that the statement document gives in section 3.3;
  - the dead run's `runId`. `runner.host` and `runner.tool` name the run that writes it.

  It then exits 1.
- The interrupted fail has the signer of the pending record that it follows. A `run` that signs as another principal MUST NOT write one. It reports `fail` and exits 1, and the pending record stays a dead run.
- An `aborted` record is no verdict. After it, the key's verdict is `none`, and a later `run` writes a new pending record chained to the aborted record.

### 6.9 Infrastructure errors

An infrastructure error is an error before the first step has started. A step has started once the implementation begins to set up its sandbox (or, under `none`, its session). Examples:

- the record ref cannot be fetched;
- the run's subject ref cannot be created;
- the pending record cannot be written or signed;
- the run's log cannot be opened;
- the private clone cannot be created or checked out;
- the fresh clone is not clean;
- the first snapshot cannot be taken.

In that case:

- If the pending record is not in place, the implementation writes nothing more, deletes the run's subject ref if it created it, reports `error`, or `invalid` when the ledger refuses the append (section 9.2), and exits 1.
- Otherwise it MUST write and sign an `aborted` record chained to the pending record, delete the run's subject ref, report `error` and exit 1. It MUST NOT remove the pending record or any other record.
- If the aborted record cannot be written or signed, the pending record stays, and it counts as a fail once the run is dead.

A failure to set up a step's sandbox (or, under `none`, its session), the first step's included, after the availability check of step 3 of section 6.1 passed, MUST end in a final fail record with reason `no-containment`, never in an `aborted` record. A step before it could have caused the failure, and the check of step 3 shows the machine was able to set the sandbox up.

Once the first step has started, any error, including one the implementation hits in its own checks, MUST end in a fail record with reason `error`, because a step can cause such errors on purpose. If even the fail record cannot be written or signed, the pending record stays, and it counts as a fail once the run is dead.

### 6.10 Full refnames

- An implementation MUST resolve branches only as full refnames (`refs/heads/NAME`), with `rev-parse --verify --quiet REFNAME^{commit}`.
- It MUST refuse a name that starts with `refs/` but not `refs/heads/`, or that contains `..`. A tag or remote ref with the same short name as a branch MUST NOT be used.
- All messages and records that name a branch use the full refname.

## 7. The bytes of a record

The envelope, the canonical JSON of the statement, and the signature are in the statement document, sections 2 and 4.

- A record file is **readable** when it has the form of an envelope (its section 2), when `sig` has the form of its section 4, and when the payload is a statement that follows its section 3. No signature is verified for this.
- Every hash between records is the hash of a statement. A file that is not readable has no hash, and no record can name it.
- Two files with different signatures can hold the same statement (statement document, section 4). Between records they are the same. The signature of a file is judged each time a verdict is read.

## 8. The fields between records

The fields of one record are in the statement document, section 3. Between the records of one key these rules hold. "Follows" means that `prev` is the hash of that record and that `seq` is one more.

- A record with `seq` 0 is `pending`. A `pending` record with `seq` above 0 follows an `aborted` record.
- A `pass`, `fail` or `aborted` record follows a `pending` record, and has the same `subject`, `key`, `parents`, `checks`, `runId`, `runner.sandbox` and `runner.signer`. It SHOULD repeat `startedAt`; a verifier does not check that.
- Nothing follows a `pass` or a `fail` record.

## 9. The ledger

### 9.1 Layout

```
LEDGER/check-record-2/
    append.lock
    HEAD
    <tree>/<base or "root">/<checks digest>/<env>/
        lock
        0000.pending.json
        0000.log
        0001.pass.json                 (or .fail or .aborted)
        0002.pending.json ...          (only after an aborted record)
```

- The ledger is given by `--ledger DIR`, or by `GATE_LEDGER`. An implementation may have a default place of its own.
- A record file is named `NNNN.RESULT.json`: `seq` as 4 decimal digits, then the result. `NNNN.log` is the log of the run that the pending record `NNNN` started.
- A file is written to a temporary name starting with `.` in the same directory, synced, then renamed.
- A record file MUST NOT be overwritten or removed. There is no exception.
- In a key directory, readers MUST ignore `lock`, `*.log` and names starting with `.`. Any other name that is not a record's makes the key's verdict `invalid`.

### 9.2 The ledger chain and the append lock

Every record of a ledger, under any key, is also a link of one chain through the whole ledger, by `ledgerSeq` and `ledgerPrev`.

- `LEDGER/check-record-2/HEAD` holds one line, `LEDGERSEQ HASH PATH\n`: the `ledgerSeq` and the hash of the last record written, and its path relative to `LEDGER/check-record-2/`. It is absent while the ledger holds no record.
- An implementation MUST write every record under an exclusive `flock` on `append.lock`, and while holding it:
  1. read `HEAD`. If it is absent and the ledger holds no record, the new record gets `ledgerSeq` 0 and `ledgerPrev` null;
  2. refuse to append (`invalid`, exit 1) when `HEAD` names a record that is not there with that hash and `ledgerSeq`, when `HEAD` is absent while records exist, or when a record has a higher `ledgerSeq` than `HEAD`'s. One repair is allowed: when exactly one record has the `ledgerSeq` after `HEAD`'s, and its `ledgerPrev` is `HEAD`'s hash, a write was interrupted before `HEAD` was replaced. Then move `HEAD` to that record first. It MUST also refuse (`invalid`, exit 1) while any record file of the ledger, under any key, is not readable, and MUST report `error`, exit 1, when a directory of the ledger cannot be listed: what such a file says, and where it stands in the chain, is not known. A link to nothing counts as such a directory, also under a name that is not in the layout; inside an env directory it does not, nor under a name that starts with `.` in `LEDGER/check-record-2/` itself, in a tree's directory or in a base's. The exact file has to be put back; an implementation never removes it;
  3. build the record with `ledgerSeq` one more than `HEAD`'s, `ledgerPrev` equal to `HEAD`'s hash, and `treePrev` as in section 9.4, sign it, and put it in place;
  4. replace `HEAD` (temporary name, sync, rename).
- The wait for the append lock MUST be bounded, at 60 seconds or less. A wait that runs out before the pending record exists is an infrastructure error with nothing written; later, the error rules of section 6.9 apply.
- *Informative:* a crash between the very first record of a ledger and its `HEAD` leaves a ledger that refuses every append. No repair is defined; a person has to look at it.
- *Informative:* when a record is damaged and no copy of it exists, the ledger stays closed. Only a person can go on, by putting the whole directory `LEDGER/check-record-2` aside and leaving `LEDGER/check-record-1` in its place; the next run starts a new one. That ledger knows none of the earlier fails, those on the remote included. [The guide of qargi](../../flow/gate.md#when-a-record-is-damaged) has the steps.

### 9.3 Record refs

- The record ref of a tree is `refs/check-record/2/<tree>`. It points at a commit whose tree, the mirror, holds only files of this form, byte-equal to the ledger's:

  ```
  <base or "root">/<checks digest>/<env>/<principal>/NNNN.RESULT.json
  ```

  `<principal>` is the `runner.signer` of the records under it. Logs, locks, `HEAD` and dotfiles are never pushed.
- An implementation MUST NOT push or move any other remote ref in this flow, and MUST NOT force a push in any form (a `+` refspec, `--force`, `--force-with-lease`, a delete).
- To push the records of a tree, it MUST:
  1. fetch the remote ref, if it exists, into a private ref of the real repository;
  2. build the union of the fetched commit's tree and this ledger's records of that tree, under every key. When the union adds nothing, there is nothing to push. When the fetched tree holds other bytes at a path to be written, it MUST NOT push and MUST say so on stderr;
  3. commit the union with the fetched commit as its only parent, or no parent when the ref is new, and the message `check-record/2 <tree>`. It is never a merge;
  4. decide by section 9.7 whether to push. When not, stop here;
  5. push `COMMIT:refs/check-record/2/<tree>` without force;
  6. when the push is refused because the ref moved after the fetch, or because another push holds its lock, start again from 1, at most 5 times in all. Any other refusal ends the push.
- An implementation MUST push after the last record of a run with a remote. A run that wrote no record pushes nothing, unless its key already had a final fail and the record ref as fetched lacks a record of this key: then it MUST push too. An implementation MAY push at any other time.
- When a link stands in the place of a base, checks digest or env directory of the tree in the ledger, such a directory cannot be listed, a record file of the tree, under any key, is not readable, or a record of the key that the run read or wrote is gone, the implementation MUST NOT push and MUST say so on stderr: the remote would lack a record, which can be a fail, without a word.
- A failed push is reported on stderr, and the records stand in the ledger. The word and the exit code of `run` do not change. Only `merge` depends on the push (section 12, step 5).
- The implementation MAY keep `refs/check-record/2/<tree>` in the real repository at the last pushed commit. It MUST move that ref only forward.

### 9.4 The tree chain

Every record names, in `treePrev`, the latest record for the same tree that its writer knew. The deletion of a record that a remaining record names breaks this chain.

- The **known records** of the tree are the readable records under `LEDGER/check-record-2/<tree>/`, under every key, and the readable ones in the mirror of the last fetched commit of the record ref, from every principal, whose `key.tree` is this tree. A writer does not have to verify the signature of a fetched record (section 14, planted records).
- A known record is a **tip** when no other known record names it in `treePrev`. The latest record is the tip with the greatest `startedAt`; between equal values, the tip whose hash is bytewise greatest.
- `treePrev` is computed under the append lock, just before the record is signed. It is null only when there is no known record of the tree.
- Several records may name the same `treePrev`. This is a **fork**: two writers knew the same latest record. Forks are expected and valid.
- A record with `treePrev` null is a **root**.
- **No link hides a record.** Before it writes the first record of a run, or an interrupted fail, an implementation MUST look at the tree's own directory and at every base, checks digest and env directory below it. When a link stands in the place of one, or one cannot be listed, the word is `error`, exit 1, and nothing is run, written or pushed: `treePrev` could not name what lies there. A key that has its verdict keeps its word. A link at `LEDGER/check-record-2` or above it is followed, and one that leads to nothing is `error`.

### 9.5 Records of version 1

Version 1 of these records has another form. This version does not read it, and a verdict of version 1 is no verdict here. A fail of version 1 must not disappear by that. So:

- An **old record** of (tree, base, env) is a file named `NNNN.RESULT.json` in a directory `LEDGER/check-record-1/<tree>/<base or "root">/*/<env>/`, or any file below `<base or "root">/*/<env>/` in the tree of any commit in the history of `refs/check-record/1/<tree>`, all parents followed. A commit on top that takes the file away changes nothing. Only the name counts. The file is not opened, and it does not matter which result it has or who wrote it.
- `run`, `check` and `merge` MUST look for old records of the call's tree, base and env in the ledger, and `run` and `merge` with a remote in that ref of the remote too. When there is one, the word is `refused`, exit 1. Nothing is run, recorded, pushed or landed. This comes before the verdict is read, so a pass of this version beside an old record does not count either.
- When the look cannot be completed, for example because a directory cannot be listed, the ref is not a commit or its history is cut, the word is `error`, exit 1, and nothing is run, recorded, pushed or landed. In step 5 of section 12 the word is `refused`, as for everything that fails there.
- Whoever copies or moves a ledger takes `LEDGER/check-record-1/` along.
- CI refuses such a commit too (section 11.4, item 12). Without that, a pass made without a remote could reach the record ref with the records of another base.
- The message MUST name the place of an old record, and say what to do: change the content of the commit, or put it on another base. Either gives a new key. There is no option that passes over the record, and an implementation never changes or removes it.

A line of version 1 in `allowed_signers` makes the trust set invalid, like every line that has not the form of section 10.3. A project with such a set changes in this order:

1. On every branch that the CI guards, gate and land the removal of the whole `.check-record` entry, with the program and the CI of version 1. Keep a version 1 program until this is done: this version cannot gate on a base with a version 1 set.
2. Change the CI to this version.
3. Land a bootstrap commit of section 10.4 on each of these branches.

Between 1 and 3, no version accepts a record on such a branch, provided that the CI of version 1 is given the target with `--target`. A project that changed its CI first has to land the removal outside the gate, because this version accepts nothing on a target with a set that is not valid.

### 9.6 One commit for a key on the remote

CI looks for the commit of every record under (tree, base, any checks digest, env). A record of a second commit there makes it refuse both commits, unless it finds both. Therefore:

- When a `run` with a remote finds the verdict `none`, it MUST look for a record under (tree, base, any checks digest, env) that names another subject commit: in the fetched mirror, whoever signed it, and in its own ledger, whose records the call would push. When there is one, the word is `refused`, exit 1, before the pending record. The message SHOULD name that commit.
- A record of a commit that is an ancestor of the subject is no reason to stop. This is the case of a branch that is up to date with its target and was gated itself, when the subject is its merge commit: both have the same tree and base, and CI has the ancestor wherever it has the subject. A commit that the repository does not have cannot be recognised as an ancestor and is a reason to stop; the message SHOULD say that it may have to be fetched.
- A record that is not readable is passed over here.
- When the ledger has a verdict for the key, that verdict stays the answer, also when its records name another commit.

*Informative:* for that merge commit, a pass of the branch commit in the ledger is the answer, and nothing is written. CI accepts the merge commit on it once it is on the remote. If the merge commit gets records of its own instead, CI refuses the branch commit alone until it has the merge commit.

### 9.7 What a push must not spoil

A record that reaches the ref while the checks run is not seen by section 9.6. So before each push, `run` and `merge` MUST compare the ref as fetched with the ref as it would be after the push. After a lost race they do it again.

**Always pushed.** The push is made without a further question when the ref does not exist yet, or when one of these holds:

- a record that the push adds, under any base, checks digest and env, is a fail, or a pending record without an added record of the next `seq` beside it. CI counts that as a fail. This is decided first, before anything that can go wrong;
- a record that the push adds is the next one after a pending record that is the last of its directory in the mirror, under the subject's base and env and any checks digest. CI counts that run as a fail until its end is there, so the push can spoil nothing.

**Rule 1: another commit was there first.** When the fetched ref has a readable record under (tree, base, any checks digest, env) that names another commit than the subject, nothing is pushed, whether CI accepts that commit or not. The push is made all the same when one of these holds:

- after the push, CI would see a fail (section 11.4, items 4 and 6) or a record that names a missing one (item 7);
- there is no base, or the base has no valid trust set: CI accepts nothing there;
- the verb is `run`, every such other commit is an ancestor of the subject, and CI accepts the subject with the ref after the push.

**Rule 2, for `merge` only: M would lose its acceptance.** Nothing is pushed when CI accepts M with the ref as fetched, would refuse it with the ref after the push, and the refusal comes neither from a fail nor from a record that names a missing one. "Accepts" is the decision of section 12, step 5. When no decision can be made for the ref as fetched, the push is made.

- A push that is held back is not a failed push. The records stay in the ledger, and a message MUST give their number and their names.
- The word and the exit code of `run` do not change. What `merge` does is in section 12, step 5.
- These rules protect the subject's own base and env only. Every push takes all records of the tree, so it can add records under another base or env, and CI can then refuse a commit there that it accepted before.

## 10. Signing and trust

### 10.1 The signing key

- One `ssh-ed25519` OpenSSH private key per machine, with no passphrase, in a regular file that is not a symlink and has no group or other permission bits.
- Its path is `--key FILE`, or else `CHECK_RECORD_KEY`, or else a default of the implementation. [The exact-tree gate](../../flow/gate.md#the-signing-key-and-the-trust-set) names the default places of qargi.
- The public key is beside it, in `KEY.pub`. Its comment field is the principal.

### 10.2 Calls of ssh-keygen

- Signing and verifying are in the statement document, section 4.
- Each call SHOULD have a timeout, and MUST run with an argument list, never through a shell. Signing uses no agent (`SSH_AUTH_SOCK` unset).

### 10.3 The trust set

Three files, tracked in the repository under `.check-record/`:

| File | Lines |
|---|---|
| `allowed_signers` | `PRINCIPAL namespaces="check-record/2" ssh-ed25519 KEY`, with KEY as in the statement document, section 4 |
| `sandbox_profiles` | `ID SHA256`: a profile id (section 6.4) and the sha256 of its canonical bytes |
| `envs` | one env id; a line `.` or `..` is refused |

- Each is an ordinary file (mode 100644 or 100755, no symbolic link) of at most 1048576 bytes, in printable ASCII and LF. In a commit, neither its root tree nor the directory `.check-record` holds one name twice. Blank lines and lines starting with `#` are ignored. Any other line that has not its form, and a repeated line, make the file invalid.
- In `allowed_signers`, a KEY that stands on two lines makes the file invalid. A principal MAY have several keys.
- In `sandbox_profiles`, one id MAY have several lines with different sha256 values, one for each machine layout. A line for `none` MUST carry the sha256 of the built-in `none`. Listing `none` lets unsandboxed records be written and read locally; CI still never accepts them.
- The trust set is valid only when all three files are there and valid, and it lists at least one signer, one env and one profile other than `none`. This holds wherever one is read, `--trust DIR` and the bootstrap commit included.
- **Trusted revision.** A verifier MUST read the trust set from a revision that it already trusts, never from the subject's own tree:
  - for `run` and `check`, the base commit. When the repository does not have it, as in a shallow clone, the call is exit 2 with nothing made; the message SHOULD say that it has to be fetched;
  - for `merge`, the target branch head before the merge;
  - in CI, the target (section 11.4).

  `--trust DIR` or `CHECK_RECORD_TRUST` names a directory with the three files instead. A root commit needs it. CI MUST NOT use it.
- `run`, `check` and `merge` MUST exit 2, and write nothing, when the trust set is missing or not valid, when the env id is not listed, and, for `run` and `merge`, when the signing key is not listed for its principal or the profile's id and sha256 are not listed together.
- **A change of the trust set** is gated by the trust set already in place. This says that the checks passed, not that somebody agreed to the change.
- **A commit keeps a valid trust set.** `run` and `merge` MUST refuse a subject whose own tree has a `.check-record` entry and no valid trust set: exit 2, nothing written, and the merger is not started. CI rejects it too (section 11.4, item 11). No commit on top of it could be gated, and the bootstrap rule takes no commit whose parent has the entry.
- **With a remote, the base decides.** CI judges by the trust set of the base, and records that it cannot verify block the tree there for every signer. So when `run` or `merge` has a remote and a trust set given by the caller, and the subject has a base:
  - when the repository does not have the base commit, the call is exit 2 with nothing made;
  - when the base has a valid trust set that does not list the signer, the env, or the profile's id and sha256 together, the call is exit 2 with nothing made;
  - when the base has no valid trust set, `run` goes on: CI accepts nothing on such a base, and this is how a repair is gated. `merge` is exit 2 with nothing made, since CI would refuse its result.

### 10.4 Bootstrap

No trusted revision holds the first trust set, so the commit that adds it cannot be gated.

- While the target holds no valid trust set, CI MUST accept no record. It accepts a commit C only when all of these hold:
  1. C has exactly one parent, that parent is the target, and it has no `.check-record` entry;
  2. C differs from its parent only by adding the three files of a valid trust set. The comparison lists every changed entry of the two trees, submodules included, whatever a `.gitmodules` file or the repository's configuration says about ignoring them;
  3. C carries exactly one commit signature, an SSH signature in the namespace `git` that verifies for a principal of an owner signers file (an OpenSSH allowed signers file). CI holds that file outside the repository, in a setting or a secret. The key may be a hardware security key. Its signature MUST then have the flag 0x01 (touch) set, which `ssh-keygen` does not check.
- A verifier MUST be given the target for this rule. C and the target are given as full object ids. It needs neither the two refs nor the checks or the env of section 11.4. A missing one is a usage error (exit 2) with no decision. What section 11.4 says about where the target comes from, and what a decision covers, holds here too.
- A gated commit that removes the whole `.check-record` entry returns the repository to the state before the bootstrap.
- A branch whose head has a `.check-record` entry and no valid trust set cannot be repaired through CI. The repair, a valid set or the removal of the entry, has to land outside the gate and outside this rule.

### 10.5 A stricter bootstrap policy (informative)

A project may read item 3 more strictly. qargi does so for its own repository, with `verify-record.py bootstrap --policy qargi-owner`. This is a rule of qargi's own, and an implementation does not need it to conform. A refusal names one of the codes in brackets.

- The bytes of C are hashed again.
- One fixed principal signs (`--principal P`): a key that is listed only for another one does not (`sig-principal`, `sig-key`).
- The key is a hardware security key, `sk-ssh-ed25519@openssh.com` or `sk-ecdsa-sha2-nistp256@openssh.com`, whose application is the one given with `--application` and whose signature shows touch and PIN, that is, both flags of `0x05` (`sig-application`, `sig-flags`). Or it is a software `ssh-ed25519` key, and the accepted line says so. Certificates, WebAuthn and every other kind are refused (`sig-kind`).
- The signature is parsed whole before ssh-keygen sees it: SSHSIG version 1, namespace `git` (`sig-namespace`), no byte left over (`sig-malformed`), and an algorithm that fits the key (`sig-mismatch`).
- The owner signers file holds only lines `PRINCIPAL namespaces="NS[,NS]"[,valid-before="YYYYMMDD"] TYPE BASE64 [COMMENT]`, with literal names, the namespaces `git`, `qargi-release-file/1` and `qargi-grant/1` only, each key once, and no software key for `qargi-grant/1`. Any other line refuses the whole file (`signers-grammar`). A line ends at 00:00:00 UTC of its date (`sig-expired`).
- No key of that file is a key of C's `allowed_signers` (`signers-not-distinct`).
- With `--pins`, the verifier is given a list of bootstrap commits. A pinned commit needs no signature check. Items 1 and 2 still apply.

## 11. Verification and the verdict

### 11.1 What a verifier checks

A record is valid only if all of these hold:

1. Its name matches `^[0-9]{4}\.(pending|pass|fail|aborted)\.json$`, and it is readable (section 7).
2. `key` equals the path components of the key directory and the key that is asked about.
3. `seq` and `result` equal the two parts of the file name.
4. The signature verifies as the statement document, section 4, says, against the trusted allowed signers, for `runner.signer`.
5. The chain of section 8 holds: `prev` names a valid record of the same key, which MUST be there.
6. `runner.sandbox`, id and sha256 together, is in the trusted `sandbox_profiles`, and `key.env` is in the trusted `envs`.
7. When the verifier has the objects:
   - the subject commit exists. CI MUST have it. A local verifier MAY pass over one that it does not have;
   - the length of the oids is that of the repository's object format;
   - its tree is `key.tree`, and its parent list is `parents`.
8. When the verifier has the checks file and the pins, their digest is `key.checksDigest`, and the names and commands of `steps`, and `ignoredPaths`, are those of the checks file. The digest covers the file and not what a record says ran, so a verifier that has only the digest cannot see the difference.

When the log of a run is there, its sha256 and its length MUST equal `log` of the record that ended the run, or that record is not valid. A missing log is no fault.

`ledgerSeq` and `ledgerPrev` are compared across keys only by the ledger audit (section 11.5).

### 11.2 The verdict of a key

The last record of a key is the one with the highest `seq`. The first row that holds decides:

| Verdict | When |
|---|---|
| `fail` | a valid `fail` record exists, whatever else the key directory holds, a `pass` beside it included |
| `invalid` | any record file is not valid, the directory holds an unexpected name, or two records have the same `seq` |
| `busy` | the last record is a valid pending record, and the key lock is held (`check` tests the lock without waiting and without creating the lock file) |
| `fail` | the last record is a valid pending record, and the lock is free or cannot be tested, as in CI. This is a dead run. |
| `pass` | the last record is a valid `pass` record |
| `none` | no record exists, or the last one is an `aborted` record |

- No verb or option clears a fail, and nothing added beside it outranks it. The way forward is a new tree or another base. Other checks give another key as well, but `merge` and CI refuse it (section 11.3).
- `invalid` is no verdict: it is not a pass, and it is not a final fail. A person has to look at the ledger. Deleting a valid fail record is tampering.

### 11.3 The any-digest refusal

A tool that lands a commit on the strength of a record MUST refuse a (tree, base, env) that has a fail under any checks digest. This covers `merge` and CI.

- `merge` MUST compute the verdict of every key directory `LEDGER/check-record-2/<tree>/<base>/*/<env>/`, its own key included, before it gates and again before it lands.
- If any verdict is `fail`, the result is `fail`; otherwise `invalid` if any is `invalid`; otherwise `busy` if any is `busy`. Before the gate, that is the word: exit 1, nothing run, recorded or landed. The message names the digest that decided. Before the landing, the word is `refused`.
- A fail under one env does not refuse another env. `run` and `check` report per key only.

### 11.4 The mirror and CI acceptance

**Mirror verdict.** Each `<principal>` directory under a key path of the mirror is verified as a key directory, with these differences: every record's `runner.signer` MUST equal the directory's name, or the directory is `invalid`; an unfinished pending record counts as a dead run; there are no logs. The mirror verdict of a key is the first that holds: `fail` if any principal's verdict is `fail`; `invalid` if any is `invalid`; `pass` if any is `pass`; otherwise `none`.

**What CI is told.** These values come from outside the pushed commits:

- **The target**: the head of the target branch before the push or, for a pull request, the present head of its target branch. It is not the merge base, and not the head that the branch had when the pull request was opened. The trust set is read there. It MUST come from the server's own record of the branch, for example the old id that a hook is given, and MUST NOT be computed from the pushed commit: otherwise a push of two commits could add a signer in the first and use it in the second. The target and C are given as full object ids. A name, an abbreviated id or the id of a tag object is a usage error (exit 2) with no decision, since a tag that somebody pushes can take the place of a branch with the same name.
- **The checks**: the checks file and its pins, or their digest, that the project requires, from the target's tree or from a setting that a push cannot change. A change of the checks file is thus gated by the old checks. CI SHOULD be given the file and the pins and not only the digest (section 11.1, item 8).
- **The env**: the env id that the project requires, or `none`. An implementation MUST NOT try the listed env ids one after another: whoever chooses the env can choose the result.
- **The two refs**: for `refs/check-record/2/<tree(C)>` and for `refs/check-record/1/<tree(C)>`, the object id that the ref has on the server, or the word `none`, as `git ls-remote` gives it. `none` means that the server answered and does not have the ref. The caller MUST ask for both refs in one call, MUST stop when that call fails, and MUST compare the full ref name, since the command also prints names that only end in the one asked for. Otherwise a ref that was not fetched, or an old copy of it, would hide a fail.

Each of these is required. When one is missing, or when a ref in the repository is not at the id that was given, or is there although the word is `none`, the call is a usage error (exit 2) with no decision.

The same care applies to the verifier program, the job definition that calls it, the owner signers file (section 10.4) and the repository that the refs are fetched from. A CI that takes one of these from the pushed commit decides nothing. A verifier cannot tell where its input came from, so these duties are the caller's.

**What CI has to fetch.**

- `refs/check-record/2/<tree(C)>` and `refs/check-record/1/<tree(C)>`, those that the server has, each with its whole history. When a history is cut (a shallow fetch), the call is a usage error with no decision: a late root could look like the first, or an old record could be out of sight.
- The commit of every record under the base and env. The branch itself may be shallow beyond these. For the merge commit of a branch that was gated itself, the commit is one of that branch: `--depth 1` is not enough.

**CI acceptance.** CI accepts a commit C for a target only when all of these hold:

1. The target holds a valid trust set. If not, only the bootstrap rule (section 10.4) can accept C.
2. C's first parent is the target.
3. The key is (tree(C), C's first parent, the digest of the required checks, the required env), and the env is listed.
4. The mirror verdict of the key is `pass`, under the trust set of the target. A subject commit that is not in the repository makes its record invalid.
5. At least one principal has a deciding `pass` record and its own pending record that both name a sandbox profile other than `none`. The records of two principals cannot be combined.
6. The any-digest refusal: for every checks digest under `<base>/*/<env>/` of the mirror, the mirror verdict is not `fail` or `invalid`.
7. **Nothing named is missing.** Every `treePrev` that is not null, of every readable record in the mirror, under any key and principal, is the hash of a readable record in the mirror. Forks are accepted.
8. **No pass from a late root.**
   - The history of the record ref is the chain of first parents. A **record file** is here a file at a path of the form of section 9.3, whether or not it belongs there. A commit adds it when its tree holds that path with those bytes and its parent's tree does not.
   - The **first root** is the root added by the oldest commit that adds any record file. There is no first root when that commit adds no root or more than one, where two files with the same statement are two, when it adds a record file with the all-zero object id, or when any commit of the history holds a directory with that id, an entry whose mode is not 100644, 100755, 120000, 160000 or 40000 (040000 is the same), or one name twice in a directory. A record file that is not readable is added like any other, and is no root.
   - Every other root is a late root. A `pass` whose chain of `treePrev` does not end at the first root is invalid in the mirror, and so is the verdict of its directory, unless a valid fail decides it. A `fail` that descends from a late root still counts.
9. **Everything lies where it belongs.** Every file of the mirror, under any base, checks digest, env and principal, is an ordinary file (mode 100644 or 100755) at a path of section 9.3, named `NNNN.RESULT.json` and readable. Its `key.tree` is the tree of the ref, and its `key.base` (null as `root`), `key.checksDigest`, `key.env`, `runner.signer`, `seq` and `result` are the four directories of its path and the two parts of its name. A symbolic link, a submodule entry, any other name, and a file or a directory with the all-zero object id do not belong. No valid signature is asked for here: without this item, a record that item 7 looks for could be moved to a place that item 6 does not read, and its fail would be hidden.
10. **No merge in the record ref.** No commit of its history has more than one parent.
11. **C keeps a valid trust set.** The tree of C has no `.check-record` entry, or a valid trust set.
12. **No old record.** There is no old record of (tree(C), the target, the required env) in the history of `refs/check-record/1/<tree(C)>` (section 9.5). When that ref is there and is not a commit, its trees cannot be read, or one of them holds an entry with another mode than item 8 names or one name twice in a directory, C is rejected.

Anything else is rejected. Whatever the refs hold, CI ends with a decision or a usage error. A verifier MAY set limits on what it reads and how long it takes. Beyond them it gives no acceptance. CI SHOULD run the ledger audit per principal over the records that it fetched, and report what it finds as warnings. A root commit has no first parent, so CI never accepts one.

CI judges by the key. It accepts a commit that no record names, when the records of its key name other commits that CI finds, for example the branch commit of an up-to-date merge.

**What the decision covers.** It holds for C, for this target and for the ids of the two refs that were given. A record that arrives later is not in it. The branch MUST move from the target to exactly C, with a compare-and-swap against the target. A merge, squash or rebase commit that a hosting service makes afterwards is another commit and has no decision. When the target has moved, the decision is void.

### 11.5 The ledger audit

A verifier that holds a whole ledger checks its chain: every `ledgerSeq` is there once, from 0 to `HEAD`'s with no gap; every record after the first has in `ledgerPrev` the hash of the one before it; and `HEAD` names the last one with its hash. A record that is not readable is a break too. The audit does not see a signature that was exchanged. A break is reported as a broken ledger. It does not change the verdict of a key by itself. Over a mirror, only the links between the records of one principal that are there can be checked; a gap there is expected.

## 12. Merge

```
IMPL merge --repo DIR --into BRANCH --from BRANCH --checks FILE [--pin FILE]... [--message-file FILE] [common options] -- MERGER ARGV...
```

`merge` makes the merge commit once, before the gate. The commit that it tests is the commit that lands.

1. **Resolve.** Exit 2, with nothing made, when one of these does not hold:
   - `refs/heads/INTO` and `refs/heads/FROM` exist. Their commits are O and F.
   - The merger's arguments hold `{expect-commit}` and `{expect-base}`, each at least once and as a whole argument, and none is `{expect-tree}`.
   - The message file, when given, is a regular file, is not empty, holds no NUL byte, ends with a newline and is at most 1 MiB. It is read once.
   - The caller has a configured git identity (section 12.1).
   - The configuration is good, as in step 3 of section 6.1, with O as the trusted revision.
2. **Make the merge commit M.**
   - Merge F into O in a temporary detached worktree of O in the real repository, with `merge --no-ff`, and with hooks, rerere, commit signing, autostash and fsmonitor off. Only the tree T of this trial merge is used. Remove the worktree once M exists.
   - A conflict, or "already up to date", is `refused`, exit 1, with nothing recorded.
   - Write M with the bytes of section 12.1. Nothing changes M afterwards. The implementation SHOULD name M on stderr before the gate starts.
   - When T holds a submodule entry, or a `.check-record` entry and no valid trust set, the verb exits 2, as `run` does.
   - Keep M reachable, from the moment it exists until the verb exits, by the ref `refs/check-record/preview/<call id>`, where the call id is 32 lowercase hex characters drawn at random. Delete it before the exit, with a compare-and-swap against M. A call that is killed leaves its ref, which is harmless.
3. **Look at the ledger.** In this order, each with exit 1 and nothing run or recorded:
   - old records of (T, O, env) (section 9.5): `refused`;
   - the any-digest refusal (section 11.3);
   - a record of another commit (section 12.2): `refused`;
   - with a remote, under the profile `none`, when the key has no pass yet: CI would not accept the pass of this run, and the implementation SHOULD give `refused` here.
4. **Gate.** Run M as `run` does, with the key (T, O, digest, env). In place of section 9.6, apply section 12.2 under the key lock, after the fetch and before the verdict is read, to the ledger and to the fetched mirror. A verdict other than `pass` is the word of the verb: exit 1, nothing merged. A gate that gave `pass` leaves the push to step 5.
5. **Check again.** What follows is `refused`, exit 1, unless it holds. The message says why.
   - **What CI will say**, with a remote:
     - Push the records of T that the ref lacks (sections 9.3 and 9.7), also when this call wrote none. A push that fails refuses the merge.
     - When rule 1 of section 9.7 held them back, the merge is refused, and a commit that CI accepted before stays accepted. This is so also when M contains that commit, and when the ref that is fetched next no longer names it. When rule 2 held them back, go on.
     - Fetch the record ref again, and `refs/check-record/1/<T>` as well, and decide by section 11.4 whether CI accepts M for the target O, with this call's checks file, pins and env, and with the trust set at O, whatever `--trust` names. The two refs are the ones just fetched, whatever local refs exist. Every record of the mirror under (T, O, any checks digest, env) MUST name M: a commit that only this repository holds is not one that CI finds. A pass under `none` is no exception.
   - O and F are still the heads of the two branches.
   - The key's verdict, verified again, is `pass`.
   - Right before the merger is started, section 9.5, the any-digest refusal and section 12.2 find nothing in the ledger.
6. **Land.**
   - Replace every argument `{expect-commit}` with M and every `{expect-base}` with O. Run the merger outside the sandbox, with the caller's environment minus every `GIT_*` and every `CHECK_RECORD_*` variable. Its output MUST NOT follow the status line on stdout.
   - The merger MUST move the target ref from O to M with a compare-and-swap (`git update-ref refs/heads/INTO M O` or the equivalent) and in no other way. It makes no commit.
   - A working tree that has the target checked out is the merger's to look after. A merger SHOULD refuse before the ref moves when that working tree has changes, and SHOULD bring it to M after the move.
7. **Confirm.** When the target is M, the word is `merged`, exit 0, also when the merger exited non-zero; the implementation SHOULD then give that status on stderr. When the merger exited non-zero and the target is still O, the word is `refused`, exit 1. Anything else is `mismatch`, exit 1, also a commit with the tree and the parents of M. The message SHOULD say what was found.

**After a signal** during step 6, nothing is confirmed. The message SHOULD say where the target is now, and not that nothing was merged.

Since the steps run in a private clone, a move of O or F during the gate does not fail the gate. Step 5 refuses the merge, and the pass for (T, O) stays in the ledger.

### 12.1 The merge commit

M has these lines and nothing else, in this order:

```
tree <T>
parent <O>
parent <F>
author <identity> <seconds> +0000
committer <identity> <seconds> +0000

<message>
```

- **Identity.** `NAME <EMAIL>` as `git var GIT_COMMITTER_IDENT` prints it in the real repository, with every `GIT_*` variable removed and with `user.useConfigOnly=true`.
- **Seconds.** The later of the committer dates of O and F. A date that is not a number of seconds, or is negative, counts as 0. When the date of F lies more than 86400 seconds ahead of the machine's clock, or git cannot write the later date (2^63 or more), the result is `refused`, exit 1, before anything is recorded.
- **Message.** The bytes of the message file. Without one, `Merge branch 'FROM' into INTO` and a newline, with the full refnames without `refs/heads/`, however they were given.
- M has no signature and no `encoding` header, whatever the configuration says. When `commit.gpgSign` is set, the implementation SHOULD say that the commit is not signed.

The same O, F, names or message, and identity give the same M in every implementation, as long as the trial merge gives the same tree.

*Informative:* writing these bytes with `git hash-object -t commit -w --stdin` is the safest way. `git commit-tree` obeys `i18n.commitEncoding` and can rewrite a message that is not UTF-8.

### 12.2 Every record names M

`merge` MUST go on only when every record under (T, O, any checks digest, env) names M as its subject commit, whatever its result: in the ledger, and with a remote in the mirror that was fetched under the lock (step 4) and in the one of step 5. It does not matter who signed the record or whether the signature is valid.

- A record of another commit gives `refused`. The message SHOULD name that commit and say why. It MUST NOT give a command that lands another commit.
- A record that is not readable gives `refused` too, and the message SHOULD name the file. In the ledger, section 11.3 comes first and normally gives `invalid`.
- A record of a commit that M contains is no exception, though CI would accept M with it: this verb lands only a commit that it tested itself.
- M is made from the arguments of the call and never read from a record. A record can stop a merge. It cannot choose what lands.
- A second call with the same O, F, message and identity makes M again and lands it on the pass that is there.

*Informative:* [the exact-tree gate](../../flow/gate.md#gate-merge) describes the ways on after such a refusal. A commit that changes the content, or any commit on the target, always gives a new key.

## 13. Command line and exit codes

```
IMPL run   --repo DIR --commit REV --checks FILE [--pin FILE]... [--ledger DIR] [--key FILE] [--trust DIR] [--env ID] [--sandbox ID] [--profiles DIR] [--remote REMOTE] [--private-root DIR]
IMPL check --repo DIR --commit REV --checks FILE [--pin FILE]... [--ledger DIR] [--trust DIR] [--env ID] [--private-root DIR]
IMPL merge --repo DIR --into BRANCH --from BRANCH --checks FILE [--pin FILE]... [--ledger DIR] [--key FILE] [--trust DIR] [--env ID] [--sandbox ID] [--profiles DIR] [--remote REMOTE] [--private-root DIR] [--message-file FILE] -- MERGER...
IMPL gc-subjects --repo DIR [--ledger DIR]
```

- `--env` defaults to `none`, `--sandbox` to `default`. An option given twice is a usage error, `--pin` excepted.
- `check` writes nothing in the ledger and nothing in the repository. Its private copies are gone when it ends.
- When `run` or `check` gives `pass` and a record of the ledger under the same tree, base and env names another commit than the one asked about, the implementation SHOULD name that commit on stderr. CI has to find it.

On exit 0 or 1 of `run`, `check` and `merge`, the last line on stdout is:

```
check-record/2 WORD tree=<oid> base=<oid|root> digest=<hex64> env=<id>
```

When `refused` or `error` comes before a key is known, the key fields read `-`.

| Exit | Meaning |
|---|---|
| 0 | `pass` (`run`, `check`) or `merged` (`merge`) |
| 1 | `fail`, recorded now or earlier; `busy`; `none` (`check`); `invalid`; `refused`; `error`, an infrastructure error, also when it ended in an `aborted` record; `mismatch` (`merge`) |
| 2 | The call or its configuration is not valid: an unknown command or option, a missing value, and everything that the sections above call exit 2. Nothing is written to the ledger, no ref is left, and no status line is printed. |
| 128 plus the signal | SIGTERM, SIGINT or SIGHUP stopped the gate. No status line is printed, unless the signal came while or after it was printed, and then it holds. A final record that was written holds, and the run's subject ref is deleted. Otherwise a pending record that was written stays, and counts as a fail once the run is dead. With a remote, the message SHOULD say when records may not have reached the ref. |

### 13.1 gc-subjects

`gc-subjects` removes the subject refs of runs that have ended. For each ref `refs/check-record/subject/<run id>` of the real repository:

1. If the name is not a run id, or the ref does not point at a commit, keep it and report it.
2. Look under `LEDGER/check-record-2/<tree of that commit>/`, under every key, for a readable record with that `runId` and that subject commit whose result is `pass`, `fail` or `aborted`. If there is one, delete the ref with a compare-and-swap against the oid read before. A ref that moved in between is kept.
3. Otherwise keep it: the run is live or not yet resolved.

It touches no other ref and writes nothing in the ledger. The last line on stdout is `check-record/2 gc-subjects removed=N kept=M`, exit 0. A failed delete, other than of a moved ref, counts as kept and is exit 1 with the same line.

*Informative:* this is housekeeping, not a security boundary.

## 14. Stated limits

**Trust and records**

- **What a signature says.** A record states what the holder of a listed key signed. Whoever has the key can sign a pass for checks that never ran.
- **The gate approves nothing.** A pass says that the declared checks passed. A commit that adds a signer, an env or a looser profile, or that weakens a test in the tree, lands when they pass. A step that runs a script of the tree runs the version of the commit being gated. A project protects `.check-record/`, its checks file and its test scripts in another way, for example with a required review.
- **A digest alone does not show the steps.** A CI that is given only the digest takes the names, commands and ignored paths of a record from the signer.
- **Keys that nobody holds.** A trust set that lists only such keys is valid, and it locks the branch. No program can see this.
- **Not measured.** The env id is a name that the caller chose. The versions of the tools on the host are in no record.
- **A fail is final where it is known.** `run` and `check` read the verdict from their own ledger. `run` fetches the records of others to extend the tree chain and to find another commit, not to take over their verdict. Another ledger or principal starts afresh. CI reads the records of every principal, and `merge` with a remote asks what CI will say before it lands.
- **Deletion.** The chains show a missing record only when a remaining one names it. In a ledger, deleting the last records and rewriting `HEAD` is visible only against copies that were pushed earlier. In a record ref, a fail can be removed unnoticed, together with every record that names it, as long as a pass is left that does not descend from it. A later record is no protection by itself, since two runs that did not know each other's records make a fork.
- **The record ref is unprotected.** The hosting side's branch and tag rules do not cover `refs/check-record/*`. Anyone who can push to the remote can rewrite or delete the refs with their history. A rewrite can make an honest root late, which only adds refusals, or make another root first. A server that refuses forced pushes and deletions there prevents both. It does not prevent a commit on top that takes files away: for version 1 the whole history is searched (section 9.5), and for this version items 7 and 8 of section 11.4 apply.
- **Anyone who can push can block a tree.** One file in the record ref that does not belong there, one record under the base and env that does not verify, one merge commit in its history, one entry in the history of either ref with another mode than section 11.4, item 8, names, one name twice in a directory there, or one file in the history of the version 1 ref makes CI refuse every commit with that tree. A file in the version 1 ref does so under one base and env only, an entry with another mode or a name that is there twice under all of them. An implementation never removes anything, so a person has to. For a file, a commit on top whose tree lacks it is enough. When the ref has lost its first root, or its history holds a merge commit, an entry with such a mode or a name twice, the ref has to be deleted and the records pushed again, first from the ledger that holds the first root; no verb does that. What is planted in the version 1 ref goes only with that ref. A commit with another tree is a way out of all these cases. CI refuses here because the other choice would let a fail be hidden.
- **One ref can stop all records.** A ref with the name `refs/check-record/2`, or one below `refs/check-record/2/<tree>/`, makes the server refuse every push of records, for all trees or for that one. Fetching then finds no record ref. The ref has to be deleted on the server; another tree does not help against the first. A server rule that refuses the name `refs/check-record/2` and, below it, allows only `refs/check-record/2/<oid>` prevents this.
- **Planted records.** A run counts every readable record of the fetched ref as known, signed or not, and may name a planted one in `treePrev`. After that record is taken out again, item 7 of section 11.4 refuses the tree for good. A planted record cannot make CI accept a commit.
- **Honest late roots are refused for good.** Two machines that fetch before either has pushed both write `treePrev` null, and the pass that reaches the ref second is a late root. A run without a remote has the same effect when other records came first. No trusted time tells an honest race from a principal that skipped the fetch. The remedy is a new commit.
- **Base moves.** Any commit that lands on the target moves the base and gives a new key. A change whose merge failed can be gated again after that. The history shows it.
- **Profile outside the key.** A pass under one listed profile counts for every profile. A pass under `none`, where it is listed, takes the key, so a later sandboxed run of that key does not happen. Projects whose records go to CI SHOULD NOT list `none`.
- **Version 1.** Only the ledger and the remote that a call uses are searched for old records. A program of version 1 knows nothing of this version:
  - on a base with a trust set of this version it finds no valid set and refuses, unless it is given one with `--trust`;
  - with `--trust` it can run a key that failed here, and land it where only its own ledger is asked. A CI of this version stops that commit;
  - each of its runs leaves an old record, and that blocks the key here for good;
  - the two programs share no lock. A run of version 1 that starts after `merge` has looked for the last time is not seen. An old record that appears while `run` is at work does not change its word; the next call is `refused`.

  A CI that was not updated accepts what version 1 says for as long as the target has a trust set of version 1, and, when it is not given the target, a set that the pusher brings along. Change in the order of section 9.5.

**What a step can reach**

- **Same-user steps.** A step runs as the same user as the gate.
  - Under a profile other than `none`, what remains is an escape through a fault of the kernel or of the sandbox program, and whatever the profile binds or exposes.
  - Under `none`, a step can read the signing key and sign a pass for any key, change files in the ledger, the log included, and reach the real repository. This is why CI never accepts such a record.
- **The rest of the host is readable.** Everything outside the hidden areas, for example `/etc` and `/opt`, is readable to a step with the caller's rights. A secret there can be printed into the log.
- **Variables of a profile.** Some can load code into a step, for example `BASH_ENV`, `LD_PRELOAD` and `PYTHONPATH`. A relative value names a place in the tree under test. The rule of section 6.3 judges `PATH` only, so a project looks at the others before it lists a profile.
- **Supplementary groups.** A step keeps the caller's, which an unprivileged user namespace cannot drop. A visible file or socket that a group gives access to stays reachable. A read-only bind does not stop a connection to a socket.
- **Escaped processes.** Under `none`, a process that leaves the step's session escapes the check for left processes.
- **The log** holds what the implementation read from a step. A step can hold back output, or take back output that was not read yet.

**What the checks see**

- **Values outside the key.** A step can read the commit id, the second parent and the time, and a bind can hold state from earlier runs. A pass is reused for another commit with the same key all the same. Checks SHOULD depend only on the tree, the base, the pins and the environment.
- **What git does not list.** The clean check does not see an empty directory, or a file below a directory named `.git` in a tracked directory. A later step finds it.
- **Tools from elsewhere.** The `PATH` rule judges the entries, not what lies in them. These are not found:
  - a second clone of the repository, another mount of a working tree, or a second procfs mounted elsewhere;
  - a working tree that was moved without `git worktree repair`. It is not hidden from the steps either;
  - a working tree on the caller's `PATH` with a `git` of its own that leaves this tree out of the list;
  - a program that is a link into an `overlay` bind, or that loads files from one;
  - a directory below an area that a step sees as an empty, writable place, such as `~/.local/bin`: `$HOME`, the home directory of the user database, `/tmp`, `/var/tmp`, `/dev/shm`, `/run`. A command of a step can put a tool there for the later commands of the same step, not for the next step. Put the command that runs code of the tree and the tool that judges it into two steps.
- **Checkout filters.** The private clone runs no filter driver, so a tree whose files need a smudge filter is checked as stored. The conversions built into git, such as `eol=crlf`, do apply. The trial merge is made in the real repository, where the attributes, merge drivers and configuration of the machine take part. Its tree is what is tested and landed; on another machine it can be another tree.
- **Submodules.** A tree with a submodule cannot be gated.

**Running**

- **CI needs the subject commit itself.** When the message of a commit is changed after its gate, the key is the same and the old pass counts, but CI looks for the old commit. Land the commit that was gated, or change the tree or the base.
- **`merged` is not CI acceptance.** CI can still refuse the commit when a record reaches the ref after `merge` looked, when the server's branch is not at O, or when it is given other checks or another env. Without a remote, `merge` decides from its own ledger alone. Then the records may be missing on the remote, another principal may have gated the same tree on that base with another commit, a fail or a run without an end, one key may hold the records of two principals, which the ref keeps in two directories, or the pass may be a late root, or made under `none` or under another trust set.
- **Two people at the same moment** can gate the same tree and base with two commits. The one that ends later holds its records back, and CI still accepts the first commit. But a fail or an unfinished run of the later one is pushed, and CI then refuses the first commit too. So it does after a later push from that ledger for another base or env of the same tree, or from an implementation that does not follow section 9.7.
- **A push takes every record of the tree**, also the pending record of a run that is still going on under another base or env. When that run ends without a remote, CI counts it as a fail until the ledger is pushed again. Such a record also makes `merge` push what rule 2 of section 9.7 would hold back.
- **Records made with another trust set.** A signer whom the base does not list can write records without a remote, with `--trust`. A later push from the same ledger takes them along, and CI refuses the tree under that base and env.
- **The merge commit.** No commit hook runs for it, it is not signed, and its date is the one of its newest parent. A project that relied on a hook or on `merge.verifySignatures` puts that check into the checks file or into the merger. A server that demands signed commits refuses the push.
- **A merger that ignores the base** can take commits off the branch that landed after step 5 of section 12. Step 7 cannot see it.
- **A pass that did not land stays a pass.** M can be made again from public values, and CI accepts it as long as the target is at O. To stop a tested merge, change the target or refuse the push.
- **Sandbox setup.** A machine fault that stops a sandbox from being set up after the availability check passed is a final fail with the reason `no-containment`.
- **Object pruning.** A prune between the first step of `run` and the creation of its subject ref can remove an unreferenced subject. The run then ends with exit 2 or an infrastructure error.
- **A failed push is not repeated by itself.** After a fail, the same `run --remote` pushes the records again. After a pass it does not: they reach the ref with the next record of the same tree, or with a `merge --remote` of the same commit.
- **No step timeout.** A hanging step hangs the run. When the gate is then killed, the run becomes an interrupted fail.
- **Platform.** Profiles other than `none` need Linux user, mount, pid and network namespaces that an ordinary user can make.

## 15. Conformance

- An implementation conforms when it follows every MUST of both documents. A verifier that CI uses follows section 11.4 in full.
- [The suite](../../../tests/conformance/check-record/README.md) in `tests/conformance/check-record/` calls an implementation by the command line of section 13 and nothing else, and reads every record with the reference verifier. `result: conformant` from the whole suite is necessary, not sufficient.
- `result: conformant without sandbox` means that a fixture was skipped because the machine cannot make the namespaces or the overlay it needs. It does not qualify an implementation to write records that CI accepts. Two pairs of skips never count: C02 needs a caller that is not root and T24 needs root; R25 and Z31 need a working `bwrap` and a home directory in the user database that is not hidden anyway.
- The suite runs as an ordinary user on one machine. It cannot test:
  - that no mount of the host that a step can reach is read-write, those below a recursive bind and those that another mount covers included (section 6.4);
  - that a process that cannot be ended within a bounded time fails the step (section 6.4);
  - what a crash or a full disk leaves (section 9.1);
  - that the abilities of the machine are found out with a trial, and that no shell joins the arguments of git and ssh-keygen (sections 6.4 and 10.2);
  - what the caller gives a verifier in CI, and that the commit that lands is the one that was judged (section 11.4);
  - that a project's merger moves the target only from O (section 12, step 6).

  This list names what matters most. It does not say that every other rule has a fixture for every case.
