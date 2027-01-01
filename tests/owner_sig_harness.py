"""Test seam of lib/owner_sig.py sign() and accept(): injected by function argument only, never by an environment variable.
Test keys live in temporary directories; no agent, no ~/.ssh, no device."""
import base64
import io
import json
import os
import pty
import select
import shutil
import subprocess
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.realpath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(REPO, "lib"))
import owner_sig as O

PASSPHRASE = "owner test passphrase"


def owner_uid_mapped(text=None):
    """Is uid 0 mapped in this user namespace? True when that cannot be told. TEXT: a uid_map."""
    try:
        if text is None:
            with open("/proc/self/uid_map") as f:
                text = f.read()
        rows = [[int(n) for n in line.split()] for line in text.splitlines()]
        return not rows or any(inside <= 0 < inside + count for inside, _, count in rows)
    except (OSError, ValueError):
        return True


def unusable(tools=None, mapped=None):
    """Why a signature-tool case cannot run here, or None: only keygen-unsafe or git-unsafe with uid 0 unmapped skips."""
    if (owner_uid_mapped() if mapped is None else mapped):
        return None
    for tool in tools or (O.system_keygen, O.system_git):
        try:
            tool()
        except O.OwnerSigError as e:
            if e.code in ("keygen-unsafe", "git-unsafe"):
                return "the owner's signature tools are refused here, for uid 0 is not mapped in this user namespace: %s" % e
    return None


UNUSABLE = unusable()
needs_owner_tools = unittest.skipIf(UNUSABLE, UNUSABLE)


def _real(tool, name):
    """The tool the product takes; where it refuses one, the path by name, so a product case still meets the refusal."""
    try:
        return tool()
    except O.OwnerSigError:
        return "/usr/bin/" + name


REAL_KEYGEN = _real(O.system_keygen, "ssh-keygen")
REAL_GIT = _real(O.system_git, "git")
KEYGEN_ENV = {"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C", "TZ": "UTC"}  # no agent, no askpass


def context(**fields):
    base = dict(tool_root=REPO, installed_root=REPO, terminal=True, member_run=False, keygen=REAL_KEYGEN, qargi_dirs=[],
                uid=os.geteuid(), out=io.StringIO())
    base.update(fields)
    return O.SignContext(**base)


def _keygen(args, home):
    env = dict(KEYGEN_ENV, HOME=home)
    subprocess.run([REAL_KEYGEN] + args, env=env, check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def software_key(directory, passphrase=PASSPHRASE, name="owner", kind="ed25519"):
    path = os.path.join(directory, name)
    _keygen(["-q", "-t", kind, "-N", passphrase, "-C", "owner test key", "-f", path], directory)
    os.chmod(path, 0o600)
    with open(path + ".pub") as f:
        pub = " ".join(f.read().split()[:2])
    return path, pub


def decrypted_copy(path, dest, passphrase=PASSPHRASE):
    shutil.copyfile(path, dest)
    os.chmod(dest, 0o600)
    _keygen(["-q", "-p", "-P", passphrase, "-N", "", "-f", dest], os.path.dirname(dest))
    return dest


def _sstr(b):
    return len(b).to_bytes(4, "big") + b


def sk_stub(directory, name, vector_key):
    blob = base64.b64decode(vector_key["public"].split()[1])
    fields = blob[4 + int.from_bytes(blob[:4], "big"):]
    check = os.urandom(4)
    private = (check + check + _sstr(vector_key["type"].encode("ascii")) + fields + bytes([0x05]) + _sstr(os.urandom(64))
               + _sstr(b"") + _sstr(b"owner test sk key"))
    pad = 1
    while len(private) % 8:
        private += bytes([pad])
        pad += 1
    raw = (b"openssh-key-v1\x00" + _sstr(b"none") + _sstr(b"none") + _sstr(b"") + (1).to_bytes(4, "big") + _sstr(blob) + _sstr(private))
    text = base64.b64encode(raw).decode("ascii")
    path = os.path.join(directory, name)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(O.PRIVATE_BEGIN + "\n" + "\n".join(text[i:i + 70] for i in range(0, len(text), 70)) + "\n" + O.PRIVATE_END + "\n")
    return path


_STANDIN = r'''#!%(python)s -I
import json, os, stat, sys
CONF = %(conf)r
REAL = %(real)r
args = sys.argv[1:]
if args[:2] != ["-Y", "sign"]:
    os.execv(REAL, [REAL] + args)
with open(CONF) as f:
    conf = json.load(f)
def text(p):
    try:
        with open(p, "rb") as f:
            return f.read().decode("latin-1")
    except OSError:
        return None
key = args[args.index("-f") + 1]
rec = {"argv": args, "env": dict(os.environ), "cwd": os.getcwd(), "cwd_mode": stat.S_IMODE(os.stat(os.getcwd()).st_mode),
       "stdin_tty": os.isatty(0), "key": text(key), "key_mode": stat.S_IMODE(os.stat(key).st_mode), "payload": text(args[-1]),
       "display": text(conf["display"]) if conf.get("display") else None}
with open(conf["record"], "w") as f:
    json.dump(rec, f)
if "exit" in conf:
    sys.exit(conf["exit"])
if "answer" in conf:
    with open(args[-1] + ".sig", "w") as f:
        f.write(conf["answer"])
    sys.exit(0)
if "twin" in conf:
    ns = args[args.index("-n") + 1]
    os.dup2(os.open(os.devnull, os.O_WRONLY), 2)               # the real tool's "Signing file" lines are not the test's output
    os.execv(REAL, [REAL, "-Y", "sign", "-f", conf["twin"], "-n", ns, args[-1]])
sys.exit(0)
'''


class StandIn:
    def __init__(self, directory, display=None):
        self.dir = directory
        self.path = os.path.join(directory, "keygen-standin")
        self.conf_path = os.path.join(directory, "standin.json")
        self.record_path = os.path.join(directory, "standin-record.json")
        self.conf = {"record": self.record_path, "display": display}
        self._write()
        with open(self.path, "w") as f:
            f.write(_STANDIN % {"python": sys.executable, "conf": self.conf_path, "real": REAL_KEYGEN})
        os.chmod(self.path, 0o755)

    def _write(self):
        with open(self.conf_path, "w") as f:
            json.dump(self.conf, f)

    def _set(self, **kv):
        for k in ("answer", "twin", "exit"):
            self.conf.pop(k, None)
        self.conf.update(kv)
        self._write()
        return self

    def answer(self, armored):
        return self._set(answer=armored)

    def twin(self, path):
        return self._set(twin=path)

    def fail(self, status):
        return self._set(exit=status)

    def nothing(self):
        return self._set()

    def record(self):
        try:
            with open(self.record_path) as f:
                return json.load(f)
        except FileNotFoundError:
            return None

    def clear(self):
        try:
            os.unlink(self.record_path)
        except FileNotFoundError:
            pass


def plain_sign(directory, key, namespace, payload, name="payload"):
    path = os.path.join(directory, name)
    with open(path, "wb") as f:
        f.write(payload)
    _keygen(["-Y", "sign", "-f", key, "-n", namespace, path], directory)
    with open(path + ".sig", "rb") as f:
        return f.read()


def signers(root, lines):
    home = os.path.join(root, "qargi-home")
    os.makedirs(home, exist_ok=True)
    os.chmod(root, 0o755)
    os.chmod(home, 0o755)
    p = os.path.join(home, "owner_signers")
    with open(p, "w") as f:
        f.write("\n".join(lines) + "\n")
    os.chmod(p, 0o600)
    return O.read_signers(automated=(), root=root, home=home, root_uid=os.geteuid())


def in_pty(fn, typed=(), timeout=30):
    """(result, transcript) of FN in a child on a new pty; result is {"ok"}, {"code", "error"} or {"crash"}."""
    r, w = os.pipe()
    pid, fd = pty.fork()
    if pid == 0:
        status = 0
        try:
            os.close(r)
            try:
                out = {"ok": fn()}
            except O.OwnerSigError as e:
                out = {"code": e.code, "error": str(e)}
            except BaseException as e:
                out = {"crash": "%s: %s" % (type(e).__name__, e)}
            os.write(w, json.dumps(out).encode("utf-8"))
        except BaseException:
            status = 1
        finally:
            os._exit(status)
    os.close(w)
    transcript, pending, pos, deadline = b"", list(typed), 0, time.monotonic() + timeout
    try:
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                os.kill(pid, 9)
                raise AssertionError("the child on the pty did not finish within %d s; it showed: %r" % (timeout, transcript))
            ready, _, _ = select.select([fd], [], [], min(left, 0.2))
            if ready:
                try:
                    chunk = os.read(fd, 4096)
                except OSError:  # EIO: the child closed its side
                    chunk = b""
                if not chunk:
                    break
                transcript += chunk
            while pending:
                at = transcript.find(pending[0][0].encode("utf-8"), pos)
                if at < 0:
                    break
                pos = at + len(pending[0][0])
                os.write(fd, pending.pop(0)[1].encode("utf-8"))
    finally:
        os.waitpid(pid, 0)
        os.close(fd)
    data = b""
    while True:
        b = os.read(r, 65536)
        if not b:
            break
        data += b
    os.close(r)
    return (json.loads(data.decode("utf-8")) if data else {"crash": "no result"}), transcript.decode("utf-8", "replace")


if __name__ == "__main__":
    if not UNUSABLE:
        sys.exit(1)
    print("skip: " + UNUSABLE)
