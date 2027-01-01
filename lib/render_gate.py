#!/usr/bin/env python3
"""The gate side of the render broker protocol: the gate key, the owner-signed envelope, the signed requests, the intent journal and the verified receipts.
Section numbers below are the protocol's.

Every check fails closed: a record, a page, a journal line or a state file that cannot be read exactly as expected is refused, and nothing is assumed in its
place. A launch is journaled durably before it is first sent, and no receipt or byte reaches the caller before the checks of section 12 pass."""
import base64
import calendar
import contextlib
import errno
import fcntl
import hashlib
import os
import re
import stat
import threading
import time

import render_codec as C

# section 12, in the order the checks run
RECEIPT_CODES = ("RECEIPT_BAD_SIGNATURE", "RECEIPT_MALFORMED", "ENVELOPE_DIGEST_MISMATCH", "RECEIPT_FORK", "RECEIPT_SEQUENCE_GAP",
                 "INTENT_MISMATCH", "OUTPUT_MISMATCH")


class GateError(Exception):
    """A refusal of the gate: CODE is a code of the protocol, or one of the gate's own below."""

    def __init__(self, code, text=""):
        super().__init__("%s: %s" % (code, text) if text else code)
        self.code = code


# the gate's own codes (never sent to the broker)
STATE_UNSAFE = "STATE_UNSAFE"                 # a link, not ours, open to others, or with a second name
GATE_KEY_UNSAFE = "GATE_KEY_UNSAFE"
GATE_KEY_INVALID = "GATE_KEY_INVALID"
JOURNAL_CORRUPT = "JOURNAL_CORRUPT"
JOURNAL_CONFLICT = "JOURNAL_CONFLICT"         # an attempt already journaled with another launch
STATE_CORRUPT = "STATE_CORRUPT"
STATE_UNSYNCED = "STATE_UNSYNCED"             # a journal write could not be made durable: this gate sends nothing more for the envelope
LAUNCH_REFUSED = "LAUNCH_REFUSED"             # a stop the gate raised is not yet acknowledged
CATCH_UP_REQUIRED = "CATCH_UP_REQUIRED"       # a gap the gate knows of is not yet filled from the history (section 11, rule 2)

# section 10: the codes a receipt may carry
SECTION_10_CODES = frozenset("""
    MALFORMED ENVELOPE_UNKNOWN BAD_SIGNATURE CLOCK_ROLLBACK QUARANTINED STALE_OPERATION RELEASE_PENDING RETIRED OUTPUT_DAMAGED
    ATTEMPT_UNKNOWN OUTPUT_UNKNOWN RATE_LIMITED RECEIPT_LIMIT BROKER_DOWN JOB_REF_MISMATCH TRIAL_RECOVERY_UNQUALIFIED
    ENVELOPE_DIGEST_MISMATCH STORE_STALE SUCCESSOR_UNVERIFIABLE SUCCESSOR_CONFLICT SUCCESSOR_NOT_FROZEN SUCCESSOR_MISMATCH
    SUCCESSOR_EXCEEDS_REMAINING OWNER_SIGNATURE OWNER_NAMESPACE OWNER_PRINCIPAL OWNER_KEY BROKER_MISMATCH GATE_KEY_MISMATCH PREPAID_POLICY
    CREDENTIAL_LABEL_UNKNOWN CREDENTIAL_KIND CREDENTIAL_POLICY PACK_NOT_INSTALLED PACK_UNSUPPORTED PACK_NOT_QUALIFIED
    QUALIFICATION_EXCEEDS_PACK TRIAL_CAP ENVELOPE_EXCEEDS_PACK ENVELOPE_LIFETIME RECONCILE_STALE RECONCILE_NOT_OPEN RECONCILE_OUT_OF_RANGE
    RELEASE_NOT_QUARANTINED RELEASE_STALE RELEASE_COUNTERS_MISMATCH ATTEMPT_REPLAY ALREADY_SETTLED SUPERSEDED ATTEMPT_IN_FLIGHT
    REGISTRATION_CONFLICT ATTEMPT_CONFLICT RECEIPT_FORK LEDGER_BINDING_MISMATCH QARGI_STOP RECEIPT_CAP_REACHED RECEIPT_SEQUENCE_GAP
    PACK_MISMATCH MODEL_NOT_ALLOWED OPERATION_MISMATCH REQUEST_DIGEST_MISMATCH HOST_NOT_ALLOWED BODY_FIELD_NOT_ALLOWED BODY_INVALID
    BOUND_IMAGES BOUND_SIZE BOUND_REFERENCES BOUND_FORMAT OUTPUT_SLOTS_MISMATCH UNIT_MISMATCH CAP_PER_CALL DECLARED_BELOW_DERIVED
    ENVELOPE_STOPPED STALE_REQUEST ENVELOPE_EXPIRED INTENT_OPEN INTENT_CLOSED CAP_CALLS CAP_AGGREGATE OUTPUT_BUDGET QUALIFICATION_MISSING
    PROVIDER_NO_CREDIT PROVIDER_REJECTED TRANSPORT_REFUSED WALL_CLOCK_SPENT PROVIDER_NO_ANSWER PROVIDER_REJECTED_BILLING_UNKNOWN PROVIDER_TIMEOUT POLL_FAILED
    PROVIDER_FAILED_BILLING_UNKNOWN RESTART_OUTCOME_UNKNOWN RESTART_AFTER_ACCEPT REDIRECT_REFUSED POLL_URL_MISMATCH JOB_MISMATCH
    PROVIDER_MALFORMED USAGE_UNREADABLE DOWNLOAD_HOST_NOT_ALLOWED OUTPUT_COUNT_MISMATCH OUTPUT_TYPE_MISMATCH OUTPUT_TOO_LARGE
    USAGE_DISAGREEMENT FETCH_FAILED RESULT_EXPIRED FETCH_INTERRUPTED OWNER_RECONCILED OWNER_REOPENED OWNER_RELEASED""".split())


class OwnerAlert(GateError):
    """A check of section 12 failed: the stop is journaled, and refuses every further launch until the broker acknowledges it. VERDICT is the verifier's result,
    STOP the signed render-stop/1, SENT is false when the broker could not be reached, ACKNOWLEDGED whether every stop the gate holds is acknowledged."""

    def __init__(self, verdict, outcome):
        super().__init__(verdict["code"], "a check of section 12 failed at sequence %s; render-stop/1 %s; the owner must look"
                         % (verdict["at_sequence"], "acknowledged" if outcome.get("acknowledged") else
                            "sent, not yet acknowledged" if outcome.get("sent") else "not delivered: retry with send_stop()"))
        self.verdict = verdict
        self.stop = outcome.get("stop")
        self.sent = bool(outcome.get("sent"))
        self.acknowledged = bool(outcome.get("acknowledged"))
        self.outcome = outcome


class BrokerUnreachable(Exception):
    """Raised by a Broker. The render waits; there is no fallback (section 11, rule 3)."""


class Broker:
    """One call per gate request: the signed record in, the answer as a dict out, or BrokerUnreachable. An implementation must parse what the broker sends with
    render_codec.parse_wire: duplicate members and a byte order mark are visible only in the bytes. An output answer needs a larger byte limit than
    the default: it carries up to MAX_OUTPUT_BYTES as base64."""

    def launch(self, record):
        raise NotImplementedError

    def status(self, record):
        raise NotImplementedError

    def receipts(self, record):
        raise NotImplementedError

    def output(self, record):
        raise NotImplementedError

    def stop(self, record):
        raise NotImplementedError


def gate_rule(reachable):
    """With no broker: wait, with no fallback key and no local broker, and later retransmit the identical signed launch."""
    if reachable:
        return {"action": "send"}
    return {"action": "pending", "fallback_key": False, "local_broker": False, "retry": "exact-retransmission"}


class SchemaError(ValueError):
    pass


RE_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
RE_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
RE_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
RE_KEYID = re.compile(r"SHA256:[A-Za-z0-9+/]{43}")
RE_HOST = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*\.[a-z][a-z0-9-]{0,61}[a-z0-9]")
RE_DEC = re.compile(r"[0-9]{1,9}(\.[0-9]{1,9})?")
RE_B64 = re.compile(r"[A-Za-z0-9+/]*={0,2}")
RE_CODE = re.compile(r"[A-Z_]{3,40}")
RE_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
RE_CURRENCY = re.compile(r"[A-Z]{3}")

ID = ("re", RE_ID)
DIG = ("re", RE_DIGEST)
KEYID = ("re", RE_KEYID)
HOST = ("re", RE_HOST)
TIME = ("time",)
B64 = ("re", RE_B64)
POS = ("int", 1, C.MAX_INT)
NAT = ("int", 0, C.MAX_INT)
CODE = ("re", RE_CODE)
DATE = ("re", RE_DATE)
SIG_ED = ("obj", {"alg": ("const", "ed25519"), "key_id": KEYID, "value": B64})
SIG_SSH = ("obj", {"alg": ("const", "sshsig"), "namespace": ("str", 1, 64), "principal": ("str", 1, 128), "key_id": KEYID,
                   "value": ("str", 1, 4096)})
ENV_REF = ("obj", {"id": ID, "sha256": DIG})
HEADV = ("obj", {"sequence": POS, "sha256": DIG})
HEAD = ("null_or", HEADV)
HOSTS = ("obj", {k: ("list", HOST, 1, 8, True) for k in ("submit", "poll", "download")})
COUNTERS = ("obj", {"calls": NAT, "reserved_open": NAT, "settled": NAT})

SCHEMAS = {
    "render-envelope/1": ("obj", {
        "format": ("const", "render-envelope/1"), "id": ID, "work_item": ID,
        "purpose": ("enum", ["ordinary", "qualification-trial"]),
        "generator": ("obj", {"pack": ID, "pack_sha256": DIG, "model": ("str", 1, 80), "operation": ("const", "submit-poll-fetch/1")}),
        "unit": ("enum", ["image", "character", "second", "token"]),
        "caps": ("obj", {"per_call_units": POS, "aggregate_units": POS, "max_calls": POS}),
        "bounds": ("obj", {"max_images_per_call": POS, "max_mp_tier": POS, "max_reference_images": NAT,
                           "output_formats": ("list", ("enum", ["jpeg", "png"]), 1, 2, True)}),
        "hosts": HOSTS, "not_before": TIME, "expires_at": TIME,
        "credential": ("obj", {"kind": ("const", "api-key"), "label": ID,
                               "prepaid": ("obj", {"declared": ("bool",), "auto_top_up": ("bool",),
                                                   "source": ("const", "owner-declared")})}),
        "ceiling": ("obj", {"kind": ("const", "prepaid-balance")}),
        "estimate": ("obj", {"currency": ("re", RE_CURRENCY), "per_unit": ("re", RE_DEC), "as_of": DATE,
                             "estimate_only": ("const", True)}),
        "gate_key": ("obj", {"alg": ("const", "ed25519"), "key_id": KEYID, "public": B64}),
        "predecessor": ("null_or", ("obj", {"id": ID, "sha256": DIG, "spent": COUNTERS})),
        "broker_key_id": KEYID, "issued_at": TIME, "signature": SIG_SSH}),
    "render-launch/1": ("obj", {
        "format": ("const", "render-launch/1"), "attempt_id": ID, "intent_id": ID, "envelope": ENV_REF,
        "generator": ("obj", {"pack": ID, "pack_sha256": DIG, "model": ("str", 1, 80)}),
        "operation": ("obj", {"kind": ("str", 1, 40), "wall_clock_seconds": ("int", 1, 3600)}),
        "endpoint": ("obj", {"origin": ("str", 1, 300), "path": ("str", 1, 300)}),
        "request": ("obj", {"media_type": ("const", "application/json"), "body": ("object",), "sha256": DIG}),
        "declared": ("obj", {"unit": ("str", 1, 40), "worst_case_units": POS}),
        "output_slots": ("list", ("obj", {"slot": ID, "media_types": ("list", ("enum", ["image/png", "image/jpeg"]), 1, 2, True)}),
                         1, 16, "slot"),
        "medium": ("obj", {"name": ID, "sha256": DIG, "spec_sha256": DIG}),
        "prior_receipt": HEAD, "issued_at": TIME, "signature": SIG_ED}),
    "render-status/1": ("obj", {
        "format": ("const", "render-status/1"), "attempt_id": ID, "envelope": ENV_REF, "known_head": HEAD, "issued_at": TIME,
        "signature": SIG_ED}),
    "render-receipts/1": ("obj", {
        "format": ("const", "render-receipts/1"), "envelope": ENV_REF, "from_sequence": POS, "issued_at": TIME, "signature": SIG_ED}),
    "render-output/1": ("obj", {
        "format": ("const", "render-output/1"), "envelope": ENV_REF, "attempt_id": ID, "slot": ID, "issued_at": TIME,
        "signature": SIG_ED}),
    "render-stop/1": ("obj", {
        "format": ("const", "render-stop/1"), "envelope": ENV_REF, "code": CODE, "at_sequence": ("null_or", POS),
        "evidence_sha256": ("null_or", DIG), "issued_at": TIME, "signature": SIG_ED}),
}
UNITS = ("obj", {"unit": ("str", 1, 40), "declared": ("null_or", POS), "derived": ("null_or", NAT), "reserved": NAT, "settled": NAT,
                 "overrun": NAT})
READING = ("obj", {"path": ("str", 1, 80), "unit": ("str", 1, 40), "value": ("str", 1, 64), "valid": ("bool",),
                   "phase": ("enum", ["submit", "ready"])})
SCHEMAS["render-receipt/1"] = ("obj", {
    "format": ("const", "render-receipt/1"), "kind": ("enum", ["attempt", "stop", "reconcile", "release"]),
    "envelope": ENV_REF, "attempt_id": ("null_or", ID), "intent_id": ("null_or", ID),
    "sequence": POS, "previous_sha256": ("null_or", DIG),
    "request": ("null_or", ("obj", {"sha256": DIG, "declared_sha256": DIG, "launch_sha256": DIG})),
    "packs": ("null_or", ("obj", {"generator": ("obj", {"name": ID, "sha256": DIG}),
                                  "medium": ("obj", {"name": ID, "sha256": DIG, "spec_sha256": DIG})})),
    "model": ("null_or", ("str", 1, 80)), "output_slots": ("list", ID, 0, 16),
    "status": ("null_or", ("enum", ["settled", "uncertain", "refused", "unsupported"])),
    "code": ("null_or", ("enum", SECTION_10_CODES)),
    "stop_detail": ("null_or", ("obj", {
        "by": ("enum", ["broker", "qargi", "owner"]), "code": CODE, "at_sequence": ("null_or", POS),
        "evidence_sha256": ("null_or", DIG),
        "conflict": ("null_or", ("obj", {"attempt_id": ID, "original_launch_sha256": DIG, "conflicting_launch_sha256": DIG}))})),
    "owner_record_sha256": ("null_or", DIG),
    "envelope_state": ("enum", ["open", "stopped"]),
    "provider": ("null_or", ("obj", {"job_ref": ("null_or", DIG), "http_status": ("null_or", ("int", 100, 599))})),
    "units": ("null_or", UNITS),
    "usage": ("obj", {"source": ("enum", ["provider-reported", "derived", "none"]), "readings": ("list", READING, 0, 8)}),
    "cost": ("null_or", READING),
    "delivery": ("null_or", ("enum", ["complete", "partial", "none"])),
    "cumulative": COUNTERS,
    "outputs": ("list", ("obj", {"slot": ID, "sha256": DIG, "media_type": ("str", 1, 40), "size": NAT}), 0, 16),
    "terms": ("null_or", ("obj", {"url": ("str", 1, 300), "plan_tier": ("str", 1, 80), "source": ("const", "owner-declared"),
                                  "declared_on": DATE})),
    "key_label": ("null_or", ID), "broker_version": ("str", 1, 40), "time": TIME, "signature": SIG_ED})


def parse_time(s):
    if not isinstance(s, str) or not RE_TIME.fullmatch(s):
        raise SchemaError("not a time")
    try:
        return calendar.timegm(time.strptime(s, "%Y-%m-%dT%H:%M:%SZ"))
    except ValueError:
        raise SchemaError("not a time") from None


def validate(value, spec, path="$"):
    """Raises SchemaError for any VALUE that does not fit, never another exception."""
    kind = spec[0]

    def fail(msg="invalid"):
        raise SchemaError("%s: %s" % (path, msg))

    if kind == "null_or":
        if value is None:
            return
        return validate(value, spec[1], path)
    if value is None:
        fail("null")
    if kind == "str":
        if not isinstance(value, str) or not spec[1] <= len(value) <= spec[2]:
            fail()
    elif kind == "re":
        if not isinstance(value, str) or not spec[1].fullmatch(value):
            fail()
    elif kind == "time":
        parse_time(value)
    elif kind == "int":
        if isinstance(value, bool) or not isinstance(value, int) or not spec[1] <= value <= spec[2]:
            fail()
    elif kind == "bool":
        if not isinstance(value, bool):
            fail()
    elif kind == "const":
        if type(value) is not type(spec[1]) or value != spec[1]:
            fail()
    elif kind == "enum":
        if not isinstance(value, str) or value not in spec[1]:
            fail()
    elif kind == "list":
        if not isinstance(value, list) or not spec[2] <= len(value) <= spec[3]:
            fail()
        for i, item in enumerate(value):
            validate(item, spec[1], "%s[%d]" % (path, i))
        unique = spec[4] if len(spec) > 4 else None
        if unique is True:
            keys = [C.canonical(x) for x in value]
            if len(set(keys)) != len(keys):
                fail("duplicate items")
        elif isinstance(unique, str):
            keys = [x[unique] for x in value]
            if len(set(keys)) != len(keys):
                fail("duplicate %s" % unique)
    elif kind == "obj":
        if not isinstance(value, dict):
            fail("not an object")
        if set(value) != set(spec[1]):
            fail("members differ")
        for k, s in spec[1].items():
            validate(value[k], s, "%s.%s" % (path, k))
    elif kind == "object":
        if not isinstance(value, dict):
            fail("not an object")
    else:
        raise AssertionError(kind)


def validate_record(record, fmt):
    validate(record, SCHEMAS[fmt])


OWNER_CODES = {"OWNER_RECONCILED", "OWNER_REOPENED", "OWNER_RELEASED"}


def receipt_invariants(r):
    """The rules by kind and status of section 4.7, on a receipt that passed its schema. Raises SchemaError, never another exception."""
    def need(cond, msg):
        if not cond:
            raise SchemaError("receipt invariant: %s" % msg)

    k, st, u = r["kind"], r["status"], r["units"]
    for reading in r["usage"]["readings"] + ([r["cost"]] if r["cost"] is not None else []):
        need(not reading["valid"] or RE_DEC.fullmatch(reading["value"]) is not None, "a valid reading off the decimal grammar")
    ready = any(reading["phase"] == "ready" for reading in r["usage"]["readings"])
    need(ready == (r["usage"]["source"] == "provider-reported"), "usage source provider-reported if and only if a ready-phase reading")
    attempt_fields = ("attempt_id", "intent_id", "request", "packs", "model")
    if k in ("stop", "release"):
        need(all(r[f] is None for f in attempt_fields + ("status", "units", "provider", "cost", "delivery")), "%s carries attempt fields" % k)
        need(r["outputs"] == [] and r["output_slots"] == [] and r["usage"]["source"] == "none", "%s usage" % k)
        if k == "stop":
            need(r["stop_detail"] is not None and r["code"] is not None and r["envelope_state"] == "stopped"
                 and r["owner_record_sha256"] is None and r["code"] not in OWNER_CODES, "stop detail")
        else:
            need(r["stop_detail"] is None and r["code"] == "OWNER_RELEASED" and r["owner_record_sha256"] is not None, "release fields")
        return
    if k == "reconcile" and r["attempt_id"] is None:
        need(all(r[f] is None for f in attempt_fields + ("status", "units", "provider", "cost", "delivery"))
             and r["code"] == "OWNER_REOPENED" and r["owner_record_sha256"] is not None and r["stop_detail"] is None
             and r["outputs"] == [], "reopen-only reconcile")
        return
    need(all(r[f] is not None for f in attempt_fields + ("status", "units")), "attempt fields")
    need(r["stop_detail"] is None, "attempt stop_detail")
    if k == "reconcile":
        need(st == "settled" and u["reserved"] == 0 and r["code"] == "OWNER_RECONCILED" and r["delivery"] is not None
             and r["owner_record_sha256"] is not None, "reconcile units")
        return
    need(r["owner_record_sha256"] is None, "attempt owner record")
    need(r["code"] not in OWNER_CODES and r["code"] != "RECEIPT_CAP_REACHED", "attempt carries an owner or stop-only code")
    if st in ("refused", "unsupported"):
        need(u["reserved"] == 0 and u["settled"] == 0 and u["overrun"] == 0 and r["outputs"] == [] and r["delivery"] is None
             and r["code"] is not None, "refusal units")
        need(r["provider"] is not None or r["usage"]["source"] == "none", "refusal usage")
    elif st == "uncertain":
        need(u["derived"] is not None and u["reserved"] == u["derived"] and u["reserved"] > 0 and u["settled"] == 0
             and r["code"] is not None and r["provider"] is not None, "uncertain units")
        need((r["delivery"] is not None) == (r["code"] == "USAGE_UNREADABLE"), "uncertain delivery")
        need(r["delivery"] is not None or r["outputs"] == [], "uncertain outputs")
    else:
        need(r["provider"] is not None and r["delivery"] is not None and u["reserved"] == 0, "settled fields")


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def wire_sequence(v):
    """An int, not a bool, 1 to 2^53-1; else None."""
    return v if isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= C.MAX_INT else None


def _as_record(data):
    if isinstance(data, (bytes, bytearray)):
        return C.parse_record(data)
    if not isinstance(data, dict):
        raise C.WireError("a record is a JSON object")
    C.check_value(data)
    return data


GATE_DIR_NAME = "render-gate"               # not STATE/render: the renders there are readable to others, and the gate refuses such a directory


def gate_dir(state=None):
    if state is None:
        import paths
        state = paths.state()
    return os.path.join(state, GATE_DIR_NAME)


def _check_private(st, what, code=STATE_UNSAFE):
    if st.st_uid != os.geteuid():
        raise GateError(code, "%s is not the user's" % what)
    if st.st_mode & 0o077:
        raise GateError(code, "%s is open to the group or others (mode %o)" % (what, stat.S_IMODE(st.st_mode)))


def _check_ancestor(st, what):
    """The user's or root's and writable by nobody else, unless root's and sticky (/tmp): there others cannot rename or remove ours."""
    if not stat.S_ISDIR(st.st_mode):
        raise GateError(STATE_UNSAFE, "%s is not a directory" % what)
    if st.st_uid not in (0, os.geteuid()):
        raise GateError(STATE_UNSAFE, "%s belongs to another user" % what)
    if st.st_mode & 0o022 and not (st.st_uid == 0 and st.st_mode & stat.S_ISVTX):
        raise GateError(STATE_UNSAFE, "%s is writable by the group or others (mode %o)" % (what, stat.S_IMODE(st.st_mode)))


_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_MAX_LINKS = 16


def _open_dir_path(path, create):
    """The descriptor of PATH, opened one component at a time without following a link, each parent checked first, so no component can be swapped between the
    check and the use. Only a link that root owns is followed. The last directory is returned unchecked: the caller checks it."""
    if not isinstance(path, str) or not path or "\0" in path:
        raise GateError(STATE_UNSAFE, "the state path is not a path")
    if not os.path.isabs(path):
        path = os.path.join(os.getcwd(), path)
    todo = [p for p in path.split("/") if p not in ("", ".")]
    if ".." in todo:
        raise GateError(STATE_UNSAFE, "%s holds a .. component" % path)
    fd, where, links = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC), "/", 0
    try:
        while todo:
            name = todo.pop(0)
            _check_ancestor(os.fstat(fd), where)
            try:
                nfd = os.open(name, _DIR_FLAGS, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    os.mkdir(name, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
                os.fsync(fd)
                todo.insert(0, name)
                continue
            except OSError as e:
                if e.errno not in (errno.ELOOP, errno.ENOTDIR):
                    raise
                st = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if not stat.S_ISLNK(st.st_mode) or st.st_uid != 0 or links >= _MAX_LINKS:
                    raise GateError(STATE_UNSAFE, "%s is a link or not a directory" % os.path.join(where, name)) from None
                links += 1
                target = os.readlink(name, dir_fd=fd)
                parts = [p for p in target.split("/") if p not in ("", ".")]
                if ".." in parts:
                    raise GateError(STATE_UNSAFE, "%s links through .." % os.path.join(where, name)) from None
                todo[:0] = parts
                if target.startswith("/"):
                    os.close(fd)
                    fd, where = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC), "/"
                continue
            os.close(fd)
            fd, where = nfd, os.path.join(where, name)
        return fd
    except BaseException:
        os.close(fd)
        raise


class _Dir:
    """An open private directory: made with mode 0700, refused when it is a link, not the user's, or open to others. Every file in it is opened relative to it."""

    def __init__(self, path, parent_fd=None, name=None, create=True):
        self.path = path
        self._mutex, self._depth, self._lock_fd = threading.RLock(), 0, None
        if parent_fd is None:
            fd = _open_dir_path(path, create)
        else:
            if create:
                try:
                    os.mkdir(name, 0o700, dir_fd=parent_fd)
                    os.fsync(parent_fd)
                except FileExistsError:
                    pass
            try:
                fd = os.open(name, _DIR_FLAGS, dir_fd=parent_fd)
            except OSError as e:
                if e.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise GateError(STATE_UNSAFE, "%s is a link or not a directory" % path) from None
                raise
        self.fd = fd
        try:
            st = os.fstat(self.fd)
            if not stat.S_ISDIR(st.st_mode):
                raise GateError(STATE_UNSAFE, "%s is not a directory" % path)
            _check_private(st, path)
        except BaseException:
            os.close(self.fd)
            raise

    def sub(self, name, create=True):
        return _Dir(os.path.join(self.path, name), self.fd, name, create)

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def open_file(self, name, flags, mode=0o600, code=STATE_UNSAFE):
        """The descriptor, or None when it does not exist and O_CREAT is not given. No link is followed, and a pipe does not block."""
        try:
            fd = os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, mode, dir_fd=self.fd)
        except FileNotFoundError:
            if flags & os.O_CREAT:
                raise
            return None
        except OSError as e:
            if e.errno == errno.ELOOP:
                raise GateError(code, "%s is a symbolic link" % os.path.join(self.path, name)) from None
            raise
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise GateError(code, "%s is not a regular file" % os.path.join(self.path, name))
            _check_private(st, os.path.join(self.path, name), code)
            if st.st_nlink != 1:
                raise GateError(code, "%s has %d names" % (os.path.join(self.path, name), st.st_nlink))
        except BaseException:
            os.close(fd)
            raise
        return fd

    def read(self, name, code=STATE_UNSAFE, limit=None, too_large=STATE_CORRUPT):
        fd = self.open_file(name, os.O_RDONLY, code=code)
        if fd is None:
            return None
        try:
            return _read_all(fd, limit, too_large)
        finally:
            os.close(fd)

    def write_atomic(self, name, data):
        """A reader sees the old bytes or the new ones, never a part."""
        tmp = ".%s.%d.%s" % (name, os.getpid(), os.urandom(6).hex())
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=self.fd)
        try:
            try:
                os.fchmod(fd, 0o600)
                _write_all(fd, data)
                os.fsync(fd)
            finally:
                os.close(fd)
            os.replace(tmp, name, src_dir_fd=self.fd, dst_dir_fd=self.fd)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp, dir_fd=self.fd)
            raise
        os.fsync(self.fd)

    @contextlib.contextmanager
    def lock(self):
        """flock on a description of its own, so another process (or another _Dir of the same directory) waits; re-entrant for the thread that holds it."""
        with self._mutex:
            if self._depth == 0:
                fd = os.open(".", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC, dir_fd=self.fd)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX)
                except BaseException:
                    os.close(fd)
                    raise
                self._lock_fd = fd
            self._depth += 1
            try:
                yield
            finally:
                self._depth -= 1
                if self._depth == 0:
                    fd, self._lock_fd = self._lock_fd, None
                    os.close(fd)


def _read_all(fd, limit=None, code=STATE_CORRUPT):
    chunks, n = [], 0
    while True:
        b = os.read(fd, 1 << 16)
        if not b:
            return b"".join(chunks)
        n += len(b)
        if limit is not None and n > limit:
            raise GateError(code, "a file is larger than %d bytes" % limit)
        chunks.append(b)


def _write_all(fd, data):
    view = memoryview(data)
    while view:
        n = os.write(fd, view)
        view = view[n:]


_SIG_OK = set()                 # (public key, sha256 of a record's canonical bytes): signatures this process has verified


def _signed_by(record, public):
    try:
        k = (bytes(public), hashlib.sha256(C.canonical(record)).digest())
    except (C.WireError, TypeError):
        return False
    if k in _SIG_OK:
        return True
    if not C.verify_ed(record, public):
        return False
    if len(_SIG_OK) > 1 << 16:
        _SIG_OK.clear()
    _SIG_OK.add(k)
    return True


KEY_NAME = "gate_ed25519"
KEY_COMMENT = "qargi-render-gate"


class GateKey:
    """The seed stays inside: it is never printed, returned, pickled or named in an error."""
    __slots__ = ("_seed", "public", "key_id")

    def __init__(self, seed):
        C.selftest()
        object.__setattr__(self, "_seed", bytes(seed))
        object.__setattr__(self, "public", C.ed25519_public(self._seed))
        object.__setattr__(self, "key_id", C.key_id(self.public))

    def __setattr__(self, name, value):
        raise AttributeError("a gate key does not change")

    def __repr__(self):
        return "GateKey(%s)" % self.key_id

    def __reduce__(self):
        raise TypeError("a gate key is not serialised")

    @classmethod
    def from_seed(cls, seed):
        return cls(C._seed_bytes(seed))

    @classmethod
    def load_or_create(cls, state=None):
        """An unsafe key file is refused (GATE_KEY_UNSAFE) before it is read. The directory's lock is held, so two processes that start at once get the same key and
        neither sees the second name the file has while it is made."""
        with _Dir(gate_dir(state)) as d, d.lock():
            data = d.read(KEY_NAME, code=GATE_KEY_UNSAFE, limit=4096, too_large=GATE_KEY_INVALID)
            if data is None:
                data = cls._create(d)
            try:
                return cls(C.openssh_private_seed(data.decode("ascii")))
            except (ValueError, UnicodeDecodeError):
                raise GateError(GATE_KEY_INVALID, "%s does not hold one unencrypted Ed25519 key"
                                % os.path.join(d.path, KEY_NAME)) from None

    @staticmethod
    def _create(d):
        """Under D's lock. Linked to its name, never over another file, then read back through the checks."""
        data = C.openssh_private_key(os.urandom(32), KEY_COMMENT).encode("ascii")
        tmp = ".%s.%d.%s" % (KEY_NAME, os.getpid(), os.urandom(6).hex())
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=d.fd)
        try:
            try:
                os.fchmod(fd, 0o600)
                _write_all(fd, data)
                os.fsync(fd)
            finally:
                os.close(fd)
            with contextlib.suppress(FileExistsError):
                os.link(tmp, KEY_NAME, src_dir_fd=d.fd, dst_dir_fd=d.fd, follow_symlinks=False)
        finally:
            with contextlib.suppress(OSError):
                os.unlink(tmp, dir_fd=d.fd)
        os.fsync(d.fd)
        data = d.read(KEY_NAME, code=GATE_KEY_UNSAFE, limit=4096, too_large=GATE_KEY_INVALID)
        if data is None:
            raise GateError(GATE_KEY_INVALID, "the key file vanished while it was made")
        return data

    def public_line(self):
        return C.ssh_public_line(self.public, KEY_COMMENT)

    def envelope_member(self):
        return {"alg": "ed25519", "key_id": self.key_id, "public": base64.b64encode(self.public).decode()}

    def sign(self, record):
        return C.sign_ed(record, self._seed)


def check_pin(pin, what="owner pin"):
    if not (isinstance(pin, dict) and isinstance(pin.get("principal"), str) and pin["principal"]
            and isinstance(pin.get("key_id"), str) and RE_KEYID.fullmatch(pin["key_id"])):
        raise ValueError("the %s is {\"principal\", \"key_id\"}" % what)


def verify_envelope(data, owner_pin, gate_key, broker_key_id=None):
    """The verified envelope, or GateError: MALFORMED, the owner signature's code, GATE_KEY_MISMATCH or BROKER_MISMATCH."""
    check_pin(owner_pin)
    try:
        record = _as_record(data)
        validate_record(record, "render-envelope/1")
    except (C.WireError, SchemaError) as e:
        raise GateError("MALFORMED", str(e)) from None
    code = C.owner_check(record, owner_pin, "render-envelope")
    if code:
        raise GateError(code, "the owner signature of the envelope")
    named = record["gate_key"]
    try:
        public = C.b64decode_strict(named["public"])
    except ValueError:
        public = None
    if named["key_id"] != gate_key.key_id or public != gate_key.public:
        raise GateError("GATE_KEY_MISMATCH", "the envelope names gate key %s, this gate's key is %s" % (named["key_id"], gate_key.key_id))
    if broker_key_id is not None and record["broker_key_id"] != broker_key_id:
        raise GateError("BROKER_MISMATCH", "the envelope names broker key %s" % record["broker_key_id"])
    return record


def envelope_ref(envelope):
    return {"id": envelope["id"], "sha256": C.record_digest(envelope)}


def _signed(key, record, fmt):
    record = dict(record, signature={"alg": "ed25519", "key_id": key.key_id, "value": ""})
    try:
        C.check_value(record)
        validate_record(record, fmt)
    except (C.WireError, SchemaError) as e:
        raise GateError("MALFORMED", "the %s the gate would sign: %s" % (fmt, e)) from None
    return key.sign(record)


def build_launch(key, envelope, *, attempt_id, intent_id, operation, endpoint, body, worst_case_units, output_slots, medium,
                 prior_receipt=None, issued_at=None):
    """A signed render-launch/1. BODY is a JSON object. The endpoint must be https and one of the envelope's submit hosts (HOST_NOT_ALLOWED)."""
    if not isinstance(body, dict):
        raise GateError("MALFORMED", "a launch body is a JSON object")
    origin = endpoint.get("origin") if isinstance(endpoint, dict) else None
    if not isinstance(origin, str) or not origin.startswith("https://") or origin[len("https://"):] not in envelope["hosts"]["submit"]:
        raise GateError("HOST_NOT_ALLOWED", "the endpoint's origin is not https to a submit host of the envelope")
    try:
        sha = C.body_digest(body)
    except C.WireError as e:
        raise GateError("MALFORMED", "the launch body: %s" % e) from None
    gen = envelope["generator"]
    return _signed(key, {
        "format": "render-launch/1", "attempt_id": attempt_id, "intent_id": intent_id, "envelope": envelope_ref(envelope),
        "generator": {"pack": gen["pack"], "pack_sha256": gen["pack_sha256"], "model": gen["model"]},
        "operation": operation, "endpoint": endpoint,
        "request": {"media_type": "application/json", "body": body, "sha256": sha},
        "declared": {"unit": envelope["unit"], "worst_case_units": worst_case_units},
        "output_slots": output_slots, "medium": medium, "prior_receipt": prior_receipt,
        "issued_at": issued_at or now()}, "render-launch/1")


def build_status(key, ref, attempt_id, known_head, issued_at=None):
    return _signed(key, {"format": "render-status/1", "envelope": ref, "attempt_id": attempt_id, "known_head": known_head,
                         "issued_at": issued_at or now()}, "render-status/1")


def build_receipts(key, ref, from_sequence, issued_at=None):
    return _signed(key, {"format": "render-receipts/1", "envelope": ref, "from_sequence": from_sequence,
                         "issued_at": issued_at or now()}, "render-receipts/1")


def build_output(key, ref, attempt_id, slot, issued_at=None):
    return _signed(key, {"format": "render-output/1", "envelope": ref, "attempt_id": attempt_id, "slot": slot,
                         "issued_at": issued_at or now()}, "render-output/1")


def build_stop(key, ref, code, at_sequence=None, evidence_sha256=None, issued_at=None):
    """AT_SEQUENCE is kept only when it is a valid positive wire integer, else null: it may come from a record the broker got wrong."""
    return _signed(key, {"format": "render-stop/1", "envelope": ref, "code": code, "at_sequence": wire_sequence(at_sequence),
                         "evidence_sha256": evidence_sha256, "issued_at": issued_at or now()}, "render-stop/1")


JOURNAL_NAME = "journal.jsonl"
JOURNAL_HEAD_NAME = "journal.head"
JOURNAL_FORMAT = "qargi-render-journal/2"
JOURNAL_HEAD_FORMAT = "qargi-render-journal-head/1"
JOURNAL_LIMIT = 64 << 20
JOURNAL_ENTRY = ("obj", {"attempt_id": ID, "intent_id": ID, "launch_sha256": DIG, "request_sha256": DIG, "generator_sha256": DIG,
                         "envelope": ENV_REF, "launch": ("object",)})
JOURNAL_KINDS = {
    "launch": JOURNAL_ENTRY,                                                    # journaled before it is first sent
    "stop": ("obj", {"record": ("object",), "head": ("null_or", POS)}),         # a stop the gate raised, and the held head when it was raised
    "ack": ("obj", {"stop": POS, "receipt": HEADV}),                            # the broker's receipt that acknowledged stop line STOP
    "head": HEADV,
    "gap": ("obj", {"pins": ("list", HEADV, 1, 128)}),                          # signed receipts seen beyond a gap not yet filled
}
JOURNAL_LINE = ("obj", {"format": ("const", JOURNAL_FORMAT), "seq": POS, "prev": ("null_or", DIG),
                        "kind": ("enum", sorted(JOURNAL_KINDS)), "entry": ("object",)})
JOURNAL_HEAD = ("obj", {"format": ("const", JOURNAL_HEAD_FORMAT), "envelope": ENV_REF, "count": NAT, "head": ("null_or", DIG)})


def _journal_entry(launch):
    return {"attempt_id": launch["attempt_id"], "intent_id": launch["intent_id"], "launch_sha256": C.record_digest(launch),
            "request_sha256": launch["request"]["sha256"], "generator_sha256": launch["generator"]["pack_sha256"],
            "envelope": launch["envelope"], "launch": launch}


def _journal_mismatch(r, j):
    """True when receipt R disagrees with the journal entry J of its attempt, or there is none (section 12, step 5)."""
    return (not isinstance(j, dict) or r["request"]["launch_sha256"] != j.get("launch_sha256")
            or r["request"]["declared_sha256"] != j.get("request_sha256") or r["intent_id"] != j.get("intent_id")
            or r["packs"]["generator"]["sha256"] != j.get("generator_sha256"))


class JournalView:
    """A journal read whole and checked. Lines after COUNT were written but are not known to be durable. STOPS are the unacknowledged ones, in order."""

    def __init__(self):
        self.lines, self.digests, self.count, self.entries, self.stops, self.pins = [], [], 0, {}, [], {}


class Journal:
    """The append-only journal of one envelope. A line is fsynced before journal.head counts it, and no launch beyond the count is sent. A failed write or fsync of a line refuses
    every further use of this Gate (STATE_UNSYNCED): Linux may report a failed fsync once and then call the pages clean, so a retry cannot trust what it reads
    back. Reading checks every line, chain link and signature; any failure refuses the whole journal (JOURNAL_CORRUPT)."""

    def __init__(self, envdir, ref, gate_public):
        self.dir, self.ref, self.gate_public = envdir, ref, gate_public
        self.unsynced = False

    def _guard(self):
        if self.unsynced:
            raise GateError(STATE_UNSYNCED, "a journal write of this envelope could not be made durable; open the gate again")

    def _corrupt(self, text):
        return GateError(JOURNAL_CORRUPT, "%s: %s" % (os.path.join(self.dir.path, JOURNAL_NAME), text))

    def _parse(self, data):
        if data and not data.endswith(b"\n"):
            raise self._corrupt("the last line is torn")
        view, prev, stops = JournalView(), None, {}
        for n, raw in enumerate(data.split(b"\n")[:-1] if data else [], 1):
            try:
                rec = C.parse_record(raw)
                if C.canonical(rec) != raw:
                    raise SchemaError("a line not in canonical form")
                validate(rec, JOURNAL_LINE)
                kind, e = rec["kind"], rec["entry"]
                validate(e, JOURNAL_KINDS[kind])
                if kind == "launch":
                    validate_record(e["launch"], "render-launch/1")
                elif kind == "stop":
                    validate_record(e["record"], "render-stop/1")
            except (C.WireError, SchemaError) as ex:
                raise self._corrupt("line %d: %s" % (n, ex)) from None
            if rec["seq"] != n or rec["prev"] != prev:
                raise self._corrupt("line %d does not follow the line before" % n)
            if kind == "launch":
                if e != _journal_entry(e["launch"]) or e["envelope"] != self.ref:
                    raise self._corrupt("line %d does not match its launch or the envelope" % n)
                if not _signed_by(e["launch"], self.gate_public):
                    raise self._corrupt("line %d: the launch's gate signature does not verify" % n)
                if e["attempt_id"] in view.entries:
                    raise self._corrupt("line %d journals attempt %s again" % (n, e["attempt_id"]))
                view.entries[e["attempt_id"]] = e
            elif kind == "stop":
                if e["record"]["envelope"] != self.ref or not _signed_by(e["record"], self.gate_public):
                    raise self._corrupt("line %d: the stop is not this gate's for this envelope" % n)
                stops[n] = {"seq": n, "record": e["record"], "head": e["head"]}
            elif kind == "ack":
                if e["stop"] not in stops:
                    raise self._corrupt("line %d acknowledges no outstanding stop" % n)
                del stops[e["stop"]]
            else:
                for pin in (e["pins"] if kind == "gap" else [e]):
                    if view.pins.setdefault(pin["sequence"], pin["sha256"]) != pin["sha256"]:
                        raise self._corrupt("line %d pins sequence %d to another receipt" % (n, pin["sequence"]))
            view.lines.append(rec)
            prev = C.record_digest(rec)
            view.digests.append(prev)
        view.stops = [stops[k] for k in sorted(stops)]
        return view

    def _commitment(self):
        data = self.dir.read(JOURNAL_HEAD_NAME, limit=4096, too_large=JOURNAL_CORRUPT)
        if data is None:
            raise GateError(JOURNAL_CORRUPT, "%s is missing" % os.path.join(self.dir.path, JOURNAL_HEAD_NAME))
        try:
            rec = C.parse_record(data)
            if C.canonical(rec) != data:
                raise SchemaError("not in canonical form")
            validate(rec, JOURNAL_HEAD)
            if rec["envelope"] != self.ref or (rec["count"] == 0) != (rec["head"] is None):
                raise SchemaError("another envelope, or a count and a head that disagree")
        except (C.WireError, SchemaError) as e:
            raise GateError(JOURNAL_CORRUPT, "%s: %s" % (os.path.join(self.dir.path, JOURNAL_HEAD_NAME), e)) from None
        return rec["count"], rec["head"]

    def _check(self, view, count, head, present):
        if count and not present:
            raise self._corrupt("missing, while %d lines are committed" % count)
        if len(view.lines) < count:
            raise self._corrupt("%d lines, %d committed: lines were lost" % (len(view.lines), count))
        if count and view.digests[count - 1] != head:
            raise self._corrupt("line %d is not the committed one" % count)
        view.count = count
        return view

    def _write_head(self, count, head):
        self.dir.write_atomic(JOURNAL_HEAD_NAME, C.canonical({"format": JOURNAL_HEAD_FORMAT, "envelope": self.ref, "count": count,
                                                               "head": head}))

    def initialise(self):
        self._write_head(0, None)

    def read(self):
        self._guard()
        with self.dir.lock():
            self._guard()
            count, head = self._commitment()
            data = self.dir.read(JOURNAL_NAME, limit=JOURNAL_LIMIT, too_large=JOURNAL_CORRUPT)
            return self._check(self._parse(data or b""), count, head, data is not None)

    def entries(self):
        return self.read().entries

    def append(self, kind, entry):
        """Appends one line durably and commits it. Returns the line."""
        self._guard()
        with self.dir.lock():
            self._guard()
            count, head = self._commitment()
            fd = self.dir.open_file(JOURNAL_NAME, os.O_RDWR | os.O_APPEND)
            present = fd is not None
            if not present:
                if count:
                    raise self._corrupt("missing, while %d lines are committed" % count)
                fd = self.dir.open_file(JOURNAL_NAME, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_EXCL)
            try:
                data = _read_all(fd, JOURNAL_LIMIT, JOURNAL_CORRUPT)
                view = self._check(self._parse(data), count, head, True)
                rec = {"format": JOURNAL_FORMAT, "seq": len(view.lines) + 1, "prev": view.digests[-1] if view.digests else None,
                       "kind": kind, "entry": entry}
                try:
                    validate(rec, JOURNAL_LINE)
                    validate(entry, JOURNAL_KINDS[kind])
                except SchemaError as e:
                    raise GateError("MALFORMED", "a journal %s line: %s" % (kind, e)) from None
                line = C.canonical(rec) + b"\n"
                try:
                    _write_all(fd, line)
                    os.fsync(fd)
                except BaseException as e:
                    self.unsynced = True
                    with contextlib.suppress(OSError):
                        os.ftruncate(fd, len(data))
                        os.fsync(fd)
                    raise GateError(STATE_UNSYNCED, "the journal line could not be made durable (%s)" % type(e).__name__) from e
            finally:
                os.close(fd)
            self._sync_dir()
            self._write_head(rec["seq"], C.record_digest(rec))
            return rec

    def _sync_dir(self):
        try:
            os.fsync(self.dir.fd)
        except OSError as e:
            self.unsynced = True
            raise GateError(STATE_UNSYNCED, "the envelope directory could not be made durable") from e

    def commit(self):
        """fsyncs the file and the directory again before it counts the lines a crash left."""
        self._guard()
        with self.dir.lock():
            view = self.read()
            if len(view.lines) == view.count:
                return
            fd = self.dir.open_file(JOURNAL_NAME, os.O_RDONLY)
            if fd is None:
                raise self._corrupt("missing")
            try:
                os.fsync(fd)
            except OSError as e:
                self.unsynced = True
                raise GateError(STATE_UNSYNCED, "the journal could not be made durable") from e
            finally:
                os.close(fd)
            self._sync_dir()
            self._write_head(len(view.lines), view.digests[-1])

    def record(self, launch):
        """The entry of LAUNCH, durable. The same launch again is the entry already there; another for the same attempt is refused (JOURNAL_CONFLICT)."""
        try:
            validate_record(launch, "render-launch/1")
        except SchemaError as e:
            raise GateError("MALFORMED", str(e)) from None
        if launch["envelope"] != self.ref:
            raise GateError("ENVELOPE_DIGEST_MISMATCH", "the launch names another envelope")
        if not _signed_by(launch, self.gate_public):
            raise GateError("MALFORMED", "the launch is not signed by this gate's key")
        entry = _journal_entry(launch)
        with self.dir.lock():
            old = self.read().entries.get(entry["attempt_id"])
            if old is not None:
                if old["launch_sha256"] != entry["launch_sha256"]:
                    raise GateError(JOURNAL_CONFLICT, "attempt %s is journaled with another launch" % entry["attempt_id"])
                self.commit()
                return old
            self.append("launch", entry)
        return entry


HISTORY_PAGE = 100
MAX_PAGES = 64                  # 4,096 receipts per envelope (section 9) in pages of 100 is 41 pages
MAX_OUTPUT_BYTES = 256 << 20    # the output budget of one envelope (section 9): no slot is larger


class _Malformed(Exception):
    pass


def _check_history_page(answer):
    """(receipts, next_sequence), or _Malformed: every sequence must be an integer before anything uses it for ordering."""
    if not isinstance(answer, dict) or answer.get("answer") != "history":
        raise _Malformed("not a history page")
    if "history" not in answer or "next_sequence" not in answer:
        raise _Malformed("a history page without its receipts or its next_sequence")
    entries, nxt = answer["history"], answer["next_sequence"]
    if not isinstance(entries, list) or len(entries) > HISTORY_PAGE:
        raise _Malformed("the page's receipts are not a list of at most %d" % HISTORY_PAGE)
    for h in entries:
        if not isinstance(h, dict) or not _is_int(h.get("sequence")):
            raise _Malformed("a history entry without an integer sequence")
    if nxt is not None and wire_sequence(nxt) is None:
        raise _Malformed("next_sequence is not a positive integer")
    return entries, nxt


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _needs_history(stream, held):
    """True when a receipt lies beyond the next sequence. STREAM holds only receipts that passed steps 1 to 3, so the broker signed every sequence here."""
    top = max(held) if held else 0
    for r in stream:
        s = r["sequence"]
        if s <= top:
            continue
        if s != top + 1:
            return True
        top = s
    return False


def _b64_length(size):
    return 4 * ((size + 2) // 3)


def verify_receipts(*, broker_public, envelope, journal, held, stream, history=None, delivered=(), known=None, want=None):
    """The checks of section 12, in their order; the first failure decides the code: 1 signature, 2 schema, 3 envelope, 4 sequence (gaps filled from HISTORY),
    5 journal, 6 delivered bytes. HELD is updated in place. A receipt that fails steps 1 to 3 is never taken, and a history that is malformed
    or cannot be read whole never replaces the code of a failing live receipt. KNOWN pins sequences to digests; WANT is a sequence that HELD
    must reach. Verdict: ok, stopped-by-broker, stop (send render-stop/1), or pending (the broker cannot be reached: nothing of STREAM is taken). Never raises on what the broker sent."""
    return _verify(broker_public=broker_public, envelope=envelope, journal=journal, held=held, stream=stream, history=history,
                   delivered=delivered, known=known, want=want)[0]


def _verify(*, broker_public, envelope, journal, held, stream, history, delivered, known, want):
    """verify_receipts, and the pins {"sequence", "sha256"} of the live receipts that passed steps 1 to 3."""
    known = known or {}
    seen = []

    def top():
        return max(held) if held else 0

    def result(verdict, code=None, at=None):
        return ({"verdict": verdict, "code": code, "at_sequence": wire_sequence(at), "head": max(held) if held else None,
                 "send_stop": verdict == "stop"}, seen)

    def checked(r):
        """Steps 1 to 3, with no I/O."""
        if not isinstance(r, dict):
            return "RECEIPT_MALFORMED"
        try:
            C.check_value(r)                                            # a value off the wire rules has no canonical bytes to verify
            if not _signed_by(r, broker_public):
                return "RECEIPT_BAD_SIGNATURE"
            validate_record(r, "render-receipt/1")
            receipt_invariants(r)
        except (SchemaError, C.WireError, KeyError, TypeError, AttributeError, ValueError):
            return "RECEIPT_MALFORMED"
        if r["envelope"] != envelope:
            return "ENVELOPE_DIGEST_MISMATCH"
        return None

    def take(r):
        """Steps 1 to 5; None when R is held."""
        why = checked(r)
        if why:
            return why
        s, digest = r["sequence"], C.record_digest(r)
        if s in held:
            if C.record_digest(held[s]) != digest:
                return "RECEIPT_FORK"
        else:
            if s != top() + 1:
                return "GAP"
            if r["previous_sha256"] != (C.record_digest(held[s - 1]) if s > 1 else None):
                return "RECEIPT_FORK"
            if known.get(s, digest) != digest:
                return "RECEIPT_FORK"
        if r["attempt_id"] is not None and _journal_mismatch(r, journal.get(r["attempt_id"])):
            return "INTENT_MISMATCH"
        held[s] = r
        return None

    if not isinstance(stream, list):
        return result("stop", "RECEIPT_MALFORMED")
    bad = None
    for i, r in enumerate(stream):
        why = checked(r)
        if why:
            bad = (i, why, r.get("sequence") if isinstance(r, dict) else None)
            break
        seen.append({"sequence": r["sequence"], "sha256": C.record_digest(r)})
    live = stream[:bad[0]] if bad else stream

    def unless_bad(res):
        return result("stop", bad[1], bad[2]) if bad else res

    pages, whole = None, False
    if _needs_history(live, held) or (want is not None and want > top()):
        pages = []
        if history is not None:
            frm = top() + 1
            for _ in range(MAX_PAGES):
                try:
                    answer = history(frm)
                except BrokerUnreachable:
                    return unless_bad(result("pending"))
                if isinstance(answer, dict) and answer.get("answer") == "error":
                    if answer.get("code") == "BROKER_DOWN":
                        return unless_bad(result("pending"))
                    pages = []                                          # no complete history: none of it is used, a gap stays a gap
                    break
                try:
                    entries, nxt = _check_history_page(answer)
                except _Malformed:
                    return unless_bad(result("stop", "RECEIPT_MALFORMED"))
                pages.extend(entries)
                if nxt is None:
                    whole = True
                    break
                if nxt <= frm:
                    return unless_bad(result("stop", "RECEIPT_MALFORMED"))
                frm = nxt
            else:
                return unless_bad(result("stop", "RECEIPT_MALFORMED"))  # more pages than an envelope can hold
        pages.sort(key=lambda h: h["sequence"])
    used = False

    def take_pages():
        for h in pages or ():
            why = take(h)
            if why:
                return result("stop", "RECEIPT_SEQUENCE_GAP" if why == "GAP" else why, h.get("sequence"))
        return None

    for r in live:
        why = take(r)
        if why == "GAP" and not used:
            used = True
            stopped = take_pages()
            if stopped:
                return stopped
            why = take(r)
        if why == "GAP":
            gap = result("stop", "RECEIPT_SEQUENCE_GAP", r.get("sequence"))
            return gap if whole else unless_bad(gap)
        if why:
            return result("stop", why, r.get("sequence"))
    if pages and not used:
        stopped = take_pages()
        if stopped:
            return stopped
    if bad:
        return result("stop", bad[1], bad[2])
    if want is not None and top() < want:
        return result("stop", "RECEIPT_SEQUENCE_GAP", want)
    for d in delivered:
        try:
            text = d["body_b64"]
            ours = [held[s] for s in sorted(held) if held[s]["attempt_id"] == d["attempt_id"]]
            outs = [o for o in (ours[-1]["outputs"] if ours else []) if o["slot"] == d["slot"]]
        except (KeyError, TypeError):
            return result("stop", "OUTPUT_MISMATCH")
        if not outs or outs[0]["size"] > MAX_OUTPUT_BYTES or not isinstance(text, str) or len(text) != _b64_length(outs[0]["size"]):
            return result("stop", "OUTPUT_MISMATCH")                    # bounded by the signed size before anything is decoded
        try:
            data = C.b64decode_strict(text)
        except ValueError:
            return result("stop", "OUTPUT_MISMATCH")
        if outs[0]["sha256"] != C.bytes_digest(data) or outs[0]["size"] != len(data):
            return result("stop", "OUTPUT_MISMATCH")
    if held and held[max(held)]["envelope_state"] == "stopped":
        return result("stopped-by-broker")
    return result("ok")


HELD_NAME = "held.json"
HELD_FORMAT = "qargi-render-held/2"
STATE_LIMIT = 64 << 20          # 4,096 receipts of a few kilobytes each
STATE_NODES = 1 << 23


class HeldChain:
    """The receipts verified so far for one envelope. The file is made, empty, with the directory: a missing one is a loss (STATE_CORRUPT), never a new envelope."""

    def __init__(self, envdir, ref, broker_public):
        self.dir, self.ref, self.broker_public = envdir, ref, broker_public
        self.broker_key_id = C.key_id(broker_public)

    def load(self):
        where = os.path.join(self.dir.path, HELD_NAME)
        data = self.dir.read(HELD_NAME, limit=STATE_LIMIT, too_large=STATE_CORRUPT)
        if data is None:
            raise GateError(STATE_CORRUPT, "%s is missing" % where)
        try:
            rec = C.parse_wire(data, STATE_LIMIT, STATE_NODES)
            if not isinstance(rec, dict) or C.canonical(rec) != data:
                raise SchemaError("not a canonical object")
            validate(rec, ("obj", {"format": ("const", HELD_FORMAT), "envelope": ENV_REF, "broker_key_id": KEYID,
                                   "receipts": ("list", ("object",), 0, C.MAX_INT)}))
            if rec["envelope"] != self.ref or rec["broker_key_id"] != self.broker_key_id:
                raise SchemaError("another envelope or broker key")
            held = {}
            for i, r in enumerate(rec["receipts"], 1):
                validate_record(r, "render-receipt/1")
                receipt_invariants(r)
                if r["sequence"] != i or r["envelope"] != self.ref:
                    raise SchemaError("receipt %d is out of place" % i)
                if r["previous_sha256"] != (C.record_digest(held[i - 1]) if i > 1 else None):
                    raise SchemaError("receipt %d does not link to the one before" % i)
                if not _signed_by(r, self.broker_public):
                    raise SchemaError("receipt %d's signature does not verify" % i)
                held[i] = r
        except (C.WireError, SchemaError) as e:
            raise GateError(STATE_CORRUPT, "%s: %s" % (where, e)) from None
        return held

    def save(self, held):
        rec = {"format": HELD_FORMAT, "envelope": self.ref, "broker_key_id": self.broker_key_id,
               "receipts": [held[s] for s in sorted(held)]}
        self.dir.write_atomic(HELD_NAME, C.canonical(rec))


class _View:
    """CATCH_UP: the highest sequence the journal pins that the held chain has not reached, or None."""
    __slots__ = ("journal", "held", "catch_up")

    def __init__(self, journal, held, catch_up):
        self.journal, self.held, self.catch_up = journal, held, catch_up


def _remove_dir(parent, name):
    with contextlib.suppress(OSError):
        fd = os.open(name, _DIR_FLAGS, dir_fd=parent.fd)
        try:
            for n in os.listdir(fd):
                with contextlib.suppress(OSError):
                    os.unlink(n, dir_fd=fd)
        finally:
            os.close(fd)
        os.rmdir(name, dir_fd=parent.fd)


class Gate:
    """The gate for one owner-signed envelope and one broker. A method that asks the broker holds the envelope's lock through the request,
    the reply and its checks. When a check fails, the stop is journaled, then sent, then OwnerAlert raised. The state directory is renamed into place whole, so one that exists has its journal.head and held.json."""

    def __init__(self, key, envelope, broker_key, broker, state=None):
        """ENVELOPE: a record verify_envelope accepted. BROKER_KEY: {"key_id", "public"} (base64), which the envelope must name."""
        public = C.b64decode_strict(broker_key["public"])
        if len(public) != 32 or C.key_id(public) != broker_key["key_id"]:
            raise ValueError("the pinned broker key's id is not its fingerprint")
        if not C.ed25519_public_ok(public):
            raise ValueError("the pinned broker key is not a usable Ed25519 key (not canonically encoded, or of small order)")
        if envelope["broker_key_id"] != broker_key["key_id"]:
            raise GateError("BROKER_MISMATCH", "the envelope names another broker key")
        self.key, self.envelope, self.broker = key, envelope, broker
        self.ref = envelope_ref(envelope)
        self.broker_public = public
        with _Dir(gate_dir(state)) as root, root.sub("envelopes") as envelopes:
            self.dir = self._envelope_dir(envelopes, self.ref["sha256"][len("sha256:"):])
        self.journal = Journal(self.dir, self.ref, key.public)
        self.held = HeldChain(self.dir, self.ref, public)

    def _envelope_dir(self, envelopes, name):
        try:
            return envelopes.sub(name, create=False)
        except FileNotFoundError:
            pass
        tmp = ".new-%s.%d.%s" % (name[:16], os.getpid(), os.urandom(6).hex())
        try:
            with envelopes.sub(tmp) as d:
                Journal(d, self.ref, self.key.public).initialise()
                HeldChain(d, self.ref, self.broker_public).save({})
                os.fsync(d.fd)
            try:
                os.rename(tmp, name, src_dir_fd=envelopes.fd, dst_dir_fd=envelopes.fd)
            except OSError as e:
                if e.errno not in (errno.EEXIST, errno.ENOTEMPTY):
                    raise                                               # else another process made it first: use theirs
            os.fsync(envelopes.fd)
        finally:
            _remove_dir(envelopes, tmp)
        return envelopes.sub(name, create=False)

    @classmethod
    def open(cls, key, envelope_data, owner_pin, broker_key, broker, state=None):
        envelope = verify_envelope(envelope_data, owner_pin, key, broker_key_id=broker_key["key_id"])
        return cls(key, envelope, broker_key, broker, state)

    def close(self):
        self.dir.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _load(self):
        with self.dir.lock():
            jv = self.journal.read()
            held = self.held.load()
            where = os.path.join(self.dir.path, HELD_NAME)
            for s, r in held.items():
                if r["attempt_id"] is not None and _journal_mismatch(r, jv.entries.get(r["attempt_id"])):
                    raise GateError(STATE_CORRUPT, "%s: receipt %d names an attempt the journal does not hold as it says" % (where, s))
            for s, digest in jv.pins.items():
                if s in held and C.record_digest(held[s]) != digest:
                    raise GateError(STATE_CORRUPT, "%s: receipt %d is not the one the journal pins" % (where, s))
            outstanding = [s for s in jv.pins if s not in held]
            return _View(jv, held, max(outstanding) if outstanding else None)

    @staticmethod
    def _head(held):
        return {"sequence": max(held), "sha256": C.record_digest(held[max(held)])} if held else None

    def state(self):
        """{"head", "envelope_state", "qargi_stop": the first stop not yet acknowledged, "catch_up": the sequence the held chain must still reach}, None where absent;
        envelope_state is "open" without receipts."""
        v = self._load()
        stop = v.journal.stops[0] if v.journal.stops else None
        return {"head": self._head(v.held), "envelope_state": v.held[max(v.held)]["envelope_state"] if v.held else "open",
                "qargi_stop": None if stop is None else {"code": stop["record"]["code"], "at_sequence": stop["record"]["at_sequence"],
                                                         "head": stop["head"]},
                "catch_up": v.catch_up}

    @staticmethod
    def _may_send(v):
        if v.journal.stops:
            raise GateError(LAUNCH_REFUSED, "the gate's stop %s is not yet acknowledged by the broker" % v.journal.stops[0]["record"]["code"])
        if v.catch_up is not None:
            raise GateError(CATCH_UP_REQUIRED, "receipts up to %d are not yet caught up from the history" % v.catch_up)
        if v.held and v.held[max(v.held)]["envelope_state"] == "stopped":
            raise GateError("ENVELOPE_STOPPED", "the latest verified receipt has the envelope stopped")

    def launch(self, *, attempt_id, intent_id, operation, endpoint, body, worst_case_units, output_slots, medium, issued_at=None):
        """{"decision", "launch", "answer"}. Journaled before it is sent: an unreachable broker (answer None) leaves it to be retransmitted unchanged. Refused with
        LAUNCH_REFUSED, CATCH_UP_REQUIRED or ENVELOPE_STOPPED; a failed check raises OwnerAlert."""
        with self.dir.lock():
            v = self._load()
            self._may_send(v)
            record = build_launch(self.key, self.envelope, attempt_id=attempt_id, intent_id=intent_id, operation=operation,
                                  endpoint=endpoint, body=body, worst_case_units=worst_case_units, output_slots=output_slots,
                                  medium=medium, prior_receipt=self._head(v.held), issued_at=issued_at)
            self.journal.record(record)
            return self._dispatch(record)

    def retransmit(self, attempt_id):
        """The same record byte for byte, under the same refusals as launch; a line not yet committed is made durable first."""
        with self.dir.lock():
            v = self._load()
            entry = v.journal.entries.get(attempt_id)
            if entry is None:
                raise GateError("ATTEMPT_UNKNOWN", "attempt %s is not journaled" % attempt_id)
            self._may_send(v)
            self.journal.commit()
            return self._dispatch(entry["launch"])

    def _dispatch(self, record):
        try:
            answer = self.broker.launch(record)
        except BrokerUnreachable:
            return {"decision": gate_rule(False), "launch": record, "answer": None}
        return {"decision": gate_rule(True), "launch": record, "answer": self._checked(answer)}

    def _checked(self, answer):
        """The receipts that passed and the verdict; of the rest only answer, code and next_sequence are passed on, which nothing signs."""
        stream = answer.get("receipts", []) if isinstance(answer, dict) else None
        verdict = self._audit(stream)
        self._alert_if_stop(verdict)
        out = {k: answer[k] for k in ("answer", "code", "next_sequence") if k in answer}
        out["receipts"] = [] if verdict["verdict"] == "pending" else list(stream)
        out["verdict"] = verdict
        return out

    def status(self, attempt_id, issued_at=None):
        with self.dir.lock():
            v = self._load()
            return self._checked(self.broker.status(build_status(self.key, self.ref, attempt_id, self._head(v.held), issued_at)))

    @staticmethod
    def _published(held, attempt_id, slot):
        ours = [held[s] for s in sorted(held) if held[s]["attempt_id"] == attempt_id]
        outs = [o for o in (ours[-1]["outputs"] if ours else []) if o["slot"] == slot]
        return outs[0] if outs else None

    def output(self, attempt_id, slot, issued_at=None):
        """{"answer", "output" (the receipt's metadata, never the broker's), "body", "verdict"}, released only when the bytes match the signed receipt; else OwnerAlert.
        An unsigned error of the broker is {"answer": "error", "code"}."""
        with self.dir.lock():
            v = self._load()
            if v.catch_up is not None:
                raise GateError(CATCH_UP_REQUIRED, "receipts up to %d are not yet caught up from the history" % v.catch_up)
            if self._published(v.held, attempt_id, slot) is None:
                raise GateError("OUTPUT_UNKNOWN", "no verified receipt of attempt %s publishes slot %s" % (attempt_id, slot))
            answer = self.broker.output(build_output(self.key, self.ref, attempt_id, slot, issued_at))
            if isinstance(answer, dict) and answer.get("answer") == "error":
                return {"answer": "error", "code": answer.get("code") if isinstance(answer.get("code"), str) else None}
            if isinstance(answer, dict) and "receipts" in answer and self._checked(answer)["verdict"]["verdict"] == "pending":
                raise GateError(CATCH_UP_REQUIRED, "the output's receipts left a gap the history cannot fill now")
            out = answer.get("output") if isinstance(answer, dict) and answer.get("answer") == "output" else None
            text = out.get("body_b64") if isinstance(out, dict) and out.get("slot") == slot else None
            verdict = self._audit([], delivered=[{"attempt_id": attempt_id, "slot": slot, "body_b64": text}])
            self._alert_if_stop(verdict)
            o = self._published(self.held.load(), attempt_id, slot)
            return {"answer": "output", "output": {"slot": slot, "body_b64": text, "sha256": o["sha256"], "size": o["size"],
                                                   "media_type": o["media_type"]},
                    "body": C.b64decode_strict(text), "verdict": verdict}

    def verify(self, stream, delivered=()):
        """The verdict when it is ok, stopped-by-broker or pending; a stop raises OwnerAlert."""
        with self.dir.lock():
            verdict = self._audit(stream, delivered)
            self._alert_if_stop(verdict)
            return verdict

    def _audit(self, stream, delivered=(), stop_reply=None):
        """Under the lock. The journal is written before the state that depends on it. Sends no stop, but may ask for the history."""
        v = self._load()
        held = dict(v.held)
        before = max(held) if held else 0
        verdict, seen = _verify(broker_public=self.broker_public, envelope=self.ref, journal=v.journal.entries, held=held,
                                stream=stream, history=lambda frm: self.broker.receipts(build_receipts(self.key, self.ref, frm)),
                                delivered=delivered, known=v.journal.pins, want=v.catch_up)
        after = max(held) if held else 0
        if after != before:
            self.journal.append("head", {"sequence": after, "sha256": C.record_digest(held[after])})
            self.held.save(held)
        if verdict["verdict"] == "pending":
            pins = {}
            for p in seen:
                if p["sequence"] > after and p["sequence"] not in v.journal.pins:
                    pins.setdefault(p["sequence"], p)
            if pins:
                self.journal.append("gap", {"pins": [pins[k] for k in sorted(pins)][:128]})
        for stop in v.journal.stops:
            ack = self._acknowledgement(stop, held, stop_reply)
            if ack is not None:
                self.journal.append("ack", {"stop": stop["seq"], "receipt": ack})
        if verdict["verdict"] == "stop":
            self._raise_stop(verdict)
        return verdict

    @staticmethod
    def _acknowledgement(stop, held, stop_reply):
        """The head of the receipt that acknowledges STOP, or None: later than the head it was raised at, or returned in the reply to this very stop (the broker
        returns the stored receipt for an identical notice)."""
        rec, floor = stop["record"], stop["head"] or 0
        reply = stop_reply[1] if stop_reply is not None and stop_reply[0] == stop["seq"] else ()
        for s in sorted(held):
            r = held[s]
            d = r["stop_detail"]
            if r["kind"] != "stop" or d["by"] != "qargi":
                continue
            if (d["code"], d["at_sequence"], d["evidence_sha256"]) != (rec["code"], rec["at_sequence"], rec["evidence_sha256"]):
                continue
            if s > floor or s in reply:
                return {"sequence": s, "sha256": C.record_digest(r)}
        return None

    def _raise_stop(self, verdict):
        for stop in self.journal.read().stops:
            if (stop["record"]["code"], stop["record"]["at_sequence"]) == (verdict["code"], verdict["at_sequence"]):
                return stop
        record = build_stop(self.key, self.ref, verdict["code"], verdict["at_sequence"])
        self.journal.append("stop", {"record": record, "head": verdict["head"]})
        return None

    def _alert_if_stop(self, verdict):
        if verdict["verdict"] == "stop":
            raise OwnerAlert(verdict, self._send_stops(verdict))

    def _send_stops(self, verdict=None):
        """Under the lock, in order, each the exact record journaled. A new stop that a reply causes is not sent now. "failed": the verdict of a reply that failed."""
        stops = self.journal.read().stops
        mine = [s["record"] for s in stops if verdict is not None
                and (s["record"]["code"], s["record"]["at_sequence"]) == (verdict["code"], verdict["at_sequence"])]
        out = {"stop": (mine or [s["record"] for s in stops] or [None])[0], "sent": bool(stops), "acknowledged": False, "failed": None}
        for stop in stops:
            try:
                answer = self.broker.stop(stop["record"])
            except BrokerUnreachable:
                out["sent"] = False
                break
            stream = answer.get("receipts", []) if isinstance(answer, dict) else None
            seqs = {r["sequence"] for r in stream if isinstance(r, dict) and _is_int(r.get("sequence"))} if isinstance(stream, list) else set()
            v = self._audit(stream, stop_reply=(stop["seq"], seqs))
            if v["verdict"] == "stop":
                out["failed"] = v
                break
        out["acknowledged"] = not self.journal.read().stops
        return out

    def stop_request(self):
        stops = self.journal.read().stops
        return stops[0]["record"] if stops else None

    def send_stop(self):
        """None when there is none; a reply that fails the checks raises OwnerAlert."""
        with self.dir.lock():
            if not self.journal.read().stops:
                return None
            out = self._send_stops()
            if out["failed"]:
                raise OwnerAlert(out["failed"], out)
            return out
