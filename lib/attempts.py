#!/usr/bin/env python3
"""Lead-owned lifecycle authority for prepared local runs.

Store(run) selects the lead's root with paths.state(), never from RUN. The exact
registry lifecycle:1 marker authorizes reads/transitions; absent means Legacy,
even if a state directory happens to exist. init() is the sole exception: prepare
must call it under the lock BEFORE publishing the registry marker. closed/cleaned
remain registry authority; apply records remain the integration caller's concern.

All transitions require an already exclusively locked fd 7 for this run. Shell
lc_lock acquires it; Python callers can open_lock(), dup2 to 7, then flock EX|NB.
No environment variable grants entry. Lock order: lifecycle, apply pid lock,
short leaf locks. Children that need no authority MUST use close_fds=True (shell:
7>&-), especially members, scrub/git and marshal background hold renewers.

API (snapshots are bounded bytes, never filenames supplied by the member):
  make_tmp(parent) -> TMP made and its evidence read and stamped in one step
  init(refs, epoch=, base=, base_sha=, tmp=) -> initial state; exclusive creation;
                 refuses (TmpReplaced) a TMP that is not the one make_tmp made
  show() -> validated record, including hashes of every referenced snapshot
  gate() -> baseline name/hash, epoch and strict/after-verify comparison phase
  gate_pending(refs, epoch=, owner_pid=None) -> bounded, state-bound plan owned
                 by this process, or a bounded ancestor before shell exec
  begin(pending, refs, launched=) -> commit dispatch before accepted output mutation; consumes plan once;
                 launched (in process only) is the attempt's launch fact, checked by check_launched
  member(pid) -> record a newly spawned child/session leader (pid == pgid)
  end(outcome, facts=) -> owner records completion after its member group is gone; facts (in process
                 only) are bounded by seconds_fact, usage_fact and stream_text and never make end refuse
  reconcile() -> refuse live/unknown dispatch, mark a dead dispatch lost, retain
                 stale saved copies; idempotent after interrupted begin/verify
  prepare_save() -> retain the old copy, commit and return a fresh marker
  verified(refs) -> commit verification AFTER installing the prepared copy
  saved_copy() -> current verified saved path with the exact attempt marker
  drop() -> after registry cleaned/drop commit; remove state, KEEP lock inode

Gate comparison belongs to local.sh: compare against the baseline
and phase returned by gate(), and only call gate_pending with an accepted lead
snapshot. It does not prove a git comparison. begin attaches to the first unused
attempt, otherwise opens a strict attempt whose epoch is the accepted gate time.
Prepared refs/epoch/base SHA never change. Pending plans are not authority files.

Records commit by fsync + atomic rename, mode 600 inside mode 700 directories.
Snapshots are immutable; verified snapshots are hash named. Failure before record replacement
leaves no new authority. Retention commits before dispatch. A rename interrupted before its record commit
is recovered by reconcile. Directory fsync failure after atomic replacement is
treated as committed, though persistence across power loss is not guaranteed.
Under the lock, reconcile first, then call prepare_save before each save. Build
the copy in a private temporary directory on the same filesystem, write its
returned marker as mode 600, chmod the directory 700, and rename it to runs/ID.
Only then verify and call verified(refs). Never use a member-provided marker.
Interrupted retention is recovered by reconcile; retry drop after interrupted
cleanup. Post-effect directory fsync failures warn without undoing the effect.
Retention and verification history are bounded to 32 per attempt; base names
are bounded to 1024 UTF-8 bytes without C0 controls or DEL; caller validates Git refs.
Never infer verification from RUN, saved output, or an orphaned snapshot.
The integration caller clears registry/RUN verification mirrors after begin's
commit; reg_del is a leaf operation under this lock. It must use record snapshots
for verification, including --saved, rather than saved/member-writable refs.
Liveness covers the recorded Linux process group only, not escaped descendants;
missing platform evidence is an error, not proof of death.

CLI: COMMAND RUN; mutations consume one bounded JSON object on stdin (refs is a
UTF-8 string). init: refs/epoch/base/base_sha, and tmp, the evidence make-tmp
printed (init exits 3 when TMP is no longer that directory); gate-pending:
refs/epoch; begin: pending/refs (and report_scan_required); member: pid; end: outcome;
verified: refs. The CLI never takes launched or facts: only the in-process runner writes them.
make-tmp: {parent} (a directory, or null for RUN/tmp) makes TMP and prints its
evidence {path, inode, parent, generation}; tmp-drop: that evidence, removes TMP
while it is still that directory and prints true, else false. check-tmp SCRATCH
reads the proposed parent (JSON string or null) before RUN exists.
CLI gate-pending defaults to its parent; in a pipeline/command substitution pass
owner_pid=$$ explicitly in the JSON so the shell can exec the Python runtime
which imports begin/member/end. Those owner-sensitive APIs must execute in the
runner itself, not one-shot subprocesses with different process identities.
lock-open is a shell-only handshake: prints /proc/PID/fd/N of a safely opened
regular lock, then waits for one input byte so bash can duplicate that inode.
lock-match checks fd identity; lock-check proves the inherited exclusive lock.
clean-outputs (read-only, under the lock) names every generation of the run's output that cleanup deletes and that is
still there. The live field locates the owned RUN for clone inspection even without OUT. The generations list names
the live RUN/out (live), the copy of
a save of verify that was cut off while it copied (staged: the owned save.stage/out, which the gate of clean, ready-clean,
leaves for clean to inventory and clean_begin recovers), the saved copy of verify (saved) and the retained copies of
earlier attempts (a<n>.saved.<k>), each where cleanup has put it (with an intent, RUN only while it is the directory the
intent owns, at its name or at its tombstone; the saved copy and the retained copies from their tombstones until
clean_finish has removed them, in phase deleting too). local clean keeps the side
files of all of them before it records its intent, and the intent carries what it did: clean-begin RUN --kept-stdin and
clean-discard RUN --kept-stdin take {"kept": {label: digest}, "files": [[name, sha256], ...]} on standard input (the
digest local.sh takes of what a generation held of the files it kept, and each name below runs-kept/ID that holds a file it
kept with the sha256 of its bytes, or null; no input is none; without --kept-stdin nothing is read and none is recorded)
and record them as kept and kept_files, with the decision to discard or not as discard. A clean that finds an intent
keeps again whatever the digests do not show was kept: a plain one is never finished as a discard, and a discard is
finished as one only when the command that resumes it says so too. When the digests show it all, a kept file that is no
longer in runs-kept as kept_files records it is kept again, by the decision of the intent. An intent that predates these two fields has neither (discard null,
kept null): everything is kept again, by the decision of the command that resumes it.
Errors exit 1 with qargi: diagnostics; successful JSON goes to stdout.

Directory identities: work.json, ID.clean.json and save-stage.json name a directory by device and inode, and by fs (fs_identity). btrfs gives a new
device number at each mount, so clean_pending, clean_check, recover_stage and a launch first pass what they read through _remounted, which brings a
proven directory to the numbers of this mount in memory; every later comparison stays strict. An older reader refuses the key fs.

Outcome receipt: clean_begin, after every check and before it commits the
cleanup intent, writes <state>/attempts/.receipts/ID.PREPARED.json (mode 600
in a mode 700 directory), which no clean removes. PREPARED is prepared.identity
(32 hex digits), so a run id that prepare hands out again never meets the
receipt of its earlier use; the receipts of one run id are ID.*.json. It is
one canonical JSON object of at most MAX_RECEIPT (81920) bytes with exactly
these keys; a fact that is not recorded, or not of its expected form, is null,
never guessed:
  version       2
  run           the run id (never its path)
  slug, role, class  from the lead registry row (slug, ability, class)
  project       the row's project, [a-z][a-z0-9]{0,23}
  profile       the row's profile, [a-z][a-z0-9-]{0,63}
  runtime       the row's runtime (the one prepared), [a-z][a-z0-9-]{0,40}
  mode          in-session (the row has an in_session_runtime of that form),
                command (no in_session_runtime, a runtime of that form and
                command_request 1, the request prepare made), else null
  asked_model   the row's model (the alias or id asked at prepare, for an
                in-session run too), [A-Za-z0-9][A-Za-z0-9._:@/-]{0,79}
  asked_effort  the row's effort, the effort asked at prepare, [a-z]{1,16};
                prepare writes it when it resolved an effort level, and a
                row without it gives null
  prepared      the row's started, the prepare time (a UTC timestamp)
  repo_profile  {file, sha256, why} from the row's repo_profile, where file
                is required (a name or null) and sha256 and why are null when
                the row has no such key: file the profile's file name, null
                when its text is out of the form (sha256 and why are kept:
                file null with a sha256 is a profile whose name is not kept,
                while no profile at all has sha256 null and a why); a row
                value with another key, a file that is not text, or a sha256
                or why out of its form gives null as a whole. Prepare
                writes the row's value (lib/project_profile.py resolve) in
                these forms: file
                [A-Za-z0-9][A-Za-z0-9._-]{0,63}.md or null, sha256 64 hex
                digits, why a reason word [a-z][a-z0-9-]{0,39}
  medium        {name, content}: the row's medium and medium_content, which
                prepare writes for a task with an output medium (--medium):
                the medium's name ([a-z0-9][a-z0-9-]{0,40}, lib/medium.py
                SLUG) and its content hash (16 hex digits); null for a run
                without a medium, and when either is absent or out of form
  base          {branch, commit}: the prepared base name and base commit
  final_commit  tip of a built or done private apply record, else null
  requested     {model, effort}: model_id and effort of prepared.request; a
                per-dispatch override is not in private state and not shown
  observed      {model, effort}: model is the model the usage lines of the
                current attempt name (its usage fact); effort is null, as no
                runtime reports one
  attempts     [{n, outcome, started, ended, seconds, launched, usage}] from
                each dispatch (null without one, and a fact that the dispatch
                does not hold): the attempt facts as check_launched and
                check_usage admit them; TRUNCATED to the most recent
                MAX_RECEIPT_ATTEMPTS (48), oldest dropped, never refused
  attempt_count the number of attempts made, including dropped ones
  verification  {state: verified|unverified, at}: the current attempt
  apply         done|built (private apply record), closed (registry), none
  done          {status: DONE|BLOCKED, exit_code}, and
  skips, deviations  gates with result "not run" and length of deviations:
                claims of out/manifest.json in the current verified saved
                generation only; RUN is never read
  disposition   cleaned (ordinary clean) | discarded (explicit discard)
The row's lead, actor and feature are not copied: nothing about a person is.
A receipt version names an exact set of keys. A key that is present and null
means "not recorded"; a later release may fill such a key under the same
version, but adding a key raises the version, so every key a planned part
fills is present now and null until then. A reader reads the version it
knows and counts the others; within it, it branches on disposition:
"cleaned" and "discarded" carry every key above; any other value (today
"discarded, no receipt", written in the receipt's place with version and run
only) carries just what its writer could record. A receipt of version 1 is
not read: a final one stays as it was written, and a provisional one under
the run's own name is replaced whole, as any provisional receipt whose bytes
differ from the recorded facts.
qargi itself copies no path, credential, environment value, task text or
report text. The model texts the usage lines name (usage.model, and
observed.model) and the client's version line (launched.client.version) are
the runtime's and the member's own statements, bounded to 80 printable ASCII
characters (stream_text) and not checked.
A document over the byte limit refuses; the attempt cap keeps it under it
(the worst case, every bound at its maximum, is 73869 bytes, and the limit
is the next multiple of 8 KiB above it with at least 4 KiB to spare:
test_attempts.py).
It is written whole: a temporary name, fsync, then a hard link under the
final name, which never replaces, and removal of the temporary name. Its
bytes are a function of recorded state alone (no clock), so a repeated
clean_begin finds equal bytes and writes nothing.
The receipt is PROVISIONAL until the cleanup intent is committed and final
from then on. clean_begin runs only under the run lock and after clean_check
proved that no intent is pending, so a receipt it finds under this prepared
identity was left by a clean interrupted between receipt and intent: when its
bytes differ (the run was dispatched, verified or applied again, or the clean
became a discard) it is replaced whole with atomic() (fsync, os.replace).
Once the intent is committed nothing rewrites it: resumption of an
interrupted clean starts after the intent and never calls clean_begin, and
the state that carries this prepared identity is removed by that clean.
What stands under the receipt's name and is not a bounded plain private file
(a link, another mode or owner) is never replaced: that is a refusal.
An ordinary clean that cannot write the receipt refuses before the intent,
with nothing removed. Explicit discard goes on: it tries to record {version,
run, disposition "discarded, no receipt"} in the receipt's place and says on
stderr what it did. Legacy runs have no lifecycle state: their clean keeps
its documented behaviour and gets no receipt. No command reads receipts yet
and nothing removes them.
"""
import calendar
import contextlib
import ctypes
import fcntl
import hashlib
import json
import math
import os
import re
import secrets
import shutil
import stat
import string
import struct
import subprocess
import sys
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths
import paths_doc
import packs_mcp
import provider
from procenv import now, clean_path

MAX_RECORD = 256 * 1024
DISPATCH_HEADROOM = 2048    # what end may still add to a dispatch begin committed: ended, outcome, report_scan and the attempt facts at their bounds
MAX_REFS = 1024 * 1024
MAX_REGISTRY = 8 * 1024 * 1024
MAX_ATTEMPTS = 256
MAX_SAVED = 32
MAX_VERIFICATIONS = 32
MAX_EPOCH = 253402300799
MAX_RECEIPT = 80 * 1024    # the next multiple of 8 KiB above the worst case of version 2 with 4 KiB to spare: 73869 bytes (48 attempts, every bound at its maximum, escapes included)
KEPT_LABEL = re.compile(r"live|staged|saved|a[0-9]{1,3}\.saved\.[0-9]{1,3}")
KEPT_DIGEST = re.compile(r"[0-9a-f]{64}")
MAX_RECEIPT_ATTEMPTS = 48
MAX_MANIFEST = 1024 * 1024
TMP_TOKEN = ".qargi-generation"    # the file prepare leaves in the run's TMP: the generation of that directory (work.json records its value)
RECEIPT_VERSION = 2
NO_RECEIPT = "discarded, no receipt"
NOFOLLOW = os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK


class Refuse(Exception):
    """No trusted transition is possible."""


class Legacy(Refuse):
    """Registry explicitly has no lifecycle marker; no automatic adoption."""


class ReadOnlyPatches(Refuse):
    """Signal clean-report-patches to local clean (internal exit 4)."""


class TmpReplaced(Refuse):
    """The TMP at initialization is not the directory make_tmp made for the run (the CLI exits 3)."""


def need(ok, message):
    if not ok:
        raise Refuse(message)


def integer(value, lo=1, hi=MAX_ATTEMPTS):
    return type(value) is int and lo <= value <= hi


def review_attempt(record, row):
    d = record["attempts"][-1]["dispatch"] or {}
    return row.get("class") == "read-only" or "report_scan" in d or "report_scan_required" in d


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def _pairs(pairs):
    obj = {}
    for key, value in pairs:
        need(key not in obj, "duplicate JSON key")
        obj[key] = value
    return obj


def decode(data):
    try:
        return json.loads(data, object_pairs_hook=_pairs,
                          parse_constant=lambda _: need(False, "invalid JSON constant"))
    except (ValueError, RecursionError, UnicodeError) as e:
        raise Refuse("malformed lifecycle JSON") from e


def validate_clean_product(product):
    """Ordinary write cleanup can outlive both its saved marker and apply record."""
    shape(product, "apply closed mail marker source")
    need(product["marker"] is None or (type(product["marker"]) is str and KEPT_DIGEST.fullmatch(product["marker"])),
         "invalid cleanup marker evidence")
    need(product["source"] is None or (type(product["source"]) is str
         and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", product["source"])), "invalid cleanup source evidence")
    applied = product["apply"]
    if applied is not None:
        shape(applied, "branch tip status digest")
        need(applied["status"] == "done" and isinstance(applied["branch"], str) and applied["branch"]
             and isinstance(applied["tip"], str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", applied["tip"])
             and isinstance(applied["digest"], str) and KEPT_DIGEST.fullmatch(applied["digest"]),
             "invalid cleanup apply evidence")
    need(type(product["closed"]) is bool and not (product["closed"] and applied), "invalid cleanup close evidence")
    mail = product["mail"]
    need(type(mail) is dict and all(KEPT_LABEL.fullmatch(label) and type(entries) is list and
         all(type(entry) is str and KEPT_DIGEST.fullmatch(entry) for entry in entries)
         for label, entries in mail.items()), "invalid cleanup patch evidence")
    need(applied or product["closed"] or not any(mail.values()), "uncovered cleanup patches")


def kept_map(value):
    """A record of what clean kept ({generation label: digest}), or None; anything else is refused."""
    need(value is None or (type(value) is dict and all(
        type(k) is str and KEPT_LABEL.fullmatch(k) and type(v) is str and KEPT_DIGEST.fullmatch(v) for k, v in value.items())),
        "invalid record of what was kept")
    return value


def kept_files(value):
    """A record of the names below runs-kept/<run id> that hold what clean kept ([[name, sha256], ...]), or None; anything else is refused."""
    need(value is None or (type(value) is list and all(
        type(e) is list and len(e) == 2 and type(e[0]) is str and type(e[1]) is str and KEPT_DIGEST.fullmatch(e[1])
        and 0 < len(e[0]) <= 4096 and "\0" not in e[0] and not any(p in ("", ".", "..") for p in e[0].split("/")) for e in value)),
        "invalid record of the files that were kept")
    return value


def shape(value, keys):
    need(type(value) is dict and set(value) == set(keys.split()), "invalid lifecycle fields")


def checkout_names(value):
    """The skill names a checkout commits under .agents/skills (member_skills.checkout_skills): a sorted list of unique one-line names, bounded."""
    need(type(value) is list and 1 <= len(value) <= 4096
         and all(isinstance(n, str) and 0 < len(n.encode("utf-8", "replace")) <= 255 and not re.search(r"[\x00-\x1f\x7f,]", n) for n in value)
         and value == sorted(set(value)), "invalid checkout skill names")


# ---- attempt facts: what the in-process runner of qargi local run records of an attempt's launch (begin) and of its member's end (end) ----
# Optional keys of a dispatch, all written only by Store.begin and Store.end in the runner itself, never through the CLI:
#   launched  {runtime, model, effort, usage_rule, usage_model, client} (begin): the plan's runtime; the model and the qargi effort level
#             when the definition's argv template for the class passes them ({model}, {effort_native} with a native value), else null; whether
#             the runtime has a usage rule (dispatch.output.usage); usage_model, with a usage rule, whether the rule names a model pointer
#             (null without a usage rule), so that a usage model null tells a rule that reads none from a line that named none or one out of
#             its form; client {version, pin} when the runner asks the client its version
#             (dispatch.version_argv), else null: pin is dispatch.qualify.client_version or null, version the line the client printed,
#             filled by end (null until then, and when it was not read)
#   seconds   (end, with a recorded member) the runner's own whole seconds, lock waits left out, 0..MAX_SECONDS
#   usage     (end, with a recorded member and usage_rule true, only when the runner read the transcript) {unknown:
#             unreadable|changed|out-of-range}, or {events, tokens, model, cut}: the sums of the runtime's usage lines as usage_fact bounds them
# Absent means not recorded. Text that comes from a member's stream passes stream_text. The functions that make these facts are total, so
# nothing a member prints can make end refuse or the record fail validation; the validator admits exactly what they produce.
MAX_SECONDS = 10_000_000
MAX_EVENTS = 10 ** 9
MAX_TOKENS = 2 ** 53 - 1
MAX_TOKEN_FIELDS = 8
STREAM_TEXT = re.compile(r"[\x20-\x7e]{1,80}")
FACT_RUNTIME = re.compile(r"[a-z][a-z0-9-]{0,40}")
FACT_EFFORT = re.compile(r"[a-z]{1,16}")
FACT_FIELD = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,39}")   # a token field name of a usage rule (the definition's, which the schema leaves free): ASCII, bounded
FACT_PIN = re.compile(r"[0-9][0-9A-Za-z.+-]{0,63}")      # the form of dispatch.qualify.client_version (lib/provider.py QUALIFIED_VERSION)
USAGE_UNKNOWN = ("unreadable", "changed", "out-of-range")


def stream_text(value):
    """Text that comes from a member's stream (the model its usage lines name, the version line its client prints), as qargi keeps it: the
    value when it is printable ASCII of 1 to 80 characters, else None. Total: it never raises."""
    return value if type(value) is str and STREAM_TEXT.fullmatch(value) else None


def _form(value, pattern):
    return value if type(value) is str and pattern.fullmatch(value) else None


def launched_fact(runtime, model, effort, usage_rule, asks_version=False, pin=None, usage_model=False):
    """The launch fact begin records, made from the runner's plan: a value out of its form is None, so begin never refuses the runner's own.
    usage_model (whether the usage rule names a model pointer) is kept only beside a usage rule, else None."""
    return {"runtime": _form(runtime, FACT_RUNTIME), "model": stream_text(model), "effort": _form(effort, FACT_EFFORT),
            "usage_rule": usage_rule is True, "usage_model": (usage_model is True) if usage_rule is True else None,
            "client": {"version": None, "pin": _form(pin, FACT_PIN)} if asks_version is True else None}


def check_launched(value):
    """Refuse a launch fact that is not of the form launched_fact gives (the client's version is checked by stream_text)."""
    shape(value, "runtime model effort usage_rule usage_model client")
    need(value["runtime"] is None or _form(value["runtime"], FACT_RUNTIME) is not None, "invalid launched runtime")
    need(value["model"] is None or stream_text(value["model"]) is not None, "invalid launched model")
    need(value["effort"] is None or _form(value["effort"], FACT_EFFORT) is not None, "invalid launched effort")
    need(type(value["usage_rule"]) is bool, "invalid launched usage rule")
    need(type(value["usage_model"]) is bool if value["usage_rule"] else value["usage_model"] is None, "invalid launched usage model")
    client = value["client"]
    if client is not None:
        shape(client, "version pin")
        need(client["version"] is None or stream_text(client["version"]) is not None, "invalid launched client version")
        need(client["pin"] is None or _form(client["pin"], FACT_PIN) is not None, "invalid launched client pin")


def seconds_fact(value):
    """Whole seconds of a number of seconds, clamped to 0..MAX_SECONDS; None for anything that is not a finite number. Total."""
    if type(value) is int:
        return min(max(value, 0), MAX_SECONDS)
    if type(value) is float and math.isfinite(value):
        return int(min(max(value, 0.0), float(MAX_SECONDS)))
    return None


def usage_fact(u, forged):
    """The usage fact of an attempt, from what lib/local_run.py read_usage returned (or anything else). Total: it never raises, and its result
    always passes check_usage. A transcript the runner's copy no longer matches (forged true) gives {unknown: changed}; a result that is not
    read_usage's form (None: the transcript could not be read) {unknown: unreadable}; an event count or a sum out of range {unknown:
    out-of-range}. Otherwise {events, tokens, model, cut}: the first MAX_TOKEN_FIELDS whole-number fields whose names have the form, the model
    only when stream_text keeps it, and cut true when a field was dropped or the read stopped at its byte limit (note)."""
    try:
        if forged is True:
            return {"unknown": "changed"}
        if type(u) is not dict or type(u.get("tokens")) is not dict or type(u.get("events")) is not int:
            return {"unknown": "unreadable"}
        if not 0 <= u["events"] <= MAX_EVENTS:
            return {"unknown": "out-of-range"}
        tokens, cut = {}, u.get("note") is not None
        for name, n in u["tokens"].items():
            if type(name) is not str or not FACT_FIELD.fullmatch(name) or type(n) is not int:
                cut = True
                continue
            if not 0 <= n <= MAX_TOKENS:
                return {"unknown": "out-of-range"}
            if len(tokens) == MAX_TOKEN_FIELDS:
                cut = True
                continue
            tokens[name] = n
        return {"events": u["events"], "tokens": tokens, "model": stream_text(u.get("model")), "cut": cut}
    except Exception:  # noqa: BLE001  (a member's output never makes the fact fail: what cannot be read is unreadable)
        return {"unknown": "unreadable"}


def check_usage(value):
    """Refuse a usage fact that usage_fact cannot give."""
    need(type(value) is dict, "invalid attempt usage")
    if set(value) == {"unknown"}:
        need(type(value["unknown"]) is str and value["unknown"] in USAGE_UNKNOWN, "invalid attempt usage")
        return
    shape(value, "events tokens model cut")
    tokens = value["tokens"]
    need(integer(value["events"], 0, MAX_EVENTS) and type(tokens) is dict and len(tokens) <= MAX_TOKEN_FIELDS
         and all(_form(k, FACT_FIELD) is not None and integer(n, 0, MAX_TOKENS) for k, n in tokens.items())
         and (value["model"] is None or stream_text(value["model"]) is not None) and type(value["cut"]) is bool, "invalid attempt usage")


def stamp(value):
    need(isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", value, flags=re.ASCII), "invalid timestamp")
    # strptime accepts some non-calendar values (leap seconds); schema uses UTC seconds.
    import datetime
    try:
        datetime.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as e:
        raise Refuse("invalid timestamp") from e


def canonical(path, *, follow=True):
    need(isinstance(path, str) and len(os.fsencode(path)) <= 4096 and "\0" not in path
         and path.startswith("/") and not path.startswith("//")
         and os.path.normpath(path) == path and (not follow or os.path.realpath(path) == path),
         "expected a canonical absolute path without symlinks")
    return path


PRESERVE = "preserve RUN and TMP and inspect the registry"


def path_spellings(path, links):
    """Reserve the registered spelling and its target, even below missing parents.

    Python 3.11 lacks realpath(ALLOW_MISSING). Follow links component by
    component so only ENOENT is tolerated, including in a link's target.
    Keep intermediate link names too: removing one breaks the registration.
    """
    if not isinstance(path, str) or not path.startswith("/") or re.search(r"[\x00-\x1f\x7f]", path):
        raise ValueError("invalid registered path")
    names = {os.path.normpath("/" + path.lstrip("/"))}
    parts = path.split("/")[::-1]
    resolved = "/"
    hops = 0
    while parts:
        part = parts.pop()
        if part in ("", "."):
            continue
        if part == "..":
            resolved = os.path.dirname(resolved)
            continue
        entry = os.path.join(resolved, part)
        try:
            link = stat.S_ISLNK(os.lstat(entry).st_mode)
        except FileNotFoundError:
            link = False
        if not link:
            resolved = entry
            continue
        hops += 1
        if hops > 40:
            raise ValueError("too many symbolic links")
        links.add(entry)
        target = os.readlink(entry)
        if target.startswith("/"):
            resolved = "/"
        parts.extend(reversed(target.split("/")))
    names.add(resolved)
    return names


def registered_paths(row):
    """Possible removal roots, and every name another cleanup must preserve."""
    links = set()
    paths = path_spellings(row["run"], links)
    if "tmpdir" in row:
        paths.update(path_spellings(row["tmpdir"], links))
    return paths, paths | links


def ancestors(path):
    while True:
        yield path
        parent = os.path.dirname(path)
        if parent == path:
            return
        path = parent


def removal_roots(paths):
    """Shell cleanup may name a relative path. Resolve only its parent."""
    roots = set()
    for path in paths:
        if not os.path.isabs(path):
            path = os.path.join(os.getcwd(), path)
        parent, leaf = os.path.split(path.rstrip("/"))
        need(leaf not in ("", ".", ".."), "invalid removal root")
        for name in path_spellings(parent or "/", set()):
            roots.add(os.path.join(name, leaf))
    return roots


def check_removal(fd, roots, owner=None, *, publication=False):
    """Under the registry lock. Never collapse duplicate rows or filter by project."""
    try:
        try:
            data = read_at(fd, "local-runs.jsonl", MAX_REGISTRY)
        except FileNotFoundError:
            if owner is None:
                return
            raise
        need(len(data) == os.stat("local-runs.jsonl", dir_fd=fd).st_size, "short registry read")
        found = False
        held = False
        owner_held = False
        for line in data.splitlines():
            need(len(line) <= MAX_RECORD, "oversized registry line")
            row = decode(line.decode("utf-8"))
            need(type(row) is dict and isinstance(row.get("run"), str), "missing registered run")
            own = owner is not None and os.path.basename(row["run"]) == os.path.basename(owner)
            if own:
                need(row["run"] == owner and not found, "ambiguous cleanup owner")
                found = True
                # Only cleanup can remove its own work. Publication must
                # still prove ownership and protect both registered paths.
                if not publication:
                    continue
            cleaned = row.get("cleaned")
            need(cleaned is None or (type(cleaned) is str and not re.search(r"[\x00-\x1f\x7f]", cleaned)),
                 "invalid cleaned marker")
            if cleaned and not own:
                continue
            _, paths = registered_paths(row)
            for path in paths:
                if any(parent in roots for parent in ancestors(path)):
                    if own:
                        owner_held = True
                    else:
                        held = True
        need(owner is None or found, "missing cleanup owner")
    except (Refuse, OSError, ValueError, RecursionError):
        raise Refuse("cannot inspect registered RUN and TMP paths; " + PRESERVE) from None
    need(not owner_held, "legacy save overlaps its own RUN or TMP; " + PRESERVE)
    need(not held, "nested run hold; " + PRESERVE)


def private(st, mode):
    need(st.st_uid == os.geteuid() and stat.S_IMODE(st.st_mode) == mode,
         "lifecycle state must be lead-owned with private permissions")


def subvolume(fd):
    """(uuid, creation time in ns) of the btrfs subvolume the open directory fd is in, or None: another file system, or a kernel that does not say.
    BTRFS_IOC_GET_SUBVOL_INFO needs no privilege. A snapshot is another subvolume, with a uuid and a creation time of its own."""
    try:
        info = fcntl.ioctl(fd, 0x81F8943C, bytes(504))
    except OSError:
        return None
    seconds, ns = struct.unpack_from("=QI", info, 392)
    return info[296:312].hex(), seconds * 10**9 + ns


def fs_identity(fd):
    """[file system, subvolume, birth] of the open directory fd: what a record holds beside device and inode, since btrfs gives a new device number at
    each mount. File system: f_fsid of statvfs in hex, None for 0 (the file system has none). Subvolume: the uuid of the btrfs subvolume, None elsewhere;
    only with one is the identity stable across mounts AND apart from every snapshot (ext4 repeats f_fsid in a volume snapshot, xfs derives it from
    the device number, tmpfs makes a new one at each mount, overlay may pass on that of a layer), so only with one can a changed device number be
    accepted. Birth: the creation time of the directory in ns, which no call sets, None when the file system does not say; it tells a directory from a
    later one that was given its inode number."""
    fsid, sub, born = os.statvfs(fd).f_fsid, subvolume(fd), None
    with contextlib.suppress(AttributeError):            # statx: a C library without it says nothing
        buf = ctypes.create_string_buffer(256)
        if ctypes.CDLL(None).statx(fd, b"", 0x1000, 0x800, buf) == 0 and struct.unpack_from("=I", buf)[0] & 0x800:   # AT_EMPTY_PATH, STATX_BTIME
            seconds, ns = struct.unpack_from("=qI", buf, 80)
            born = seconds * 10**9 + ns
    return ["%016x" % fsid if fsid else None, sub and sub[0], born]


def fs_record(value):
    """Refuse a recorded fs_identity that is malformed; None (a record from before it, or nothing that could be read) is allowed."""
    need(value is None or (type(value) is list and len(value) == 3
         and all(v is None or (type(v) is str and re.fullmatch(p, v)) for v, p in zip(value, (r"[0-9a-f]{16}", r"[0-9a-f]{32}")))
         and (value[2] is None or type(value[2]) is int)), "invalid file system identity")
    return value


def boot_time():
    """When this host started, in seconds; 0 when it cannot be read, so that no record counts as older than the boot."""
    try:
        with open("/proc/stat", "rb") as stream:
            return next((int(line.split()[1]) for line in stream if line.startswith(b"btime ")), 0)
    except (OSError, ValueError, IndexError):
        return 0


def sync_dir(fd, effect):
    try:
        os.fsync(fd)
    except OSError as e:
        try:
            print("qargi: lifecycle: warning: %s committed; directory fsync failed: %s" % (effect, e), file=sys.stderr)
        except OSError:
            pass  # The filesystem effect already committed, even if stderr is broken.


def directory(path, create=False, tighten=False, private_leaf=True):
    """Anchor every component with O_NOFOLLOW; never mkdir through a symlink."""
    path = canonical(path)
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW)
    try:
        for part in path.strip("/").split("/"):
            if not part:
                continue
            if create:
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        if tighten:
            need(os.fstat(fd).st_uid == os.geteuid(), "directory is not lead-owned")
            os.fchmod(fd, 0o700)
        if private_leaf:
            private(os.fstat(fd), 0o700)
        return fd
    except BaseException:
        os.close(fd)
        raise


def read_at(fd, name, limit, mode=None):
    f = os.open(name, os.O_RDONLY | os.O_NONBLOCK | NOFOLLOW, dir_fd=fd)
    try:
        st = os.fstat(f)
        need(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_size <= limit,
             "not a bounded plain lifecycle file: " + name)
        if mode is not None:
            private(st, mode)
        data = os.read(f, limit + 1)
        need(len(data) <= limit, "oversized lifecycle file: " + name)
        return data
    finally:
        os.close(f)


def atomic(fd, name, data, tmp=None):
    """Replace name whole. tmp names the temporary file when its owner can
    recognise and remove what a dead writer left under that name."""
    tmp = tmp or ".write." + uuid.uuid4().hex
    f = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW, 0o600, dir_fd=fd)
    try:
        with os.fdopen(f, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, name, src_dir_fd=fd, dst_dir_fd=fd)
        sync_dir(fd, "replacement")
    finally:
        try:
            os.unlink(tmp, dir_fd=fd)
        except FileNotFoundError:
            pass


def process(pid, _again=True):
    """Linux stat identity, ppid and pgid, or None for a proven absent pid. A stat that does not parse (a process that exits while it is read gives a short or empty
    read) is read once more: the second read proves the pid absent, or is the answer; a second bad read is a refusal."""
    need(integer(pid, 1, 2**31 - 1) and sys.platform.startswith("linux"), "unknown process liveness")
    try:
        with open("/proc/%d/stat" % pid, "rb") as stream:
            data = stream.read(8193)
    except (FileNotFoundError, ProcessLookupError):
        need(os.path.isfile("/proc/self/stat"), "unknown process liveness: /proc unavailable")
        return None
    except OSError as e:
        raise Refuse("unknown process liveness") from e
    try:
        need(len(data) <= 8192, "invalid process stat")
        fields = data[data.rindex(b")") + 2:].split()
        need(len(fields) >= 20 and fields[19].isdigit() and len(fields[19]) <= 24
             and fields[1].isdigit() and fields[2].isdigit()
             and 0 <= int(fields[1]) < 2**31 and 0 <= int(fields[2]) < 2**31,
             "unknown process liveness: invalid stat")
        return {"token": str(int(fields[19])), "ppid": int(fields[1]), "pgid": int(fields[2]),
                "state": fields[0].decode("ascii")}
    except (ValueError, IndexError, Refuse) as e:
        if _again:
            return process(pid, False)
        if isinstance(e, Refuse):
            raise
        raise Refuse("unknown process liveness: invalid stat") from e


def group_alive(pgid):
    need(integer(pgid, 1, 2**31 - 1) and sys.platform.startswith("linux")
         and os.path.isfile("/proc/self/stat"), "unknown process group liveness")
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except OSError as e:
        raise Refuse("unknown process group liveness") from e
    try:
        for name in os.listdir("/proc"):
            if name.isdigit():
                p = process(int(name))
                if p is not None and p["pgid"] == pgid and p["state"] not in ("Z", "X"):
                    return True
    except OSError as e:
        raise Refuse("unknown process group liveness") from e
    # A listed member may fork, then exit before its stat is read. Even a
    # zombie-only sample cannot establish that this addressable group is empty.
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except OSError as e:
        raise Refuse("unknown process group liveness") from e
    raise Refuse("process group remains addressable; quiescence unknown")


def owner(pid=None):
    pid = os.getpid() if pid is None else pid
    need(integer(pid, 1, 2**31 - 1), "invalid pending owner")
    ancestor = os.getpid()
    for _ in range(8):
        if ancestor == pid:
            break
        p = process(ancestor)
        need(p is not None, "unknown pending owner ancestry")
        ancestor = p["ppid"]
    need(ancestor == pid, "pending owner must be this process or a nearby ancestor")
    p = process(pid)
    need(p is not None, "cannot identify dispatch owner")
    return {"pid": pid, "token": p["token"]}


def identity(value):
    shape(value, "pid token")
    need(integer(value["pid"], 1, 2**31 - 1) and isinstance(value["token"], str)
         and re.fullmatch(r"[0-9]{1,24}", value["token"]), "invalid process identity")


def check_allocation(scratch, parent):
    """New allocations only. Recovery and cleanup use the recorded evidence."""
    import member_sandbox as sandbox
    canonical(scratch)
    if parent is not None:
        canonical(parent)
    try:
        return sandbox.allocation_exclusions(scratch, parent)
    except sandbox.Refused as e:
        raise Refuse(str(e)) from e


def registry_row(data, run_id, run):
    """The line of the lifecycle run RUN (whose id, its last name, is RUN_ID) in DATA, the bytes of the lead's registry of local runs, or None when no line
    names the id. Pure: Store.registry reads DATA under the shared registry lock and asks this, and a reader of one snapshot of the registry
    (lib/run_state.py, for display) asks it of the bytes it read once. It refuses an oversized line anywhere, a line that does not parse (or is not
    an object with a run) and holds the id, and a second line with the id or a line with the id under another path."""
    found = None
    for line in data.splitlines():
        need(len(line) <= MAX_RECORD, "oversized registry line")
        try:
            row = decode(line)
        except Refuse:
            need(run_id.encode() not in line, "ambiguous malformed registry line")
            continue
        if type(row) is not dict or not isinstance(row.get("run"), str):
            need(run_id.encode() not in line, "ambiguous malformed registry line")
            continue
        if os.path.basename(row["run"]) == run_id:
            need(row["run"] == run and found is None, "ambiguous lifecycle run id in registry")
            found = row
    return found


class Store:
    def __init__(self, run, *, cleanup=False):
        # Recovery selects private authority by the recorded name, even if that
        # name now holds a replacement symlink. Filesystem effects still require
        # anchored parent and object identities; normal callers reject aliases.
        self.run = canonical(os.fspath(run), follow=not cleanup)
        self.id = os.path.basename(self.run)
        need(re.fullmatch(r"qargi\.[A-Za-z0-9]{6}", self.id), "invalid lifecycle run id")
        self.root = canonical(os.path.abspath(paths.state()))
        self.area = self.root + "/attempts"
        self.path = self.area + "/" + self.id
        self.lock_path = self.area + "/.locks/" + self.id + ".lock"
        self.clean_name = self.id + ".clean.json"
        self.receipts = self.area + "/.receipts"
        self._unfound = []   # RUN and TMP that this cleanup counts as removed only because a reboot later they are not found (_clean_commit says so)

    def open_lock(self):
        """Create only private directories and a permanent, nontruncated lock."""
        root = directory(self.root, True)
        os.close(root)
        area = directory(self.area, True)
        os.close(area)
        locks = directory(self.area + "/.locks", True)
        try:
            f = os.open(self.id + ".lock", os.O_RDWR | os.O_CREAT | NOFOLLOW, 0o600, dir_fd=locks)
            try:
                st = os.fstat(f)
                need(stat.S_ISREG(st.st_mode) and st.st_nlink == 1, "not a plain lifecycle lock")
                private(st, 0o600)
                return f
            except BaseException:
                os.close(f)
                raise
        finally:
            os.close(locks)

    def lock_match(self):
        f = self.open_lock()
        try:
            try:
                held = os.fstat(7)
            except OSError as e:
                raise Refuse("lifecycle lock requires fd 7") from e
            st = os.fstat(f)
            need((held.st_dev, held.st_ino) == (st.st_dev, st.st_ino), "fd 7 is for the wrong lifecycle run")
        finally:
            os.close(f)

    def require_lock(self):
        self.lock_match()
        probe = self.open_lock()
        try:
            # A different open description must NOT acquire even a shared lock.
            # Then our own fd must accept EX|NB: another holder cannot pass this.
            try:
                fcntl.flock(probe, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                pass
            else:
                raise Refuse("fd 7 does not hold the exclusive lifecycle lock")
            try:
                fcntl.flock(7, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as e:
                raise Refuse("lifecycle lock busy or unsupported") from e
        finally:
            os.close(probe)

    @contextlib.contextmanager
    def _registry_lock(self, mode):
        fd = directory(self.root)
        try:
            lock = os.open("local-runs.jsonl.lock", os.O_RDWR | os.O_CREAT | NOFOLLOW, 0o600, dir_fd=fd)
            try:
                st = os.fstat(lock)
                need(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_uid == os.geteuid(),
                     "not an owner-owned plain registry lock")
                if stat.S_IMODE(st.st_mode) != 0o600:
                    os.fchmod(lock, 0o600)
                fcntl.flock(lock, mode)
                yield fd, lock
            finally:
                os.close(lock)
        finally:
            os.close(fd)

    def registry(self, require_file=False):
        with self._registry_lock(fcntl.LOCK_SH) as (fd, _):
            try:
                data = read_at(fd, "local-runs.jsonl", MAX_REGISTRY, 0o600)
            except FileNotFoundError:
                need(not require_file, "registry file is missing")
                return None
        return registry_row(data, self.id, self.run)

    def authority(self, active=False, *, cleanup=False):
        try:
            row = self.registry()
            need(row is not None, "run is absent from the lead registry")
        except (Refuse, OSError) as e:
            if not cleanup:
                raise
            raise Refuse(f"{e}; {PRESERVE}") from e
        if "lifecycle" not in row:
            raise Legacy("legacy run: re-prepare, or clean --discard; no lifecycle adoption")
        need(type(row["lifecycle"]) is int and row["lifecycle"] == 1, "unsupported registry lifecycle marker")
        if active:
            need("closed" not in row and "cleaned" not in row, "lifecycle run is closed or cleaned")
        return row

    def _validate(self, record, fd):
        shape(record, "schema run prepared current attempts")
        need(type(record["schema"]) is int and record["schema"] == 1 and record["run"] == self.run,
             "unsupported or mismatched lifecycle record")
        p = record["prepared"]
        shape(p, "epoch at base base_sha refs refs_sha256 identity" + (" request" if type(p) is dict and "request" in p else "")
              + (" skills" if type(p) is dict and "skills" in p else "")
              + (" checkout_skills" if type(p) is dict and "checkout_skills" in p else ""))
        if "checkout_skills" in p:
            checkout_names(p["checkout_skills"])
        if 'skills' in p:
            import member_skills as MS
            need('request' in p, 'member skills require prepared.request')
            try:
                MS.manifest(self, p['skills'])
            except MS.Invalid as e:
                raise Refuse(str(e)) from e
        if "request" in p:
            import prepared_request
            try:
                prepared_request.validate(p["request"])
            except prepared_request.Invalid as e:
                raise Refuse(str(e)) from e
        need(isinstance(p["identity"], str) and re.fullmatch(r"[0-9a-f]{32}", p["identity"]), "invalid prepared identity")
        need(integer(p["epoch"], 0, MAX_EPOCH), "invalid prepared epoch")
        stamp(p["at"])
        try:
            base_bytes = p["base"].encode("utf-8") if isinstance(p["base"], str) else b""
        except UnicodeError as e:
            raise Refuse("invalid prepared base") from e
        need(1 <= len(base_bytes) <= 1024
             and all(ord(c) >= 32 and ord(c) != 127 for c in p["base"]), "invalid prepared base")
        need(isinstance(p["base_sha"], str) and re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", p["base_sha"]), "invalid base SHA")
        self._snapshot(fd, p["refs"], p["refs_sha256"], "prepared.refs")
        attempts = record["attempts"]
        need(type(attempts) is list and 1 <= len(attempts) <= MAX_ATTEMPTS
             and integer(record["current"]) and record["current"] == len(attempts), "invalid current attempt")
        previous_epoch = p["epoch"]
        for n, a in enumerate(attempts, 1):
            shape(a, "n epoch baseline baseline_sha256 gate dispatch verified history saved superseded_at save_nonce")
            need(a["save_nonce"] is None or (isinstance(a["save_nonce"], str) and re.fullmatch(r"[0-9a-f]{32}", a["save_nonce"])), "invalid save nonce")
            need(type(a["n"]) is int and a["n"] == n and integer(a["epoch"], previous_epoch, MAX_EPOCH), "invalid attempt epoch/number")
            previous_epoch = a["epoch"]
            expected = "prepared.refs" if n == 1 else "a%d.base.%s.refs" % (n, a["baseline_sha256"])
            self._snapshot(fd, a["baseline"], a["baseline_sha256"], expected)
            if n == 1:
                need(a["epoch"] == p["epoch"] and a["baseline_sha256"] == p["refs_sha256"], "prepared baseline changed")
            need(a["gate"] == "strict", "invalid attempt phase")
            if a["superseded_at"] is not None:
                stamp(a["superseded_at"])
            need((a["superseded_at"] is None) == (n == len(attempts)), "invalid superseded state")
            need(type(a["saved"]) is list and len(a["saved"]) <= MAX_SAVED, "invalid saved-copy list")
            for k, name in enumerate(a["saved"], 1):
                need(name == "a%d.saved.%d" % (n, k), "invalid saved-copy path")
                saved = directory(self.path + "/" + name)
                try:
                    self._parse_marker(read_at(saved, "attempt", 96, 0o600), record, n)
                finally:
                    os.close(saved)
            d = a["dispatch"]
            if d is not None:
                optional = ("report_scan", "report_scan_required", "launched", "seconds", "usage")
                shape(d, "started runner member ended outcome" + "".join(
                    " " + k for k in optional if type(d) is dict and k in d))
                if "report_scan_required" in d:
                    need(type(d["report_scan_required"]) is bool and
                         (d["report_scan_required"] or "report_scan" not in d), "invalid report scan requirement")
                if "report_scan" in d:
                    import report_scan
                    scan = d["report_scan"]
                    shape(scan, "secret_scan report_sha256 manifest_sha256")
                    need(d["outcome"] == "ok" and isinstance(scan["secret_scan"], str)
                         and report_scan.PASS.fullmatch(scan["secret_scan"]) and len(scan["secret_scan"]) <= 128
                         and all(isinstance(scan[k], str) and re.fullmatch(r"[0-9a-f]{64}", scan[k])
                                 for k in ("report_sha256", "manifest_sha256")), "invalid report scan")
                stamp(d["started"])
                identity(d["runner"])
                if d["member"] is not None:
                    identity(d["member"])
                if d["ended"] is not None:
                    stamp(d["ended"])
                    need(d["outcome"] in ("ok", "failed", "cancelled", "lost", "not-started"), "invalid dispatch outcome")
                    need((d["member"] is None) == (d["outcome"] == "not-started"),
                         "ended dispatch has no member evidence")
                else:
                    need(d["outcome"] is None, "unfinished dispatch has outcome")
                # the attempt facts (check_launched, seconds_fact, usage_fact): seconds, usage and the client's version only from end, with a member
                ended = d["ended"] is not None and d["member"] is not None and d["outcome"] in ("ok", "failed", "cancelled")
                launched = d.get("launched")
                if launched is not None or "launched" in d:
                    check_launched(launched)
                    need(launched["client"] is None or launched["client"]["version"] is None or ended, "launched client version before end")
                if "seconds" in d:
                    need(ended and integer(d["seconds"], 0, MAX_SECONDS), "invalid attempt seconds")
                if "usage" in d:
                    need(ended and launched is not None and launched["usage_rule"], "attempt usage without a usage rule or an ended member")
                    check_usage(d["usage"])
            need(type(a["history"]) is list and len(a["history"]) <= MAX_VERIFICATIONS, "invalid verification history")
            for v in a["history"] + ([a["verified"]] if a["verified"] is not None else []):
                shape(v, "at snapshot sha256 nonce")
                need(isinstance(v["nonce"], str) and re.fullmatch(r"[0-9a-f]{32}", v["nonce"]), "invalid verification nonce")
                stamp(v["at"])
                need(d is None or d["ended"] is not None, "unfinished dispatch is verified")
                self._snapshot(fd, v["snapshot"], v["sha256"], "a%d.verified.%s.refs" % (n, v["sha256"]))
            if n < len(attempts):
                need((d is None or d["ended"] is not None) and (d is not None or a["verified"] is not None or a["history"]),
                     "invalid superseded attempt")

    def _snapshot(self, fd, name, sha, expected):
        need(isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{64}", sha)
             and name == expected and "/" not in name, "invalid snapshot binding")
        need(digest(read_at(fd, name, MAX_REFS, 0o600)) == sha, "lifecycle snapshot hash mismatch")

    def show(self):
        return self.show_registered(self.authority())

    def show_registered(self, row):
        """Read-only observation from an already loaded registry snapshot."""
        need(row.get("run") == self.run and type(row.get("lifecycle")) is int and row["lifecycle"] == 1,
             "unsupported registry lifecycle marker")
        need(not os.path.lexists(self.area + "/" + self.clean_name), "cleanup in progress; rerun local clean")
        fd = directory(self.path)
        try:
            record = decode(read_at(fd, "state.json", MAX_RECORD, 0o600))
            self._validate(record, fd)
            if "command_request" in row:
                need(type(row["command_request"]) is int and row["command_request"] == 1
                     and "request" in record["prepared"], "prepared command request is missing or unsupported; re-prepare")
            if "request" in record["prepared"]:
                request = record["prepared"]["request"]
                # the registry line names the run's runtime, which the request binds; a line without the key (none was recorded) is not compared. model and model_confirmed are display fields, not inputs to request validation.
                need(all(row.get(k) == request[v] for k, v in (
                    ("project", "project"), ("ability", "role"), ("class", "class"), ("profile", "profile")) + ((("runtime", "runtime"),) if "runtime" in row else ())),
                     "prepared command request disagrees with lead registry; re-prepare")
            return record
        finally:
            os.close(fd)

    def _commit(self, record):
        fd = directory(self.path)
        try:
            self._validate(record, fd)
            data = encode(record)
            need(len(data) <= MAX_RECORD, "lifecycle record limit reached")
            atomic(fd, "state.json", data)
        finally:
            os.close(fd)

    def _refs(self, name, refs):
        need(type(refs) is bytes and len(refs) <= MAX_REFS, "expected bounded snapshot bytes")
        fd = directory(self.path)
        try:
            try:
                existing = read_at(fd, name, MAX_REFS, 0o600)
            except FileNotFoundError:
                atomic(fd, name, refs)
            else:
                need(existing == refs, "immutable lifecycle snapshot already exists")
        finally:
            os.close(fd)
        return digest(refs)

    @staticmethod
    def _attempt(n, epoch, baseline, sha):
        return dict(n=n, epoch=epoch, baseline=baseline, baseline_sha256=sha,
                    gate="strict", dispatch=None, verified=None, history=[], saved=[], superseded_at=None, save_nonce=None)

    def _tmp_place(self, tmpdir, follow=True):
        """Refuse a TMP path that is not one prepare makes: RUN/tmp, or a qargi-run.XXXXXX directory under /dev/shm or QARGI_RUN_TMP
        (follow false: what is at the path now is not resolved, so a link there is left to the identity check to name)."""
        canonical(tmpdir, follow=follow)
        parent, name = os.path.split(tmpdir)
        allowed = [os.path.realpath(p) for p in ('/dev/shm', os.environ.get('QARGI_RUN_TMP')) if p]
        need(tmpdir == self.run + '/tmp' or
             (re.fullmatch(r'qargi-run\.[A-Za-z0-9]{6}', name) and parent in allowed),
             'TMP is outside prepare locations')

    def make_tmp(self, parent=None):
        """Make the run's TMP and return its evidence {path, inode, parent, generation}, read in the one step that makes it: a new
        qargi-run.XXXXXX directory in parent (/dev/shm or QARGI_RUN_TMP, resolved), or RUN/tmp when parent is None; mode 700, made
        and opened through the descriptor of its parent without following a link, its identity read from those two descriptors, and
        the generation token written into the directory just opened. init compares the directory it finds with this evidence, so a
        directory put in TMP's place between the two is refused rather than adopted. On a failure nothing made here is left.
        prepare hands the evidence on through jq, which may hold a number as a double (jq before 1.7, or built without decNumber) and then
        rounds an integer above 2^53: a creation time in ns does not survive that, so fs is not in the evidence and init reads it itself."""
        excluded, historical = check_allocation(os.path.dirname(self.run), parent)
        need(not any(paths_doc.below(p, self.run) for p in historical),
             "new RUN contains a historical scratch parent")
        need(not any(paths_doc.below(self.run, p) or paths_doc.below(p, self.run) for p in excluded),
             "new RUN overlaps a member RUN, TMP or tool bind")
        if parent is None:
            parent, names = self.run, iter(('tmp',))
        else:
            need(not paths_doc.below(parent, self.run), "QARGI_RUN_TMP inside the new RUN")
            alphabet = string.ascii_letters + string.digits
            names = ('qargi-run.' + ''.join(secrets.choice(alphabet) for _ in range(6)) for _ in range(100))
        reserved = excluded | historical
        pfd = directory(parent, private_leaf=False)
        try:
            pst = os.fstat(pfd)
            for name in names:
                candidate = parent + '/' + name
                self._tmp_place(candidate)
                if name != 'tmp' and any(paths_doc.below(p, candidate) for p in reserved):
                    continue  # even an absent registered path is reserved until cleanup
                try:
                    os.mkdir(name, 0o700, dir_fd=pfd)
                    break
                except FileExistsError:
                    if name == 'tmp':
                        raise
            else:
                raise Refuse('no free qargi-run.XXXXXX name in %s' % parent)
            fd = None
            try:
                fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW, dir_fd=pfd)
                st = os.fstat(fd)
                need(stat.S_ISDIR(st.st_mode) and st.st_uid == os.geteuid(), 'TMP is not lead-owned')
                os.fchmod(fd, 0o700)                     # what mktemp -d and mkdir -m 700 made, whatever the umask
                need(not os.listdir(fd), 'TMP was not empty when it was made')
                token = self._stamp_generation(fd)
                return dict(path=parent + '/' + name, inode=[st.st_dev, st.st_ino], parent=[pst.st_dev, pst.st_ino], generation=token)
            except BaseException:
                if fd is not None:
                    with contextlib.suppress(OSError):
                        os.unlink(TMP_TOKEN, dir_fd=fd)
                with contextlib.suppress(OSError):
                    os.rmdir(name, dir_fd=pfd)       # only an empty directory: never what another hand put there
                raise
            finally:
                if fd is not None:
                    os.close(fd)
        finally:
            os.close(pfd)

    def _tmp_evidence(self, tmp):
        """Refuse evidence of make_tmp that is malformed or names a path prepare does not make."""
        shape(tmp, 'path inode parent generation')
        self._tmp_place(tmp['path'], follow=False)
        canonical(os.path.dirname(tmp['path']))
        for field in ('inode', 'parent'):
            need(type(tmp[field]) is list and len(tmp[field]) == 2 and all(type(n) is int and n >= 0 for n in tmp[field]),
                 'invalid TMP evidence')
        need(type(tmp['generation']) is str and re.fullmatch(r'[0-9a-f]{32}', tmp['generation']), 'invalid TMP generation')

    def _tmp_unchanged(self, tmp):
        """Refuse (TmpReplaced) when the directory at TMP's path is not the one make_tmp made: the same device and inode in the same
        parent, lead-owned with mode 700, holding the token it wrote. Returns the fs_identity of that directory, read from the descriptor
        these checks were made on."""
        path = tmp['path']
        try:
            fd, now_ = self.open_work(path)
        except FileNotFoundError as e:
            raise TmpReplaced('TMP %s is gone since prepare made it' % path) from e
        except (Refuse, OSError) as e:
            raise TmpReplaced('TMP %s is not the directory prepare made (%s)' % (path, str(e)[:200])) from e
        try:
            if now_ != {k: tmp[k] for k in ('path', 'inode', 'parent')}:
                raise TmpReplaced('TMP %s was replaced by another directory since prepare made it (device and inode or parent differ)' % path)
            try:
                got = self.tmp_generation(fd)
            except (Refuse, OSError) as e:
                raise TmpReplaced('TMP %s holds no usable generation token of prepare (%s)' % (
                    path, 'missing' if isinstance(e, FileNotFoundError) else str(e)[:120])) from e
            if not secrets.compare_digest(got.encode(), tmp['generation'].encode()):
                raise TmpReplaced('TMP %s holds another generation token than the one prepare wrote' % path)
            return fs_identity(fd)
        finally:
            os.close(fd)

    def drop_tmp(self, tmp):
        """Remove the TMP make_tmp made when prepare cannot record the run, only while it is still that directory: its token, then the
        directory itself, which rmdir removes only when empty. True when it is gone, False when it is left (it is another directory, a
        link, or holds more than the token)."""
        self._tmp_evidence(tmp)
        try:
            self._tmp_unchanged(tmp)
        except TmpReplaced:
            return False
        parent, name = os.path.split(tmp['path'])
        pfd = directory(parent, private_leaf=False)
        try:
            pst = os.fstat(pfd)
            if [pst.st_dev, pst.st_ino] != tmp['parent']:
                return False
            fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW, dir_fd=pfd)
            try:
                st = os.fstat(fd)
                if [st.st_dev, st.st_ino] != tmp['inode']:
                    return False
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(TMP_TOKEN, dir_fd=fd)
            finally:
                os.close(fd)
            try:
                os.rmdir(name, dir_fd=pfd)
            except OSError:
                return False
            return True
        finally:
            os.close(pfd)

    def init(self, refs, *, epoch, base, base_sha, tmp=None, request=None, skills_digest=None, checkout_skills=None):
        """SKILLS_DIGEST is the digest of the managed-skill selection prepare wrote the task block from (member_skills.prepared), None when it
        selected none: the freeze refuses another. CHECKOUT_SKILLS are the skill names the clone commits under .agents/skills at the base,
        recorded when there are any (dispatch.json repeats them)."""
        self.require_lock()
        need(skills_digest is None or (request is not None and isinstance(skills_digest, str) and re.fullmatch(r"[0-9a-f]{64}", skills_digest)),
             "invalid member skill selection digest")
        if checkout_skills:
            checkout_names(checkout_skills)
        need(self.registry() is None, "run already registered; refusing lifecycle adoption")
        need(not os.path.lexists(self.root + "/runs/" + self.id), "leftover saved copy exists")
        need(not os.path.lexists(self.area + "/" + self.clean_name)
             and not os.path.lexists(self.path + ".clean"), "leftover cleanup ownership exists")
        area = directory(self.area)
        try:
            os.mkdir(self.id, 0o700, dir_fd=area)  # exclusive; never take over an orphan
            try:
                sha = self._refs("prepared.refs", refs)
                record = dict(schema=1, run=self.run, prepared=dict(epoch=epoch, at=now(), base=base,
                              base_sha=base_sha, refs="prepared.refs", refs_sha256=sha, identity=uuid.uuid4().hex), current=1,
                              attempts=[self._attempt(1, epoch, "prepared.refs", sha)])
                if request is not None:
                    import prepared_request
                    prepared_request.validate(request)
                    record["prepared"]["request"] = request
                    import member_skills as MS
                    skills = MS.freeze(self, request, skills_digest)
                    if skills is not None:
                        record['prepared']['skills'] = skills
                if checkout_skills:
                    record['prepared']['checkout_skills'] = list(checkout_skills)
                self._commit(record)
                work = dict(run=self._work_identity(self.run), tmp=None)
                work['run']['fs'] = self._dir_fs(self.run)
                if tmp is not None:
                    # the evidence make_tmp read when it made TMP: the directory there now must be that one, never adopted as found
                    self._tmp_evidence(tmp)
                    fs = self._tmp_unchanged(tmp)
                    work['tmp'] = dict({k: tmp[k] for k in ('path', 'inode', 'parent', 'generation')}, fs=fs)
                fd = directory(self.path)
                try:
                    atomic(fd, 'work.json', encode(work))
                finally:
                    os.close(fd)
                sync_dir(area, "initialization")
                return record
            except BaseException:
                shutil.rmtree(self.id, dir_fd=area)
                raise
        finally:
            os.close(area)

    def gate_pending(self, refs, *, epoch, owner_pid=None):
        """Read-only plan; caller must first accept refs using its git gate."""
        self.require_lock()
        self.authority(True)
        record = self.show()
        need(type(refs) is bytes and len(refs) <= MAX_REFS and integer(epoch, record["attempts"][-1]["epoch"], MAX_EPOCH), "invalid gate input")
        a = record["attempts"][-1]
        self._quiescent(a)
        return dict(state_sha256=digest(encode(record)), owner=owner(owner_pid), epoch=epoch,
                    refs_sha256=digest(refs), current=record["current"])

    def gate(self, *, closed=False):
        """Use only under lock; read named bytes from this lead-owned store.

        Integration must use the verified snapshot for after-verify comparisons,
        and the original attempt baseline for strict comparisons. New attempts
        always return to strict. This method performs no git operation.
        """
        self.require_lock()
        self.authority(not closed)
        record = self.show()
        a = record["attempts"][-1]
        self._quiescent(a)
        v = a["verified"]
        return dict(baseline=v["snapshot"] if v else a["baseline"],
                    sha256=v["sha256"] if v else a["baseline_sha256"], epoch=a["epoch"],
                    phase="after-verify" if v else "strict",
                    member_ended=a["dispatch"] is not None and a["dispatch"]["ended"] is not None,   # False too when no dispatch was recorded
                    opens_new=v is not None or a["dispatch"] is not None)

    def begin(self, pending, refs, *, report_scan_required=None, launched=None):
        """Commit before any accepted output mutation, including report rotation. launched: the attempt's launch fact (launched_fact), from the
        in-process runner only; one of another form is refused before anything is written."""
        self.require_lock()
        self.authority(True)
        record = self.show()
        shape(pending, "state_sha256 owner epoch refs_sha256 current")
        identity(pending["owner"])
        need(integer(pending["current"]), "invalid pending attempt")
        need(type(refs) is bytes and len(refs) <= MAX_REFS, "invalid begin snapshot")
        if launched is not None:
            check_launched(launched)
            need(launched["client"] is None or launched["client"]["version"] is None, "launched client version before end")
            launched = json.loads(json.dumps(launched))
        need(pending == self.gate_pending(refs, epoch=pending["epoch"]), "stale or wrong-owner lifecycle pending plan")
        self._recover_retained(record)
        self._retain(record, force=True)
        a = record["attempts"][-1]
        if a["verified"] is not None or a["dispatch"] is not None:
            n = record["current"] + 1
            need(n <= MAX_ATTEMPTS, "attempt limit reached; re-prepare")
            sha = digest(refs)
            name = "a%d.base.%s.refs" % (n, sha)
            self._refs(name, refs)
            a["superseded_at"] = now()
            a = self._attempt(n, pending["epoch"], name, sha)
            record["attempts"].append(a)
            record["current"] = n
        a["dispatch"] = dict(started=now(), runner=owner(), member=None, ended=None, outcome=None)
        if report_scan_required is not None:
            a["dispatch"]["report_scan_required"] = report_scan_required
        if launched is not None:
            a["dispatch"]["launched"] = launched
        a["save_nonce"] = None
        need(len(encode(record)) + DISPATCH_HEADROOM <= MAX_RECORD, "lifecycle record has insufficient dispatch headroom")
        self._commit(record)
        return record

    def _owned_dispatch(self, record):
        d = record["attempts"][-1]["dispatch"]
        need(d is not None and d["ended"] is None and d["runner"] == owner(), "dispatch is not owned by this process")
        return d

    def member(self, pid):
        self.require_lock()
        self.authority(True)
        record = self.show()
        d = self._owned_dispatch(record)
        need(d["member"] is None, "member already recorded")
        p = process(pid)
        need(p is not None and p["ppid"] == os.getpid() and p["pgid"] == pid, "member must be this runner's child and process-group leader")
        d["member"] = dict(pid=pid, token=p["token"])
        self._commit(record)
        return record

    def end(self, outcome, scan=None, facts=None):
        """facts (from the in-process runner only): {seconds, usage, forged, client_version}, each optional, taken only when a member was
        recorded. They pass seconds_fact, usage_fact and stream_text, and never make end refuse: should the record with them fail its
        check, end commits it without them, so its refusals are those it has without facts."""
        self.require_lock()
        self.authority(True)
        record = self.show()
        d = self._owned_dispatch(record)
        need(outcome in ("ok", "failed", "cancelled", "not-started"), "invalid end outcome")
        if d["member"] is None:
            need(outcome == "not-started", "member liveness unknown; only not-started can end without a member")
        else:
            need(outcome != "not-started" and not group_alive(d["member"]["pid"]), "member process group is busy")
        if scan is not None:
            d["report_scan"] = scan
        d.update(ended=now(), outcome=outcome)
        added = d["member"] is not None and self._add_facts(d, facts)
        try:
            self._commit(record)
        except Refuse:
            if not added:
                raise
            self._drop_facts(d)
            self._commit(record)
        return record

    @staticmethod
    def _add_facts(d, facts):
        """Put the runner's end facts into the dispatch d, bounded; True when anything was added. Total."""
        if type(facts) is not dict:
            return False
        try:
            launched, added = d.get("launched"), False
            seconds = seconds_fact(facts.get("seconds"))
            if seconds is not None:
                d["seconds"], added = seconds, True
            if launched is not None and launched["usage_rule"] and "usage" in facts:
                d["usage"], added = usage_fact(facts["usage"], facts.get("forged")), True
            if launched is not None and launched["client"] is not None:
                launched["client"]["version"] = stream_text(facts.get("client_version"))
                added = added or launched["client"]["version"] is not None
            return added
        except Exception:  # noqa: BLE001  (a fact never makes end refuse: what cannot be added is not recorded)
            Store._drop_facts(d)
            return False

    @staticmethod
    def _drop_facts(d):
        d.pop("seconds", None)
        d.pop("usage", None)
        if d.get("launched") is not None and d["launched"]["client"] is not None:
            d["launched"]["client"]["version"] = None

    @staticmethod
    def _quiescent(attempt):
        d = attempt["dispatch"]
        need(d is None or d["ended"] is not None, "unfinished dispatch; reconcile before continuing")

    @staticmethod
    def _marker(record, n, nonce):
        return (record["prepared"]["identity"] + " " + str(n) + " " + nonce + "\n").encode()

    @staticmethod
    def _parse_marker(raw, record, expected=None):
        match = re.fullmatch(rb"([0-9a-f]{32}) ([1-9][0-9]{0,2}) ([0-9a-f]{32})\n", raw)
        need(match is not None and match[1].decode() == record["prepared"]["identity"], "invalid saved attempt marker")
        n = int(match[2])
        need(integer(n) and (expected is None or n == expected), "invalid saved attempt marker")
        return n, match[3].decode()

    def _saved_marker(self, record):
        fd = directory(self.root + "/runs/" + self.id)
        try:
            return self._parse_marker(read_at(fd, "attempt", 96, 0o600), record)
        finally:
            os.close(fd)

    def _recover_retained(self, record):
        for a in record["attempts"]:
            k = len(a["saved"]) + 1
            target = "a%d.saved.%d" % (a["n"], k)
            if os.path.lexists(self.path + "/" + target):
                need(k <= MAX_SAVED, "saved-copy limit reached")
                fd = directory(self.path + "/" + target)
                try:
                    self._parse_marker(read_at(fd, "attempt", 96, 0o600), record, a["n"])
                finally:
                    os.close(fd)
                a["saved"].append(target)
                self._commit(record)

    def _retain(self, record, force=False):
        try:
            marker = self._saved_marker(record)
        except FileNotFoundError:
            need(not os.path.lexists(self.root + "/runs/" + self.id), "saved copy lacks an attempt marker")
            return
        current = record["attempts"][-1]
        if not force and current["verified"] is not None and marker == (current["n"], current["verified"]["nonce"]):
            return
        n, _ = marker
        need(n <= current["n"], "saved marker is ahead of lifecycle state")
        a = record["attempts"][n - 1]
        k = len(a["saved"]) + 1
        need(k <= MAX_SAVED, "saved-copy limit reached; clean or re-prepare")
        target = "a%d.saved.%d" % (n, k)
        a["saved"].append(target)
        try:
            need(len(encode(record)) <= MAX_RECORD, "lifecycle record limit reached")
        finally:
            a["saved"].pop()
        fd = directory(self.path)
        try:
            need(not os.path.lexists(self.path + "/" + target), "retained saved copy already exists")
            runs = directory(self.root + "/runs")
            try:
                os.rename(self.id, target, src_dir_fd=runs, dst_dir_fd=fd)
                sync_dir(runs, "retention rename")
                sync_dir(fd, "retention rename")
            finally:
                os.close(runs)
        finally:
            os.close(fd)
        a["saved"].append(target)
        self._commit(record)

    def reconcile(self, stage=True):
        """stage=False leaves an interrupted save's staging (save.stage) where it is: clean inventories what it holds first, and clean_begin
        recovers it."""
        self.require_lock()
        self.authority(True)
        record = self.show()
        d = record["attempts"][-1]["dispatch"]
        if d is not None and d["ended"] is None:
            runner = process(d["runner"]["pid"])
            need(runner is None or runner["token"] != d["runner"]["token"], "dispatch runner is busy")
            need(d["member"] is not None, "member group was never recorded; liveness unknown")
            need(not group_alive(d["member"]["pid"]), "member process group is busy")
            d.update(ended=now(), outcome="lost")
            self._commit(record)
        if stage:
            self.recover_stage()
        self._recover_retained(record)
        self._retain(record)
        return record

    def recover_stage(self, *, cleanup=None):
        """Only the locked Python owner writes staging; it has no copy child."""
        self.require_lock()
        record = self.show()
        with self._removal_guard(*cleanup) if cleanup else contextlib.nullcontext():
            self._recover_stage(record)

    def _recover_stage(self, record):
        fd = directory(self.path)
        try:
            try:
                stage = decode(read_at(fd, "save-stage.json", 4096, 0o600))
            except FileNotFoundError:
                need(not os.path.lexists(self.path + "/save.stage"),
                     "unowned save staging; preserve it for investigation")
                return
            shape(stage, "identity device inode" + (" fs" if type(stage) is dict and "fs" in stage else ""))
            need(stage["identity"] == record["prepared"]["identity"]
                 and type(stage["device"]) is int and type(stage["inode"]) is int,
                 "invalid save staging ownership")
            self._stage_remounted(fd, stage)
            try:
                child = directory(self.path + "/save.stage")
            except FileNotFoundError:
                child = None  # Already published, or a completed interrupted deletion.
            if child is not None:
                try:
                    st = os.fstat(child)
                    need((st.st_dev, st.st_ino) == (stage["device"], stage["inode"]),
                         "save staging ownership mismatch; preserve it")
                finally:
                    os.close(child)
                need(shutil.rmtree.avoids_symlink_attacks, "safe cleanup unavailable")
                shutil.rmtree("save.stage", dir_fd=fd)
                sync_dir(fd, "save staging cleanup")
            os.unlink("save-stage.json", dir_fd=fd)
            sync_dir(fd, "save staging record removal")
        finally:
            os.close(fd)

    def stage_product(self):
        self.recover_stage()
        record = self.show()
        fd = directory(self.path)
        try:
            os.mkdir("save.stage", 0o700, dir_fd=fd)
            st = os.stat("save.stage", dir_fd=fd, follow_symlinks=False)
            atomic(fd, "save-stage.json", encode(dict(identity=record["prepared"]["identity"],
                                                      device=st.st_dev, inode=st.st_ino,
                                                      fs=self._dir_fs(self.path + "/save.stage"))))
        finally:
            os.close(fd)
        return self.path + "/save.stage"

    def prepare_save(self):
        """Retain any installed copy and issue a fresh, lead-owned marker.

        Call under fd 7 after reconcile and before creating the replacement.
        The returned ASCII string is the complete marker file content. A failed
        save or verification cannot make the previous verification authorize it.
        """
        self.require_lock()
        self.authority(True)
        record = self.show()
        a = record["attempts"][-1]
        self._quiescent(a)
        self._recover_retained(record)
        self._retain(record, force=True)
        a["save_nonce"] = uuid.uuid4().hex
        self._commit(record)
        return self._marker(record, a["n"], a["save_nonce"]).decode("ascii")

    def verified(self, refs):
        self.require_lock()
        self.authority(True)
        record = self.show()
        a = record["attempts"][-1]
        self._quiescent(a)
        need(a["save_nonce"] is not None and self._saved_marker(record) == (a["n"], a["save_nonce"]), "saved copy does not match prepared save")
        need(type(refs) is bytes and len(refs) <= MAX_REFS, "invalid verification snapshot")
        sha = digest(refs)
        if a["verified"] is not None and a["verified"]["sha256"] == sha and a["verified"]["nonce"] == a["save_nonce"]:
            return record
        if a["verified"] is not None:
            need(len(a["history"]) < MAX_VERIFICATIONS, "verification history limit reached")
        name = "a%d.verified.%s.refs" % (a["n"], sha)
        self._refs(name, refs)
        if a["verified"] is not None and (a["verified"]["sha256"] != sha or a["verified"]["nonce"] != a["save_nonce"]):
            a["history"].append(a["verified"])
        a["verified"] = dict(at=now(), snapshot=name, sha256=sha, nonce=a["save_nonce"])
        self._commit(record)
        return record

    def saved_copy(self):
        self.require_lock()
        row = self.authority(True)
        record = self.show()
        v = record["attempts"][-1]["verified"]
        need(v is not None and self._saved_marker(record) == (record["current"], v["nonce"]), "no current verified saved copy")
        if review_attempt(record, row):
            import report_scan
            report_scan.lifecycle(record, self.root + "/runs/" + self.id)
        if 'skills' in record['prepared']:
            import member_skills as MS
            MS.manifest(self, record['prepared']['skills'], full=True)
            saved = Store(self.run)
            saved.path = self.root + '/runs/' + self.id
            MS.manifest(saved, record['prepared']['skills'], full=True)
        return self.root + "/runs/" + self.id

    @staticmethod
    def _dir_identity(path):
        fd = directory(path)
        try:
            st = os.fstat(fd)
            return [st.st_dev, st.st_ino]
        finally:
            os.close(fd)

    @staticmethod
    def _dir_fs(path):
        fd = directory(path)
        try:
            return fs_identity(fd)
        finally:
            os.close(fd)

    def _remounted(self, item, tomb, recorded, born_by, devices, proof, lost=None):
        """Bring the identity ITEM (path, inode, perhaps parent, fs, phase) to the device numbers of this mount, in memory, when the directory at its
        path (or at TOMB, where cleanup put it) is shown to be the recorded one though its file system was mounted again. Without a remount nothing
        changes and the strict comparisons that follow decide as ever; they decide after a remount too, now with the numbers of this mount. Anything
        less than all of the evidence is a refusal that says what differs. RECORDED (seconds) is when the record was made, BORN_BY (ns) the
        latest creation time it allows, DEVICES the old and new numbers of the record so far, PROOF(fd, in_place) says what in the
        directory disagrees with the lead's private state (only asked for a record without fs), LOST why that state proves nothing at all."""
        parent, name = os.path.split(item['path'])
        try:
            pfd = directory(parent, private_leaf=False)
        except (OSError, Refuse):
            return
        fd = None
        try:
            boot = boot_time()
            before = recorded < boot
            pst = os.fstat(pfd)
            staged = tomb is not None and self._work_entry(pfd, tomb) is not None
            if not staged and (item.get('phase', 'source') != 'source' or self._work_entry(pfd, name) is None):
                if before and 'phase' in item and pst.st_ino == item['parent'][1]:
                    item['phase'] = 'removed'            # a cleanup the reboot cut off, and neither name is there (TMP on a tmpfs): nothing is left to delete
                    self._unfound.append(item['path'])
                return
            with contextlib.suppress(OSError):           # a link or a file: never the recorded directory
                fd = os.open(tomb if staged else name, os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW, dir_fd=pfd)
            st = os.fstat(pfd if fd is None else fd)
            was, live, olds = item.get('fs'), fs_identity(pfd if fd is None else fd), [item[k] for k in ('inode', 'parent') if k in item]
            same = all(old[0] == now_.st_dev for old, now_ in zip(olds, (st, pst)))
            found = fd is not None and all(old[1] == now_.st_ino for old, now_ in zip(olds, (st, pst)))
            late = found and live[2] is not None and live[2] > born_by
            # with every number the same, a part of fs that one side has not (another kernel or C library, an ioctl a sandbox denies) is no difference;
            # with a changed device number every part must be there and equal
            differs = [w != v and None not in (w, v) for w, v in zip(was or (), live)]
            if same and (not found or (not any(differs) if was else not before or (live[1] is None and not late))):
                return
            if any(differs[:2]):
                why = 'it is on another file system, subvolume or snapshot than the recorded one'
            elif not found:
                why = 'what is there now is another directory or none (its inode number or that of its parent differs)'
            elif any(differs):
                why = 'it was created at another time than the recorded one, whose inode number it has'
            elif was and was != live:
                why = 'its device number changed, and a part of its identity is known only to the record or only to this host'
            elif not same and (live[1] is None or was and live[0] is None):
                why = 'its device number changed, and this file system has no identity that is stable across mounts'
            elif not was and not same and not before:
                why = 'its device number changed, and ' + ('by its time the record is not older than the start of this host' if boot
                                                           else 'the time this host started cannot be read')
            elif not was and lost:
                why = lost
            elif live[2] is None or (not was and late):
                why = 'it was not created before the record was made, or its creation time is not known'
            elif st.st_dev != pst.st_dev or any(devices.setdefault(old[0], st.st_dev) != st.st_dev for old in olds) \
                    or len(set(devices.values())) != len(devices):
                why = 'the device numbers of the recorded directories did not all change in the same way'
            elif not was and subvolume(fd)[1] >= live[2]:
                why = 'the subvolume mounted there is newer than the directory: a snapshot or a restored copy'
            else:
                why = None if was else proof(fd, not staged)
            need(why is None, 'work cleanup ownership mismatch: %s is not shown to be the recorded directory: %s. '
                 'It is left as it is: look at it, save what you need, and %s' % (parent + '/' + (tomb if staged else name), why,
                 'when it is yours to remove, move or remove it by hand and run the command again' if 'parent' in item
                 else 'preserve it and the lifecycle state for manual recovery'))
            for old in olds:
                old[0] = st.st_dev
            item['fs'] = live
        finally:
            if fd is not None:
                os.close(fd)
            os.close(pfd)

    @staticmethod
    def _prepared_at(prepared):
        return calendar.timegm(time.strptime(prepared['at'], '%Y-%m-%dT%H:%M:%SZ'))

    def work_remounted(self, work, prepared, recorded=None, devices=None):
        """_remounted for RUN and TMP of work.json or of a cleanup record (which passes when it was made). PREPARED is the prepared part of the
        run's private state, or what _row_remounted puts in its place when there is none: then lost says why."""
        made = self._prepared_at(prepared)
        recorded, devices = made if recorded is None else recorded, {} if devices is None else devices

        def run_proof(fd, in_place):
            """RUN holds what prepare wrote there, as the private state has it (a tombstone is named by the private identity). clone, out and tmp
            are a member's to write and are not asked."""
            if not in_place:
                return None
            applied = applied_record(self)
            own = b'local refs/heads/%s ' % ((applied or {}).get('branch') or ' ').encode()   # review apply adds its branch to refs.before

            def lines(data):
                return {line for line in data.splitlines() if not line.startswith(own)}
            state = directory(self.path if os.path.lexists(self.path) else self.path + '.clean')
            try:
                if lines(read_at(fd, 'refs.before', MAX_REFS)) == lines(read_at(state, prepared['refs'], MAX_REFS, 0o600)) \
                        and read_at(fd, 'started', 32) == b'%d\n' % prepared['epoch']:
                    return None
            except (OSError, Refuse):
                pass
            finally:
                os.close(state)
            return 'its refs.before or started is not what the private state holds'

        def tmp_proof(fd, in_place):
            try:
                if not in_place or 'generation' not in work['tmp'] or self.tmp_generation(fd) == work['tmp']['generation']:
                    return None
            except (OSError, Refuse):
                pass
            return 'its generation token is not the recorded one'

        for key, proof in (('run', run_proof), ('tmp', tmp_proof)):
            item = work[key]
            if item is not None and item.get('phase') != 'removed':
                self._remounted(item, os.path.basename(self._work_tomb(item, prepared['identity'])), recorded,
                                (made + 1) * 10**9, devices, proof, prepared.get('lost'))

    def _stage_remounted(self, fd, stage):
        """_remounted for the staging of a save, whose record is in the state directory fd and names the prepared identity."""
        fs_record(stage.get('fs'))
        made = os.stat('save-stage.json', dir_fd=fd, follow_symlinks=False).st_mtime
        item = dict(path=self.path + '/save.stage', inode=[stage['device'], stage['inode']], fs=stage.get('fs'))
        self._remounted(item, None, made, (int(made) + 1) * 10**9, {}, lambda *_: None)
        stage['device'] = item['inode'][0]

    def _row_remounted(self, row, recorded):
        """_remounted for every directory a cleanup record names: RUN and TMP, the lifecycle state and the saved copy."""
        devices = {}
        try:
            fd = directory(self.path if os.path.lexists(self.path) else self.path + '.clean')
            try:
                state = decode(read_at(fd, 'state.json', MAX_RECORD, 0o600))
                need(type(state) is dict and state.get('run') == self.run and type(state.get('prepared')) is dict
                     and state['prepared'].get('identity') == row['identity'], 'it is of another run')
                need('epoch' in state['prepared'], 'it does not say when the run was prepared')
                stamp(state['prepared'].get('at'))
                prepared = state['prepared']
            finally:
                os.close(fd)
        except (OSError, Refuse) as e:                   # without the state, no record from before fs passes after a reboot
            prepared = dict(identity=row['identity'], at='1970-01-01T00:00:00Z', lost="the state.json of the run's private state " + (
                'is missing' if isinstance(e, FileNotFoundError) else 'proves nothing: ' + str(e)[:200]))
        self.work_remounted(row['work'], prepared, recorded, devices)

        def saved_proof(fd, in_place):
            try:
                if not in_place or read_at(fd, 'attempt', 96, 0o600).startswith(row['identity'].encode() + b' '):
                    return None
            except (OSError, Refuse):
                pass
            return 'its attempt marker is not of this run'

        proofs = dict(saved=saved_proof, state=lambda *_: prepared.get('lost'))
        for (parent, src, dst, expected), key in zip(self._clean_paths(row), ('saved', 'state')):
            if expected is not None:
                item = dict(path=parent + '/' + src, inode=expected, fs=(row.get('fs') or {}).get(key))
                self._remounted(item, dst, recorded, (int(recorded) + 1) * 10**9, devices, proofs[key])
                if item['fs'] is not None:
                    row['fs'] = dict(row.get('fs') or dict(state=None, saved=None), **{key: item['fs']})

    def clean_pending(self):
        self.require_lock()
        self.authority(cleanup=True)
        self._unfound = []
        fd = directory(self.area)
        try:
            try:
                row = decode(read_at(fd, self.clean_name, MAX_REGISTRY, 0o600))
            except FileNotFoundError:
                return None
            shape(row, "run identity state saved phase work" + (" discard kept" if type(row) is dict and "discard" in row else "")
                  + (" kept_files" if type(row) is dict and "kept_files" in row else "") + (" fs" if type(row) is dict and "fs" in row else "")
                  + (" product" if type(row) is dict and "product" in row else ""))
            if "product" in row:
                need(row.get("discard") is not True, "discard intent with ordinary cleanup evidence")
                validate_clean_product(row["product"])
            if "discard" in row:
                need(row["discard"] is None or type(row["discard"]) is bool, "invalid cleanup discard decision")
                kept_map(row["kept"])
            if "kept_files" in row:
                kept_files(row["kept_files"])
            need(row["run"] == self.run and isinstance(row["identity"], str)
                 and re.fullmatch(r"[0-9a-f]{32}", row["identity"])
                 and row["phase"] in ("intent", "staged", "deleting"), "invalid cleanup record")
            for key in ("state", "saved"):
                value = row[key]
                need((key == "saved" and value is None) or
                     (type(value) is list and len(value) == 2 and all(type(n) is int and n >= 0 for n in value)),
                     "invalid cleanup ownership")
            self._validate_work(row['work'], cleaning=True)
            if "fs" in row:
                shape(row["fs"], "state saved")
                for value in row["fs"].values():
                    fs_record(value)
            self._row_remounted(row, os.stat(self.clean_name, dir_fd=fd, follow_symlinks=False).st_mtime)
            return row
        finally:
            os.close(fd)

    def _clean_commit(self, row):
        fd = directory(self.area)
        try:
            atomic(fd, self.clean_name, encode(row))
        finally:
            os.close(fd)
        unfound, self._unfound = self._unfound, []
        for path in unfound:
            with contextlib.suppress(OSError):           # the phase is committed, even if stderr is broken
                print('qargi: lifecycle: note: %s was not found after this host started again (a tmpfs is empty then): the cleanup counts it as '
                      'removed and deletes nothing for it; if it was moved or renamed, it is still there' % path, file=sys.stderr)

    def clean_check(self, discard=False, *, product=None):
        """Read-only authorization before shell inspection can write into RUN."""
        self.require_lock()
        need(self.clean_pending() is None, "cleanup already in progress")
        record = self.show()
        self._quiescent(record["attempts"][-1])
        applied = applied_record(self)
        need(applied is None or applied["status"] != "started",
             "unfinished apply: Git-child liveness is unknown; nothing was removed")
        need(discard or not applied or applied["status"] == "done",
             "unfinished apply; preserve the run and finish review apply")
        need(discard or self.authority().get("closed") or (applied and applied["status"] == "done")
             or not any(a["saved"] for a in record["attempts"]),
             "retained lifecycle evidence requires explicit discard")
        # Read prepare-time evidence before staging or deleting anything. A path
        # supplied by RUN/tmpdir, or a directory found during recovery, grants no
        # ownership. Missing evidence refuses rather than adopting it.
        fd = directory(self.path)
        try:
            try:
                work = decode(read_at(fd, 'work.json', 32768, 0o600))
            except FileNotFoundError as e:
                raise Refuse('prepared RUN/TMP ownership unavailable; preserve them for manual recovery') from e
        finally:
            os.close(fd)
        self._validate_work(work)
        registered = self.authority().get('tmpdir')
        need((work['tmp'] is None and not registered) or
             (work['tmp'] is not None and isinstance(registered, str) and registered.rstrip('/') == work['tmp']['path']),
             'TMP registry and prepared ownership disagree; nothing was removed')
        self.work_remounted(work, record['prepared'])
        for item in work.values():
            if item is not None:
                self._check_work(item)
                tomb = self._work_tomb(item, record['prepared']['identity'])
                need(not os.path.lexists(tomb), 'unowned work cleanup tombstone')
                item['phase'] = 'source' if os.path.lexists(item['path']) else 'removed'
                if item['phase'] == 'source' and not item.get('fs'):
                    item['fs'] = self._dir_fs(item['path'])
        if not discard:
            self.clean_product(None, product=product)
        # Refs-only verification may publish diagnostics in RUN. This
        # preflight expires immediately. Recheck under lock at every effect.
        with self._removal_guard(work, record["prepared"]["identity"]):
            pass
        # After clean_product, which reads clean_pending again and so empties the list.
        if self._prepared_at(record['prepared']) < boot_time():
            self._unfound.extend(item['path'] for item in work.values() if item is not None and item['phase'] == 'removed')
        return record, work

    def legacy_check(self):
        """Permit only unmarked recovery with no private lifecycle remnants.

        The stable lock exists for legacy inspections too; it grants no ownership.
        State, cleanup tombstones and saved lifecycle markers cannot be discarded
        through this weaker route even if the registry marker was stripped.
        """
        self.require_lock()
        try:
            self.authority(cleanup=True)
        except Legacy:
            pass
        else:
            raise Refuse('run is marked for lifecycle authority')
        return self.check_no_remnants()

    def check_no_remnants(self):
        why = ('cleanup ownership unavailable: private lifecycle evidence exists for an unmarked run; '
               'preserve RUN and TMP for manual recovery')
        for parent, names in ((self.area, (self.id, self.id + '.clean', self.clean_name)),
                              (self.root + '/runs', ('.clean.' + self.id,))):
            try:
                fd = directory(parent, private_leaf=False)
            except FileNotFoundError:
                continue
            try:
                for name in names:
                    try:
                        os.stat(name, dir_fd=fd, follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    raise Refuse(why)
            finally:
                os.close(fd)
        try:
            fd = directory(self.root + '/runs/' + self.id, private_leaf=False)
        except FileNotFoundError:
            return True
        try:
            need('attempt' not in os.listdir(fd), why)
            try:
                saved = decode(read_at(fd, 'record.json', MAX_RECORD))
            except FileNotFoundError:
                pass
            else:
                need(type(saved) is dict and 'lifecycle' not in saved, why)
        finally:
            os.close(fd)
        return True

    def _cleanup_run(self, row):
        """The original RUN still subject to deletion, even if it has no OUT."""
        if row is None:
            return self.run if os.path.lexists(self.run) and not os.path.islink(self.run) else None
        item = row["work"]["run"]
        if item["phase"] == "removed":
            return None
        # A crash may leave the tombstone before the phase change. Never
        # inspect a replacement at the old name or treat a read error as gone.
        paths = [self._work_tomb(item, row["identity"])]
        if item["phase"] == "source":
            paths.append(self.run)  # after staging even the same inode could be a replacement
        for path in paths:
            try:
                parent = os.lstat(os.path.dirname(path))
                st = os.lstat(path)
            except FileNotFoundError:
                continue
            if (stat.S_ISDIR(st.st_mode) and [st.st_dev, st.st_ino] == item["inode"]
                    and [parent.st_dev, parent.st_ino] == item["parent"]):
                return path
        return None

    def output_generations(self, row, live):
        """[(label, OUT directory)] of every generation of the run's output that cleanup deletes and that is still there.

        The live RUN/out (label live), the copy of a save of verify that was cut off while it copied (staged: the owned
        save.stage/out of the state, which clean_begin removes when it recovers the staging), the saved copy that verify
        made (saved) and the copies of earlier attempts that were retained (a<n>.saved.<k>), in that order, each where
        cleanup has put it. With a recorded intent there is no staging (clean_begin recovered it), the saved copy and the
        state may have moved to their tombstones, and RUN is the directory the intent owns, where cleanup has put it: RUN
        itself while it is the recorded directory, or its tombstone once clean_work has moved it there; a replacement at
        either name is no generation (clean_work never deletes it). Once the saved copy and the state are being deleted
        (phase deleting) they are listed from their tombstones while those are there and are the directories the intent
        owns: clean_finish removes them only after it committed that phase, so a clean stopped there leaves them. A path
        that is a link is no generation. What is not owned is not listed, and clean_begin, clean_work and clean_finish
        refuse or preserve it. A tombstone of phase deleting, or the staging, that is there but cannot be examined (its
        identity or its record cannot be read) is an error, as a state directory that cannot be listed is: clean stops
        before it deletes what it has not seen.
        """
        gens = []

        def add(label, path):
            try:
                st = os.lstat(path)
            except FileNotFoundError:
                return
            if stat.S_ISDIR(st.st_mode):
                gens.append((label, path))

        if live is not None:
            add("live", live + "/out")
        if row is None:
            self._staged_generation(add)
        if row is not None and row["phase"] == "deleting":
            # the tombstones that clean_finish has yet to remove, when they are still the directories the intent owns
            saved_tomb, state_tomb = self.root + "/runs/.clean." + self.id, self.path + ".clean"
            if row["saved"] is not None and os.path.lexists(saved_tomb) and not os.path.islink(saved_tomb) \
                    and self._dir_identity(saved_tomb) == row["saved"]:
                add("saved", saved_tomb + "/out")
            if os.path.lexists(state_tomb) and not os.path.islink(state_tomb) and self._dir_identity(state_tomb) == row["state"]:
                self._retained_generations(state_tomb, add)
            return gens
        for base in (self.root + "/runs/" + self.id, self.root + "/runs/.clean." + self.id):
            if os.path.lexists(base):
                if not os.path.islink(base):
                    add("saved", base + "/out")
                break
        for base in (self.path, self.path + ".clean"):
            if os.path.lexists(base):
                if not os.path.islink(base):
                    self._retained_generations(base, add)
                break
        return gens

    @staticmethod
    def _retained_generations(base, add):
        """add(label, out) for each retained copy a<n>.saved.<k> in the state directory base, in the order of their attempts and copies."""
        found = [(int(m[1]), int(m[2]), name) for name in os.listdir(base)
                 if (m := re.fullmatch(r"a([0-9]{1,3})\.saved\.([0-9]{1,3})", name))]
        for _, _, name in sorted(found):
            add(name, base + "/" + name + "/out")

    def _staged_generation(self, add):
        """add("staged", save.stage/out) when the state holds the staging of a save that was cut off and save-stage.json shows it is this
        run's own (the prepared identity, the device and inode of the directory): what recover_stage would remove. Staging that is not
        owned is not listed: recover_stage refuses it, with nothing removed."""
        try:
            fd = directory(self.path)
        except FileNotFoundError:
            return
        try:
            try:
                stage = decode(read_at(fd, "save-stage.json", 4096, 0o600))
                st = os.stat("save.stage", dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                return
            if type(stage) is not dict or set(stage) - {"fs"} != {"identity", "device", "inode"}:
                return
            try:
                self._stage_remounted(fd, stage)
            except Refuse:
                return
            if (stage["identity"] == self.show()["prepared"]["identity"]
                    and stat.S_ISDIR(st.st_mode) and (st.st_dev, st.st_ino) == (stage["device"], stage["inode"])):
                add("staged", self.path + "/save.stage/out")
        finally:
            os.close(fd)

    def legacy_snapshot(self, row):
        """Read-only identity check shared by advice and locked cleanup."""
        need(row.get("run") == self.run and "lifecycle" not in row, "not the registered legacy run")
        saved = self.root + "/runs/" + self.id
        fd = directory(saved)
        try:
            original = decode(read_at(fd, "record.json", MAX_RECORD))
            need(type(original) is dict and original.get("run") == self.run and "lifecycle" not in original, "legacy save belongs to another run")
            need(all(original.get(key) == row.get(key) for key in ("base", "class", "repo", "url"))
                 and not original.get("closed"), "conflicting or post-close legacy save")
            refs = read_at(fd, "verified", MAX_REFS)
        finally:
            os.close(fd)
        return refs

    def clean_history(self, *, product=False):
        """Private roots and accepted generation for the clone still owned by clean.

        On resume either rename may have committed without its phase change.
        Resolve the recorded directories only, never a new RUN or a new save.
        """
        self.require_lock()
        row = self.registry()
        need(row is not None, "missing cleanup registry row")
        saved = self.root + "/runs/" + self.id
        if "lifecycle" not in row:
            self.legacy_check()
            refs = self.legacy_snapshot(row)
            return row, refs, None, saved

        pending = self.clean_pending()
        state = self.path
        if pending:
            def owned(parent, src, dst, expected):
                if expected is None:
                    return None
                tomb = parent + "/" + dst
                path = tomb if os.path.lexists(tomb) else parent + "/" + src
                need(self._dir_identity(path) == expected, "cleanup history ownership mismatch")
                return path
            saved, state = (owned(*item) for item in self._clean_paths(pending))
        fd = directory(state)
        try:
            if pending:
                record = decode(read_at(fd, "state.json", MAX_RECORD, 0o600))
                # Validation of the private skills manifest also uses path.
                owner = Store(self.run, cleanup=True)
                owner.path = state
                owner._validate(record, fd)
                need(record["prepared"]["identity"] == pending["identity"], "cleanup history identity mismatch")
            else:
                record = self.show()
            refs = read_at(fd, "prepared.refs", MAX_REFS, 0o600)
        finally:
            os.close(fd)
        attempt = record["attempts"][-1]
        verified = attempt["verified"]
        if saved and verified:
            fd = directory(saved)
            try:
                need(read_at(fd, "attempt", 96, 0o600) == self._marker(record, attempt["n"], verified["nonce"]),
                     "cleanup requires the verified generation")
            finally:
                os.close(fd)
        else:
            saved = None
        # Discard can bypass the merge check. Its plain resume has no
        # authority over positive history, even with a verified generation.
        if pending and pending.get("discard") is not False and not product:
            saved = None
        return row, refs, record["prepared"]["base_sha"], saved

    def clean_product(self, pending, *, product=None):
        """Check the registered product before and during ordinary removal."""
        cls = self.authority().get("class")
        if cls == "write" or (pending and "product" in pending):
            from local_run import lifecycle_product
            return lifecycle_product(self, self._cleanup_run(pending), product=product)
        if cls == "read-only":
            self.check_report_mail(pending)

    def check_report_mail(self, pending):
        """Inspect every surviving OUT, including copies without a surviving report."""
        from local_run import out_has_patches, patch_series
        for label, out in self.output_generations(pending, self._cleanup_run(pending)):
            try:
                os.close(directory(out, private_leaf=False))
                unexpected = out_has_patches(out, strict=True)
                if not unexpected:
                    series = patch_series(os.path.dirname(out), strict=True)
                    unexpected = bool(series and series[0])
            except (Refuse, OSError, ValueError) as e:
                raise Refuse("cannot inspect read-only patches in " + label + "; preserve the run") from e
            if unexpected:
                raise ReadOnlyPatches("unexpected read-only patches in " + label + "; preserve the run")

    def clean_outputs(self):
        """Read-only: what local clean needs to keep the side files of what cleanup deletes and is still to delete.

        The generations of the run's output that are still there, whether an intent is recorded (pending), the decision it
        was recorded with (discard: true, false, or null for an intent that predates it) and what it records as kept (a
        {label: digest}, or null).
        """
        self.require_lock()
        row = self.clean_pending()
        live = self._cleanup_run(row)
        # Only a committed RUN staging phase permits partial recursive deletion.
        # Even with clone gone, live/out can still hold files we must keep.
        inspect = live
        # A replacement at RUN must never supply the class or the report.
        # Once recursive removal began, OUT itself may already be gone.
        report = live + "/out" if live and row and self.authority().get("class") == "read-only" else None
        if live is not None and row is not None and row["work"]["run"]["phase"] == "staged":
            try:
                os.lstat(live + "/clone")
            except FileNotFoundError:
                inspect = None
            if report:
                try:
                    os.lstat(report)
                except FileNotFoundError:
                    report = None
        return dict(live=live, inspect=inspect, report=report, pending=row is not None, discard=row.get("discard") if row is not None else None,
                    kept=row.get("kept") if row is not None else None,
                    kept_files=row.get("kept_files") if row is not None else None,
                    generations=[dict(label=label, out=out) for label, out in self.output_generations(row, live)])

    def clean_begin(self, discard=False, kept=None, files=None):
        """Record the intent to clean, with the decision to discard or not, what local clean kept of each generation (kept_map) and the names
        below runs-kept that hold it (kept_files)."""
        kept = kept_map(kept)
        files = kept_files(files)
        product = {}
        record, work = self.clean_check(discard, product=product)
        self.recover_stage(cleanup=(work, record["prepared"]["identity"]))
        saved = self.root + "/runs/" + self.id
        marker = None
        if os.path.lexists(saved):
            marker = digest(self._marker(record, *self._saved_marker(record)))
            saved_id = self._dir_identity(saved)
        else:
            saved_id = None
        need(not os.path.lexists(self.path + ".clean")
             and not os.path.lexists(self.root + "/runs/.clean." + self.id),
             "unowned cleanup tombstone; preserve it for investigation")
        row = dict(run=self.run, identity=record["prepared"]["identity"],
                   state=self._dir_identity(self.path), saved=saved_id, phase="intent", work=work,
                   discard=bool(discard), kept=kept, kept_files=files,
                   fs=dict(state=self._dir_fs(self.path), saved=self._dir_fs(saved) if saved_id else None))
        if len(encode(row)) > 24576:
            row["kept_files"] = None   # too long to be read back: a resumed clean keeps again, which is safe
        if len(encode(row)) > 24576:
            row["kept"] = None
        if product:
            product["marker"] = marker
            validate_clean_product(product)
            row["product"] = product
            need(len(encode(row)) + 1024 <= MAX_REGISTRY, "cleanup patch evidence too large; preserve the run")
        # Last step before the intent: a refusal here leaves the run untouched,
        # and a resumed clean starts after the intent, so it never comes back.
        self._receipt(record, discard)
        self._clean_commit(row)
        return row

    def _claims(self, record):
        """Member claims in the current verified saved generation, else unknown.

        Only the lead's saved copy is read, never RUN. The manifest is the
        member's: these are counts and enumerated values, never its text.
        """
        claims = dict(status=None, exit_code=None, skips=None, deviations=None)
        a = record["attempts"][-1]
        v = a["verified"]
        try:
            if v is None or self._saved_marker(record) != (a["n"], v["nonce"]):
                return claims
            fd = directory(self.root + "/runs/" + self.id + "/out", private_leaf=False)
            try:
                doc = decode(read_at(fd, "manifest.json", MAX_MANIFEST))
            finally:
                os.close(fd)
        except (OSError, Refuse):
            return claims
        if type(doc) is not dict:
            return claims
        if doc.get("status") in ("DONE", "BLOCKED"):
            claims["status"] = doc["status"]
        done = doc.get("done")
        if type(done) is dict and type(done.get("exit_code")) is int and 0 <= done["exit_code"] <= 255:
            claims["exit_code"] = done["exit_code"]
        if type(doc.get("gates")) is list:
            claims["skips"] = sum(1 for g in doc["gates"] if type(g) is dict and g.get("result") == "not run")
        if type(doc.get("deviations")) is list:
            claims["deviations"] = len(doc["deviations"])
        return claims

    def receipt_name(self, record):
        """ID.PREPARED.json: a run id used again has another prepared identity."""
        return "%s.%s.json" % (self.id, record["prepared"]["identity"])

    def _receipt_put(self, name, data):
        """Whole, before the intent. True when written, False when equal bytes exist.

        Only clean_begin calls this: the run lock is held and clean_check found
        no pending intent, so a receipt under this name is provisional.
        """
        need(len(data) <= MAX_RECEIPT, "it exceeds the limit of %d bytes" % MAX_RECEIPT)
        made = not os.path.lexists(self.receipts)
        fd = directory(self.receipts, True)
        try:
            if made:
                area = directory(self.area)
                try:
                    sync_dir(area, "outcome receipt directory")
                finally:
                    os.close(area)
            # This run's lock is held, so a leftover temporary name belongs to
            # a dead writer; removing it also returns a published receipt to
            # one link after a crash between link and unlink.
            tmp = "." + name + ".new"
            with contextlib.suppress(FileNotFoundError):
                os.unlink(tmp, dir_fd=fd)
            try:
                # Anything but a bounded plain private file refuses here.
                existing = read_at(fd, name, MAX_RECEIPT, 0o600)
            except FileNotFoundError:
                existing = None
            if existing == data:
                return False
            if existing is not None:
                # No intent was committed for this prepared identity: the
                # facts moved on since an interrupted clean wrote this.
                atomic(fd, name, data, tmp)
                return True
            f = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW, 0o600, dir_fd=fd)
            try:
                with os.fdopen(f, "wb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                # link(2) fails when the name exists: a rename that cannot replace.
                os.link(tmp, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
            finally:
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(tmp, dir_fd=fd)
            sync_dir(fd, "outcome receipt")
            return True
        finally:
            os.close(fd)

    def _receipt(self, record, discard):
        """Write the outcome receipt, or refuse; explicit discard goes on."""
        name = self.receipt_name(record)
        where = self.receipts + "/" + name
        failures = (Refuse, OSError, ValueError, TypeError, LookupError, RecursionError)
        try:
            self._receipt_put(name, encode(outcome(self.id, record, self.authority(), applied_record(self),
                                                   self._claims(record), "discarded" if discard else "cleaned")))
            return
        except failures as e:
            if not discard:
                raise Refuse("outcome receipt %s cannot be written (%s); nothing was removed: correct the cause "
                             "and rerun local clean, or --discard drops the run without a receipt" % (where, e)) from e
            cause = str(e)
        try:
            self._receipt_put(name, encode(dict(version=RECEIPT_VERSION, run=self.id, disposition=NO_RECEIPT)))
            noted = 'disposition "%s" is recorded there' % NO_RECEIPT
        except failures as e:
            noted = 'disposition "%s" could not be recorded (%s)' % (NO_RECEIPT, e)
        try:
            print("qargi: lifecycle: warning: outcome receipt %s was not written (%s); discard goes on: %s"
                  % (where, cause, noted), file=sys.stderr)
        except OSError:
            pass  # The discard was asked for explicitly, even if stderr is broken.

    def _clean_paths(self, row):
        return [(self.root + "/runs", self.id, ".clean." + self.id, row["saved"]),
                (self.area, self.id, self.id + ".clean", row["state"])]

    @contextlib.contextmanager
    def _removal_guard(self, work, identity):
        # All roots are canonical, anchored names. Do not follow a replacement
        # at the original RUN on retry. A pre-rename registration can still
        # name the source even when its files now live under the tombstone.
        roots = {self.path, self.path + ".clean", self.root + "/runs/" + self.id,
                 self.root + "/runs/.clean." + self.id}
        for item in work.values():
            if item and item["phase"] != "removed":
                roots.update((item["path"], self._work_tomb(item, identity)))
        # The caller already holds the run lock. No authority queries or
        # product verification inside this leaf lock (registration takes EX).
        with self._registry_lock(fcntl.LOCK_EX) as (fd, lock):
            check_removal(fd, roots, self.run)
            yield lock

    def clean_stage(self):
        row = self.clean_pending()
        need(row is not None, "no recorded cleanup intent")
        if row["phase"] == "deleting":
            return
        with self._removal_guard(row["work"], row["identity"]):
            self._stage_owned(row)

    def _stage_owned(self, row):
        for parent, src, dst, expected in self._clean_paths(row):
            original, tomb = parent + "/" + src, parent + "/" + dst
            if expected is None:
                need(not os.path.lexists(original) and not os.path.lexists(tomb), "unexpected cleanup path")
                continue
            if os.path.lexists(original):
                need(not os.path.lexists(tomb) and self._dir_identity(original) == expected,
                     "cleanup source ownership mismatch")
                fd = directory(parent)
                try:
                    os.rename(src, dst, src_dir_fd=fd, dst_dir_fd=fd)
                    sync_dir(fd, "cleanup rename")
                finally:
                    os.close(fd)
            need(self._dir_identity(tomb) == expected, "cleanup tombstone ownership mismatch")
        row["phase"] = "staged"
        self._clean_commit(row)

    def clean_finish(self):
        self.clean_remove()
        self.clean_forget()

    def clean_remove(self):
        """Remove owned tombstones, leaving the intent until shell bookkeeping has finished."""
        row = self.clean_pending()
        need(bool(self.authority().get("cleaned")), "registry must commit cleaned before lifecycle cleanup")
        need(row is not None and row["phase"] in ("staged", "deleting"), "cleanup was not staged")
        self.clean_work()
        row = self.clean_pending()
        with self._removal_guard(row["work"], row["identity"]):
            self._remove_owned(row)

    def _remove_owned(self, row):
        row["phase"] = "deleting"
        self._clean_commit(row)
        need(shutil.rmtree.avoids_symlink_attacks, "safe cleanup unavailable")
        for parent, src, dst, expected in self._clean_paths(row):
            need(not os.path.lexists(parent + "/" + src), "unexpected replacement during cleanup")
            tomb = parent + "/" + dst
            if os.path.lexists(tomb):
                need(expected is not None and self._dir_identity(tomb) == expected,
                     "cleanup tombstone ownership mismatch")
                fd = directory(parent)
                try:
                    shutil.rmtree(dst, dir_fd=fd)
                    sync_dir(fd, "cleanup")
                finally:
                    os.close(fd)

    def clean_forget(self):
        row = self.clean_pending()
        need(row and row["phase"] == "deleting" and self.authority().get("cleaned")
             and all(item is None or item["phase"] == "removed" for item in row["work"].values()),
             "cleanup has not completed")
        for parent, src, dst, _ in self._clean_paths(row):
            for name in (src, dst):
                try:
                    os.lstat(parent + "/" + name)
                except FileNotFoundError:
                    continue
                raise Refuse("unexpected replacement during cleanup")
        fd = directory(self.area)
        try:
            os.unlink(self.clean_name, dir_fd=fd)
            sync_dir(fd, "cleanup record removal")
        finally:
            os.close(fd)

    def drop(self):
        self.require_lock()
        row = self.registry(require_file=True)
        need(row is not None and bool(row.get("cleaned")), "registry must commit cleaned before lifecycle cleanup")
        if self.clean_pending() is None:
            if not os.path.lexists(self.path):
                return
            self.clean_begin(discard=True)
        self.clean_stage()
        self.clean_finish()

    @staticmethod
    def _work_identity(path):
        fd, identity = Store.open_work(path)
        os.close(fd)
        return identity

    @staticmethod
    def open_work(path, private_leaf=True):
        """(descriptor, identity) of the directory at path, opened without following a link (lead-owned with mode 700 unless private_leaf is
        false): the identity (path, device and inode of the directory, of its parent) is read from the two descriptors, so what is read through
        the returned one is the directory it names."""
        parent = directory(os.path.dirname(path), private_leaf=False)
        try:
            st = os.fstat(parent)
            fd = os.open(os.path.basename(path), os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW, dir_fd=parent)
        finally:
            os.close(parent)
        try:
            dst = os.fstat(fd)
            if private_leaf:
                private(dst, 0o700)
        except BaseException:
            os.close(fd)
            raise
        return fd, dict(path=path, inode=[dst.st_dev, dst.st_ino], parent=[st.st_dev, st.st_ino])

    @staticmethod
    def _stamp_generation(fd):
        """Write a new random generation token in the directory make_tmp just made for TMP and holds open as fd (mode 600, exclusively
        created, never through a link) and return it: work.json records the value, and a launch reads the file back from the directory it
        opened (tmp_generation). The identity of a directory (device and inode) can be met again by another directory once the first is
        removed; the token cannot."""
        token = uuid.uuid4().hex
        f = os.open(TMP_TOKEN, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW, 0o600, dir_fd=fd)
        with os.fdopen(f, 'wb') as stream:
            stream.write(token.encode() + b'\n')
            stream.flush()
            os.fsync(stream.fileno())
        return token

    @staticmethod
    def tmp_generation(fd):
        """The generation token read from the TMP directory held open as fd. The directory is a member's to write: the file is opened without
        following a link or waiting for a writer and must be a plain file of the lead's, mode 600, with no other name; anything else is a
        refusal. A member that changes or removes it can only make a launch of its own run refuse."""
        data = read_at(fd, TMP_TOKEN, 64, 0o600)
        need(re.fullmatch(rb'[0-9a-f]{32}\n', data), 'the generation token of TMP is malformed')
        return data[:-1].decode()

    def _validate_work(self, work, cleaning=False):
        shape(work, 'run tmp')
        need(work['run'] is not None, 'missing RUN ownership')
        for key, item in work.items():
            if key == 'tmp' and item is None:
                continue
            # the generation token of TMP is in the record of a run prepared since it exists; cleanup needs none, so a record without one is cleaned as well
            shape(item, ('path inode parent phase' if cleaning else 'path inode parent') + (' fs' if type(item) is dict and 'fs' in item else '')
                  + (' generation' if key == 'tmp' and type(item) is dict and 'generation' in item else ''))
            need(key != 'tmp' or 'generation' not in item
                 or (type(item['generation']) is str and re.fullmatch(r'[0-9a-f]{32}', item['generation'])), 'invalid TMP generation')
            fs_record(item.get('fs'))
            # A cleanup record names the original object, not today's path target.
            canonical(item['path'], follow=not cleaning)
            need(item['path'] == self.run if key == 'run' else
                 item['path'] == self.run + '/tmp' or
                 bool(re.fullmatch(r'qargi-run\.[A-Za-z0-9]{6}', os.path.basename(item['path']))),
                 'invalid prepared work path')
            for field in ('inode', 'parent'):
                value = item[field]
                need(type(value) is list and len(value) == 2 and
                     all(type(n) is int and n >= 0 for n in value), 'invalid work ownership')
            if cleaning:
                need(item['phase'] in ('source', 'staged', 'removed'), 'invalid work cleanup phase')

    @staticmethod
    def _work_tomb(item, identity):
        parent, name = os.path.split(item['path'])
        return parent + '/.clean.' + name + '.' + identity

    @staticmethod
    def _check_work(item):
        if os.path.lexists(item['path']):
            need(Store._work_identity(item['path']) == {k: item[k] for k in ('path', 'inode', 'parent')},
                 'work cleanup ownership mismatch; nothing was removed')

    @staticmethod
    def _work_entry(parent, name):
        try:
            return os.stat(name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            return None

    def _work_probe(self, item, parent, tomb):
        """Inspect only entries in the anchored original parent, never replacements."""
        st = os.fstat(parent)
        need([st.st_dev, st.st_ino] == item['parent'], 'work cleanup parent ownership mismatch')
        staged = self._work_entry(parent, tomb)
        if staged is not None:
            need(item['phase'] != 'removed', 'unexpected work cleanup tombstone')
            need(stat.S_ISDIR(staged.st_mode) and [staged.st_dev, staged.st_ino] == item['inode'],
                 'work cleanup tombstone ownership mismatch')
            private(staged, 0o700)
        source = self._work_entry(parent, os.path.basename(item['path']))
        if item['phase'] == 'source' and staged is None and source is not None:
            need(stat.S_ISDIR(source.st_mode) and [source.st_dev, source.st_ino] == item['inode'],
                 'work cleanup ownership mismatch; nothing was removed')
            private(source, 0o700)
        return source is not None, staged is not None

    def clean_work(self):
        """Delete original owned tombstones, preserving recreated source entries.

        An owned tombstone also proves staging after a crash before phase commit.
        Internal TMP is visited only through the still-owned original RUN; once
        RUN has moved, its recorded TMP completion is authoritative. rm keeps the
        one-filesystem rule. Pass the registry lock with the parent so even
        an interrupted caller bars registration until its rm has stopped.
        """
        row = self.clean_pending()
        need(row is not None and row['phase'] in ('staged', 'deleting'), 'cleanup was not staged')
        for parent, src, dst, expected in self._clean_paths(row):
            need(not os.path.lexists(parent + '/' + src), 'unexpected replacement during cleanup')
            tomb = parent + '/' + dst
            if os.path.lexists(tomb):
                need(expected is not None and self._dir_identity(tomb) == expected,
                     'cleanup tombstone ownership mismatch')
        if "product" in row or row.get("discard") is False:
            self.clean_product(row)
        with contextlib.ExitStack() as stack:
            parents, tombs, present = {}, {}, {}
            run = row['work']['run']
            # Validate RUN first so internal TMP never resolves through a new RUN.
            for key in ('run', 'tmp'):
                item = row['work'][key]
                if item is None:
                    continue
                tombs[key] = os.path.basename(self._work_tomb(item, row['identity']))
                internal = key == 'tmp' and item['path'] == self.run + '/tmp'
                if item['phase'] == 'removed':
                    present[key] = (False, False)
                    # Only observe external paths through the original parent. A
                    # removed internal TMP must never open a replacement RUN.
                    if not internal:
                        try:
                            parent = directory(os.path.dirname(item['path']), private_leaf=False)
                            stack.callback(os.close, parent)
                            st = os.fstat(parent)
                            if [st.st_dev, st.st_ino] == item['parent']:
                                parents[key] = parent
                        except (OSError, Refuse):
                            pass
                    continue
                if internal:
                    source, staged = present['run']
                    if run['phase'] != 'source' or staged:
                        need(item['phase'] == 'removed', 'internal TMP completion missing before RUN staging')
                        continue
                    if not source:
                        # The original RUN is absent, so its internal TMP is too.
                        continue
                    parent = os.open(os.path.basename(self.run), os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW,
                                     dir_fd=parents['run'])
                else:
                    try:
                        parent = directory(os.path.dirname(item['path']), private_leaf=False)
                    except FileNotFoundError:
                        need(item['phase'] == 'removed', 'work cleanup parent missing before completion')
                        present[key] = (False, False)
                        continue
                stack.callback(os.close, parent)
                if internal:
                    private(os.fstat(parent), 0o700)
                parents[key] = parent
                present[key] = self._work_probe(item, parent, tombs[key])

            # All remaining original sources/tombstones passed before any deletion.
            lock = stack.enter_context(self._removal_guard(row["work"], row["identity"]))
            for key in ('tmp', 'run'):
                item = row['work'][key]
                if item is None:
                    continue
                parent = parents.get(key)
                if item['phase'] == 'removed':
                    try:
                        seen = parent is not None and self._work_entry(parent, os.path.basename(item['path'])) is not None
                    except OSError:
                        seen = False
                    if seen:
                        print('qargi: lifecycle: replacement preserved at %s; original cleanup completed' %
                              item['path'], file=sys.stderr)
                    continue
                if parent is None:
                    if item['phase'] != 'removed':
                        item['phase'] = 'removed'
                        self._clean_commit(row)
                    continue
                tomb = tombs[key]
                source, staged = self._work_probe(item, parent, tomb)
                if item['phase'] == 'source' and source and not staged:
                    os.rename(os.path.basename(item['path']), tomb, src_dir_fd=parent, dst_dir_fd=parent)
                    sync_dir(parent, 'work cleanup rename')
                    self._work_probe(item, parent, tomb)
                    staged = True
                if item['phase'] != 'removed':
                    item['phase'] = 'staged'
                    self._clean_commit(row)
                    if staged:
                        subprocess.run(['rm', '-rf', '--one-file-system', '--',
                                        '/proc/self/fd/%d/%s' % (parent, tomb)],
                                       env={'PATH': clean_path()}, close_fds=True, pass_fds=(parent, lock), check=True)
                        need(self._work_entry(parent, tomb) is None,
                             'work cleanup incomplete; retained mounted filesystem')
                        sync_dir(parent, 'work cleanup deletion')
                    item['phase'] = 'removed'
                    self._clean_commit(row)
                if self._work_entry(parent, os.path.basename(item['path'])) is not None:
                    print('qargi: lifecycle: replacement preserved at %s; original cleanup completed' %
                          item['path'], file=sys.stderr)


def ready(store, *, closed=False):
    """Shared entry gate. Legacy inspection is explicit; runtime never adopts it."""
    store.require_lock()
    try:
        row = store.authority(cleanup=closed)
    except Legacy:
        print("qargi: warning: legacy run: writable snapshots provide limited inspection/recovery only; re-prepare before runtime dispatch", file=sys.stderr)
        return False
    if closed and store.clean_pending() is not None:
        return True
    if closed and row.get("cleaned") and not os.path.lexists(store.path):
        return True
    if closed and (row.get("closed") or row.get("cleaned")):
        store._quiescent(store.show()["attempts"][-1])
    else:
        # the gate of clean (and close) leaves an interrupted save's staging for clean to inventory before clean_begin recovers it
        store.reconcile(stage=not closed)
    return True


RECEIPT_PROJECT = re.compile(r"[a-z][a-z0-9]{0,23}")
RECEIPT_PROFILE = re.compile(r"[a-z][a-z0-9-]{0,63}")
RECEIPT_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:@/-]{0,79}")
PROFILE_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\.md")
PROFILE_WHY = re.compile(r"[a-z][a-z0-9-]{0,39}")
MEDIUM_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,40}")       # lib/medium.py SLUG, the form of a medium's name
MEDIUM_CONTENT = re.compile(r"[0-9a-f]{16}")              # the content hash prepare records (lib/packs_check.py content_hash)
SHA256 = re.compile(r"[0-9a-f]{64}")


def _admitted(check, value):
    """A copy of value when check (check_launched, check_usage) admits it, else None. Total for any decoded JSON value."""
    try:
        check(value)
    except Refuse:
        return None
    return json.loads(json.dumps(value))


def receipt_time(value):
    """A UTC timestamp of the form stamp() admits, else None. Total."""
    try:
        stamp(value)
    except Refuse:
        return None
    return value


def receipt_repo_profile(value):
    """{file, sha256, why} of a registry row's repo_profile. file is required (a name or null); sha256 and why are null when the row has no
    such key. A file name of text out of its form is not kept (file null; with a sha256 that means a profile whose name is not kept), and
    sha256 and why are kept beside it. Another key, a file that is not text, or a sha256 or a why out of its form gives None. Total."""
    if type(value) is not dict or "file" not in value or not set(value) <= {"file", "sha256", "why"}:
        return None
    name = value["file"]
    if name is not None and type(name) is not str:
        return None
    out = {"file": _form(name, PROFILE_FILE)}
    for key, pattern in (("sha256", SHA256), ("why", PROFILE_WHY)):
        item = value.get(key)
        if item is not None and _form(item, pattern) is None:
            return None
        out[key] = item
    return out


def receipt_medium(row):
    """{name, content} of the row's medium and medium_content when both have their form, else None (a run without a medium too). Total."""
    name, content = _form(row.get("medium"), MEDIUM_NAME), _form(row.get("medium_content"), MEDIUM_CONTENT)
    return {"name": name, "content": content} if name is not None and content is not None else None


def receipt_mode(row):
    """in-session when the row names an in-session runtime of the form; command when it names no in-session runtime, a runtime of the form and
    the command request prepare made (command_request 1); else None: a runtime whose definition has no command dispatch is registered with
    neither key, and its mode is not recorded."""
    if "in_session_runtime" in row:
        return "in-session" if _form(row["in_session_runtime"], FACT_RUNTIME) else None
    request = row.get("command_request")
    return "command" if type(request) is int and request == 1 and _form(row.get("runtime"), FACT_RUNTIME) else None


def outcome(run_id, record, row, applied, claims, disposition):
    """The outcome receipt's facts from validated lead-owned records.

    record is a validated lifecycle record, row the registry row, applied the
    private apply record or None, claims the result of Store._claims. Registry
    values are copied only in their expected form; anything else is null.
    The row's lead, actor and feature are never copied.
    """
    def text(value, pattern):
        return value if isinstance(value, str) and re.fullmatch(pattern, value, flags=re.ASCII) else None
    prepared = record["prepared"]
    request = prepared.get("request")
    verified = record["attempts"][-1]["verified"]
    status = applied["status"] if applied is not None and applied["status"] in ("built", "done") else None
    attempts = []
    for a in record["attempts"][-MAX_RECEIPT_ATTEMPTS:]:
        d = a["dispatch"] or {}
        attempts.append(dict(n=a["n"], outcome=d.get("outcome"), started=d.get("started"), ended=d.get("ended"),
                             seconds=d["seconds"] if integer(d.get("seconds"), 0, MAX_SECONDS) else None,
                             launched=_admitted(check_launched, d["launched"]) if "launched" in d else None,
                             usage=_admitted(check_usage, d["usage"]) if "usage" in d else None))
    usage = attempts[-1]["usage"] if attempts else None
    return {
        "version": RECEIPT_VERSION,
        "run": run_id,
        "slug": text(row.get("slug"), r"[a-z0-9][a-z0-9-]{0,40}"),
        "role": text(row.get("ability"), r"[a-z][a-z0-9-]{0,63}"),
        "class": row.get("class") if row.get("class") in ("write", "read-only") else None,
        "project": _form(row.get("project"), RECEIPT_PROJECT),
        "profile": _form(row.get("profile"), RECEIPT_PROFILE),
        "runtime": _form(row.get("runtime"), FACT_RUNTIME),
        "mode": receipt_mode(row),
        "asked_model": _form(row.get("model"), RECEIPT_MODEL),
        "asked_effort": _form(row.get("effort"), FACT_EFFORT),
        "prepared": receipt_time(row.get("started")),
        "repo_profile": receipt_repo_profile(row.get("repo_profile")),
        "medium": receipt_medium(row),
        "base": dict(branch=prepared["base"], commit=prepared["base_sha"]),
        "final_commit": applied["tip"] if status else None,
        "requested": dict(model=request["model_id"] if request else None,
                          effort=request["effort"] if request else None),
        "observed": dict(model=usage.get("model") if usage else None, effort=None),
        "attempts": attempts,
        "attempt_count": len(record["attempts"]),
        "verification": dict(state="verified" if verified else "unverified",
                             at=verified["at"] if verified else None),
        "apply": status or ("closed" if row.get("closed") else "none"),
        "done": dict(status=claims["status"], exit_code=claims["exit_code"]),
        "skips": claims["skips"],
        "deviations": claims["deviations"],
        "disposition": disposition,
    }


def applied_record(store):
    """A private apply record, never RUN/applied. Invalid records fail closed."""
    path = store.root + "/apply"
    if not os.path.lexists(path):
        return None
    root = directory(store.root)
    try:
        fd = os.open("apply", os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW, dir_fd=root)
        need(os.fstat(fd).st_uid == os.geteuid(), "apply directory is not lead-owned")
    finally:
        os.close(root)
    try:
        try:
            row = decode(read_at(fd, store.id + ".json", MAX_RECORD, 0o600))
        except FileNotFoundError:
            return None
        need(type(row) is dict and row.get("run") == store.run
             and row.get("status") in ("started", "built", "done"), "invalid apply authority")
        if row["status"] in ("built", "done"):
            need(isinstance(row.get("tip"), str) and re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", row["tip"])
                 and isinstance(row.get("branch"), str) and bool(row["branch"]), "invalid applied branch/tip")
        return row
    finally:
        os.close(fd)


def observe_apply(state, row, *, listing=False):
    """Read the run's own apply evidence for list and feature gates. Never infer a private tip from a branch."""
    if "lifecycle" not in row and not re.fullmatch(r"qargi\.[A-Za-z0-9]{6}", os.path.basename(row["run"])):
        return None, None  # Legacy paths without a lifecycle id.
    store = Store(row["run"])
    need(store.root == os.path.realpath(state), "state root mismatch")
    if "lifecycle" in row:
        if listing:
            store.show_registered(row)
        else:
            store.show()
    else:
        store.check_no_remnants()
    applied = applied_record(store)
    if applied:
        need(type(applied.get("schema", 1)) is int and applied.get("schema", 1) == 1,
             "unsupported private apply record")
    return store, applied


def current_verified(store):
    """Read-only observation: a failed save is not a current verified product."""
    record = store.show()
    a = record["attempts"][-1]
    store._quiescent(a)
    v = a["verified"]
    return v is not None and store._saved_marker(record) == (a["n"], v["nonce"])


def product_tree(path):
    """Compare product bytes and names, never follow links or open special files."""
    result = {}
    def visit(fd, prefix):
        for name in sorted(os.listdir(fd)):
            st = os.stat(name, dir_fd=fd, follow_symlinks=False)
            key = prefix + name
            if stat.S_ISLNK(st.st_mode):
                result[key] = ("link", os.readlink(name, dir_fd=fd))
            elif stat.S_ISDIR(st.st_mode):
                child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW, dir_fd=fd)
                try:
                    result[key] = ("dir",)
                    visit(child, key + "/")
                finally:
                    os.close(child)
            else:
                need(stat.S_ISREG(st.st_mode), "OUT contains a special file")
                child = os.open(name, os.O_RDONLY | os.O_NONBLOCK | NOFOLLOW, dir_fd=fd)
                try:
                    need(stat.S_ISREG(os.fstat(child).st_mode), "OUT file changed kind")
                    h = hashlib.sha256()
                    while block := os.read(child, 1024 * 1024):
                        h.update(block)
                    result[key] = ("file", h.hexdigest())
                finally:
                    os.close(child)
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW)
    try:
        visit(fd, "")
    finally:
        os.close(fd)
    return result


def product_matches(store):
    store.require_lock()
    store.show()
    try:
        accepted = current_verified(store)
    except FileNotFoundError:
        accepted = False
    if store.authority().get("class") == "write":
        from local_run import check_apply_mirrors, lifecycle_product
        applied = applied_record(store)
        need(accepted or not applied,
             "apply evidence without its accepted generation; preserve the run")
        live = store.run if os.path.lexists(store.run) else None
        if applied:
            lifecycle_product(store, live, removing=False)
        else:
            check_apply_mirrors(None, live, store.root + "/runs/" + store.id)
    if accepted and os.path.lexists(store.run):
        need(product_tree(store.run + "/out") == product_tree(store.saved_copy() + "/out"),
             "OUT changed since acceptance; retained product was not replaced; re-prepare")
    return accepted


def copy_product(src, dst):
    """Copy through no-follow descriptors in the owner, with no surviving child."""
    source = os.open(src, os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW)
    try:
        os.mkdir(dst, 0o700)
        target = os.open(dst, os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW)
        try:
            def copy_tree(sfd, tfd):
                for name in os.listdir(sfd):
                    st = os.stat(name, dir_fd=sfd, follow_symlinks=False)
                    if stat.S_ISLNK(st.st_mode):
                        os.symlink(os.readlink(name, dir_fd=sfd), name, dir_fd=tfd)
                        continue
                    child = os.open(name, os.O_RDONLY | os.O_NONBLOCK | NOFOLLOW, dir_fd=sfd)
                    try:
                        st = os.fstat(child)
                        if stat.S_ISDIR(st.st_mode):
                            os.mkdir(name, 0o700, dir_fd=tfd)
                            dest = os.open(name, os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW, dir_fd=tfd)
                            try:
                                copy_tree(child, dest)
                            finally:
                                os.close(dest)
                        else:
                            need(stat.S_ISREG(st.st_mode), "OUT contains a special file")
                            dest = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW,
                                           stat.S_IMODE(st.st_mode) & 0o777, dir_fd=tfd)
                            with os.fdopen(dest, "wb") as stream:
                                while block := os.read(child, 1024 * 1024):
                                    stream.write(block)
                                stream.flush()
                                os.fsync(stream.fileno())
                    finally:
                        os.close(child)
                sync_dir(tfd, "product copy")
            copy_tree(source, target)
        finally:
            os.close(target)
    finally:
        os.close(source)


def save_product(store, refs, source_head=None):
    """Publish a generation, then commit acceptance without intervening reconcile.

    Repeated observation reuses the accepted product. A different OUT requires a
    new dispatch (or explicit recovery after an interrupted save).
    """
    store.require_lock()
    record = store.show()
    prepared = record["prepared"]
    if 'skills' in prepared:
        import member_skills as MS
        MS.manifest(store, prepared['skills'], full=True)
    d = record["attempts"][-1]["dispatch"]
    need(d is None or d["outcome"] == "ok",
         "dispatch did not succeed; output cannot be attributed to this attempt; re-prepare")
    review = review_attempt(record, store.authority())
    if os.path.lexists(store.run) and review:
        import report_scan
        report_scan.lifecycle(record, store.run)
    if product_matches(store):
        saved = store.saved_copy()
        store.verified(refs)
        return saved
    marker = store.prepare_save()  # Keep its newline; no shell decoding.
    runs = store.root + "/runs"
    os.close(directory(runs, True, tighten=True))
    tmp = store.stage_product()
    try:
        copy_product(store.run + "/out", tmp + "/out")
        for name in ("run.bundle", "ability", "class", "profile", "task.md"):
            src = store.run + "/" + name
            if os.path.isfile(src) and not os.path.islink(src):
                child = os.open(src, os.O_RDONLY | os.O_NONBLOCK | NOFOLLOW)
                with os.fdopen(child, "rb") as source, open(tmp + "/" + name, "xb") as target:
                    need(stat.S_ISREG(os.fstat(child).st_mode), "run metadata changed kind")
                    shutil.copyfileobj(source, target)
                    target.flush()
                    os.fsync(target.fileno())
        record = store.show()
        fd = directory(tmp)
        source = directory(store.path)
        try:
            atomic(fd, "attempt", marker.encode("ascii"))
            if not review and source_head is not None:
                need(isinstance(source_head, str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", source_head),
                     "invalid verified source commit")
                atomic(fd, "source-head", source_head.encode("ascii"))
            atomic(fd, "refs.before", read_at(source, "prepared.refs", MAX_REFS, 0o600))
            atomic(fd, "verified", refs)
            atomic(fd, "started", str(record["prepared"]["epoch"]).encode() + b"\n")
            atomic(fd, "record.json", encode(store.authority()))
            if "request" in record["prepared"]:
                # Evidence mirror only; recovery and dispatch still require the
                # original private lifecycle authority, never this saved file.
                atomic(fd, "request.json", encode(record["prepared"]["request"]))
            if 'skills' in record['prepared']:
                import member_skills as MS
                doc = MS.manifest(store, record['prepared']['skills'], full=True)
                atomic(fd, 'skills.json', MS.encode(doc))
                os.mkdir(tmp + '/skills', 0o700)
                files, dirs = MS.collect(store.path + '/skills')
                MS.put_tree(tmp + '/skills', files, dirs)
        finally:
            os.close(fd)
            os.close(source)
        if review:
            import report_scan
            report_scan.lifecycle(record, tmp, stage=True)
        target = runs + "/" + store.id
        need(not os.path.lexists(target), "saved target unexpectedly exists")
        os.rename(tmp, target)
        fd = directory(runs)
        try:
            sync_dir(fd, "saved generation publish")
        finally:
            os.close(fd)
        store.verified(refs)
        return target
    finally:
        store.recover_stage()


# The commands that change nothing of a run. Every other one, and one added later, is refused in a member's run and by a member's guard (lib/guard.py ATTEMPTS_READ, the
# same names): the records say what the refs of a run were, whether its member ended and what may be removed. ready and ready-clean end a dispatch whose process is gone,
# and lock-open holds the run's lock, so they are the lead's too.
READ_COMMANDS = ("check-tmp", "lock-match", "lock-check", "base-sha", "applied", "current", "clean-legacy-report", "clean-product", "product-matches", "verify-product",
                 "clean-check", "clean-check-discard", "clean-pending", "clean-outputs", "legacy-check", "saved-copy", "compare-input", "show", "gate")


def member_call(script):
    """True in a member's run: the mark of a started member and, when this file is run as a SCRIPT, also a current directory in a run (a member of the lead's own session has
    no mark). qargi's own verbs import the module, and the lead may start them from a directory of the run. A directory that cannot be read counts as one."""
    if os.environ.get("QARGI_MEMBER_RUN"):
        return True
    if not script:
        return False
    import marshal_refs
    try:
        return marshal_refs.in_member_run()
    except OSError:
        return True


def main(argv=None, script=False):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) > 1 and argv[0] not in READ_COMMANDS and member_call(script):
        print("qargi: lifecycle: %s is not available in a member run: it changes the lead's record of a run; report in your task output what you need"
              % "".join(c if c.isprintable() else "?" for c in argv[0][:40]), file=sys.stderr)
        return 2
    try:
        # clean-begin and clean-discard read what local clean kept from standard input only when --kept-stdin asks them to: a call without it never waits on a terminal
        need(len(argv) == 2 or (len(argv) == 3 and argv[0] in ("clean-begin", "clean-discard") and argv[2] == "--kept-stdin"),
             "attempts requires COMMAND RUN")
        cmd, run = argv[:2]
        if cmd == "check-tmp":
            data = sys.stdin.buffer.read(MAX_RECORD + 1)
            need(len(data) <= MAX_RECORD, "oversized TMP parent")
            check_allocation(run, decode(data))
            return 0
        store = Store(run, cleanup=cmd in ('lock-open', 'lock-match', 'lock-check', 'ready-clean')
                      or cmd.startswith('clean-'))
        if cmd == "lock-open":
            fd = store.open_lock()
            try:
                print("/proc/%d/fd/%d" % (os.getpid(), fd), flush=True)
                sys.stdin.buffer.read(1)
            finally:
                os.close(fd)
            return 0
        if cmd in ("lock-match", "lock-check"):
            (store.lock_match if cmd == "lock-match" else store.require_lock)()
            return 0
        if cmd in ("ready", "ready-clean"):
            result = ready(store, closed=cmd == "ready-clean")
        elif cmd == "base-sha":
            result = store.show()["prepared"]["base_sha"]
        elif cmd == "applied":
            store.require_lock()
            store.show()
            result = applied_record(store)
        elif cmd == "current":
            store.require_lock()
            need(current_verified(store), "re-verification required: no current verified saved generation")
            result = True
        elif cmd == "clean-legacy-report":
            store.legacy_check()
            row = store.registry()
            need(row and "lifecycle" not in row and row.get("class") == "read-only", "not a registered read-only run")
            result = store.check_report_mail(None)
        elif cmd == "clean-product":
            pending = store.clean_pending()
            row = store.authority()
            need(pending is not None, "no recorded cleanup intent")
            need(row.get("class") in ("write", "read-only"), "invalid cleanup run class")
            result = store.clean_product(pending)
            if result:
                # A replacement symlink at RUN cannot select a different
                # registry row for the merge check.
                result = dict(branch=result["branch"], tip=result["tip"],
                              repo=row.get("repo"), answers=row.get("answers"))
        elif cmd in ("product-matches", "verify-product"):
            product_matches(store)
            if cmd == "verify-product" and os.path.lexists(store.run):
                record = store.show()
                if review_attempt(record, store.authority()):
                    import report_scan
                    report_scan.lifecycle(record, store.run)
            d = store.show()["attempts"][-1]["dispatch"]
            if d is not None and d["outcome"] != "ok":
                print("NOTE structural validation of unsuccessful-attempt output is not acceptance", file=sys.stderr)
            result = True
        elif cmd in ("clean-check", "clean-check-discard"):
            result = store.clean_check(discard=cmd == "clean-check-discard")
        elif cmd in ("clean-begin", "clean-discard"):
            kept = files = None
            if len(argv) == 3:
                data = sys.stdin.buffer.read(MAX_RECORD + 1)
                need(len(data) <= MAX_RECORD, "oversized record of what was kept")
                if data.strip():
                    doc = decode(data)
                    need(type(doc) is dict and set(doc) == {"kept", "files"}, "invalid record of what was kept")
                    kept, files = doc["kept"], doc["files"]
            result = store.clean_begin(discard=cmd == "clean-discard", kept=kept, files=files)
        elif cmd in ("clean-pending", "clean-stage", "clean-work", "clean-finish", "clean-remove", "clean-forget", "clean-outputs", "legacy-check"):
            result = getattr(store, cmd.replace("-", "_"))()
        elif cmd == "saved-copy":
            try:
                result = store.saved_copy()
            except (FileNotFoundError, Refuse) as e:
                raise Refuse("re-verification required: no current verified saved generation (%s)" % e) from e
        elif cmd == "compare-input":
            row = store.authority()
            result = store.gate(closed=bool(row.get("closed")))
            result["baseline"] = store.path + "/" + result["baseline"]
        elif cmd in ("show", "gate", "reconcile", "prepare-save", "drop"):
            result = getattr(store, cmd.replace("-", "_"))()
        else:
            data = sys.stdin.buffer.read(2 * MAX_REFS + MAX_RECORD + 1)
            need(len(data) <= 2 * MAX_REFS + MAX_RECORD, "oversized lifecycle request")
            args = decode(data)
            need(type(args) is dict, "expected lifecycle request object")
            if "refs" in args:
                need(isinstance(args["refs"], str), "refs must be a string")
                args["refs"] = args["refs"].encode()
            need(cmd in ("init", "gate-pending", "begin", "member", "end", "verified", "save-product", "make-tmp", "tmp-drop"), "unknown lifecycle command")
            if cmd == "end":
                shape(args, "outcome")
            if cmd == "begin":                       # the launch fact is the in-process runner's alone: the CLI cannot set it
                need({"pending", "refs"} <= set(args) <= {"pending", "refs", "report_scan_required"}
                     and (args.get("report_scan_required") is None or type(args["report_scan_required"]) is bool),
                     "begin takes {pending, refs, report_scan_required}")
            if cmd == "gate-pending":
                args.setdefault("owner_pid", os.getppid())
            if cmd == "make-tmp":
                need(set(args) == {"parent"} and (args["parent"] is None or isinstance(args["parent"], str)), "make-tmp takes {parent}")
                result = store.make_tmp(args["parent"])
            elif cmd == "tmp-drop":
                result = store.drop_tmp(args)
            else:
                result = save_product(store, **args) if cmd == "save-product" else getattr(store, cmd.replace("-", "_"))(**args)
        print(json.dumps(result, sort_keys=True))
        return 0
    except ReadOnlyPatches as e:
        print("qargi: lifecycle: %s" % e, file=sys.stderr)
        return 4
    except TmpReplaced as e:
        print("qargi: lifecycle: %s" % str(e)[:1000], file=sys.stderr)
        return 3
    except (Refuse, OSError, TypeError, ValueError, RecursionError, subprocess.CalledProcessError,
            packs_mcp.McpError, provider.ProviderError) as e:
        print("qargi: lifecycle: %s" % str(e)[:1000], file=sys.stderr)
        return 1


if __name__ == "__main__":
    # Helpers importing attempts must share this module's Refuse type.
    sys.modules["attempts"] = sys.modules[__name__]
    sys.exit(main(script=True))
