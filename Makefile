# Set up and check a checkout of this repository; see "Development environment" in AGENTS.md.
#   make -n bootstrap   show what the bootstrap would run, changing nothing
#   make bootstrap      install the tools below with the system package manager (idempotent)
#   make doctor         one line per tool; non-zero when one is missing or too old
.PHONY: bootstrap doctor

# ssh-keygen (OpenSSH) signs and verifies the marshal's records and verifies the owner's signatures; the test suite runs it. It has no version option, so the doctor reads ssh -V.
# A security key's signature (sk-ssh-ed25519, sk-ecdsa-sha2-nistp256) needs OpenSSH 8.2 or newer. The doctor checks it by probe, never by version, against a fixed signature
# (lib/owner_sig.py sk-probe), and an ssh-keygen that does not verify one gives an `expected:` line (the owner's security keys are then refused), not a problem.
# flock (util-linux) keeps two runs of a finishing verb apart and timeout (coreutils) bounds a question put to a remote; `qargi doctor` warns when either is missing.
# cmp (diffutils) is what review apply compares a patch with its copy by.
# setsid (util-linux) starts the run of `qargi suite serve` in a session of its own, so that it outlives the ssh connection that asked for it.
# bwrap (bubblewrap) sets up the gate and member sandboxes (lib/gate_sandbox.py and lib/member_sandbox.py). Both need unprivileged user namespaces.
# What it can do on this host is found by probe, never by its version: the doctor adds an `expected:` line when the sandbox cannot be set up
# (unprivileged user namespaces restricted, by AppArmor for example) and when it cannot overlay; the gate then refuses those profiles.
# gitleaks scans the repository for secrets (qargi secret-scan): a missing or too old scanner is a failure, never a skip, so the doctor prints `missing` or `fail:` for it
# and the suite and the finish verbs fail without it. lib/gitleaks.py holds the oldest release that works. Debian's and Ubuntu's package is older, so their line leaves
# it out: the bootstrap then prints the lines that fetch the release into ~/.local/bin, runs none of them and ends non-zero.
TOOLS := bash git jq shellcheck python3 ssh-keygen flock setsid timeout cmp bwrap gitleaks
# PyYAML (the python3 yaml module) is the one python package: the CI workflow tests (tests/test_ci.py) parse the workflow with it, and without it they skip their routing checks on a developer's machine and fail in CI (CI=true or GITHUB_ACTIONS=true), where the tools action installs it.
# It comes from the system packages, not from pip: python-yaml (Arch), python3-yaml (Debian, Ubuntu), python3-pyyaml (Fedora). The doctor imports it.
PYTHON_MIN := 3.11
# git 2.36 is the first with git log --diff-merges=remerge, which the secret scan reads a merge commit with: with an older git every scan of commits fails
# (GIT_MIN of lib/secret_scan.py). The bootstrap installs the distribution's git, which can be older (Ubuntu 22.04 has 2.34); the doctor then prints `fail:`.
GIT_MIN := 2.36
# systemd-run is optional: only the cpu part of the project answer verify.environment needs it (a transient scope, systemd 254 or newer), and the bootstrap does not install it.
# The doctor reports its version, and an absent or older one as `expected:` (a known failure that is accepted, not a problem).
SYSTEMD_MIN := 254
# Optional tools of the test suite: a case that needs one is skipped without it (groff lints the manual page, zsh and fish parse their completions, setfacl makes the
# files with an ACL, localedef a Latin-1 locale). Not in the bootstrap: the doctor prints an absent one as `expected:`, never as a problem.
SUITE_TOOLS := groff zsh fish setfacl localedef

# The distribution, read from /etc/os-release (its ID and ID_LIKE words); the line that installs is the one that starts with sudo.
OS_IDS := $(shell . /etc/os-release 2>/dev/null && echo "$$ID $$ID_LIKE")
ifneq (,$(filter arch,$(OS_IDS)))
INSTALL := sudo pacman -S --needed --noconfirm bash git jq shellcheck python python-yaml openssh util-linux coreutils diffutils bubblewrap gitleaks
else ifneq (,$(filter debian ubuntu,$(OS_IDS)))
INSTALL := sudo apt-get install -y bash git jq shellcheck python3 python3-yaml openssh-client util-linux coreutils diffutils bubblewrap curl ca-certificates
else ifneq (,$(filter fedora rhel,$(OS_IDS)))
INSTALL := sudo dnf install -y bash git jq ShellCheck python3 python3-pyyaml openssh-clients util-linux coreutils diffutils bubblewrap gitleaks
endif

bootstrap:
ifdef INSTALL
	$(INSTALL)
	@python3 -I -B lib/gitleaks.py bootstrap
else
	@echo "bootstrap: this distribution is not known here. Install $(TOOLS) (python3 >= $(PYTHON_MIN), git >= $(GIT_MIN); bwrap is the package bubblewrap) and PyYAML (the python3 yaml module) with its package manager."; exit 1
endif

doctor:
	@rc=0; \
	for t in $(TOOLS); do \
	  if [ $$t = gitleaks ] && command -v $$t >/dev/null 2>&1 && command -v python3 >/dev/null 2>&1; then \
	    if v=$$(python3 -I -B lib/gitleaks.py check); then echo "ok: $$v"; else echo "fail: $$v"; rc=1; fi; \
	  elif command -v $$t >/dev/null 2>&1; then \
	    case $$t in ssh-keygen) v=$$(ssh -V 2>&1);; *) v=$$($$t --version 2>&1);; esac; \
	    n=$$(echo "$$v" | grep -Eo '[0-9]+(\.[0-9]+)+' | head -n 1); \
	    if [ "$$t" = git ] && [ "$$(printf '%s\n' $(GIT_MIN) "$${n:-0}" | sort -V | head -n 1)" != $(GIT_MIN) ]; then \
	      echo "fail: git $${n:-of an unknown version} is older than $(GIT_MIN): the secret scan reads a merge commit as its remerge diff (git log --diff-merges=remerge)"; rc=1; \
	    else echo "ok: $$t $$n"; fi; \
	  else \
	    echo "missing: $$t is not installed"; rc=1; \
	  fi; \
	done; \
	if command -v systemd-run >/dev/null 2>&1; then \
	  v=$$(systemd-run --version 2>&1 | head -n 1 | grep -Eo '[0-9]+' | head -n 1); \
	  if [ "$${v:-0}" -ge $(SYSTEMD_MIN) ]; then echo "ok: systemd-run $$v"; \
	  else echo "expected: systemd-run $${v:-unknown} is older than $(SYSTEMD_MIN); the cpu part of verify.environment is refused"; fi; \
	else \
	  echo "expected: systemd-run is not installed; the cpu part of verify.environment is refused (optional, not in the bootstrap)"; \
	fi; \
	for t in $(SUITE_TOOLS); do \
	  if command -v $$t >/dev/null 2>&1; then \
	    n=$$($$t --version 2>&1 </dev/null | grep -Eo '[0-9]+(\.[0-9]+)+' | head -n 1); echo "ok: $$t $${n:-present, version unknown}"; \
	  else echo "expected: $$t is not installed"; fi; \
	done; \
	if command -v ssh-keygen >/dev/null 2>&1 && command -v python3 >/dev/null 2>&1; then python3 -I lib/owner_sig.py sk-probe; fi; \
	if command -v bwrap >/dev/null 2>&1 && command -v python3 >/dev/null 2>&1; then \
	  python3 -I lib/gate_sandbox.py doctor; \
	  python3 -I -B -c 'import sys; sys.path.insert(0, "lib"); import doctor; doctor.make_member_doctor()' || rc=1; \
	fi; \
	if command -v python3 >/dev/null 2>&1 && ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= tuple(map(int, "$(PYTHON_MIN)".split("."))) else 1)'; then \
	  echo "missing: python3 older than $(PYTHON_MIN)"; rc=1; \
	fi; \
	if v=$$(python3 -c 'import yaml; print(yaml.__version__)' 2>/dev/null); then echo "ok: PyYAML $$v"; \
	else echo "missing: PyYAML (python3 yaml module)"; rc=1; fi; \
	exit $$rc
