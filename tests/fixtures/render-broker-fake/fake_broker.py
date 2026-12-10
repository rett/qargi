#!/usr/bin/env python3
"""A fake render broker, for the tests only (tests/test_render_cmd.py): the command a project's render.broker names, run once per gate request
by lib/render_adapter.py. It reads the signed request on standard input and writes its answer on standard output, signing every receipt with
the broker key of the shared test vectors (tests/fixtures/render-broker/vectors/common/keys.json: FAKE TEST KEYS that anyone can sign with).

  fake_broker.py STATE_FILE [ARG...]      (any further argument is recorded and ignored)

STATE_FILE is a JSON object the test writes and this script keeps (written back whole after each request):
  envelope     the envelope record the gate works under: its gate key verifies every request, its digest binds every receipt
  state        the gate's state directory: a launch must be in the gate's intent journal (STATE/render-gate/envelopes/HEX/journal.jsonl) before it
               is answered, or the request is recorded as journal_missing and the script exits 9
  modes        the switches, a list of:
                 unreachable    exit 3 (with a line on standard error) for every request: the broker cannot be reached
                 slow           sleep `sleep` seconds before answering (past the adapter's timeout)
                 flood          write more bytes than any answer may have
                 garbage        answer with bytes that are not JSON
                 fork           a status answer carries the attempt's receipt signed again with another time: a fork of a held sequence
                 gap            a launch's receipt is kept in the ledger and left out of its answer (the next answer's receipt lies beyond a
                                gap, which the gate fills from the history)
                 history-down   a history read (render-receipts/1) exits 3, the other requests are answered
                 wrong-output   an output answer carries bytes that are not the ones its receipt signs
                 refused        a launch is answered with a signed refusal: the envelope's cap of calls is reached (CAP_CALLS)
  ledger       the receipts signed so far, in sequence order
  bodies       "ATTEMPT SLOT" -> the base64 of the bytes of each published output
  requests     the format of each request received, in order, and stdin the digest of the bytes of each (the test reads them); environ and argv
               the environment and the arguments of the last run
The outputs are PNG images of the width and height the launch's body asks for (each a valid PNG: IHDR, one IDAT, IEND, every CRC right)."""
import base64
import json
import os
import struct
import sys
import time
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import render_codec as C  # noqa: E402
import render_gate as G  # noqa: E402

with open(os.path.join(ROOT, "tests", "fixtures", "render-broker", "vectors", "common", "keys.json")) as _f:
    BROKER_SEED = bytes.fromhex(json.load(_f)["ed25519"]["keys"]["broker"]["seed_hex"])


def png(width, height):
    """A valid PNG of WIDTH x HEIGHT, one bit grey, every pixel black."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    row = b"\x00" + b"\x00" * ((width + 7) // 8)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 1, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(row * height)) + chunk(b"IEND", b""))


def receipt(st, ref, seq, prev, **kw):
    """A signed render-receipt/1 of the kind KW says: launch= (an attempt settled with OUTPUTS, or refused when REFUSED), stop= (a stop by qargi)."""
    calls = sum(1 for r in st["ledger"] if r["kind"] == "attempt" and r["status"] == "settled")
    r = {"format": "render-receipt/1", "envelope": ref, "sequence": seq, "previous_sha256": prev, "owner_record_sha256": None, "terms": None,
         "key_label": "flux-prepaid-test", "broker_version": "0.0.0-fake", "time": kw.get("time_", G.now())}
    if "stop" in kw:
        stop = kw["stop"]
        r.update(kind="stop", attempt_id=None, intent_id=None, request=None, packs=None, model=None, output_slots=[], status=None, code="QARGI_STOP",
                 stop_detail={"by": "qargi", "code": stop["code"], "at_sequence": stop["at_sequence"], "evidence_sha256": stop["evidence_sha256"],
                              "conflict": None},
                 envelope_state="stopped", provider=None, units=None, usage={"source": "none", "readings": []}, cost=None, delivery=None, outputs=[],
                 cumulative={"calls": calls, "reserved_open": 0, "settled": calls})
        return C.sign_ed(r, BROKER_SEED)
    launch = kw["launch"]
    worst = launch["declared"]["worst_case_units"]
    r.update(kind="attempt", attempt_id=launch["attempt_id"], intent_id=launch["intent_id"],
             request={"sha256": launch["request"]["sha256"], "declared_sha256": launch["request"]["sha256"], "launch_sha256": C.record_digest(launch)},
             packs={"generator": {"name": launch["generator"]["pack"], "sha256": launch["generator"]["pack_sha256"]}, "medium": launch["medium"]},
             model=launch["generator"]["model"], output_slots=[s["slot"] for s in launch["output_slots"]], stop_detail=None, envelope_state="open")
    if kw.get("refused"):
        r.update(status="refused", code="CAP_CALLS", provider=None,
                 units={"unit": launch["declared"]["unit"], "declared": worst, "derived": worst, "reserved": 0, "settled": 0, "overrun": 0},
                 usage={"source": "none", "readings": []}, cost=None, delivery=None, outputs=[],
                 cumulative={"calls": calls, "reserved_open": 0, "settled": calls})
    else:
        r.update(status="settled", code=None, provider={"job_ref": None, "http_status": 200},
                 units={"unit": launch["declared"]["unit"], "declared": worst, "derived": worst, "reserved": 0, "settled": worst, "overrun": 0},
                 usage={"source": "derived", "readings": []}, cost=None, delivery="complete", outputs=kw["outputs"],
                 cumulative={"calls": calls + 1, "reserved_open": 0, "settled": calls + 1})
    return C.sign_ed(r, BROKER_SEED)


def append(st, ref, **kw):
    prev = C.record_digest(st["ledger"][-1]) if st["ledger"] else None
    r = receipt(st, ref, len(st["ledger"]) + 1, prev, **kw)
    st["ledger"].append(r)
    return r


def answer(st, req):
    modes = set(st.get("modes", []))
    env = st["envelope"]
    ref = G.envelope_ref(env)
    fmt = req.get("format") if isinstance(req, dict) else None
    if fmt not in ("render-launch/1", "render-status/1", "render-receipts/1", "render-output/1", "render-stop/1"):
        return {"answer": "error", "code": "MALFORMED"}
    try:
        G.validate_record(req, fmt)
    except G.SchemaError:
        return {"answer": "error", "code": "MALFORMED"}
    if not C.verify_ed(req, base64.b64decode(env["gate_key"]["public"])):
        return {"answer": "error", "code": "BAD_SIGNATURE"}
    if req["envelope"] != ref:
        return {"answer": "error", "code": "ENVELOPE_DIGEST_MISMATCH"}
    if fmt == "render-launch/1":
        journal = os.path.join(st["state"], "render-gate", "envelopes", ref["sha256"][len("sha256:"):], G.JOURNAL_NAME)
        with open(journal) as f:
            if C.record_digest(req) not in f.read():
                st["journal_missing"] = True
                return None
        for r in st["ledger"]:
            if r["attempt_id"] == req["attempt_id"]:
                return {"answer": "stored", "code": "ATTEMPT_REPLAY", "receipts": [r]}
        if "refused" in modes:
            return {"answer": "receipt", "code": "CAP_CALLS", "receipts": [append(st, ref, launch=req, refused=True)]}
        body = req["request"]["body"]
        outs = []
        for s in req["output_slots"]:
            data = png(body.get("width", 64), body.get("height", 64))
            st["bodies"]["%s %s" % (req["attempt_id"], s["slot"])] = base64.b64encode(data).decode()
            outs.append({"slot": s["slot"], "sha256": C.bytes_digest(data), "media_type": s["media_types"][0], "size": len(data)})
        r = append(st, ref, launch=req, outputs=outs)
        return {"answer": "receipt", "code": None, "receipts": [] if "gap" in modes else [r]}
    if fmt == "render-status/1":
        known = req["known_head"]["sequence"] if req["known_head"] else 0
        page = st["ledger"][known:known + 100]
        own = [r for r in st["ledger"] if r["attempt_id"] == req["attempt_id"]]
        if "fork" in modes and own:
            page = [C.sign_ed(dict(own[-1], time="2001-01-01T00:00:00Z"), BROKER_SEED)]
        elif own and own[-1] not in page:
            page = sorted(page + [own[-1]], key=lambda r: r["sequence"])
        if not own:
            return {"answer": "error", "code": "ATTEMPT_UNKNOWN"}
        return {"answer": "receipt", "code": own[-1]["code"], "receipts": page,
                "next_sequence": known + 101 if len(st["ledger"]) > known + 100 else None}
    if fmt == "render-receipts/1":
        frm = req["from_sequence"]
        page = st["ledger"][frm - 1:frm - 1 + 100]
        return {"answer": "history", "history": page, "next_sequence": frm + 100 if len(st["ledger"]) >= frm + 100 else None}
    if fmt == "render-output/1":
        key = "%s %s" % (req["attempt_id"], req["slot"])
        if key not in st["bodies"]:
            return {"answer": "error", "code": "OUTPUT_UNKNOWN"}
        data = base64.b64decode(st["bodies"][key])
        if "wrong-output" in modes:
            data = png(64, 64)
        return {"answer": "output", "output": {"slot": req["slot"], "body_b64": base64.b64encode(data).decode(), "sha256": C.bytes_digest(data),
                                               "size": len(data), "media_type": "image/png"}}
    return {"answer": "receipt", "code": "QARGI_STOP", "receipts": [append(st, ref, stop=req)]}


def main():
    path = sys.argv[1]
    with open(path) as f:
        st = json.load(f)
    st.setdefault("ledger", [])
    st.setdefault("bodies", {})
    st.setdefault("requests", [])
    modes = set(st.get("modes", []))
    raw = sys.stdin.buffer.read()
    try:
        req = C.parse_record(raw)
    except C.WireError:
        req = None
    fmt = req.get("format") if isinstance(req, dict) else None
    st["requests"].append(fmt)
    st.setdefault("stdin", []).append(C.bytes_digest(raw))
    st["environ"], st["argv"] = dict(os.environ), sys.argv[1:]
    with open(path, "w") as f:
        json.dump(st, f)
    if "unreachable" in modes or (fmt == "render-receipts/1" and "history-down" in modes):
        sys.stderr.write("fake broker: connection refused\n")
        return 3
    if "slow" in modes:
        time.sleep(st.get("sleep", 5))
    if "flood" in modes:
        sys.stdout.buffer.write(b"[" + b"0," * (C.MAX_WIRE_BYTES // 2 + 16) + b"0]")
        return 0
    if "garbage" in modes:
        sys.stdout.buffer.write(b"this is not json")
        return 0
    out = answer(st, req)
    with open(path, "w") as f:
        json.dump(st, f)
    if out is None:
        return 9
    sys.stdout.buffer.write(C.canonical(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
