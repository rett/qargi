#!/usr/bin/env python3
"""The render answers of a project and the broker of the render gate as a command. Standard library only.

  render.owner   {"principal": NAME, "fingerprint": "SHA256:..."}: the owner's pinned SSH key, the one principal and fingerprint every
                 render-envelope/1 must be signed by (render_codec.owner_check)
  render.broker  {"key": "ssh-ed25519 BASE64 [comment]", "command": [ARGV...], "timeout_seconds": N}: the broker's instance key, which signs
                 every receipt the gate takes, and how the gate reaches the broker (timeout_seconds optional, 1 to 3600, 120 when absent)

problems(value) is what `qargi project set|init|validate` says of a `render` answer (lib/project.sh validate), config_of(answers) the
configuration a render verb reads from a project's answers (ConfigError when it is missing or malformed). Both answers decide what the lead's
gate trusts and runs, so a member may not set them (lib/guard.py EXECUTED_ANSWERS).

CommandBroker is the transport to the broker while none is agreed: each gate request runs the command's argv as it is, with no shell (argv[0]
an absolute path), in a fixed small environment (ENV: no variable of the caller's reaches it), in a session of its own, with the signed
request as canonical JSON on its standard input and the broker's answer read from its standard output. The answer is bounded in bytes while
it is read, before anything decodes it: C.MAX_WIRE_BYTES for every request, the base64 of render_gate.MAX_OUTPUT_BYTES and a frame around it for
an output (OUTPUT_LIMIT); then render_codec.parse_wire parses it under the wire rules. A command that cannot be started, exits non-zero, runs past
its timeout (its whole process group is killed) or writes more than the bound is the broker unreachable (render_gate.BrokerUnreachable): the
render waits, and the identical signed launch is retransmitted later (formats.md section 11, rule 3). An answer that is not strict JSON is passed
on as MALFORMED_ANSWER, which is no object, so the gate's checks refuse it as they refuse any malformed answer. Nothing of the answer is trusted
here: render_gate checks every receipt and byte before the caller sees it."""
import base64
import os
import re
import select
import signal
import subprocess
import time

HERE = os.path.dirname(os.path.abspath(__file__))
import sys  # noqa: E402
sys.path.insert(0, HERE)
import render_codec as C  # noqa: E402
import render_gate as G  # noqa: E402

DEFAULT_SECONDS = 120
MAX_SECONDS = 3600
MAX_ARGS = 64
MAX_ARG = 4096
MAX_STDERR = 4096                       # the bytes of the command's standard error that are kept, the last ones, for the message
ENV = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "TZ": "UTC"}
OUTPUT_LIMIT = 4 * ((G.MAX_OUTPUT_BYTES + 2) // 3) + C.MAX_WIRE_BYTES       # an output answer: the base64 of the largest slot and its frame
MALFORMED_ANSWER = "MALFORMED_ANSWER"   # what an answer that is not strict JSON is passed on as: not an object, so every check refuses it
OWNER_KEYS = ("principal", "fingerprint")
BROKER_KEYS = ("key", "command", "timeout_seconds")
PRINCIPAL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@+-]{0,127}\Z")


class ConfigError(ValueError):
    """The render answers of the project cannot be used: the sentence says which and why."""


def _owner_problems(v):
    if not isinstance(v, dict) or set(v) != set(OWNER_KEYS):
        return ["render.owner: an object {principal, fingerprint}: the principal and the SSH fingerprint (SHA256:...) of the owner's key that signs "
                "the render envelopes"]
    out = []
    if not isinstance(v["principal"], str) or not PRINCIPAL.match(v["principal"]):
        out.append("render.owner.principal: the principal the owner signs as, as an allowed_signers line names it (owner@example.org)")
    if not isinstance(v["fingerprint"], str) or not G.RE_KEYID.fullmatch(v["fingerprint"]):
        out.append("render.owner.fingerprint: the SHA256 fingerprint of the owner's key as ssh-keygen -l prints it (SHA256: and 43 characters)")
    return out


def broker_public(line):
    """The 32-byte key of the broker's ssh-ed25519 public line, or ValueError: a key that is not canonically encoded or has small order proves
    nothing and is refused."""
    if not isinstance(line, str) or "\n" in line or "\0" in line:
        raise ValueError("not one line")
    public = C.public_from_ssh_line(line)
    if not C.ed25519_public_ok(public):
        raise ValueError("not a usable Ed25519 key (not canonically encoded, or of small order)")
    return public


def _broker_problems(v):
    if not isinstance(v, dict) or not {"key", "command"} <= set(v) or not set(v) <= set(BROKER_KEYS):
        return ["render.broker: an object {key, command[, timeout_seconds]}: the broker's ssh-ed25519 public key line, the argv of the command that "
                "reaches it, and the seconds a request may take (1 to %d, %d when absent)" % (MAX_SECONDS, DEFAULT_SECONDS)]
    out = []
    try:
        broker_public(v["key"])
    except ValueError as e:
        out.append("render.broker.key: the broker's public key as one line, ssh-ed25519 BASE64 [comment] (%s)" % e)
    cmd = v["command"]
    if not (isinstance(cmd, list) and 1 <= len(cmd) <= MAX_ARGS and all(isinstance(a, str) and a and len(a) <= MAX_ARG and "\0" not in a for a in cmd)):
        out.append("render.broker.command: the argv of the command, a list of 1 to %d non-empty strings (no shell reads it)" % MAX_ARGS)
    elif not os.path.isabs(cmd[0]):
        out.append("render.broker.command: its first word is the program's absolute path (no PATH lookup is made)")
    t = v.get("timeout_seconds", DEFAULT_SECONDS)
    if isinstance(t, bool) or not isinstance(t, int) or not 1 <= t <= MAX_SECONDS:
        out.append("render.broker.timeout_seconds: a whole number of seconds from 1 to %d" % MAX_SECONDS)
    return out


def problems(render):
    """What is wrong with the `render` answer of a project (None or absent: nothing; the verbs then say what to set)."""
    if render is None:
        return []
    if not isinstance(render, dict) or not set(render) <= {"owner", "broker"}:
        return ["render: an object {owner, broker} (the owner's pinned key, and the broker's key and command; qargi help render)"]
    out = []
    if "owner" in render:
        out += _owner_problems(render["owner"])
    if "broker" in render:
        out += _broker_problems(render["broker"])
    return out


class Config:
    """A project's render answers, checked: OWNER_PIN {principal, key_id}, BROKER_KEY {key_id, public (base64)}, COMMAND, TIMEOUT."""

    def __init__(self, owner_pin, broker_key, command, timeout):
        self.owner_pin, self.broker_key, self.command, self.timeout = owner_pin, broker_key, command, timeout

    def broker(self):
        return CommandBroker(self.command, self.timeout)


def config_of(answers, project="the project", need_broker=True):
    """The Config of the project's answers, or ConfigError naming the answer to set. Without NEED_BROKER the broker's answer may be absent (its
    key and command are then None): `render key` needs neither."""
    r = (answers or {}).get("render")
    bad = problems(r)
    if bad:
        raise ConfigError("the render answers of %s are not usable: %s" % (project, "; ".join(bad)))
    r = r or {}
    if "owner" not in r:
        raise ConfigError("%s has no render.owner answer, the owner's pinned key: qargi project set %s render.owner "
                          "'{\"principal\": \"PRINCIPAL\", \"fingerprint\": \"SHA256:...\"}'" % (project, project))
    if "broker" not in r:
        if need_broker:
            raise ConfigError("%s has no render.broker answer, the broker's key and command: qargi project set %s render.broker "
                              "'{\"key\": \"ssh-ed25519 ...\", \"command\": [\"/path/to/client\"]}'" % (project, project))
        return Config({"principal": r["owner"]["principal"], "key_id": r["owner"]["fingerprint"]}, None, None, DEFAULT_SECONDS)
    b = r["broker"]
    public = broker_public(b["key"])
    return Config({"principal": r["owner"]["principal"], "key_id": r["owner"]["fingerprint"]},
                  {"key_id": C.key_id(public), "public": base64.b64encode(public).decode()}, list(b["command"]),
                  b.get("timeout_seconds", DEFAULT_SECONDS))


class CommandBroker(G.Broker):
    """The gate's broker reached through a command (the module's description). WHY_LAST is the reason of the last unreachable call, for the message."""

    def __init__(self, command, timeout=DEFAULT_SECONDS):
        self.command, self.timeout, self.why_last = list(command), timeout, None

    def _unreachable(self, why):
        self.why_last = why
        raise G.BrokerUnreachable(why)

    def _run(self, data, limit):
        """The bytes the command writes to its standard output for DATA on its standard input; BrokerUnreachable for a command that cannot be
        started, exits non-zero, runs past the timeout or writes more than LIMIT bytes."""
        try:
            p = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=dict(ENV), cwd="/",
                                 close_fds=True, start_new_session=True, shell=False)
        except OSError as e:
            self._unreachable("the command %s cannot be started (%s)" % (self.command[0], e.strerror or e))
        deadline = time.monotonic() + self.timeout
        out, err, over = bytearray(), bytearray(), False
        pending = memoryview(data)
        fds = {p.stdout.fileno(): out, p.stderr.fileno(): err}
        win = p.stdin.fileno()
        os.set_blocking(win, False)
        try:
            while fds or pending:
                left = deadline - time.monotonic()
                if left <= 0:
                    self._kill(p)
                    self._unreachable("the command did not answer within %d seconds" % self.timeout)
                r, w, _ = select.select(list(fds), [win] if pending else [], [], min(left, 1.0))
                if w:
                    try:
                        n = os.write(win, pending[:65536])
                        pending = pending[n:]
                    except BrokenPipeError:
                        pending = memoryview(b"")
                    if not pending:
                        p.stdin.close()
                for fd in r:
                    chunk = os.read(fd, 1 << 16)
                    if not chunk:
                        del fds[fd]
                        continue
                    buf = fds[fd]
                    buf += chunk
                    if buf is out and len(out) > limit:
                        over = True
                        fds.clear()
                        break
                    if buf is err and len(err) > MAX_STDERR:
                        del err[:len(err) - MAX_STDERR]
                if over:
                    break
            if over:
                self._kill(p)
                self._unreachable("the command wrote more than %d bytes" % limit)
            try:
                rc = p.wait(max(0.0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                self._kill(p)
                self._unreachable("the command did not exit within %d seconds" % self.timeout)
        finally:
            for f in (p.stdin, p.stdout, p.stderr):
                try:
                    f.close()
                except OSError:
                    pass
        if rc != 0:
            tail = err.decode("utf-8", "replace").strip().splitlines()
            self._unreachable("the command exited %d%s" % (rc, ": " + tail[-1][:200] if tail else ""))
        return bytes(out)

    @staticmethod
    def _kill(p):
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            pass

    def _call(self, record, limit=C.MAX_WIRE_BYTES):
        raw = self._run(C.canonical(record), limit)
        try:
            return C.parse_wire(raw, limit)
        except C.WireError:
            return MALFORMED_ANSWER

    def launch(self, record):
        return self._call(record)

    def status(self, record):
        return self._call(record)

    def receipts(self, record):
        return self._call(record)

    def output(self, record):
        return self._call(record, OUTPUT_LIMIT)

    def stop(self, record):
        return self._call(record)
