#!/usr/bin/env python3
"""The medium of a task (qargi local prepare --medium NAME): what the lead's prepare and verify ask about a medium pack. Standard library only.

  medium_task.py check NAME ROLE            the medium NAME is in the lead's library, approved, and this ROLE may produce it, by a mode this
                                            stage builds (patch): prints `NAME VERSION CONTENT_HASH` (the 64 hex digits of the content hash the
                                            approval covers) and exits 0, else prints a refusal on standard error and exits 1 (medium-unknown,
                                            medium-unapproved, medium-invalid, medium-role, medium-mode)
  medium_task.py section NAME ROLE HASH RUN [--linked "A B"] [--no-project]
                                            the MEDIUM section of the task block of RUN on standard output, and a copy of the medium's
                                            spec.schema.json at RUN/medium/spec.schema.json, where the member reads it. The medium is read again
                                            and must still have the content HASH that `check` printed, else the refusal medium-unapproved (drift).
                                            --linked lists the skills the role gets (qargi skill effective), and the section warns of a skill the
                                            medium requires that is not among them; --no-project says the repository is in no project, so no skill
                                            is linked
  medium_task.py verify NAME HASH RUN       the check of a returned spec at the verify of a run: the checks of `qargi medium check` (lib/medium.py
                                            check_copy) on the spec as the returned series holds it. The patches of RUN/out/patches are copied once into a
                                            private directory and applied, as review apply applies them (git am --3way --keep-cr), on the run's base
                                            commit in a throw-away shared clone of the repository the lead's registry names for the run; the spec is the
                                            regular file at the medium's spec path in the tip of that series, never a file of the run's work tree. A
                                            series without it, a spec there that is not a regular file, or a work tree whose spec differs from it is not
                                            checked. The medium is bound to the HASH recorded at prepare: the pack is read once into a private copy whose
                                            content hash must be HASH and whose approval must hold, and every check runs from that copy. Prints what the
                                            check prints, a line `medium series: sha256 DIGEST of N patch(es) ...` (series-digest of the copy checked)
                                            and one line `medium check: ...`. Exit 0 when the spec is checked, 1 when it is not
  medium_task.py series-digest DIR          the digest of the patches of DIR (the *.patch regular files directly in it, in byte order of their names):
                                            the sha256 of one line `NAME NUL SHA256` per patch. local verify compares the saved output's with the one the
                                            check printed, so the series saved is the series checked

The vocabulary of a medium is checked, judged and accepted, never the word a code check earns (docs/skills-tools-and-memory/media.md). The
medium is read once from a private copy that is bound to the approval, as `qargi medium check` reads it. Nothing of the library, the state
or a project is written; the one file written is the copy of the schema in the run."""
import contextlib
import hashlib
import io
import os
import shutil
import stat
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import medium as M  # noqa: E402
import refusal  # noqa: E402

MODES_BUILT = ("patch",)


def refuse(code, pairs, verb):
    return refusal.refuse(code, pairs, verb=verb)


def load(name, role, verb):
    """(exit status or None, medium dict, content hash, spec.schema.json bytes, the pack's findings): the medium NAME read from a private copy of
    the library's pack and bound to its approval, then the rules of a task: this role, a mode that is built. A status is the refusal already printed."""
    if not M.SLUG.match(name):
        sys.stderr.write("qargi: %s: %s is not a medium name\n" % (verb, M.esc(name)))
        return 2, None, None, None
    p = os.path.join(M.media_dir(), name)
    try:
        is_dir = os.path.isdir(p) and not os.path.islink(p)
    except OSError:
        is_dir = False
    if not is_dir:
        return refuse("medium-unknown", [("verb", verb), ("name", name)], verb), None, None, None
    work = tempfile.mkdtemp(prefix="qargi-medium.")
    try:
        copy = os.path.join(work, "pack")
        bad = M.copy_pack(p, copy)
        if bad:
            return M.refuse_invalid(verb, name, bad), None, None, None
        state, want, have = M.approval(copy)
        if state != "approved":
            return refuse("medium-unapproved", [("verb", verb), ("name", name), ("approval", state)], verb), None, None, None
        found, pack = M.lint(copy, name)
        if found:
            return M.refuse_invalid(verb, name, found[0]), None, None, None
        m = pack["medium"]
        if role not in m["produce"]["roles"]:
            return refuse("medium-role", [("verb", verb), ("name", name), ("role", role), ("roles", ",".join(m["produce"]["roles"]))], verb), None, None, None
        if m["produce"]["mode"] not in MODES_BUILT:
            return refuse("medium-mode", [("verb", verb), ("name", name), ("mode", m["produce"]["mode"])], verb), None, None, None
        return None, m, have, pack["files"]["spec.schema.json"][0]
    finally:
        shutil.rmtree(work, ignore_errors=True)


def cmd_check(args):
    if len(args) != 2:
        sys.stderr.write("usage: medium_task.py check NAME ROLE\n")
        return 2
    rc, m, have, _ = load(args[0], args[1], "local prepare")
    if rc is not None:
        return rc
    print("%s %s %s" % (m["name"], m["version"], have))
    return 0


def section(m, have, linked, no_project, run):
    """The lines of the MEDIUM section. The first starts MEDIUM: and no other starts a word the task block's readers take (SCOPE:, DONE:, BASE:)."""
    pr, ev = m["produce"], m["evidence"]
    out = ["MEDIUM: %s %s (content %s)" % (m["name"], m["version"], have)]
    out.append("  what it is: %s" % m["description"])
    out.append("  produce: mode %s, modality %s, for role %s" % (pr["mode"], pr["modality"], ", ".join(pr["roles"])))
    out.append("  spec: write the spec as plain text (%s) in your clone at %s, a path relative to the root of the clone, so that it matches the schema below; commit it with your "
               "change and name it in your report. It is checked from there: write it nowhere else" % (", ".join(m["media_types"]), pr["spec"]))
    out.append("  spec schema: %s (a copy of the medium's spec.schema.json, placed in the run: read it before you write the spec)" % os.path.join(run, "medium", "spec.schema.json"))
    out.append("  checks the lead will run on the spec (qargi medium check %s %s, at verify): the spec against the schema first, then each check below in order; a check marked gate must pass, one marked report only reports" % (m["name"], pr["spec"]))
    out.append("    - schema (gate): the spec matches spec.schema.json")
    for c in ev["checks"]:
        out.append("    - %s (%s): %s" % (c["name"], "gate" if M.gates(c) else "report", M.describe_check(c)))
    eg = m["egress"]
    out.append("  egress: only %s may leave the machine later (in a stage that renders); every other field %s. What may leave goes to a service outside the machine: write nothing there "
               "that you would not send" % (", ".join(eg["allowed"]) or "nothing", eg["everything_else"]))
    out.append("  vocabulary: the states are checked (a mechanical check ran and its exit status decided), judged (a pinned judge scored it; a judge may block, never accept) and "
               "accepted (the owner's own decision). Use these three words for these states and no other; your spec is written, and none of the three is yours to claim")
    if pr["requires_skills"]:
        out.append("  requires skills: %s" % ", ".join(pr["requires_skills"]))
        absent = [x for x in pr["requires_skills"] if x not in linked]
        if no_project and absent:
            out.append("  warning: this repository is in no project, so no skill is linked to the role: the skills above are not delivered to you; qargi does not change how skills are delivered here")
        elif absent:
            out.append("  warning: not linked to the role of this run: %s (the lead links skills; the run goes on, and qargi does not change how skills are delivered here)" % ", ".join(absent))
        if absent:
            sys.stderr.write("qargi: warning: the medium %s requires %s, not linked to the role of this run; the run goes on, and the task block says so\n" % (m["name"], ", ".join(absent)))
    else:
        out.append("  requires skills: none")
    return out


def cmd_section(args):
    linked, no_project, pos, i = [], False, [], 0
    while i < len(args):
        if args[i] == "--linked" and i + 1 < len(args):
            linked = args[i + 1].split()
            i += 2
        elif args[i] == "--no-project":
            no_project = True
            i += 1
        else:
            pos.append(args[i])
            i += 1
    if len(pos) != 4:
        sys.stderr.write("usage: medium_task.py section NAME ROLE HASH RUN [--linked \"A B\"] [--no-project]\n")
        return 2
    name, role, want, run = pos
    rc, m, have, schema = load(name, role, "local prepare")
    if rc is not None:
        return rc
    if have != want:
        return refuse("medium-unapproved", [("verb", "local prepare"), ("name", name), ("approval", "drift")], "local prepare")
    d = os.path.join(run, "medium")
    os.makedirs(d, exist_ok=True)
    fd = os.open(os.path.join(d, "spec.schema.json"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "wb") as f:
        f.write(schema)
    sys.stdout.write("".join(M.esc(x) + "\n" for x in section(m, have, linked, no_project, run)))
    return 0


MAX_SERIES = 64 << 20                     # the bytes of all the patches of a series that verify copies


def copy_patches(src, dst):
    """Copies the *.patch entries directly in src into the new directory dst, each read once by a descriptor opened without following a link and
    required to be a regular file of one name: [(name, sha256)] in byte order of the names. OSError with the reason."""
    import packs_manifest as PM
    os.mkdir(dst, 0o700)
    dfd = os.open(src, PM.DIR_FLAGS)
    out, total = [], 0
    try:
        for n in sorted(os.listdir(dfd)):
            if not n.endswith(".patch"):
                continue
            lst = os.stat(n, dir_fd=dfd, follow_symlinks=False)
            if not stat.S_ISREG(lst.st_mode):
                raise OSError(0, "%s is not a regular file" % M.esc(n))
            total += lst.st_size
            if total > MAX_SERIES:
                raise OSError(0, "the patches are larger than %d bytes" % MAX_SERIES)
            why, _, _, _, raw = PM.read_at(dfd, n, lst, limit=MAX_SERIES, one_link=True)
            if why:
                raise OSError(0, "%s %s" % (M.esc(n), {"hard-link": "has a second name", "changed": "changed while it was read"}.get(why, "cannot be read")))
            fd = os.open(os.path.join(dst, n), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(raw)
            out.append((n, hashlib.sha256(raw).hexdigest()))
    finally:
        os.close(dfd)
    return out


def digest_of(listing):
    h = hashlib.sha256()
    for n, sha in listing:
        h.update(n.encode("utf-8") + b"\0" + sha.encode("ascii") + b"\n")
    return h.hexdigest()


def git(*args, cwd=None):
    """git with the lead's own configuration, no hook and no signing, its output as bytes; CalledProcessError when it fails."""
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "user.name=qargi-medium",
                           "-c", "user.email=medium@localhost"] + list(args), cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, check=True).stdout


def series_spec(run, rel, work):
    """(raw bytes, the series' description, None) of the spec at rel in the tip of the run's returned series, or (None, None, the reason). The series is
    the copy of RUN/out/patches (copy_patches) applied on the run's base commit, as review apply applies it, in a shared clone made in work of the
    repository the lead's registry names for the run; the base commit is the one the run's lifecycle recorded at prepare. Nothing of the run's work
    tree or of its own git directory is read."""
    import attempts as A
    try:
        st = A.Store(run)
        repo = st.authority().get("repo")
        base = st.show()["prepared"]["base_sha"]
    except Exception as e:  # noqa: BLE001  the lifecycle's refusal, or a record it cannot read
        return None, None, "the lead's records of the run cannot be read (%s)" % str(e)[:200]
    if not isinstance(repo, str) or not repo:
        return None, None, "the lead's registry names no local repository for the run, so its series cannot be applied as review apply applies it"
    try:
        listing = copy_patches(os.path.join(run, "out", "patches"), os.path.join(work, "patches"))
    except FileNotFoundError:
        listing = []
    except OSError as e:
        return None, None, "the patches of the run cannot be read (%s)" % (e.strerror or e)
    if not listing:
        return None, None, "the run returned no patch, so its series holds no %s" % M.esc(rel)
    t = os.path.join(work, "t")
    try:
        git("clone", "-q", "--shared", "--no-checkout", "--", repo, t)
        git("-c", "advice.detachedHead=false", "checkout", "-q", "--detach", base, cwd=t)
    except (subprocess.CalledProcessError, OSError):
        return None, None, "a throw-away checkout of the base commit %s cannot be made" % base[:12]
    for n, _ in listing:
        try:
            git("am", "-q", "--3way", "--keep-cr", "--patch-format=mbox", os.path.join(work, "patches", n), cwd=t)
        except (subprocess.CalledProcessError, OSError):
            return None, None, "the patch %s does not apply on %s" % (M.esc(n), base[:12])
    try:
        tip = git("rev-parse", "--verify", "-q", "HEAD", cwd=t).decode("ascii").strip()
        entry = git("ls-tree", "-z", "--full-tree", tip, "--", rel, cwd=t).split(b"\0")[0].decode("utf-8", "replace")
    except (subprocess.CalledProcessError, OSError, UnicodeDecodeError):
        return None, None, "the tip of the applied series cannot be read"
    meta, _, path = entry.partition("\t")
    if path != rel:
        return None, None, "the returned series holds no %s at the tip of its %d patch(es)" % (M.esc(rel), len(listing))
    mode, kind, oid = (meta.split(" ") + ["", "", ""])[:3]
    if kind != "blob" or mode not in ("100644", "100755"):
        return None, None, "%s in the returned series is not a regular file (mode %s)" % (M.esc(rel), M.esc(mode))
    try:
        raw = git("cat-file", "blob", oid, cwd=t)
    except (subprocess.CalledProcessError, OSError):
        return None, None, "%s cannot be read from the returned series" % M.esc(rel)
    if len(raw) > M.MAX_SPEC:
        return None, None, "%s in the returned series is larger than %d bytes" % (M.esc(rel), M.MAX_SPEC)
    return raw, "medium series: sha256 %s of %d patch(es), applied on %s: tip %s" % (digest_of(listing), len(listing), base[:12], tip[:12]), None


def cmd_digest(args):
    if len(args) != 1:
        sys.stderr.write("usage: medium_task.py series-digest DIR\n")
        return 2
    work = tempfile.mkdtemp(prefix="qargi-medium.")
    try:
        print(digest_of(copy_patches(args[0], os.path.join(work, "patches"))))
        return 0
    except OSError as e:
        sys.stderr.write("qargi: the patches of %s cannot be read (%s)\n" % (M.esc(args[0]), M.esc(e.strerror or e)))
        return 1
    finally:
        shutil.rmtree(work, ignore_errors=True)


def cmd_verify(args):
    if len(args) != 3:
        sys.stderr.write("usage: medium_task.py verify NAME HASH RUN\n")
        return 2
    name, want, run = args
    p = os.path.join(M.media_dir(), name)
    head = "medium check: %s" % M.esc(name)
    if not M.SLUG.match(name) or not os.path.isdir(p) or os.path.islink(p):
        print("%s: not checked: the medium is no longer in the library (it was prepared with content %s)" % (head, want))
        return 1
    # the pack is read once, by descriptor, into a private copy; its approval, its content hash against the one prepare recorded, its lint and every
    # check are of that copy, so content that replaces the library's pack while verify runs decides nothing
    work = tempfile.mkdtemp(prefix="qargi-medium.")
    try:
        copy = os.path.join(work, "pack")
        bad = M.copy_pack(p, copy)
        if bad:
            print("%s: not checked: the medium pack cannot be read whole (%s in %s)" % (head, M.esc(bad["rule"]), M.esc(bad["file"])))
            return 1
        state, approved, have = M.approval(copy)
        if have != want:
            print("%s: not checked: the medium's content is not the content this run was prepared with (prepared %s, now %s); prepare the task again" % (head, want, have))
            return 1
        if state != "approved":
            print("%s: not checked: the medium is %s: its content is not the content its record approves (qargi medium show %s)" % (head, state, name))
            return 1
        found, pack = M.lint(copy, name)
        if found:
            print("%s: not checked: the medium pack breaks %s in %s (qargi medium show %s)" % (head, M.esc(found[0]["rule"]), M.esc(found[0]["file"]), name))
            return 1
        rel = pack["medium"]["produce"]["spec"]
        # the spec as the returned series holds it: the bytes review apply would apply, never the run's work tree
        raw, series, why = series_spec(run, rel, work)
        if why:
            print("%s: not checked: %s" % (head, why))
            return 1
        print(series)
        try:
            tree = M.read_spec(os.path.join(run, "clone", rel))
        except OSError:
            tree = None
        if tree != raw:
            print("%s: not checked: %s in the run's work tree %s the one the returned series holds: the member commits the spec as it is and "
                  "collects again" % (head, M.esc(rel), "is not" if tree is not None else "is missing or unreadable, and is not"))
            return 1
        buf, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            rc = M.check_copy("medium check", name, copy, raw, "%s (the returned series)" % rel)
        sys.stdout.write(buf.getvalue())
        sys.stdout.write(err.getvalue())
        print("%s: %s (spec %s, medium content %s)" % (head, "checked" if rc == 0 else "not checked", M.esc(rel), have))
        return 0 if rc == 0 else 1
    finally:
        shutil.rmtree(work, ignore_errors=True)


VERBS = {"check": cmd_check, "section": cmd_section, "verify": cmd_verify, "series-digest": cmd_digest}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if not argv or argv[0] not in VERBS:
        sys.stderr.write("usage: medium_task.py check NAME ROLE | section NAME ROLE HASH RUN | verify NAME HASH RUN | series-digest DIR\n")
        return 2
    return VERBS[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(main())
