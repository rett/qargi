#!/usr/bin/env python3
"""Store dedicated gated answers for member skills and provider settings.

The member-skills path is boolean and stores only through its dedicated packs
gate. Project validation is shared; ordinary project writes cannot bypass it.
The provider answers are models.extensions (what a project adds to its runtime), models.extra_runtimes.local (the other runtimes of the local
surface it may start members on), models.run_options.local.RUNTIME (the options of its runtime's definition that a profile of the project may select: a
tool that runs outside the member's sandbox, say) and models.accept_no_barrier.SURFACE (the owner's acceptance of a provider surface with no read-only
barrier) and models.reads_ack.local.RUNTIME (the owner's acknowledgement that a command runtime whose sandbox does not confine reads exposes what the account
can read: {by, at}). These change what an agent may run on or accept, so each has its own verb with a plan token and an approval (`qargi provider enable|disable`, with
`--runtime` for the second, `--runtime NAME --option OPT` for the third, `qargi provider accept` with --no-barrier for the fourth and --reads for the fifth, which
the enable of an extra runtime that does not confine reads stores too), and those verbs
store through here, after their gate, and nowhere else: `qargi project set` and `qargi project init` refuse the keys always, and nothing a
caller can set (no environment variable, no option) opens them there.

The owner's models.accept_no_sandbox.local.RUNTIME permits only the write class to run without the member sandbox (provider accept --no-sandbox).

  gated_answers.py store PROJECT PATH JSON [--conf DIR]     check_path lists the dedicated paths

A module for lib/conformance/library.py (store()) and the script lib/provider.sh calls. The script has no gate of its own, as lib/project_link.py
has none: the verb that calls it has passed its plan token first. The guard therefore refuses any use of the script to a member (lib/guard.py),
like the other helpers behind a refused verb, and store() itself also refuses packs.member_skills, models.accept_no_sandbox and models.reads_ack (the owner's own answers,
and any path under them) in a member run, whatever calls it. It stores nothing the answers' own validation (project.sh validate) would not accept.

The owner answers are gated too, but not stored here: they say who the owner is to qargi and what the owner's keys sign, so every change of what
they mean takes a plan token and the owner's words in qargi project set and unset (lib/project.sh owner_answer_gate), a member run never changes
them, and a whole answers file (project init, new, attach) must hold them as stored (owner_refuse). The one list of them, OWNER_ANSWERS:
  owner.principal          the principal of the owner's lines in the owner signers file (lib/owner_sig.py reads the file; its place is fixed)
  owner.application        the application of the owner's release credential (ssh:..., made with verify-required: tags, release files, bootstrap)
  owner.grant_application  the application of the owner's grant credential (ssh:..., touch only: root grants); not the same as owner.application
  owner.signing            request: no key signs on this host for the project (release sign-tag --key and release sign with release.sign.key are refused,
                           sign-on-host-off; --request and --signature FILE work); the only value; absent: a key signs here too
  release.tag_sign         true: a release tag is signed by the owner's key (needs owner.principal and owner.application); absent is false
  grants.enabled           true: grants are honoured (needs owner.principal and owner.grant_application); absent is false
  grants.epoch             a whole number from 0; a grant of another epoch is dead, so a raise ends every grant of the project; absent is 0
What is compared is the effective value (owner_policy): an absent answer counts as its default, so setting release.tag_sign false where it is
absent changes nothing, and turning it off, removing it or removing the object that holds it (owner, release, grants) is a change. A set of a
leaf, of its parent object and a whole file are compared the same way.

  gated_answers.py owner-policy FILE              the effective owner answers of the answers FILE as one line of JSON (the basis of a plan token)
  gated_answers.py owner-changed NEWFILE [STORED]  the owner answers NEWFILE changes against STORED (absent or empty: none stored), one per line"""
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import paths  # noqa: E402
import answers_lock  # noqa: E402

SURFACES = ("local", "cloud")

# the owner answers: path -> default (what an absent answer means)
OWNER_ANSWERS = {"owner.principal": None, "owner.application": None, "owner.grant_application": None, "owner.signing": None,
                 "release.tag_sign": False, "grants.enabled": False, "grants.epoch": 0}
OWNER_KEYS = ("principal", "application", "grant_application", "signing")
SIGNING_VALUES = ("request",)
GRANTS_KEYS = ("enabled", "epoch")
APP_RE = re.compile(r"ssh:[\x21-\x7e]{1,60}")      # what ssh-keygen -O application= takes, printable ASCII, no blank, at most 64 bytes
EPOCH_MAX = 2 ** 31 - 1


class Refused(Exception):
    """The value is not stored; the message says why."""


def _get(doc, path):
    """(present, value) of the dotted PATH in DOC; not present when a step is missing or not an object."""
    node = doc
    for k in path.split("."):
        if not isinstance(node, dict) or k not in node:
            return False, None
        node = node[k]
    return True, node


def owner_policy(doc):
    """The effective owner answers of the answers DOC: {path: value}, an absent answer as its default. A holder that is not an object (owner,
    grants or release given as a string, say) is kept as it is under its own name, so it never compares equal to a valid one."""
    out = {}
    doc = doc if isinstance(doc, dict) else {}
    for root in ("owner", "grants", "release"):
        if root in doc and not isinstance(doc[root], dict):
            out[root] = doc[root]
    for path, default in OWNER_ANSWERS.items():
        held, value = _get(doc, path)
        out[path] = value if held else default
    return out


def owner_changed(new, old):
    """The owner answers whose effective value differs between the answers NEW and OLD (OLD None: nothing stored), in a fixed order."""
    a, b = owner_policy(new), owner_policy(old or {})
    return [p for p in sorted(set(a) | set(b)) if a.get(p, OWNER_ANSWERS.get(p)) != b.get(p, OWNER_ANSWERS.get(p))]


def sandbox_acceptances(doc):
    """Validated local runtime records for the write class only. No record may extend its scope to review."""
    present, answer = _get(doc, "models.accept_no_sandbox")
    if not present:
        return {}
    if not isinstance(answer, dict) or set(answer) != {"local"} or not isinstance(answer["local"], dict):
        raise Refused("models.accept_no_sandbox: expected {local: {RUNTIME: {by, at, reason}}}")
    for runtime, rec in answer["local"].items():
        path = "models.accept_no_sandbox.local." + runtime
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,39}", runtime):
            raise Refused("%s: expected a runtime name" % path)
        if not isinstance(rec, dict) or set(rec) != {"by", "at", "reason"}:
            raise Refused("%s: exactly {by, at, reason}" % path)
        for key in ("by", "reason"):
            if not isinstance(rec[key], str) or not rec[key].strip():
                raise Refused("%s.%s: a non-empty string" % (path, key))
        if not isinstance(rec["at"], str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", rec["at"]):
            raise Refused("%s.at: a UTC time like 2026-10-31T12:00:00Z" % path)
    return answer["local"]


def owner_problems(doc):
    """The problems of the owner answers of the answers DOC (owner.*, grants.*; release.tag_sign's type is release_sign.problems'), as lines."""
    import owner_sig      # lib/owner_sig.py: the one place owner keys are read; its principal grammar is the answer's
    out = []
    if not isinstance(doc, dict):
        return out
    try:
        sandbox_acceptances(doc)
    except Refused as e:
        out.append(str(e))
    own = doc.get("owner")
    if own is not None and not isinstance(own, dict):
        out.append("owner: an object like {principal, application, grant_application, signing}")
        own = None
    own = own or {}
    for k in own:
        if k == "signers":
            out.append("owner.signers: not an answer: the owner signers file has a fixed place, /etc/qargi/owner_signers (root's), else owner_signers in the qargi home")
        elif k not in OWNER_KEYS:
            out.append("owner.%s: unknown key (%s)" % (k, ", ".join(OWNER_KEYS)))
    p = own.get("principal")
    if "principal" in own and not (isinstance(p, str) and owner_sig._PRINCIPAL.match(p) and not set(p) & owner_sig._PATTERN_CHARS):
        out.append("owner.principal: the literal principal of the owner's lines in the owner signers file (letters, digits and ._@+-, "
                   "starting with a letter or digit, at most 128 characters; no pattern), for example owner@example.org")
    for k in ("application", "grant_application"):
        v = own.get(k)
        if k in own and not (isinstance(v, str) and APP_RE.fullmatch(v)):
            out.append("owner.%s: the application of the owner's %s credential, ssh: and printable characters with no blank, at most 64 bytes "
                       "(for example ssh:example-%s)" % (k, "release" if k == "application" else "grant", "owner" if k == "application" else "grant"))
    if "signing" in own and own["signing"] not in SIGNING_VALUES:
        out.append("owner.signing: request, or absent (absent: a key may also sign on this host; request: only --request and --signature FILE sign, "
                   "and release sign-tag --key and release sign with a key are refused)")
    if isinstance(own.get("application"), str) and own.get("application") == own.get("grant_application"):
        out.append("owner.grant_application: not the same as owner.application: the grant credential (touch) and the release credential "
                   "(touch and PIN) are two credentials, one application each")
    gr = doc.get("grants")
    if gr is not None and not isinstance(gr, dict):
        out.append("grants: an object like {enabled, epoch}")
        gr = None
    gr = gr or {}
    for k in gr:
        if k not in GRANTS_KEYS:
            out.append("grants.%s: unknown key (%s)" % (k, ", ".join(GRANTS_KEYS)))
    if "enabled" in gr and not isinstance(gr["enabled"], bool):
        out.append("grants.enabled: true or false (false when absent)")
    e = gr.get("epoch")
    if "epoch" in gr and not (isinstance(e, int) and not isinstance(e, bool) and 0 <= e <= EPOCH_MAX):
        out.append("grants.epoch: a whole number from 0 to %d (0 when absent); raising it ends every grant of the project" % EPOCH_MAX)
    if gr.get("enabled") is True:
        for k in ("principal", "grant_application"):
            if k not in own:
                out.append("grants.enabled: true needs owner.%s (the root of every grant is signed by the owner's grant credential)" % k)
    rel = doc.get("release")
    if isinstance(rel, dict) and rel.get("tag_sign") is True:
        for k in ("principal", "application"):
            if k not in own:
                out.append("release.tag_sign: true needs owner.%s (the tag is signed by the owner's release credential)" % k)
    return out


def check_path(path):
    """Only the exact dedicated gated paths may be stored here."""
    if path in ("models.extensions", "models.extra_runtimes.local", "packs.member_skills"):
        return
    m = re.fullmatch(r"models\.accept_no_barrier\.([a-z]+)", path or "")
    if m and m.group(1) in SURFACES:
        return
    if re.fullmatch(r"models\.run_options\.(local|declared)\.[a-z][a-z0-9-]{0,40}", path or ""):
        return
    if re.fullmatch(r"models\.reads_ack\.local\.[a-z][a-z0-9-]{0,40}", path or ""):
        return
    if re.fullmatch(r"models\.accept_no_sandbox\.local\.[a-z][a-z0-9-]{0,39}", path or ""):
        return
    raise Refused("%s is not stored here: only models.extensions, models.extra_runtimes.local, models.run_options.local.RUNTIME, models.run_options.declared.RUNTIME, models.reads_ack.local.RUNTIME, models.accept_no_sandbox.local.RUNTIME, packs.member_skills and models.accept_no_barrier.%s" % (path, "|".join(SURFACES)))


def store(project, path, value, conf=None):
    """Set the answer at path (JSON value) in the stored answers of project, after the validation of project.sh; nothing changes when it fails."""
    # Check the owner's answers before the path check so that no path at or under them gets further in a member run.
    for own in ('packs.member_skills', 'models.reads_ack', 'models.accept_no_sandbox'):
        if path == own or (path or '').startswith(own + '.'):
            import marshal_refs
            if os.environ.get('QARGI_MEMBER_RUN') or marshal_refs.in_member_run():
                raise Refused('%s is not stored in a member run' % own)
    check_path(path)
    conf = conf or paths.conf()
    if not re.fullmatch(r"[a-z][a-z0-9]{0,23}", project or ""):
        raise Refused("no project named %r" % project)
    pdir = os.path.join(conf, "projects")
    target = os.path.join(pdir, project + ".json")
    if not os.path.isfile(target):
        raise Refused("no readable stored answers for project %s" % project)      # before the lock: no lock file is made for a name that has no answers
    try:
        # the lock of the answers (lib/answers_lock.py), from the read to the write: the whole file is written back, so an id made meanwhile must not be lost
        with answers_lock.held(conf, project):
            _store(project, path, value, conf, pdir, target)
    except answers_lock.LockError as e:
        raise Refused(str(e))


def _store(project, path, value, conf, pdir, target):
    """The read, the change, the validation and the write of store(), under the lock."""
    try:
        with open(target) as f:
            doc = json.load(f)
    except (OSError, ValueError):
        raise Refused("no readable stored answers for project %s" % project)
    if not isinstance(doc, dict):
        raise Refused("the stored answers of project %s are not an object" % project)
    root = path.split('.')[0]
    models = doc.get(root)
    if models is None:
        models = doc[root] = {}
    if not isinstance(models, dict):
        raise Refused("%s of project %s is not an object" % (root, project))
    key = path.split(".")[1:]
    node = models
    for n, k in enumerate(key[:-1]):
        node = node.setdefault(k, {})
        if not isinstance(node, dict):
            raise Refused("%s of project %s is not an object" % (".".join(["models"] + key[:n + 1]), project))
    node[key[-1]] = value
    fd, tmp = tempfile.mkstemp(prefix=".gated.", dir=pdir)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(doc, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.chmod(tmp, 0o600)
        r = subprocess.run([os.path.join(HERE, "project.sh"), "validate", tmp], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                           env=dict(os.environ, QARGI_CONF=conf))
        if r.returncode != 0:
            raise Refused("that would make the project invalid: %s" % (r.stdout or r.stderr).strip())
        os.replace(tmp, target)
        tmp = None
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _read_answers(path, empty_ok):
    """The answers in the file PATH; {} for an empty or missing file when EMPTY_OK (nothing stored). ValueError when they cannot be read."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except FileNotFoundError:
        if empty_ok:
            return {}
        raise ValueError("%s: no such file" % path)
    except OSError as e:
        raise ValueError("%s: %s" % (path, e.strerror or e))
    if not data.strip() and empty_ok:
        return {}
    try:
        return json.loads(data)
    except ValueError:
        raise ValueError("%s: not JSON" % path)


def owner_main(argv):
    """The verbs owner-policy and owner-changed (the module's header)."""
    try:
        if argv[0] == "owner-policy" and len(argv) == 2:
            print(json.dumps(owner_policy(_read_answers(argv[1], False)), sort_keys=True, separators=(",", ":")))
            return 0
        if argv[0] == "owner-changed" and len(argv) in (2, 3):
            for p in owner_changed(_read_answers(argv[1], False), _read_answers(argv[2], True) if len(argv) == 3 else {}):
                print(p)
            return 0
    except ValueError as e:
        print("qargi: the owner answers cannot be read: %s" % e, file=sys.stderr)
        return 2
    print("usage: gated_answers.py owner-policy FILE | owner-changed NEWFILE [STOREDFILE]", file=sys.stderr)
    return 2


def main(argv):
    if argv and argv[0] in ("owner-policy", "owner-changed"):
        return owner_main(argv)
    conf = None
    if "--conf" in argv:
        k = argv.index("--conf")
        conf = argv[k + 1] if k + 1 < len(argv) else None
        argv = argv[:k] + argv[k + 2:]
        if conf is None:
            print("qargi: --conf needs a directory", file=sys.stderr)
            return 2
    if len(argv) != 4 or argv[0] != "store":
        print("usage: gated_answers.py store PROJECT PATH JSON [--conf DIR]", file=sys.stderr)
        return 2
    try:
        value = json.loads(argv[3])
    except ValueError:
        print("qargi: the value is not JSON", file=sys.stderr)
        return 2
    try:
        store(argv[1], argv[2], value, conf)
    except Refused as e:
        print("qargi: %s; nothing changed" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
