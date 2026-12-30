#!/usr/bin/env python3
"""The one check of gitleaks for the secret scan, the installer, make and the doctor, and the lines that fetch the pinned release.
Nothing here downloads. usage: gitleaks.py check | lines | bootstrap (check exits 0 usable, 1 missing, 2 too old)."""
import os, platform, re, shutil, subprocess, sys

GITLEAKS_VERSION = "8.30.1"
# 8.26 passes over files of .git and some archive names with no error; before 8.21 [[rules.allowlists]] is ignored
GITLEAKS_MIN = (8, 27, 0)
SHA256 = {
    "x64": "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb",
    "arm64": "e4a487ee7ccd7d3a7f7ec08657610aa3606637dab924210b3aee62570fb4b080",
}
ARCHES = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}
RELEASES = "https://github.com/gitleaks/gitleaks/releases"
NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)+")
# --queryformat=FORMAT as one word: tests/test_help.py would read a separate flag as an option of qargi
PACKAGE_QUERIES = (("pacman", ["-Q"]), ("dpkg-query", ["-W", "-f=${Version}\n"]), ("rpm", ["-q", "--queryformat=%{VERSION}\n"]))
MINIMUM = "%d.%d.%d" % GITLEAKS_MIN


def _run(argv):
    try:
        p = subprocess.run(argv, capture_output=True, stdin=subprocess.DEVNULL, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return 1, "", ""
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def reported_version(path):
    """None for a build that prints `version is set by build process`."""
    rc, out, err = _run([path, "version"])
    m = NUMBER.search(out + " " + err) if rc == 0 else None
    return m.group(0) if m else None


def shown_version(path):
    """For display only: the program on PATH need not be the package's."""
    found = reported_version(path)
    if found:
        return found
    for prog, args in PACKAGE_QUERIES:
        if shutil.which(prog):
            rc, out, _ = _run([prog] + args + ["gitleaks"])
            m = NUMBER.search(out) if rc == 0 else None
            if m:
                return m.group(0)
    return None


def problem(path):
    why = _problem(path)
    local = os.path.expanduser("~/.local/bin/gitleaks")
    if why and os.access(local, os.X_OK) and not os.path.samefile(local, path) and not _problem(local):
        why += "; ~/.local/bin/gitleaks is new enough, but PATH finds the older one first and that one is used: put ~/.local/bin first on PATH"
    return why


def _problem(path):
    found = reported_version(path)
    if found:
        number = tuple(int(x) for x in (found + ".0.0").split(".")[:3])
        return None if number >= GITLEAKS_MIN else "gitleaks %s (%s) is older than %s, the oldest the secret scan works with" % (found, path, MINIMUM)
    rc, out, err = _run([path, "dir", "--help"])
    if rc == 0 and "--max-archive-depth" in out + err:
        return None
    return ("gitleaks (%s) tells no version and has no `dir --max-archive-depth`, which %s, the oldest the secret scan works with, has"
            % (path, MINIMUM))


def lines(machine=None):
    arch = ARCHES.get(machine or platform.machine())
    if not arch:
        return ["# no build for this machine is pinned: take gitleaks %s or newer from %s" % (MINIMUM, RELEASES)]
    name = "gitleaks_%s_linux_%s.tar.gz" % (GITLEAKS_VERSION, arch)
    out = ["curl -sSfLO %s/download/v%s/%s" % (RELEASES, GITLEAKS_VERSION, name),
           'echo "%s  %s" | sha256sum -c - && mkdir -p ~/.local/bin && tar -xzf %s -C ~/.local/bin gitleaks' % (SHA256[arch], name, name)]
    local, first = os.path.expanduser("~/.local/bin"), shutil.which("gitleaks")
    if local not in os.environ.get("PATH", "").split(os.pathsep) or first and os.path.dirname(first) != local:
        out.append('export PATH="$HOME/.local/bin:$PATH"')
    return out


def main(argv):
    if argv == ["lines"]:
        print("\n".join(lines()))
        return 0
    if argv not in (["check"], ["bootstrap"]):
        print("usage: gitleaks.py check | lines | bootstrap", file=sys.stderr)
        return 2
    path = shutil.which("gitleaks")
    why = problem(path) if path else "gitleaks is not installed"
    if argv == ["check"]:
        print(why or "gitleaks %s" % (shown_version(path) or "present, version unknown"))
        return 0 if not why else 2 if path else 1
    if not why:
        return 0
    print("bootstrap: %s. The bootstrap downloads nothing: run these lines yourself, then make doctor.\n" % why
          + "\n".join("    " + line for line in lines()))
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
