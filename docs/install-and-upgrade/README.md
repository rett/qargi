# Install and upgrade

Installing qargi, keeping it current, binding a project to a cloud profile, and moving what qargi keeps about you between machines.

- [Install](#install): the installer, where the data lives, running a branch checkout
- [Upgrading the installed tool](#upgrading-the-installed-tool)
- [Cloud (ant) profiles per project](#cloud-ant-profiles-per-project)
- [Export and import](#export-and-import)

## Install

qargi needs Linux and these tools:

| Tool | What needs it |
|---|---|
| bash, GNU coreutils (including `timeout`) and findutils | the command itself |
| git 2.36 or newer | everything; the secret scan reads a merge commit as its remerge diff |
| jq | the JSON records, the installer's included |
| python3 3.11 or newer | the command and the installer |
| `flock` | the locks |
| `cmp` (diffutils) | `qargi review apply` |
| `ssh-keygen` | the marshal's and the gate's signed records |
| `ssh` | only a whole-suite run on another host, `qargi feature verify --on` |
| `gitleaks` 8.27.0 or newer | the secret scanner of `qargi secret-scan`: without it the scan fails, never passes or skips ([below](#gitleaks)) |
| `bwrap` | the step sandbox of `qargi gate`, the member sandbox, and `qargi try` |

qargi uses GNU options throughout and nothing checks the platform before a verb runs, so another system is not supported. `make doctor` checks the tools of a checkout.

Choose one installation level. For a Claude Code lead, install user skills in `~/.claude/skills`:

```sh
./install.sh --user
```

For a Codex lead, install user skills in `~/.codex/skills`:

```sh
./install.sh --user --runtime codex
```

Either user installation also installs the command in `~/.local/bin`. The two install side by side, from one tool: installing one runtime leaves the skills of the other as they are, and the command, the manual page and the completions are shared. `./install.sh --user` without `--runtime` refreshes every runtime already installed, so it is the line to run after `git pull`; `--runtime NAME` narrows a run to that runtime. A first install without `--runtime` takes every shipped local runtime whose program (`claude`, `codex`) is on PATH. With none on PATH it installs the command, the manual page and the completions alone; a later bare run, `qargi upgrade` included, keeps it so, and `--runtime NAME` adds the skills. (`--project` without `--runtime` installs `claude-code` when none is installed there.)

`--dry-run`, with `--user` or `--project DIR`, prints one `would write PATH` or `would remove PATH` line for every path the run with the same options would change, and writes nothing. The compiled copies of qargi's Python files are one line with their number and directories; `--verbose` lists each. `--help` says what each option does. Both a dry run and a real one of `--user` name the tools this machine lacks and, for Arch, Debian or Ubuntu and Fedora, the one line that installs their packages; the installer prints that line and never runs it. Where `gitleaks` is missing or too old and the distribution's package will not do, it prints the lines that fetch a release ([below](#gitleaks)). Without `python3` 3.11, `flock` or `jq` (`git` too for `--project`) an install stops before it writes anything and names everything that is missing, not only that tool. It also sets up the sandbox once and says when this machine does not allow it ([below](#when-the-sandbox-cannot-be-set-up)); that stops no install. The last line, `next:`, says what to type next: with something missing it is this installer again. When `~/.local/bin` is not on `PATH`, a `--user` install prints the line that adds it. `--verbose` also names each part installed, the recorded runtimes, the notes for your shell and the tools found. The tool's `bin/` also holds `qargi-sign-check`, the owner's check on a signing machine ([the laptop page](../flow/owner-signing-laptop.md)); it is shipped with the tool and copied by `--copy`, but never linked onto `PATH`: the owner takes a copy from a verified release tag. Alternatively, install skills for one repository only, choosing the lead's runtime (`claude-code` is the default):

```sh
./install.sh --project /path/to/repo
```

For a Codex lead, use `./install.sh --project /path/to/repo --runtime codex`. Project installation does not install the command. For a project whose runtime supports member definitions, add a worker and a read-only reviewer:

```sh
qargi agent add worker --project P
qargi agent add reviewer --project P
```

qargi needs Python 3.11 or later (the standard library reads the TOML files some runtimes keep their settings in). The secret scan needs git 2.36 or later (it reads a merge commit as its remerge diff, `git log --diff-merges=remerge`; with an older git every scan of commits fails, and `qargi doctor` and `make doctor` fail) and `gitleaks` 8.27.0 or newer ([below](#gitleaks)): without it the scan counts as a failed check, never as a pass or a skip. `qargi gate` also needs `bwrap` (bubblewrap), which runs its steps in a sandbox: `make bootstrap` installs it with the other tools of a checkout, and an installation by hand takes the package `bubblewrap` from the system. Without it, or where the kernel does not let a user make namespaces, the gate refuses every sandbox profile (exit 2) and only the profile `none`, which runs unsandboxed and which CI never accepts, is left; `qargi doctor` and `make doctor` say which ([The exact-tree gate](../flow/gate.md#steps-and-the-sandbox)). The `agent add` lines need a project whose `models.provider.local` is set (see [Providers and runtimes](../members-and-providers/providers.md)) and a runtime that keeps member files: a project on `codex` has none, and its members run with `qargi local run`.

For a Codex lead, install with `./install.sh --user --runtime codex`: the skills go to `~/.codex/skills`, where Codex finds a user's skills (with its default `CODEX_HOME`), and the command to `~/.local/bin` as before. The setup, what a Codex session sees of the skills and what is not verified are in [Codex as lead and as member](../members-and-providers/codex.md#codex-as-the-lead).

Both link to this checkout, so `git pull` updates them; add `--copy` for real
files (the whole tool is copied to `~/.local/share/qargi` for `--user`),
`--uninstall` to remove. The install records every path it wrote (links, copied
files, the directories it had to create) before it writes it, in manifests under
`install.d/` beside `install.json` in `~/.qargi/config`: `runtime-NAME.manifest` for the skills of a runtime,
`shared.manifest` for the command, the manual page, the completions and the `--copy` tool, and `project-N-NAME.manifest` for the skills of a
runtime in one project. `--uninstall` removes exactly what they list, copies included, and the compiled copies of qargi's Python files that an install wrote into the clone, and
nothing else, and the last uninstall names what stays: a file of yours inside a copied skill is kept, and so is `~/.qargi`,
unless the install made its `config` directory and nothing else is left in it.
The compiled copies (`.pyc`) are listed in `install.d/.compiled`, each with its digest. They go with the last record, and only those that an install made where no such file was, and that are still what it wrote or were compiled again from the same source.
A manifest is text, its fields separated by tabs. The header is `#qargi-manifest`, `2` and `KEY=VALUE` fields; every other line is one path: `L` a link with its target (removed only while it still has that target),
`C` the root of a copy, `f` a file in it with its digest (`sha256:HEX`) and `d` a directory in it, `P` a directory the install had to make and `c` the configuration directory or a parent of it (both removed only when empty).
A copied file that you changed is kept too, with its directory, and named: the record holds the digest of each copied file (one written by an older version has none; the uninstall then compares with the tool copy and with the files of the qargi you run it from, and a file that it cannot compare or that differs from the latter is saved as below and then removed).
A refresh with `--copy`, and `--force`, replace such a file, but first save your version in `~/.qargi/state/install-kept/DATE-PID/` below its whole path and print where it is (the directory on standard error as soon as the copies are there, before anything is replaced); when it cannot be saved, nothing is replaced or removed and the run ends with an error.
The configuration directory, the state directory and `install-kept` must not lie inside what a run replaces or removes, such as the tool copy in `~/.local/share/qargi`: such a run is refused with nothing changed. Move the directory out of there and set `QARGI_CONF`, `QARGI_STATE` or `QARGI_HOME` to its new place.
An older qargi refuses a record that holds digests, with nothing changed. Before you go back to one, uninstall a `--copy` install with this version, then install with the older one.
Every line of a manifest is checked when it is read, and one bad line stops the run with nothing changed. A run holds `install.lock`
(beside `install.d/`) while it reads or changes the records, so a second run waits briefly and then refuses.
Without a manifest `--uninstall` removes nothing and says so (exit status 1),
with or without `--force`. An existing real file or directory, or a link no install recorded, is never replaced without `--force`; a link
that already points where the install would point it is left as it is. The
skills directories come from the definition of the runtime whose session loads the
skills (`--runtime NAME`, default `claude-code`: `~/.claude/skills`); a runtime
with none is refused, and one skills directory belongs to one runtime. The command is
always user-level.

`./install.sh --user --uninstall --runtime NAME` removes the skills of one runtime; the command, the manual page, the completions, `install.json` and
`install.d/` go with the last runtime. `./install.sh --user --uninstall` alone removes every installed runtime and lists them first. A runtime whose definition has gone is skipped with a note when refreshing, and can still be uninstalled.
The runtimes come from one tool, all linked or all copied: `--runtime NAME` from another tool or in the other mode is refused while another runtime is installed
(`./install.sh --user [--copy]` without `--runtime` moves them all), and a `--user --copy` run copies every installed runtime again, since it rewrites the tool copy they come from.
A project takes both runtimes too (`--project DIR --runtime NAME`), each hidden through the repository's local exclude file and removed on its own.
Installs made by qargi 0.3.1 or earlier kept one `install.manifest` (and a `project-N.manifest` per project) in `~/.qargi/config`; `install.sh` no longer reads or removes them, and installing or uninstalling with one beside `install.d/` behaves as without it. A host that has only those records runs the 0.3.2 installer once before upgrading further, or installs again with `--force`; once `install.d/` holds the records, remove the old files by hand. A link the install recorded that you replaced with a file or a directory is refused with nothing changed: move it aside and install again, or use `--force` to replace it. `install.sh` also refuses an `install.lock` that is a link or not a regular file, without opening it and with nothing changed: move it aside and run again. A member cannot run the tool's own `install.sh` or `lib/install_record.py` (the engine `install.sh` runs), in any use, and the guard protects the records; the copies in a clone or a project stay the member's. The instance
registry, session tracker and profiles are per user, under `~/.qargi/config` and
`~/.qargi/state` (`QARGI_HOME` replaces `~/.qargi`), whichever level installs the skills. Repository rules for
agents go in a profile under `~/.qargi/config/profiles/`, also
outside the repository: nothing qargi related is added to a project's
committed files. `qargi project profile check [NAME] [--profile FILE]` reads the
profile and changes nothing: it exits 1 while the profile still carries the shipped
example's title and "Copy to" line (`project validate` warns of the same), and warns
of a gate command in its Gates section that the repository's `CLAUDE.md`,
`AGENTS.md` and `Makefile` targets do not know. `--project` installs are hidden from git through the
repository's local `.git/info/exclude`.

Installing also adds the baseline packs that ship with qargi (`packs/`) to your pack library, without linking any of them (see [Baseline packs](../skills-tools-and-memory/local-session.md#baseline-packs)).

### When the sandbox cannot be set up

qargi runs what an agent wrote, and the check of each task, in a sandbox: a closed-off view of the system with no network and without your files. It makes the sandbox with bubblewrap (the program `bwrap`) and with **user namespaces**, the feature of Linux that lets a program have such a view of its own. It needs no root. Some systems do not let an ordinary user make namespaces. There `qargi try` stops before it makes anything, and no task can be checked or merged, since qargi never leaves the sandbox out. What only reads or plans works. The installer, `qargi setup` and `qargi try` name the cause they find, and `python3 lib/sandbox_help.py` in the clone asks again at any time: it prints nothing once the sandbox works.

| What the message names | What to do |
|---|---|
| bwrap is not installed | Install the package `bubblewrap`. qargi looks for `bwrap` in `/usr/bin` and `/bin` only; `QARGI_BWRAP` names another place |
| bubblewrap is too old | Use 0.8.0 or newer. With an older one than 0.13, or Linux before 5.12, some mounts of a system cannot be made read-only, and the message then says that one `is mounted read-write` |
| a container | Most containers hide a part of `/proc`, so no new one can be mounted inside. For podman, start the container with `--security-opt unmask=/proc/*`; that was enough for rootless podman. Other container programs need the same, and some forbid namespaces as well. Or use qargi outside of the container |
| `kernel.apparmor_restrict_unprivileged_userns` is 1 | AppArmor lets only the programs it has a rule for make namespaces. On Ubuntu 24.04, load Ubuntu's own rule for bwrap ([below](#ubuntu-2404)). On another system, its documentation says how to add such a rule |
| `kernel.unprivileged_userns_clone` is 0 | `sudo sysctl -w kernel.unprivileged_userns_clone=1` |
| `user.max_user_namespaces` is 0 | `sudo sysctl -w user.max_user_namespaces=15000` |

A setting changed with `sysctl -w` holds until the machine starts again. To keep it, write it as a line `NAME = VALUE` into a file such as `/etc/sysctl.d/60-namespaces.conf`. Such a setting was made to protect the system: on a machine that others look after, ask them first. In a container the settings are those of the machine it runs on.

#### Ubuntu 24.04

Ubuntu 24.04 has a rule (an AppArmor profile) that lets bwrap make namespaces, and does not load it. These lines take that one file out of Ubuntu's package `apparmor-profiles` and load it, also for later starts of the machine. qargi prints them and never runs them, since they need `sudo`:

```sh
d=$(mktemp -d) && (cd "$d" && apt-get download apparmor-profiles)
dpkg-deb --fsys-tarfile "$d"/apparmor-profiles_*.deb | tar -xO ./usr/share/apparmor/extra-profiles/bwrap-userns-restrict | sudo tee /etc/apparmor.d/bwrap-userns-restrict >/dev/null
sudo apparmor_parser -r /etc/apparmor.d/bwrap-userns-restrict
```

What it opens: `/usr/bin/bwrap` may make namespaces, for every user of the machine. What runs under bwrap gets no further ones, so a program that makes namespaces inside of bwrap no longer can. All other programs stay as limited as before. The copied file gets no updates from the package. To undo it:

```sh
sudo apparmor_parser -R /etc/apparmor.d/bwrap-userns-restrict && sudo rm /etc/apparmor.d/bwrap-userns-restrict
```

This was tested on the server images of Ubuntu 24.04, 26.04 and 26.10. The two newer ones load the rule themselves, so the sandbox works there although the setting is 1. Desktop images and systems made from Ubuntu were not tested.

### gitleaks

The secret scan needs `gitleaks` 8.27.0 or newer. Older releases either lack what the scan calls or pass over some files without an error, so qargi treats them as missing: the scan fails. A build that does not tell its version is accepted when it has the `dir --max-archive-depth` option.

The packages of Arch and Fedora are new enough; `make bootstrap` installs them. The packages of Debian and Ubuntu are not (Debian 13 and Ubuntu 24.04 and 26.04 ship 8.16.0), so there the installer, `qargi doctor` and `make bootstrap` print lines that download the release the continuous integration of qargi uses, check its SHA-256 and unpack the program into `~/.local/bin`, without root. qargi downloads nothing itself. `python3 lib/gitleaks.py lines` in the clone prints the same lines at any time.

### Where the data lives

Everything qargi keeps about you is under `~/.qargi`: `config/` (projects, instances, profiles, the pack library of skills, tools and provider packs, credentials, `install.json`, the `install.d/` records) and `state/` (the session tracker, the audit log, runs, backups, the renders under `render/`, the provider verification records). `QARGI_HOME` replaces the root; `QARGI_CONF` and `QARGI_STATE` name either directory and win over it. `XDG_CONFIG_HOME` and `XDG_STATE_HOME` are not used (the `ant` CLI keeps its login there).

### Running a branch checkout

`install.sh --user` records the tool it installed in `~/.qargi/config/install.json`. A checkout run from anywhere else, for example `bin/qargi` in a worktree, is then a dev run: it keeps its data in `<checkout>/.qargi` (ignored by git), prints `qargi: dev run from ...; data in ...` on stderr once per command, and never touches your live projects, credentials or audit log. The installed copy (for example `/opt/qargi`) is for confirming committed work and managing live projects, and never writes into its own directory. Without `install.json` a checkout behaves as the installed one. To point a dev run at live data on purpose set `QARGI_HOME=~/.qargi`; any explicit `QARGI_HOME`, `QARGI_CONF` or `QARGI_STATE` overrides the sandbox. Members call `qargi __guard` and the hooks from `PATH`, which is the installed copy: put `<checkout>/bin` first on `PATH` to test a branch's guard or hooks.

## Checking the host

`qargi doctor [PROJECT]` checks the host for what makes qargi fail quietly and changes nothing (a member may run it, except with `--stored`). It prints one line per check, `ok|warn|fail|unknown|expected  name: detail`, and under a warning or a failure the lines that say what you can do; it never runs a fix. `expected` is a limit of the host that is known and accepted, so it is no warning and `--strict` does not fail on it. The exit status is 0, or 1 with `--strict` when a check warns, and 1 whatever the options when a check qargi requires cannot pass (`fail`: `git` or `gitleaks`); `--json` prints the checks as one object. The checks, in the order they print:

- `remove-ipc`: logind removes a user's IPC objects, among them what lives in `/dev/shm`, when the user's last session ends, unless `RemoveIPC=no` is set or the user lingers. The check reads `RemoveIPC` with `busctl` and the linger with `loginctl` (`QARGI_BUSCTL` and `QARGI_LOGINCTL` name other programs); with `RemoveIPC` on and no linger it warns and prints the drop-in `/etc/systemd/logind.conf.d/remove-ipc.conf` (`[Login]`, `RemoveIPC=no`, then `sudo systemctl reload systemd-logind`) or `loginctl enable-linger USER`. Without systemd, logind or those tools it says `unknown`.
- `guard`: `qargi` is on `PATH` and `qargi __guard`, the hook command of a member, answers as the guard does.
- `answers`: the stored answers of the project pass `qargi project validate`. A warning lists up to 10 problems; it is never a failure. `unknown` without a project, as for the next two.
- `members`: no member of the project is missing, stale or edited (the states of `qargi agent list`); a warning gives the `qargi agent refresh` line of each one that is.
- `instances`: no cloud instance of the project has an older prompt than the one rendered now (`prompt STALE` in `qargi instances list`). It compares with the hash recorded at the last refresh and never asks the cloud; an instance with no recorded hash, or whose prompt cannot be rendered now (`prompt not compared` in the list), is `unknown`, as not checked.
- `user-agents`: a user-level agent file of a runtime that keeps agent files that bears the name of a registered member, which qargi's old flat registry left behind: the runtime may load it in a session with no project agents (a git worktree). It says whether the file differs from the member file of each project that holds the member, and the two ways out (back it up and refresh it from the member file, or move it aside); `unknown` when no member is recorded. `qargi agent list` prints the same lines.
- `shm`: the free space under `/dev/shm` (`QARGI_RUN_TMP` moves it) and the orphaned `qargi-run.XXXXXX` directories there, the listing that `qargi local clean --orphans` prints; it warns on an orphan or on less than 10% free (`QARGI_DOCTOR_MIN_FREE` moves the limit, in percent).
- `tools`: `flock` (util-linux; the locks of the finishing verbs and the ref journal), `timeout` (coreutils; the bound on a question put to a remote) and `cmp` (diffutils; `qargi review apply`) are on `PATH`; a missing one warns, names the package that has it.
- `git`: `git` is on `PATH` and at least 2.36, the first git with `git log --diff-merges=remerge`, which the secret scan reads a merge commit with; its version is printed. A missing one, an older one and one whose version cannot be read are `fail` and `qargi doctor` exits 1, since with an older git every scan of commits fails; the line says how to get a newer one. `make doctor` prints `fail: git VERSION is older than 2.36` and exits non-zero.
- `gitleaks`: `gitleaks`, the secret scanner, is on `PATH` and 8.27.0 or newer ([gitleaks](#gitleaks)), and its version is printed. Some builds print `version is set by build process` for `gitleaks version`; such a one passes only when it has `dir --max-archive-depth`, and the line then gives the version of the package from `pacman`, `dpkg-query` or `rpm`, or `present, version unknown`. A missing or too old one is `fail` and `qargi doctor` exits 1 with or without `--strict`; the line says how to get one. It is never a warning or `expected`, because a scan that cannot run counts as a failed check. `make doctor` prints `missing: gitleaks is not installed` or `fail: ...` and exits non-zero.
- `owner-sk`: whether the `ssh-keygen` that verifies the owner's signatures (the first of `/usr/bin/ssh-keygen` and `/bin/ssh-keygen`, owned by root, never one from `PATH`) verifies a security-key signature, with its OpenSSH version. It is found by probe, never by version number: the check verifies one fixed `sk-ssh-ed25519` and one fixed `sk-ecdsa-sha2-nistp256` signature (OpenSSH 8.2 or newer does). `ok` when both verify; `expected` when one does not, since an owner key of that type is then refused (see [Owner keys](../flow/owner-keys.md)); `warn` for an `ssh-keygen` that is not root's, and `unknown` without one. `make doctor` prints the same as one line, `ok: ssh-keygen VERSION verifies an sk-ssh-ed25519 and an sk-ecdsa signature (...)` or `expected: ...`, and never fails on it.
- `bwrap`: `bwrap` (bubblewrap), which the step sandbox of `qargi gate` runs on, is in `/usr/bin` or `/bin` (`QARGI_BWRAP` names another), as the gate looks for it, and its version is printed. A missing one warns, with the package and the way to name one that is elsewhere on `PATH`.
- `sandbox`: whether the step sandbox can be set up here, found by a real probe and never by a version number: bwrap starts the in-namespace helper in the user, mount, pid, net and ipc namespaces of the profile `default`, and the helper checks from inside that it holds no capability, has `no_new_privs`, maps only the caller's own ids, sees loopback only and has no read-write mount outside the writable parts that a path or a held file leads to (see [Steps and the sandbox](../flow/gate.md#steps-and-the-sandbox)). `expected` when it cannot (unprivileged user namespaces restricted by AppArmor, for example, with the kernel setting named): `qargi gate` then refuses every profile but `none`. `unknown` without bwrap.
- `task-check`: with a project, whether its [task checks](../flow/task-check.md) can run here: the sandbox profile that `task_check.sandbox` names is the approved one, its paths exist and bwrap sets it up. `fail` (exit 1) when not, since then no task branch can be merged.
- `sandbox-overlay`: whether bwrap can overlay here, by a real overlay bind in a temporary directory that is removed again. `expected` when it cannot: `qargi gate` then refuses a profile with an overlay bind and does not bind the path in another way. `unknown` when the sandbox cannot be set up.
- `member-sandbox`, `member-sandbox-checkouts` (only when a registered checkout is a problem), `member-sandbox-nested`, `member-sandbox-leaks`, `lead-sandbox` and one `isolation` row for each local runtime of the project: whether a member can be sandboxed here ([the local member sandbox](../members-and-providers/member-sandbox.md)).
- `install`: the install records agree with the disk: it says `ok` when they do, and warns of an `install.manifest` (or `project-N.manifest`) of 0.3.1 or earlier still present (no longer read; it can be removed by hand after checking that `install.d/` holds the records), of a recorded link that is missing or points elsewhere, and of a recorded version that differs from the tool's.
- `window-source`: where the context-window table of the project's runtime comes from (its definition, or the answer `lead.context_window`) and whether each model id the project's roles name is in it, and the model of the lead's own session (the last turn of its transcript, read only) unless the answer is set; the line says that the table gives the API's window, which the runtime may cap lower on some plans, and that the answer overrides it; an id that is not in the table (the shipped one names the Claude families and generations of the Anthropic models overview of 2026-11-17 and, for 5.6, its model configuration page of 2026-12-22; a newer generation is not in it) warns, since its window is only assumed, while a lead model that cannot be determined (no transcript, no counted turn, no model id) is not a warning.
- `verify-environment`: the project answer `verify.environment` is off, or on with what the host needs: the cpu part runs the suite in a transient scope, which takes `systemd-run` from systemd 254 or newer, so a missing or older one warns with the refusal code a verify would give (`unknown` without a project). It also warns when the answers differ from the declaration qargi last accepted, when the declaration is invalid, and when the file of accepted declarations cannot be read. It reads only and makes no scope; see [verify.environment](../reference/verify-environment.md).
- `project-env`: the last `qargi env check` recorded for the project, its verdict and time (`ok` for `ENV OK`, a warning for anything else; `unknown` without a project or when none was recorded). It reads that record only and never runs the project's own doctor; `qargi env check` does.
- `client-version`: one row for each runtime whose definition pins the client version it was qualified with: whether the client that a run would start prints that version. A warning for another one, `unknown` when it cannot be told; it is shown only and stops no run ([providers and runtimes](../members-and-providers/providers.md)).

`qargi doctor --stored` prints the rows `answers`, `members` and `instances` of every stored project, and nothing of the host. It takes no project and no `--managed`, asks no network, and changes nothing; with `--json` each check has a `project` key and the document has `"stored": true`. One more line, `unknown`, names the projects that have members or instances and no stored answers. It is the lead's: in a member's run it is refused. `qargi upgrade` ends with it.

These three rows say `ok` only when the command they ask has answered and its answer accounts for every recorded name. Everything else is `unknown` with the reason, and a name that is not valid is said to be that and is never put in a command.

## Upgrading the installed tool

`qargi upgrade --branch develop` fetches that branch of the installed checkout's origin (for example `/opt/qargi`), shows what would change (the two commits, the version, how many commits are new with the newest 30 of them, how many are left behind, the files, the runtimes recorded for the install) and prints a plan token; `qargi upgrade --branch develop --plan TOKEN --approved "..."` applies exactly that (fast-forward only on the current branch, `--tag T` for a tag), re-runs `install.sh --user`, which refreshes every runtime recorded for the install, and ends with the check of every stored project. The git commands that write into the root-owned checkout and the compile of its `lib/` to bytecode run through `sudo`.

### Without your words

`qargi upgrade --plan TOKEN`, with no `--approved`, applies the plan when all of these hold. The refusal `upgrade-needs-words` names each one that does not, and nothing is changed; with your words (`--approved`) none of them counts.

| Condition | Holds when |
|---|---|
| `tool` | the installed `qargi` runs the upgrade, not that of another checkout |
| `data` | `QARGI_STATE` and `QARGI_CONF` are not set, or name the places the installed tool uses, and `QARGI_HOME` or `HOME` does not lead away from a home that has it installed |
| `forward` | the target contains the installed commit |
| `followed` | the target is the tip of the branch the install follows, or a release tag (a tag whose name is the version of its commit, `v` before it or not) that origin has not replaced since it was fetched here |
| `suite` | no whole-suite run holds the slot of this machine or waits for it, of any project (`qargi suite status`) |
| `member` | no member runs on this machine, of any project: no live runner or member, no attempt that has started and has no end, and no process under your home that names a run |
| `table` | the class table (`lib/approvals.json`) and the built-in rules (`lib/preferences.json`) of the target ask no less than the installed ones, and all can be read |
| `rule` | your rule `upgrade` is `auto` and your rule `autonomy` for the person is `act`, as both are built in ([the owner's rules](../flow/owner-rules.md)); the `autonomy` of a project does not count, since the tool is one for every project |

- The install record names no branch. The install follows the branch that is checked out there, when it tracks the branch of its name on origin. On a detached checkout, for example after an upgrade to a tag, only a release tag goes without words.
- A run that is only prepared, or that ended and was not cleaned, does not count, and neither does one whose runner and member are proven gone. A member that works inside the lead's own session leaves no process and no attempt, so it is not seen: the lead waits for it.
- `suite` and `member` see the runs of your own user only: the slot and the registry are kept per user. A suite started without qargi (`tests/run.sh` by hand) takes no slot, so it is not seen either.
- The suites, the runs, the rules, the lock and the audit log are those of the installed tool (`QARGI_HOME`, else `~/.qargi`), whatever `QARGI_STATE` and `QARGI_CONF` say. When `QARGI_HOME` or `HOME` names another place while `~/.qargi` of your account (its entry in the passwd database) records the same tool, `data` fails, because what is in use there is not read. An account that has the tool only under `QARGI_HOME` is not asked for that.
- A release tag counts wherever it stands: one on a side branch that was never merged goes too, when it contains the installed commit.
- The table and the built-in rules are read from the fetched commit as data; nothing of the target runs before the apply. The table asks less when a verb moves to a class that asks less (the order is `terminal`, `ask`, `lead`, `go`), when a verb leaves the table, when an entry of what is always asked goes or is worded otherwise, when a row loses a check, and when a row differs in what it says (`say`, `go`, `lead`), in its group or in `tty_in`. A move to a stricter class and an added check do not count. A built-in rule counts when its default, its order or its `read` changes. A class or a key that the installed version does not know asks too.
- A new verb that runs without words, in whole or in one form, does not count; the plan lists it in a `note:` line.
- Only these two files are compared, never the code: a target whose code asks less with the same two files is not found. What guards that is the review before a change reaches the branch or the tag that the install follows.
- The plan says in `note:` lines where origin is (and where `url.insteadOf` of your git configuration sends it; where the fetch ran through `sudo`, the line says that this is your configuration and not that of the fetch), whether it needs your words now, and why. The apply reads the conditions again after its fetch, right before it changes anything; what starts after that moment is not seen.
- The audit line of such an upgrade names the old and the new commit, that there were no words, and the command that goes back; the output prints that command too. After going back, store `qargi prefs set --person upgrade=ask`, or the next upgrade goes forward again. When git does not move the checkout, a second audit line says so; when `install.sh` fails after the move, the message has the command that goes back.

Approving an upgrade runs code of the target commit as you: its `install.sh --user`, which also adds missing baseline packs to your library, unlinked, and the check of the stored projects. The plan says so in two lines that are the same in every plan and are not in the token.

For a tag the plan also prints its object and its signature. The line `signature:` reads `signed by` with the key and the line of the owner signers file that lists it for `git`, `unsigned`, `cannot be checked here: no key in use on this host` (this host has no usable owner signers file, or it lists no key for `git`, so the tag is not checked), `does not verify` with the reason, or `not checked` with the reason. It is shown and not enforced, and the line says so: the apply does not refuse a tag for any of these answers. A branch has no such line, and nothing about its commits is checked.

With the rule `qargi prefs set --person upgrade_signed=required` it is enforced: the apply goes only to a tag that reads `signed by`. Any other tag, and every branch, is refused as `upgrade-unsigned`, with your words too; the way out is to change the rule, at your own terminal. When your rules file holds something this version does not understand, the rule reads as `required` whatever is stored: the refusal is then `upgrade-rules-unread`, and it names the entry and the command that takes it out. The keys are those of the [owner signers file](../reference/owner-signers.md). A file in the qargi home can be written by any process of your user, and the line says so; the one under `/etc/qargi` cannot. The application of a security key is not compared, because no project names one for the installed tool.

The token covers the whole plan: the installed checkout and its commit and branch, the kind and the name of the target, its commit, its tag object, the mode, what the signature line found and the runtimes (`qargi plan show TOKEN` lists them; the labels are in [the stored plan record](../reference/plan-record.md)). A line that starts with `note:` is a reminder and is outside the token, such as the one that says a tag of this name was another object here before the fetch (an apply whose own fetch replaced the tag prints it too, before it refuses the plan). Another one counts the tracked files of the installed checkout that were edited by hand: the plan does not cover local edits and the apply does not remove them; git refuses the move when the target changes the same file. An apply whose plan differs is refused as `plan-stale` and names what moved. An apply holds `STATE/upgrade.lock`, so that a second one waits for it and reads everything after the wait; it looks again that the installed checkout has not moved since the plan, and moves it to exactly the commit the plan named. If the checkout is then not at that commit and on that branch, because something else moved it, the apply stops, says where the checkout is and runs nothing of it.

An apply that was killed after the move and before the install leaves the new commit with the old links. The next `qargi upgrade` says that the tool is already at the target and names the command that finishes the install, `install.sh --user` of the installed checkout.

After the move the version now installed runs `qargi doctor --stored`: it checks the answers, the members and the cloud instances' prompts of every stored project, offline, and changes nothing. Each warning names its project and the command that clears it. This check is not part of the plan or its token, and it never makes the upgrade fail: it has 5 minutes in all, and when it cannot run or reaches that limit (the target is a version without `--stored`, for example), a note says that the stored projects were not checked, why, and to run `qargi doctor PROJECT` for each.

An upgrade runs the `lib/upgrade.sh` that is installed, so the first upgrade to a version with this plan still prints the old one: no signature line, a token that covers the installed root and the two commits only, and at its end a list of every member in place of the check of the stored projects. Run `qargi doctor --stored` once after it.

From 0.3.12 the end of the upgrade also reports each shipped skill whose copy in your library is stale (a line `stale skill NAME: ...`, with the command that takes the shipped text); `qargi skill check` prints the same report at any time. The upgrade from 0.3.11 to 0.3.12 itself runs the `lib/upgrade.sh` of 0.3.11, which has no such report: run `qargi skill check` once after it.

## Cloud (ant) profiles per project

`qargi cloud set PROJECT --profile NAME --workspace-id wrkspc_...` binds a project to an `ant` profile and the workspace it must
reach; `qargi cloud login PROJECT` logs that profile in on your terminal, and `qargi cloud check` verifies it. `qargi cloud list` and `show`
print the bindings, and `qargi cloud unset PROJECT` removes one. (These are `ant` profiles; the model profiles of a base session are
described in [Choosing models](../members-and-providers/models.md).) From then on every
command about the project runs `ant` under that profile and refuses to touch another workspace. Without a binding, `ant`'s
active profile is used.

## Export and import

`qargi export` writes one archive of what you select, and `qargi import` restores it, on this machine or another:

- **config**: project answers, the instance registry, profiles, the skill and tool library. The library's medium and generator packs are not in it: a medium or a generator enters a library only through `qargi packs seed`, so export leaves them out with a note, and import never restores, changes or removes one, whatever the archive's record of it approves (an older archive that holds them gets a note naming what was left out). Run `qargi packs seed` on the new machine for the ones qargi ships.
- **definitions**: the cloud agents, deployments and environment as they are now, read from the cloud with secret values removed. Import restores them as files; rebuild with `qargi provision`.
- **memories**: every note of the memory and reference stores. Import writes them to the stores named in the project's answers.
- **state**: the session tracker and the audit log (the audit log is only ever appended to).
- **credentials**: token files. Only an encrypted archive may hold them; the tokens in the cloud vault are not exported.

Both ask what to include (or take `--only`/`--project`). Export asks for an optional password; with one the whole archive is encrypted with gpg (AES-256) and the password never appears in a command line (`--password-file` for scripts). Import asks for the password if the archive is encrypted, shows what is inside, asks which parts and projects, and for each part how to treat what exists: `merge` (add what is missing), `overwrite` (also replace what differs) or `replace` (make it match the archive, removing the rest; you must type `replace` to allow the removals). It prints the plan, writes nothing until you confirm, and saves whatever it replaces or removes under `~/.qargi/state/backups/`. The archive is treated as untrusted: names, kinds of entry and checksums are verified before anything is read. Its project answers never add or change `models.extensions`, `models.accept_no_barrier`, `packs.member_skills` (only `qargi packs member-skills PROJECT --enable|--disable` stores it, with a plan token and an approval; an archive may hold it off) or the lead's answers that have no plan of their own (`ci.not_gates`, `methodology_accepted`, `review.reject_trailers`, `backlog.archive`, `backlog.section`): the stored value stays, or the key is left out, and a note says so. The owner answers (every key under `owner` and `grants`, and `release.tag_sign`) are held to the stored value in both directions: an archive can neither add nor change nor drop one (dropping `release.tag_sign` or `grants.epoch` weakens the project as adding one does), so they keep the stored value whatever the archive holds, also where it lacks the key, and a note says so; only the lead's set and unset verbs of the project answers change them, with a plan token and the owner's words ([Owner keys](../flow/owner-keys.md)). The other answers come in as the archive holds them, the commands the lead later runs among them (`test_command`, `gates`, `release`, `env`, `upstream`, `site`), which `qargi project set` stores with no approval: read them with `qargi project show NAME` before the first verify. `verify.environment` comes in too, but a verify runs only under the declaration this machine accepted (kept in the state, never in an archive), so one that differs is refused until you set it here. `qargi import FILE --dry-run` prints the plan without a terminal.

An imported skill or tool is not approved on arrival. The approval its record carries (the record's `sha256`, which every use compares with the content) was made on another machine, or by whoever wrote the archive, so import takes it out of every skill and tool record it writes, and a note before the plan says how many records carried one. The one approval kept is the one this machine holds already: the stored record of the same pack carries the same `sha256`, so the content it covers was approved here. The pack's origin is kept as written and marked restored. From arrival to its first use, the pack is unapproved: `qargi skill|tool check` reports it (`[library-unapproved]`), `link`, `update` and `update --set-origin` refuse it, and provisioning, `qargi packs apply` and `qargi packs load` deliver nothing from it, until you read its review and approve it on this machine with `qargi skill|tool seal NAME`, which prints the review and a plan token, then the same command with `--plan TOKEN --approved "<your words>"`. After the seal it is used like any approved pack; its restored origin is contacted only once `qargi skill|tool update NAME --set-origin URL --ref REF` confirms one. A skill or tool record in the archive that is not one JSON object refuses the whole archive, with nothing written: the library would read it with a second parser, which could find an approval the import never saw.

A provider pack (a runtime, a catalog or an extension under `packs/providers/NAME`) comes in unsealed the same way. Import takes the seal out of its record (`sealed`, the content hash, the words of the approval and the hashes of its executables) and writes `sealed: false`, as `qargi provider new` leaves a record, unless this machine's record of the pack is sealed with the same content hash: that seal, with its own words, is kept. A note before the plan says how many records carried a seal. Until you read its review and seal it here with `qargi provider seal NAME` (a plan token, then `--plan TOKEN --approved "<your words>"`, with `--approve-exec` naming its executables), no project uses the pack, its executables are not run and no verification counts for it. Its verification records (`~/.qargi/state/providers/NAME/verified.json`, written by `qargi provider check` and `qargi provider attest`) are never in an archive: the state part holds the session tracker and the audit log only, and import refuses an archive with any other file there. Enabling it for a project (`models.extensions`, `models.extra_runtimes`, `models.run_options`, `models.accept_no_barrier`) is an answer an archive cannot add or change, as above. After the seal, `qargi provider check NAME` records what it verifies on this machine.

A pack name is unique across skills, tools, media and generators, in the archive as in the library. An import whose config part would add a skill or a tool under a name that a pack of another kind holds in this library (`skills/NAME` beside `tools/NAME.json`, `media/NAME` or `generators/NAME`, and the other way round), or that holds one name as a skill and as a tool itself, is refused in every mode, the dry run included, naming each clash, and nothing is imported. Remove or rename one pack of each pair first, or leave the config part out with `--only`. The check runs again under the library's lock, just before anything is written.

Your acceptances of skills that qargi does not manage (`packs/accepted.json`, written by `qargi skill accept`, each bound to the skill's content hash) do not travel either. An acceptance in an archive was made on another machine, or by whoever wrote the archive, so import keeps one only where this machine holds the same acceptance already: the same scope (`--user`, or the same project), the same name, resource and runtime, and the same content hash. For those it writes this machine's own record; every other acceptance is left out, and a note before the plan says how many. Until you review and accept such a skill here with `qargi skill accept PROJECT NAME [--user]` (a plan token, then `--plan TOKEN --approved "<your words>"`), it is not accepted on this machine: the audit lists it as unmanaged. The file is one item of the plan: with `merge` a stored `accepted.json` that differs is kept as it is, and with `overwrite` or `replace` it becomes the acceptances kept, so one that this machine holds and the archive lacks is removed as well (it is in the backup). An `accepted.json` that is not one JSON object holding a `user` and a `projects` object refuses the whole archive, with nothing written.
