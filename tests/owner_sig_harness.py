"""The test seam of lib/owner_sig.py's sign() and accept(): what a test injects, always by function argument (an owner_sig.SignContext), never by an
environment variable. There is no QARGI_OWNER_KEYGEN or any other variable that names the key tool, a terminal or a root.

  context(**fields)              a SignContext with test values: this checkout as both tool roots, a terminal, no member run, the real
                                 key tool (system_keygen()), no qargi directory, this user, output to a StringIO; FIELDS override any
                                 of them. The caller's environment is sign()'s own argument (environ=), as it is for every caller
  software_key(dir, passphrase=PASSPHRASE, name="owner")
                                 a software ssh-ed25519 test key made by the real ssh-keygen in DIR (encrypted unless PASSPHRASE is ""),
                                 mode 0600: (private path, public line)
  decrypted_copy(path, dest, passphrase=PASSPHRASE)   an unencrypted copy of a test key (the stand-in signs with it)
  sk_stub(dir, name, vector_key)  an OpenSSH private key file for one of the sk keys of tests/fixtures/owner-sig/vectors.json: the public
                                 key of the vector and a key handle of random bytes, as `ssh-keygen -t ed25519-sk` writes one. No device
                                 can use it; the stand-in answers with the fixed vector instead
  StandIn(dir)                   a stand-in key tool. `-Y sign` is recorded (arguments, environment, directory and its mode, whether
                                 stdin is a terminal, the key and payload files it was given, the display file's text at that moment)
                                 and then answered as configured: answer(TEXT) writes TEXT as the signature, twin(PATH) signs for real
                                 with the real ssh-keygen and the unencrypted key PATH, fail(N) exits N, nothing() writes no signature.
                                 Every other use (`-Y verify`) runs the real ssh-keygen with the same arguments.
  plain_sign(dir, key, namespace, payload, name="payload")
                                 the owner's laptop: the real `ssh-keygen -Y sign -f KEY -n NAMESPACE DIR/NAME` over PAYLOAD written to
                                 the file DIR/NAME, run as a person runs it there (no qargi code, no agent: a minimal environment); the
                                 bytes of the DIR/NAME.sig it wrote, which accept() takes in
  signers(root, lines)           the snapshot (owner_sig.read_signers) of an owner signers file with LINES, below a scratch root
  in_pty(fn, typed=(), timeout=30) -> (result, transcript)
                                 runs FN() in a child on a new pseudo-terminal (its stdin, stdout, stderr and controlling terminal), types
                                 each (WAIT, TEXT) of TYPED once WAIT has appeared in what the terminal showed, and returns FN's result
                                 (JSON) or its OwnerSigError code, with the bytes the terminal showed
Test keys are made in temporary directories and removed with them; no agent, no ~/.ssh and no device is used."""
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
import owner_sig as O  # noqa: E402

PASSPHRASE = "owner test passphrase"


def owner_uid_mapped(text=None):
    """Is uid 0, the owner of the system's tools, mapped in this user namespace? True when that cannot be told. TEXT: a uid_map."""
    try:
        if text is None:
            with open("/proc/self/uid_map") as f:
                text = f.read()
        rows = [[int(n) for n in line.split()] for line in text.splitlines()]
        return not rows or any(inside <= 0 < inside + count for inside, _, count in rows)
    except (OSError, ValueError):
        return True


def unusable(tools=None, mapped=None):
    """Why a case that needs the owner's signature tools cannot run here, or None. Only one thing is a reason: the product refuses the tool as keygen-unsafe or
    git-unsafe, and uid 0 is not mapped, so that every file of the system shows another owner. Any other refusal is no skip: the case runs, and fails."""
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
    """The tool the product takes. Where it refuses one, the path by its name: the tests' own key tool still works, and a case that asks the product meets the refusal."""
    try:
        return tool()
    except O.OwnerSigError:
        return "/usr/bin/" + name


REAL_KEYGEN = _real(O.system_keygen, "ssh-keygen")
REAL_GIT = _real(O.system_git, "git")
KEYGEN_ENV = {"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C", "TZ": "UTC"}     # no agent, no askpass: the tests' own key tool runs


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
    """VECTOR_KEY: an entry of vectors.json's keys (type, public, application)."""
    blob = base64.b64decode(vector_key["public"].split()[1])
    fields = blob[4 + int.from_bytes(blob[:4], "big"):]                # the key blob without its type string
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
        """The record of the last `-Y sign`, or None when the stand-in was not asked to sign."""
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
    """A snapshot of LINES as the home owner signers file below ROOT (a scratch directory of this user, mode 0755 down to the file)."""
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
    """(result, transcript) of FN run in a child on a new pseudo-terminal, as the module's header says. RESULT is {"ok": FN()} or
    {"code": the OwnerSigError code, "error": its text} or {"crash": text}."""
    r, w = os.pipe()
    pid, fd = pty.fork()
    if pid == 0:                                               # the child: a session leader whose controlling terminal is the pty
        status = 0
        try:
            os.close(r)
            try:
                out = {"ok": fn()}
            except O.OwnerSigError as e:
                out = {"code": e.code, "error": str(e)}
            except BaseException as e:                         # noqa: BLE001 (reported to the parent, which fails the test)
                out = {"crash": "%s: %s" % (type(e).__name__, e)}
            os.write(w, json.dumps(out).encode("utf-8"))
        except BaseException:                                  # noqa: BLE001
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
                except OSError:                                # EIO: the child closed its side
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


if __name__ == "__main__":                                    # for the shell tests: prints why the cases cannot run here (exit 0), or exits 1
    if not UNUSABLE:
        sys.exit(1)
    print("skip: " + UNUSABLE)
