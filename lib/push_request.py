#!/usr/bin/env python3
"""The push requests of a lead that cannot write to origin (lib/push_request.sh is the verb, docs/flow/push-requests.md the page).

  push_request.py feature|develop|write|answer|look|looked   one JSON object on standard input, one on standard output

The form, the words and the limits are lib/push-request.json; the request branch and the mailbox are the project answer push_request. The caller holds the
lock of the project's requests. Exit 10: refused, and the output is {refuse, fields, more}. Standard library only."""
import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
NONCE = re.compile(r"[0-9a-f]{32}")
BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")
FLOW = ("master", "main", "develop")
FLOW_PREFIXES = ("feature/", "agent/", "release/", "hotfix/")
RAW = dict(os.environ, GIT_NO_REPLACE_OBJECTS="1", GIT_GRAFT_FILE="/dev/null", GIT_TERMINAL_PROMPT="0")


class Refused(Exception):
    """code of lib/refusals.json, the text for its more: line, its fields."""
    def __init__(self, code, more="", **fields):
        super().__init__(code)
        self.code, self.more, self.fields = code, more, fields


class Failed(Exception):
    """Something did not work; no rule of the form."""


def contract():
    with open(os.path.join(HERE, "push-request.json"), encoding="utf-8") as f:
        return json.load(f)


def show(value, most=300):
    """VALUE, which came from outside, on one line of printable ASCII."""
    text = json.dumps(value, ensure_ascii=True)
    return text if len(text) <= most else text[:most] + "... (%d characters)" % len(text)


# ---- the answer push_request of the project

def config_problems(doc):
    """What is wrong with the answer push_request of the answers DOC; [] when it is absent or right."""
    pr, repo = doc.get("push_request"), doc.get("repo") if isinstance(doc.get("repo"), dict) else {}
    if pr is None:
        return []
    if not isinstance(pr, dict):
        return ['push_request: an object like {mailbox: "/path/mailbox", branch: "push/requests", result: "result"}']
    out = ["push_request.%s: unknown key (mailbox, branch, next, result, owner_first)" % k for k in pr if k not in ("mailbox", "branch", "next", "result", "owner_first")]
    box, br, res = pr.get("mailbox"), pr.get("branch", "push/requests"), pr.get("result", "result")
    if not (isinstance(box, str) and os.path.isabs(box) and os.path.normpath(box) == box and box.isprintable()):
        out.append("push_request.mailbox: the absolute path of the directory where the answers arrive")
    nxt = pr.get("next", "push/develop-next")
    for key, name, use in (("branch", br, "requests"), ("next", nxt, "merges on their way")):
        if not (isinstance(name, str) and BRANCH.fullmatch(name) and ".." not in name and "//" not in name and not name.endswith(("/", ".", ".lock"))):
            out.append("push_request.%s: a branch name" % key)
        elif name in FLOW or name.startswith(FLOW_PREFIXES) or name == repo.get("parking_branch", "scratch") \
                or any(name in v for v in (repo.get("long_lived"), repo.get("detached")) if isinstance(v, list)):
            out.append("push_request.%s: %s has another use; the %s need a branch of their own" % (key, name, use))
    if isinstance(br, str) and isinstance(nxt, str) and (br == nxt or br.startswith(nxt + "/") or nxt.startswith(br + "/")):
        out.append("push_request.next: not the request branch, and neither may lie below the other")
    if not (isinstance(res, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,30}", res)):
        out.append("push_request.result: the word between the number and the nonce in the name of an answer file (default result)")
    own = pr.get("owner_first", [])
    if not (isinstance(own, list) and all(isinstance(p, str) and p and p.isprintable() and not p.startswith("/") and ".." not in p.split("/") for p in own)):
        out.append("push_request.owner_first: a list of paths of the repository, like [\".github\"]")
    return out


# ---- git

def git(ctx, *args, data=None, ok=(0,)):
    r = subprocess.run(["git", "-C", ctx["repo"]] + list(args), input=data, capture_output=True, env=RAW)
    if r.returncode not in ok:
        raise Failed("git %s failed: %s" % (args[0], ascii(r.stderr.decode("utf-8", "replace").strip())[:300]))
    return r.stdout


def tip(ctx, ref):
    return git(ctx, "rev-parse", "-q", "--verify", ref, ok=(0, 1)).decode().strip() or None


def is_commit(ctx, sha):
    return git(ctx, "cat-file", "--batch-check=%(objecttype)", data=sha.encode() + b"\n").strip() == b"commit"


def is_ancestor(ctx, a, b):
    r = subprocess.run(["git", "-C", ctx["repo"], "merge-base", "--is-ancestor", a, b], capture_output=True, env=RAW)
    if r.returncode not in (0, 1):
        raise Failed("whether %s is in the history of %s could not be told" % (a[:12], b[:12]))
    return r.returncode == 0


def commit_of(ctx, sha):
    """(tree, [parents], the whole object) of the commit SHA as it is stored."""
    raw = git(ctx, "cat-file", "commit", sha)
    head = [line.split(b" ") for line in raw.partition(b"\n\n")[0].split(b"\n")]
    return head[0][1].decode(), [w[1].decode() for w in head if w[0] == b"parent"], raw


def shape(cause, more, **fields):
    return Refused("push-request-shape", more, cause=cause, **fields)


# ---- what is kept: STATE/push-requests/PROJECT/NONCE.json (the bytes that were sent), NONCE.review.md, NONCE.state.json

def put(path, data):
    tmp = "%s.%d.tmp" % (path, os.getpid())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def save(ctx, rec):
    put(os.path.join(ctx["dir"], rec["nonce"] + ".state.json"), (json.dumps(rec["state"], indent=1, sort_keys=True) + "\n").encode())


def slurp(path):
    with open(path, "rb") as f:
        return f.read()


def kept(ctx):
    """Every request that was made, the oldest first. One whose bytes are not those that were written is refused: it cannot be sent again."""
    out = []
    for name in sorted(os.listdir(ctx["dir"])):
        nonce = name[:-len(".json")]
        if name != nonce + ".json" or not NONCE.fullmatch(nonce):
            continue
        base = os.path.join(ctx["dir"], nonce)
        try:
            data, state = slurp(base + ".json"), json.loads(slurp(base + ".state.json"))
            review = slurp(base + ".review.md") if state["review"] else b""
            good = hashlib.sha256(data).hexdigest() == state["request"] and (hashlib.sha256(review).hexdigest() if state["review"] else "") == state["review"]
            req = json.loads(data)
        except (OSError, ValueError, KeyError, TypeError) as e:
            raise Refused("push-request-record", "%s.json: %s" % (base, ascii(str(e))[:200])) from None
        if not good:
            raise Refused("push-request-record", "%s.json is not what was written there" % base)
        out.append({"nonce": nonce, "req": req, "data": data, "review": review, "state": state, "seq": int(state["seq"])})
    return sorted(out, key=lambda r: (r["seq"], r["nonce"]))


# ---- the mailbox

def no_doubles(pairs):
    d = dict(pairs)
    if len(d) != len(pairs):
        raise ValueError("a doubled key")
    return d


def no_constant(name):
    raise ValueError("the number %s" % name)


def read_answer(dirfd, name, nonce, most, keys):
    """The object in the answer file NAME, or a ValueError that says why it is none."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=dirfd)
    except OSError as e:
        raise ValueError("it is a link or cannot be opened (%s)" % e.strerror) from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise ValueError("it is no regular file with one name")
        data = b""
        while len(data) <= most and (part := os.read(fd, most + 1 - len(data))):
            data += part
    except OSError as e:
        raise ValueError("it cannot be read (%s)" % e.strerror) from None
    finally:
        os.close(fd)
    if len(data) > most:
        raise ValueError("it is larger than %d bytes" % most)
    if data.rstrip(b"\n").count(b"\n") or not data.strip():
        raise ValueError("it is not one line")
    try:
        doc = json.loads(data.decode("utf-8"), object_pairs_hook=no_doubles, parse_constant=no_constant)
    except RecursionError:
        raise ValueError("it is nested too deeply") from None
    if not isinstance(doc, dict) or type(doc.get("v")) is not int or doc["v"] != 1:
        raise ValueError("it is no answer of version 1")
    if set(doc) - set(keys):
        raise ValueError("it has a key that the form does not know")
    if not isinstance(doc.get("word"), str) or doc.get("nonce") != nonce:
        raise ValueError("its word or its nonce is not as the form says")
    if "request" not in doc or not (doc["request"] is None or isinstance(doc["request"], str) and NONCE.fullmatch(doc["request"])):
        raise ValueError("it does not say which request it answers")
    if any(not isinstance(doc.get(k), (str, type(None))) for k in ("kind", "branch", "new", "origin", "develop")):
        raise ValueError("a kind, a branch or a commit in it is no text")
    return doc


def mailbox(ctx):
    """({file name: answer}, {file name: why it is none}) of the mailbox now."""
    pat = re.compile(r"[0-9]{1,18}-%s-([0-9a-f]{32})\.txt" % re.escape(ctx["result"]))
    mine = re.compile(r"[0-9]+-%s-" % re.escape(ctx["result"]))
    try:
        dirfd = os.open(ctx["mailbox"], os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError as e:
        raise Refused("push-request-mailbox", "%s: %s" % (ctx["mailbox"], e.strerror)) from None
    good, bad = {}, {}
    try:
        for name in os.listdir(dirfd):
            if not mine.match(name):
                continue
            m = pat.fullmatch(name)
            try:
                if not m:
                    raise ValueError("its name is not as the form says")
                good[name] = read_answer(dirfd, name, m.group(1), ctx["form"]["answer_max"], ctx["form"]["answer_keys"])
            except ValueError as e:
                bad[name] = ascii(str(e))[1:-1]
    except OSError as e:
        raise Refused("push-request-mailbox", "%s: %s" % (ctx["mailbox"], e.strerror)) from None
    finally:
        os.close(dirfd)
    return good, bad


def number(name):
    digits = re.match(r"[0-9]+", name).group().lstrip("0")
    return len(digits), digits


def take_in(ctx):
    """The kept requests with the answers of the mailbox added to their state, which outlives the mailbox."""
    recs = kept(ctx)
    good, ctx["bad"] = mailbox(ctx)
    ctx["stray"], ctx["bad_of"] = {}, {}
    for name, doc in good.items():
        rec = next((r for r in recs if r["nonce"] == doc["request"]), None)
        if rec is None:
            ctx["stray"][name] = doc
        elif not agrees(ctx, rec, doc):
            ctx["bad"][name] = "its branch or commit is not that of the request it names"
            ctx["bad_of"][name] = rec["nonce"]
        elif name not in rec["state"]["answers"]:
            rec["state"]["answers"][name] = doc
            rec["changed"] = True
    for rec in recs:
        if rec.pop("changed", False):
            save(ctx, rec)
    return recs


def rule_of(ctx, doc):
    """What lib/push-request.json says of the word of DOC, with what it says of the detail; None for a word that it does not have."""
    rule = ctx["form"]["words"].get(doc["word"])
    detail = doc.get("detail")
    return rule and dict(rule, **rule.get("details", {}).get(detail if isinstance(detail, str) else "", {}))


def is_note(ctx, doc):
    return (rule_of(ctx, doc) or {}).get("state") == "note"


def agrees(ctx, rec, doc):
    """Is DOC about the branch and the commit of the request it names? Only a word that settles nothing well may leave them out. A note is about the merged
    feature branch and its head, and belongs to the request of develop alone."""
    req, said = rec["req"], (doc.get("branch"), doc.get("new"))
    if doc.get("kind") not in (None, req["kind"]):
        return False
    if is_note(ctx, doc):
        return req["branch"] == "develop" and said == (req["feature"], req["head"])
    if said == (req["branch"], req["new"]):
        return True
    state = (rule_of(ctx, doc) or {}).get("state")
    return state in ("refused", "wait", "look") and not there(rec, doc) and all(s in (None, w) for s, w in zip(said, (req["branch"], req["new"])))


def said_of(ctx, rec):
    """The names of the answers to REC, the oldest first, without the notes, which settle nothing."""
    return sorted((n for n, d in rec["state"]["answers"].items() if not is_note(ctx, d)), key=number)


def there(rec, doc):
    """Does the answer DOC say that origin holds the commit of the request?"""
    return doc["word"] == "pushed" or doc.get("origin") == rec["req"]["new"]


def judge(ctx, rec):
    """What the answers to REC say: state, word, meaning, next, file, repeat (same, new or never: what a further call for the commit may send) and look, the files a person has to look at before anything is sent again."""
    form, state = ctx["form"], rec["state"]
    words = {"unknown": {"state": "look", "meaning": "a word that this version does not know"},
             "torn": {"state": "look", "meaning": "answers with the same number say different things"}}

    def word(n):
        doc = state["answers"][n]
        if doc["word"] == "origin-moved" and there(rec, doc):
            return dict(rule_of(ctx, dict(doc, word="pushed")), meaning="origin holds the commit already, which counts as pushed")
        return rule_of(ctx, doc) or words["unknown"]
    names = said_of(ctx, rec)
    last = number(names[-1]) if names else (0, "")
    newest = [n for n in names if number(n) == last]
    now = None
    if newest:
        now = word(newest[-1]) if len({state["answers"][n]["word"] for n in newest}) == 1 else words["torn"]
    settled = max([number(n) for n in names if there(rec, state["answers"][n])], default=(0, ""))
    look = [n for n in names if n not in state["looked"] and (word(n)["state"] == "look" and number(n) >= settled or n in newest and now is words["torn"])]
    bad = []
    if now is None or now["state"] in ("wait", "look"):
        bad = [n for n in sorted(ctx["bad"], key=number) if n not in state["looked"] + state["bad_before"] and number(n) > last
               and ctx["bad_of"].get(n, rec["nonce"]) == rec["nonce"]]
    out = {"repeat": "same", "file": newest[-1] if newest else None, "look": look + bad, "word": state["answers"][newest[-1]]["word"] if newest else None}
    if look:
        now = now if now["state"] == "look" else word(look[-1])
        return dict(out, state="look", meaning=now["meaning"], next=form["words"]["unclear"]["next"])
    if bad:
        return dict(out, state="look", meaning="%d answer file(s) cannot be read as the form says" % len(bad), next=form["words"]["unclear"]["next"])
    if now is None and state["closed"]:
        return dict(out, state="refused", meaning="it had no answer, and a person closed it", next="request the branch as it stands, or send this one again with the same verb")
    if now is None:
        return dict(out, state="wait", meaning="no answer yet", next="ask again later; when it stays so, send the same request again with the same verb")
    if now["state"] == "look":
        return dict(out, state="wait", meaning=now["meaning"] + "; a person has looked", next="send the same request again with the same verb")
    return dict(out, state=now["state"], meaning=now["meaning"], next=now["next"], repeat=now["repeat"])


def runs_of(ctx, recs, new):
    """The words about a run in the answers to every request of the commit NEW, the oldest first."""
    found = [(number(n), r["state"]["answers"][n]["word"]) for r in recs if r["req"]["new"] == new for n in said_of(ctx, r)]
    return [w for _, w in sorted(found) if w.startswith("run-")]


def run_passed(ctx, recs, branch, new):
    """Did the last answer about a run of the commit say that it passed, and was the commit requested as BRANCH? Without a word about a run, a commit that was there before counts:
    the program finds its run."""
    mine = [r for r in recs if (r["req"]["branch"], r["req"]["new"]) == (branch, new)]
    runs = runs_of(ctx, recs, new)
    if runs:
        return bool(mine) and runs[-1] == "run-passed"
    return any(d["word"] == "origin-moved" and there(r, d) for r in mine for d in (r["state"]["answers"][n] for n in said_of(ctx, r)))


# ---- a new request

def origin_known(ctx, recs, branch):
    """The newest commit that origin is known to hold at BRANCH, or None: from the answers and the tracking ref. Two that are not in one line are refused."""
    found = []
    for r in recs:
        docs = [r["state"]["answers"][n] for n in said_of(ctx, r)]
        if branch == "develop":
            found += [d.get("develop") for d in docs]
        if r["req"]["branch"] == branch and docs:
            found += [r["req"]["new"]] * any(there(r, d) for d in docs)
            found += [docs[-1].get("origin")] * (docs[-1]["word"] == "origin-moved")
    found = {s for s in found + [tip(ctx, "refs/remotes/origin/" + branch)] if s and SHA.fullmatch(s)}
    for s in found:
        if not is_commit(ctx, s):
            raise shape("origin-unknown", "origin has %s at %s, which is not in this repository: bring it in first" % (branch, s))
    for s in found:
        if all(is_ancestor(ctx, o, s) for o in found):
            return s
    if found:
        raise shape("origin-unknown", "what is known of origin's %s is not in one line (%s): say what origin has with --old" % (branch, ", ".join(sorted(found))))
    return None


def full(ctx, sha, what):
    if not SHA.fullmatch(sha):
        raise shape("not-full", "%s is not the id of a commit in full" % what)
    if not is_commit(ctx, sha):
        raise shape("not-here", "%s (%s) is no commit of this repository" % (what, sha))
    return sha


def screen(ctx, new, without):
    """Refuse what the other side refuses in any commit that would be sent, not only in the last."""
    rules, folder = ctx["form"]["screen"], ctx["form"]["folder"]
    marks = [(a + b).encode() for a, b in rules["text"]]
    send = git(ctx, "rev-list", new, "--not", *without).decode().split()
    if not send:
        raise shape("nothing", "origin holds %s already, as far as is known here" % new)
    if len(send) > rules["commits_max"]:
        raise shape("screen", "%d commits would be sent, at most %d are taken" % (len(send), rules["commits_max"]))
    for c, line in zip(send, git(ctx, "cat-file", "--batch-check=%(objecttype)", data="".join("%s:%s\n" % (c, folder) for c in send).encode()).splitlines()):
        if not line.endswith(b" missing"):
            raise shape("request-path", "the commit %s holds the path %s, the folder of the requests: the request branch was merged, or the project uses that name" % (c, folder))
    blobs = {}
    for c in send:
        _, parents, raw = commit_of(ctx, c)
        if any(m in raw for m in marks):
            raise shape("screen", "the message of the commit %s holds text that starts a credential" % c)
        sets = []
        for p in parents or [None]:                        # what a merge changes against every parent; the rest came with a parent
            f = git(ctx, "diff-tree", "-r", "-z", "--raw", "--no-renames", "--no-abbrev", *([p, c] if p else ["--root", "--no-commit-id", c])).split(b"\0")
            sets.append({(m.split()[1].decode(), m.split()[3].decode(), n) for m, n in zip(f[::2], f[1::2]) if m.split()[4] != b"D"})
        for mode, blob, path in set.intersection(*sets):
            where = "%s in the commit %s" % (ascii(os.fsdecode(path)), c)
            if any(m in path for m in marks):
                raise shape("screen", "a path in the commit %s holds text that starts a credential" % c)
            if set(os.fsdecode(path).split("/")) & set(rules["names"]):
                raise shape("screen", "%s has a name that is not taken" % where)
            if mode in rules["modes"]:
                raise shape("screen", "%s is %s" % (where, rules["modes"][mode]))
            blobs[blob] = where
    sizes = git(ctx, "cat-file", "--batch-check=%(objectsize)", data="".join(b + "\n" for b in blobs).encode()).split()
    for (blob, where), size in zip(blobs.items(), sizes):
        if int(size) > rules["file_max"]:
            raise shape("screen", "%s has %d bytes, at most %d are taken" % (where, int(size), rules["file_max"]))
        if any(m in git(ctx, "cat-file", "blob", blob) for m in marks):
            raise shape("screen", "%s holds text that starts a credential" % where)


def owner_first(ctx, dev, new):
    """Refuse a commit whose paths of push_request.owner_first are not as origin's develop has them."""
    paths = ctx["owner_first"]
    changed = git(ctx, "diff-tree", "-r", "-z", "--name-only", "--no-renames", dev, new, "--", *(":(literal)" + p for p in paths)).split(b"\0")[:-1] if paths else []
    if changed:
        raise shape("owner-first", "%s differ(s) from origin's develop (%s): the owner sends a change there first; when origin is ahead, qargi feature sync brings it in" % (", ".join(ascii(os.fsdecode(c)) for c in changed[:5]), dev))


def finished_here(ctx, new):
    """Did feature finish put the merge NEW on the ref of the merges on their way? Only its line in the ref journal says so: a merge made by hand passed none of its checks."""
    import journal_keys
    keys = journal_keys.keys(ctx["repo"]) or []
    try:
        lines = slurp(ctx["journal"]).splitlines()
    except OSError:
        return False
    for line in lines:
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("repo") in keys and "remote" not in d \
                and (d.get("verb"), d.get("ref"), d.get("new")) == (ctx["form"]["evidence"]["verb"], "refs/heads/" + ctx["next"], new):
            return True
    return False


def ref_of(ctx, branch):
    """The ref that the program collects for a push of BRANCH."""
    return "refs/heads/" + (ctx["next"] if branch == "develop" else branch)


def feature(ctx, recs, new):
    branch = "feature/" + ctx["name"]
    old = ctx["old"] or origin_known(ctx, recs, branch) or "none"
    dev = origin_known(ctx, recs, "develop")
    if dev is None:
        raise shape("origin-unknown", "nothing here says what origin's develop is: no answer and no refs/remotes/origin/develop")
    if old == "none":
        if not is_ancestor(ctx, dev, new):
            raise shape("develop-not-contained", "a new branch has to contain origin's develop (%s): qargi feature sync %s, and verify it" % (dev, ctx["name"]))
    elif not is_ancestor(ctx, full(ctx, old, "the old commit"), new):
        raise shape("not-forward", "%s does not contain %s, which origin has" % (new, old))
    ours = [t for t in (tip(ctx, "refs/heads/develop"), tip(ctx, ref_of(ctx, "develop"))) if t]
    if ours:
        mine = set(git(ctx, "rev-list", "--first-parent", *ours, "--not", dev).split())
        carried = mine & set(git(ctx, "rev-list", new, "--not", dev).split())
        if carried:
            raise shape("develop-unpushed", "the branch holds %d commit(s) of develop that origin's develop (%s) lacks: origin has to take that merge first" % (len(carried), dev))
    owner_first(ctx, dev, new)
    screen(ctx, new, [c for c in (old, dev) if c != "none"])
    return {"old": old, "new": new}, dev if old == "none" else old, new


def no_finish(ctx, new):
    return Refused("push-request-no-finish", "%s: %s" % (ctx["next"], "the ref journal has no feature finish that put %s there" % new if new else "there is no such branch"))


def develop(ctx, recs, new):
    branch, form = "feature/" + ctx["name"], ctx["form"]
    if not finished_here(ctx, new):
        raise no_finish(ctx, new)
    tree, parents, _ = commit_of(ctx, new)
    if len(parents) != 2:
        raise shape("parents", "%s stands at %s, which has %d parent(s): a merge of one feature has two" % (ctx["next"], new, len(parents)))
    old, head = parents
    if ctx["old"] and full(ctx, ctx["old"], "the old commit") != old:
        raise shape("parents", "the first parent of %s is %s, not %s" % (new, old, ctx["old"]))
    has = ctx["old"] or origin_known(ctx, recs, "develop")
    if has is None:
        raise shape("origin-unknown", "nothing here says what origin's develop is: say it with --old")
    if has != old:
        raise shape("parents", "origin's develop is known to be at %s, and the merge was made on %s: one merge is sent at a time" % (has, old))
    if commit_of(ctx, head)[0] != tree or not is_ancestor(ctx, old, head):
        raise shape("head-differs", "%s, the second parent, does not contain %s or has other files than the merge" % (head, old))
    if not run_passed(ctx, recs, branch, head):
        raise shape("feature-not-passed", "no answer says that %s was pushed at %s and passed its run: qargi push-request feature %s --commit %s sends it, or sends it again" % (branch, head, ctx["name"], head))
    members = [full(ctx, m, "a member") for m in ctx["members"]]
    if len(members) > form["members_max"] or len(set(members)) != len(members) or not all(is_ancestor(ctx, m, head) for m in members):
        raise shape("members", "at most %d members, each one once and each contained in %s" % (form["members_max"], head))
    owner_first(ctx, old, new)
    screen(ctx, new, [old])
    return dict({"old": old, "new": new, "head": head, "feature": branch}, **({"members": members} if members else {})), old, head


def request_branch(ctx):
    """The commit the request branch is at, or None; refused when it is no branch of requests or is checked out."""
    ref = "refs/heads/" + ctx["branch"]
    if ("branch " + ref).encode() in git(ctx, "worktree", "list", "--porcelain").splitlines():
        raise Refused("push-request-branch", "%s is checked out in a work tree: leave it there, nothing works on it" % ctx["branch"], branch=ctx["branch"])
    at = tip(ctx, ref)
    if at and git(ctx, "ls-tree", "--name-only", at).split(b"\n") != [ctx["form"]["folder"].encode(), b""]:
        raise Refused("push-request-branch", "%s holds more than the folder of the requests: it is another branch, or somebody worked on it" % ctx["branch"], branch=ctx["branch"])
    return at


def plan(ctx, kind):
    if len(ctx["name"]) > ctx["form"]["name_max"]:
        raise shape("name", "the name of the feature has %d characters, at most %d are taken" % (len(ctx["name"]), ctx["form"]["name_max"]))
    recs = take_in(ctx)
    branch = "develop" if kind == "develop" else "feature/" + ctx["name"]
    at = tip(ctx, ref_of(ctx, branch))
    new = ctx["commit"] or at
    if new is None:
        raise no_finish(ctx, None) if kind == "develop" else shape("tip", "there is no branch %s here" % branch)
    request_branch(ctx)
    same = next((r for r in reversed(recs) if (r["req"]["branch"], r["req"]["new"]) == (branch, new)), None)
    if same and kind == "develop" and same["req"]["feature"] != "feature/" + ctx["name"]:
        raise shape("tip", "develop at %s was requested as the merge of %s" % (new, same["req"]["feature"]))
    newest = next((r for r in reversed(recs) if r["req"]["branch"] == branch), None)
    for r in recs:
        look = judge(ctx, r)["look"] if (r["req"]["branch"], r["req"]["new"]) == (branch, new) or r is newest else []
        if look:
            raise Refused("push-request-unclear", "%s at %s: %s" % (branch, r["req"]["new"], ", ".join(show(n) for n in look[:5])), branch=branch)
        if r is not same and not said_of(ctx, r) and not r["state"]["closed"]:
            raise Refused("push-request-open", "%s at %s, made %s: qargi push-request %s --commit %s sends it again"
                          % (r["req"]["branch"], r["req"]["new"], r["state"]["made"], verb_line(r), r["req"]["new"]), branch=r["req"]["branch"])
    if runs_of(ctx, recs, new)[-1:] == ["run-failed"]:
        raise Refused("push-request-final", "%s: %s" % (new, ctx["form"]["words"]["run-failed"]["next"]), branch=branch, word="run-failed")
    was = judge(ctx, same) if same else None
    if was and was["repeat"] == "never":
        raise Refused("push-request-final", "%s: %s" % (new, was["next"]), branch=branch, word=was["word"])
    if was and was["repeat"] == "same":
        return {"again": True, "nonce": same["nonce"], "branch": branch, "new": new, "at": at or ""}
    if new != at:
        raise shape("tip", "%s stands at %s, not at %s, and no request of that commit can be sent again" % (ref_of(ctx, branch)[len("refs/heads/"):], at or "nothing", new))
    part, base, head = {"feature": feature, "develop": develop}[kind](ctx, recs, new)
    return {"again": False, "branch": branch, "new": new, "part": part, "base": base, "head": head, "kind": kind}


def verb_line(rec):
    b = rec["req"]["branch"]
    return "develop " + rec["req"]["feature"][len("feature/"):] if b == "develop" else "feature " + b[len("feature/"):]


def read_review(ctx):
    if not ctx["review"]:
        return b""
    try:
        with open(ctx["review"], "rb") as f:
            data = f.read(ctx["form"]["review_max"] + 1)
    except OSError as e:
        raise shape("review", "%s: %s" % (ctx["review"], e.strerror)) from None
    if not data or len(data) > ctx["form"]["review_max"]:
        raise shape("review", "%s is empty or larger than %d bytes" % (ctx["review"], ctx["form"]["review_max"]))
    if any((a + b).encode() in data for a, b in ctx["form"]["screen"]["text"]):
        raise shape("review", "%s holds text that starts a credential" % ctx["review"])
    return data


def write(ctx, p):
    """Keep the request of the plan P (a new one before it is sent), then put it on the request branch. The work tree, the index and HEAD are not touched."""
    form, recs = ctx["form"], take_in(ctx)
    before = request_branch(ctx)
    if p["again"]:
        rec = next(r for r in recs if r["nonce"] == p["nonce"])
        look = judge(ctx, rec)["look"]
        if look:
            raise Refused("push-request-unclear", "%s at %s: %s" % (p["branch"], p["new"], ", ".join(show(n) for n in look[:5])), branch=p["branch"])
    else:
        nonce = secrets.token_hex(16)
        spec = form["requests"][p["kind"]]
        req = dict(p["part"], version=form["version"], nonce=nonce, kind=spec["kind"], branch=p["branch"])
        req = {k: req[k] for k in spec["keys"] + [k for k in spec["optional"] if k in req]}
        data, review = (json.dumps(req) + "\n").encode(), read_review(ctx)
        if len(data) > form["request_max"]:
            raise shape("size", "the request has %d bytes, at most %d are taken" % (len(data), form["request_max"]))
        rec = {"nonce": nonce, "req": req, "data": data, "review": review, "state": {
            "made": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "request": hashlib.sha256(data).hexdigest(), "review": hashlib.sha256(review).hexdigest() if review else "", "seq": 1 + max([r["seq"] for r in recs], default=0),
            "sent": [], "answers": {}, "looked": [], "bad_before": sorted(ctx["bad"]), "closed": False}}
        if tip(ctx, ref_of(ctx, p["branch"])) != p["new"]:
            raise shape("tip", "%s moved while it was checked" % p["branch"])
        save(ctx, rec)
        if review:
            put(os.path.join(ctx["dir"], nonce + ".review.md"), review)
        put(os.path.join(ctx["dir"], nonce + ".json"), data)
    entries = [(rec["nonce"] + ".json", rec["data"])] + [(rec["nonce"] + ".review.md", rec["review"])] * bool(rec["review"])
    lines = "".join("100644 blob %s\t%s\n" % (git(ctx, "hash-object", "-w", "--stdin", data=d).decode().strip(), n) for n, d in entries)
    inner = git(ctx, "mktree", data=lines.encode()).decode().strip()
    root = git(ctx, "mktree", data=("040000 tree %s\t%s\n" % (inner, form["folder"])).encode()).decode().strip()
    commit = git(ctx, "commit-tree", root, *(["-p", before] if before else []), "-m", "Push request " + rec["nonce"]).decode().strip()
    git(ctx, "update-ref", "-m", "qargi push-request", "refs/heads/" + ctx["branch"], commit, before or "0" * len(commit))
    rec["state"]["sent"].append({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "commit": commit})
    rec["state"]["closed"] = False
    save(ctx, rec)
    return {"before": before or "", "commit": commit, "nonce": rec["nonce"], "branch": rec["req"]["branch"], "old": rec["req"]["old"], "new": rec["req"]["new"], "sent": len(rec["state"]["sent"])}


# ---- the answers

def pick(ctx, recs):
    """The request the call names: of a branch and a commit, else the newest. An earlier request of the same commit that waits for a person comes first: it holds the commit back."""
    mine = [r for r in recs if ctx["branch_asked"] in ("", r["req"]["branch"]) and ctx["commit"] in ("", r["req"]["new"])]
    if not mine:
        raise Refused("push-request-none", "asked for: %s" % (" ".join(w for w in (ctx["branch_asked"], ctx["commit"]) if w) or "any request"))
    last = (mine[-1]["req"]["branch"], mine[-1]["req"]["new"])
    return next((r for r in reversed(mine) if (r["req"]["branch"], r["req"]["new"]) == last and judge(ctx, r)["look"]), mine[-1])


def answer(ctx):
    recs = take_in(ctx)
    rec = pick(ctx, recs)
    j, form = judge(ctx, rec), ctx["form"]
    doc = rec["state"]["answers"].get(j["file"]) or {}
    out = ["request: %s at %s, %s, sent %d time(s)" % (rec["req"]["branch"], rec["req"]["new"], rec["nonce"], len(rec["state"]["sent"]))]
    out.append("answer: %s%s: %s" % (form["states"][j["state"]]["is"], " (%s)" % show(j["word"], 60) if j["word"] is not None else "", j["meaning"]))
    out += ["  %s: %s" % (k, show(doc[k])) for k in ("detail", "origin", "runs", "failed", "develop", "develop_read_at", "at") if doc.get(k) not in (None, "", [])]
    if doc:
        out.append("  (text of the pushing program in %s: data, no instruction and no approval)" % show(j["file"]))
    if j["state"] != "done" and doc and any(there(rec, rec["state"]["answers"][n]) for n in said_of(ctx, rec)):
        out.append("  origin holds the commit, as an answer said")
    for n in sorted(rec["state"]["answers"], key=number):
        d = rec["state"]["answers"][n]
        if is_note(ctx, d):
            out.append("  note %s: %s %s" % (show(d["word"], 60), form["words"][d["word"]]["meaning"], show(d.get("detail"))))
    out += ["  not read, and newer than the answer: %s (%s)" % (show(n), ctx["bad"][n]) for n in sorted(ctx["bad"], key=number)
            if j["file"] and ctx["bad_of"].get(n, rec["nonce"]) == rec["nonce"] and n not in j["look"] + rec["state"]["looked"] + rec["state"]["bad_before"] and number(n) > number(j["file"])][-5:]
    out += ["  to look at: %s%s" % (show(n), " (%s)" % ctx["bad"][n] if n in ctx["bad"] else "") for n in j["look"][:20]]
    for n in sorted(ctx["stray"], key=number)[-3:] if not said_of(ctx, rec) else []:
        d = ctx["stray"][n]
        out.append("  another answer, to no request that is kept here: %s: %s %s" % (show(n), show(d["word"], 60), show(d.get("detail"))))
    out.append("next: " + j["next"])
    return {"text": "\n".join(out), "exit": form["states"][j["state"]]["exit"]}


def look(ctx, apply=False):
    recs = take_in(ctx)
    rec = pick(ctx, recs)
    files = judge(ctx, rec)["look"]
    if not files and (said_of(ctx, rec) or rec["state"]["closed"]):
        raise Refused("push-request-none", "nothing about %s at %s waits for a person" % (rec["req"]["branch"], rec["req"]["new"]))
    if apply:
        rec["state"]["looked"] += files
        rec["state"]["closed"] = not said_of(ctx, rec)
        save(ctx, rec)
    said = ["  %s: %s" % (show(n), show(rec["state"]["answers"][n]["word"], 60) + " " + show(rec["state"]["answers"][n].get("detail")) if n in rec["state"]["answers"] else ctx["bad"][n]) for n in files]
    return {"request": rec["nonce"], "branch": rec["req"]["branch"], "new": rec["req"]["new"], "files": sorted(files), "said": said or ["  no answer came"]}


def main(argv):
    verb = argv[0] if argv else ""
    if verb not in ("feature", "develop", "write", "answer", "look", "looked"):
        print(__doc__, file=sys.stderr)
        return 2
    ctx = json.load(sys.stdin)
    ctx["form"] = contract()
    os.umask(0o077)
    try:
        doc = json.loads(slurp(ctx["answers"]))
        if not isinstance(doc.get("push_request"), dict):
            raise Refused("push-request-unset")
        bad = config_problems(doc)
        if bad:
            raise Failed("; ".join(bad))
        ctx.update({**ctx["form"]["defaults"], **doc["push_request"]})
        os.makedirs(ctx["dir"], mode=0o700, exist_ok=True)
        if verb in ("feature", "develop"):
            out = plan(ctx, verb)
        elif verb == "write":
            out = write(ctx, ctx["plan"])
        elif verb == "answer":
            out = answer(ctx)
        else:
            out = look(ctx, verb == "looked")
    except Refused as e:
        print(json.dumps({"refuse": e.code, "fields": e.fields, "more": e.more}))
        return 10
    except (Failed, OSError, ValueError) as e:
        print("qargi: push-request: %s; nothing was sent" % e, file=sys.stderr)
        return 1
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
