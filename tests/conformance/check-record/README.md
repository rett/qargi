# check-record/2 conformance suite

The fixtures of `check-record/2` (the exact-commit gate), run against any implementation of the verbs `run`, `check`, `merge` and `gc-subjects` (spec section 13). qargi's own implementation is `qargi gate`; any other implementation can run the same suite. This directory is not `tests/conformance.sh` and `lib/conformance/`, which are the conformance checks of the provider adapters.

[The specification](../../../docs/reference/check-record/README.md) is qargi's own and has two documents. The **statement document**, [`statement.md`](../../../docs/reference/check-record/statement.md), describes one record: the file, its fields and its signature. The **ledger document**, [`ledger-and-ci.md`](../../../docs/reference/check-record/ledger-and-ci.md), says how a run is made, how records are kept, and when a CI accepts a commit. "Spec" with a number is a section of the ledger document; the statement document is always named. When the suite and the text differ, the text is right.

A fixture has an id: a group letter, two digits, and sometimes a lower-case letter. `ERRATA.md` is the place for a change to how the suite reads the text, and `ERRATA.sha256` holds its sha256.

## Files

| File | What it is |
|---|---|
| `run.sh` | the driver: selects fixtures, runs each in its own scratch directory under a timeout, prints the result lines |
| `lib.sh` | the fixture library: the isolation, deterministic repositories, the call of the implementation, assertions, hooks |
| `groups/<letter>.sh` | the fixtures of one group (`c.sh` for group C); `groups/lo.py` and `groups/perm.py` are the pins of fixtures Z14 and Z22 |
| `digest.py` | the checks digest of the statement document, section 3.2, computed independently (`digest.py CHECKS [--pin FILE]...`) |
| `record.py` | reads, makes, signs and damages records, without any code of an implementation: what the fixtures use to look into an envelope and to plant a record or a file that is none (`record.py damages` lists the kinds). Its text at the top has the calls |
| `profile.py` | writes a sandbox profile in canonical form and prints its sha256 (spec 6.4; `--expose PATH` for the `expose` list, which is left out of the bytes when empty) |
| `verify-record.py` | the reference verifier: an independent reading of the spec (`key`, `audit`, `ci` and `bootstrap` modes, and `bootstrap --policy qargi-owner`, the owner policy of spec 10.5, with its pins of bootstrap commits); the hooks use `key` and `audit` |
| `skforge.py` | signs as a hardware security key would, with two test-only credentials derived from public labels (`sk-ed25519`, `sk-ecdsa`), for the policy fixtures of group Y: `skforge.py pub TYPE APPLICATION`, `skforge.py sign TYPE APPLICATION NAMESPACE FLAGS COUNTER < MESSAGE` |
| `keys/` | the test-only ed25519 keys `k-good`, `k-other` and `owner` (`NAME` and `NAME.pub`) and `owner.signers`, with their own `README.md` |
| `mergers/` | the merger scripts of group M |
| `golden/` | `check-record-2/`, the example files of the statement document, section 7, which `tests/test_golden_statement.sh` checks; `pass-record.json`, the statement that fixture D10 compares with, and its maker |
| `ERRATA.md`, `ERRATA.sha256` | the errata and their hash |

## Running it

Standalone, against any implementation (it needs bash, git, ssh-keygen, python3, timeout, setsid, and user, mount, pid and network namespaces for the sandboxed fixtures). Run it as a normal user: a caller of uid 0 is refused by every sandboxed run (spec 6.4), so as root only T24 (which needs uid 0) is meaningful, and C02 (which needs a normal user) skips.

    GATE_IMPL='sh /path/gate.sh' bash tests/conformance/check-record/run.sh [-j N] [--group C,D] [--only C05] [--list] [--selftest]

- `GATE_IMPL` is the command prefix; every fixture calls `$GATE_IMPL VERB ...` with the options of spec section 13 and nothing else. The harness removes `GATE_OTHER_IMPL` and the setup-only `GIT_CONFIG_GLOBAL` and `GIT_CONFIG_NOSYSTEM` from the environment of every call.
- `--group` takes group letters; without it every group runs, and a missing `groups/<letter>.sh` is an error (a full run never passes with a group absent). `--only` takes fixture ids. An empty selection exits 2.
- `--list` prints the selected ids, one per line, and needs no `GATE_IMPL`.
- `-j N` runs N fixtures at once (default 1). A fixture has 60 seconds (`CR_TIMEOUT`) and then 5 more (`CR_KILL_AFTER`).
- `GATE_NO_OVERLAY_ENV=NAME=VALUE` names the implementation's test-only switch that makes its overlay probe fail (qargi: `QARGI_GATE_TEST_NO_OVERLAY=1`). Fixture Z29 sets it for its own calls; without it Z29 skips, and the skip counts as a sandbox skip. Pass it to the fixtures with `CR_PASS_ENV=GATE_NO_OVERLAY_ENV`.
- `--selftest` checks the harness: two `mkrepo` runs give equal oids (sha1 and sha256), `digest.py` reproduces the worked digest of the statement document, `profile.py` reproduces the sha256 of `none`, `default`, the `build` example and the harness profile `fix` (an empty `expose` is not written, and a file holding `"expose":[]` is not canonical), `ERRATA.sha256` matches `ERRATA.md`, and the engine (the result line, the exit codes, the skips, the timeout, the hooks) is run on generated groups against a stub implementation. The hooks are also run against the real `verify-record.py` on a ledger of two signed records written by `record.py`, on a damaged record, on a broken ledger chain and on a root key with no trust set (this part needs `ssh-keygen`). It needs no `GATE_IMPL` and no group files, and uses throwaway keys when `keys/` holds none.

Inside qargi's suite, `bash tests/test_check_record_conformance.sh IMPL GROUP` runs one group:

- `IMPL=qargi` sets `GATE_IMPL="$repo/bin/qargi gate"` under a scratch `QARGI_HOME` (and a hermetic `HOME`, `QARGI_CONF`, `QARGI_STATE`), and `GATE_NO_OVERLAY_ENV=QARGI_GATE_TEST_NO_OVERLAY=1` passed to the fixtures through `CR_PASS_ENV`, so that Z29 runs.
- `IMPL=other` uses `GATE_OTHER_IMPL`, and prints a skip and exits 0 when it is unset.
- `GROUP` is a letter, a comma list, or `all`.
- It fails when bwrap's probe passes on the machine but a sandbox fixture was skipped (a skip for want of an overlay bind is accepted when the overlay probe fails).

## Output

One line per fixture, in completion order:

    ok ID
    skip ID: why
    not ok ID: why

After a `not ok` line come the last lines of the fixture's log, each starting with `# `. Other lines starting with `# ` are comments (the header, W17 withdrawn, the counts). The last line is `result: conformant`, `result: conformant without sandbox` or `result: not conformant (N)`; the exit is 0 for the first two, 1 for the third.

- P04, T19 and X05 are reported, never scored: their line reads `ok ID: not scored ...` whatever the fixture saw. W17 is withdrawn and not run.
- **Skips and the result.** `conformant without sandbox` means a fixture was skipped for want of the sandbox. It does not qualify an implementation to write records that CI accepts. A skip counts when:
  - the fixture called `skip_cap` (namespaces missing, overlay missing: `need_ns`, `need_overlay`, and the automatic skip of `gate` do this), or
  - the fixture is in group Z or T and called `skip`, or
  - the fixture uses a sandbox profile (every fixture does unless it called `fx_unsandboxed`) and called `skip`.

  Two pairs of skips never count (`skip_na`): C02 and T24, which skip by design for one kind of uid, and R25 and Z31, which need something of the machine that is not the sandbox (spec 15).
- The overlay skip line is `skip Z05: bwrap cannot overlay (probe: <stderr>)`. The probes are real runs of bwrap (or, with no bwrap, of `unshare`), never version strings. `CR_FORCE_NS=0|1` and `CR_FORCE_OVERLAY=0|1` override a probe.

## What a pass does not show

`result: conformant` from a run of the whole suite is necessary and not enough. A program conforms when it also follows every rule that the suite does not test. The suite calls the program from outside, as a normal user on one machine, so these rules have no fixture:

- **No mount of the host that a step can reach is read-write**, and a program that cannot make one read-only, or cannot tell, does not start the step (spec 6.4). Whether such a mount is left over depends on the kernel and on the sandbox tool of the machine: where the tool makes every mount read-only, a program without the check behaves in the same way. Look at the mounts below a recursive bind too, and at a mount that another one covers.
- **A process that cannot be ended** within a bounded time fails the step, and the next step does not start (spec 6.4). Every process that a normal user can make ends when it is killed.
- **What a crash or a full disk leaves**: records are written to a temporary name, synced, and put in place by a rename (spec 9.1). A fixture cannot stop the machine between two of these.
- **The machine of the check is found out by trial, never by a version number** (spec 6.4), and no shell joins the argument lists of git and ssh-keygen (spec 10.2). The result is the same until a machine differs.
- **What the caller of the verifier gives it**: the target, the checks file, the env, the owner signers file and the job come from the target branch or from a setting, and the commit that lands is the one that was judged (spec 11.4). The verifier sees only the values.
- **That the merger of a project moves the target only from the base** it is given (spec 12). The suite brings its own mergers.

The list names what matters most. It does not say that each other rule has a fixture for every case.

R25 needs `bwrap`, and Z31 a home directory that is not empty and lies outside the areas that are hidden anyway. Without them they are skipped, and such a skip does not count (spec 15). Z06 and Z30 need a directory that a step could see: the scratch directory, else the suite's own, else a scratch directory that `bwrap` mounts at an empty directory such as `/mnt`. Without one they are skipped, and that skip counts.

## Writing a fixture group

A group file `groups/x.sh` defines one function `fx_<ID>` per fixture of the group, and may define helper functions besides them. A helper's name starts with the group's letter in lower case and an underscore (`z_setup`, `m_merge`), so that it cannot clash with another group's helper or with the library's functions; the driver treats only the names that start with `fx_` and a letter and a digit as fixtures. The file is sourced to list the fixtures, so it holds function definitions and nothing else: nothing runs at load time (no command is called, nothing is printed), and a file that prints anything is an error. A fixture function whose name does not match `fx_[A-Z][0-9][0-9][a-z]?`, or whose letter is not the file's, is an error. `run.sh --list --group X` must print the group's ids and nothing else (the fixture tasks check the count). Shell files pass `shellcheck -x -S warning`; start a group file with `# shellcheck shell=bash source=../lib.sh` so that the variables of the library are known.

Each fixture runs in a fresh bash, the leader of its own session (what it leaves running is killed when it ends), with `set -u` and no `set -e`, and its working directory is `$W`.

### The isolation of one fixture

Made by `fx_init` before the fixture runs; `FX` is the scratch directory (`mktemp -d`), removed afterwards.

- The environment is empty but `PATH`, `LC_ALL=C`, `LANG=C`, `TZ=UTC`, `TERM`, `GATE_IMPL`, every `CR_*` variable and the names in `CR_PASS_ENV`.
- `HOME=$FX/home`, holding `secret.txt` (`$FIX_SECRET`); `TMPDIR=$FX`; `XDG_RUNTIME_DIR=$FX/xdg` (mode 0700); `GIT_CONFIG_GLOBAL=$FX/gitconfig` (`user.name` and `user.email` only) and `GIT_CONFIG_NOSYSTEM=1`. These two are for the setup's own git calls and are removed from the environment of the implementation's calls.
- The 16 `FIX_*` variables, exported: `FIX_CACHE` (a directory holding `old`), `FIX_GID`, `FIX_GONE` (an existing directory), `FIX_HARNESS_PID` (the fixture shell's pid), `FIX_HOME`, `FIX_KEY`, `FIX_LEDGER`, `FIX_PORT` (a free TCP port at start), `FIX_PROFILES`, `FIX_REPO`, `FIX_SECRET`, `FIX_SOCK` (`$XDG_RUNTIME_DIR/agent.sock`, not created), `FIX_T1` to `FIX_T3` (names under `/tmp`, `/var/tmp` and `/dev/shm`, not created: make them and `fx_track` them), `FIX_UID`.
- Variables of the library (not exported): `FX`, `W` (the working directory), `REPO` (`$FX/r`), `L` and `L2` (two ledgers, not created), `P` (the profiles directory, holding `fix.json`), `PR` (the private root, an empty directory), `KEY` and `KEY2` (the test keys `k-good` and `k-other` copied to `$FX/keys` at mode 0600), `REM` (`$FX/rem.git`).
- The test keys come from `$CR_KEYS` (default `keys/` here): `k-good`, `k-good.pub`, `k-other`, `k-other.pub`, the principals `qargi-00000000000000a1` and `qargi-00000000000000b2`. The directory also holds `owner`, `owner.pub` and `owner.signers` (the bootstrap rule of group Y); `fx_init` copies only `k-good` and `k-other`. The security-key credentials of the policy fixtures Y09 to Y28 are not files: `skforge.py` derives them.

### Repositories

`mkfixrepo [sha1|sha256]` (that is `mkrepo "$REPO"`) makes the real repository, with the fixed dates (`2026-01-01T00:00:00Z`) and fixed identities, so the oids are the same on every machine for one object format. Objects stay loose.

- `B0`, the base: `.gitignore` (`build/`, `out.txt`, `*.tmp`), `tracked.txt` and the trust set `.check-record/{allowed_signers,sandbox_profiles,envs}` (`k-good`; `none`, `default` and `fix` with their spec sha256 values; the envs `none` and `abc123def456`).
- `S1`, the subject, a child of `B0` that adds `s1.txt`. `main` points at `S1` and the working tree is checked out. `TREE_B0` and `TREE_S1` are the trees. There is no other ref.
- `mkbk` adds `BK` (a child of `B0` whose `allowed_signers` also lists `k-other`) and `SK` (a child of `BK` that adds `sk.txt`) for the tree-chain fixtures O15 to O23. No ref is made for them.
- `mkz` writes the profiles of group Z (`tool`, `cache-ro`, `cache-ov`, `net-host`, `envp`, `path`, `gone`) to `$P`, makes `$HOME/tool/t.sh`, and adds `BZ` (a child of `B0` that lists them) and `SZ` (a child of `BZ`). Their oids hold scratch paths, so no golden file may hold them. A profile that asks for the host network is refused, so `net-host` (network `host`) exists only for Z15, which expects that refusal; a fixture writes a profile with an `expose` list by `profile ID --expose PATH`. Every one of these profiles passes the 16 `FIX_*` names, except `envp`: a profile may pass 16 names at most (spec 6.4), so `envp` passes `Y`, `Z` and 14 `FIX_*` names (not `FIX_T2` and `FIX_T3`).
- `mkremote` makes `$REM`, a bare repository with `refs/heads/main` at `S1` and the tag `t0` at `B0`.
- `mkc REPO PARENT|- MESSAGE [PATH=CONTENT]...` makes a commit (printing its oid) on the tree of `PARENT` with the files set (`CONTENT` goes through `printf %b`; `PATH=-` removes); with no files it makes another commit with the same tree. `mkct REPO TREE MESSAGE [PARENT...]` makes a commit with a given tree and parents (a merge, a root commit). Neither touches a ref, the index or the working tree. `cr_git ARGS` is git with the fixed identity and dates, for any other commit whose oid matters. `treeof REV` is a commit's tree.

### Calling the implementation

- `gate VERB ARGS...` calls `$GATE_IMPL VERB` with the standard options of the fixture added for each ARGS does not name: `run` and `merge` get `--repo $REPO --ledger $L --key $KEY --profiles $P --private-root $PR --sandbox fix`; `check` gets `--repo --ledger --private-root`; `gc-subjects` gets `--repo --ledger`. Everything else (`--commit`, `--checks`, `--pin`, `--env`, `--remote`, `--trust`, `--into`, `--from`, `-- MERGER...`) is given by the fixture. `--sandbox none` and `--sandbox default` replace `fix`; `--ledger "$L2" --key "$KEY2"` is the second principal.
- `gate_raw ARGS...` calls it with exactly ARGS (group X, the usage errors).
- After either: `RC`, `OUT` and `ERR` (files), `STATUS` (the last stdout line), `WORD`, `ST_TREE`, `ST_BASE`, `ST_DIGEST`, `ST_ENV` (its fields), and `GC_REMOVED` and `GC_KEPT` for gc-subjects. The call returns `RC`.
- `gate_bg NAME VERB ARGS...` starts a call in the background (`BG_PID` is its process, for "kill -9 the gate only") and `gate_wait NAME` waits for it and loads the same variables. Call them from the fixture's own shell, not from a subshell.
- A run or merge under a sandboxed profile skips the fixture as a capability skip on a host without namespaces (`need_ns`), so a fixture does not repeat that. A fixture that tests the refusal itself (T19) uses `gate_raw`.
- `mkchecks CONTENT [FILE]` writes a checks file (`printf %b`) to `$W/checks` and sets `CHECKS`. `digest CHECKS [PIN...]`, `keydir TREE BASE DIGEST ENV [LEDGER]`, `profile ID [OPTIONS]` (see `profile.py`; it writes `$P/ID.json` and prints the sha256), `sha256_file`, `sha256_str`.
- `ledger_files [LEDGER]` lists the record names (ignoring `lock`, `*.log`, `append.lock`, `HEAD` and dotfiles); `snap_ledger` and `expect_ledger_unchanged` check "no ledger change" over every entry of the ledger, an absent ledger included. `jget FILE POINTER` reads a field of a JSON file by JSON pointer (a string raw, other values as JSON, `null` as `null`); `is_canonical FILE`.
- **Records.** A record is an envelope, so neither `jget` nor `sha256_file` is right for one. `rget FILE POINTER` reads a field of its predicate, `rcommit FILE` prints the subject commit, and `rhash FILE` the hash that the links between records name. `redit FILE CODE` changes the statement and signs it again; `rdamage KIND FILE` makes a file of it that is no record. `plant_forged` and `plant_ref` put records or other files into a record ref of `$REM`.
- **CI.** `cr_ci_fetch CI-REPO` fetches the record refs of both versions from `$REM`. `cr_ci CI-REPO COMMIT OPTION...` calls the `ci` mode and gives it the ids that these refs have on `$REM`.
- `listener_start NAME tcp|unix ADDRESS`, `listener_count NAME`, `listener_stop NAME`: a listener that counts and closes connections (`127.0.0.1:$FIX_PORT`, or the fake agent socket). `wait_for PATH [SECONDS]`, `wait_until SECONDS CMD...`, `alive STRING` (a process whose command line holds the string, on the whole host: `cr_dur SECONDS` gives a duration for `sleep` that no other process has). `fx_track PATH` removes a path outside the scratch directory (the `FIX_T*` files) when the fixture ends.

### Ending a fixture

- Return 0: `ok`. A non-zero return status is `not ok`, so end the function on a check that cannot fail, or `return 0`.
- `fail WHY`: `not ok`; ends the fixture at once, also when called inside `$(...)`.
- `skip WHY`, `skip_cap WHY`, `skip_na WHY`: `skip`, with the three classes described under "Skips and the result". `need_cmds CMD...` skips when a tool is missing; `need_ns` and `need_overlay` are capability skips. `is_root` tests the uid.
- `fx_unsandboxed`: call it first in a fixture that never runs a step under a sandbox profile (every call `--sandbox none`, or no run at all), so that a plain skip in it does not count.
- `unscored WHY`: the observation of P04, T19 and X05.
- Assertions, each ending in `fail` with a message that names the last call's stderr: `expect_rc N`, `expect_word W`, `expect_status N WORD` (WORD `-` means no status line), `expect_eq ACTUAL WANTED LABEL`, `expect_file PATH`, `expect_no_file PATH`.

### The hooks after a fixture

After a fixture that returned ok, the library passes every key directory of `$L` and `$L2` that holds a `*.json` file through the reference verifier in `key` mode, and runs the ledger audit (`audit`) on each ledger. A fixture is `not ok` when the verifier exits 2 (a usage error, or a trust set that is missing or invalid: the hook could not check, which is never a pass), when it prints no `verdict WORD` line, when the verdict is `invalid`, and when its exit status is 1 (an invalid record, an unexpected name or a repeated seq, whatever the verdict). The audit must exit 0 and print `audit intact N`. The hooks do not run for group V, and the audit does not run for N06 and N08 (they damage records on purpose). A fixture that plants or damages records calls `nohook [all|key|audit]`; `FX_TRUST` names a `--trust` directory to pass on (K05, S12; a root key, which has no base commit, needs it). `CR_NO_HOOKS=1` turns them off. A missing `verify-record.py` skips them with a note on stderr.

The command line of `verify-record.py` that `lib.sh` uses (one place: `cr_verify`, `cr_hook_keys` and `cr_hook_audit`; change it there if the verifier takes other options):

    verify-record.py key --ledger DIR --tree T --base B|root --digest D --env E --repo DIR [--trust DIR]
    verify-record.py audit DIR

`key` reads the trust set from commit `B` of `--repo` (or from `--trust`), checks every record of the key directory `DIR/check-record-2/T/B/D/E` (spec 11.1) and prints one line per record (`ok NAME` or `invalid NAME: why`), one per unexpected name or repeated seq, then `verdict WORD` with the verdict of spec 11.2 (`pass`, `fail`, `none`, `busy` or `invalid`). The hook reads that line, not the last line of the output. The exit status is 0 when the directory holds no invalid record, unexpected name or repeated seq, 1 when it does, 2 for a usage or trust error. The hooks pass neither `--require-objects` (a subject commit that is not in `--repo` is not checked) nor `--checks`. The `ci` mode requires `--target`, `--require-objects`, `--env`, `--record-ref` and `--old-record-ref` (the ids of the two refs on the server, or `none`), and `--checks` or `--digest` (spec 11.4). It exits 2 without one of them, and names it. Group Y also calls `bootstrap --repo R --commit C --target T --owner-signers FILE` (spec 10.4; `--target` is required) and, in Y08 to Y24, `bootstrap ... --policy qargi-owner --principal P --application A` (spec 10.5: one fixed principal, the three owner key types with touch and PIN for a security key, the strict grammar of the owner signers file; a refusal reads `bootstrap rejected: item 3: policy qargi-owner: CODE: why`) and, in Y25 to Y28, the same with `--pins FILE` (full commit ids the owner pinned, one per line; a pinned commit meets item 3 by its id and is accepted as `bootstrap accepted pinned=C policy=qargi-owner pins=sha256:...`). `audit` prints `audit intact N` and exits 0 when the ledger is intact (spec 11.5), or prints `broken: why` lines and `audit broken N` and exits 1.
