#!/usr/bin/env python3
"""Read the proof line of `qargi feature finish` from the merge commit of a push to develop, and say whether it is accepted.

Run by the `carry` job of .github/workflows/test.yml (push to develop only) as `python3 -I .github/proof.py`, in the checkout of the pushed
commit (full history), before the step that asks GitHub for a carried verdict. Standard library only; no network, no token. It ALWAYS exits 0
and writes to GITHUB_OUTPUT exactly three lines, each key once, in this order:
    proof_tree=HEX|none          proof_reason=CODE          proof=true|false
On success the values are `proof_tree=<the tree of HEAD>`, `proof_reason=ok` and `proof=true`; on any refusal they are `proof_tree=none`, the
code and `proof=false`. The flag comes last, and a write that fails stops there, so a decision cut short never holds `proof=true`; the workflow
takes the proof side of `fast` only from the complete output. The workflow then runs only the fast tier for the push (job `smoke`) instead of the five shards.

What the line is: a claim, not a proof. `qargi feature finish` writes it into the body of its merge of a feature into develop, from the
verify record of the feature head: this tree, this suite command, a pass, the time. CI trusts whoever wrote the merge message, which is
`qargi feature finish` in the normal case and anyone who can push develop otherwise; CI does not check that a suite ran, where, or with
which tools. The workflow, this file and .github/proof-commands.txt come from the pushed checkout: the authority that can push develop can
change any of them, and review of a change to them is the guard. What bounds the claim is the release pull request into master: it always
schedules the whole suite. See docs/flow/git-flow.md.

The conditions, in this order; the first that fails gives its code (REASONS below says each in words):
  event          a push of refs/heads/develop
  flags          the event's `created` and `forced` are both present, JSON booleans, and false
  head-moved     the event's `after`, GITHUB_SHA and the checkout's HEAD are one commit
  read           the commit object is at most 65536 bytes
  not-a-merge    exactly two parents, P1 and P2
  not-one-merge  the event's `before` is P1 (not all zeros)
  shape          the message is the five lines `feature finish` writes, and the subject names a feature branch
  line-format    the line has the layout, with values of letters, digits, `.` and `-` only
  line-version   the version of the line is 1
  ancestry       P1 is an ancestor of P2
  merge-tree     the tree of P2 is the tree of HEAD
  tree-differs   the line's tree is the tree of HEAD
  head-differs   the line's head is P2
  not-pass       the line says pass
  run-gates      the line is not a claim of declared gates (it is shown, never accepted)
  run-unknown    the line says run command
  policy-*       .github/proof-commands.txt is the same file in P1 and in HEAD, exists in P1, and is small
  ci-changed     nothing under .github/ differs between P1 and HEAD (a change to CI itself always runs the whole suite, or the carry decides)
  suite-unknown  the file lists the line's suite digest
  stale, future  the line's time is at most PROOF_MAX_AGE_DAYS days before now and at most 600 s after it
  error          anything else (a git failure, a missing object, an unreadable event file, any exception)
No byte of the commit message, the event or git's error text is ever printed or written: the log and the summary hold the fixed text of the
code and, when accepted, the tree of the checkout's HEAD, and no field of the message (not even the version, which may carry a free suffix).
Git's error stream has a total budget (MAX_STDERR bytes); over it the command is killed and the decision is the error.

Environment: GITHUB_EVENT_NAME, GITHUB_REF, GITHUB_SHA, GITHUB_EVENT_PATH (at most 1 MiB), GITHUB_OUTPUT, GITHUB_STEP_SUMMARY,
PROOF_MAX_AGE_DAYS (default 7), PROOF_NOW (tests only: YYYYMMDDTHHMMSSZ)."""
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone

POLICY = ".github/proof-commands.txt"
CI_DIR = ".github"          # a push that changes anything below it is declined (ci-changed)
MAX_EVENT = 1 << 20      # the event file
MAX_OBJECT = 65536       # the commit object
MAX_MESSAGE = 8192
MAX_LINE = 400
MAX_VALUE = 80
MAX_POLICY = 4096
FUTURE = 600             # seconds a claim may be ahead of the clock
GIT_TIMEOUT = 30         # seconds for one git command
MAX_STDERR = 65536       # bytes of git's error text in all: more kills the command and ends in the error decision (the text itself is never kept)
GIT = "git"
CLOSING = "[claim] The line above is what qargi feature finish read from its verify record and it proves nothing by itself."
SUBJECT = re.compile(r"Merge branch 'feature/([a-z0-9]+(?:-[a-z0-9]+)*)' into develop", re.ASCII)
LAYOUT = re.compile(r"\[qargi-proof\] v(\S+) tree (\S+) head (\S+) result (\S+) at (\S+) seconds (\S+) qargi (\S+) run (\S+) suite (\S+) env (\S+)",
                    re.ASCII)
VALUE = re.compile(r"[0-9A-Za-z.-]{1,%d}" % MAX_VALUE)
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:[.-][0-9A-Za-z.-]+)?")
STAMP = re.compile(r"[0-9]{8}T[0-9]{6}Z")

REASONS = {
    "ok": "the merge message of qargi feature finish holds an accepted proof line",
    "event": "not a push to develop",
    "flags": "the push created the branch or was forced, or the event does not say",
    "head-moved": "the pushed commit is not the commit checked out",
    "read": "the commit object is too large or cannot be read",
    "not-a-merge": "the pushed commit is not a merge of two parents",
    "not-one-merge": "the push is not exactly one merge on top of the develop before it",
    "shape": "the merge message is not the five lines of qargi feature finish",
    "line-format": "the proof line has not the expected layout or values",
    "line-version": "the proof line is of another format version",
    "ancestry": "the develop before the push is not in the history of the merged feature",
    "merge-tree": "the merge has another tree than the feature head it merges",
    "tree-differs": "the proof line names another tree than the pushed one",
    "head-differs": "the proof line names another head than the feature head merged",
    "not-pass": "the proof line does not say pass",
    "run-gates": "the proof line claims declared gates, which are shown and never accepted",
    "run-unknown": "the proof line claims a run that is not the test command",
    "policy-changed": "this push changes the list of accepted commands",
    "policy-missing": "the list of accepted commands is not in the develop before the push",
    "policy-size": "the list of accepted commands is too large",
    "ci-changed": "this push changes a file under .github/ (the workflow, the reader, the carry script or the list)",
    "suite-unknown": "the proof line names a command that is not in the list",
    "stale": "the proof line is older than the limit",
    "future": "the proof line is dated in the future",
    "error": "the check could not be made",
}


class Refuse(Exception):
    """A condition that failed: args[0] is its code."""


def read_bounded(stream, limit, code):
    """At most limit+1 bytes from the stream; refuses (code) when the stream has more than limit."""
    data = stream.read(limit + 1)
    if len(data) > limit:
        raise Refuse(code)
    return data


def drop(stream, child, over):
    """Read git's error stream to its end and keep nothing (it is never shown). More than MAX_STDERR bytes in all kills the child and sets
    the flag: the decision is then the error."""
    total = 0
    while True:
        chunk = stream.read(min(4096, MAX_STDERR + 1 - total))   # never more than MAX_STDERR + 1 bytes in all
        if not chunk:
            return
        total += len(chunk)
        if total > MAX_STDERR:
            over.append(True)
            child.kill()
            return


def git(*args, limit=MAX_OBJECT, code="error", ok=(0,)):
    """(returncode, stdout bytes) of one git command, with a timeout. Both streams are read: stdout over the limit refuses with the code, stderr
    over its budget ends in the error. A return code outside `ok` is an error."""
    p = subprocess.Popen([GIT, "--no-pager", *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    over = []
    timer = threading.Timer(GIT_TIMEOUT, p.kill)
    drain = threading.Thread(target=drop, args=(p.stderr.raw, p, over), daemon=True)   # the raw pipe: a buffered reader would read ahead of the budget
    timer.start()
    drain.start()
    try:
        try:
            out = read_bounded(p.stdout, limit, code)
        except Refuse:
            p.kill()
            raise
        p.wait()
        drain.join(GIT_TIMEOUT)
    finally:
        timer.cancel()
        p.stdout.close()
        p.stderr.close()
        p.wait()
    if over or p.returncode not in ok:
        raise Refuse("error")
    return p.returncode, out


def git_text(*args, **kw):
    return git(*args, **kw)[1].decode("ascii").strip()


def is_hex(text, length):
    return len(text) == length and re.fullmatch(r"[0-9a-f]+", text, re.ASCII) is not None


def parse_commit(raw, idlen):
    """(tree, [parents], message bytes) of a raw commit; headers have continuation lines (a gpgsig header spans several)."""
    cut = raw.find(b"\n\n")
    if cut < 0:
        raise Refuse("error")
    headers, message = raw[:cut], raw[cut + 2:]
    # git's own layout, checked on the physical lines before any continuation is set aside: one tree line first, the parent lines contiguous right after it, and
    # no continuation line attached to the tree or a parent; no tree or parent header anywhere else. Continuations of later metadata (gpgsig spans several) are kept apart.
    lines = headers.split(b"\n")
    if not lines[0].startswith(b"tree "):
        raise Refuse("error")
    n = 1
    while n < len(lines) and lines[n].startswith(b"parent "):
        n += 1
    if n < len(lines) and lines[n].startswith(b" "):
        raise Refuse("error")
    fields = []
    for line in lines[n:]:
        if line.startswith(b" "):
            if not fields:
                raise Refuse("error")
            continue                      # a continuation of the header before it (gpgsig spans several)
        key, _, value = line.partition(b" ")
        fields.append((key, value))
    if any(k in (b"tree", b"parent") for k, _ in fields):
        raise Refuse("error")
    try:
        tree = lines[0][5:].decode("ascii")
        parents = [l[7:].decode("ascii") for l in lines[1:n]]
    except UnicodeDecodeError:
        raise Refuse("error")
    if not is_hex(tree, idlen) or not all(is_hex(v, idlen) for v in parents):
        raise Refuse("error")
    return tree, parents, message


def stamp(text):
    """A datetime of YYYYMMDDTHHMMSSZ, or None when it is not a valid time."""
    if not STAMP.fullmatch(text):
        return None
    try:
        return datetime.strptime(text, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def blob_of(commit, idlen):
    """The blob id of the list in a commit, or None when the file is not there (a regular file only)."""
    out = git("ls-tree", "-z", commit, "--", POLICY)[1]
    if not out:
        return None
    meta, _, path = out.partition(b"\t")
    parts = meta.decode("ascii").split()
    if path != POLICY.encode() + b"\0" or len(parts) != 3 or parts[1] != "blob" or parts[0] not in ("100644", "100755") or not is_hex(parts[2], idlen):
        return None
    return parts[2]


def check(env):
    """The tree of HEAD (from the checkout) when the line is accepted; Refuse(code) otherwise."""
    if env.get("GITHUB_EVENT_NAME") != "push" or env.get("GITHUB_REF") != "refs/heads/develop":
        raise Refuse("event")
    path = env.get("GITHUB_EVENT_PATH", "")
    try:
        with open(path, "rb") as f:
            event = json.loads(read_bounded(f, MAX_EVENT, "error").decode("utf-8"))
    except (OSError, ValueError):
        raise Refuse("error")
    if not isinstance(event, dict):
        raise Refuse("error")
    for flag in ("created", "forced"):
        if type(event.get(flag)) is not bool or event[flag]:
            raise Refuse("flags")
    head = git_text("rev-parse", "HEAD")
    after, sha = event.get("after"), env.get("GITHUB_SHA")
    if not (isinstance(after, str) and after == sha and sha == head and after == head):
        raise Refuse("head-moved")
    fmt = git_text("rev-parse", "--show-object-format")
    idlen = {"sha1": 40, "sha256": 64}.get(fmt)
    if idlen is None or not is_hex(head, idlen):
        raise Refuse("error")
    size = int(git_text("cat-file", "-s", head))
    if size > MAX_OBJECT:
        raise Refuse("read")
    raw = git("cat-file", "commit", head, limit=MAX_OBJECT, code="read")[1]
    tree, parents, message = parse_commit(raw, idlen)
    if len(parents) != 2:
        raise Refuse("not-a-merge")
    p1, p2 = parents
    before = event.get("before")
    if not (isinstance(before, str) and is_hex(before, idlen) and before != "0" * idlen and before == p1):
        raise Refuse("not-one-merge")
    # the five lines
    if len(message) > MAX_MESSAGE or any(b > 127 for b in message) or b"\r" in message:
        raise Refuse("shape")
    lines = message.decode("ascii").split("\n")
    if len(lines) != 6 or lines[5] != "" or lines[1] != "" or lines[3] != "" or lines[4] != CLOSING:
        raise Refuse("shape")
    m = SUBJECT.fullmatch(lines[0])
    if not m or len(m.group(1)) > 40 or m.group(1) in ("master", "develop"):
        raise Refuse("shape")
    # the line
    line = lines[2]
    m = LAYOUT.fullmatch(line) if len(line.encode("ascii")) <= MAX_LINE else None
    if not m or not all(VALUE.fullmatch(v) for v in m.groups()):
        raise Refuse("line-format")
    version, ltree, lhead, result, at, seconds, qargi, run, suite, envid = m.groups()
    if version != "1":
        raise Refuse("line-version")
    if not (is_hex(ltree, idlen) and is_hex(lhead, idlen) and is_hex(suite, 64) and stamp(at) is not None and re.fullmatch(r"[0-9]+", seconds)
            and VERSION.fullmatch(qargi) and (envid == "none" or is_hex(envid, 16))):
        raise Refuse("line-format")
    # the merge is what the line speaks of
    if git("merge-base", "--is-ancestor", p1, p2, ok=(0, 1))[0] != 0:
        raise Refuse("ancestry")
    if git_text("rev-parse", p2 + "^{tree}") != tree:
        raise Refuse("merge-tree")
    if ltree != tree:
        raise Refuse("tree-differs")
    if lhead != p2:
        raise Refuse("head-differs")
    if result != "pass":
        raise Refuse("not-pass")
    if run == "gates":
        raise Refuse("run-gates")
    if run != "command":
        raise Refuse("run-unknown")
    # the list of commands, the same file before and after the push
    b1, b2 = blob_of(p1, idlen), blob_of(head, idlen)
    if b1 != b2:
        raise Refuse("policy-changed")
    if b1 is None:
        raise Refuse("policy-missing")
    if int(git_text("cat-file", "-s", b1)) > MAX_POLICY:
        raise Refuse("policy-size")
    # a change to CI itself (the workflow, this reader, the carry script, the list) is never taken on a claim: the whole suite tests the changed workflow at once
    if git("ls-tree", "-z", p1, "--", CI_DIR)[1] != git("ls-tree", "-z", head, "--", CI_DIR)[1]:
        raise Refuse("ci-changed")
    text = git("cat-file", "blob", b1, limit=MAX_POLICY, code="policy-size")[1].decode("utf-8")
    digests = {hashlib.sha256(l.encode("utf-8")).hexdigest() for l in text.split("\n") if l.strip() and not l.startswith("#")}
    if suite not in digests:
        raise Refuse("suite-unknown")
    # fresh
    try:
        days = int(env.get("PROOF_MAX_AGE_DAYS", "7"))
        now = stamp(env["PROOF_NOW"]) if env.get("PROOF_NOW") else datetime.now(timezone.utc)
    except ValueError:
        raise Refuse("error")
    if now is None or days < 0:
        raise Refuse("error")
    claimed = stamp(at)
    if claimed < now - timedelta(days=days):
        raise Refuse("stale")
    if claimed > now + timedelta(seconds=FUTURE):
        raise Refuse("future")
    return tree


def append(path, text):
    """Append text to the file; False when it could not be written (and then nothing else is written)."""
    try:
        with open(path, "a") as f:
            f.write(text)
        return True
    except OSError:
        print("proof: a file named by the environment cannot be written")
        return False


def publish(path, tree, code):
    """The decision as three lines, the positive flag last: a write that stops half way can leave the tree and the reason, never `proof=true`
    without them. The workflow takes the proof side of `fast` from all three."""
    lines = ["proof_tree=%s\n" % tree, "proof_reason=%s\n" % code, "proof=%s\n" % ("true" if code == "ok" else "false")]
    for line in lines:
        if not append(path, line):
            return False
    return True


def main():
    env = os.environ
    try:
        tree = check(env)
        code = "ok"
    except Refuse as r:
        code, tree = str(r.args[0]), "none"
        if code not in REASONS:
            code = "error"
    except Exception:
        code, tree = "error", "none"
    out = env.get("GITHUB_OUTPUT")
    published = bool(out) and publish(out, tree, code)
    if code == "ok" and not published:
        line = "proof: the decision was unavailable to the workflow"
    elif code == "ok":
        line = "proof: accepted: the fast tier only runs; tree %s (a claim of qargi feature finish)" % tree   # the tree is HEAD's own, read from the checkout
    else:
        line = "proof: not accepted (%s): %s" % (code, REASONS[code])
    print(line)
    if env.get("GITHUB_STEP_SUMMARY"):
        append(env["GITHUB_STEP_SUMMARY"], line + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
