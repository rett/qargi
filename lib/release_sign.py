#!/usr/bin/env python3
"""The signing answers of a release and the record of its signature (the part of `qargi release sign|publish|status` that is not shell).

Answers, under `release` in the project's answers file:
  release.sign.key             path of an ssh private key (not a .pub file: that would make ssh-keygen ask an agent)
                               (no namespace answer: release files are signed in the fixed namespace qargi-release-file/1, FILE_NAMESPACE, which
                               lib/owner_sig.py reserves for them, so a file signature is never valid as a tag, a grant or a check record; a stored
                               release.sign.namespace is refused with that name)
  release.sign.files           files to sign, relative to the repository (each gets a FILE.sig next to it)
  release.sign.verify_command  optional argv list, run in the repository after signing (no shell)
  release.assets               files to attach to the GitHub release: names or globs ({version} replaced) relative to the release asset worktree
                               that the release assets verb made, else to the repository
  release.assets_command       the command the release assets verb runs in a clean worktree of the tag to build the release files: a command line
                               (run by bash -c) or a list of words ({version} replaced, no shell)
  release.after_steps          a list of the project's steps after a release, {version} replaced, that the release finish verb prints as "after the release:" lines
                               and records as pending for the release status verb; qargi never runs them. A step is a one-line string (its name is
                               its text, who is the lead, no evidence is required) or an object {name, command, who, evidence}: who is lead or owner,
                               evidence says what shows the step was done (when it is set, the release step verb wants --evidence)
  release.tag_sign             true: the owner signs each release tag with the owner's key; an owner answer (lib/gated_answers.py OWNER_ANSWERS): every
                               change of what it means takes a plan token and the owner's words, and true needs owner.principal and owner.application
  release.notes_file           a file with the release notes, relative to the repository; {version} is replaced (release push warns of the changelog items it does not mention)
  release.version_file, release.version_files, release.changelog.unreleased|released|numbered, release.man_pages, release.test_command, release.preflight,
  release.hotfix_preflight, release.finish_check
                               the layout of what a release updates and runs; lib/release_layout.py describes and checks them

The record is $STATE/release/PROJECT-VERSION.sign.json: the tag's commit, the sha256 of every signed file and of its signature, the owner key that
signed (its receipt: fingerprint, type, flags, the signers file's digest), and the result of the signing and of verify_command. Nothing the person
types (the passphrase or the PIN) ever reaches this file or any argument of it.

  release_sign.py problems AF                    print the problems of the `release` answers; exit 1 if there are any
  release_sign.py config AF [--need-sign]        the same, quiet on success; --need-sign also wants release.sign
  release_sign.py lead-only [assets|sign-tag]    exit 2 in a member run or when QARGI_NESTED is set (for sign-tag also QARGI_ACTOR)
  release_sign.py namespace                      print the namespace release files are signed in (FILE_NAMESPACE)
  release_sign.py assets --af AF --version V --base DIR [--root DIR]... [--asset F]... [--asset-dir D]...
                                                 print "sha256<TAB>absolute path<TAB>path in its root" per file to attach: the release.assets of AF
                                                 (globs expanded), every --asset and every regular file of every --asset-dir. A relative name is taken
                                                 in DIR; the file must be a regular file inside DIR or one of the --root directories (the worktrees of the repository),
                                                 with no .git component in its name or where a symbolic link leads, and no two files may have the same base name.
                                                 With --snapshot DIR each file is read once and copied into DIR under its base name, and the line names the copy
  release_sign.py asset-status AF VERSION        read the names of the assets of a GitHub release on stdin; print a line per entry of release.assets
                                                 ({version} replaced; a glob matched by its base name, with fnmatch): "asset X: present" or "asset X: MISSING from the release"
  release_sign.py after-steps AF VERSION         print the steps of release.after_steps, {version} replaced, as a JSON list of {name, command, who, evidence}
  release_sign.py resolve REPO FILE...           print "sha256<TAB>absolute path<TAB>path in the repository" per file; exit 1 if one is no regular
                                                 file inside the repository
  release_sign.py record --state F --repo R --af AF --project P --version V --commit C --sign-rc N --verify-rc N|none [--signed FILE]
                                                 the record; with FILE (what sign-files wrote) a file or signature that is not what was signed is sign-failed
  release_sign.py check --state F --repo R --af AF --commit C [--upload DIR] [--receipt FILE]
                                                 print the verdict; exit 0 only when the record is ok and still true and the owner's signature of
                                                 every signed file verifies now (owner_verify(): lib/owner_sig.py verify() in qargi-release-file/1, by
                                                 owner.principal with a key the owner signers file, read at that moment, lists now; the record and its
                                                 digests alone are not enough). With DIR (the snapshot of what publish uploads): an asset named as a
                                                 signed file or its .sig must be it, the file and the .sig verified are the snapshot's copies when they
                                                 are there, and when a signed file is a checksum manifest (sha256sum's lines) every other asset must be
                                                 listed in one by name and sha256. With FILE (a new file) the receipts of those verifications and the
                                                 signers file read ({signers_path, signers_sha256, unprotected, files})
  release_sign.py sign-tag --af AF --repo R --key KEY --target C --tag V --tagger IDENT --lines FILE --out FILE
                                                 the owner's signature of the release tag V on the commit C (release sign-tag): lib/owner_sig.py sign() in
                                                 the namespace git, by owner.principal with the key file KEY, under the owner signers file (fixed place); the
                                                 lines of FILE are shown with what is signed before the key is asked. Writes the signed tag object (for git
                                                 mktag) to the new file --out and prints the receipt as one JSON line; a refusal is `qargi: the owner
                                                 signature is refused [CODE]: ...`, exit 1 (2 for a member run or a nested call)
  release_sign.py verify-tag --af AF --repo R --git-dir D --oid OID --tag V --target C
                                                 the owner's signature on the tag object OID by its id (lib/owner_sig.py verify_object): an annotated tag
                                                 of exactly V on exactly C, by owner.principal with a key listed now; prints the receipt as one JSON line
  release_sign.py sign-files --af AF --repo REPO --root R --key KEY --lines FILE --out FILE
                                                 the owner's signature of every file of release.sign.files under R (release sign): lib/owner_sig.py
                                                 sign() in the namespace qargi-release-file/1, by owner.principal with the key file KEY; each file read once,
                                                 shown (with the lines of FILE) before the key is asked, and FILE.sig written whole; the digests of what
                                                 was signed go to the new file --out. A refusal is as for sign-tag, and removes the signatures of the run
  release_sign.py verify-run --root R --repo REPO --key KEY -- COMMAND...
                                                 release.sign.verify_command, confined: an environment built from nothing, a private HOME, stdin
                                                 /dev/null, no terminal (its output through a pipe, shown with `  | `), and where /usr/bin/bwrap or /bin/bwrap
                                                 can make its namespaces a new /dev with only the standard nodes, no network, empty tmpfs over /tmp, /var/tmp,
                                                 /run and the home directories, R and REPO read-only and KEY hidden; exits with the command's status
  The three owner commands and check read the owner signers file at its fixed place. main(argv, trust=, sign_context=) takes a scratch trust root and a sign context
  (tests/owner_sig_harness.py) from a test by function argument; no option or variable of the command line does.
"""
import fnmatch, glob, hashlib, json, os, re, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import release_layout   # the layout answers of a release (release_layout.LAYOUT_KEYS)

CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
RELEASE_KEYS = ("sign", "assets", "notes_file", "assets_command", "after_steps", "tag_sign") + release_layout.LAYOUT_KEYS
STEP_KEYS = ("name", "command", "who", "evidence")
STEP_WHO = ("lead", "owner")
SIGN_KEYS = ("key", "files", "verify_command")
FILE_NAMESPACE = "qargi-release-file/1"   # lib/owner_sig.py NS_FILE: the one namespace of release file signatures (no answer changes it)


def rel_ok(p):
    """A path inside the repository, as a name: relative, normal, no control character, nothing the gh asset label syntax (#) or an option (-) could use."""
    return (isinstance(p, str) and p != "" and not p.startswith(("/", "-", "~")) and not CTRL_RE.search(p) and "#" not in p
            and os.path.normpath(p) == p and not p.startswith("../") and p != "..")


def line_ok(x, limit=500):
    """A non-empty one-line string of at most `limit` characters."""
    return isinstance(x, str) and bool(x.strip()) and len(x) <= limit and not CTRL_RE.search(x)


def step_problems(a):
    """The problems of release.after_steps: a list of one-line strings, or of objects {name, command, who, evidence}; the names are distinct."""
    shape = ("release.after_steps: a list of steps, each a one-line string (a command or a reminder, its text is its name) or an object "
             "{name, command, who (lead|owner), evidence}; {version} replaced; printed by release finish and never run")
    if not isinstance(a, list):
        return [shape]
    out, names = [], []
    for i, x in enumerate(a):
        where = "release.after_steps[%d]" % i
        if isinstance(x, str):
            if not line_ok(x):
                out.append("%s: a non-empty one-line string of at most 500 characters" % where)
            names.append(x)
        elif isinstance(x, dict):
            for k in x:
                if k not in STEP_KEYS:
                    out.append("%s.%s: unknown key (%s)" % (where, k, ", ".join(STEP_KEYS)))
            if not line_ok(x.get("name"), 200):
                out.append("%s.name: a non-empty one-line string of at most 200 characters" % where)
            else:
                names.append(x["name"])
            for k in ("command", "evidence"):
                if k in x and not line_ok(x[k]):
                    out.append("%s.%s: a non-empty one-line string of at most 500 characters" % (where, k))
            if "who" in x and x["who"] not in STEP_WHO:
                out.append("%s.who: %s" % (where, " or ".join(STEP_WHO)))
        else:
            out.append("%s: a one-line string or an object {name, command, who, evidence}" % where)
    for n in sorted({n for n in names if names.count(n) > 1}):
        out.append("release.after_steps: the name %r is used twice (the names are what release step is given)" % n)
    return out


def steps(rel, version):
    """The steps of release.after_steps as objects {name, command, who, evidence}, {version} replaced; a string is a step of that name, who lead."""
    out = []
    given = rel.get("after_steps") if isinstance(rel, dict) else None
    for x in (given if isinstance(given, list) else []):
        if not isinstance(x, (str, dict)):
            continue
        d = {"name": x} if isinstance(x, str) else dict(x)
        out.append({k: str(d.get(k) or ("lead" if k == "who" else "")).replace("{version}", version) for k in STEP_KEYS})
    return out


def problems(rel):
    """The problems of the `release` answers (a value, or None when the answers have none)."""
    out = []
    if rel is None:
        return out
    if not isinstance(rel, dict):
        return ["release: an object like {%s}" % ", ".join(RELEASE_KEYS)]
    for k in rel:
        if k not in RELEASE_KEYS:
            out.append("release.%s: unknown key (%s)" % (k, ", ".join(RELEASE_KEYS)))
    if "assets" in rel:
        a = rel["assets"]
        if not (isinstance(a, list) and all(rel_ok(x) for x in a) and len(set(a)) == len(a)):
            out.append("release.assets: a list of distinct file names or globs relative to the release asset worktree, else the repository ({version} stands for the version; no .., no #, not starting with - or /)")
    if "assets_command" in rel:
        c = rel["assets_command"]
        if not ((isinstance(c, str) and c.strip() and not CTRL_RE.search(c))
                or (isinstance(c, list) and c and all(isinstance(x, str) and x and "\x00" not in x for x in c))):
            out.append("release.assets_command: the command that builds the release files, a command line or a list of words ({version} replaced in a list), run in a clean worktree of the tag (for example [\"make\", \"dist\"])")
    if "after_steps" in rel:
        out.extend(step_problems(rel["after_steps"]))
    if "notes_file" in rel:
        n = rel["notes_file"]
        if not (isinstance(n, str) and rel_ok(n.replace("{version}", "0.0.0"))):
            out.append("release.notes_file: a file name relative to the repository, {version} standing for the version (no .., no #, not starting with - or /)")
    if "tag_sign" in rel and not isinstance(rel["tag_sign"], bool):
        out.append("release.tag_sign: true or false (false when absent): true has the owner sign each release tag with the owner's key")
    out.extend(release_layout.problems(rel))
    if "sign" in rel:
        s = rel["sign"]
        if not isinstance(s, dict):
            out.append("release.sign: an object like {key, files, verify_command}")
            return out
        for k in s:
            if k == "namespace":
                out.append("release.sign.namespace: not an answer: release files are signed in the fixed namespace %s, which no other "
                           "signature uses (remove it from the answers)" % FILE_NAMESPACE)
            elif k not in SIGN_KEYS:
                out.append("release.sign.%s: unknown key (%s)" % (k, ", ".join(SIGN_KEYS)))
        k = s.get("key")
        if not (isinstance(k, str) and k and not CTRL_RE.search(k) and (k.startswith(("/", "~/"))) and not k.endswith(".pub")):
            out.append("release.sign.key: the path of an ssh private key, absolute or starting with ~/ (not a .pub file)")
        f = s.get("files")
        if not (isinstance(f, list) and f and all(rel_ok(x) for x in f) and len(set(f)) == len(f)):
            out.append("release.sign.files: a non-empty list of distinct file names relative to the repository (for example dist/release/SHA256SUMS)")
        v = s.get("verify_command")
        if v is not None and not (isinstance(v, list) and v and all(isinstance(x, str) and x and "\x00" not in x for x in v)):
            out.append("release.sign.verify_command: a command as a list of words, run without a shell (for example [\"make\", \"release-verify\"])")
    return out


def load_release(af):
    try:
        with open(af, encoding="utf-8") as f:
            return (json.load(f) or {}).get("release")
    except (OSError, ValueError):
        return None


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def resolve(repo, name):
    """(absolute real path, name in the repository) of a regular file inside repo; ValueError says why not. An absolute name is accepted when it is inside."""
    root = os.path.realpath(repo)
    if CTRL_RE.search(name) or "#" in name or name == "":
        raise ValueError("%s: not a usable file name" % name.encode("unicode_escape").decode())
    full = os.path.realpath(os.path.join(root, name))
    if not full.startswith(root + os.sep):
        raise ValueError("%s: not inside the repository %s" % (name, root))
    if not os.path.isfile(full):
        raise ValueError("%s: not a file (build it first)" % name)
    return full, os.path.relpath(full, root)


def has_git_part(path):
    """Whether a path has a component named .git (any case): git's own files (a worktree's .git file, the config, the hooks) are never release assets."""
    return any(p.lower() == ".git" for p in re.split(r"[/\\]+", path))


def resolve_in(roots, base, name):
    """(absolute real path, name in its root) of a regular file named NAME (taken in BASE when relative) that lies inside one of ROOTS;
    the root is the deepest one that holds it. ValueError says why not."""
    if name == "" or CTRL_RE.search(name) or "#" in name:
        raise ValueError("%s: not a usable file name" % name.encode("unicode_escape").decode())
    if has_git_part(name):
        raise ValueError("%s: a .git component: the files of git's own directory are not release files" % name)
    full = os.path.realpath(os.path.join(base, name))
    held = [r for r in roots if full.startswith(r + os.sep)]
    if not held or "#" in full:
        raise ValueError("%s: not inside the repository or one of its worktrees" % name)
    if any(has_git_part(os.path.relpath(full, r)) for r in held):   # reached through a symbolic link, or a glob
        raise ValueError("%s: it is %s, which has a .git component: the files of git's own directory are not release files" % (name, full))
    if not os.path.isfile(full):
        raise ValueError("%s: not a file (build it first)" % name)
    return full, os.path.relpath(full, max(held, key=len))


def asset_files(a, af, version):
    """The files to attach, in order and without repeats: [(absolute path, name in its root)]. ValueError says which name cannot be used."""
    base = os.path.realpath(a["--base"][0])
    roots = sorted({base} | {os.path.realpath(r) for r in a.get("--root", [])})
    out, seen, names = [], set(), {}

    def add(full, rel):
        if full in seen:
            return
        other = names.setdefault(os.path.basename(full), full)   # gh names an asset by its base name: two files of one base name would be one asset, or a refusal
        if other != full:
            raise ValueError("%s and %s have the same base name %s: an asset is named by it, so only one of them can be attached" % (other, full, os.path.basename(full)))
        seen.add(full)
        out.append((full, rel))
    for pat in ((load_release(af) or {}).get("assets") or []):
        pat = pat.replace("{version}", version)
        if not glob.has_magic(pat):
            add(*resolve_in(roots, base, pat))
            continue
        hits = sorted(glob.glob(os.path.join(glob.escape(base), pat), recursive=True))
        files = [h for h in hits if os.path.isfile(h)]
        if not files:
            raise ValueError("release.assets %s: no file matches in %s (build the release files first)" % (pat, base))
        for h in files:
            add(*resolve_in(roots, base, os.path.relpath(h, base)))
    for name in a.get("--asset", []):
        add(*resolve_in(roots, base, name))
    for d in a.get("--asset-dir", []):
        if d == "" or CTRL_RE.search(d):
            raise ValueError("%s: not a usable directory name" % d.encode("unicode_escape").decode())
        full = os.path.realpath(os.path.join(base, d))
        if not any(full == r or full.startswith(r + os.sep) for r in roots):
            raise ValueError("%s: not inside the repository or one of its worktrees" % d)
        if not os.path.isdir(full):
            raise ValueError("%s: not a directory" % d)
        files = [e for e in sorted(os.listdir(full)) if os.path.isfile(os.path.join(full, e))]
        if not files:
            raise ValueError("%s: no regular file in it" % d)
        for e in files:
            add(*resolve_in(roots, base, os.path.join(full, e)))
    return out


def sig_hash(full):
    p = full + ".sig"
    return sha256(p) if os.path.isfile(p) else None


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def args_of(argv, names, flags=()):
    out, i = {}, 0
    while i < len(argv):
        a = argv[i]
        if a in flags:
            out[a] = True
            i += 1
        elif a in names and i + 1 < len(argv):
            out[a] = argv[i + 1]
            i += 2
        else:
            raise SystemExit("qargi: release_sign.py: unexpected argument %s" % a)
    return out


def sign_files(af, repo):
    s = (load_release(af) or {}).get("sign") or {}
    return [resolve(repo, n) for n in s.get("files", [])]


def cmd_record(argv):
    a = args_of(argv, ("--state", "--repo", "--af", "--project", "--version", "--commit", "--sign-rc", "--verify-rc", "--signed"))
    s = (load_release(a["--af"]) or {}).get("sign") or {}
    signed = {}
    if a.get("--signed"):
        try:
            with open(a["--signed"], encoding="utf-8") as f:
                signed = json.load(f)
        except (OSError, ValueError):
            signed = {}
    files, result = {}, "ok"
    for full, rel in sign_files(a["--af"], a["--repo"]):
        files[rel] = {"sha256": sha256(full), "sig_sha256": sig_hash(full)}
        if files[rel]["sig_sha256"] is None:
            result = "sign-failed"
        if files[rel] != (signed.get("files") or {}).get(rel):   # the bytes signed, and the signature written, are the ones there now
            result = "sign-failed"
    if a["--sign-rc"] != "0":
        result = "sign-failed"
    elif a["--verify-rc"] != "none" and a["--verify-rc"] != "0":
        result = "verify-failed"
    rec = {"schema": 1, "project": a["--project"], "version": a["--version"], "commit": a["--commit"], "at": now(), "result": result,
           "namespace": FILE_NAMESPACE, "key": s.get("key"), "verify_command": s.get("verify_command"),
           "verify_exit": None if a["--verify-rc"] == "none" else int(a["--verify-rc"]), "files": files, "owner": signed.get("receipt")}
    os.makedirs(os.path.dirname(a["--state"]), exist_ok=True)
    tmp = a["--state"] + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(rec, f, indent=1)
        f.write("\n")
    os.replace(tmp, a["--state"])
    print(result)
    return 0 if result == "ok" else 1


def cmd_check(argv, trust=None):
    a = args_of(argv, ("--state", "--repo", "--af", "--commit", "--upload", "--receipt"))
    try:
        with open(a["--state"], encoding="utf-8") as f:
            rec = json.load(f)
    except (OSError, ValueError):
        print("no signature is recorded")
        return 1
    s = (load_release(a["--af"]) or {}).get("sign") or {}
    if rec.get("result") != "ok":
        print("the last signing ended with %s" % rec.get("result"))
        return 1
    if rec.get("commit") != a["--commit"]:
        print("the signature was made at another commit than the tag")
        return 1
    if (rec.get("namespace"), rec.get("key"), rec.get("verify_command")) != (FILE_NAMESPACE, s.get("key"), s.get("verify_command")) \
            or sorted(rec.get("files", {})) != sorted(s.get("files", [])):
        print("release.sign changed since the signature was made")
        return 1
    try:
        cur = {rel: (sha256(full), sig_hash(full)) for full, rel in sign_files(a["--af"], a["--repo"])}
    except ValueError as e:
        print("a signed file is gone: %s" % e)
        return 1
    for rel, h in rec["files"].items():
        if cur[rel][0] != h["sha256"]:
            print("%s changed since it was signed" % rel)
            return 1
        if cur[rel][1] != h["sig_sha256"]:
            print("%s.sig changed since it was recorded" % rel)
            return 1
    notes = []
    if a.get("--upload"):
        try:
            problems, notes = coverage(rec, a["--af"], a["--repo"], a["--upload"])
        except (OSError, ValueError) as e:
            problems = ["a signed file cannot be read: %s" % e]
        if problems:
            print("; ".join(problems))
            return 1
    import owner_sig as O
    try:
        signers, receipts = owner_verify(rec, a["--af"], a["--repo"], a.get("--upload"), trust)
    except O.OwnerSigError as e:
        print("%s: the owner signature is refused [%s]: %s" % (e.rel, e.code, str(e)[len(e.code) + 2:]) if hasattr(e, "rel")
              else "the owner signature is refused [%s]: %s" % (e.code, str(e)[len(e.code) + 2:]))
        return 1
    except (OSError, ValueError) as e:
        print("the owner signature is not verified: %s" % e)
        return 1
    keys = sorted({"%s %s (%s)" % (r["key_type"], r["key_fingerprint"], r["note"]) for r in receipts.values()})
    print("signed and verified at %s (%s); the owner signature of each verified now: %s, against %s (sha256 %s)%s"
          % (rec["at"], ", ".join(sorted(rec["files"])), ", ".join(keys), signers.path, signers.sha256, "".join("; " + n for n in notes)))
    if a.get("--receipt"):
        fd = os.open(a["--receipt"], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"signers_path": signers.path, "signers_sha256": signers.sha256, "unprotected": signers.unprotected,
                       "files": {rel: {k: r[k] for k in RECEIPT_KEEP if k in r} for rel, r in receipts.items()}}, f, sort_keys=True)
    return 0


def _as_uploaded(upload, name, path):
    """The bytes publish uploads as NAME: the copy in the snapshot directory UPLOAD when it is there, else the file PATH; read once."""
    snap = os.path.join(upload, name) if upload else None
    return read_once(snap if snap and os.path.lexists(snap) else path)


def owner_verify(rec, af, root, upload=None, trust=None):
    """(signers, {name: receipt}): the owner's signature of every file of release.sign.files verified again, now, by lib/owner_sig.py verify() in
    the namespace qargi-release-file/1, for owner.principal and owner.application, against the owner signers file read at this moment (TRUST: as
    for sign-files, tests only). The file and its FILE.sig are taken as publish uploads them: the copies in the snapshot directory UPLOAD when they
    are there, else the files under ROOT, each read once; the file must still be the bytes the record REC says were signed. A record and matching
    digests are not a signature: a FILE.sig that is missing, forged, without the touch and the PIN a security key must report, of another
    namespace or by a key the file does not list now refuses (OwnerSigError, with .rel the file's name; ValueError for a file that changed)."""
    import owner_sig as O
    principal, application = owner_of(af, tag_sign=False)
    signers, _ = _owner_signers(O, root, trust)
    out = {}
    for full, rel in sign_files(af, root):
        base = os.path.basename(rel)
        data = _as_uploaded(upload, base, full)
        if hashlib.sha256(data).hexdigest() != (rec["files"].get(rel) or {}).get("sha256"):
            raise ValueError("%s changed since it was signed" % rel)
        try:
            sig = _as_uploaded(upload, base + ".sig", full + ".sig")
        except FileNotFoundError:
            raise ValueError("%s.sig is missing: there is no signature of %s to verify (qargi release sign makes it)" % (rel, rel)) from None
        try:
            out[rel] = O.verify(data, sig, signers=signers, principal=principal, namespace=FILE_NAMESPACE, application=application)
        except O.OwnerSigError as e:
            e.rel = rel
            raise
    return signers, out


# ---- what publish uploads: a private snapshot of the exact bytes, and their coverage by the signature ---------------------------------------------

SUM_RE = re.compile(r"([0-9a-f]{64}) [ *](\S(?:.*\S)?)\Z")   # a line of sha256sum: the digest, a space, a space or *, the name


def snapshot(files, directory):
    """Copy each (absolute path, name in its root) of FILES into DIRECTORY under its base name (the name gh gives the asset), each read once:
    [(sha256 of the bytes copied, the copy, the name)]. Hashing, checking and uploading then all use the copy."""
    out = []
    for full, rel in files:
        data = read_once(full)
        dest = os.path.join(directory, os.path.basename(full))
        fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        out.append((hashlib.sha256(data).hexdigest(), dest, rel))
    return out


def manifest_entries(data, rel):
    """{base name: sha256} of a checksum manifest (the lines of sha256sum, `SHA256  NAME` or `SHA256 *NAME`; blank lines skipped), or None when
    DATA has no such line. ValueError for a file that is partly one, or that lists one name with two digests."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    lines = [(n, ln.rstrip("\r")) for n, ln in enumerate(text.split("\n"), 1) if ln.strip()]
    hits = [(n, SUM_RE.match(ln)) for n, ln in lines]
    if not any(m for _, m in hits):
        return None
    out = {}
    for n, m in hits:
        if not m:
            raise ValueError("%s is a checksum manifest, but its line %d is not `SHA256  NAME`: it cannot say what it covers" % (rel, n))
        name = os.path.basename(m.group(2))     # an asset is named by its base name
        if out.get(name, m.group(1)) != m.group(1):
            raise ValueError("%s lists %s twice, with two digests" % (rel, name))
        out[name] = m.group(1)
    return out


def coverage(rec, af, root, upload):
    """(problems, notes) of the files in the snapshot directory UPLOAD against the signature record REC: an asset named as a signed file (or its
    .sig) must be that file (or that signature) as recorded; when a signed file is a checksum manifest, every other asset must be listed in a signed
    manifest by its name with its sha256, and nothing else is uploaded. The signed files are read once from ROOT, and each must still be what was
    signed before its lines count."""
    allowed, manifests = {}, {}
    for full, rel in sign_files(af, root):
        h = rec["files"].get(rel) or {}
        data = read_once(full)
        if hashlib.sha256(data).hexdigest() != h.get("sha256"):
            return ["%s changed since it was signed" % rel], []
        base = os.path.basename(rel)
        allowed[base], allowed[base + ".sig"] = h.get("sha256"), h.get("sig_sha256")
        try:
            m = manifest_entries(data, rel)
        except ValueError as e:
            return [str(e)], []
        if m is not None:
            manifests[rel] = m
    problems, by_manifest = [], 0
    for name in sorted(os.listdir(upload)):
        digest = sha256(os.path.join(upload, name))
        if name in allowed:
            if digest != allowed[name]:
                problems.append("the asset %s (sha256 %s) is not the %s that was signed" % (name, digest, "signature" if name.endswith(".sig") else "file"))
            continue
        if not manifests:
            continue
        listed = {rel: m[name] for rel, m in manifests.items() if name in m}
        if not listed:
            problems.append("the asset %s is in no signed checksum manifest (%s): with a signed manifest, only what it lists is uploaded"
                            % (name, ", ".join(sorted(manifests))))
        elif any(d != digest for d in listed.values()):
            problems.append("the asset %s has sha256 %s, and the signed manifest %s lists %s" % (name, digest, ", ".join(sorted(listed)),
                                                                                               ", ".join(sorted(set(listed.values())))))
        else:
            by_manifest += 1
    notes = []
    if manifests:
        notes.append("%d asset(s) covered by the signed checksum manifest %s, name and sha256" % (by_manifest, ", ".join(sorted(manifests))))
    return problems, notes


# ---- the owner's signed release tag (release.tag_sign: release sign-tag and the push plan of release finish) ----------------------------

TAG_NAME_RE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+\Z")
OID_RE = re.compile(r"[0-9a-f]{40}([0-9a-f]{24})?\Z")
TAGGER_RE = re.compile(r"[^<>\n]*<[^<>\n]*> [0-9]{1,20} [+-][0-9]{4}\Z")


def owner_of(af, tag_sign=True):
    """(principal, application) of the owner answers of the answers file AF; ValueError when they are missing, or with TAG_SIGN when release.tag_sign
    is not true (a tag signed under it is still verified after it was turned off)."""
    try:
        with open(af, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        raise ValueError("the answers file %s cannot be read" % af)
    doc = doc if isinstance(doc, dict) else {}
    rel = doc.get("release") if isinstance(doc.get("release"), dict) else {}
    own = doc.get("owner") if isinstance(doc.get("owner"), dict) else {}
    if tag_sign and rel.get("tag_sign") is not True:
        raise ValueError("release.tag_sign is not true: the release tags of this project are not signed by the owner")
    p, a = own.get("principal"), own.get("application")
    if not (isinstance(p, str) and p and isinstance(a, str) and a):
        raise ValueError("release.tag_sign needs owner.principal and owner.application (qargi project validate names what is missing)")
    return p, a


def tag_payload(target, name, tagger):
    """The bytes the owner signs for the release tag NAME on the commit TARGET (a full object id): an annotated tag object without its signature,
    `object TARGET`, `type commit`, `tag NAME`, `tagger TAGGER` (git var GIT_COMMITTER_IDENT), a blank line and the message NAME, as git tag -a NAME
    -m NAME writes it. The signature is appended to the message (git's form of a signed tag), and git mktag writes the object."""
    if not (isinstance(target, str) and OID_RE.match(target)):
        raise ValueError("the target of the tag is a full commit id, not %r" % (target,))
    if not (isinstance(name, str) and TAG_NAME_RE.match(name)):
        raise ValueError("the tag name is a version like 0.1.1, not %r" % (name,))
    if not (isinstance(tagger, str) and TAGGER_RE.match(tagger)):
        raise ValueError("the tagger is NAME <EMAIL> SECONDS ZONE (git var GIT_COMMITTER_IDENT), not %r" % (tagger,))
    return ("object %s\ntype commit\ntag %s\ntagger %s\n\n%s\n" % (target, name, tagger, name)).encode("utf-8")


def _owner_signers(O, repo, trust):
    """The owner signers snapshot and the automated keys it was checked against. TRUST is for tests only (a scratch root, the home below it and its
    owner's uid, passed by function argument); every command line leaves it None: /etc/qargi/owner_signers, else the qargi home's."""
    t = trust or {}
    automated = O.automated_keys(repo=repo)
    return O.read_signers(automated=automated, root=t.get("root", "/"), home=t.get("home"), root_uid=t.get("root_uid", 0)), automated


def _lines(path):
    with open(path, encoding="utf-8") as f:
        return [ln.rstrip("\n") for ln in f if ln.strip()]


def cmd_sign_tag(argv, trust=None, context=None):
    """sign-tag: the owner's signature of the release tag, through lib/owner_sig.py sign() in the namespace git (a terminal, the installed code, the
    fixed key tool and a minimal environment; touch and PIN for an sk key). Writes the whole tag object (payload and signature) to --out, a new file of
    mode 0600, and prints the receipt as one JSON line."""
    a = args_of(argv, ("--af", "--repo", "--key", "--target", "--tag", "--tagger", "--lines", "--out"))
    for k in ("--af", "--repo", "--key", "--target", "--tag", "--tagger", "--lines", "--out"):
        if k not in a:
            raise ValueError("sign-tag needs %s" % k)
    import owner_sig as O
    principal, app = owner_of(a["--af"])
    payload = tag_payload(a["--target"], a["--tag"], a["--tagger"])
    signers, automated = _owner_signers(O, a["--repo"], trust)
    armored, receipt = O.sign(a["--key"], O.NS_GIT, payload, signers=signers, principal=principal, automated=automated, environ=os.environ,
                              application=app, lines=_lines(a["--lines"]), git_object=True, context=context)
    fd = os.open(a["--out"], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(payload + armored)
    print(json.dumps(receipt, sort_keys=True))
    return 0


def cmd_verify_tag(argv, trust=None):
    """verify-tag: the owner's signature on the tag object --oid of the repository --git-dir, by its object id (lib/owner_sig.py verify_object: the
    object read with replacement objects off and its id recomputed, an annotated tag of exactly --tag on exactly --target, signed in the namespace git
    by owner.principal with an owner key listed now). Prints the receipt as one JSON line."""
    a = args_of(argv, ("--af", "--repo", "--git-dir", "--oid", "--tag", "--target"))
    for k in ("--af", "--repo", "--git-dir", "--oid", "--tag", "--target"):
        if k not in a:
            raise ValueError("verify-tag needs %s" % k)
    import owner_sig as O
    principal, app = owner_of(a["--af"], tag_sign=False)
    signers, _ = _owner_signers(O, a["--repo"], trust)
    receipt = O.verify_object(a["--git-dir"], a["--oid"], "tag", signers=signers, principal=principal, application=app, tag_name=a["--tag"],
                              target=a["--target"])
    print(json.dumps(receipt, sort_keys=True))
    return 0


# ---- release files: the owner's signature (release sign) and the confined verify_command -------------------------------------------------------

BWRAP = ("/usr/bin/bwrap", "/bin/bwrap")   # the sandbox of verify_command, from a fixed place (never a PATH lookup)
VERIFY_ENV = {"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C", "TZ": "UTC", "TERM": "dumb"}
VERIFY_HOME = "/tmp/home"                  # HOME inside the sandbox (an empty tmpfs)


def read_once(path):
    """The bytes of the regular file PATH, read once through one descriptor that does not follow a symbolic link at the last component."""
    import stat
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("%s: not a regular file" % path)
        chunks = []
        while True:
            b = os.read(fd, 1 << 20)
            if not b:
                return b"".join(chunks)
            chunks.append(b)
    finally:
        os.close(fd)


def write_whole(path, data, mode=0o644):
    """DATA as the file PATH: a new temporary file beside it, renamed over it, so a reader sees the old file or the new one, never a part."""
    tmp = "%s.tmp.%d" % (path, os.getpid())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, mode)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


RECEIPT_KEEP = ("principal", "key_fingerprint", "key_type", "software_key", "note", "flags", "signers_path", "signers_sha256", "unprotected", "verified_at")


def cmd_sign_files(argv, trust=None, context=None):
    """sign-files: the owner's signature of every file of release.sign.files under --root, each through lib/owner_sig.py sign() in the fixed namespace
    qargi-release-file/1, by owner.principal with the key file --key, under the owner signers file (fixed place). Each file is read once: the bytes shown,
    signed and verified are the bytes whose sha256 goes to --out (a new file of mode 0600: {files: {NAME: {sha256, sig_sha256}}, receipt}), and FILE.sig
    is written whole. A FILE.sig an earlier run left is removed first; when a file is refused, the signatures this run wrote are removed again and --out
    is not written."""
    a = args_of(argv, ("--af", "--repo", "--root", "--key", "--lines", "--out"))
    for k in ("--af", "--repo", "--root", "--key", "--lines", "--out"):
        if k not in a:
            raise ValueError("sign-files needs %s" % k)
    import owner_sig as O
    principal, app = owner_of(a["--af"], tag_sign=False)
    files = sign_files(a["--af"], a["--root"])
    if not files:
        raise ValueError("release.sign.files names nothing to sign")
    signers, automated = _owner_signers(O, a["--repo"], trust)
    context_lines = _lines(a["--lines"])
    for full, _ in files:
        try:
            os.unlink(full + ".sig")
        except FileNotFoundError:
            pass
    wrote, out, receipt = [], {}, {}
    try:
        for full, rel in files:
            payload = read_once(full)
            armored, receipt = O.sign(a["--key"], O.NS_FILE, payload, signers=signers, principal=principal, automated=automated,
                                      environ=os.environ, application=app, name=rel, lines=context_lines, context=context)
            write_whole(full + ".sig", armored)
            wrote.append(full + ".sig")
            out[rel] = {"sha256": hashlib.sha256(payload).hexdigest(), "sig_sha256": hashlib.sha256(armored).hexdigest()}
    except BaseException:
        for p in wrote:
            try:
                os.unlink(p)
            except OSError:
                pass
        raise
    fd = os.open(a["--out"], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"files": out, "receipt": {k: receipt[k] for k in RECEIPT_KEEP if k in receipt}}, f, sort_keys=True)
    print("signed %d file(s) with the owner key %s %s (%s)" % (len(out), receipt.get("key_type"), receipt.get("key_fingerprint"), receipt.get("note")))
    return 0


def find_bwrap(candidates=BWRAP):
    for p in candidates:
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


def bwrap_works(bwrap):
    """Whether bwrap can make the namespaces of the sandbox on this host (a host without unprivileged user namespaces cannot)."""
    import subprocess
    try:
        return subprocess.run([bwrap, "--unshare-all", "--die-with-parent", "--ro-bind", "/", "/", "--dev", "/dev", "--", "/bin/sh", "-c", "exit 0"],
                              env=dict(VERIFY_ENV), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def verify_argv(bwrap, root, repo, key, homes, command):
    """The bwrap command line of verify_command: / read-only, a new /dev with only the standard nodes (no security key, no hidraw or usb device), a new
    /proc, empty tmpfs over /tmp, /var/tmp, /run and every home directory (no agent socket, no ~/.ssh, no qargi state), then ROOT and REPO bound back
    read-only (what was signed cannot change), the key file hidden (/dev/null bound over it), new user, pid, network, ipc and uts namespaces, a new session (no
    controlling terminal), death with the caller."""
    argv = [bwrap, "--unshare-all", "--die-with-parent", "--new-session", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc"]
    for d in ("/tmp", "/var/tmp", "/run") + tuple(homes):
        if os.path.isdir(d):
            argv += ["--tmpfs", d]
    argv += ["--dir", VERIFY_HOME]
    for d in sorted({os.path.realpath(repo), os.path.realpath(root)}, key=len):
        argv += ["--ro-bind", d, d]
    if key and os.path.lexists(key):
        argv += ["--ro-bind", "/dev/null", os.path.abspath(key)]
    return argv + ["--chdir", os.path.realpath(root), "--"] + list(command)


def cmd_verify_run(argv, bwraps=BWRAP):
    """verify-run --root R --repo REPO --key KEY -- COMMAND...: release.sign.verify_command, after signing has ended, confined: an environment built
    from nothing (VERIFY_ENV and a private HOME), stdin /dev/null, no terminal (a new session; its output comes through a pipe and is shown with a
    `  | ` prefix), and under bwrap when the host can make its namespaces (verify_argv). Without it the command still gets the environment and no
    terminal, and can reach this user's files and the device nodes: that is said. Exits with the command's status."""
    import subprocess, shutil, tempfile
    if "--" not in argv:
        raise ValueError("verify-run needs -- COMMAND")
    i = argv.index("--")
    a, command = args_of(argv[:i], ("--root", "--repo", "--key")), argv[i + 1:]
    if not command or not all(k in a for k in ("--root", "--repo", "--key")):
        raise ValueError("verify-run needs --root, --repo, --key and -- COMMAND")
    env = dict(VERIFY_ENV)
    bwrap = find_bwrap(bwraps)
    scratch = None
    if bwrap and bwrap_works(bwrap):
        import pwd
        homes = {os.path.realpath(h) for h in (os.environ.get("HOME"), pwd.getpwuid(os.getuid()).pw_dir) if h and os.path.isdir(h)}
        env["HOME"] = VERIFY_HOME
        run = verify_argv(bwrap, a["--root"], a["--repo"], a["--key"], sorted(homes), command)
        print("verify_command runs in a sandbox (bwrap): no device but the standard ones, no network, an empty home, /tmp and /run, the key file hidden, "
              "the files read-only, a minimal environment and no terminal")
        cwd = "/"
    else:
        scratch = tempfile.mkdtemp(prefix="release-verify.")
        env["HOME"] = scratch
        run = list(command)
        cwd = a["--root"]
        print("verify_command runs with a minimal environment and no terminal, without a sandbox (%s): it can still read this user's files and "
              "reach the device nodes; a security key would still need its touch" % ("bwrap cannot make its namespaces here" if bwrap else "no bwrap on this host"))
    try:
        p = subprocess.Popen(run, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             start_new_session=True, close_fds=True)
    except OSError as e:
        if scratch:
            shutil.rmtree(scratch, ignore_errors=True)
        print("  | cannot run %s: %s" % (command[0], e.strerror or e))
        return 127
    try:
        for line in p.stdout:
            sys.stdout.write("  | " + line.decode("utf-8", "replace").rstrip("\n") + "\n")
            sys.stdout.flush()
        return p.wait()
    finally:
        if scratch:
            shutil.rmtree(scratch, ignore_errors=True)


def owner_cmd(cmd, rest, trust=None, context=None):
    """sign-tag, verify-tag or sign-files; an owner signature refused is exit 1 with `qargi: [CODE] ...` (2 for a member run or a nested call,
    sign-context)."""
    import owner_sig as O
    run = {"sign-tag": lambda: cmd_sign_tag(rest, trust, context), "verify-tag": lambda: cmd_verify_tag(rest, trust),
           "sign-files": lambda: cmd_sign_files(rest, trust, context)}[cmd]
    try:
        return run()
    except O.OwnerSigError as e:
        print("qargi: the owner signature is refused [%s]: %s" % (e.code, str(e)[len(e.code) + 2:]), file=sys.stderr)
        return 2 if e.code == "sign-context" else 1
    except (ValueError, OSError) as e:
        print("qargi: %s" % e, file=sys.stderr)
        return 1


def main(argv, trust=None, sign_context=None):
    if not argv:
        print(__doc__, file=sys.stderr)
        return 2
    cmd, rest = argv[0], argv[1:]
    if cmd in ("sign-tag", "verify-tag", "sign-files"):
        return owner_cmd(cmd, rest, trust, sign_context)
    if cmd == "verify-run":
        try:
            return cmd_verify_run(rest)
        except ValueError as e:
            print("qargi: %s" % e, file=sys.stderr)
            return 2
    if cmd in ("problems", "config"):
        if not rest:
            return 2
        flags = [x for x in rest[1:] if x != "--need-sign"]
        if flags:
            return 2
        rel = load_release(rest[0])
        found = problems(rel)
        if "--need-sign" in rest and not (isinstance(rel, dict) and "sign" in rel):
            found.append("release.sign is not set: qargi project set PROJECT release.sign '{\"key\": ..., \"files\": [...]}'")
        if found:
            print("\n".join(found), file=sys.stderr if cmd == "config" else sys.stdout)
            return 1
        return 0
    if cmd == "namespace":
        if rest:
            return 2
        print(FILE_NAMESPACE)
        return 0
    if cmd == "lead-only":
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import marshal_refs
        if os.environ.get("QARGI_NESTED") or marshal_refs.in_member_run() or (rest == ["sign-tag"] and os.environ.get("QARGI_ACTOR")):
            if rest == ["sign-tag"]:
                print("qargi: release sign-tag is not available in a member run or a nested call: the owner signs the release tag at their own terminal, "
                      "with their own key", file=sys.stderr)
            elif rest == ["assets"]:
                print("qargi: release assets is not available in a member run or a nested call: it runs the project's release.assets_command", file=sys.stderr)
            else:
                print("qargi: release sign is not available in a member run or a nested call: the passphrase is typed by the person at their own terminal", file=sys.stderr)
            return 2
        return 0
    if cmd == "after-steps":
        if len(rest) != 2:
            return 2
        print(json.dumps(steps(load_release(rest[0]), rest[1])))
        return 0
    if cmd == "asset-status":
        if len(rest) != 2:
            return 2
        names = [n for n in sys.stdin.read().splitlines() if n]
        for pat in ((load_release(rest[0]) or {}).get("assets") or []):
            if not isinstance(pat, str):
                continue
            base = pat.replace("{version}", rest[1]).rsplit("/", 1)[-1]
            if glob.has_magic(base):
                hits = [n for n in names if fnmatch.fnmatchcase(n, base)]
                print("asset %s: present (%s)" % (base, ", ".join(hits)) if hits else "asset %s: MISSING from the release (no asset matches)" % base)
            else:
                print("asset %s: present" % base if base in names else "asset %s: MISSING from the release" % base)
        return 0
    if cmd == "assets":
        a, i = {}, 0
        while i < len(rest):
            if rest[i] in ("--af", "--version", "--base", "--root", "--asset", "--asset-dir", "--snapshot") and i + 1 < len(rest):
                a.setdefault(rest[i], []).append(rest[i + 1])
                i += 2
            else:
                print("qargi: release_sign.py: unexpected argument %s" % rest[i], file=sys.stderr)
                return 2
        if not all(k in a for k in ("--af", "--version", "--base")):
            return 2
        try:
            files = asset_files(a, a["--af"][0], a["--version"][0])
            for h, full, rel in (snapshot(files, a["--snapshot"][0]) if "--snapshot" in a else [(sha256(f), f, r) for f, r in files]):
                print("%s\t%s\t%s" % (h, full, rel))
        except (ValueError, OSError) as e:
            print("qargi: %s" % e, file=sys.stderr)
            return 1
        return 0
    if cmd == "resolve":
        if len(rest) < 2:
            return 2
        try:
            for name in rest[1:]:
                full, rel = resolve(rest[0], name)
                print("%s\t%s\t%s" % (sha256(full), full, rel))
        except ValueError as e:
            print("qargi: %s" % e, file=sys.stderr)
            return 1
        return 0
    if cmd in ("record", "check"):
        try:
            return cmd_record(rest) if cmd == "record" else cmd_check(rest, trust)
        except ValueError as e:
            print("qargi: %s" % e, file=sys.stderr)
            return 1
    print("qargi: release_sign.py: unknown command %s" % cmd, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
