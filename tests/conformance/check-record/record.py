#!/usr/bin/env python3
"""Records of check-record/2 for the fixtures: read, made, signed and damaged, independently of any implementation (statement document).

    record.py statement FILE           print the statement that the envelope FILE carries
    record.py signature FILE           print the armored signature that the envelope FILE carries
    record.py hash FILE                print the hash of the record: the sha256 of its statement
    record.py commit FILE              print the oid of the subject
    record.py get FILE POINTER         print a value of the predicate (RFC 6901): a string raw, everything else as canonical JSON
    record.py put KEYFILE FILE         sign the statement on stdin and write the record FILE
    record.py edit KEYFILE FILE CODE   run the python CODE on the record FILE (the statement is s, its predicate r) and sign it again
    record.py damage KIND KEYFILE FILE change FILE into a file that is no record; KIND is a key of DAMAGE
    record.py damages                  print every KIND
    record.py pair LEDGER KEYFILE REPO COMMIT CHECKS ENV SANDBOX SANDBOX_SHA256
                                       append a pending record and its pass to the ledger, as the gate of another principal would
    record.py interrupt LEDGER KEYFILE KEYDIR
                                       append the interrupted fail of KEYDIR's last pending record; exit 3 when its seq is taken

edit and damage replace the file. The fixtures also import this file. Standard library and ssh-keygen only.
"""
import base64
import fcntl
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time

PAYLOAD_TYPE = "application/vnd.in-toto+json"
STATEMENT_TYPE = "https://in-toto.io/Statement/v1"
PREDICATE_TYPE = "https://qargi.rettware.com/check-record/v2"
NAMESPACE = "check-record/2"
DIRECTORY = "check-record-2"
NAME_RE = re.compile(r"[0-9]{4}\.(pending|pass|fail|aborted)\.json\Z")


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def b64(data):
    return base64.b64encode(data).decode("ascii")


def pae(body):
    return b"DSSEv1 %d %s %d %s" % (len(PAYLOAD_TYPE), PAYLOAD_TYPE.encode("ascii"), len(body), body)


def envelope(body, sig):
    return ('{"payload":"%s","payloadType":"%s","signatures":[{"keyid":"","sig":"%s"}]}' % (b64(body), PAYLOAD_TYPE, b64(sig))).encode("ascii")


def ssh_sign(keyfile, message, namespace=NAMESPACE):
    """The armored signature of MESSAGE as ssh-keygen writes it."""
    d = tempfile.mkdtemp(prefix=".crfx-sign.")
    try:
        path = os.path.join(d, "m")
        with open(path, "wb") as f:
            f.write(message)
        env = {k: v for k, v in os.environ.items() if k != "SSH_AUTH_SOCK"}
        p = subprocess.run(["ssh-keygen", "-q", "-Y", "sign", "-n", namespace, "-f", keyfile, path], env=env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        if p.returncode != 0:
            raise ValueError("ssh-keygen -Y sign failed: %s" % p.stderr.decode(errors="replace").strip())
        with open(path + ".sig", "rb") as f:
            return f.read()
    finally:
        shutil.rmtree(d, ignore_errors=True)


def signed(body, keyfile):
    return envelope(body, ssh_sign(keyfile, pae(body)))


def statement_of(data):
    return base64.b64decode(json.loads(data)["payload"], validate=True)


def signature_of(data):
    return base64.b64decode(json.loads(data)["signatures"][0]["sig"], validate=True)


def read(path):
    with open(path, "rb") as f:
        return f.read()


def load(path):
    """(statement as an object, hash of the record)"""
    body = statement_of(read(path))
    return json.loads(body), sha(body)


def record_hash(path):
    return sha(statement_of(read(path)))


def statement(commit, predicate):
    return {"_type": STATEMENT_TYPE, "subject": [{"digest": {"gitCommit": commit}}], "predicateType": PREDICATE_TYPE, "predicate": predicate}


def replace(path, data):
    """A new file in the place of PATH: another link to the old one keeps its bytes."""
    tmp = os.path.join(os.path.dirname(path) or ".", ".crfx.%d.%s" % (os.getpid(), os.path.basename(path)))
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def checks_digest(file_sha256, pins=()):
    return sha(canonical({"file_sha256": file_sha256, "pins": list(pins), "schema": "check-record/2"}))


def point(obj, pointer):
    for part in pointer.split("/")[1:]:
        part = part.replace("~1", "/").replace("~0", "~")
        obj = obj[int(part)] if isinstance(obj, list) else obj[part]
    return obj


def armor(blob, width=70):
    text = b64(blob)
    lines = [text[i:i + width] for i in range(0, len(text), width)]
    return ("-----BEGIN SSH SIGNATURE-----\n%s\n-----END SSH SIGNATURE-----\n" % "\n".join(lines)).encode("ascii")


def unarmor(sig):
    return base64.b64decode(b"".join(sig.split(b"\n")[1:-2]), validate=True)


def strings(data):
    out = []
    while data:
        n = struct.unpack(">I", data[:4])[0]
        out.append(data[4:4 + n])
        data = data[4 + n:]
    return out


def with_reserved(sig, reserved):
    blob = unarmor(sig)
    parts = strings(blob[10:])
    parts[2] = reserved
    return armor(blob[:10] + b"".join(struct.pack(">I", len(p)) + p for p in parts))


def _text(change):
    def damage(data, keyfile):
        out = change(data.decode("ascii")).encode("ascii")
        if out == data:
            raise ValueError("the damage changed nothing")
        return out
    return damage


def _signature(change):
    def damage(data, keyfile):
        return envelope(statement_of(data), change(signature_of(data)))
    return damage


def _statement(change):
    def damage(data, keyfile):
        s = json.loads(statement_of(data))
        change(s)
        return signed(canonical(s), keyfile)
    return damage


def _high_s(sig):
    blob = unarmor(sig)
    s = int.from_bytes(blob[-32:], "little") + 2 ** 252 + 27742317777372353535851937790883648493
    return armor(blob[:-32] + s.to_bytes(32, "little"))


def _two_signatures(text):
    one = re.search(r'\[(\{.*\})\]', text).group(1)
    return text.replace("[%s]" % one, "[%s,%s]" % (one, one))


def _unused_bits(text):
    return re.sub(r'(.)==("\}\]\})\Z', lambda m: chr(ord(m.group(1)) + 1) + "==" + m.group(2), text)


def _bare(data, keyfile):
    return envelope(statement_of(data), ssh_sign(keyfile, statement_of(data)))


def _namespace(namespace):
    def damage(data, keyfile):
        body = statement_of(data)
        return envelope(body, ssh_sign(keyfile, pae(body), namespace))
    return damage


def _spaced(data, keyfile):
    return signed(json.dumps(json.loads(statement_of(data)), sort_keys=True).encode("ascii"), keyfile)


# Most of them keep a signature that ssh-keygen -Y verify takes, so only the form that the statement document asks for refuses them.
DAMAGE = {
    "envelope-field": _text(lambda t: t[:-1] + ',"x":""}'),
    "envelope-order": _text(lambda t: re.sub(r'\A\{("payload":"[^"]*"),("payloadType":"[^"]*")', r'{\2,\1', t)),
    "envelope-space": _text(lambda t: t.replace('","payloadType', '", "payloadType')),
    "envelope-newline": _text(lambda t: t + "\n"),
    "two-signatures": _text(_two_signatures),
    "keyid": _text(lambda t: t.replace('"keyid":""', '"keyid":"qargi-00000000000000a1"')),
    "payload-type": _text(lambda t: t.replace(PAYLOAD_TYPE, "application/vnd.in-toto.v1+json")),
    "base64-padding": _text(lambda t: re.sub(r'==("\}\]\})\Z', r'\1', t)),
    "base64-bits": _text(_unused_bits),
    "armor": _signature(lambda s: armor(unarmor(s), 76)),
    "armor-tail": _signature(lambda s: s + b"x\n"),
    "reserved": _signature(lambda s: with_reserved(s, b"x")),
    "signature-s": _signature(_high_s),
    "no-signature": _text(lambda t: re.sub(r'\[\{.*\}\]', '[]', t)),
    "namespace": _namespace("check-record/1"),
    "namespace-other": _namespace("qargi-marshal"),
    "no-pae": _bare,
    "statement-space": _spaced,
    "statement-type": _statement(lambda s: s.update(_type="https://in-toto.io/Statement/v0.1")),
    "predicate-type": _statement(lambda s: s.update(predicateType="https://qargi.rettware.com/check-record/v3")),
    "subject-name": _statement(lambda s: s["subject"][0].update(name="commit")),
    "subject-digest": _statement(lambda s: s["subject"][0]["digest"].update(gitTree=s["predicate"]["key"]["tree"])),
    "two-subjects": _statement(lambda s: s["subject"].append(dict(s["subject"][0]))),
    "statement-field": _statement(lambda s: s.update(x=None)),
    "predicate-field": _statement(lambda s: s["predicate"].update(x=None)),
}


def put_new(path, data):
    """Write PATH under a temporary name first; exit 3 when it exists."""
    tmp = os.path.join(os.path.dirname(path), ".crfx.%d.%s" % (os.getpid(), os.path.basename(path)))
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.link(tmp, path)
    except FileExistsError:
        sys.exit(3)
    finally:
        os.unlink(tmp)


def append(ledger, keyfile, s):
    """Sign S as the next record of the ledger and write it as sections 9.2 and 9.4 of the ledger document say; exit 3 when its seq is taken."""
    r, k = s["predicate"], s["predicate"]["key"]
    root = os.path.join(ledger, DIRECTORY)
    kd = os.path.join(root, k["tree"], k["base"] or "root", k["checksDigest"], k["env"])
    os.makedirs(kd, exist_ok=True)
    fd = os.open(os.path.join(root, "append.lock"), os.O_RDWR | os.O_CREAT, 0o644)
    deadline = time.time() + 30
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if time.time() > deadline:
                raise ValueError("the append lock was not free within 30 s")
            time.sleep(0.05)
    names = [n for n in os.listdir(kd) if NAME_RE.match(n)]
    if any(int(n[:4]) == r["seq"] for n in names):
        sys.exit(3)
    r["prev"] = None
    if r["seq"] > 0:
        before = [n for n in names if int(n[:4]) == r["seq"] - 1]
        if len(before) != 1:
            raise ValueError("no single record of seq %d in %s" % (r["seq"] - 1, kd))
        r["prev"] = record_hash(os.path.join(kd, before[0]))
    head = os.path.join(root, "HEAD")
    r["ledgerSeq"], r["ledgerPrev"] = 0, None
    if os.path.exists(head):
        n, r["ledgerPrev"], _ = read(head).decode("ascii").split(" ")
        r["ledgerSeq"] = int(n) + 1
    known = [load(os.path.join(d, f)) for d, _, fs in os.walk(os.path.join(root, k["tree"])) for f in fs if NAME_RE.match(f)]
    named = {o["predicate"]["treePrev"] for o, _ in known}
    tips = sorted((o["predicate"]["startedAt"], h) for o, h in known if h not in named)
    r["treePrev"] = tips[-1][1] if tips else None
    body = canonical(s)
    path = os.path.join(kd, "%04d.%s.json" % (r["seq"], r["result"]))
    put_new(path, signed(body, keyfile))
    replace(head, ("%d %s %s\n" % (r["ledgerSeq"], sha(body), os.path.relpath(path, root))).encode("ascii"))
    os.close(fd)


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    p = subprocess.run(["git", "-C", repo] + list(args), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    if p.returncode != 0:
        raise ValueError("git %s failed: %s" % (" ".join(args), p.stderr.decode(errors="replace").strip()))
    return p.stdout.decode("ascii").strip()


def pair(ledger, keyfile, repo, commit, checks, env, sandbox, sandbox_sha256):
    commit, *parents = git(repo, "rev-list", "--parents", "-n", "1", commit).split()
    data = read(checks)
    steps, ignored = [], []
    for line in data.decode("ascii").split("\n"):
        if line.startswith("!ignored "):
            ignored.append(line[len("!ignored "):])
        elif line and not line.startswith("#"):
            name, _, command = line.partition(" ")
            steps.append({"name": name, "command": command, "result": "not-run", "exit": None, "seconds": None, "reason": None})
    s = statement(commit, {
        "result": "pending", "seq": 0, "runId": os.urandom(16).hex(), "parents": parents,
        "key": {"tree": git(repo, "rev-parse", commit + "^{tree}"), "base": parents[0] if parents else None,
                "checksDigest": checks_digest(sha(data)), "env": env},
        "checks": {"fileSha256": sha(data), "pins": [], "ignoredPaths": ignored},
        "steps": steps, "failedStep": None, "reason": None, "ignored": [],
        "runner": {"host": "crfx-forged", "sandbox": {"id": sandbox, "sha256": sandbox_sha256}, "shell": "bash -e -o pipefail -c",
                   "signer": read(keyfile + ".pub").decode("ascii").split()[2], "tool": "crfx-record/1"},
        "startedAt": now(), "endedAt": None, "log": None,
    })
    append(ledger, keyfile, s)
    s["predicate"].update(seq=1, result="pass", endedAt=now(), log={"sha256": sha(b""), "bytes": 0})
    for step in steps:
        step.update(result="pass", exit=0, seconds=0)
    append(ledger, keyfile, s)


def interrupt(ledger, keyfile, keydir):
    pending = sorted(n for n in os.listdir(keydir) if NAME_RE.match(n) and ".pending." in n)
    if not pending:
        raise ValueError("no pending record in %s" % keydir)
    s = load(os.path.join(keydir, pending[-1]))[0]
    s["predicate"].update(seq=s["predicate"]["seq"] + 1, result="fail", reason="interrupted", endedAt=now())
    append(ledger, keyfile, s)


def main(argv):
    mode, args = argv[0], argv[1:]
    out = sys.stdout.buffer
    if mode == "statement" and len(args) == 1:
        out.write(statement_of(read(args[0])))
    elif mode == "signature" and len(args) == 1:
        out.write(signature_of(read(args[0])))
    elif mode == "hash" and len(args) == 1:
        print(record_hash(args[0]))
    elif mode == "commit" and len(args) == 1:
        print(load(args[0])[0]["subject"][0]["digest"]["gitCommit"])
    elif mode == "get" and len(args) == 2:
        value = point(load(args[0])[0]["predicate"], args[1])
        out.write(value.encode("utf-8") if isinstance(value, str) else canonical(value))
    elif mode == "put" and len(args) == 2:
        replace(args[1], signed(sys.stdin.buffer.read(), args[0]))
    elif mode == "edit" and len(args) == 3:
        s = load(args[1])[0]
        exec(args[2], {"s": s, "r": s["predicate"]})
        replace(args[1], signed(canonical(s), args[0]))
    elif mode == "damage" and len(args) == 3:
        replace(args[2], DAMAGE[args[0]](read(args[2]), args[1]))
    elif mode == "pair" and len(args) == 8:
        pair(*args)
    elif mode == "interrupt" and len(args) == 3:
        interrupt(*args)
    elif mode == "damages" and not args:
        print("\n".join(sorted(DAMAGE)))
    else:
        sys.stderr.write(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.stderr.write(__doc__)
        sys.exit(2)
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, ValueError, KeyError, IndexError, TypeError) as e:
        sys.stderr.write("record.py: %s: %s\n" % (type(e).__name__, e))
        sys.exit(1)
