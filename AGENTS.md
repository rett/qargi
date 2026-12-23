# Agent instructions

Instructions for coding agents and contributors. qargi dispatches development tasks to members and cloud agents and verifies what they return; `README.md` describes the project and `CONTRIBUTING.md` its workflow.

## Development environment

This project has no tool-specific setup file. The targets below are the specification; any agent or person sets a checkout up with them.

- Prerequisites: git, make, and the tools the bootstrap installs: bash, git (2.36 or newer: the secret scan reads a merge commit as its remerge diff, `git log --diff-merges=remerge`; the bootstrap installs the distribution's git, and `make doctor` fails an older one), jq, shellcheck, ssh-keygen (from OpenSSH; the marshal's signed records, the owner's signatures and the test suite use it; a security key's signature needs OpenSSH 8.2 or newer, and `make doctor` and `qargi doctor` check by probe, against a fixed signature, that this host's ssh-keygen verifies one: `make doctor` adds an `expected` line when it does not), flock (util-linux; the locks of the finishing verbs and the ref journal), timeout (coreutils; the bound on a question put to a remote), bwrap (bubblewrap; the step sandbox of `qargi gate` and the member sandbox both need bwrap and unprivileged user namespaces. `make doctor` probes both and prints an `expected` line when this host cannot set up either sandbox or cannot overlay), gitleaks (the secret scanner of `qargi secret-scan`; a missing one is a failure of `make doctor`, never a skipped scan; some builds print `version is set by build process` for `gitleaks version`, and the doctor then reads the package's version), python3 (3.11 or newer; the standard library is all the code uses) and PyYAML (the python3 yaml module; the CI workflow tests parse the workflow with it).
- Install or update everything: `make bootstrap`. It is idempotent and installs those tools with the system package manager of Arch, Debian or Ubuntu, and Fedora; on another distribution it says what to install by hand. The one line that needs root starts with `sudo` and installs system packages, nothing else. Preview without changes: `make -n bootstrap`.
- Verify a checkout: `make doctor`. It prints one line per tool with its version and exits non-zero when one is missing or too old: a line starting `missing`, `fail` or `error` is a problem, a line starting `expected` is a known failure that is accepted. Run it before the tests and after pulling.
- Optional: `systemd-run` (systemd 254 or newer, with the user manager). Only the cpu part of the project answer `verify.environment` needs it, for a feature or release verify that runs under that setting (the launcher puts the suite in a transient scope). `make doctor` reports its version as an `ok` line, or as an `expected` line when it is absent or older than 254. It is not in the bootstrap, and nothing else needs it.
- Tests: run the suite against a scratch home, never against live data: `T=$(mktemp -d -p /dev/shm); mkdir $T/h; HOME=$T/h bash tests/run.sh` (all CPUs; `--tier fast` is the quick run of about a minute, `-j 1` the serial one; `tests/suite.txt` lists the steps). While working on a task run only the check that covers the change (for example `python3 tests/test_env.py` or `bash tests/test_project.sh`). Shell files must pass `shellcheck -x -S warning`.
- Never run the bootstrap on a checkout you have not reviewed; read the preview first.
- When the project needs a new tool, add it to the bootstrap, to the doctor and to this list in the same change.

## Working on qargi

- Rules, specs and design live in this repository (`README.md`, `CONTRIBUTING.md`); memory stores hold working notes only and never override the repository.
- The workflow comes from the skills (`skills/qargi-*`, installed by `install.sh --user`); load the matching skill instead of working from this file.
- The manual page is generated: edit `lib/commands.py`, then `python3 lib/help.py man --keep-date man/qargi.1 > man/qargi.1.new && mv man/qargi.1.new man/qargi.1` (a plain `> man/qargi.1` empties the file before the date in it is read).
