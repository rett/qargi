#!/usr/bin/env python3
"""qargi render: the lead's verbs of the render gate (lib/render_gate.py) over the broker command of the project (lib/render_adapter.py).
Standard library only. The protocol is the render broker's draft revision 16: qargi decides the work, signs each launch with its gate key, journals
each intent before its first launch and audits every receipt; the broker holds the provider's key and the meter.

  render_verbs.py key                                   the gate's public key line and key id: what the owner names in an envelope (gate_key)
  render_verbs.py envelope add FILE [--project P]       verify an owner-signed render-envelope/1 against render.owner, this gate's key and the
                                                        broker key of render.broker, and keep it (STATE/render-gate/envelopes/HEX/envelope.json)
  render_verbs.py envelope list [--project P]           the envelopes kept, each verified again, with its state
  render_verbs.py envelope show ENVELOPE [--project P]  one envelope: its terms, its state and the attempts its journal holds
  render_verbs.py launch ENVELOPE --medium NAME --spec FILE --item N --generator PACK [--project P]
                                                        build the request body of item N of the spec through the medium's render section,
                                                        check it against the generator's typed request fields and the envelope's bounds and
                                                        caps, derive its worst-case units, then sign, journal and send it, and verify the receipts
  render_verbs.py status ENVELOPE [ATTEMPT] [--project P]
                                                        with ATTEMPT: render-status/1 and its verified receipts; without: the gate's own state
  render_verbs.py fetch ENVELOPE ATTEMPT SLOT --to DIR [--project P]
                                                        the bytes of a published slot, released by the gate only once they match their signed
                                                        receipt, imported into the artifact store, and the pointer and the production record
                                                        written into DIR
  render_verbs.py retransmit ENVELOPE ATTEMPT [--project P]
                                                        send the journaled launch again, byte for byte
  render_verbs.py stop ENVELOPE [--project P]           send the gate's stops the broker has not acknowledged, or raise one (OWNER_REQUESTED)

ENVELOPE is an envelope's id or a prefix of at least 8 hex digits of its digest. The project is --project, else QARGI_PROJECT, else the stored
project whose repository holds the current directory; its answers render.owner and render.broker are read (render_adapter.config_of).

Every verb is the lead's: a member's run is refused (exit 2) here as a member's guard refuses it (lib/guard.py). A check of section 12 that
fails is an owner alert: an alert block on standard error, a line in the audit log (render-alert), exit 4. Exit 0 done, 1 refused (nothing
sent, or the broker refused it), 2 usage or a member's run, 4 an owner alert, 70 a document that breaks its registry file, 75 the broker
cannot be reached (the work waits: retransmit later)."""
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import render_codec as C  # noqa: E402
import render_gate as G  # noqa: E402
import render_adapter as A  # noqa: E402

EXIT_REFUSED, EXIT_USAGE, EXIT_ALERT, EXIT_SOFTWARE, EXIT_PENDING = 1, 2, 4, 70, 75
ENVELOPE_FILE = "envelope.json"
MAX_ENVELOPE = 1 << 20
OPERATION_SECONDS = 300                 # the wall clock a submit-poll-fetch operation may take (render-launch/1 operation.wall_clock_seconds)
PRODUCTION_KIND = "qargi-render-production"
PRODUCTION_SUFFIX = ".production.json"
OWNER_STOP = "OWNER_REQUESTED"          # the code of a stop the lead raises with `render stop` (stop_detail.code of the broker's QARGI_STOP receipt)
HEX = re.compile(r"[0-9a-f]{64}\Z")
PREFIX = re.compile(r"[0-9a-f]{8,64}\Z")
EXT = {"image/png": "png", "image/jpeg": "jpg"}
PROJECT_RE = re.compile(r"[a-z][a-z0-9]{0,23}\Z")


class Usage(Exception):
    pass


class Refused(Exception):
    """The verb stops before anything is sent, or the broker refused: CODE and the sentence."""

    def __init__(self, code, text):
        Exception.__init__(self, "%s: %s" % (code, text))
        self.code, self.text = code, text


def esc(text):
    import packs_check as PC
    return PC.esc(text if isinstance(text, str) else str(text))


def say(text):
    sys.stderr.write("qargi: %s\n" % esc(text))


def member_run():
    import medium as M
    return M.member_run()


def audit(verb, detail):
    import procenv as PE
    PE.audit(verb, detail)


# ---------------------------------------------------------------------------------------------------------------------------- the project

def project_of(name):
    """(project, answers): --project NAME, else QARGI_PROJECT, else the stored project whose repository holds the current directory."""
    import paths
    pdir = os.path.join(paths.conf(), "projects")

    def answers(n):
        try:
            with open(os.path.join(pdir, n + ".json")) as f:
                d = json.load(f)
        except (OSError, ValueError):
            return None
        return d if isinstance(d, dict) else None
    if name is not None:
        if not PROJECT_RE.match(name) or answers(name) is None:
            raise Usage("render: no such project '%s' (qargi project list)" % name)
        return name, answers(name)
    name = os.environ.get("QARGI_PROJECT")
    if name and PROJECT_RE.match(name) and answers(name) is not None:
        return name, answers(name)
    here, best, blen = os.path.realpath(os.getcwd()), None, -1
    try:
        names = sorted(n[:-5] for n in os.listdir(pdir) if n.endswith(".json"))
    except OSError:
        names = []
    for n in names:
        a = answers(n)
        rp = ((a or {}).get("repo") or {}).get("path")
        rp = os.path.realpath(os.path.expanduser(rp)) if isinstance(rp, str) and rp else ""
        if rp and (here == rp or here.startswith(rp + os.sep)) and len(rp) > blen:
            best, blen = n, len(rp)
    if best is None:
        raise Usage("render: which project? give --project NAME, or run the verb inside a stored project's repository")
    return best, answers(best)


def setup(project, need_broker=True):
    """(project, Config, GateKey)."""
    name, answers = project_of(project)
    try:
        cfg = A.config_of(answers, name, need_broker)
    except A.ConfigError as e:
        raise Refused("RENDER_CONFIG", str(e)) from None
    return name, cfg, G.GateKey.load_or_create()


# ---------------------------------------------------------------------------------------------------------------------------- the envelopes kept

def envelopes_dir(create):
    """The open directory STATE/render-gate/envelopes, or None when it is not there and CREATE is not set."""
    with G._Dir(G.gate_dir()) as root:
        try:
            return root.sub("envelopes", create=create)
        except FileNotFoundError:
            return None


def stored_envelopes():
    """[(hex digest, the envelope's bytes)] of the envelopes kept, in the order of their digests. A kept envelope whose bytes do not hash to the
    name of its directory is refused (STATE_CORRUPT)."""
    d = envelopes_dir(False)
    if d is None:
        return []
    out = []
    with d:
        for n in sorted(x for x in os.listdir(d.fd) if HEX.match(x)):
            with d.sub(n, create=False) as e:
                data = e.read(ENVELOPE_FILE, limit=MAX_ENVELOPE)
            if data is None:
                continue
            try:
                rec = C.parse_record(data)
                ok = C.record_digest(rec) == "sha256:" + n
            except C.WireError:
                ok = False
            if not ok:
                raise G.GateError(G.STATE_CORRUPT, "%s/%s/%s is not the envelope its directory names" % (d.path, n, ENVELOPE_FILE))
            out.append((n, data))
    return out


def find_envelope(ident):
    """(hex digest, bytes) of the kept envelope IDENT names (its id, or a prefix of 8 or more hex digits of its digest)."""
    found = []
    for n, data in stored_envelopes():
        rec = C.parse_record(data)
        if rec.get("id") == ident or (PREFIX.match(ident) and n.startswith(ident)):
            found.append((n, data))
    if not found:
        raise Refused("ENVELOPE_UNKNOWN", "no envelope %s is kept (qargi render envelope list; qargi render envelope add FILE)" % ident)
    if len(found) > 1:
        raise Refused("ENVELOPE_AMBIGUOUS", "%s names %d envelopes kept (%s): name one by a prefix of its digest"
                      % (ident, len(found), ", ".join(n[:12] for n, _ in found)))
    return found[0]


def open_gate(cfg, key, data):
    """The gate of the kept envelope DATA, verified again against the owner pin, this gate's key and the pinned broker key."""
    return G.Gate.open(key, data, cfg.owner_pin, cfg.broker_key, cfg.broker())


def describe(rec, hexd):
    c, b, h, g, e = rec["caps"], rec["bounds"], rec["hosts"], rec["generator"], rec["estimate"]
    now = G.parse_time(G.now())
    window = ("expired" if now >= G.parse_time(rec["expires_at"]) else "not yet valid" if now < G.parse_time(rec["not_before"]) else "open")
    return ["envelope %s sha256:%s" % (rec["id"], hexd),
            "  work item %s, purpose %s" % (rec["work_item"], rec["purpose"]),
            "  generator %s (%s) model %s, operation %s, unit %s" % (g["pack"], g["pack_sha256"], g["model"], g["operation"], rec["unit"]),
            "  caps: %d units a call, %d in all, %d calls; bounds: %d images a call, tier %d, %d reference images, formats %s"
            % (c["per_call_units"], c["aggregate_units"], c["max_calls"], b["max_images_per_call"], b["max_mp_tier"], b["max_reference_images"],
               ", ".join(b["output_formats"])),
            "  hosts: submit %s; poll %s; download %s" % (", ".join(h["submit"]), ", ".join(h["poll"]), ", ".join(h["download"])),
            "  valid from %s to %s (%s)" % (rec["not_before"], rec["expires_at"], window),
            "  credential %s (%s, prepaid %s, automatic top-up %s, as the owner declares); ceiling %s"
            % (rec["credential"]["label"], rec["credential"]["kind"], "yes" if rec["credential"]["prepaid"]["declared"] else "no",
               "on" if rec["credential"]["prepaid"]["auto_top_up"] else "off", rec["ceiling"]["kind"]),
            "  estimate %s %s a unit as of %s (an estimate, never a cap and never what a call cost)" % (e["per_unit"], e["currency"], e["as_of"]),
            "  gate key %s; broker key %s; signed by %s (%s)" % (rec["gate_key"]["key_id"], rec["broker_key_id"], rec["signature"]["principal"],
                                                                rec["signature"]["key_id"])]


# ---------------------------------------------------------------------------------------------------------------------------- printing

def receipt_line(r):
    if r["kind"] == "stop":
        d = r["stop_detail"]
        return "receipt %d stop %s by %s (%s at %s); envelope %s" % (r["sequence"], r["code"], d["by"], d["code"],
                                                                     d["at_sequence"] if d["at_sequence"] is not None else "none", r["envelope_state"])
    if r["attempt_id"] is None:
        return "receipt %d %s %s; envelope %s" % (r["sequence"], r["kind"], r["code"], r["envelope_state"])
    outs = ", ".join("%s (%s, %d bytes)" % (o["slot"], o["media_type"], o["size"]) for o in r["outputs"]) or "none"
    u = r["units"]
    return ("receipt %d %s %s %s%s: units %s declared %s, derived %s, settled %d, reserved %d; delivery %s; outputs %s; envelope %s"
            % (r["sequence"], r["kind"], r["attempt_id"], r["status"], " %s" % r["code"] if r["code"] else "", u["unit"], u["declared"], u["derived"],
               u["settled"], u["reserved"], r["delivery"] or "none", outs, r["envelope_state"]))


def report_answer(answer, verb, attempt=None):
    """Print the checked answer of a launch, retransmission or status, and return the exit status: 0 when a receipt settled or the envelope
    holds the answer the broker gives, 1 when the broker refused or answered an unsigned error, 75 when a catch-up waits on the broker or, for
    a launch or retransmission (ATTEMPT is the attempt it sent), when no verified receipt of that attempt came back."""
    v = answer["verdict"]
    for r in answer["receipts"]:
        print(esc(receipt_line(r)))
    print("answer: %s%s" % (esc(answer.get("answer")), " %s" % esc(answer["code"]) if answer.get("code") else ""))
    print("verdict: %s; head %s" % (v["verdict"], v["head"] if v["head"] is not None else "none"))
    if v["verdict"] == "pending":
        print("the receipts need a catch-up from the broker's history, which cannot be read now: nothing past the gap is taken (qargi render status "
              "ENVELOPE catches up when the broker answers)")
        return EXIT_PENDING
    if answer.get("answer") == "error":
        say("render %s: the broker answered %s (unsigned, no receipt)" % (verb, answer.get("code") or "an error"))
        return EXIT_REFUSED
    if any(r["kind"] == "attempt" and r["status"] in ("refused", "unsupported") for r in answer["receipts"]):
        say("render %s: the broker refused the attempt (%s): nothing was rendered" %
            (verb, ", ".join(r["code"] for r in answer["receipts"] if r["kind"] == "attempt" and r["status"] in ("refused", "unsupported"))))
        return EXIT_REFUSED
    if attempt is not None and not any(r["attempt_id"] == attempt for r in answer["receipts"]):
        print("no receipt of attempt %s came back: nothing says what the broker did with it (qargi render status ENVELOPE %s asks again; "
              "qargi render retransmit sends the journaled launch again, byte for byte)" % (esc(attempt), esc(attempt)))
        say("render %s: no verified receipt of the attempt %s came back: the launch is not known to have settled" % (verb, esc(attempt)))
        return EXIT_PENDING
    return 0


def alert(a, verb, rec, hexd):
    """The owner alert of a failed check of section 12: the block on standard error and the audit line. Returns EXIT_ALERT."""
    v = a.verdict
    stop = ("sent and acknowledged by the broker" if a.acknowledged else
            "sent, not yet acknowledged: qargi render stop %s sends it again" % rec["id"] if a.sent else
            "not delivered: the broker cannot be reached; qargi render stop %s sends it" % rec["id"])
    lines = ["OWNER ALERT: a check of the render gate failed",
             "  envelope: %s sha256:%s" % (rec["id"], hexd),
             "  code: %s" % v["code"],
             "  sequence: %s" % (v["at_sequence"] if v["at_sequence"] is not None else "none (not a valid sequence)"),
             "  held head: %s" % (v["head"] if v["head"] is not None else "none"),
             "  render-stop/1: %s" % stop,
             "  what now: the gate sends no launch and no retransmission under this envelope until the broker acknowledges its stop; nothing that "
             "failed the check was taken. Look at the receipts (qargi render envelope show %s) and settle it with the broker's operator" % rec["id"]]
    sys.stderr.write("".join("qargi: %s\n" % esc(l) for l in lines))
    audit("render-alert", "verb=%s envelope=%s sha256=%s code=%s at_sequence=%s head=%s stop=%s" % (
        verb, rec["id"], hexd, v["code"], v["at_sequence"], v["head"], "acknowledged" if a.acknowledged else "sent" if a.sent else "not-delivered"))
    return EXIT_ALERT


# ---------------------------------------------------------------------------------------------------------------------------- the request

def library_copy(kind, name, work):
    """(copy directory, its skill-manifest/1 digest) of the approved pack NAME of the library's KIND directory (media or generators), copied once by
    descriptor into WORK: refused when it is missing, cannot be copied, is not approved or moved from its approval."""
    import medium as M
    import packs_check as PC
    import packs_manifest as PM
    import paths
    what = "medium" if kind == "media" else "generator"
    if not M.SLUG.match(name or ""):
        raise Usage("render launch: %s is not a pack name" % name)
    src = os.path.join(paths.conf(), "packs", kind, name)
    try:
        if not stat.S_ISDIR(os.lstat(src).st_mode):
            raise OSError
    except OSError:
        raise Refused("%s_UNKNOWN" % what.upper(), "no %s %s in the library (qargi %s list)" % (what, name, what)) from None
    base = os.path.join(work, kind)
    os.mkdir(base, 0o700)
    copy = os.path.join(base, name)
    bad = M.copy_pack(src, copy)
    if bad:
        raise Refused("%s_INVALID" % what.upper(), "the %s %s cannot be read: %s %s" % (what, name, bad["file"], bad["text"]))
    want, have = PC.approved_of(copy), PC.content_hash(copy)
    if not want or want != have:
        raise Refused("%s_UNAPPROVED" % what.upper(), "the %s %s is %s: only an approved pack is rendered with" % (what, name, "drift" if want else "unapproved"))
    fd = os.open(base, PM.DIR_FLAGS)
    try:
        row = PM.pack_of(fd, "skill", name)
    finally:
        os.close(fd)
    if not row or not row["manifest_sha256"]:
        raise Refused("%s_INVALID" % what.upper(), "the %s %s has no skill-manifest/1 digest (a file it holds breaks the rule)" % (what, name))
    return copy, "sha256:" + row["manifest_sha256"]


def load_medium(name, work, spec_raw, item):
    """(medium.json, its digest, the spec, item N's object) of the medium NAME, with the spec checked (its schema and every built-in check
    that gates) and N an item of it."""
    import medium as M
    copy, digest = library_copy("media", name, work)
    found, pack = M.lint(copy, name)
    if found:
        raise Refused("MEDIUM_INVALID", "the medium %s breaks %s in %s: %s" % (name, found[0]["rule"], found[0]["file"], found[0]["text"]))
    m, root = pack["medium"], pack["spec_root"]
    if "render" not in m:
        raise Refused("RENDER_REQUEST", "the medium %s has no render section: it does not say how an item of its spec is rendered" % name)
    spec, why = M.load_json(spec_raw, "the spec")
    bad = [("", why)] if why else []
    if not why:
        M.validate(spec, root, root, "", bad)
    if bad:
        raise Refused("SPEC_INVALID", "the spec does not match the medium's schema: %s %s" % (bad[0][0] or "the spec", bad[0][1]))
    for c in m["evidence"]["checks"]:
        if "run" in c:
            raise Refused("SPEC_UNCHECKED", "the medium %s declares an executable check (%s), which is not run in this stage, so no spec of it is "
                                            "checked and none is rendered" % (name, c["name"]))
        if M.gates(c):
            result, _, findings = M.run_builtin(c, spec)
            if result != "pass":
                raise Refused("SPEC_INVALID", "the spec fails the check %s of the medium %s%s (qargi medium check %s SPEC_FILE)"
                              % (c["name"], name, ": %s %s" % (findings[0]["where"], findings[0]["text"]) if findings else "", name))
    items = [v for _, v in M.path_values(spec, m["render"]["items"])]
    entries = items[0] if len(items) == 1 and isinstance(items[0], list) else None
    if entries is None or not 1 <= item <= len(entries):
        raise Refused("ITEM_UNKNOWN", "the spec has %s %s; --item %d is not one of them (counted from 1)"
                      % (len(entries) if entries is not None else "no", m["render"]["items"], item))
    return m, digest, spec, entries[item - 1]


def load_generator(name, work):
    """(generator.json, its skill-manifest/1 digest) of the approved generator NAME, valid and with the broker rules."""
    import generator as GEN
    copy, digest = library_copy("generators", name, work)
    found, pack = GEN.lint(copy, name)
    if found:
        raise Refused("GENERATOR_INVALID", "the generator %s breaks %s in %s: %s" % (name, found[0]["rule"], found[0]["file"], found[0]["text"]))
    g = pack["generator"]
    if "rules" not in g:
        raise Refused("PACK_UNSUPPORTED", "the generator %s states no broker rules (generator-rules/1): it cannot be rendered through the broker" % name)
    return g, digest


def field_problem(name, f, v):
    """Why the value V breaks the typed request field F (generator-rules/1), or None."""
    t, p = f["type"], f["params"]
    if t == "string":
        if not isinstance(v, str) or not p["min_length"] <= len(v) <= p["max_length"]:
            return "%s is a string of %d to %d characters" % (name, p["min_length"], p["max_length"])
    elif t == "integer":
        if isinstance(v, bool) or not isinstance(v, int) or not p["minimum"] <= v <= p["maximum"] or v % p.get("multiple_of", 1):
            return "%s is a whole number from %d to %d%s" % (name, p["minimum"], p["maximum"],
                                                              " in multiples of %d" % p["multiple_of"] if p.get("multiple_of", 1) != 1 else "")
    elif t == "enum":
        if not isinstance(v, str) or v not in p["values"]:
            return "%s is one of %s" % (name, ", ".join(p["values"]))
    else:
        return "%s is a references field, which a medium's render section does not fill" % name
    return None


def build_body(m, g, spec, entry):
    """The request body of one item: each field of the medium's render.request from the spec (the item's field for a path through items[]) or
    the pack's const, then the whole body against the generator's typed request fields (closed: BODY_FIELD_NOT_ALLOWED, BODY_INVALID)."""
    import medium as M
    r, fields = m["render"], g["request"]["fields"]
    body = {}
    for name in sorted(r["request"]):
        src = r["request"][name]
        f = fields.get(name)
        if f is None:
            raise Refused("BODY_FIELD_NOT_ALLOWED", "the medium maps %s, which is not a request field of the generator %s (%s)"
                          % (name, g["name"], ", ".join(sorted(fields))))
        if "const" in src:
            if f["type"] not in ("integer", "enum"):
                raise Refused("RENDER_REQUEST", "the medium gives %s a const, and a const fills an integer or enum field only (the generator's %s is %s)"
                              % (name, name, f["type"]))
            body[name] = src["const"]
            continue
        p = src["from"]
        if not M.under(p, m["egress"]["allowed"]):
            raise Refused("RENDER_EGRESS", "%s would send %s, which the medium's egress does not allow to leave the machine" % (name, p))
        prefix = r["items"] + "[]."
        vals = M.path_values(entry, p[len(prefix):]) if p.startswith(prefix) else M.path_values(spec, p)
        if len(vals) != 1 or isinstance(vals[0][1], bool) or not isinstance(vals[0][1], (str, int)):
            raise Refused("RENDER_REQUEST", "%s from %s: the item holds no single string or whole number there" % (name, p))
        body[name] = vals[0][1]
    for name in sorted(fields):
        if fields[name]["required"] and name not in body:
            raise Refused("BODY_INVALID", "the generator %s requires %s, and the medium's render section does not give it" % (g["name"], name))
    for name in sorted(body):
        why = field_problem(name, fields[name], body[name])
        if why:
            raise Refused("BODY_INVALID", "%s (the generator %s's request field)" % (why, g["name"]))
    return body


def derive(g, body):
    """(images, the largest tier of one image, worst-case units) of BODY under the pack's derivation per-image-tier/1: each image counts
    ceil(width x height / tier_pixels), and the request counts its images."""
    d = g["units"]["derivation"]
    count, w, h = body[d["count_field"]], body[d["width_field"]], body[d["height_field"]]
    tier = -(-(w * h) // d["tier_pixels"])
    return count, tier, count * tier


def plan_launch(env, m, mdigest, g, gdigest, body, spec_raw, item):
    """The arguments of Gate.launch for BODY, once the launch is one the broker accepts without a contradiction (section 6.2, A5, in its order):
    the pack, the model, the operation, the endpoint (an https origin in both hosts.submit and hosts.poll and among the pack's hosts, the pack's
    path), the bounds (images, tier, references, format), the unit, the per-call cap and the declared units (the derived ones). The envelope's
    window is checked too (A7). Each is refused here, before a launch is signed or journaled, with the code the broker would answer."""
    gen = env["generator"]
    if gen["pack"] != g["name"] or gen["pack_sha256"] != gdigest:
        raise Refused("PACK_MISMATCH", "the envelope names the generator %s (%s), and this is %s (%s)" % (gen["pack"], gen["pack_sha256"], g["name"], gdigest))
    if gen["model"] not in [x["id"] for x in g["models"]]:
        raise Refused("MODEL_NOT_ALLOWED", "the envelope's model %s is not a model of the generator %s" % (gen["model"], g["name"]))
    if gen["operation"] != g["operation"]["kind"]:
        raise Refused("OPERATION_MISMATCH", "the envelope's operation %s is not the generator's %s" % (gen["operation"], g["operation"]["kind"]))
    hosts = [x for x in env["hosts"]["submit"] if x in env["hosts"]["poll"] and x in g["service"]["hosts"]]
    if not hosts:
        raise Refused("HOST_NOT_ALLOWED", "no host of the envelope is a submit and a poll host and a host of the generator %s" % g["name"])
    count, tier, units = derive(g, body)
    b, d, lim = env["bounds"], g["units"]["derivation"], g["limits"]
    refs = sum(len(body.get(n) or []) for n in g["request"]["reference_fields"])
    if count > b["max_images_per_call"] or count > g["units"]["max_per_request"]:
        raise Refused("BOUND_IMAGES", "%d images, and the envelope allows %d a call" % (count, b["max_images_per_call"]))
    if tier > b["max_mp_tier"] or tier > lim["max_mp_tier"]:
        raise Refused("BOUND_SIZE", "an image of tier %d (%d x %d over %d pixels a tier), above the tier %d the envelope or the pack allows"
                      % (tier, body[d["width_field"]], body[d["height_field"]], d["tier_pixels"], min(b["max_mp_tier"], lim["max_mp_tier"])))
    if refs > b["max_reference_images"]:
        raise Refused("BOUND_REFERENCES", "%d reference images, above the envelope's %d" % (refs, b["max_reference_images"]))
    fmt = body[g["request"]["format_field"]]
    if fmt not in b["output_formats"]:
        raise Refused("BOUND_FORMAT", "the format %s is not among the envelope's %s" % (fmt, ", ".join(b["output_formats"])))
    if env["unit"] != g["units"]["enforced"]:
        raise Refused("UNIT_MISMATCH", "the envelope counts %s, and the generator %s" % (env["unit"], g["units"]["enforced"]))
    if units > env["caps"]["per_call_units"]:
        raise Refused("CAP_PER_CALL", "the request derives %d %s units, above the envelope's %d a call" % (units, env["unit"], env["caps"]["per_call_units"]))
    now = G.parse_time(G.now())
    if not G.parse_time(env["not_before"]) <= now < G.parse_time(env["expires_at"]):
        raise Refused("ENVELOPE_EXPIRED", "the envelope is valid from %s to %s" % (env["not_before"], env["expires_at"]))
    bounds = (m["generator_needs"] or {}).get("constraints") or {}
    for k, field in (("width", d["width_field"]), ("height", d["height_field"])):
        if k in bounds and not bounds[k]["min"] <= body[field] <= bounds[k]["max"]:
            raise Refused("MEDIUM_BOUNDS", "%s %d is outside the medium's %s bounds (%d to %d)" % (field, body[field], k, bounds[k]["min"], bounds[k]["max"]))
    if m["generator_needs"]["modality"] != g["modality"]:
        raise Refused("RENDER_REQUEST", "the medium needs a generator of %s, and %s makes %s" % (m["generator_needs"]["modality"], g["name"], g["modality"]))
    mtype = lim["media_types"].get(fmt)
    if mtype not in EXT:
        raise Refused("BOUND_FORMAT", "the format %s has no media type the gate takes (image/png, image/jpeg)" % fmt)
    if mtype not in m["produce"].get("output_media_types", []):
        raise Refused("MEDIUM_MEDIA_TYPE", "the generator %s makes the format %s as %s, which the medium %s does not render (produce.output_media_types: %s)"
                      % (g["name"], fmt, mtype, m["name"], ", ".join(m["produce"].get("output_media_types", [])) or "none"))
    spec_sha = C.bytes_digest(spec_raw)
    medium = {"name": m["name"], "sha256": mdigest, "spec_sha256": spec_sha}
    intent = "intent-" + hashlib.sha256("\n".join([m["name"], mdigest, spec_sha, str(item), g["name"], gdigest, gen["model"]]).encode()).hexdigest()[:24]
    attempt = "att-" + os.urandom(8).hex()
    return dict(attempt_id=attempt, intent_id=intent, operation={"kind": g["operation"]["kind"], "wall_clock_seconds": OPERATION_SECONDS},
                endpoint={"origin": "https://" + hosts[0], "path": g["transport"]["submit"]["path"]}, body=body, worst_case_units=units,
                output_slots=[{"slot": "%s-image-%d" % (intent, i), "media_types": [mtype]} for i in range(1, count + 1)], medium=medium)


# ---------------------------------------------------------------------------------------------------------------------------- the verbs

def take(args, flags):
    words, vals = [], {}
    i = 0
    while i < len(args):
        a = args[i]
        if a in flags:
            if a in vals or i + 1 >= len(args):
                raise Usage("%s %s" % (a, "is given twice" if a in vals else "needs a value"))
            vals[a] = args[i + 1]
            i += 2
            continue
        if a.startswith("-"):
            raise Usage("unknown option %s" % a)
        words.append(a)
        i += 1
    return words, vals


def cmd_key(args):
    if args:
        raise Usage("usage: qargi render key")
    k = G.GateKey.load_or_create()
    print(k.public_line())
    print("key id: %s" % k.key_id)
    print("an envelope names it as gate_key: %s" % json.dumps(k.envelope_member(), sort_keys=True))
    return 0


def cmd_envelope(args):
    if not args or args[0] not in ("add", "list", "show"):
        raise Usage("usage: qargi render envelope add FILE | list | show ENVELOPE [--project P]")
    verb, rest = args[0], args[1:]
    words, vals = take(rest, ("--project",))
    if len(words) != {"add": 1, "list": 0, "show": 1}[verb]:
        raise Usage("usage: qargi render envelope add FILE | list | show ENVELOPE [--project P]")
    project, cfg, key = setup(vals.get("--project"))
    if verb == "add":
        import artifact
        try:
            data = artifact.read_file(words[0], MAX_ENVELOPE, "the envelope file")
        except OSError as e:
            raise Refused("ENVELOPE_UNREADABLE", "%s cannot be read (%s)" % (words[0], e.strerror or e)) from None
        rec = G.verify_envelope(data, cfg.owner_pin, key, cfg.broker_key["key_id"])
        canon = C.canonical(rec)
        hexd = C.record_digest(rec)[len("sha256:"):]
        with open_gate(cfg, key, canon) as gate, gate.dir.lock():
            have = gate.dir.read(ENVELOPE_FILE, limit=MAX_ENVELOPE)
            if have is None:
                gate.dir.write_atomic(ENVELOPE_FILE, canon)
        audit("render-envelope-add", "project=%s envelope=%s sha256=%s %s" % (project, rec["id"], hexd, "present" if have is not None else "new"))
        print("%s envelope %s sha256:%s (verified: signed by the pinned owner key, names this gate's key and the pinned broker key)"
              % ("present" if have is not None else "stored", rec["id"], hexd))
        for line in describe(rec, hexd)[2:]:
            print(esc(line))
        return 0
    if verb == "list":
        kept = stored_envelopes()
        if not kept:
            print("no envelope kept (qargi render envelope add FILE)")
            return 0
        for hexd, data in kept:
            rec = C.parse_record(data)
            try:
                with open_gate(cfg, key, data) as gate:
                    st = gate.state()
                state = "%s, head %s%s%s" % (st["envelope_state"], st["head"]["sequence"] if st["head"] else "none",
                                             ", stop %s not acknowledged" % st["qargi_stop"]["code"] if st["qargi_stop"] else "",
                                             ", catch-up to %d" % st["catch_up"] if st["catch_up"] else "")
            except G.GateError as e:
                state = "refused %s" % e.code
            print(esc("%-28s %s  %-10s %-18s %s %s  %s" % (rec.get("id"), hexd[:12], rec["generator"]["pack"], rec["generator"]["model"], rec["unit"],
                                                       rec["expires_at"], state)))
        return 0
    hexd, data = find_envelope(words[0])
    with open_gate(cfg, key, data) as gate:
        st = gate.state()
        v = gate._load()
    rec = gate.envelope
    for line in describe(rec, hexd):
        print(esc(line))
    print("state: envelope %s; head %s; the gate's stop %s; catch-up %s" % (
        st["envelope_state"], "%d (%s)" % (st["head"]["sequence"], st["head"]["sha256"]) if st["head"] else "none",
        "%s at %s, not yet acknowledged" % (st["qargi_stop"]["code"], st["qargi_stop"]["at_sequence"]) if st["qargi_stop"] else "none",
        "to %d" % st["catch_up"] if st["catch_up"] else "none"))
    attempts = v.journal.entries
    print("attempts journaled: %d" % len(attempts))
    for a in sorted(attempts, key=lambda x: attempts[x]["launch"]["issued_at"]):
        e = attempts[a]
        ours = [v.held[s] for s in sorted(v.held) if v.held[s]["attempt_id"] == a]
        last = ours[-1] if ours else None
        print(esc("  %s intent %s launch %s; %s" % (a, e["intent_id"], e["launch_sha256"],
                                                   receipt_line(last) if last else "no verified receipt yet (qargi render status %s %s)" % (rec["id"], a))))
    return 0


def cmd_launch(args):
    words, vals = take(args, ("--medium", "--spec", "--item", "--generator", "--project"))
    usage = "usage: qargi render launch ENVELOPE --medium NAME --spec FILE --item N --generator PACK [--project P]"
    if len(words) != 1 or not all(k in vals for k in ("--medium", "--spec", "--item", "--generator")):
        raise Usage(usage)
    if not re.fullmatch(r"[1-9][0-9]{0,5}", vals["--item"]):
        raise Usage("render launch: --item is the number of an item, counted from 1")
    item = int(vals["--item"])
    project, cfg, key = setup(vals.get("--project"))
    import medium as M
    try:
        spec_raw = M.read_spec(vals["--spec"])
    except OSError as e:
        raise Refused("SPEC_UNREADABLE", "the spec file %s cannot be read (%s)" % (vals["--spec"], e.strerror or e)) from None
    hexd, data = find_envelope(words[0])
    work = tempfile.mkdtemp(prefix="qargi-render.")
    try:
        m, mdigest, spec, entry = load_medium(vals["--medium"], work, spec_raw, item)
        g, gdigest = load_generator(vals["--generator"], work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    body = build_body(m, g, spec, entry)
    with open_gate(cfg, key, data) as gate:
        plan = plan_launch(gate.envelope, m, mdigest, g, gdigest, body, spec_raw, item)
        try:
            res = gate.launch(**plan)
        except G.OwnerAlert as a:
            return alert(a, "launch", gate.envelope, hexd)
        broker = gate.broker
    launch = res["launch"]
    audit("render-launch", "project=%s envelope=%s attempt=%s intent=%s launch=%s units=%d %s" % (
        project, gate.envelope["id"], launch["attempt_id"], launch["intent_id"], C.record_digest(launch), launch["declared"]["worst_case_units"],
        "sent" if res["answer"] is not None else "pending"))
    print("launch %s (intent %s, item %d of %s) under envelope %s" % (launch["attempt_id"], launch["intent_id"], item, esc(vals["--spec"]),
                                                                     gate.envelope["id"]))
    print("  journaled %s; body %s; %d %s units declared (the worst case the pack derives); slots %s" % (
        C.record_digest(launch), launch["request"]["sha256"], launch["declared"]["worst_case_units"], launch["declared"]["unit"],
        ", ".join(s["slot"] for s in launch["output_slots"])))
    if res["answer"] is None:
        print("the broker cannot be reached (%s): the launch is journaled and waits; send it again, byte for byte, with qargi render retransmit %s %s"
              % (esc(getattr(broker, "why_last", None) or "unreachable"), gate.envelope["id"], launch["attempt_id"]))
        return EXIT_PENDING
    rc = report_answer(res["answer"], "launch", launch["attempt_id"])
    if rc == 0:
        for r in res["answer"]["receipts"]:
            if r["attempt_id"] == launch["attempt_id"]:
                for o in r["outputs"]:
                    print("next: qargi render fetch %s %s %s --to DIR" % (gate.envelope["id"], launch["attempt_id"], o["slot"]))
    return rc


def gate_for(args, flags, usage, n):
    words, vals = take(args, ("--project",) + flags)
    if len(words) not in n:
        raise Usage(usage)
    project, cfg, key = setup(vals.get("--project"))
    hexd, data = find_envelope(words[0])
    return words, vals, project, cfg, key, hexd, data


def cmd_status(args):
    words, vals, project, cfg, key, hexd, data = gate_for(args, (), "usage: qargi render status ENVELOPE [ATTEMPT] [--project P]", (1, 2))
    with open_gate(cfg, key, data) as gate:
        if len(words) == 2:
            try:
                ans = gate.status(words[1])
            except G.OwnerAlert as a:
                return alert(a, "status", gate.envelope, hexd)
            return report_answer(ans, "status")
        st = gate.state()
        if st["catch_up"] is not None:
            try:
                v = gate.verify([])
            except G.OwnerAlert as a:
                return alert(a, "status", gate.envelope, hexd)
            st = gate.state()
            if v["verdict"] == "pending":
                print("catch-up to %d waits: the broker's history cannot be read now" % st["catch_up"])
    print("envelope %s sha256:%s: %s; head %s; the gate's stop %s; catch-up %s" % (
        gate.envelope["id"], hexd, st["envelope_state"], st["head"]["sequence"] if st["head"] else "none",
        "%s, not yet acknowledged" % st["qargi_stop"]["code"] if st["qargi_stop"] else "none", st["catch_up"] if st["catch_up"] else "none"))
    return EXIT_PENDING if st["catch_up"] is not None else 0


def cmd_retransmit(args):
    words, vals, project, cfg, key, hexd, data = gate_for(args, (), "usage: qargi render retransmit ENVELOPE ATTEMPT [--project P]", (2,))
    with open_gate(cfg, key, data) as gate:
        try:
            res = gate.retransmit(words[1])
        except G.OwnerAlert as a:
            return alert(a, "retransmit", gate.envelope, hexd)
        broker = gate.broker
    audit("render-retransmit", "project=%s envelope=%s attempt=%s launch=%s %s" % (project, gate.envelope["id"], words[1], C.record_digest(res["launch"]),
                                                                                    "sent" if res["answer"] is not None else "pending"))
    print("retransmit %s under envelope %s: the journaled launch %s, byte for byte" % (words[1], gate.envelope["id"], C.record_digest(res["launch"])))
    if res["answer"] is None:
        print("the broker cannot be reached (%s): the launch waits; retransmit it later" % esc(getattr(broker, "why_last", None) or "unreachable"))
        return EXIT_PENDING
    return report_answer(res["answer"], "retransmit", words[1])


def cmd_stop(args):
    words, vals, project, cfg, key, hexd, data = gate_for(args, (), "usage: qargi render stop ENVELOPE [--project P]", (1,))
    with open_gate(cfg, key, data) as gate, gate.dir.lock():
        try:
            pending = gate.stop_request()
            if pending is None:
                v = gate._load()
                head = max(v.held) if v.held else None
                if head is not None and v.held[head]["envelope_state"] == "stopped":
                    print("the envelope %s is stopped already (receipt %d): the gate holds no stop to send, and none is raised" % (gate.envelope["id"], head))
                    return 0
                record = G.build_stop(gate.key, gate.ref, OWNER_STOP, head)
                gate.journal.append("stop", {"record": record, "head": head})
                audit("render-stop", "project=%s envelope=%s code=%s at_sequence=%s" % (project, gate.envelope["id"], OWNER_STOP, head))
                print("raised render-stop/1 %s at %s under envelope %s: no launch is sent under it until the broker acknowledges the stop"
                      % (OWNER_STOP, head if head is not None else "none", gate.envelope["id"]))
            out = gate.send_stop()
        except G.OwnerAlert as a:
            return alert(a, "stop", gate.envelope, hexd)
    if out["acknowledged"]:
        print("the broker acknowledged every stop of the gate: the envelope is stopped (qargi render envelope show %s)" % gate.envelope["id"])
        return 0
    if not out["sent"]:
        print("the broker cannot be reached: the stop is journaled and waits; qargi render stop %s sends it again" % gate.envelope["id"])
        return EXIT_PENDING
    print("the stop was sent and is not yet acknowledged; qargi render stop %s sends it again" % gate.envelope["id"])
    return EXIT_REFUSED


def repo_root(d):
    p = os.path.realpath(d)
    while True:
        if os.path.lexists(os.path.join(p, ".git")):
            return p
        up = os.path.dirname(p)
        if up == p:
            return None
        p = up


def write_new(dfd, name, data):
    """'new' when NAME is written in the open directory DFD with DATA (mode 644, never over a file), 'present' when it holds DATA already."""
    try:
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o644, dir_fd=dfd)
    except FileExistsError:
        return "present" if same(dfd, name, data) else None
    try:
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
        os.fsync(fd)
    finally:
        os.close(fd)
    return "new"


def same(dfd, name, data):
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=dfd)
    except OSError:
        return False
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return False
        have = b""
        while len(have) <= len(data):
            b = os.read(fd, 65536)
            if not b:
                break
            have += b
        return have == data
    finally:
        os.close(fd)


def cmd_fetch(args):
    words, vals, project, cfg, key, hexd, data = gate_for(args, ("--to",), "usage: qargi render fetch ENVELOPE ATTEMPT SLOT --to DIR [--project P]", (3,))
    import artifact
    import jsonkind as K
    if "--to" not in vals:
        raise Usage("usage: qargi render fetch ENVELOPE ATTEMPT SLOT --to DIR [--project P]")
    out_dir = vals["--to"]
    if os.path.islink(out_dir) or not os.path.isdir(out_dir):
        raise Refused("FETCH_DIR", "%s is not a directory (a link is not followed)" % out_dir)
    attempt, slot = words[1], words[2]
    with open_gate(cfg, key, data) as gate:
        try:
            res = gate.output(attempt, slot)
        except G.OwnerAlert as a:
            return alert(a, "fetch", gate.envelope, hexd)
        if res["answer"] == "error":
            raise Refused(res["code"] or "BROKER_ERROR", "the broker answered %s for %s %s (unsigned, no bytes)" % (res["code"] or "an error", attempt, slot))
        v = gate._load()
    env = gate.envelope
    entry = v.journal.entries[attempt]
    ours = [v.held[s] for s in sorted(v.held) if v.held[s]["attempt_id"] == attempt]
    r = ours[-1]
    meta, body = res["output"], res["body"]
    mtype = meta["media_type"]
    if mtype not in EXT or mtype not in artifact.LIMITS:
        raise Refused("FETCH_MEDIA_TYPE", "the output is %s, which the artifact store does not keep" % mtype)
    launch = entry["launch"]
    item = "%s.%s" % (slot, EXT[mtype])
    doc = {"schema": 1, "kind": PRODUCTION_KIND, "envelope": launch["envelope"], "attempt_id": attempt, "intent_id": entry["intent_id"],
           "launch_sha256": entry["launch_sha256"], "receipt": {"sequence": r["sequence"], "sha256": C.record_digest(r)}, "slot": slot,
           "output": {"sha256": meta["sha256"][len("sha256:"):], "size": meta["size"], "media_type": mtype},
           "generator": dict(launch["generator"]), "medium": dict(launch["medium"])}
    prod = (json.dumps(doc, indent=1, sort_keys=True) + "\n").encode("utf-8")
    bad = K.validate(K.registry_path(PRODUCTION_KIND), prod)
    if bad:
        say("render fetch: the production record breaks its registry file at %s %s; nothing was written" % (bad[0][0], bad[0][1]))
        return EXIT_SOFTWARE
    root = repo_root(out_dir)
    path = os.path.relpath(os.path.join(os.path.realpath(out_dir), item), root) if root else item
    pointer = {"schema": 1, "kind": artifact.POINTER_KIND, "path": path, "sha256": doc["output"]["sha256"], "size": meta["size"], "media_type": mtype,
               "production_record_sha256": hashlib.sha256(prod).hexdigest(), "derived_from": []}
    ptr = (json.dumps(pointer, indent=1) + "\n").encode("utf-8")
    if artifact.pointer_findings(ptr)[1]:
        raise Refused("FETCH_POINTER", "the pointer of %s is not one the artifact check reads (its path %s must be printable names joined by /, none "
                                       "starting with a dot)" % (item, path))
    dfd = os.open(out_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        for name, want in ((item + PRODUCTION_SUFFIX, prod), (item + artifact.POINTER_SUFFIX, ptr)):
            if os.path.lexists(os.path.join(out_dir, name)) and not same(dfd, name, want):
                raise Refused("FETCH_EXISTS", "%s holds another %s: nothing was written over it" % (out_dir, name))
        try:
            stored, digest, width, height = artifact.keep(body, mtype, None, pointer["production_record_sha256"])
        except artifact.Bad as e:
            raise Refused("FETCH_FORMAT", "the output does not parse as %s (%s): it was not stored" % (mtype, e)) from None
        except artifact.Damaged as e:
            raise Refused("ARTIFACT_INDEX", "the index of the artifact store is damaged at %s: nothing was stored" % e.text()) from None
        except OSError as e:
            raise Refused("ARTIFACT_STORE", "the artifact store %s: %s" % (artifact.store_dir(), e.strerror or e)) from None
        got = [write_new(dfd, item + PRODUCTION_SUFFIX, prod), write_new(dfd, item + artifact.POINTER_SUFFIX, ptr)]
    finally:
        os.close(dfd)
    if None in got:
        raise Refused("FETCH_EXISTS", "%s holds another pointer or production record of %s: nothing was written over it" % (out_dir, item))
    audit("render-fetch", "project=%s envelope=%s attempt=%s slot=%s sha256=%s receipt=%d" % (project, env["id"], attempt, slot, digest, r["sequence"]))
    print("fetched %s %s of envelope %s: %d bytes, %s %dx%d, sha256 %s, as receipt %d signs it" % (attempt, slot, env["id"], meta["size"], mtype, width,
                                                                                                   height, digest, r["sequence"]))
    print("artifact store: %s" % ("stored" if stored == "new" else "present"))
    print("pointer: %s (%s)" % (os.path.join(out_dir, item + artifact.POINTER_SUFFIX), got[1]))
    print("production record: %s (%s), sha256 %s" % (os.path.join(out_dir, item + PRODUCTION_SUFFIX), got[0], pointer["production_record_sha256"]))
    return 0


VERBS = {"key": cmd_key, "envelope": cmd_envelope, "launch": cmd_launch, "status": cmd_status, "fetch": cmd_fetch, "retransmit": cmd_retransmit,
         "stop": cmd_stop}
USAGE = ("usage: qargi render key | envelope add FILE | envelope list | envelope show ENVELOPE | launch ENVELOPE --medium NAME --spec FILE --item N "
         "--generator PACK | status ENVELOPE [ATTEMPT] | fetch ENVELOPE ATTEMPT SLOT --to DIR | retransmit ENVELOPE ATTEMPT | stop ENVELOPE [--project P]")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if not argv or argv[0] not in VERBS:
        sys.stderr.write(USAGE + "\n")
        return EXIT_USAGE
    verb = argv[0]
    if member_run():
        say("render %s is the lead's: the render gate signs with the lead's gate key, keeps the lead's journal and spends under the owner's envelope, "
            "and is not available in a member's run; report what should be rendered in your task output" % verb)
        return EXIT_USAGE
    try:
        return VERBS[verb](argv[1:])
    except Usage as e:
        say(str(e))
        return EXIT_USAGE
    except Refused as e:
        say("render %s: %s: %s; nothing was sent" % (verb, e.code, e.text) if verb in ("launch", "retransmit") else "render %s: %s: %s" % (verb, e.code, e.text))
        return EXIT_REFUSED
    except G.BrokerUnreachable as e:
        say("render %s: the broker cannot be reached (%s): nothing was taken; try again later" % (verb, e))
        return EXIT_PENDING
    except G.GateError as e:
        say("render %s: refused %s" % (verb, e))
        return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main())
