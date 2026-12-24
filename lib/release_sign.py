#!/usr/bin/env python3
"""The signing answers of a release and the record of its signature (the part of `qargi release sign|publish|status` that is not shell).

Answers, under `release` in the project's answers file:
  release.sign                 an object: the project signs its release files, as one checksum list (below); {} when every signature is made
                               elsewhere, by request
  release.sign.key             optional: path of an ssh private key (not a .pub file: that would make ssh-keygen ask an agent), for a signature made
                               on this host (release sign without --request or --signature)
                               (no namespace answer: release files are signed in the fixed namespace qargi-release-file/1, FILE_NAMESPACE, which
                               lib/owner_sig.py reserves for them, so a file signature is never valid as a tag, a grant or a check record; a stored
                               release.sign.namespace is refused with that name)
                               (no files answer: the list covers every file release publish uploads from release.assets; a stored release.sign.files
                               is refused, it is retired)
  release.sign.verify_command  optional argv list, run in the repository after signing (no shell)

The list (the payload the owner signs and the file that is published), PROJECT-VERSION.SHA256SUMS in the release asset worktree (else the
repository), ASCII with LF line ends, written by list_text():
  # qargi-release-files/1
  # project PROJECT
  # version VERSION
  # tag TAG_OID                 the tag object of VERSION (an annotated tag; under release.tag_sign the owner's signed tag, verified by its id)
  # commit COMMIT               the commit that tag names
  # created 2026-01-02T03:04:05Z
  SHA256  NAME                  one line per file of release.assets (base names, sorted by byte order, each once, not the list or its .sig)
Six header lines exactly, then the lines of sha256sum (which skips the # lines: sha256sum -c passes on it). A NAME is 1 to 200 characters of
[A-Za-z0-9._+-] and does not start with . or - (bin/qargi-sign-check reads the list with the same rule). The list is signed once, in
qargi-release-file/1, by owner.principal; publish then uploads it, its .sig and the files it lists, and nothing else.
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

The record is $STATE/release/PROJECT-VERSION.sign.json (schema 2): the tag object and its commit, the sha256 of the list and of its signature,
the files the list names, where it was signed (origin key or request), the owner key that signed (its receipt: fingerprint, type, flags, the
signers file's digest), and the result of the signing and of verify_command. Nothing the person types (the passphrase or the PIN) ever reaches
this file or any argument of it. The open request of the list is $STATE/release/PROJECT-VERSION.sign-request.json.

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
  release_sign.py covered --af AF --version V --root R --repo REPO --project P
                                                 print the base names the list of P V would cover (release.assets in R, as list_files() takes them); exit 1
                                                 with the reason when one cannot be listed or there is none
  release_sign.py record --state F --repo R --af AF --project P --version V --commit C --tag-oid OID --origin key|request --sign-rc N
                         --verify-rc N|none [--signed FILE]
                                                 the record of the list R/P-V.SHA256SUMS; with FILE (what sign-list or list-accept wrote) a list or
                                                 signature that is not what was signed is sign-failed
  release_sign.py check --state F --repo R --af AF --commit C --tag-oid OID [--upload DIR] [--receipt FILE]
                                                 print the verdict; exit 0 only when the record is ok and still true (the list made for the tag object
                                                 OID on C, the list and its .sig as recorded) and the owner's signature of the list verifies now
                                                 (owner_verify(): lib/owner_sig.py verify() in qargi-release-file/1, by owner.principal with a key the
                                                 owner signers file, read at that moment, lists now; the record and its digests alone are not enough).
                                                 With DIR (the snapshot of what publish uploads): an asset named as the list or its .sig must be it, the
                                                 list and the .sig verified are the snapshot's copies when they are there, and every other asset must be
                                                 in the list by name and sha256 (coverage()). With FILE (a new file) the receipt of that verification and
                                                 the signers file read ({signers_path, signers_sha256, unprotected, files})
  release_sign.py sign-tag --af AF --repo R --key KEY --target C --tag V --tagger IDENT --lines FILE --out FILE
                                                 the owner's signature of the release tag V on the commit C (release sign-tag): lib/owner_sig.py sign() in
                                                 the namespace git, by owner.principal with the key file KEY, under the owner signers file (fixed place); the
                                                 lines of FILE are shown with what is signed before the key is asked. Writes the signed tag object (for git
                                                 mktag) to the new file --out and prints the receipt as one JSON line; a refusal is `qargi: the owner
                                                 signature is refused [CODE]: ...`, exit 1 (2 for a member run or a nested call). With the owner answer
                                                 owner.signing request no key signs on this host: sign-on-host-off, before the key or the terminal is looked at
  release_sign.py verify-tag --af AF --repo R --git-dir D --oid OID --tag V --target C
                                                 the owner's signature on the tag object OID by its id (lib/owner_sig.py verify_object): an annotated tag
                                                 of exactly V on exactly C, by owner.principal with a key listed now; prints the receipt as one JSON line
  release_sign.py tag-state --repo R --git-dir D --oid OID --tag V --target C [--af AF]
                                                 what the signature of the tag object OID is on this host, for the lines that show it (it refuses
                                                 nothing): lib/owner_sig.py tag_state() prints one JSON line {state, code, why, oid, object_type, receipt,
                                                 signers_path, unprotected, application_checked, principal_from} and exits 0 for every state, 1 only for
                                                 a wrong call (an option missing or unknown). STATE: signed (the tag object verifies by its id in the
                                                 namespace git by a key the owner signers file lists now), unsigned (CODE lightweight or annotated: no
                                                 signature block), no-key ("no key in use": CODE signers-missing, signers-unsafe, signers-grammar,
                                                 signers-not-distinct, no-git-key or sig-principal), not-verified ("does not verify": CODE the refusal of
                                                 verify_object(), such as sig-key, sig-expired, object-target, object-sig) or not-checked (CODE usage,
                                                 object-read, object-trust, git-missing, git-unsafe, keygen-missing, keygen-unsafe, or error: the helper
                                                 itself failed). With AF the principal and application are owner.principal and owner.application
                                                 (owner_of(AF, tag_sign=False)); without them, or when that answer is missing or the file cannot be read,
                                                 the principal is that of the signers line that lists the signature's key for git, and an sk key's
                                                 application is not compared (application_checked false)
  release_sign.py signing-state --af AF --repo R
                                                 whether a release tag of AF will be signed by the owner and whether an owner key is in use on this host,
                                                 for the lines that show it (it refuses nothing): one JSON line {tag_sign, principal, signers_path,
                                                 unprotected, listed, keys, code, why}. TAG_SIGN is release.tag_sign is true; PRINCIPAL owner.principal, or
                                                 null without owner.principal and owner.application; LISTED the lines of the owner signers file that name
                                                 the namespace git for PRINCIPAL (for any principal without it), whatever their state; KEYS those of them
                                                 accepted for git now (lib/owner_sig.py signers_status(): not expired, a key type git admits, and with
                                                 PRINCIPAL an sk key of owner.application). CODE null when KEYS is at least 1; no-key-accepted when LISTED
                                                 is above 0 and KEYS is 0 (a line says 'N listed, none accepted now'); no-git-key when LISTED is 0; the
                                                 refusal of the signers file (signers-missing, signers-unsafe, signers-grammar, signers-not-distinct;
                                                 LISTED and KEYS 0); or error, with LISTED and KEYS null (and SIGNERS_PATH and UNPROTECTED null). Where the
                                                 only lines for git are not accepted now, tag-state still reads an existing tag on them and says why it
                                                 does not verify (sig-expired, sig-key and the others), and its no-git-key means LISTED 0: the two
                                                 agree on no-git-key and differ only where these lines say no-key-accepted. Exit 0, 1 for a wrong call or
                                                 an answers file that cannot be read
  release_sign.py tag-request --af AF --repo R --git-dir D --record F --dir DIR --tagger IDENT --lines FILE --push-to ADDR [--renew]
                                                 the request for the owner's signature of the tag of the prepared finish whose record is F (release sign-tag
                                                 --request): in the new directory DIR (mode 0700) the payload PROJECT-VERSION.tag, exactly the tag object
                                                 without its signature that the owner signs elsewhere (ssh-keygen -Y sign -n git FILE), and the request
                                                 PROJECT-VERSION.tag.request (qargi-sign-request/1: one `name value` line each, not signed; with the raw bytes
                                                 of the master merge commit, so a checker on the signing machine can recompute it from the public remote).
                                                 The tagger is IDENT, read once; an open request (72 hours) is kept as it is (same tagger, same bytes) unless
                                                 --renew; a new one's tagger time is after its predecessor's. Moves no ref. Prints the request as one JSON line
  release_sign.py tag-accept --af AF --repo R --record F --signature SIG (--precheck | --signed OID | --out FILE)
                                                 the owner's signature SIG of that request, made elsewhere (release sign-tag --signature): the record has an
                                                 open request (sign-request-none, sign-request-expired), SIG is one signature file (sig-armor), the payload
                                                 rebuilt from the record is the one requested (sign-request-mismatch), its tagger time at most 72 hours
                                                 old (sign-request-expired), then lib/owner_sig.py accept() in the
                                                 namespace git (its rules: the key listed now, touch and PIN for an sk key); the signed tag object (payload and
                                                 canonical armour) goes to the new file --out and the receipt is printed as one JSON line. --precheck checks
                                                 the request and the armour only; --signed OID says whether SIG makes the signed object OID (else
                                                 sign-request-used). Refusals as for sign-tag
  release_sign.py sign-list --af AF --repo REPO --root R --key KEY --lines FILE --out FILE --project P --version V --tag-oid OID --commit C
                                                 the owner's signature of the list of the release files under R (release sign): the list built now (each
                                                 file of release.assets read once), shown with the lines of FILE, then lib/owner_sig.py sign() in the
                                                 namespace qargi-release-file/1, by owner.principal with the key file KEY; the list and its .sig written
                                                 whole in R, the digests of what was signed to the new file --out. A refusal is as for sign-tag,
                                                 sign-on-host-off among them
  release_sign.py list-request --af AF --repo REPO --root R --project P --version V --kind release|hotfix --tag-oid OID --commit C --state F
                               --dir DIR --lines FILE
                                                 the request for the owner's signature of the list, made elsewhere (release sign --request): in the new
                                                 directory DIR (mode 0700) the payload P-V.SHA256SUMS, the list built now, and the request
                                                 P-V.SHA256SUMS.request (qargi-sign-request/1, kind release-files, as bin/qargi-sign-check reads it),
                                                 recorded in the new file F. Nothing is signed and nothing is written in R. While the request is open (72
                                                 hours), made for the same tag object, and the files are as listed, it is kept as it is (the same bytes).
                                                 Prints the request as one JSON line
  release_sign.py list-accept --af AF --repo REPO --root R --project P --version V --tag-oid OID --commit C --state F --sign-state S
                              --signature SIG (--precheck | --out FILE)
                                                 the owner's signature SIG of that request (release sign --signature): the request is open
                                                 (sign-request-none, sign-request-expired), made for the tag object OID on C and every listed file is
                                                 still what it lists (sign-request-stale), the list rebuilt from the request record is the payload
                                                 requested (sign-request-mismatch), its created time at most 72 hours old (sign-request-expired),
                                                 then lib/owner_sig.py accept() in qargi-release-file/1; the list and
                                                 its .sig (the canonical armour) are written whole in R and the digests go to the new file --out. A
                                                 request taken in already (used_at) takes only the signature recorded in S again (exit 0, `same`),
                                                 another one is sign-request-used. --precheck checks the request and the armour only
  release_sign.py verify-run --root R --repo REPO --key KEY -- COMMAND...
                                                 release.sign.verify_command, confined: an environment built from nothing, a private HOME, stdin
                                                 /dev/null, no terminal (its output through a pipe, shown with `  | `), and where /usr/bin/bwrap or /bin/bwrap
                                                 can make its namespaces a new /dev with only the standard nodes, no network, empty tmpfs over /tmp, /var/tmp,
                                                 /run and the home directories, R and REPO read-only and KEY hidden; exits with the command's status
  The owner commands and check read the owner signers file at its fixed place. main(argv, trust=, sign_context=) takes a scratch trust root and a sign context
  (tests/owner_sig_harness.py) from a test by function argument; no option or variable of the command line does.
"""
import fnmatch, glob, hashlib, json, os, re, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import release_layout   # the layout answers of a release (release_layout.LAYOUT_KEYS)

CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
RELEASE_KEYS = ("sign", "assets", "notes_file", "assets_command", "after_steps", "tag_sign") + release_layout.LAYOUT_KEYS
STEP_KEYS = ("name", "command", "who", "evidence")
STEP_WHO = ("lead", "owner")
SIGN_KEYS = ("key", "verify_command")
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
            out.append("release.sign: an object like {key, verify_command} ({} when the owner signs every release elsewhere, by request)")
            return out
        for k in s:
            if k == "namespace":
                out.append("release.sign.namespace: not an answer: release files are signed in the fixed namespace %s, which no other "
                           "signature uses (remove it from the answers)" % FILE_NAMESPACE)
            elif k == "files":
                out.append("release.sign.files: retired: the release files are signed as one checksum list, PROJECT-VERSION%s, of every file "
                           "release publish uploads from release.assets (remove it from the answers)" % LIST_SUFFIX)
            elif k not in SIGN_KEYS:
                out.append("release.sign.%s: unknown key (%s)" % (k, ", ".join(SIGN_KEYS)))
        k = s.get("key")
        if k is not None and not (isinstance(k, str) and k and not CTRL_RE.search(k) and (k.startswith(("/", "~/"))) and not k.endswith(".pub")):
            out.append("release.sign.key: the path of an ssh private key, absolute or starting with ~/ (not a .pub file)")
        if not rel.get("assets"):
            out.append("release.sign needs release.assets: the signed list covers every file release publish uploads, and an empty list signs nothing")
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


# ---- the release files: one checksum list, signed once (release sign; --request, --signature FILE) ------------------------------------------

LIST_FORMAT = "# qargi-release-files/1"
LIST_SUFFIX = ".SHA256SUMS"
LIST_HEAD = ("project", "version", "tag", "commit", "created")
LIST_NAME_RE = re.compile(r"[A-Za-z0-9_+][A-Za-z0-9._+-]{0,199}\Z")   # a listed name, as bin/qargi-sign-check reads it (NAME)
PROJECT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")         # a project name, as bin/qargi-sign-check reads it
ISO_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")
LIST_ENTRY_RE = re.compile(r"([0-9a-f]{64})  (\S+)\Z")


def list_name(project, version):
    """The file name of the list of PROJECT VERSION (PROJECT-VERSION.SHA256SUMS): the payload, the published file and the record's one entry."""
    return "%s-%s%s" % (project, version, LIST_SUFFIX)


def list_text(project, version, tag_oid, commit, created, entries):
    """The bytes of the list: the six header lines, then `SHA256  NAME` per entry of ENTRIES ({base name: sha256}), sorted by name (byte order).
    ValueError for a value the list cannot hold."""
    if not (isinstance(project, str) and PROJECT_RE.match(project)):
        raise ValueError("the project name %r cannot be in the list" % (project,))
    if not (isinstance(version, str) and TAG_NAME_RE.match(version)):
        raise ValueError("the version %r cannot be in the list" % (version,))
    if not (isinstance(tag_oid, str) and isinstance(commit, str) and OID_RE.match(tag_oid) and OID_RE.match(commit) and len(tag_oid) == len(commit)):
        raise ValueError("the list names a tag object and a commit by their full ids, of one object format")
    if not (isinstance(created, str) and ISO_RE.match(created)):
        raise ValueError("the list's time is like 2026-01-02T03:04:05Z, not %r" % (created,))
    if not entries:
        raise ValueError("the list names no file")
    for n, h in entries.items():
        if not (isinstance(n, str) and LIST_NAME_RE.match(n)) or n == list_name(project, version) or n == list_name(project, version) + ".sig":
            raise ValueError("the file %s cannot be in the list: a listed name is 1 to 200 characters of A-Z a-z 0-9 . _ + -, does not start with "
                             ". or -, and is not the list or its .sig" % (n.encode("unicode_escape").decode() if isinstance(n, str) else n))
        if not (isinstance(h, str) and re.fullmatch("[0-9a-f]{64}", h)):
            raise ValueError("the digest of %s is not a sha256" % n)
    lines = [LIST_FORMAT] + ["# %s %s" % kv for kv in zip(LIST_HEAD, (project, version, tag_oid, commit, created))]
    lines += ["%s  %s" % (entries[n], n) for n in sorted(entries)]
    return ("\n".join(lines) + "\n").encode("ascii")


def parse_list(data, rel):
    """({project, version, tag, commit, created}, {name: sha256}) of the list DATA (the file REL): the six header lines exactly, then one line per
    file, sorted by name, each name once, at least one. ValueError says what is wrong."""
    bad = "%s is not a list of the release files (qargi-release-files/1)" % rel
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError:
        raise ValueError("%s: it is not ASCII" % bad) from None
    if "\r" in text or not text.endswith("\n"):
        raise ValueError("%s: it does not have LF line ends and a final newline" % bad)
    lines = text[:-1].split("\n")
    if len(lines) < 7 or lines[0] != LIST_FORMAT:
        raise ValueError("%s: it does not start with `%s`, six header lines and a file" % (bad, LIST_FORMAT))
    head = {}
    for n, (line, name) in enumerate(zip(lines[1:6], LIST_HEAD), 2):
        if not line.startswith("# %s " % name):
            raise ValueError("%s: its line %d is not `# %s VALUE`" % (bad, n, name))
        head[name] = line[len(name) + 3:]
    entries = manifest_entries(data, rel)
    names = []
    for n, line in enumerate(lines[6:], 7):
        m = LIST_ENTRY_RE.match(line)
        if not m or not LIST_NAME_RE.match(m.group(2)):
            raise ValueError("%s: its line %d is not `SHA256  NAME`" % (bad, n))
        names.append(m.group(2))
    if names != sorted(set(names)) or entries is None or sorted(entries) != names:
        raise ValueError("%s: its names are not sorted by name, each once" % bad)
    return head, entries


def list_files(af, version, root, repo, name):
    """[(absolute path, base name)] of the files the list NAME covers: every file of release.assets ({version} replaced; globs expanded) in ROOT, the
    release asset worktree or the repository REPO, as release publish takes them (asset_files()), except the list and its .sig. ValueError says why one
    cannot be listed, or that there is none."""
    out = []
    for full, _ in asset_files({"--base": [root], "--root": [repo]}, af, version):
        base = os.path.basename(full)
        if base in (name, name + ".sig"):
            continue
        if not LIST_NAME_RE.match(base):
            raise ValueError("the asset %s cannot be in the list %s: a listed name is 1 to 200 characters of A-Z a-z 0-9 . _ + - and does not "
                             "start with . or - (rename it)" % (base.encode("unicode_escape").decode(), name))
        out.append((full, base))
    if not out:
        raise ValueError("release.assets names no file for the list %s: the list covers every file release publish uploads, and an empty one "
                         "signs nothing" % name)
    return out


def build_list(af, project, version, tag_oid, commit, created, root, repo):
    """(list name, the list's bytes, {name: sha256}) of the files list_files() covers now, each read once."""
    name = list_name(project, version)
    entries = {base: hashlib.sha256(read_once(full)).hexdigest() for full, base in list_files(af, version, root, repo, name)}
    return name, list_text(project, version, tag_oid, commit, created, entries), entries


def list_lines(entries):
    """The lines describe() shows of the files a list names (the context of the signature)."""
    return ["the list names %d file(s), each by its name and sha256:" % len(entries)] + ["  %s  %s" % (entries[n], n) for n in sorted(entries)]


def _load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def cmd_record(argv):
    a = args_of(argv, ("--state", "--repo", "--af", "--project", "--version", "--commit", "--tag-oid", "--origin", "--sign-rc", "--verify-rc", "--signed"))
    for k in ("--state", "--repo", "--af", "--project", "--version", "--commit", "--tag-oid", "--origin", "--sign-rc", "--verify-rc"):
        if k not in a:
            raise ValueError("record needs %s" % k)
    if a["--origin"] not in ("key", "request"):
        raise ValueError("record --origin is key or request")
    s = (load_release(a["--af"]) or {}).get("sign") or {}
    signed = {}
    if a.get("--signed"):
        try:
            signed = _load_json(a["--signed"])
        except (OSError, ValueError):
            signed = {}
    name = list_name(a["--project"], a["--version"])
    full = os.path.join(a["--repo"], name)
    try:
        now_is = {"sha256": hashlib.sha256(read_once(full)).hexdigest(), "sig_sha256": sig_hash(full)}
    except (OSError, ValueError):
        now_is = {"sha256": None, "sig_sha256": None}
    result = "ok"
    if now_is["sig_sha256"] is None or now_is != (signed.get("files") or {}).get(name):   # the list signed, and the signature written, are the ones there now
        result = "sign-failed"
    if a["--sign-rc"] != "0":
        result = "sign-failed"
    elif a["--verify-rc"] != "none" and a["--verify-rc"] != "0":
        result = "verify-failed"
    rec = {"schema": 2, "project": a["--project"], "version": a["--version"], "commit": a["--commit"], "tag_oid": a["--tag-oid"], "at": now(),
           "result": result, "namespace": FILE_NAMESPACE, "origin": a["--origin"], "key": s.get("key") if a["--origin"] == "key" else None,
           "verify_command": s.get("verify_command"), "verify_exit": None if a["--verify-rc"] == "none" else int(a["--verify-rc"]),
           "files": {name: now_is}, "listed": signed.get("listed") or {}, "owner": signed.get("receipt")}
    os.makedirs(os.path.dirname(a["--state"]), exist_ok=True)
    tmp = a["--state"] + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(rec, f, indent=1)
        f.write("\n")
    os.replace(tmp, a["--state"])
    print(result)
    return 0 if result == "ok" else 1


def record_list(rec):
    """The list's name of the record REC (schema 2: one entry, the list); ValueError for a record that is not one."""
    if rec.get("schema") != 2 or not isinstance(rec.get("files"), dict):
        raise ValueError("the record was not made by this qargi (one signed list of the release files): sign again (qargi release sign %s)"
                         % rec.get("version", "VERSION"))
    name = list_name(rec.get("project"), rec.get("version"))
    if sorted(rec["files"]) != [name]:
        raise ValueError("the record names other files than the list %s: sign again" % name)
    return name


def cmd_check(argv, trust=None):
    a = args_of(argv, ("--state", "--repo", "--af", "--commit", "--tag-oid", "--upload", "--receipt"))
    try:
        rec = _load_json(a["--state"])
    except (OSError, ValueError):
        print("no signature is recorded")
        return 1
    s = (load_release(a["--af"]) or {}).get("sign") or {}
    if rec.get("result") != "ok":
        print("the last signing ended with %s" % rec.get("result"))
        return 1
    try:
        name = record_list(rec)
    except ValueError as e:
        print(str(e))
        return 1
    if rec.get("commit") != a["--commit"]:
        print("the signature was made at another commit than the tag")
        return 1
    if rec.get("tag_oid") != a.get("--tag-oid"):
        print("the list %s was signed for the tag object %s, and the tag %s is now the object %s: sign again" % (name, rec.get("tag_oid"),
                                                                                                         rec.get("version"), a.get("--tag-oid")))
        return 1
    if (rec.get("namespace"), rec.get("verify_command")) != (FILE_NAMESPACE, s.get("verify_command")) \
            or (rec.get("origin") == "key" and rec.get("key") != s.get("key")):
        print("release.sign changed since the signature was made")
        return 1
    full = os.path.join(a["--repo"], name)
    try:
        data = read_once(full)
    except (OSError, ValueError) as e:
        print("the signed list %s is gone: %s" % (name, getattr(e, "strerror", None) or e))
        return 1
    if hashlib.sha256(data).hexdigest() != rec["files"][name]["sha256"]:
        print("%s changed since it was signed" % name)
        return 1
    if sig_hash(full) != rec["files"][name]["sig_sha256"]:
        print("%s.sig changed since it was recorded" % name)
        return 1
    try:
        head, entries = parse_list(data, name)
    except ValueError as e:
        print(str(e))
        return 1
    want = {"project": rec.get("project"), "version": rec.get("version"), "tag": a["--tag-oid"], "commit": a["--commit"]}
    for k, v in want.items():
        if head[k] != v:
            print("the list %s names the %s %s, not %s: it is not the list of this release" % (name, k, head[k], v))
            return 1
    notes = []
    if a.get("--upload"):
        try:
            problems, notes = coverage(rec, a["--repo"], a["--upload"])
        except (OSError, ValueError) as e:
            problems = ["the signed list cannot be read: %s" % e]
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
    print("signed and verified at %s (the list %s of %d file(s), %s); the owner signature of the list verified now: %s, against %s (sha256 %s)%s"
          % (rec["at"], name, len(entries), "signed elsewhere, by request" if rec.get("origin") == "request" else "signed on this host",
             ", ".join(keys), signers.path, signers.sha256, "".join("; " + n for n in notes)))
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
    """(signers, {name: receipt}): the owner's signature of the list of the record REC verified again, now, by lib/owner_sig.py verify() in the
    namespace qargi-release-file/1, for owner.principal and owner.application, against the owner signers file read at this moment (TRUST: as for
    sign-list, tests only). The list and its .sig are taken as publish uploads them: the copies in the snapshot directory UPLOAD when they are there,
    else the files under ROOT, each read once; the list must still be the bytes the record says were signed. A record and matching digests are not a
    signature: a .sig that is missing, forged, without the touch and the PIN a security key must report, of another namespace or by a key the file
    does not list now refuses (OwnerSigError, with .rel the list's name; ValueError for a list that changed)."""
    import owner_sig as O
    principal, application = owner_of(af, tag_sign=False)
    signers, _ = _owner_signers(O, root, trust)
    name = record_list(rec)
    full = os.path.join(root, name)
    data = _as_uploaded(upload, name, full)
    if hashlib.sha256(data).hexdigest() != rec["files"][name].get("sha256"):
        raise ValueError("%s changed since it was signed" % name)
    try:
        sig = _as_uploaded(upload, name + ".sig", full + ".sig")
    except FileNotFoundError:
        raise ValueError("%s.sig is missing: there is no signature of %s to verify (qargi release sign makes it)" % (name, name)) from None
    try:
        return signers, {name: O.verify(data, sig, signers=signers, principal=principal, namespace=FILE_NAMESPACE, application=application)}
    except O.OwnerSigError as e:
        e.rel = name
        raise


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
    """{base name: sha256} of a checksum manifest (the lines of sha256sum, `SHA256  NAME` or `SHA256 *NAME`; blank lines and lines starting with #, the
    header of the list, skipped, as sha256sum -c skips them), or None when DATA has no such line. ValueError for a file that is partly one, or that lists
    one name with two digests."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    lines = [(n, ln.rstrip("\r")) for n, ln in enumerate(text.split("\n"), 1) if ln.strip() and not ln.startswith("#")]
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


def coverage(rec, root, upload):
    """(problems, notes) of the files in the snapshot directory UPLOAD against the signature record REC: an asset named as the list (or its .sig) must
    be that list (or that signature) as recorded, and every other asset must be in the signed list by its name with its sha256; nothing else is
    uploaded. The list is read once from ROOT, and must still be what was signed before its lines count."""
    name = record_list(rec)
    h = rec["files"][name]
    data = read_once(os.path.join(root, name))
    if hashlib.sha256(data).hexdigest() != h.get("sha256"):
        return ["%s changed since it was signed" % name], []
    try:
        _, listed = parse_list(data, name)
    except ValueError as e:
        return [str(e)], []
    allowed = {name: h.get("sha256"), name + ".sig": h.get("sig_sha256")}
    problems, by_list = [], 0
    for asset in sorted(os.listdir(upload)):
        digest = sha256(os.path.join(upload, asset))
        if asset in allowed:
            if digest != allowed[asset]:
                problems.append("the asset %s (sha256 %s) is not the %s that was signed" % (asset, digest, "signature" if asset.endswith(".sig") else "list"))
        elif asset not in listed:
            problems.append("the asset %s is not in the signed list %s: with a signed list, only what it lists is uploaded" % (asset, name))
        elif listed[asset] != digest:
            problems.append("the asset %s has sha256 %s, and the signed list %s lists %s" % (asset, digest, name, listed[asset]))
        else:
            by_list += 1
    return problems, ["%d asset(s) covered by the signed list %s, name and sha256" % (by_list, name)]


# ---- the owner's signed release tag (release.tag_sign: release sign-tag and the push plan of release finish) ----------------------------

TAG_NAME_RE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+\Z")
OID_RE = re.compile(r"[0-9a-f]{40}([0-9a-f]{24})?\Z")
TAGGER_RE = re.compile(r"[^<>\n]*<[^<>\n]*> ([0-9]{1,11}) [+-][0-9]{4}\Z")    # a tagger, as bin/qargi-sign-check reads it (PERSON)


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


def sign_on_host_off(af):
    """True when the owner answer owner.signing of the answers file AF is request: no key signs on this host for the project (lib/gated_answers.py
    owner_policy reads the effective value, as the gate of its changes compares it; lib/release.sh sign_on_host_off reads the same answer for the hints)."""
    import gated_answers
    try:
        with open(af, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        raise ValueError("the answers file %s cannot be read" % af)
    return gated_answers.owner_policy(doc).get("owner.signing") == "request"


def sign_on_host_gate(af, verb):
    """OwnerSigError sign-on-host-off when owner.signing is request: called first by the verbs that sign with a key on this host (sign-tag, sign-list),
    before the key file, the terminal or the key tool are looked at. lib/release.sh refuses the same before it calls them; this holds when it does not."""
    import owner_sig as O
    if sign_on_host_off(af):
        raise O.OwnerSigError("sign-on-host-off", "release %s does not sign with a key on this host: owner.signing is request for this project. Write the "
                              "request (--request), have the owner sign it on their signing machine, then give the signature (--signature FILE)" % verb)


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
    sign_on_host_gate(a["--af"], "sign-tag")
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


def _call(argv, cmd, names, required):
    """The options of a call of CMD (args_of()); ValueError, exit 1 in owner_cmd(), for an option that is unknown, has no value or is missing."""
    try:
        a = args_of(argv, names)
    except SystemExit as e:
        raise ValueError(str(e).replace("qargi: ", "", 1)) from None
    for k in required:
        if k not in a:
            raise ValueError("%s needs %s" % (cmd, k))
    return a


def _printable(text):
    return "".join(c for c in str(text) if " " <= c <= "~")[:200]


def cmd_tag_state(argv, trust=None):
    """tag-state: what the signature of the tag object --oid is on this host (lib/owner_sig.py tag_state()), one JSON line; exit 0 for every state.
    The owner signers file is read at its fixed place (TRUST: tests only); its refusal is the state no-key. A failure of this code is not-checked."""
    a = _call(argv, "tag-state", ("--af", "--repo", "--git-dir", "--oid", "--tag", "--target"), ("--repo", "--git-dir", "--oid", "--tag", "--target"))
    import owner_sig as O
    try:
        principal = app = None
        if "--af" in a:
            try:
                principal, app = owner_of(a["--af"], tag_sign=False)
            except ValueError:
                pass                                          # no owner answers: the principal of the signers line that lists the key
        signers = refusal = None
        try:
            signers, _ = _owner_signers(O, a["--repo"], trust)
        except O.OwnerSigError as e:
            refusal = e
        doc = O.tag_state(a["--git-dir"], a["--oid"], a["--tag"], a["--target"], signers=signers, signers_refusal=refusal, principal=principal,
                          application=app)
    except Exception as e:                                     # the helper itself failed: not checked, never one of the four states
        doc = {"state": "not-checked", "code": "error", "why": "%s: %s" % (type(e).__name__, _printable(e)), "oid": None, "object_type": None,
               "receipt": None, "signers_path": None, "unprotected": None, "application_checked": None, "principal_from": None}
    print(json.dumps(doc, sort_keys=True))
    return 0


NO_KEY_ACCEPTED = "no-key-accepted"   # signing-state's code: the owner signers file lists keys for git (LISTED above 0), none accepted now (KEYS 0)


def cmd_signing_state(argv, trust=None):
    """signing-state: release.tag_sign of --af, owner.principal, the lines of the owner signers file that list git for it and those of them accepted now,
    one JSON line; exit 0, 1 for a wrong call or an answers file that cannot be read. The signers file is read at its fixed place (TRUST: tests only)."""
    a = _call(argv, "signing-state", ("--af", "--repo"), ("--af", "--repo"))
    try:
        with open(a["--af"], encoding="utf-8") as f:
            answers = json.load(f)
    except (OSError, ValueError):
        raise ValueError("the answers file %s cannot be read" % a["--af"]) from None
    import owner_sig as O
    rel = answers.get("release") if isinstance(answers, dict) and isinstance(answers.get("release"), dict) else {}
    doc = {"tag_sign": rel.get("tag_sign") is True, "principal": None, "signers_path": None, "unprotected": None, "listed": 0, "keys": 0,
           "code": None, "why": ""}
    try:
        try:
            principal, app = owner_of(a["--af"], tag_sign=False)
        except ValueError:
            principal = app = None
        doc["principal"] = principal
        try:
            signers, _ = _owner_signers(O, a["--repo"], trust)
        except O.OwnerSigError as e:
            doc.update(code=e.code, why=str(e)[len(e.code) + 2:])
        else:
            own = {"principal": principal, "application": app, "grant_application": None} if principal else None
            status = O.signers_status(signers, answers=own)
            listed = [ln for ln in status["lines"] if O.NS_GIT in ln["namespaces"] and (principal is None or ln["principal"] == principal)]
            keys = sum(1 for ln in listed if ln["accepted"]["git"]["accepted"])
            whose = ("for %s" % principal) if principal else "for any principal (no owner.principal and owner.application)"
            doc.update(signers_path=signers.path, unprotected=signers.unprotected, listed=len(listed), keys=keys)
            if keys:
                doc["why"] = "the owner signers file %s lists %d key%s for git %s accepted now%s" % (
                    signers.path, keys, "" if keys == 1 else "s", whose, "" if keys == len(listed) else ", of %d listed" % len(listed))
            elif listed:
                doc.update(code=NO_KEY_ACCEPTED, why="the owner signers file %s lists %d key%s for git %s, none accepted now (%s)" % (
                    signers.path, len(listed), "" if len(listed) == 1 else "s", whose,
                    "; ".join("line %d: %s" % (ln["line"], ln["accepted"]["git"]["why"]) for ln in listed[:3]) + ("; ..." if len(listed) > 3 else "")))
            else:
                doc.update(code=O.NO_GIT_KEY, why="the owner signers file %s lists no key for git %s" % (signers.path, whose))
    except Exception as e:                                     # this code failed: say so, never a count
        doc.update(signers_path=None, unprotected=None, listed=None, keys=None, code="error", why="%s: %s" % (type(e).__name__, _printable(e)))
    print(json.dumps(doc, sort_keys=True))
    return 0


# ---- the release tag signed elsewhere: the request, then its signature (release sign-tag --request, --signature FILE) ---------------------------

REQUEST_FORMAT = "qargi-sign-request/1"
REQUEST_KIND = "release-tag"
REQUEST_SECONDS = 72 * 3600       # how long a request stays open (owner ruling: 72 hours)
FUTURE_SLACK = 300                # seconds a tagger time may be ahead of this host's clock
REQUIRES = "touch+pin"            # what an sk signature of the namespace git must show (owner_sig POLICY: flags 0x05)
ISO = "%Y-%m-%dT%H:%M:%SZ"


def _iso(secs):
    return time.strftime(ISO, time.gmtime(secs))


def _secs(text, what):
    import calendar
    try:
        return calendar.timegm(time.strptime(text, ISO))
    except (TypeError, ValueError):
        raise ValueError("%s is not a time like 2026-01-02T03:04:05Z: %r" % (what, text)) from None


def _tagger_secs(tagger):
    return int(tagger.rsplit(" ", 2)[1])


def _signed_recent(secs, now, what, again):
    """OwnerSigError sign-request-expired unless SECS, the time the signed bytes state (a tag's tagger time, a list's created time), is at most
    REQUEST_SECONDS before NOW (and FUTURE_SLACK) and not ahead of it: what a signature signed bounds its age, whatever the record's expiry says.
    AGAIN is the command that writes a new request."""
    import owner_sig as O
    if secs > now + FUTURE_SLACK or now > secs + REQUEST_SECONDS + FUTURE_SLACK:
        raise O.OwnerSigError("sign-request-expired", "%s, %s, is %s: a signature is taken in within 72 hours of the time it signs, and this one is "
                              "not used; %s writes a new request" % (what, _iso(secs), "ahead of this host's clock" if secs > now else "over 72 hours ago", again))


def _finish_record(path):
    """The values of the record of an owner-signed finish (gitflow.sh intent record, schema 2) that the tag and its request are made of."""
    try:
        with open(path, encoding="utf-8") as f:
            rec = json.load(f)
        refs, ctx = rec["refs"], rec["ctx"]
        v = {"record": rec, "project": rec["project"], "kind": rec["kind"], "version": rec["name"], "m0": refs[0]["local_old"], "nm": refs[0]["new"],
             "s0": refs[1]["local_old"], "ns": refs[1]["new"], "branch": ctx["branch"], "head": ctx["head"], "second": ctx["second"]}
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        raise ValueError("the record of the finish %s cannot be read as the record of an owner-signed finish" % path) from None
    if rec.get("schema") != 2:
        raise ValueError("the record %s is not the record of an owner-signed finish (schema 2)" % path)
    for k in ("m0", "nm", "s0", "ns", "head"):
        if not (isinstance(v[k], str) and OID_RE.match(v[k])):
            raise ValueError("the record %s holds no full object id for %s" % (path, k))
    for k in ("project", "kind", "branch", "second"):
        if not line_ok(v[k], 200) or " " in v[k]:
            raise ValueError("the record %s holds no name for %s" % (path, k))
    if not (isinstance(v["version"], str) and TAG_NAME_RE.match(v["version"])):
        raise ValueError("the record %s holds no version" % path)
    if not PROJECT_RE.match(v["project"]):
        raise ValueError("the record %s holds the project %r, which is not a project name as the checker on the signing machine reads one (letters, "
                         "digits and ._-, starting with a letter or digit, at most 64): no request is named after it" % (path, v["project"]))
    return v


def _open_request(v, now, check_time=True):
    """The request of the record V, OwnerSigError sign-request-none when it has none, sign-request-expired when it is past its expiry or its tagger
    time is ahead of NOW (CHECK_TIME False: neither is looked at)."""
    import owner_sig as O
    req = v["record"].get("request")
    if not (isinstance(req, dict) and req.get("kind") == REQUEST_KIND):
        raise O.OwnerSigError("sign-request-none", "the prepared finish of %s has no signature request: qargi release sign-tag %s%s --request writes one"
                              % (v["version"], v["version"], " --hotfix" if v["kind"] == "hotfix" else ""))
    for k in ("tagger", "payload_sha256", "created", "expires"):
        if not isinstance(req.get(k), str):
            raise O.OwnerSigError("sign-request-mismatch", "the request in the record has no %s: the record was altered" % k)
    if check_time:
        if now >= _secs(req["expires"], "the request's expiry"):
            raise O.OwnerSigError("sign-request-expired", "the request of %s expired at %s, and a signature of it is not used: qargi release sign-tag %s%s "
                                  "--request writes a new one, which the owner signs again" % (v["version"], req["expires"], v["version"],
                                                                                                " --hotfix" if v["kind"] == "hotfix" else ""))
        if not TAGGER_RE.match(req["tagger"]) or _tagger_secs(req["tagger"]) > now + FUTURE_SLACK:
            raise O.OwnerSigError("sign-request-expired", "the tagger time of the request (%r) is ahead of this host's clock: the request is not used; "
                                  "qargi release sign-tag %s --request --renew writes a new one" % (req["tagger"], v["version"]))
    return req


def _request_payload(v, req):
    """The payload of the request REQ, rebuilt from the record (the merge into master, the version, the stored tagger), never from a file of the request
    directory; OwnerSigError sign-request-mismatch when it is not the payload the request recorded."""
    import owner_sig as O
    try:
        payload = tag_payload(v["nm"], v["version"], req["tagger"])
    except ValueError as e:
        raise O.OwnerSigError("sign-request-mismatch", "the request in the record does not make a tag object (%s): the record was altered" % e) from None
    got = hashlib.sha256(payload).hexdigest()
    if got != req["payload_sha256"]:
        raise O.OwnerSigError("sign-request-mismatch", "the tag object rebuilt from the record has the sha256 %s, and the request recorded %s: the record was "
                              "altered since the request was written, so nothing it holds is used. qargi release sign-tag %s --request --renew writes a "
                              "new request from the record as it is" % (got, req["payload_sha256"], v["version"]))
    return payload


def _object_id(kind, data, oid_len):
    return hashlib.new("sha1" if oid_len == 40 else "sha256", b"%s %d\0" % (kind.encode("ascii"), len(data)) + data).hexdigest()


def _raw_commit(git_dir, oid):
    """The raw bytes of the commit OID of the repository GIT_DIR, read with replacement objects off; ValueError unless they hash to OID."""
    import subprocess
    env = dict(os.environ, GIT_NO_REPLACE_OBJECTS="1")
    p = subprocess.run(["git", "--git-dir", git_dir, "--no-replace-objects", "cat-file", "commit", oid], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, env=env)
    if p.returncode != 0 or _object_id("commit", p.stdout, len(oid)) != oid:
        raise ValueError("the commit %s cannot be read as it is recorded (%s)" % (oid, p.stderr.decode("utf-8", "replace").strip()[:200] or "its bytes do not hash to its id"))
    return p.stdout


def _owned_dir(path, create):
    """PATH as a directory of this user (not a link), mode 0700; made when CREATE and it is missing."""
    import stat
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        if not create:
            raise
        os.mkdir(path, 0o700)
        st = os.lstat(path)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid():
        raise ValueError("%s is not a directory of this user (a link or another's): no request is written there" % path)
    os.chmod(path, 0o700)


def _request_dir(path, fresh):
    """The request directory PATH, mode 0700 below its parent of mode 0700; FRESH empties it first (the files of an earlier request, a .sig among them)."""
    import shutil
    _owned_dir(os.path.dirname(path), True)
    if fresh and os.path.lexists(path):
        _owned_dir(path, False)
        shutil.rmtree(path)
    _owned_dir(path, True)


def _keep_file(path, data):
    """DATA as the file PATH (mode 0600, written whole); a file that holds exactly DATA already is left as it is."""
    try:
        if read_once(path) == data:
            return
    except (OSError, ValueError):
        pass
    write_whole(path, data, 0o600)


def _ascii_word(text):
    """TEXT as one word of printable ASCII: every other byte (and the space) written %XX."""
    return "".join(chr(b) if 0x21 <= b < 0x7f and b != 0x25 else "%%%02X" % b for b in text.encode("utf-8"))


def request_text(v, principal, application, payload_file, payload, raw_commit, push_to, created, expires):
    """The request file (not signed): one `name value` line each, in this order, as the checker on the signing machine reads it."""
    import base64
    lines = [REQUEST_FORMAT,
             "kind %s" % REQUEST_KIND,
             "project %s" % v["project"],
             "release-kind %s" % v["kind"],
             "version %s" % v["version"],
             "namespace git",
             "principal %s" % principal,
             "application %s" % _ascii_word(application),
             "requires %s" % REQUIRES,
             "payload-file %s" % payload_file,
             "payload-sha256 %s" % hashlib.sha256(payload).hexdigest(),
             "object-format %s" % ("sha1" if len(v["nm"]) == 40 else "sha256"),
             "target %s" % v["nm"],
             "target-commit %s" % base64.b64encode(raw_commit).decode("ascii"),
             "master-before %s" % v["m0"],
             "release-branch %s" % v["branch"],
             "release-head %s" % v["head"],
             "second-branch %s" % v["second"],
             "second-before %s" % v["s0"],
             "second-merge %s" % v["ns"],
             "push-to %s" % _ascii_word(push_to),
             "created %s" % created,
             "expires %s" % expires]
    return ("\n".join(lines) + "\n").encode("ascii")


def cmd_tag_request(argv):
    """tag-request: the request for the owner's signature of the tag of the prepared finish --record, written into --dir: the payload FILE.tag (the bytes
    the owner signs: tag_payload() of the master merge, the version and the tagger) and FILE.tag.request (what a checker needs, not signed). The tagger is
    --tagger, read once here; while a request of the record is open (not expired) and --renew is not given, its tagger, times and bytes are kept and only
    missing or changed files are written again. A new request has a tagger time after its predecessor's, so a signature of the old one fits nothing.
    Prints the request as one JSON line (for .request of the record), with `show`, the lines describe() shows, and `reused`."""
    a = args_of(argv, ("--af", "--repo", "--git-dir", "--record", "--dir", "--tagger", "--lines", "--push-to"), flags=("--renew",))
    for k in ("--af", "--repo", "--git-dir", "--record", "--dir", "--tagger", "--lines", "--push-to"):
        if k not in a:
            raise ValueError("tag-request needs %s" % k)
    import owner_sig as O
    principal, app = owner_of(a["--af"])
    v = _finish_record(a["--record"])
    now = int(time.time())
    old = v["record"].get("request")
    old = old if isinstance(old, dict) and old.get("kind") == REQUEST_KIND else None
    reuse = False
    if old and not a.get("--renew"):
        try:
            _open_request(v, now)
            _request_payload(v, old)
            reuse = old.get("dir") == a["--dir"]
        except (O.OwnerSigError, ValueError):
            reuse = False                    # expired, or a record altered since: a new request
    if reuse:
        tagger, created, expires = old["tagger"], old["created"], old["expires"]
    else:
        tagger = a["--tagger"]
        if not TAGGER_RE.match(tagger):
            raise ValueError("the tagger is NAME <EMAIL> SECONDS ZONE (git var GIT_COMMITTER_IDENT), not %r" % (tagger,))
        if old and isinstance(old.get("tagger"), str) and TAGGER_RE.match(old["tagger"]) and _tagger_secs(tagger) <= _tagger_secs(old["tagger"]):
            ident, _, zone = tagger.rsplit(" ", 2)
            tagger = "%s %d %s" % (ident, _tagger_secs(old["tagger"]) + 1, zone)    # after its predecessor's: the old signature fits nothing
        if _tagger_secs(tagger) > now + FUTURE_SLACK:
            raise ValueError("the tagger time of %r is ahead of this host's clock: no request is written" % (tagger,))
        created, expires = _iso(now), _iso(now + REQUEST_SECONDS)
    payload = tag_payload(v["nm"], v["version"], tagger)
    name = "%s-%s.tag" % (v["project"], v["version"])
    text = request_text(v, principal, app, name, payload, _raw_commit(a["--git-dir"], v["nm"]), a["--push-to"], created, expires)
    show = O.describe(O.NS_GIT, payload, principal=principal, lines=_lines(a["--lines"]))
    _request_dir(a["--dir"], fresh=not reuse)
    _keep_file(os.path.join(a["--dir"], name), payload)
    _keep_file(os.path.join(a["--dir"], name + ".request"), text)
    print(json.dumps({"kind": REQUEST_KIND, "payload_sha256": hashlib.sha256(payload).hexdigest(), "tagger": tagger, "created": created, "expires": expires,
                      "dir": a["--dir"], "payload_file": name, "reused": reuse, "show": show}, sort_keys=True))
    return 0


def _read_signature(path):
    """The bytes of the signature file PATH: a regular file with one link, at most owner_sig.MAX_ARMOR bytes, read once without following a link."""
    import stat
    import owner_sig as O
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | getattr(os, "O_NONBLOCK", 0))
    except OSError as e:
        raise O.OwnerSigError("sig-armor", "the signature file %s cannot be opened (%s): it must be a regular file, not a link" % (path, e.strerror)) from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise O.OwnerSigError("sig-armor", "%s is not a regular file" % path)
        if st.st_nlink != 1:
            raise O.OwnerSigError("sig-armor", "%s has %d links: a signature file has one" % (path, st.st_nlink))
        data = os.read(fd, O.MAX_ARMOR + 1)
        if len(data) > O.MAX_ARMOR:
            raise O.OwnerSigError("sig-armor", "%s is over %d bytes: it is not one signature" % (path, O.MAX_ARMOR))
        return data
    finally:
        os.close(fd)


def cmd_tag_accept(argv, trust=None, context=None):
    """tag-accept: the owner's signature --signature of the open request of the prepared finish --record, made elsewhere. With --precheck only the request
    (sign-request-none, sign-request-expired) and the signature file's armour (sig-armor, sig-malformed, sig-kind) are checked, nothing is written. With
    --signed OID (the finish is signed already) it says whether the file yields the recorded tag object OID (exit 0) or not (sign-request-used). Else the
    payload rebuilt from the record (sign-request-mismatch), then lib/owner_sig.py accept() in the namespace git, by owner.principal, under the owner
    signers file (fixed place); writes the signed tag object (the payload and the canonical armour, for git mktag) to the new file --out and prints
    accept()'s receipt with payload_sha256 as one JSON line."""
    a = args_of(argv, ("--af", "--repo", "--record", "--signature", "--out", "--signed"), flags=("--precheck",))
    for k in ("--af", "--repo", "--record", "--signature"):
        if k not in a:
            raise ValueError("tag-accept needs %s" % k)
    import owner_sig as O
    v = _finish_record(a["--record"])
    now = int(time.time())
    if "--signed" in a:
        oid = a["--signed"]
        if not OID_RE.match(oid):
            raise ValueError("--signed takes a full object id, not %r" % (oid,))
        try:
            req = _open_request(v, now, check_time=False)
            obj = _request_payload(v, req) + O.canonical_armor(_read_signature(a["--signature"]))
            same = _object_id("tag", obj, len(oid)) == oid
        except O.OwnerSigError:
            same = False
        if not same:
            raise O.OwnerSigError("sign-request-used", "the tag of %s is signed already (the object %s), and %s does not make that object: a request is "
                                  "used once, and nothing was changed" % (v["version"], oid, a["--signature"]))
        print(json.dumps({"object_id": oid, "same": True}, sort_keys=True))
        return 0
    req = _open_request(v, now)
    armored = _read_signature(a["--signature"])
    if a.get("--precheck"):
        O.canonical_armor(armored)
        return 0
    if "--out" not in a:
        raise ValueError("tag-accept needs --out")
    payload = _request_payload(v, req)
    _signed_recent(_tagger_secs(req["tagger"]), now, "the tagger time of the tag", "qargi release sign-tag %s%s --request --renew"
                   % (v["version"], " --hotfix" if v["kind"] == "hotfix" else ""))
    principal, app = owner_of(a["--af"])
    signers, _ = _owner_signers(O, a["--repo"], trust)
    try:
        canonical, receipt = O.accept(O.NS_GIT, payload, armored, signers=signers, principal=principal, application=app, environ=os.environ,
                                      git_object=True, context=context)
    except O.OwnerSigError as e:
        if e.code != "sig-invalid":
            raise
        raise O.OwnerSigError(e.code, "%s; the signature is not of the open request (payload sha256 %s, created %s): was an older request signed, or "
                              "another file?" % (str(e)[len(e.code) + 2:], req["payload_sha256"], req["created"])) from None
    fd = os.open(a["--out"], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(payload + canonical)
    receipt["payload_sha256"] = req["payload_sha256"]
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


LIST_KIND = "release-files"


def _need(a, cmd, keys):
    for k in keys:
        if k not in a:
            raise ValueError("%s needs %s" % (cmd, k))


def cmd_sign_list(argv, trust=None, context=None):
    """sign-list: the owner's signature of the list of the release files under --root, made here: the list built now (build_list(), each file read
    once), shown (describe() with the lines of --lines and the list's entries) before the key is asked, then lib/owner_sig.py sign() in the fixed
    namespace qargi-release-file/1, by owner.principal with the key file --key, under the owner signers file (fixed place). The list and LIST.sig are
    then written whole in --root, and the digests of what was signed go to --out (a new file of mode 0600: {files: {LIST: {sha256, sig_sha256}},
    listed, receipt}). A LIST.sig an earlier run left is removed first, so a refusal leaves no signature of the list."""
    a = args_of(argv, ("--af", "--repo", "--root", "--key", "--lines", "--out", "--project", "--version", "--tag-oid", "--commit"))
    _need(a, "sign-list", ("--af", "--repo", "--root", "--key", "--lines", "--out", "--project", "--version", "--tag-oid", "--commit"))
    import owner_sig as O
    sign_on_host_gate(a["--af"], "sign")
    principal, app = owner_of(a["--af"], tag_sign=False)
    name, payload, entries = build_list(a["--af"], a["--project"], a["--version"], a["--tag-oid"], a["--commit"], now(), a["--root"], a["--repo"])
    signers, automated = _owner_signers(O, a["--repo"], trust)
    path = os.path.join(a["--root"], name)
    try:
        os.unlink(path + ".sig")
    except FileNotFoundError:
        pass
    armored, receipt = O.sign(a["--key"], O.NS_FILE, payload, signers=signers, principal=principal, automated=automated, environ=os.environ,
                              application=app, name=name, lines=_lines(a["--lines"]) + list_lines(entries), context=context)
    write_whole(path, payload)
    write_whole(path + ".sig", armored)
    fd = os.open(a["--out"], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"files": {name: {"sha256": hashlib.sha256(payload).hexdigest(), "sig_sha256": hashlib.sha256(armored).hexdigest()}},
                   "listed": entries, "receipt": {k: receipt[k] for k in RECEIPT_KEEP if k in receipt}}, f, sort_keys=True)
    print("signed the list %s of %d file(s) with the owner key %s %s (%s)" % (name, len(entries), receipt.get("key_type"), receipt.get("key_fingerprint"),
                                                                              receipt.get("note")))
    return 0


def list_request_text(project, kind, version, principal, application, name, payload, tag_oid, commit, count, created, expires):
    """The request file of a list (not signed): qargi-sign-request/1, kind release-files, one `name value` line each, in the order
    bin/qargi-sign-check reads them (its KINDS["release-files"])."""
    lines = [REQUEST_FORMAT,
             "kind %s" % LIST_KIND,
             "project %s" % project,
             "release-kind %s" % kind,
             "version %s" % version,
             "namespace %s" % FILE_NAMESPACE,
             "principal %s" % principal,
             "application %s" % _ascii_word(application),
             "requires %s" % REQUIRES,
             "payload-file %s" % name,
             "payload-sha256 %s" % hashlib.sha256(payload).hexdigest(),
             "tag-object %s" % tag_oid,
             "commit %s" % commit,
             "files %d" % count,
             "created %s" % created,
             "expires %s" % expires]
    return ("\n".join(lines) + "\n").encode("ascii")


LIST_REQ_KEYS = ("project", "version", "release_kind", "payload_sha256", "payload_file", "created", "expires", "tag_oid", "commit", "dir", "listed")


def _list_request(path, project, version):
    """The request record of the list at PATH, OwnerSigError sign-request-none when there is none, sign-request-mismatch when it is not one of PROJECT
    VERSION or a value is missing (the record was altered)."""
    import owner_sig as O
    try:
        req = _load_json(path)
    except FileNotFoundError:
        raise O.OwnerSigError("sign-request-none", "the release files of %s %s have no signature request: qargi release sign %s --request writes one"
                              % (project, version, version)) from None
    except (OSError, ValueError):
        raise O.OwnerSigError("sign-request-mismatch", "the request record %s cannot be read: the record was altered" % path) from None
    if not (isinstance(req, dict) and req.get("kind") == LIST_KIND):
        raise O.OwnerSigError("sign-request-none", "%s is not the request of a list of release files: qargi release sign %s --request writes one"
                              % (path, version))
    for k in LIST_REQ_KEYS:
        if k not in req:
            raise O.OwnerSigError("sign-request-mismatch", "the request record has no %s: the record was altered" % k)
    if (req["project"], req["version"]) != (project, version) or not isinstance(req["listed"], dict):
        raise O.OwnerSigError("sign-request-mismatch", "the request record %s is not the request of %s %s: the record was altered" % (path, project, version))
    return req


def _list_expired(req, now_secs, version):
    import owner_sig as O
    if now_secs >= _secs(req["expires"], "the request's expiry"):
        raise O.OwnerSigError("sign-request-expired", "the request of the release files of %s expired at %s, and a signature of it is not used: qargi "
                              "release sign %s --request writes a new one, which the owner signs again" % (version, req["expires"], version))


def cmd_list_request(argv):
    """list-request: the request for the owner's signature of the list of the release files, made on the owner's signing machine. The list is built now
    (build_list(); its created time is now) and written, with the request beside it, into --dir (mode 0700); the request is recorded in --state.
    Nothing is written in --root and nothing is signed. While a request is open (not expired, not taken in) for the same tag object and commit, and the
    list built with its time is the same bytes, it is kept: the same bytes again, missing files written again. Prints the request as one JSON line, with
    `show`, the lines describe() shows, and `reused`."""
    a = args_of(argv, ("--af", "--repo", "--root", "--project", "--version", "--kind", "--tag-oid", "--commit", "--state", "--dir", "--lines"))
    _need(a, "list-request", ("--af", "--repo", "--root", "--project", "--version", "--kind", "--tag-oid", "--commit", "--state", "--dir", "--lines"))
    if a["--kind"] not in ("release", "hotfix"):
        raise ValueError("list-request --kind is release or hotfix")
    import owner_sig as O
    principal, app = owner_of(a["--af"], tag_sign=False)
    now_secs = int(time.time())
    old = None
    try:
        old = _list_request(a["--state"], a["--project"], a["--version"])
        _list_expired(old, now_secs, a["--version"])
    except (O.OwnerSigError, ValueError):
        old = None
    built = None
    if old and not old.get("used_at") and (old["tag_oid"], old["commit"], old["dir"], old["release_kind"]) == (a["--tag-oid"], a["--commit"], a["--dir"], a["--kind"]):
        built = build_list(a["--af"], a["--project"], a["--version"], a["--tag-oid"], a["--commit"], old["created"], a["--root"], a["--repo"])
        if hashlib.sha256(built[1]).hexdigest() != old["payload_sha256"]:
            built = None                                     # a file changed since: a new request
    reuse = built is not None
    if reuse:
        created, expires = old["created"], old["expires"]
    else:
        created, expires = _iso(now_secs), _iso(now_secs + REQUEST_SECONDS)
        built = build_list(a["--af"], a["--project"], a["--version"], a["--tag-oid"], a["--commit"], created, a["--root"], a["--repo"])
    name, payload, entries = built
    text = list_request_text(a["--project"], a["--kind"], a["--version"], principal, app, name, payload, a["--tag-oid"], a["--commit"], len(entries),
                             created, expires)
    show = O.describe(O.NS_FILE, payload, principal=principal, name=name, lines=_lines(a["--lines"]) + list_lines(entries))
    _request_dir(a["--dir"], fresh=not reuse)
    _keep_file(os.path.join(a["--dir"], name), payload)
    _keep_file(os.path.join(a["--dir"], name + ".request"), text)
    rec = {"schema": 1, "kind": LIST_KIND, "project": a["--project"], "version": a["--version"], "release_kind": a["--kind"],
           "payload_sha256": hashlib.sha256(payload).hexdigest(), "payload_file": name, "created": created, "expires": expires,
           "tag_oid": a["--tag-oid"], "commit": a["--commit"], "dir": a["--dir"], "listed": entries}
    if not reuse:
        os.makedirs(os.path.dirname(a["--state"]), exist_ok=True)
        write_whole(a["--state"], (json.dumps(rec, indent=1, sort_keys=True) + "\n").encode("utf-8"), 0o600)
    print(json.dumps(dict(rec, reused=reuse, show=show), sort_keys=True))
    return 0


def _list_stale(req, entries, version):
    """Why the files differ from the list of the request REQ ({name: sha256} ENTRIES as they are now): OwnerSigError sign-request-stale, or
    sign-request-mismatch when they are as listed and the bytes still differ (the record was altered)."""
    import owner_sig as O
    was = req["listed"]
    changed = sorted(n for n in entries if n in was and entries[n] != was[n])
    added, gone = sorted(set(entries) - set(was)), sorted(set(was) - set(entries))
    if not (changed or added or gone):
        raise O.OwnerSigError("sign-request-mismatch", "the list rebuilt from the request record is not the payload it recorded (sha256 %s): the record "
                              "was altered since the request was written, so nothing it holds is used. qargi release sign %s --request writes a new "
                              "request" % (req["payload_sha256"], version))
    why = ["%s changed since the list was made" % n for n in changed] + ["%s is new in release.assets" % n for n in added] \
        + ["%s is no longer in release.assets" % n for n in gone]
    raise O.OwnerSigError("sign-request-stale", "%s: the list the owner signed is not the files of the release, and the signature is not used. qargi "
                          "release sign %s --request writes a new request" % ("; ".join(why), version))


def cmd_list_accept(argv, trust=None, context=None):
    """list-accept: the owner's signature --signature of the open request of the list, made elsewhere. Taken in already (used_at): only the signature
    the sign record --sign-state holds, verified again (`same`, exit 0); another one is sign-request-used. Else: an open request (sign-request-none,
    sign-request-expired), the signature file's armour (sig-armor, sig-malformed, sig-kind; --precheck stops here), made for the tag object --tag-oid on
    --commit (sign-request-stale), the list rebuilt from the request record and the files as they are now is the payload requested (sign-request-stale
    naming what changed, sign-request-mismatch when nothing did), then lib/owner_sig.py accept() in qargi-release-file/1, by owner.principal, under the
    owner signers file (fixed place). The list and LIST.sig (the canonical armour) are then written whole in --root, and the digests go to the new
    file --out, as sign-list writes them, with the receipt (origin request, payload_sha256)."""
    a = args_of(argv, ("--af", "--repo", "--root", "--project", "--version", "--tag-oid", "--commit", "--state", "--sign-state", "--signature", "--out"),
                flags=("--precheck",))
    _need(a, "list-accept", ("--af", "--repo", "--root", "--project", "--version", "--tag-oid", "--commit", "--state", "--sign-state", "--signature"))
    import owner_sig as O
    req = _list_request(a["--state"], a["--project"], a["--version"])
    armored = _read_signature(a["--signature"])
    principal, app = owner_of(a["--af"], tag_sign=False)
    if req.get("used_at"):
        try:
            done = _load_json(a["--sign-state"])
            entry = done["files"][req["payload_file"]]
            same = done.get("result") == "ok" and done.get("origin") == "request" \
                and hashlib.sha256(O.canonical_armor(armored)).hexdigest() == entry["sig_sha256"] and entry["sha256"] == req["payload_sha256"]
        except (OSError, ValueError, KeyError, TypeError, O.OwnerSigError):
            same = False
        if not same:
            raise O.OwnerSigError("sign-request-used", "the request of the release files of %s was taken in already (%s), and %s is not the signature "
                                  "recorded: a request is used once, and nothing was changed" % (a["--version"], req["used_at"], a["--signature"]))
        data = read_once(os.path.join(a["--root"], req["payload_file"]))
        if hashlib.sha256(data).hexdigest() != req["payload_sha256"]:
            raise O.OwnerSigError("sign-request-stale", "the list %s changed since its signature was taken in: nothing was changed"
                                  % req["payload_file"])
        signers, _ = _owner_signers(O, a["--repo"], trust)
        _, receipt = O.accept(O.NS_FILE, data, armored, signers=signers, principal=principal, application=app, environ=os.environ, context=context)
        print(json.dumps({"same": True, "payload_sha256": req["payload_sha256"], "key_fingerprint": receipt.get("key_fingerprint")}, sort_keys=True))
        return 0
    now_secs = int(time.time())
    _list_expired(req, now_secs, a["--version"])
    if a.get("--precheck"):
        O.canonical_armor(armored)
        return 0
    if "--out" not in a:
        raise ValueError("list-accept needs --out")
    if (req["tag_oid"], req["commit"]) != (a["--tag-oid"], a["--commit"]):
        raise O.OwnerSigError("sign-request-stale", "the list was made for the tag object %s on %s, and the tag %s is now the object %s on %s: the "
                              "signature is not used. qargi release sign %s --request writes a new request" % (req["tag_oid"], req["commit"], a["--version"],
                                                                                                           a["--tag-oid"], a["--commit"], a["--version"]))
    try:
        name, payload, entries = build_list(a["--af"], a["--project"], a["--version"], req["tag_oid"], req["commit"], req["created"], a["--root"],
                                            a["--repo"])
    except ValueError as e:
        raise O.OwnerSigError("sign-request-stale", "%s: the files of the list cannot be read as they were listed, and the signature is not used" % e) from None
    if name != req["payload_file"]:
        raise O.OwnerSigError("sign-request-mismatch", "the request record names the payload %s, not %s: the record was altered" % (req["payload_file"], name))
    if hashlib.sha256(payload).hexdigest() != req["payload_sha256"]:
        _list_stale(req, entries, a["--version"])
    _signed_recent(_secs(req["created"], "the list's created time"), now_secs, "the created time of the list",
                   "qargi release sign %s --request" % a["--version"])
    signers, _ = _owner_signers(O, a["--repo"], trust)
    try:
        canonical, receipt = O.accept(O.NS_FILE, payload, armored, signers=signers, principal=principal, application=app, environ=os.environ,
                                      context=context)
    except O.OwnerSigError as e:
        if e.code != "sig-invalid":
            raise
        raise O.OwnerSigError(e.code, "%s; the signature is not of the open request (payload sha256 %s, created %s): was an older request signed, or "
                              "another file?" % (str(e)[len(e.code) + 2:], req["payload_sha256"], req["created"])) from None
    path = os.path.join(a["--root"], name)
    write_whole(path, payload)
    write_whole(path + ".sig", canonical)
    receipt = dict({k: receipt[k] for k in RECEIPT_KEEP if k in receipt}, origin=receipt.get("origin"), payload_sha256=req["payload_sha256"])
    fd = os.open(a["--out"], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"files": {name: {"sha256": req["payload_sha256"], "sig_sha256": hashlib.sha256(canonical).hexdigest()}}, "listed": entries,
                   "receipt": receipt}, f, sort_keys=True)
    print(json.dumps(receipt, sort_keys=True))
    return 0


def cmd_covered(argv):
    a = args_of(argv, ("--af", "--version", "--root", "--repo", "--project"))
    _need(a, "covered", ("--af", "--version", "--root", "--repo", "--project"))
    for _, base in list_files(a["--af"], a["--version"], a["--root"], a["--repo"], list_name(a["--project"], a["--version"])):
        print(base)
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
    """sign-tag, verify-tag, tag-state, signing-state, sign-list, tag-request, tag-accept, list-request, list-accept or covered; an owner signature
    refused is exit 1 with `qargi: [CODE] ...` (2 for a member run or a nested call, sign-context)."""
    import owner_sig as O
    run = {"sign-tag": lambda: cmd_sign_tag(rest, trust, context), "verify-tag": lambda: cmd_verify_tag(rest, trust),
           "tag-state": lambda: cmd_tag_state(rest, trust), "signing-state": lambda: cmd_signing_state(rest, trust),
           "sign-list": lambda: cmd_sign_list(rest, trust, context), "tag-request": lambda: cmd_tag_request(rest),
           "tag-accept": lambda: cmd_tag_accept(rest, trust, context), "list-request": lambda: cmd_list_request(rest),
           "list-accept": lambda: cmd_list_accept(rest, trust, context), "covered": lambda: cmd_covered(rest)}[cmd]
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
    if cmd in ("sign-tag", "verify-tag", "tag-state", "signing-state", "sign-list", "tag-request", "tag-accept", "list-request", "list-accept",
               "covered"):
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
            found.append("release.sign is not set: qargi project set PROJECT release.sign '{\"key\": ...}' (or '{}' to sign every release by request)")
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
                      "with their own key, or on their signing machine from a request that the lead or the owner writes and takes the signature of",
                      file=sys.stderr)
            elif rest == ["assets"]:
                print("qargi: release assets is not available in a member run or a nested call: it runs the project's release.assets_command", file=sys.stderr)
            else:
                print("qargi: release sign is not available in a member run or a nested call: the owner signs the list of the release files at their own "
                      "terminal, or on their signing machine from a request that the lead or the owner writes and takes the signature of", file=sys.stderr)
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
