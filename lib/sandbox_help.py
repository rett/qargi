#!/usr/bin/env python3
"""What is missing for the sandbox here and what to do, for a person who does not know qargi. The remedies stand here and, longer, on PAGE.
usage: sandbox_help.py [--ahead]   exits 0 when the sandbox works, else prints the explanation and exits 1; --ahead: prints ahead()"""
import os
import shutil
import sys
import textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import gate_sandbox as GS

PAGE = "docs/install-and-upgrade/README.md#when-the-sandbox-cannot-be-set-up"
WIDTH = 79
WEB = "https://github.com/rett/qargi/blob/master/"
NEEDED = ("A sandbox: a closed-off view of the system. In it qargi runs what an agent wrote, which then sees neither your files nor the network. "
          "qargi makes it with bubblewrap (the program bwrap) and the user namespaces of Linux, without root.")
REFUSED = "This system does not let an ordinary user make the namespaces that the sandbox needs."
UNTIL = "That holds until the machine starts again. The page below says how to keep it."
IN_CONTAINER = ("run/.containerenv", ".dockerenv", "run/systemd/container")
UBUNTU_RULE = "etc/apparmor.d/bwrap-userns-restrict"
UBUNTU_24_04 = (
    "Ubuntu 24.04 has a rule that lets bwrap make them, and does not load it. These lines fetch it from Ubuntu's package and load it, also for later starts. "
    "Other programs stay limited. The page below says what it opens and how to undo it.",
    '$ d=$(mktemp -d) && (cd "$d" && apt-get download apparmor-profiles)',
    '$ dpkg-deb --fsys-tarfile "$d"/apparmor-profiles_*.deb | tar -xO ./usr/share/apparmor/extra-profiles/bwrap-userns-restrict | sudo tee /etc/apparmor.d/bwrap-userns-restrict >/dev/null',
    "$ sudo apparmor_parser -r /etc/apparmor.d/bwrap-userns-restrict")
# key, the value that stops the sandbox, cause, what to do ("$ " starts a command)
SETTINGS = (
    ("kernel.apparmor_restrict_unprivileged_userns", "1", "AppArmor, which limits what programs may do, lets only the programs it has a rule for make them",
     ("Let bwrap make them, by a rule (an AppArmor profile) for /usr/bin/bwrap. The documentation of your system says how, or whoever looks after this machine.",)),
    ("kernel.unprivileged_userns_clone", "0", "A setting of the kernel keeps them from ordinary users", ("$ sudo sysctl -w kernel.unprivileged_userns_clone=1",)),
    ("user.max_user_namespaces", "0", "A setting of the kernel allows none at all", ("$ sudo sysctl -w user.max_user_namespaces=15000",)))


def page(rel):
    """A copied installation has no docs directory. A terminal opens no file by a name with an anchor, so the part is named beside it."""
    path, _, part = rel.partition("#")
    if not os.path.exists(os.path.join(ROOT, path)):
        return WEB + rel
    return os.path.join(ROOT, path) + (" (%s)" % part.replace("-", " ").capitalize() if part else "")


def ubuntu_24_04(root):
    try:
        with open(os.path.join(root, "etc/os-release"), encoding="utf-8") as f:
            has = {x.strip().replace('"', "") for x in f}
    except (OSError, ValueError):
        return False
    return {"ID=ubuntu", "VERSION_ID=24.04"} <= has


def explain(why, bwrap="/usr/bin/bwrap", proc_sys="/proc/sys", root="/"):
    """(what is missing, [cause], [what to do])"""
    said = "%s The answer was: " + "".join(c if c.isprintable() else "?" for c in why)[:400].replace("%", "%%")
    if os.getuid() == 0:
        return "The sandbox is for an ordinary user, and you are root.", [], ["Run qargi as an ordinary user."]
    if not bwrap:
        named, there = os.environ.get("QARGI_BWRAP"), shutil.which("bwrap")
        if named:
            return "QARGI_BWRAP names %s, and no program is there." % named, [], ["Take QARGI_BWRAP out of your environment, or let it name bwrap."]
        if there:
            return "bwrap is at %s, and qargi takes it only from /usr/bin or /bin." % there, [], ["Install the package bubblewrap, or name yours:", "$ export QARGI_BWRAP=%s" % there]
        return "bwrap is not installed.", [], ["Install the package bubblewrap with the package manager of your system."]
    if "nknown option" in why:
        return said % "The bubblewrap of this system is too old.", [], ["Install bubblewrap 0.8.0 or newer. An older release of a system may not have it as a package."]
    if "mounted read-write" in why:
        return said % "The bubblewrap or the kernel of this system is too old to close off everything.", [], ["Use bubblewrap 0.13 or newer and Linux 5.12 or newer."]
    causes, to_do, host = [], [], []
    if any(os.path.lexists(os.path.join(root, f)) for f in IN_CONTAINER):
        causes.append("This is a container. Most hide a part of /proc or forbid namespaces unless they are told otherwise.")
        to_do += ["Use qargi outside of the container, or start the container with more rights. For podman that is the option", "$ --security-opt unmask=/proc/*"]
    for key, bad, cause, lines in SETTINGS:
        try:
            with open(os.path.join(proc_sys, key.replace(".", "/", 1)), encoding="ascii") as f:
                found = f.read().strip() == bad
        except (OSError, ValueError):
            found = False
        if found:
            causes.append("%s (%s is %s)." % (cause, key, bad))
            if key.startswith("kernel.apparmor") and not to_do and bwrap in ("/usr/bin/bwrap", "/bin/bwrap") and ubuntu_24_04(root):
                lines = UBUNTU_24_04
            host += lines
    if host:
        to_do += (["On the machine that the container runs on:"] if to_do else []) + host + ([UNTIL] if any("sysctl -w" in x for x in host) else [])
    if not causes:
        return said % "bwrap could not set it up.", ["Not known to qargi. Often it is a security setting of the system, or a container."], ["Read the page below: it has the causes that are known, and what to do for each."]
    return said % REFUSED, causes, to_do


def ahead(proc_sys="/proc/sys", root="/"):
    """What stops the sandbox here also once bwrap is installed, as far as a setting shows it; [] when nothing is known."""
    missing, causes, to_do = explain("", proc_sys=proc_sys, root=root)
    if not any(x.startswith("$ ") for x in to_do) or any(os.path.lexists(os.path.join(root, f)) for f in (*IN_CONTAINER, UBUNTU_RULE)):
        return []
    return rows((("cause", causes), ("to do", to_do))) + ["  more     " + page(PAGE)]


def block(missing, causes, to_do):
    return rows((("needed", [NEEDED]), ("missing", [missing]), ("cause", causes), ("to do", to_do))) + ["  more     " + page(PAGE)]


def rows(parts):
    out = []
    for label, texts in parts:
        lines = [x for t in texts for x in (["  " + t[2:]] if t.startswith("$ ") else textwrap.wrap(t, WIDTH - 11, break_long_words=False, break_on_hyphens=False))]
        out += ["  %-9s%s" % ("" if i else label, x) for i, x in enumerate(lines)]
    return out


def problem():
    """None when the sandbox works. `terminal` is the profile of a task check unless the project names another."""
    bwrap = GS.find_bwrap()
    ok, why = GS.probe_namespaces(GS.parse_profile(GS.TERMINAL_BYTES), bwrap=bwrap) if bwrap and os.getuid() else (False, "")
    return None if ok else block(*explain(why, bwrap))


def main(argv):
    if argv == ["--ahead"]:
        print("".join(x + "\n" for x in ahead()), end="")
        return 0
    if argv:
        print("usage: sandbox_help.py [--ahead]", file=sys.stderr)
        return 2
    lines = problem()
    print("\n".join(lines or []), end="\n" if lines else "")
    return 1 if lines else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
