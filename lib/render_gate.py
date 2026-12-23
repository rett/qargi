#!/usr/bin/env python3
"""The gate side of the render broker protocol (draft revision 18): qargi's gate key, the owner-signed envelope it works under, the signed
requests it sends, the intent journal it keeps and the receipts it verifies. A library: no verb reaches it yet, and no transport is chosen,
so the broker is any object with one call per gate request (Broker below; the tests use a fake).

  GateKey.load_or_create(state)   the gate's Ed25519 key, made on first use at STATE/render-gate/gate_ed25519 (openssh-key-v1, unencrypted,
                                  mode 0600 in a directory of mode 0700); a key file that is a link, has a second name, is not a regular
                                  file, not the user's, or open to the group or others is refused and never read. public_line() and key_id
                                  are printable; the private part is never printed, returned or put in an exception
  the state tree                  STATE/render-gate is reached from / one component at a time, each opened relative to its parent without
                                  following a link (a link only root can have made is followed), each ancestor the user's or root's and
                                  not writable by the group or others (a root-owned sticky directory such as /tmp excepted); a directory
                                  made on the way is fsynced in its parent
  verify_envelope(...)            an owner-signed render-envelope/1: strict wire parsing, the closed schema (MALFORMED), the owner SSHSIG
                                  against the pinned principal and fingerprint (render_codec.owner_check), the envelope naming this gate
                                  key (GATE_KEY_MISMATCH) and, when pinned, the broker key (BROKER_MISMATCH)
  build_launch, build_status, build_receipts, build_output, build_stop
                                  the gate's records of sections 4.4 and 4.5, checked against their closed schema before they are signed;
                                  a launch body is a JSON object, and its digest is the body digest of its canonical bytes (owner decision Q4)
  Journal                         the append-only log of one envelope: the launches (each fsynced, and committed in journal.head, before
                                  it is first sent), the stops the gate raised with their exact signed records, their acknowledgements,
                                  the heads it verified and the gaps it knows of; chained by digest, its line count and last digest
                                  committed in a separate fsynced file, every embedded record's gate signature checked on reading; any
                                  disagreement fails the whole journal closed
  verify_receipts(...)            qargi's checks of section 12, in their order for each receipt and with their codes, with history paging
                                  and the stop rule
  HeldChain                       the receipts verified so far for one envelope, kept at STATE/render-gate/envelopes/HEX/held.json, written
                                  whole to a temporary file, fsynced and renamed into place; every receipt's signature checked on reading
  Gate                            the above for one envelope and one broker. Every request and its reply pass under one lock; no receipt
                                  or byte reaches the caller before the checks of section 12 pass, and a failure records the stop, sends
                                  it and raises OwnerAlert

Every check fails closed: a record, a page, a journal line or a state file that cannot be read exactly as expected is refused, with a code,
and nothing is assumed in its place."""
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

# =============================================================================================== codes

# section 12, in the order the checks run
RECEIPT_CODES = ("RECEIPT_BAD_SIGNATURE", "RECEIPT_MALFORMED", "ENVELOPE_DIGEST_MISMATCH", "RECEIPT_FORK", "RECEIPT_SEQUENCE_GAP",
                 "INTENT_MISMATCH", "OUTPUT_MISMATCH")


class GateError(Exception):
    """A refusal of the gate: CODE says which (a code of the protocol, or one of the gate's own below), the text says why."""

    def __init__(self, code, text=""):
        super().__init__("%s: %s" % (code, text) if text else code)
        self.code = code


# the gate's own codes (never sent to the broker)
STATE_UNSAFE = "STATE_UNSAFE"                 # a directory on the state path or a file in it is a link, not ours, open to others, or has
                                              # a second name
GATE_KEY_UNSAFE = "GATE_KEY_UNSAFE"           # the key file is a link, has a second name, is not a regular file, or is open to others
GATE_KEY_INVALID = "GATE_KEY_INVALID"         # the key file does not hold one unencrypted Ed25519 key
JOURNAL_CORRUPT = "JOURNAL_CORRUPT"           # a journal line does not parse, breaks the chain, is torn, or lines are missing
JOURNAL_CONFLICT = "JOURNAL_CONFLICT"         # an attempt already journaled with another launch
STATE_CORRUPT = "STATE_CORRUPT"               # the held chain is missing, does not parse, does not link, or disagrees with the journal
STATE_UNSYNCED = "STATE_UNSYNCED"             # a journal write could not be made durable: this gate sends nothing more for the envelope
LAUNCH_REFUSED = "LAUNCH_REFUSED"             # the gate will not send (a stop it raised is not yet acknowledged)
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
    """A check of section 12 failed. The gate has journaled the stop (an obligation that refuses every further launch and retransmission
    until the broker acknowledges it) and tried to send it; this is the alert for the owner. VERDICT is the verifier's result, STOP the
    signed render-stop/1, SENT whether the broker could be reached with it, ACKNOWLEDGED whether it acknowledged every stop the gate holds."""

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
    """Raised by a Broker when the broker cannot be reached. The render waits; there is no fallback (formats.md section 11, rule 3)."""


class Broker:
    """What the gate needs of a broker: one call per gate request, each given the signed record and returning the broker's answer as a
    dict ({"answer": ..., "receipts": [...], "history": [...], "next_sequence": ..., "output": {...}, "code": ...}, the shape of the
    vectors' answers), or raising BrokerUnreachable. The transport is not decided; a later stage implements this, and parses what the broker
    sends with render_codec.parse_wire (duplicate members and a byte order mark are visible only in the bytes), which refuses a frame
    beyond its byte and value bounds before decoding it (an output answer needs a larger byte bound: the base64 of the size the receipt
    signs, at most MAX_OUTPUT_BYTES). The gate checks every answer before the caller sees any of it."""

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
    """What the gate does with a launch (vector q09): send it, or, when the broker cannot be reached, wait with no fallback key and no
    local broker, and later retransmit the identical signed launch."""
    if reachable:
        return {"action": "send"}
    return {"action": "pending", "fallback_key": False, "local_broker": False, "retry": "exact-retransmission"}


# =============================================================================================== closed schemas (sections 2.5, 4)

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
    """Seconds since the epoch of an RFC 3339 UTC time with seconds and Z; SchemaError for any other spelling or an impossible date."""
    if not isinstance(s, str) or not RE_TIME.fullmatch(s):
        raise SchemaError("not a time")
    try:
        return calendar.timegm(time.strptime(s, "%Y-%m-%dT%H:%M:%SZ"))
    except ValueError:
        raise SchemaError("not a time") from None


def validate(value, spec, path="$"):
    """Closed, whole-string validation of VALUE against SPEC; raises SchemaError naming the path, never another exception."""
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
    """The rules by kind and status of section 4.7, on a receipt that passed its schema (whose code is one of section 10), with the
    reading rules: a reading marked valid holds a decimal string, and the usage source is provider-reported exactly when a ready-phase
    reading is recorded. Raises SchemaError, never another exception."""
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
    """V when it is a valid positive wire integer (an int, not a bool, 1 to 2^53-1), else None: the stop rule of section 12."""
    return v if isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= C.MAX_INT else None


def _as_record(data):
    """A record given as wire bytes (parsed strictly, within the wire bounds) or as a parsed object (checked against the wire rules and the
    node bound); WireError otherwise."""
    if isinstance(data, (bytes, bytearray)):
        return C.parse_record(data)
    if not isinstance(data, dict):
        raise C.WireError("a record is a JSON object")
    C.check_value(data)
    return data


# ========================================================================================== the gate's directory and its files

GATE_DIR_NAME = "render-gate"               # a directory of its own: STATE/render holds the renders a runtime loads (lib/packs_render.py, mode 755)


def gate_dir(state=None):
    """STATE/render-gate, the gate's private directory (its key, the envelopes, their journals and held chains), STATE being the state
    directory qargi uses (lib/paths.py) unless one is given. Not STATE/render: the renders there are made readable to others, and the gate
    refuses a directory that is (STATE_UNSAFE)."""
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
    """A directory above the gate's directory: the user's or root's, and writable by nobody else, unless it is root's and sticky (as /tmp
    is), where others may add names but cannot rename or remove ours."""
    if not stat.S_ISDIR(st.st_mode):
        raise GateError(STATE_UNSAFE, "%s is not a directory" % what)
    if st.st_uid not in (0, os.geteuid()):
        raise GateError(STATE_UNSAFE, "%s belongs to another user" % what)
    if st.st_mode & 0o022 and not (st.st_uid == 0 and st.st_mode & stat.S_ISVTX):
        raise GateError(STATE_UNSAFE, "%s is writable by the group or others (mode %o)" % (what, stat.S_IMODE(st.st_mode)))


_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_MAX_LINKS = 16


def _open_dir_path(path, create):
    """The descriptor of directory PATH, opened from / one component at a time, each relative to the descriptor of its parent and without
    following a link: every directory passed through is checked with _check_ancestor before a name is looked up in it, so no component can
    be swapped for a link or another tree between the check and the use. A component that is a link is refused unless root owns it (a
    system link such as /home on some distributions; only root could have made it in a directory that passed the check). A missing
    component is made with mode 0700 when CREATE is set, and its parent fsynced. A path with a `..` component is refused. The last
    directory is returned unchecked: the caller checks it."""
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
    """An open private directory of the render tree: made with mode 0700 when missing (and fsynced in its parent), opened without
    following a link, and refused when it is a link, not a directory, not the user's, or open to the group or others. _Dir(PATH) reaches
    PATH through _open_dir_path; sub(NAME) opens a child relative to this one. Every file in it is opened relative to it. lock() is an
    exclusive lock on the directory itself, held by one thread of one process at a time and re-entrant within it."""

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
        """Open NAME in this directory without following a link and without blocking on a pipe; refuse anything but a regular file of the
        user's with one name that the group and others cannot reach. Returns the descriptor, or None when it does not exist and O_CREAT
        is not given."""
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
        """The bytes of NAME, or None when it does not exist."""
        fd = self.open_file(name, os.O_RDONLY, code=code)
        if fd is None:
            return None
        try:
            return _read_all(fd, limit, too_large)
        finally:
            os.close(fd)

    def write_atomic(self, name, data):
        """Replace NAME with DATA whole: a new file of mode 0600 in this directory, written, fsynced, renamed over NAME, then the directory
        fsynced. A reader sees the old bytes or the new ones, never a part."""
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
        """An exclusive lock on this directory for the time of the block: flock on a description of its own of the directory, so another
        process (or another _Dir of the same directory) waits; re-entrant for the thread that holds it."""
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
    """C.verify_ed, remembered: a record whose canonical bytes (signature included) were verified once by this process under PUBLIC is not
    verified again. Never raises."""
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


# =============================================================================================== the gate key

KEY_NAME = "gate_ed25519"
KEY_COMMENT = "qargi-render-gate"


class GateKey:
    """qargi's gate key (Ed25519). The seed stays inside: it is never printed, returned, pickled or named in an error."""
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
        """The key at STATE/render-gate/gate_ed25519, made on first use. The gate's directory is reached as _open_dir_path says. A file that is
        a link, has a second name, is not a regular file, not the user's, or open to the group or others is refused (GATE_KEY_UNSAFE)
        before it is read; one that does not hold one unencrypted Ed25519 key is refused (GATE_KEY_INVALID). Reading and making the key
        hold the gate directory's lock, so two processes that start at once get the same key and neither sees the second name the key
        file has for a moment while it is made."""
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
        """Under D's lock: a new key written to a temporary file, fsynced, linked to its name (never over another file), the temporary name
        removed and the directory fsynced; then read back through the checks."""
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
        """The OpenSSH public key line, safe to print and to give the owner for the envelope."""
        return C.ssh_public_line(self.public, KEY_COMMENT)

    def envelope_member(self):
        """The `gate_key` member an envelope names this key with."""
        return {"alg": "ed25519", "key_id": self.key_id, "public": base64.b64encode(self.public).decode()}

    def sign(self, record):
        return C.sign_ed(record, self._seed)


# =============================================================================================== the envelope

def check_pin(pin, what="owner pin"):
    if not (isinstance(pin, dict) and isinstance(pin.get("principal"), str) and pin["principal"]
            and isinstance(pin.get("key_id"), str) and RE_KEYID.fullmatch(pin["key_id"])):
        raise ValueError("the %s is {\"principal\", \"key_id\"}" % what)


def verify_envelope(data, owner_pin, gate_key, broker_key_id=None):
    """The owner-signed render-envelope/1 in DATA (wire bytes or a parsed record), or GateError: MALFORMED (wire rules or the closed schema),
    the owner signature's code (section 3, against OWNER_PIN), GATE_KEY_MISMATCH when it does not name GATE_KEY (key id and public key),
    BROKER_MISMATCH when BROKER_KEY_ID is given and the envelope names another broker key."""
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


# =============================================================================================== the gate's records (sections 4.4, 4.5)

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
    """A signed render-launch/1 under ENVELOPE (a verified envelope record). BODY is a JSON object (canonical JSON object bodies only,
    owner decision Q4); request.sha256 is its body digest. The generator and the unit come from the envelope; the endpoint's origin must be
    https and one of the envelope's submit hosts (HOST_NOT_ALLOWED)."""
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
    """A signed render-stop/1. AT_SEQUENCE is kept only when it is a valid positive wire integer, else null, so the stop is always one the
    broker accepts (section 12, vectors q15 and 65)."""
    return _signed(key, {"format": "render-stop/1", "envelope": ref, "code": code, "at_sequence": wire_sequence(at_sequence),
                         "evidence_sha256": evidence_sha256, "issued_at": issued_at or now()}, "render-stop/1")


# =============================================================================================== the intent journal

JOURNAL_NAME = "journal.jsonl"
JOURNAL_HEAD_NAME = "journal.head"
JOURNAL_FORMAT = "qargi-render-journal/2"
JOURNAL_HEAD_FORMAT = "qargi-render-journal-head/1"
JOURNAL_LIMIT = 64 << 20
JOURNAL_ENTRY = ("obj", {"attempt_id": ID, "intent_id": ID, "launch_sha256": DIG, "request_sha256": DIG, "generator_sha256": DIG,
                         "envelope": ENV_REF, "launch": ("object",)})
JOURNAL_KINDS = {
    "launch": JOURNAL_ENTRY,                                                    # a launch, journaled before it is first sent
    "stop": ("obj", {"record": ("object",), "head": ("null_or", POS)}),         # a stop the gate raised: the exact signed render-stop/1
                                                                                # and the held head when it was raised
    "ack": ("obj", {"stop": POS, "receipt": HEADV}),                            # the broker's receipt that acknowledged stop line STOP
    "head": HEADV,                                                              # a held head the gate verified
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
    """True when receipt R (one naming an attempt, past its schema) disagrees with the journal entry J of its attempt (or there is none):
    the launch digest, the declared body digest, the intent and the pack hash (section 12, step 5)."""
    return (not isinstance(j, dict) or r["request"]["launch_sha256"] != j.get("launch_sha256")
            or r["request"]["declared_sha256"] != j.get("request_sha256") or r["intent_id"] != j.get("intent_id")
            or r["packs"]["generator"]["sha256"] != j.get("generator_sha256"))


class JournalView:
    """What a journal says, read whole and checked: LINES (the parsed lines), DIGESTS (the record digest of each), COUNT (the lines
    journal.head commits; the lines after it were written but are not yet known to be durable), ENTRIES (attempt id -> launch entry),
    STOPS (the stops raised and not acknowledged, in order: {"seq", "record", "head"}) and PINS (sequence -> receipt digest, from the heads
    verified and the gaps seen)."""

    def __init__(self):
        self.lines, self.digests, self.count, self.entries, self.stops, self.pins = [], [], 0, {}, [], {}


class Journal:
    """The append-only journal of one envelope (ENVDIR/journal.jsonl), with its commitment (ENVDIR/journal.head).

    A line is the canonical JSON of {"format", "seq", "prev", "kind", "entry"}: seq counts from 1, prev is the record digest of the line
    before (null for the first). A launch line holds the attempt, the intent, the launch digest, the declared body digest, the pack hash
    and the signed launch itself, so that a retransmission sends the identical bytes; a stop line the exact signed render-stop/1 the gate
    sends until it is acknowledged; an ack line the receipt that acknowledged a stop; head and gap lines the receipts the held chain must
    reach. journal.head holds the count of lines known to be durable and the digest of the last of them.

    Writing (append): under the envelope's lock, the line is appended and fsynced, the directory fsynced, and only then journal.head is
    replaced (atomically) with the new count. If the write or the fsync fails, the line is cut off again and this journal refuses every
    further use in this process (STATE_UNSYNCED): Linux may report a failed fsync once and then call the pages clean, so a retry cannot
    trust what it reads back. A line that a crash left after the committed count is never taken as durable: the next write, or commit(),
    fsyncs the file and the directory again before it is counted; until then nothing it holds is sent.

    Reading checks everything, under the same lock: strict JSON in canonical form, the chain, each entry's schema, each embedded record's
    gate signature (the launch and the stop), a launch entry's digests against its launch, the envelope, one launch per attempt, acks of
    stops raised and not yet acknowledged, one digest per pinned sequence, and the commitment: at least COUNT lines, the COUNT-th with the
    committed digest, and a journal present when COUNT is not 0. A final line without its newline is a torn write. Any failure refuses the
    whole journal (JOURNAL_CORRUPT): the gate then neither sends nor verifies."""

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
        """The commitment of an empty journal, for a new envelope directory."""
        self._write_head(0, None)

    def read(self):
        """The JournalView of the journal, read whole and checked, under the envelope's lock."""
        self._guard()
        with self.dir.lock():
            self._guard()
            count, head = self._commitment()
            data = self.dir.read(JOURNAL_NAME, limit=JOURNAL_LIMIT, too_large=JOURNAL_CORRUPT)
            return self._check(self._parse(data or b""), count, head, data is not None)

    def entries(self):
        """attempt id -> launch entry, read and checked whole."""
        return self.read().entries

    def append(self, kind, entry):
        """Append one line of KIND, durably, and commit it (see the class). Returns the line."""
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
        """Make the lines after the committed count durable (fsync the journal and its directory again) and commit them; nothing when
        every line is committed."""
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
        """Journal LAUNCH (a render-launch/1 of this envelope signed by this gate's key) durably; returns its entry. The same launch
        again is the entry already there, made durable first if it is not yet committed (a retransmission); another launch for a journaled
        attempt is refused (JOURNAL_CONFLICT)."""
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


# =============================================================================================== the receipt verifier (section 12)

HISTORY_PAGE = 100
MAX_PAGES = 64                  # 4,096 receipts per envelope (section 9) in pages of 100 is 41 pages
MAX_OUTPUT_BYTES = 256 << 20    # the output budget of one envelope (section 9): no slot is larger


class _Malformed(Exception):
    pass


def _check_history_page(answer):
    """The receipts of a render-receipts/1 answer and its next_sequence, or _Malformed. Every entry must be an object with an integer
    sequence before anything uses it for ordering or diagnostics (vector q14); next_sequence must be present, null or a positive integer."""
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
    """True when the delivery cannot be taken in order onto HELD: some receipt's sequence lies beyond the next one. The gate then catches
    up (rule 2 of section 11) by reading the history before it takes any receipt of the delivery. STREAM holds only receipts that passed
    steps 1 to 3, so every sequence here is one the broker signed."""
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
    """The length of the canonical padded base64 of SIZE bytes."""
    return 4 * ((size + 2) // 3)


def verify_receipts(*, broker_public, envelope, journal, held, stream, history=None, delivered=(), known=None, want=None):
    """qargi's checks of section 12 over the receipts of one delivery (STREAM, in the order they came), for the envelope ENVELOPE ({"id",
    "sha256"}), the broker key BROKER_PUBLIC (32 bytes), the journal JOURNAL (attempt id -> {"launch_sha256", "request_sha256",
    "intent_id", "generator_sha256"}) and HELD (sequence -> receipt already verified; updated in place with each receipt verified).
    HISTORY is a callable from_sequence -> the broker's answer to render-receipts/1 (or raising BrokerUnreachable), or None when there is
    no broker to ask. DELIVERED holds {"attempt_id", "slot", "body_b64"} of bytes the broker delivered. KNOWN (sequence -> receipt digest)
    pins receipts the gate verified or saw before: a receipt at a pinned sequence must have that digest (RECEIPT_FORK). WANT is a sequence
    the held chain must reach: when it is beyond the held head, the history is read even if the delivery has no gap, and a history that
    does not reach it is RECEIPT_SEQUENCE_GAP.

    Each receipt is checked in this order, and the first failure decides the code:
      1 signature by the pinned broker key                    RECEIPT_BAD_SIGNATURE
      2 schema and the invariants of section 4.7             RECEIPT_MALFORMED (a value off the wire rules is malformed before 1)
      3 the envelope binding                                  ENVELOPE_DIGEST_MISMATCH
      4 sequence: a held sequence with the same digest is an idempotent read, with another digest RECEIPT_FORK; the next sequence must
        link to the previous receipt (RECEIPT_FORK); a later one is caught up from the history, every entry of every page going through
        these same steps (the overlap with held receipts and any suffix included); a gap the history cannot fill is RECEIPT_SEQUENCE_GAP
      5 the journal, for every receipt naming an attempt, a held one read again included: launch digest, declared body digest, intent
        and pack hash                                                                 INTENT_MISMATCH
    then 6: each delivered body rehashes to the latest receipt's output for its slot  OUTPUT_MISMATCH; its base64 length is compared with
    the signed size before anything is decoded.

    Steps 1 to 3 of a live receipt come before anything its sequence decides: the delivery is checked up to the first receipt that fails
    them, and only the receipts before it can cause a history read. Those are taken (with the history they need) and the failing receipt's
    code is the answer; a history that cannot be read or is malformed never takes the place of that code.

    Returns {"verdict", "code", "at_sequence", "head", "send_stop"}: verdict ok or stopped-by-broker (the state of the latest verified
    receipt, so an owner's reopening opens it again), stop (a check failed: send render-stop/1 with this code and at_sequence, which is
    the offending sequence only when it is a valid positive wire integer, else null), or pending (the history could not be read because
    the broker cannot be reached: nothing past the gap is taken, and no stop is sent). Never raises on what the broker sent."""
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
        """Steps 1 to 5; None when R is held (taken now, or an idempotent read that agrees with the journal)."""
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

    pages = None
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
                    return result("stop", "RECEIPT_MALFORMED")
                pages.extend(entries)
                if nxt is None:
                    break
                if nxt <= frm:
                    return result("stop", "RECEIPT_MALFORMED")
                frm = nxt
            else:
                return result("stop", "RECEIPT_MALFORMED")              # more pages than an envelope can hold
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
            return result("stop", "RECEIPT_SEQUENCE_GAP", r.get("sequence"))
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


# =============================================================================================== the held chain

HELD_NAME = "held.json"
HELD_FORMAT = "qargi-render-held/2"
STATE_LIMIT = 64 << 20          # 4,096 receipts of a few kilobytes each
STATE_NODES = 1 << 23


class HeldChain:
    """The receipts verified so far for one envelope, kept at ENVDIR/held.json: {"format", "envelope", "broker_key_id", "receipts"}.
    Written whole and atomically after each verification that advances it; made, empty, with the envelope directory, so a missing file is a
    loss, never a new envelope. Read back strictly: the wire rules and canonical form, the schema of every receipt and its invariants, the
    envelope and the broker key, sequences 1 to n with each previous_sha256 the digest of the receipt before, and every receipt's
    signature by the broker key. Any failure refuses the state (STATE_CORRUPT). The gate also compares it with the journal (Gate._load):
    every receipt naming an attempt against its launch, and the heads and gaps the journal pins."""

    def __init__(self, envdir, ref, broker_public):
        self.dir, self.ref, self.broker_public = envdir, ref, broker_public
        self.broker_key_id = C.key_id(broker_public)

    def load(self):
        """sequence -> receipt."""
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


# =============================================================================================== the gate of one envelope

class _View:
    """The checked state of one envelope: JOURNAL (a JournalView), HELD (sequence -> receipt) and CATCH_UP (the highest sequence the
    journal pins that the held chain has not reached, or None)."""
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
    """The gate for one owner-signed envelope and one broker. Its state lives in STATE/render-gate/envelopes/HEX (HEX the envelope's record
    digest): the journal, its commitment and the held chain. The directory is made whole (the empty commitment and the empty held chain
    written and fsynced in a temporary directory, renamed into place, the parent fsynced), so a directory that exists has both files.

    Every method takes the envelope's lock and holds it through the request, the broker's reply and the checks of that reply, so nothing
    is sent on a state another process is changing. No receipt and no byte reaches the caller before the checks of section 12 pass: launch,
    retransmit, status, output and send_stop verify what the broker answers (receipts, history pages and output bytes) and return only
    what passed. When a check fails, the gate journals the stop with its exact signed render-stop/1, sends it through the broker, and
    raises OwnerAlert; until a verified stop receipt of the broker acknowledges it (same code, at_sequence and evidence), launch and
    retransmit are refused. A gap the gate knows of (a pending catch-up, or a head the journal pins that the held chain lacks) is journaled
    and refuses launch, retransmit and output until the history fills it."""

    def __init__(self, key, envelope, broker_key, broker, state=None):
        """KEY: this gate's GateKey. ENVELOPE: a record verify_envelope accepted. BROKER_KEY: the pinned broker key, {"key_id", "public"}
        (public in base64); the envelope must name it, and a key of small order or not canonically encoded is refused. BROKER: a Broker."""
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
        """verify_envelope, then the gate for it."""
        envelope = verify_envelope(envelope_data, owner_pin, key, broker_key_id=broker_key["key_id"])
        return cls(key, envelope, broker_key, broker, state)

    def close(self):
        self.dir.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ------------------------------------------------------------------------------------------- the state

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
        """{"head": {"sequence", "sha256"} or None, "envelope_state": of the latest verified receipt, "qargi_stop": the first stop of the
        gate's own not yet acknowledged ({"code", "at_sequence", "head"}) or None, "catch_up": the sequence the held chain must still reach
        from the history, or None}."""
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

    # ------------------------------------------------------------------------------------------- sending

    def launch(self, *, attempt_id, intent_id, operation, endpoint, body, worst_case_units, output_slots, medium, issued_at=None):
        """Sign a launch, journal it (fsynced and committed) and only then send it, all under the envelope's lock. Refused when the gate
        has a stop of its own the broker has not acknowledged (LAUNCH_REFUSED), a gap it has not caught up (CATCH_UP_REQUIRED) or the
        latest verified receipt has the envelope stopped (ENVELOPE_STOPPED). Returns {"decision": gate_rule(...), "launch": the signed
        record, "answer": the broker's answer once its receipts passed the checks (see _checked), or None}: an unreachable broker leaves the
        launch journaled, to be retransmitted unchanged (retransmit). A failed check raises OwnerAlert."""
        with self.dir.lock():
            v = self._load()
            self._may_send(v)
            record = build_launch(self.key, self.envelope, attempt_id=attempt_id, intent_id=intent_id, operation=operation,
                                  endpoint=endpoint, body=body, worst_case_units=worst_case_units, output_slots=output_slots,
                                  medium=medium, prior_receipt=self._head(v.held), issued_at=issued_at)
            self.journal.record(record)
            return self._dispatch(record)

    def retransmit(self, attempt_id):
        """Send the journaled launch of ATTEMPT_ID again, byte for byte the same record, under the same refusals as launch; a journal line
        not yet committed is made durable first."""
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
        """The broker's ANSWER once the receipts it carries passed the checks: {"answer", "code", "next_sequence" (those it has),
        "receipts": the verified receipts ([] while a catch-up is pending), "verdict"}. Nothing else of the answer is passed on. An answer
        that is not an object, or whose receipts are not a list, is RECEIPT_MALFORMED."""
        stream = answer.get("receipts", []) if isinstance(answer, dict) else None
        verdict = self._audit(stream)
        self._alert_if_stop(verdict)
        out = {k: answer[k] for k in ("answer", "code", "next_sequence") if k in answer}
        out["receipts"] = [] if verdict["verdict"] == "pending" else list(stream)
        out["verdict"] = verdict
        return out

    def status(self, attempt_id, issued_at=None):
        """render-status/1 from the held head; returns the checked answer (see _checked)."""
        with self.dir.lock():
            v = self._load()
            return self._checked(self.broker.status(build_status(self.key, self.ref, attempt_id, self._head(v.held), issued_at)))

    @staticmethod
    def _published(held, attempt_id, slot):
        ours = [held[s] for s in sorted(held) if held[s]["attempt_id"] == attempt_id]
        outs = [o for o in (ours[-1]["outputs"] if ours else []) if o["slot"] == slot]
        return outs[0] if outs else None

    def output(self, attempt_id, slot, issued_at=None):
        """The bytes of SLOT of ATTEMPT_ID, released only once they match the latest verified receipt of the attempt. Refused before
        anything is sent when a catch-up is pending (CATCH_UP_REQUIRED) or no verified receipt publishes the slot (OUTPUT_UNKNOWN). Any
        receipts in the answer are checked first; then the answer must be an output of the slot asked for, its base64 of the length the
        signed size gives, and its bytes must hash to the signed digest, or the gate stops (OUTPUT_MISMATCH, OwnerAlert). Returns
        {"answer": "output", "output": {"slot", "body_b64", "sha256", "size", "media_type"} (the receipt's metadata, never the
        broker's), "body": the bytes, "verdict"}; an unsigned error of the broker is returned as {"answer": "error", "code"}."""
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

    # ------------------------------------------------------------------------------------------- verifying

    def verify(self, stream, delivered=()):
        """verify_receipts over STREAM and DELIVERED, with the journal, the held chain, the pins and the history read from the broker, under
        the envelope's lock. Returns the verdict when it is ok, stopped-by-broker or pending; a stop raises OwnerAlert (see the class)."""
        with self.dir.lock():
            verdict = self._audit(stream, delivered)
            self._alert_if_stop(verdict)
            return verdict

    def _audit(self, stream, delivered=(), stop_reply=None):
        """Under the lock: verify, then journal what it found before the state that depends on it: a new held head (the head line, then
        held.json), a gap a pending catch-up leaves (the signed receipts seen beyond it), the acknowledgement of a stop, and a stop to raise
        (its signed record). Sends nothing; returns the verdict."""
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
        """The head of the verified broker receipt that acknowledges STOP, or None: a stop receipt by qargi with the stop's code,
        at_sequence and evidence, later than the head the stop was raised at, or one the broker returned in its reply to this very stop
        (an identical notice of a stop still unresolved returns the stored receipt)."""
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
        """Under the lock: send every stop not yet acknowledged, in order, each the exact record journaled, and check each reply (which
        records an acknowledgement, or a new stop that is not sent now). Returns {"stop": the record for VERDICT (else the first), "sent":
        every stop reached the broker, "acknowledged": none is left, "failed": the verdict of a reply that failed the checks, or None}.
        The broker's replies themselves are not passed on."""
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
        """The signed render-stop/1 of the gate's first stop not yet acknowledged, exactly as journaled, or None."""
        stops = self.journal.read().stops
        return stops[0]["record"] if stops else None

    def send_stop(self):
        """Send every stop of the gate's own not yet acknowledged (see _send_stops); None when there is none. A reply that fails the checks
        raises OwnerAlert."""
        with self.dir.lock():
            if not self.journal.read().stops:
                return None
            out = self._send_stops()
            if out["failed"]:
                raise OwnerAlert(out["failed"], out)
            return out
