#!/usr/bin/env python3
"""The answers that need a plan token and the owner's words, and what counts as a change of one. store and remove write the dedicated ones
(check_path); they have no gate of their own, so only a verb that has passed its plan token may call them, and the guard refuses the script to a
member. For the owner, push, attribution and check answers it only compares (owner-policy, owner-changed, push-*, trailer-changed, check-*,
sandbox-*): lib/project.sh gates them. What is compared is the effective value: an absent answer counts as its default, and a holder that is
not an object keeps its own name, so it never equals a valid one. A file that cannot be read exits 2."""
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import paths
import answers_lock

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
    pass


def _get(doc, path):
    """Not present when a step is missing or not an object."""
    node = doc
    for k in path.split("."):
        if not isinstance(node, dict) or k not in node:
            return False, None
        node = node[k]
    return True, node


def owner_policy(doc):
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
    a, b = owner_policy(new), owner_policy(old or {})
    return [p for p in sorted(set(a) | set(b)) if a.get(p, OWNER_ANSWERS.get(p)) != b.get(p, OWNER_ANSWERS.get(p))]


# path -> (default, order from the narrowest to the widest, what it is about, what each value grants). An order of None: push_kind has the rule of the
# branch pattern. The texts are printed by push_text and push_flow.
_RELEASE_UNREAD = "nothing reads this answer yet: no lead gets a release tool, and each release takes its own approval"
PUSH_ANSWERS = {"lead.push.local": (False, (False, True), "the session leading", (
                    "asks before every push it makes by hand",
                    "may push the branches of lead.push.branch_pattern and open pull requests without asking; each merge and each release still needs the owner's word "
                    "(the pattern is an instruction: only branch protection on origin enforces it)")),
                "lead.push.cloud": ("none", ("none", "branches"), "the cloud lead", (
                    "never pushes",
                    "may push the branches of lead.push.branch_pattern and open pull requests without asking; its token can write to every branch that origin does not protect")),
                "lead.push.branch_pattern": ("agent/*", None, "the branches a lead with a grant is told to push",
                                             "the ones this pattern matches (an instruction: only branch protection on origin enforces it)"),
                "lead.push.merge": ("ask", ("never", "ask"), "the cloud lead's merge tool", (
                    "not given to it",
                    "given to it, and the owner is asked for each merge")),
                "lead.push.release": ("ask", ("never", "ask"), "releases by a lead", (_RELEASE_UNREAD, _RELEASE_UNREAD)),
                "branches.push_features": ("never", ("never", "when-shared", "always"), "feature branches", (
                    "not pushed by start, merge and sync",
                    "pushed by start, merge and sync when origin already has the branch",
                    "pushed by start, merge and sync")),
                "branches.push_develop": (True, (False, True), "develop", (
                    "not pushed by feature finish",
                    "pushed by feature finish, under its plan and your rules for a finish (qargi help approvals)")),
                "branches.develop_deploys": (None, (True, None, False), "a push of develop", (
                    "deploys or publishes something, so every feature finish asks you",
                    "is not known to deploy or publish nothing, so every feature finish asks you",
                    "deploys and publishes nothing, so feature finish pushes develop without asking you while its other conditions hold"))}
PUSH_HOLDERS = ("lead", "lead.push", "branches")
WIDEST_PATTERN = "agent/*"
PATTERN_RE = re.compile(r"agent/[A-Za-z0-9._*-]*")     # what project validate takes for lead.push.branch_pattern


def _json(value):
    """Two values are compared by it, so that true and 1, or 1 and 1.0, never count as equal."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def push_policy(doc):
    out = {}
    doc = doc if isinstance(doc, dict) else {}
    for holder in PUSH_HOLDERS:
        parent, _, key = holder.rpartition(".")
        held, node = _get(doc, parent) if parent else (True, doc)
        if held and isinstance(node, dict) and key in node and not isinstance(node[key], dict):
            out[holder] = node[key]
    for path, (default, *_) in PUSH_ANSWERS.items():
        held, value = _get(doc, path)
        out[path] = value if held else default
    return out


def _rank(value, order):
    for n, v in enumerate(order):
        if _json(v) == _json(value):
            return n
    return None


def push_kind(path, old, new):
    """A value outside the order counts as a widening. Two branch patterns cannot be compared: away from agent/*, the widest one validate allows,
    is a narrowing, every other change a widening."""
    if _json(old) == _json(new):
        return "unchanged"
    order = PUSH_ANSWERS[path][1]
    if order is None:
        narrower = _json(old) == _json(WIDEST_PATTERN) and isinstance(new, str) and PATTERN_RE.fullmatch(new)
        return "narrowed" if narrower else "widened"
    a, b = _rank(old, order), _rank(new, order)
    if a is None or b is None or b > a:
        return "widened"
    return "narrowed"


def push_changed(new, old):
    a, b = push_policy(new), push_policy(old or {})
    return [(p, b[p], a[p], push_kind(p, b[p], a[p])) for p in PUSH_ANSWERS]


def push_meaning(path, value):
    _, order, about, grants = PUSH_ANSWERS[path]
    if order is None:
        return "%s: %s" % (about, grants)
    n = _rank(value, order)
    return "%s: %s" % (about, "a value qargi does not know" if n is None else grants[n])


def push_text(lines):
    """The token of a plan covers the rows and never this text. ValueError when LINES are not those rows."""
    rows = [line.split("\t") for line in lines]
    if [r[0] for r in rows] != list(PUSH_ANSWERS) or any(len(r) != 4 or r[3] not in ("widened", "narrowed", "unchanged") for r in rows):
        raise ValueError("the eight rows of push-changed are expected")
    out = []
    for path, old, new, kind in rows:
        if kind == "unchanged":
            out.append("  %s: %s (unchanged)" % (path, new))
        else:
            out += ["  %s: %s -> %s (%s)" % (path, old, new, kind), "      " + push_meaning(path, json.loads(new))]
    return out


def push_flow(doc):
    """Read as lib/gitflow.sh reads it: any value of branches.push_features but when-shared and always pushes nothing, and only false keeps feature
    finish from pushing develop."""
    branches = doc.get("branches") if isinstance(doc, dict) and isinstance(doc.get("branches"), dict) else {}
    features = branches.get("push_features")
    features = "never" if features is None or features is False else features
    known = features if features in ("when-shared", "always") else "never"
    develop = branches.get("push_develop") is not False
    return "%s (branches.push_features %s); %s%s" % (push_meaning("branches.push_features", known), features if isinstance(features, str) else _json(features),
                                                     push_meaning("branches.push_develop", develop), "" if develop else " (branches.push_develop false)")


# the answers the attribution rule is read from (lib/gitflow.sh trailer_load), in the order a plan shows them
TRAILER_ANSWERS = ("review.trailer_policy", "review.reject_trailers", "repo.long_lived", "upstream.into")


# release.test_command stands in for test_command in release verify
CHECK_ANSWERS = ("test_command", "gates", "release.test_command", "task_check")


def sandbox_spec(value):
    value = value if isinstance(value, dict) else {"sandbox": value} if value else {}
    return "%s%s" % (value.get("sandbox") or "", "@%s" % value["sandbox_sha256"] if value.get("sandbox_sha256") else "")


def sandbox_no_looser(new, old):
    """False when one cannot be read or is not the approved one."""
    import task_check
    try:
        box, was = (task_check.Box(sandbox_spec(v)) for v in (new, old))
        profile, before = box.profile, was.profile
    except task_check.NoVerdict:
        return False
    return box.name in task_check.BUILT_IN and set(profile["unshare"]) >= set(before["unshare"]) and ("terminal" in before or "terminal" not in profile)


def check_changed(new, old):
    """kind: changed, unchanged or free (no weaker)."""
    def held(doc, path):
        present, v = _get(doc or {}, path)
        return v if present and v not in (None, "", [], {}) else None
    def kind(path, a, b):
        if _json(a) == _json(b):
            return "unchanged"
        return "free" if path == "task_check" and sandbox_no_looser(b, a) else "changed"
    return [(p, held(old, p), held(new, p), kind(p, held(old, p), held(new, p))) for p in CHECK_ANSWERS]


def trailer_policy(doc):
    """As lib/gitflow.sh trailer_load reads them: null and false count as absent."""
    doc = doc if isinstance(doc, dict) else {}
    review = doc.get("review") if isinstance(doc.get("review"), dict) else {}
    repo = doc.get("repo") if isinstance(doc.get("repo"), dict) else {}
    up = doc.get("upstream") if isinstance(doc.get("upstream"), dict) else {}

    def held(node, key, default):
        value = node.get(key)
        return default if value is None or value is False else value

    return {"review.trailer_policy": held(review, "trailer_policy", "none"),
            "review.reject_trailers": held(review, "reject_trailers", []),
            "repo.long_lived": held(repo, "long_lived", ["master", "develop"]),
            "upstream.into": held(up, "into", "upstream") if up else None}


def trailer_on(doc):
    """Only the value reject switches it on."""
    return trailer_policy(doc)["review.trailer_policy"] == "reject"


def _trailer_unread(policy):
    long_lived = policy["repo.long_lived"]
    return {b for b in (long_lived if isinstance(long_lived, list) else []) + [policy["upstream.into"]] if isinstance(b, str)}


def _trailer_covers(wide, key):
    """* stands for letters, digits and hyphens; letter case does not count."""
    return re.fullmatch("[a-z0-9*-]*".join(re.escape(p) for p in wide.lower().split("*")), key.lower()) is not None


def trailer_changed(new, old):
    """Nothing is weakened while the rule of OLD is off."""
    a, b = trailer_policy(new), trailer_policy(old or {})
    on = b["review.trailer_policy"] == "reject"
    keys, had = a["review.reject_trailers"], b["review.reject_trailers"]
    lists = all(isinstance(v, list) and all(isinstance(k, str) for k in v) for v in (keys, had))
    read_until_now = {"repo.long_lived": _trailer_unread(dict(a, **{"upstream.into": None})) - _trailer_unread(b),
                      "upstream.into": _trailer_unread(dict(a, **{"repo.long_lived": []})) - _trailer_unread(b)}
    weaker = {"review.trailer_policy": a["review.trailer_policy"] != "reject",
              "review.reject_trailers": not lists or any(not any(_trailer_covers(k, h) for k in keys) for h in had),  # not comparable: fail closed
              "repo.long_lived": bool(read_until_now["repo.long_lived"]),
              "upstream.into": bool(read_until_now["upstream.into"])}
    return [(p, b[p], a[p], "unchanged" if _json(a[p]) == _json(b[p]) else "weakened" if on and weaker[p] else "changed") for p in TRAILER_ANSWERS]


def sandbox_acceptances(doc):
    """For the write class only: no record may extend its scope to review."""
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


RUNTIME_RE = re.compile(r"[a-z][a-z0-9-]{0,40}")
SHA256_RE = re.compile(r"[0-9a-f]{64}")
FLAG_RE = re.compile(r"-[A-Za-z]")
FLAGS_MAX = 4
UTC_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


def normal_path(p):
    return (isinstance(p, str) and p.startswith("/") and not p.startswith("//") and os.path.normpath(p) == p and p != "/"
            and len(p.encode("utf-8", "surrogateescape")) <= 4096 and not any(ord(c) < 32 or ord(c) == 127 for c in p))


def flags_problem(flags, where):
    if not isinstance(flags, list) or not flags or len(flags) > FLAGS_MAX:
        return "%s: a list of one to %d flags, each a dash and one letter (-E)" % (where, FLAGS_MAX)
    for f in flags:
        if not (isinstance(f, str) and FLAG_RE.fullmatch(f)):
            return "%s: %s is not a flag: each is a dash and one letter (-E)" % (where, json.dumps(f))
    return None


def runtime_exec_record_problems(rec, path):
    """No lines: it is valid."""
    if not isinstance(rec, dict) or not {"program", "sha256", "by", "at"} <= set(rec) or set(rec) - {"program", "sha256", "script", "by", "at"}:
        return ["%s: exactly {program, sha256, by, at} and an optional script" % path]
    out = []
    if not normal_path(rec["program"]):
        out.append("%s.program: an absolute, normal path (no //, . or .. segment, no trailing slash)" % path)
    if not (isinstance(rec["sha256"], str) and SHA256_RE.fullmatch(rec["sha256"])):
        out.append("%s.sha256: the sha256 of the program, 64 lower-case hex digits" % path)
    if not (isinstance(rec["by"], str) and rec["by"].strip()):
        out.append("%s.by: a non-empty string" % path)
    if not (isinstance(rec["at"], str) and UTC_RE.fullmatch(rec["at"])):
        out.append("%s.at: a UTC time like 2026-10-31T12:00:00Z" % path)
    if "script" in rec:
        sc = rec["script"]
        if not isinstance(sc, dict) or not {"path", "sha256"} <= set(sc) or set(sc) - {"path", "sha256", "flags"}:
            out.append("%s.script: exactly {path, sha256} and optional flags" % path)
        else:
            if not normal_path(sc["path"]):
                out.append("%s.script.path: an absolute, normal path (no //, . or .. segment, no trailing slash)" % path)
            if not (isinstance(sc["sha256"], str) and SHA256_RE.fullmatch(sc["sha256"])):
                out.append("%s.script.sha256: the sha256 of the script, 64 lower-case hex digits" % path)
            if "flags" in sc:
                why = flags_problem(sc["flags"], path + ".script.flags")
                if why:
                    out.append(why)
    return out


def runtime_exec_answers(doc):
    """Refused with the first problem. Only the local surface has one."""
    present, answer = _get(doc, "models.runtime_exec")
    if not present:
        return {}
    if not isinstance(answer, dict) or set(answer) != {"local"} or not isinstance(answer["local"], dict):
        raise Refused("models.runtime_exec: expected {local: {RUNTIME: {program, sha256, script?, by, at}}} (only the local surface)")
    for runtime, rec in answer["local"].items():
        path = "models.runtime_exec.local." + runtime
        if not RUNTIME_RE.fullmatch(runtime):
            raise Refused("%s: expected a runtime name" % path)
        bad = runtime_exec_record_problems(rec, path)
        if bad:
            raise Refused(bad[0])
    return answer["local"]


def owner_problems(doc):
    import owner_sig  # the one place owner keys are read; its principal grammar is the answer's
    out = []
    if not isinstance(doc, dict):
        return out
    for check in (sandbox_acceptances, runtime_exec_answers):
        try:
            check(doc)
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
    if re.fullmatch(r"models\.runtime_exec\.local\.[a-z][a-z0-9-]{0,40}", path or ""):
        return
    raise Refused("%s is not stored here: only models.extensions, models.extra_runtimes.local, models.run_options.local.RUNTIME, models.run_options.declared.RUNTIME, models.reads_ack.local.RUNTIME, models.accept_no_sandbox.local.RUNTIME, models.runtime_exec.local.RUNTIME, packs.member_skills and models.accept_no_barrier.%s" % (path, "|".join(SURFACES)))


OWNER_ONLY = ("packs.member_skills", "models.reads_ack", "models.accept_no_sandbox", "models.runtime_exec")


def _owner_only(path):
    """Checked before the path check, so that no such path gets further in a member run."""
    for own in OWNER_ONLY:
        if path == own or (path or '').startswith(own + '.'):
            import marshal_refs
            if os.environ.get('QARGI_MEMBER_RUN') or marshal_refs.in_member_run():
                raise Refused('%s is not stored in a member run' % own)


def store(project, path, value, conf=None, *, remove=False):
    """Nothing changes when the validation of project.sh fails. remove: the objects above that are left empty go too."""
    _owner_only(path)
    check_path(path)
    conf = conf or paths.conf()
    if not re.fullmatch(r"[a-z][a-z0-9]{0,23}", project or ""):
        raise Refused("no project named %r" % project)
    pdir = os.path.join(conf, "projects")
    target = os.path.join(pdir, project + ".json")
    if not os.path.isfile(target):
        raise Refused("no readable stored answers for project %s" % project)  # before the lock: no lock file is made for a name that has no answers
    try:
        # from the read to the write: the whole file is written back, so an id made meanwhile must not be lost
        with answers_lock.held(conf, project):
            _store(project, path, value, conf, pdir, target, remove)
    except answers_lock.LockError as e:
        raise Refused(str(e))


def remove(project, path, conf=None):
    store(project, path, None, conf, remove=True)


def _store(project, path, value, conf, pdir, target, remove=False):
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
    node, chain = models, [models]
    for n, k in enumerate(key[:-1]):
        if remove and k not in node:
            raise Refused("%s is not set for project %s" % (path, project))
        node = node.setdefault(k, {})
        if not isinstance(node, dict):
            raise Refused("%s of project %s is not an object" % (".".join(["models"] + key[:n + 1]), project))
        chain.append(node)
    if not remove:
        node[key[-1]] = value
    elif key[-1] not in node:
        raise Refused("%s is not set for project %s" % (path, project))
    else:
        del node[key[-1]]
        for n in range(len(key) - 1, 0, -1):
            if chain[n]:
                break
            del chain[n - 1][key[n - 1]]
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
    """{} for an empty or missing file when EMPTY_OK; ValueError when it cannot be read."""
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


def push_main(argv):
    try:
        if argv[0] == "push-text" and len(argv) == 1:
            print("\n".join(push_text(sys.stdin.read().splitlines())))
            return 0
        if argv[0] == "push-flow" and len(argv) == 2:
            print(push_flow(_read_answers(argv[1], False)))
            return 0
        if argv[0] == "push-policy" and len(argv) == 2:
            print(_json(push_policy(_read_answers(argv[1], False))))
            return 0
        if argv[0] == "push-changed" and len(argv) in (2, 3):
            rows = push_changed(_read_answers(argv[1], False), _read_answers(argv[2], True) if len(argv) == 3 else {})
            for path, old, new, kind in rows:
                print("%s\t%s\t%s\t%s" % (path, _json(old), _json(new), kind))
            return 0
    except ValueError as e:
        print("qargi: the push answers cannot be read: %s" % e, file=sys.stderr)
        return 2
    print("usage: gated_answers.py push-policy FILE | push-changed NEWFILE [STOREDFILE] | push-text < ROWS | push-flow FILE", file=sys.stderr)
    return 2


def trailer_main(argv):
    if len(argv) not in (2, 3):
        print("usage: gated_answers.py trailer-changed NEWFILE [STOREDFILE]", file=sys.stderr)
        return 2
    try:
        rows = trailer_changed(_read_answers(argv[1], False), _read_answers(argv[2], True) if len(argv) == 3 else {})
    except ValueError as e:
        print("qargi: the answers of the attribution rule cannot be read: %s" % e, file=sys.stderr)
        return 2
    for path, old, new, kind in rows:
        print("%s\t%s\t%s\t%s" % (path, _json(old), _json(new), kind))
    return 0


def check_main(argv):
    if len(argv) not in (2, 3):
        print("usage: gated_answers.py check-changed NEWFILE [STOREDFILE]", file=sys.stderr)
        return 2
    try:
        rows = check_changed(_read_answers(argv[1], False), _read_answers(argv[2], True) if len(argv) == 3 else {})
    except ValueError as e:
        print("qargi: the checks of the project cannot be read: %s" % e, file=sys.stderr)
        return 2
    for path, old, new, kind in rows:
        print("%s\t%s\t%s\t%s" % (path, _json(old), _json(new), kind))
    return 0


def pin_main(argv):
    import task_check
    try:
        value = _get(_read_answers(argv[1], False), "task_check")[1]
        name = value.get("sandbox") if isinstance(value, dict) else None
        if isinstance(name, str) and name and name not in task_check.BUILT_IN:
            print(task_check.load_profile(name)[1])
    except (IndexError, ValueError, task_check.NoVerdict) as e:
        print("qargi: %s" % e, file=sys.stderr)
        return 2
    return 0


def _printable(text):
    return "".join(c if " " <= c <= "~" else "?" for c in text)


def _path(path):
    """The sandbox binds what a link leads to, and the sha256 of the profile does not cover that."""
    real = os.path.realpath(path)
    return _printable(path) + ("" if real == path else " (a link: a check gets %s now, and later what it leads to then)" % _printable(real))


def sandbox_lines(value):
    """What the sandbox profile of the answer VALUE (task_check) gives a check, for the plan the owner approves. Raises task_check.NoVerdict when the file is not
    the one whose sha256 VALUE holds, so what is shown is what the token covers."""
    import task_check
    box = task_check.Box(sandbox_spec(value))
    profile, env = box.profile, box.profile["env"]
    origin = "built into qargi" if box.name in task_check.BUILT_IN else os.path.join(task_check.profiles_dir(), box.name + ".json")
    modes = {"ro": "read-only", "overlay": "writable, and what is written is thrown away"}
    return (["the sandbox profile %s (%s) gives a check, beside the programs of the system:" % (_printable(box.name), _printable(origin))]
            + (["  folder, %s: %s" % (modes[b["mode"]], _path(b["path"])) for b in profile["binds"]] or ["  folder: none"])
            + ["  path under a hidden directory, read-only: %s" % _path(p) for p in profile.get("expose", [])]
            + (["  variable: %s=%s" % (_printable(e["name"]), _printable(json.dumps(e["value"]))) for e in env["set"]]
               + ["  variable: %s, as it is in your environment" % _printable(n) for n in env["pass"]] or ["  variable: none"])
            + ["  terminal: %s" % ("pseudo-terminals of its own" if "terminal" in profile else "none"),
               "  namespaces of its own: %s" % ", ".join(profile["unshare"])])


def shown_main(argv):
    import task_check
    try:
        lines = sandbox_lines(_get(_read_answers(argv[1], False), "task_check")[1])
    except (IndexError, ValueError, task_check.NoVerdict) as e:
        print("qargi: %s" % e, file=sys.stderr)
        return 2
    print("\n".join(lines))
    return 0


def check_peers(name, new, old):
    """The other projects of the same git common directory that check otherwise. A path that is no repository yet is compared as a path."""
    import prefs
    def held(path):
        got = prefs.git_dir(path) if path and os.path.isdir(path) else None
        if path and not got and os.path.lexists(os.path.join(path, ".git")):
            raise ValueError("%s: git does not say what repository it is of" % path)
        return got or path
    here = held(prefs._repo(new))
    if not here or here == held(prefs._repo(old or {})):
        return []
    rows = []
    for peer, (doc, path) in prefs.stored().items():
        if peer == name:
            continue
        if not isinstance(doc, dict):
            import help
            where = next((f for f in help.project_files() if os.path.basename(f) == peer + ".json"), peer + ".json")
            raise ValueError("the stored answers of %s cannot be read, so whether it holds this repository is not known: %s. Correct that file (qargi project validate "
                             "FILE says what is wrong with it), then run this again" % (peer, where))
        if held(path) == here:
            rows += [(peer, p, theirs, mine) for p, theirs, mine, kind in check_changed(new, doc) if kind == "changed"]
    return rows


def peers_main(argv):
    if len(argv) not in (3, 4):
        print("usage: gated_answers.py check-peers NAME NEWFILE [STOREDFILE]", file=sys.stderr)
        return 2
    try:
        rows = check_peers(argv[1], _read_answers(argv[2], False), _read_answers(argv[3], True) if len(argv) == 4 else {})
    except (OSError, ValueError, RecursionError) as e:
        print("qargi: the checks of the projects that hold the repository cannot be compared: %s" % e, file=sys.stderr)
        return 1
    for peer, path, theirs, mine in rows:
        print("%s\t%s\t%s\t%s" % (peer, path, _json(theirs), _json(mine)))
    return 0


def main(argv):
    if argv and argv[0] == "check-peers":
        return peers_main(argv)
    if argv and argv[0] == "check-changed":
        return check_main(argv)
    if argv and argv[0] == "sandbox-pin":
        return pin_main(argv)
    if argv and argv[0] == "sandbox-shown":
        return shown_main(argv)
    if argv and argv[0] == "trailer-changed":
        return trailer_main(argv)
    if argv and argv[0] in ("owner-policy", "owner-changed"):
        return owner_main(argv)
    if argv and argv[0] in ("push-policy", "push-changed", "push-text", "push-flow"):
        return push_main(argv)
    conf = None
    if "--conf" in argv:
        k = argv.index("--conf")
        conf = argv[k + 1] if k + 1 < len(argv) else None
        argv = argv[:k] + argv[k + 2:]
        if conf is None:
            print("qargi: --conf needs a directory", file=sys.stderr)
            return 2
    if len(argv) == 3 and argv[0] == "remove":
        try:
            remove(argv[1], argv[2], conf)
        except Refused as e:
            print("qargi: %s; nothing changed" % e, file=sys.stderr)
            return 1
        return 0
    if len(argv) != 4 or argv[0] != "store":
        print("usage: gated_answers.py store PROJECT PATH JSON [--conf DIR] | remove PROJECT PATH [--conf DIR]", file=sys.stderr)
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
