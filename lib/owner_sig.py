#!/usr/bin/env python3
"""Owner signatures: the one place qargi accepts the owner's keys (hardware security keys of the types sk-ssh-ed25519@openssh.com and
sk-ecdsa-sha2-nistp256@openssh.com, or a software ssh-ed25519 key) and verifies what they sign: release files, signed release tags, the
check-record bootstrap commit and, later, grants. The automated signers (the marshal, the gate's check records, render envelopes) keep their
own parsers, which refuse sk types.

  read_signers(automated=..., root="/", home=None, root_uid=0) -> Signers
      The owner signers file, read once into a snapshot: /etc/qargi/owner_signers when it exists (every directory from ROOT down and the
      file owned by root, ROOT_UID), else HOME/owner_signers, HOME being the qargi home (~/.qargi or the configured one), every directory
      and the file owned by root or this user; flagged `unprotected`, because this user can rewrite it. Each directory is opened from its
      parent's descriptor without following a link and must not be writable by group or others; the file must be a regular file with one
      link, not writable by group or others. The bytes are read once, hashed (sha256) and parsed; every check of that verb uses those bytes.
      ROOT and ROOT_UID are function arguments for tests (a scratch root owned by the test's user): no environment variable relocates the
      file. AUTOMATED is the keys of the automated signers (automated_keys()); an owner line with one of them refuses the whole file.
  parse_signers(data) -> [Entry]          the grammar, one line per key (blank lines and lines starting with # are skipped):
          PRINCIPAL namespaces="NS[,NS]"[,valid-before="YYYYMMDD"] TYPE BASE64 [COMMENT]
      Options are one comma-separated field, as OpenSSH reads them. PRINCIPAL and each NS are literal tokens (no *, ?, ! or pattern list);
      every NS is a row of POLICY; valid-before is a real calendar date and means 00:00:00 UTC of that day. Refused: cert-authority and any
      other option, an option given twice, a certificate, webauthn or unknown key type, a key blob whose type is not the line's, a key given
      on two lines, a software key listed for a namespace whose row admits only sk keys, non-ASCII or a control character. Any refusal
      refuses the whole file (OwnerSigError signers-grammar, with the line number).
  parse_signature(armored) -> Sig         the exact SSHSIG wire contract (below); OwnerSigError naming what is wrong
  verify(message, armored, signers=, principal=, namespace=, application=, require_uv=False, now=None, keygen=None, git_object=False)
      -> receipt (dict). Refuses (OwnerSigError, code below) unless: NAMESPACE is a row of POLICY (`git` only with git_object=True: it is
      reserved for the structured tag and commit verifiers); the signature parses; its namespace is NAMESPACE; its key type is admitted by
      the row; a line of the snapshot lists that exact key for PRINCIPAL and NAMESPACE and its valid-before is after NOW; an sk key's
      application is APPLICATION; `ssh-keygen -Y verify` authenticates the same bytes against the same snapshot at the same time
      (-O verify-time) and names, on its `Good` line, the fingerprint of the key the parser read (sig-tool-key); and then the flags the
      parser read hold the row's mask. require_uv=True adds user verification (0x04) to the mask; it
      can only raise the requirement (a software key, which has no flags, is then refused).
  verify_object(git_dir, oid, kind, *, signers, principal, application, tag_name=None, target=None, now=None, keygen=None, git=None)
      -> receipt (dict)
      The owner's signature on a Git object named by its id (design section 5): KIND "tag", a signed release tag (TAG_NAME and TARGET
      required), or "commit", the signed bootstrap commit. OID is a full object id, never a ref, a name or an abbreviation. git (from
      the fixed list of system_git(), never from PATH) reads the object of the repository GIT_DIR with replacement objects off
      (--no-replace-objects and GIT_NO_REPLACE_OBJECTS=1), in an environment built from nothing (no GIT_* variable of the caller, no
      system or global configuration, no lazy fetch, no protocol allowed), from a private directory; a grafts file that is not empty
      refuses (object-grafts). The object id is recomputed from the type, the length and the raw bytes git returned and must be OID
      (object-id), so whatever configuration, alternate, helper or replacement of the subject repository supplied the bytes, a
      substitution does not pass; its length must name the repository's object format (sha1 or sha256). A tag must be an annotated tag
      object (object-type) whose header is exactly `object TARGET`, `type commit`, `tag TAG_NAME`, `tagger ...` (object-shape,
      object-target, object-tag-name); its message holds exactly one signature block, an SSH signature, the last bytes of the object;
      the payload is every byte before it (object-sig). A commit's header is tree, parents, author, committer, at most one encoding and
      exactly one signature header of its object format (gpgsig; gpgsig-sha256 in a sha256 repository), no other (mergetag among them);
      its message holds no signature block; the payload is the commit without that header, as git defines it. The signature is then
      checked by verify() in namespace git with git_object=True. SIGNERS, PRINCIPAL and APPLICATION are the caller's; the signers file,
      the key tool and git may not lie inside the subject repository or its work tree (object-trust). The receipt is verify()'s with
      object_id (OID, the id every consumer then uses: ref creation, push, publication), object_type, object_format, tag_name and target
      (tags), tree and parents (commits).
  tag_state(git_dir, oid, tag_name, target, *, signers, signers_refusal=None, principal=None, application=None, now=None, keygen=None,
            git=None) -> {state, code, why, oid, object_type, receipt, signers_path, unprotected, application_checked, principal_from}
      What the signature of a release tag is on this host, for the lines that show it (release status and plans, the upgrade plan); it is
      shown and refuses nothing. It never raises. It is verify_object()'s path: the same argument and trust checks and one read of OID by its
      id (_load_object()), then, for a signature, the same receipt (_object_receipt()). TAG_NAME and TARGET as for verify_object() (a name
      outside its rule is usage). SIGNERS is a snapshot of read_signers(), or None with SIGNERS_REFUSAL, the OwnerSigError read_signers()
      raised. STATE (TAG_STATES gives the words the lines print) and CODE, decided in this order (the object, then the signers file, then
      the signer, then verify()):
        not-checked   "not checked": the helper could not answer; CODE usage (the call, or a tag name outside the rule), object-read (git
                      refused the repository or has no such object), object-trust, git-missing, git-unsafe, keygen-missing, keygen-unsafe,
                      or error (an exception of the helper itself). It is never read as one of the four states below.
        unsigned      "unsigned": CODE lightweight, OID is the commit TARGET itself (a lightweight tag: no tag object, so no signature); or
                      annotated, a tag object of exactly TAG_NAME on exactly TARGET, of the shape verify_object() reads, whose message holds
                      no signature block
        not-verified  "does not verify": a signature block is there and fails, or the object is not the tag asked for; CODE is
                      verify_object()'s refusal: object-target (a commit that is not TARGET among them), object-tag-name, object-type,
                      object-shape, object-sig, object-id, object-grafts, sig-armor and the parser's codes, sig-namespace, sig-key (the
                      signature's key is not listed for git, or not for PRINCIPAL), sig-expired, sig-application, sig-invalid, sig-tool-key,
                      sig-flags
        no-key        "no key in use": a signature is there and nothing can check it on this host; CODE signers-missing, signers-unsafe,
                      signers-grammar or signers-not-distinct (the signers file is refused: SIGNERS_REFUSAL), no-git-key (no line lists
                      namespace git; with PRINCIPAL, no line lists git for it). Never unsigned and never signed. verify()'s
                      sig-principal (no line names the principal) is not reached: a given PRINCIPAL has passed the no-git-key check,
                      and without one the principal is a line's own; it would read does not verify.
                      no-git-key counts every line that names namespace git (for PRINCIPAL), whatever its state: where the only such lines
                      have expired or have a key type git does not admit, an existing tag reads does not verify with the exact code
                      (sig-expired, sig-type, sig-key), which says more. lib/release_sign.py signing-state, for a tag still to be made,
                      counts both (LISTED, those lines; KEYS, those accepted now) and says no-key-accepted there ('N listed, none
                      accepted now'); its no-git-key, LISTED 0, is the same as this one
        signed        "signed": the tag object OID verifies by its id, in namespace git, by a key the signers file lists now; RECEIPT is
                      verify_object()'s, which names the principal and the line
      Whose key: with PRINCIPAL and APPLICATION (a project's owner.principal and owner.application) verify() checks both, as verify-tag does
      (PRINCIPAL_FROM given). Without them (the installed tool, which no project owns) the principal is that of the one line that lists the
      signature's key for git (the grammar refuses a key given on two lines), and an sk key's application is its own, so it is not compared
      (PRINCIPAL_FROM line). APPLICATION_CHECKED: true when an sk key's application was compared with APPLICATION, false when it was not,
      null for a software key or without a receipt. SIGNERS_PATH and UNPROTECTED: the snapshot's, null when the file was refused.
  system_git(candidates=SYSTEM_GIT, root_uid=0) -> path    git for verify_object(), under the rules of system_keygen(); git-missing,
      git-unsafe
  check_distinct(entries, automated)      refuses (signers-not-distinct) an owner key that is also an automated signer's key
  automated_keys(conf=None, state=None, repo=None, extra=()) -> [(source, key)]   the automated signers' keys qargi knows on this host
  fingerprint(blob) -> "SHA256:..."       the OpenSSH fingerprint of a key blob
  system_keygen(candidates=SYSTEM_KEYGEN, root_uid=0) -> path
      The key tool: the first of a fixed list of system paths that exists (never a PATH lookup), as its real path, when the file and every
      directory to it (the path as written and its real path) are owned by ROOT_UID and not writable by group or others; OwnerSigError
      keygen-missing (none exists) or keygen-unsafe (the first that exists is not root's: no fallback to the next). KEYGEN, the default
      of verify(), is its answer at import (None when it refused). No environment variable names another tool.
  sign(key, namespace, payload, *, signers, principal, automated, environ, application=None, name=None, lines=(), git_object=False,
       now=None, context=None) -> (signature, receipt)
      The owner's signature (the armoured bytes ssh-keygen wrote) over PAYLOAD (bytes) with the private key file KEY in NAMESPACE, and
      the receipt verify() gives for it: one helper for release sign-tag, release file signing and grant issue. In order, before the
      device or the passphrase is asked: not in a member run, nor with QARGI_NESTED or QARGI_ACTOR in ENVIRON (sign-context); the code
      runs from the installed tool root (paths.installed_tool_root()), never from a checkout (sign-checkout); stdin is a terminal and the
      process has one (sign-terminal); the key tool is system_keygen()'s; the key file is an OpenSSH private key of an owner type
      (owner-key), its public key listed for PRINCIPAL and NAMESPACE in the snapshot SIGNERS and live at NOW, an sk key's application
      APPLICATION (the refusals of verify()), and not a key of AUTOMATED (as read_signers() takes it); a software key (R13) also
      passphrase-encrypted (its cipher is not none), a regular file of this user with one link and mode 0600 or stricter, outside every
      git work tree and repository, every member run directory and every qargi directory (home, config, state, the tool roots), else
      owner-key-unprotected. Then it prints what is signed, from the exact bytes (describe()), and runs `ssh-keygen -Y sign` on private
      copies of the key file and the payload (the bytes checked are the bytes signed) with an environment built from nothing
      (PATH=/usr/bin:/bin, HOME a private directory, TERM when it is a plain name, LANG=C, LC_ALL=C, TZ=UTC: no agent socket, askpass,
      security key provider or helper, LD_*, GIT_* or DISPLAY variable), on the caller's terminal: the PIN or passphrase prompt is
      ssh-keygen's own (sign-failed when it fails or times out). The signature must be by that key and is verified at once (verify(),
      with GIT_OBJECT); a signature that lacks the row's flags is refused (sig-flags), never returned.
      These checks prevent mistakes and substituted helpers; they do not authenticate the person (one OS user runs members, the lead
      and the owner's shell): the device's touch and PIN do, and a software key has only its passphrase.
      ENVIRON is the caller's environment (every caller passes its process environment): QARGI_NESTED and QARGI_ACTOR refuse, TERM is
      passed on when it is a plain name, nothing else of it is read. It is an argument because this module reads no environment of its
      own: its behaviour follows from its arguments, and no variable relocates or loosens anything.
      CONTEXT (SignContext) is for tests only (tests/owner_sig_harness.py injects the key tool, the terminal, the run and the roots
      through it); every other caller leaves it None, which reads the live process. accept() takes in a signature made elsewhere.
  accept(namespace, payload, armored, *, signers, principal, application=None, environ, git_object=False, now=None, context=None)
       -> (signature, receipt)
      The owner's signature ARMORED over PAYLOAD (bytes) in NAMESPACE, made on another machine (the owner's laptop, from a request file:
      `ssh-keygen -Y sign -n NAMESPACE FILE` over exactly these bytes) and brought back: the lead's or the owner's entry, never a member's.
      The checks of sign() without its terminal and key-file parts, in order: the same usage checks; not in a member run, nor with
      QARGI_NESTED or QARGI_ACTOR in ENVIRON (sign-context); the code runs from the installed tool root, never from a checkout
      (sign-checkout); the key tool is system_keygen()'s; a git payload is a tag or commit object (sign-payload). No terminal is needed and
      none is used, nothing is shown and no key file is read: the key is the one the signature carries. Then canonical_armor() of ARMORED
      and verify() of PAYLOAD with that armour (GIT_OBJECT, NOW): every rule of verify() holds (namespace, listed and live key, application,
      the key tool's verdict, the row's flags: touch and PIN for git and release files, so an sk signature without the PIN flag is refused,
      sig-flags). An automated signer's key cannot pass: read_signers() refuses a signers file that lists one. Returns the canonical armour
      (the bytes a caller stores or appends to a tag object, whatever line ends the file had) and verify()'s receipt with
      origin "request"; a software key's note adds "signed elsewhere" (the rules sign() applies to a software key file cannot be checked for
      a key on another machine). CONTEXT as for sign() (tests only).
  canonical_armor(armored) -> bytes       a signature file's text (bytes or str, at most MAX_ARMOR, 16 KiB, before anything is removed)
      as ssh-keygen writes it: a CR at the end of a line is removed, and blank lines (empty or only spaces and tabs) before and after the
      armour; then exactly one armour (two BEGIN lines: sig-armor), parsed by parse_signature() (its armour and wire rules, a CR left
      inside a line among them) and armoured again with 70-character base64 lines and LF line ends. The armour is not signed, the blob in
      it is, so this changes no signed byte.
  describe(namespace, payload, *, key=None, principal, name=None, lines=(), key_file=None) -> [str]
      The display sign() prints before it signs: the namespace, the key (and KEY_FILE), the payload's size and sha256, and from the
      bytes: a tag's object, type, tag and tagger, a commit's tree, parents, author and committer (git; any other payload is refused,
      sign-payload), the file NAME (release files; required), the record's text (grants); then the caller's LINES (project, version,
      merge parents, push destinations, the grant in words). Every character outside printable ASCII, and the backslash, is shown
      escaped (\\xNN). With no KEY (a request: the signature is made elsewhere) the key line says so and what the signature must show
      (the row's flags for an sk key, or a listed software key where the row admits one); KEY_FILE needs a KEY (usage).
  parse_private_key(data) -> (cipher, Key)   the clear header of an OpenSSH private key file (openssh-key-v1, one key); nothing decrypted
  sk_probe(keygen=None) -> [(key type, None or why not)]    whether the key tool verifies the fixed signature of each sk type (SK_PROBES: one vector of each of
      tests/fixtures/owner-sig/vectors.json, copied here because an installed tool has no tests directory), through verify() as every caller does; keygen-missing or
      keygen-unsafe when there is no key tool. keygen_version(keygen) -> "10.6p2" or None   its OpenSSH version, from `ssh -V` of the client next to it.
      qargi doctor (owner-sk) and make doctor (`python3 -I lib/owner_sig.py sk-probe`) use them: by probe, never by version.
  signers_status(signers, now=None, answers=None, project=None) -> dict, status_text(doc) -> [str]
      The document of `qargi owner signers status` (kind qargi-owner-signers-status, schema 1): path, protected (the file under /etc/qargi; not the home file),
      sha256, checked_at, project, answers_checked and one entry per line: line, principal, key_type, key_fingerprint, application, software_key, namespaces,
      valid_before and accepted, for git, qargi-release-file/1 and grants, {namespace, accepted, why}. A line is accepted for a namespace when it lists it, its key
      type is one the row of POLICY admits and valid-before has not passed; with ANSWERS (the project's owner.principal, owner.application and
      owner.grant_application) its principal must be owner.principal and an sk key's application the answer of the row. Read only.
  main(argv) -> exit status    `owner signers status [--project NAME] [--json]` (bin/qargi runs this file for the command owner): 0 shown, 1 the signers file
      is refused (the code and the reason on standard error, nothing on standard output), 2 a wrong call or a project that is not stored; and `sk-probe`, the
      one line `ok: ...` or `expected: ...` of make doctor (always 0). It reads the file at its live place and has no root, home or key tool argument.

POLICY (design section 3; R2: PIN for release, touch for grants; R3: a software key never signs a grant):
  git                    tag objects and the bootstrap commit   sk-ed25519, sk-ecdsa, ssh-ed25519   sk: flags & 0x05 == 0x05
  qargi-release-file/1   detached release file signatures       sk-ed25519, sk-ecdsa, ssh-ed25519   sk: flags & 0x05 == 0x05
  qargi-grant/1          root grant records                     sk-ed25519, sk-ecdsa                flags & 0x01 == 0x01
OpenSSH does not enforce the flags of an SSHSIG (R1): `ssh-keygen -Y verify` accepts an sk signature with none, so qargi requires them
from the bytes ssh-keygen authenticated (the flags are inside the signed data: a raised flag breaks the signature). The flags attest what
the authenticator reported (presence 0x01, verification 0x04); they do not prove a PIN was typed for that very signature. A software
key shows no flags: its receipt says `software key: no touch or PIN`.
valid-before="D" ends a line at 00:00:00 UTC of D; ssh-keygen runs with TZ=UTC so it reads the date the same way (it ends the line one
second later, at the end of that second; the stricter reading of the two holds).

The receipt: schema qargi.owner-sig-receipt/1, principal, namespace, key_fingerprint, key_type, application (sk keys), flags and
flags_required (sk keys), counter, software_key, note, line (of the signers file), valid_before, message_sha256, signers_path,
signers_sha256, unprotected, verified_at (UTC). A key that is not listed is reported as `currently unlisted`.

SSHSIG wire contract: the armour is `-----BEGIN SSH SIGNATURE-----`, base64 lines, `-----END SSH SIGNATURE-----` (canonical base64, no
other armour type). The blob is "SSHSIG", uint32 version 1, then the strings publickey, namespace, reserved (empty), hash algorithm (sha256
or sha512) and signature, each length bounded and the blob consumed completely. The public key blob: ssh-ed25519 (string type, string
32-byte key), sk-ssh-ed25519@openssh.com (string type, string 32-byte key, string application), sk-ecdsa-sha2-nistp256@openssh.com
(string type, string "nistp256", string 65-byte uncompressed point on P-256, string application), consumed completely. The signature
string: string(algorithm), string(signature data), then for sk types one flags byte and exactly four counter bytes, and nothing after.
ssh-ed25519 and sk-ed25519 signature data is 64 bytes; sk-ecdsa signature data is exactly two minimal positive mpints r and s below the group
order. The algorithm must be the key's type. Certificates (*-cert-v01@openssh.com), webauthn-sk-ecdsa-sha2-nistp256@openssh.com and every
other kind are refused by name.

Refusal codes (OwnerSigError.code):
  signers-missing signers-unsafe signers-grammar signers-not-distinct
  sig-armor sig-malformed sig-kind sig-mismatch sig-namespace sig-reserved sig-type sig-principal sig-key sig-expired sig-application
  sig-invalid sig-tool-key sig-flags keygen-missing keygen-unsafe usage
  sign-checkout sign-terminal sign-context sign-payload sign-failed owner-key owner-key-unprotected
  object-read object-id object-grafts object-type object-shape object-target object-tag-name object-sig object-trust git-missing git-unsafe
"""
import base64
import datetime
import errno
import hashlib
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile

NS_GIT = "git"
NS_FILE = "qargi-release-file/1"
NS_GRANT = "qargi-grant/1"

ED = "ssh-ed25519"
SK_ED = "sk-ssh-ed25519@openssh.com"
SK_EC = "sk-ecdsa-sha2-nistp256@openssh.com"
WEBAUTHN = "webauthn-sk-ecdsa-sha2-nistp256@openssh.com"
SK_TYPES = (SK_ED, SK_EC)
KEY_TYPES = (SK_ED, SK_EC, ED)

FLAG_UP = 0x01            # user presence: a touch
FLAG_UV = 0x04            # user verification: the authenticator reported a PIN or similar

POLICY = {
    NS_GIT: {"types": KEY_TYPES, "sk_flags": FLAG_UP | FLAG_UV, "application": "owner", "use": "tag objects and the bootstrap commit"},
    NS_FILE: {"types": KEY_TYPES, "sk_flags": FLAG_UP | FLAG_UV, "application": "owner", "use": "detached release file signatures"},
    NS_GRANT: {"types": SK_TYPES, "sk_flags": FLAG_UP, "application": "grant", "use": "root grant records"},
}
SOFTWARE_NOTE = "software key: no touch or PIN"

SYSTEM_PARTS = ("etc", "qargi", "owner_signers")
SIGNERS_NAME = "owner_signers"
RECEIPT_SCHEMA = "qargi.owner-sig-receipt/1"

MAX_SIGNERS = 64 * 1024   # bytes of the signers file
MAX_LINE = 4096
MAX_ARMOR = 16 * 1024
MAX_KEY_BLOB = 1024
MAX_SIG_BLOB = 1024
MAX_NAME = 64             # a key type or algorithm name
MAX_NS = 64
MAX_APP = 256
MAX_MPINT = 33
KEYGEN_TIMEOUT = 30

BEGIN = "-----BEGIN SSH SIGNATURE-----"
END = "-----END SSH SIGNATURE-----"
_ARMOR_LINE = re.compile(r"-----(BEGIN|END) ([A-Z0-9 ]+)-----\Z")
_B64_LINE = re.compile(r"[A-Za-z0-9+/=]{1,76}\Z")
_PRINCIPAL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@+-]{0,127}\Z")
_NS_TOKEN = re.compile(r"[a-z0-9][a-z0-9._+-]*(/[a-z0-9][a-z0-9._+-]*)*\Z")
_OPTION = re.compile(r'([A-Za-z][A-Za-z0-9-]*)(?:="([^"\\]*)")?')
_DATE = re.compile(r"[0-9]{8}\Z")
_PATTERN_CHARS = set("*?!,")

# P-256 (SEC 2): field prime, curve coefficient b (a = -3), group order
_P = 0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF
_B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
_N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551


class OwnerSigError(Exception):
    """A refusal: CODE is one of the codes of the module's header, the message says what was found."""

    def __init__(self, code, message):
        self.code = code
        super().__init__("%s: %s" % (code, message))


# ---- the key tool ---------------------------------------------------------------------------------------------------

SYSTEM_KEYGEN = ("/usr/bin/ssh-keygen", "/bin/ssh-keygen")


SYSTEM_GIT = ("/usr/bin/git", "/bin/git")


def _root_owned(path, what, uid, code="keygen-unsafe"):
    """OwnerSigError CODE unless PATH (stat follows links) is owned by UID and not writable by group or others."""
    try:
        st = os.stat(path)
    except OSError as e:
        raise OwnerSigError(code, "%s %s: cannot stat: %s" % (what, path, e.strerror or e)) from None
    if st.st_uid != uid:
        raise OwnerSigError(code, "%s %s is owned by uid %d, not %d" % (what, path, st.st_uid, uid))
    if st.st_mode & 0o022:
        raise OwnerSigError(code, "%s %s is writable by group or others (mode %o)" % (what, path, stat.S_IMODE(st.st_mode)))
    return st


def _system_tool(candidates, root_uid, what, name, missing, unsafe):
    """The real path of the first of CANDIDATES that exists, when it and every directory to it are ROOT_UID's and not writable by group
    or others; OwnerSigError MISSING (none exists) or UNSAFE (the first that exists is not safe: no fallback to the next)."""
    for cand in candidates:
        if not (isinstance(cand, str) and os.path.isabs(cand) and os.path.normpath(cand) == cand):
            raise OwnerSigError("usage", "a %s candidate is an absolute normal path, not %r" % (what, cand))
        if not os.path.lexists(cand):
            continue
        real = os.path.realpath(cand)
        for p in (cand, real):
            d = os.path.dirname(p)
            while True:
                _root_owned(d, "the directory", root_uid, unsafe)
                if d == os.path.dirname(d):
                    break
                d = os.path.dirname(d)
        st = _root_owned(real, "the " + what, root_uid, unsafe)
        if not stat.S_ISREG(st.st_mode):
            raise OwnerSigError(unsafe, "the %s %s is not a regular file" % (what, real))
        if not st.st_mode & 0o111:
            raise OwnerSigError(unsafe, "the %s %s is not executable" % (what, real))
        return real
    raise OwnerSigError(missing, "no %s at %s (the %s is taken from this fixed list, never from PATH)"
                        % (name, " or ".join(candidates), what))


def system_keygen(candidates=SYSTEM_KEYGEN, root_uid=0):
    """The real path of the key tool, as the module's header says; OwnerSigError keygen-missing or keygen-unsafe. CANDIDATES and ROOT_UID
    are arguments for tests only."""
    return _system_tool(candidates, root_uid, "key tool", "ssh-keygen", "keygen-missing", "keygen-unsafe")


def system_git(candidates=SYSTEM_GIT, root_uid=0):
    """The real path of git for verify_object(), under the rules of system_keygen(); OwnerSigError git-missing or git-unsafe. CANDIDATES
    and ROOT_UID are arguments for tests only."""
    return _system_tool(candidates, root_uid, "git tool", "git", "git-missing", "git-unsafe")


def _resolve_keygen():
    try:
        return system_keygen(), None
    except OwnerSigError as e:
        return None, e


KEYGEN, KEYGEN_REFUSAL = _resolve_keygen()   # resolved once, at import; verify(keygen=) and SignContext(keygen=) pass another (tests)


# ---- wire --------------------------------------------------------------------------------------------------------

class _Reader:
    """SSH wire values from BYTES; every read is bounded, and end() requires that nothing is left. WHAT names the level in errors."""

    def __init__(self, data, what):
        self.b, self.o, self.what = data, 0, what

    def _fail(self, why):
        raise OwnerSigError("sig-malformed", "%s: %s" % (self.what, why))

    def u8(self):
        if self.o + 1 > len(self.b):
            self._fail("truncated")
        v = self.b[self.o]
        self.o += 1
        return v

    def u32(self):
        if self.o + 4 > len(self.b):
            self._fail("truncated")
        v = int.from_bytes(self.b[self.o:self.o + 4], "big")
        self.o += 4
        return v

    def string(self, limit):
        n = self.u32()
        if n > limit:
            self._fail("a string of %d bytes, over its bound of %d" % (n, limit))
        if self.o + n > len(self.b):
            self._fail("truncated")
        v = self.b[self.o:self.o + n]
        self.o += n
        return v

    def name(self):
        raw = self.string(MAX_NAME)
        if not raw or not all(0x21 <= c <= 0x7E for c in raw):
            self._fail("a name that is not printable ASCII")
        return raw.decode("ascii")

    def mpint(self):
        raw = self.string(MAX_MPINT)
        if not raw:
            self._fail("an mpint of zero")
        if raw[0] & 0x80:
            self._fail("a negative mpint")
        if raw[0] == 0 and (len(raw) == 1 or not raw[1] & 0x80):
            self._fail("an mpint that is not minimally encoded")
        return int.from_bytes(raw, "big")

    def end(self):
        if self.o != len(self.b):
            self._fail("%d trailing bytes" % (len(self.b) - self.o))


def _refuse_kind(name, what):
    """OwnerSigError sig-kind naming why NAME (a key type or signature algorithm) is refused."""
    if name.endswith("-cert-v01@openssh.com"):
        raise OwnerSigError("sig-kind", "%s %s is a certificate: refused" % (what, name))
    if name == WEBAUTHN:
        raise OwnerSigError("sig-kind", "%s %s is a WebAuthn signature: reserved, not built, refused" % (what, name))
    raise OwnerSigError("sig-kind", "%s %s is not an owner key type (%s)" % (what, name, ", ".join(KEY_TYPES)))


def fingerprint(blob):
    """The OpenSSH SHA256 fingerprint of a public key blob."""
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode("ascii").rstrip("=")


def _on_p256(point):
    x = int.from_bytes(point[1:33], "big")
    y = int.from_bytes(point[33:65], "big")
    return x < _P and y < _P and (y * y - (x * x * x - 3 * x + _B)) % _P == 0


class Key:
    """A parsed owner public key: TYPE, PUBLIC (the 32-byte Ed25519 key or the 65-byte P-256 point), APPLICATION (sk types, else None),
    BLOB (the exact wire bytes) and FINGERPRINT."""

    def __init__(self, type_, public, application, blob):
        self.type, self.public, self.application, self.blob = type_, public, application, blob
        self.fingerprint = fingerprint(blob)

    @property
    def software(self):
        return self.type == ED


def parse_key_blob(blob, what="the key"):
    """A Key from an OpenSSH public key blob of one of the three owner types; OwnerSigError otherwise."""
    if len(blob) > MAX_KEY_BLOB:
        raise OwnerSigError("sig-malformed", "%s: a key blob over %d bytes" % (what, MAX_KEY_BLOB))
    r = _Reader(blob, what)
    t = r.name()
    if t not in KEY_TYPES:
        _refuse_kind(t, "key type")
    if t in (ED, SK_ED):
        public = r.string(MAX_KEY_BLOB)
        if len(public) != 32:
            r._fail("an Ed25519 key of %d bytes, not 32" % len(public))
    else:
        curve = r.string(MAX_NAME)
        if curve != b"nistp256":
            r._fail("the curve is not nistp256")
        public = r.string(MAX_KEY_BLOB)
        if len(public) != 65 or public[0] != 4:
            r._fail("a P-256 key that is not a 65-byte uncompressed point")
        if not _on_p256(public):
            r._fail("a P-256 key that is not a point of the curve")
    application = None
    if t in SK_TYPES:
        raw = r.string(MAX_APP)
        if not raw or not all(0x20 <= c <= 0x7E for c in raw):
            r._fail("an application that is empty or not printable ASCII")
        application = raw.decode("ascii")
    r.end()
    return Key(t, public, application, blob)


# ---- the signature -----------------------------------------------------------------------------------------------

class Sig:
    """A parsed SSHSIG: KEY (Key), NAMESPACE, HASH_ALG, ALG (the signature algorithm), DATA (the signature data: 64 bytes, or the two
    mpints of an sk-ecdsa signature), R and S (sk-ecdsa only), FLAGS and COUNTER (sk types only, else None), BLOB (the whole SSHSIG blob)."""


def _dearmor(armored):
    if isinstance(armored, (bytes, bytearray)):
        try:
            armored = bytes(armored).decode("ascii")
        except UnicodeDecodeError:
            raise OwnerSigError("sig-armor", "the signature is not ASCII") from None
    if not isinstance(armored, str):
        raise OwnerSigError("sig-armor", "the signature is not text")
    if len(armored) > MAX_ARMOR:
        raise OwnerSigError("sig-armor", "the signature is over %d bytes" % MAX_ARMOR)
    if not armored.isascii() or "\r" in armored:
        raise OwnerSigError("sig-armor", "the signature is not ASCII text with LF line ends")
    lines = armored.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if len(lines) < 3:
        raise OwnerSigError("sig-armor", "not an armoured signature")
    for edge, kind in ((lines[0], "BEGIN"), (lines[-1], "END")):
        m = _ARMOR_LINE.match(edge)
        if not m or m.group(1) != kind:
            raise OwnerSigError("sig-armor", "the armour's %s line is missing" % kind)
        if m.group(2) != "SSH SIGNATURE":
            raise OwnerSigError("sig-armor", "the armour type is %r, not 'SSH SIGNATURE'" % m.group(2))
    body = lines[1:-1]
    if any(not _B64_LINE.match(ln) for ln in body):
        raise OwnerSigError("sig-armor", "the armour holds a line that is not base64")
    text = "".join(body)
    try:
        blob = base64.b64decode(text, validate=True)
    except ValueError:
        raise OwnerSigError("sig-armor", "the armour is not base64") from None
    if base64.b64encode(blob).decode("ascii") != text:
        raise OwnerSigError("sig-armor", "the armour's base64 is not in its canonical spelling")
    return blob


def parse_signature(armored):
    """The Sig of an armoured SSHSIG, under the exact wire contract of the module's header; OwnerSigError (sig-armor, sig-malformed,
    sig-kind, sig-mismatch) otherwise. Nothing here authenticates: verify() runs ssh-keygen on the same bytes."""
    blob = _dearmor(armored)
    if not blob.startswith(b"SSHSIG"):
        raise OwnerSigError("sig-malformed", "the blob does not start with SSHSIG")
    r = _Reader(blob[6:], "the SSHSIG blob")
    version = r.u32()
    if version != 1:
        raise OwnerSigError("sig-malformed", "SSHSIG version %d, not 1" % version)
    key_blob = r.string(MAX_KEY_BLOB)
    ns_raw = r.string(MAX_NS)
    reserved = r.string(MAX_NS)
    hash_alg = r.string(MAX_NAME)
    sig_blob = r.string(MAX_SIG_BLOB)
    r.end()
    if reserved:
        raise OwnerSigError("sig-malformed", "the reserved field is not empty")
    if hash_alg not in (b"sha256", b"sha512"):
        raise OwnerSigError("sig-malformed", "the hash algorithm is not sha256 or sha512")
    try:
        namespace = ns_raw.decode("ascii")
    except UnicodeDecodeError:
        raise OwnerSigError("sig-malformed", "the namespace is not ASCII") from None
    if not _NS_TOKEN.match(namespace):
        raise OwnerSigError("sig-malformed", "the namespace %r is not a literal namespace" % namespace)
    key = parse_key_blob(key_blob, "the signature's key")

    s = _Reader(sig_blob, "the signature")
    alg = s.name()
    if alg not in KEY_TYPES:
        _refuse_kind(alg, "signature algorithm")
    if alg != key.type:
        raise OwnerSigError("sig-mismatch", "the signature algorithm %s is not the key type %s" % (alg, key.type))
    data = s.string(MAX_SIG_BLOB)
    out = Sig()
    out.r = out.s = out.flags = out.counter = None
    if key.type in (ED, SK_ED):
        if len(data) != 64:
            raise OwnerSigError("sig-malformed", "an Ed25519 signature of %d bytes, not 64" % len(data))
    else:
        d = _Reader(data, "the ECDSA signature")
        out.r, out.s = d.mpint(), d.mpint()
        d.end()
        if not (0 < out.r < _N and 0 < out.s < _N):
            raise OwnerSigError("sig-malformed", "an ECDSA integer outside 1..n-1")
    if key.type in SK_TYPES:
        out.flags = s.u8()
        out.counter = s.u32()
    s.end()
    out.key, out.namespace, out.hash_alg, out.alg, out.data, out.blob = key, namespace, hash_alg.decode("ascii"), alg, data, blob
    return out


# ---- the signers file ---------------------------------------------------------------------------------------------

class Entry:
    """One line of the owner signers file: LINENO, PRINCIPAL, NAMESPACES (tuple), VALID_BEFORE (an aware UTC datetime or None),
    VALID_BEFORE_TEXT, KEY (Key), COMMENT."""

    def __repr__(self):
        return "Entry(line %d, %s, %s, %s)" % (self.lineno, self.principal, ",".join(self.namespaces), self.key.fingerprint)


def _grammar(lineno, why):
    raise OwnerSigError("signers-grammar", "line %d: %s" % (lineno, why))


def _literal_principal(p, lineno):
    if set(p) & _PATTERN_CHARS:
        _grammar(lineno, "the principal %r is a pattern (wildcard, negation or list): principals are literal" % p)
    if not _PRINCIPAL.match(p):
        _grammar(lineno, "the principal %r is not a literal principal" % p)


def _options(text, lineno):
    """{name: value} of the one comma-separated options field."""
    out, i = {}, 0
    while True:
        m = _OPTION.match(text, i)
        if not m or m.end() == i:
            _grammar(lineno, "the options %r do not parse: name=\"value\" separated by commas" % text)
        name, value = m.group(1), m.group(2)
        low = name.lower()
        if low == "cert-authority":
            _grammar(lineno, "cert-authority is refused: an owner line names one key")
        if low not in ("namespaces", "valid-before"):
            _grammar(lineno, "the option %s is refused (only namespaces and valid-before)" % name)
        if name != low:
            _grammar(lineno, "the option %s is written in lower case" % name)
        if value is None:
            _grammar(lineno, "the option %s needs a quoted value" % name)
        if name in out:
            _grammar(lineno, "the option %s is given twice" % name)
        out[name] = value
        i = m.end()
        if i == len(text):
            return out
        if text[i] != ",":
            _grammar(lineno, "the options %r are not one comma-separated field" % text)
        i += 1


def _valid_before(text, lineno):
    if not _DATE.match(text):
        _grammar(lineno, "valid-before=%r is not YYYYMMDD" % text)
    try:
        d = datetime.date(int(text[:4]), int(text[4:6]), int(text[6:]))
    except ValueError:
        _grammar(lineno, "valid-before=%r is not a calendar date" % text)
    if d.year < 1970:
        _grammar(lineno, "valid-before=%r is before 1970" % text)
    return datetime.datetime(d.year, d.month, d.day, tzinfo=datetime.timezone.utc)


def parse_signers(data):
    """The entries of the owner signers file DATA (bytes), under the grammar of the module's header; OwnerSigError signers-grammar
    (naming the line) for the first refusal, signers-grammar when no line lists a key."""
    if not isinstance(data, (bytes, bytearray)):
        raise OwnerSigError("usage", "the signers are bytes")
    if len(data) > MAX_SIGNERS:
        raise OwnerSigError("signers-grammar", "the file is over %d bytes" % MAX_SIGNERS)
    try:
        text = bytes(data).decode("ascii")
    except UnicodeDecodeError:
        raise OwnerSigError("signers-grammar", "the file is not ASCII") from None
    entries, seen = [], {}
    for lineno, line in enumerate(text.split("\n"), 1):
        if len(line) > MAX_LINE:
            _grammar(lineno, "longer than %d characters" % MAX_LINE)
        if any((c < " " and c != "\t") or c == "\x7f" for c in line):
            _grammar(lineno, "a control character (a CR line end among them)")
        stripped = line.strip(" \t")
        if not stripped or stripped.startswith("#"):
            continue
        parts = re.split(r"[ \t]+", stripped)
        if len(parts) >= 2 and (parts[1] in KEY_TYPES or parts[1].endswith("@openssh.com") or parts[1].startswith(("ssh-", "ecdsa-"))):
            _grammar(lineno, "no options: an owner line needs namespaces=\"...\"")
        if len(parts) < 4:
            _grammar(lineno, "not PRINCIPAL OPTIONS TYPE BASE64 [COMMENT]")
        principal, opts_text, ktype, b64 = parts[:4]
        _literal_principal(principal, lineno)
        if "=" in ktype or ktype.lower() == "cert-authority":
            _grammar(lineno, "options separated by whitespace: OpenSSH reads one comma-separated options field "
                             "(namespaces=\"...\",valid-before=\"...\")")
        opts = _options(opts_text, lineno)
        if "namespaces" not in opts:
            _grammar(lineno, "no namespaces option")
        namespaces = opts["namespaces"].split(",")
        for ns in namespaces:
            if set(ns) & _PATTERN_CHARS:
                _grammar(lineno, "the namespace %r is a pattern: namespaces are literal" % ns)
            if not _NS_TOKEN.match(ns) or len(ns) > MAX_NS:
                _grammar(lineno, "the namespace %r is not a literal namespace" % ns)
            if ns not in POLICY:
                _grammar(lineno, "the namespace %r is not an owner namespace (%s)" % (ns, ", ".join(POLICY)))
        if len(set(namespaces)) != len(namespaces):
            _grammar(lineno, "a namespace is listed twice")
        vb = _valid_before(opts["valid-before"], lineno) if "valid-before" in opts else None
        if ktype not in KEY_TYPES:
            try:
                _refuse_kind(ktype, "key type")
            except OwnerSigError as e:
                _grammar(lineno, str(e).split(": ", 1)[1])
        try:
            blob = base64.b64decode(b64, validate=True)
        except ValueError:
            _grammar(lineno, "the key is not base64")
        if base64.b64encode(blob).decode("ascii") != b64:
            _grammar(lineno, "the key's base64 is not in its canonical spelling")
        try:
            key = parse_key_blob(blob, "the key")
        except OwnerSigError as e:
            _grammar(lineno, str(e).split(": ", 1)[1])
        if key.type != ktype:
            _grammar(lineno, "the line says %s but the key blob is %s" % (ktype, key.type))
        for ns in namespaces:
            if key.type not in POLICY[ns]["types"]:
                _grammar(lineno, "a %s key is listed for %s, which admits only %s (a software key never signs a grant)"
                         % (key.type, ns, ", ".join(POLICY[ns]["types"])))
        if key.blob in seen:
            _grammar(lineno, "the key of line %d is listed again" % seen[key.blob])
        seen[key.blob] = lineno
        e = Entry()
        e.lineno, e.principal, e.namespaces, e.valid_before, e.key = lineno, principal, tuple(namespaces), vb, key
        e.valid_before_text = opts.get("valid-before")
        e.comment = " ".join(parts[4:])
        entries.append(e)
    if not entries:
        raise OwnerSigError("signers-grammar", "no owner key is listed")
    return entries


class Signers:
    """One snapshot of the owner signers file: PATH, UNPROTECTED (the home file, which this user can rewrite), DATA (the bytes read),
    SHA256 (their hex digest) and ENTRIES."""

    def __init__(self, path, unprotected, data, entries):
        self.path, self.unprotected, self.data, self.entries = path, unprotected, bytes(data), entries
        self.sha256 = hashlib.sha256(self.data).hexdigest()


def _unsafe(path, why):
    raise OwnerSigError("signers-unsafe", "%s: %s" % (path, why))


def _check_dir(fd, path, uids):
    st = os.fstat(fd)
    if not stat.S_ISDIR(st.st_mode):
        _unsafe(path, "not a directory")
    if st.st_uid not in uids:
        _unsafe(path, "owned by uid %d, not %s" % (st.st_uid, " or ".join(str(u) for u in sorted(uids))))
    if st.st_mode & 0o022:
        _unsafe(path, "writable by group or others (mode %o)" % stat.S_IMODE(st.st_mode))


def _read_trusted(anchor, parts, uids):
    """The bytes of ANCHOR/PARTS..., walked from ANCHOR one directory descriptor at a time without following a link; None when a
    component does not exist. Every directory and the file must be owned by a uid of UIDS and not writable by group or others; the file
    must be a regular file with one link."""
    flags_dir = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    path = anchor
    try:
        fd = os.open(anchor, flags_dir)
    except FileNotFoundError:
        return None
    except OSError as e:
        _unsafe(anchor, "cannot open: %s" % (e.strerror or e))
    try:
        _check_dir(fd, path, uids)
        for name in parts[:-1]:
            path = os.path.join(path, name)
            try:
                nfd = os.open(name, flags_dir, dir_fd=fd)
            except FileNotFoundError:
                return None
            except OSError as e:
                if e.errno in (errno.ELOOP, errno.ENOTDIR):
                    _unsafe(path, "a link or not a directory")
                _unsafe(path, "cannot open: %s" % (e.strerror or e))
            os.close(fd)
            fd = nfd
            _check_dir(fd, path, uids)
        path = os.path.join(path, parts[-1])
        try:
            ffd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC, dir_fd=fd)
        except FileNotFoundError:
            return None
        except OSError as e:
            if e.errno == errno.ELOOP:
                _unsafe(path, "a link")
            _unsafe(path, "cannot open: %s" % (e.strerror or e))
        try:
            st = os.fstat(ffd)
            if not stat.S_ISREG(st.st_mode):
                _unsafe(path, "not a regular file")
            if st.st_nlink != 1:
                _unsafe(path, "has %d links, not one" % st.st_nlink)
            if st.st_uid not in uids:
                _unsafe(path, "owned by uid %d, not %s" % (st.st_uid, " or ".join(str(u) for u in sorted(uids))))
            if st.st_mode & 0o022:
                _unsafe(path, "writable by group or others (mode %o)" % stat.S_IMODE(st.st_mode))
            chunks, size = [], 0
            while True:
                b = os.read(ffd, 65536)
                if not b:
                    break
                chunks.append(b)
                size += len(b)
                if size > MAX_SIGNERS:
                    raise OwnerSigError("signers-grammar", "%s: over %d bytes" % (path, MAX_SIGNERS))
            return b"".join(chunks)
        finally:
            os.close(ffd)
    finally:
        os.close(fd)


def _parts_under(root, path):
    """The components of absolute PATH below ROOT; OwnerSigError usage when it is not below ROOT or has . or .. components."""
    if not (isinstance(root, str) and isinstance(path, str) and os.path.isabs(root) and os.path.isabs(path)
            and os.path.normpath(root) == root and os.path.normpath(path) == path):
        raise OwnerSigError("usage", "%r and %r must be absolute and normal" % (root, path))
    prefix = root if root == "/" else root + "/"
    if not path.startswith(prefix) or path == root:
        raise OwnerSigError("usage", "%s is not below %s" % (path, root))
    return path[len(prefix):].split("/")


def read_signers(*, automated, root="/", home=None, root_uid=0):
    """The owner signers snapshot (Signers), read as the module's header says; OwnerSigError signers-missing, signers-unsafe,
    signers-grammar or signers-not-distinct. AUTOMATED: the automated signers' keys (automated_keys()), or () where none can exist."""
    uid = os.geteuid()
    system = os.path.join(root, *SYSTEM_PARTS)
    _parts_under(root, system)                                # ROOT is absolute and normal
    if os.path.lexists(system):                               # it exists: it is the file, and it must be safe (no fallback)
        data = _read_trusted(root, SYSTEM_PARTS, {root_uid})
        if data is None:
            _unsafe(system, "removed while it was read")
        path, unprotected = system, False
    else:
        if home is None:
            import paths                                      # the configured qargi home (lib/paths.py)
            home = paths.live_root()
        home_parts = _parts_under(root, os.path.abspath(home))
        data = _read_trusted(root, tuple(home_parts) + (SIGNERS_NAME,), {root_uid, uid})
        path, unprotected = os.path.join(os.path.abspath(home), SIGNERS_NAME), True
        if data is None:
            raise OwnerSigError("signers-missing", "no owner signers file: neither %s nor %s" % (system, path))
    entries = parse_signers(data)
    check_distinct(entries, automated)
    return Signers(path, unprotected, data, entries)


# ---- the automated signers' keys ----------------------------------------------------------------------------------

MARSHAL_SIGNERS = (".signers", ".suite-signers")   # the ends of the file names in STATE/marshal that list the keys of automated signers (lib/marshal.sh signers, --suite)
_ANY_KEY_TYPE = re.compile(r"(ssh-|sk-|ecdsa-|webauthn-)[A-Za-z0-9@.-]+\Z")


def _keys_in_text(text):
    """The key blobs of TEXT: every `TYPE BASE64` pair of a line whose blob names TYPE (public key files, allowed signers lines)."""
    out = []
    for line in text.splitlines():
        tokens = line.split()
        for t, b in zip(tokens, tokens[1:]):
            if not _ANY_KEY_TYPE.match(t):
                continue
            try:
                blob = base64.b64decode(b, validate=True)
                if _Reader(blob, "key").name() == t:
                    out.append(blob)
            except (ValueError, OwnerSigError):
                continue
    return out


def _small_file(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        return os.read(fd, MAX_SIGNERS).decode("ascii", "replace")
    finally:
        os.close(fd)


def automated_keys(conf=None, state=None, repo=None, extra=()):
    """[(source, key)] of the automated signers qargi knows on this host: the public keys under CONF/credentials (the marshal's key, a
    grantee's key), every signers file of the marshal (MARSHAL_SIGNERS below STATE/marshal: the marshal keys whose records, and whose
    whole-suite runs on another host, are accepted here), the gate's REPO/.check-record/allowed_signers when REPO is
    given, and EXTRA (source, key) pairs (a render pin's fingerprint, a grant's grantee key). CONF and STATE default to lib/paths.py's."""
    if conf is None or state is None:
        import paths
        conf = paths.conf() if conf is None else conf
        state = paths.state() if state is None else state
    files = []
    for d, pred in ((os.path.join(conf, "credentials"), lambda n: n.endswith(".pub")),
                    (os.path.join(state, "marshal"), lambda n: n.endswith(MARSHAL_SIGNERS))):
        try:
            files += [os.path.join(d, n) for n in sorted(os.listdir(d)) if pred(n)]
        except OSError:
            pass
    if repo is not None:
        files.append(os.path.join(repo, ".check-record", "allowed_signers"))
    out = []
    for f in files:
        text = _small_file(f)
        if text is not None:
            out += [(f, blob) for blob in _keys_in_text(text)]
    return out + list(extra)


def _key_ids(key):
    """(fingerprints, raw Ed25519 keys) of one automated KEY: a blob, a public key or allowed signers line, or a SHA256: fingerprint."""
    if isinstance(key, (bytes, bytearray)):
        blobs = [bytes(key)]
    elif isinstance(key, str) and key.startswith("SHA256:"):
        return {key}, set()
    elif isinstance(key, str):
        blobs = _keys_in_text(key)
    else:
        raise OwnerSigError("usage", "an automated key is bytes or text")
    fps, raws = set(), set()
    for blob in blobs:
        fps.add(fingerprint(blob))
        try:
            r = _Reader(blob, "key")
            if r.name() in (ED, SK_ED):
                raws.add(r.string(MAX_KEY_BLOB))
        except OwnerSigError:
            pass
    return fps, raws


def check_distinct(entries, automated):
    """OwnerSigError signers-not-distinct when an owner key of ENTRIES is a key of AUTOMATED ((source, key) pairs or bare keys, as
    automated_keys() gives them): by fingerprint, and for the Ed25519 family by the raw public key, so the same key under another type
    is caught too. An owner key is never an automated key."""
    known = _known_automated(automated)
    for e in entries:
        source = _automated_source(e.key, known)
        if source is not None:
            raise OwnerSigError("signers-not-distinct", "line %d: the owner key %s is also a key of %s: an owner key is never an "
                                "automated signer's key" % (e.lineno, e.key.fingerprint, source))


def _known_automated(automated):
    """[(source, fingerprints, raw Ed25519 keys)] of AUTOMATED ((source, key) pairs or bare keys)."""
    known = []
    for item in automated:
        source, key = item if isinstance(item, tuple) else ("an automated signer", item)
        fps, raws = _key_ids(key)
        known.append((source, fps, raws))
    return known


def _automated_source(key, known):
    """The source of KNOWN (_known_automated()) whose key is KEY (Key), or None."""
    for source, fps, raws in known:
        if key.fingerprint in fps or (key.type in (ED, SK_ED) and key.public in raws):
            return source
    return None


# ---- verification -------------------------------------------------------------------------------------------------

def _utc(now):
    if now is None:
        return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
    if not isinstance(now, datetime.datetime) or now.tzinfo is None:
        raise OwnerSigError("usage", "the verification time is an aware datetime")
    return now.astimezone(datetime.timezone.utc).replace(microsecond=0)


def _keygen_verify(keygen, signers, sig_bytes, message, principal, namespace, when):
    """(returncode, output) of `ssh-keygen -Y verify` on the snapshot bytes and the exact signature bytes, at WHEN, in a fresh private
    directory, with a minimal environment (no agent, no askpass, no provider; TZ=UTC, so valid-before and verify-time read as UTC)."""
    d = tempfile.mkdtemp(prefix="owner-sig.")
    try:
        os.chmod(d, 0o700)
        sf, sg = os.path.join(d, "owner_signers"), os.path.join(d, "sig")
        for path, content in ((sf, signers.data), (sg, sig_bytes)):
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(content)
        env = {"PATH": "/usr/bin:/bin", "HOME": d, "LANG": "C", "LC_ALL": "C", "TZ": "UTC"}
        args = [keygen, "-Y", "verify", "-f", sf, "-I", principal, "-n", namespace, "-s", sg,
                "-O", "verify-time=" + when.strftime("%Y%m%d%H%M%S")]
        try:
            p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, cwd=d,
                                 start_new_session=True)
        except OSError as e:
            raise OwnerSigError("keygen-missing", "cannot run %s: %s" % (keygen, e.strerror or e)) from None
        try:
            out, _ = p.communicate(message, timeout=KEYGEN_TIMEOUT)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                pass
            p.communicate()
            return 124, "timed out after %d s" % KEYGEN_TIMEOUT
        return p.returncode, out.decode("utf-8", "replace")
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _listed(signers, principal, namespace, key, when, application):
    """The line of the snapshot SIGNERS that lets KEY (Key) sign NAMESPACE for PRINCIPAL at WHEN, with APPLICATION for an sk key;
    OwnerSigError sig-type, sig-principal, sig-key, sig-namespace, sig-expired or sig-application otherwise."""
    row = POLICY[namespace]
    if key.type not in row["types"]:
        raise OwnerSigError("sig-type", "a %s key does not sign %s, which admits only %s (a software key never signs a grant)"
                            % (key.type, namespace, ", ".join(row["types"])))
    mine = [e for e in signers.entries if e.principal == principal]
    if not mine:
        raise OwnerSigError("sig-principal", "the signers file lists no key for %s" % principal)
    mine = [e for e in mine if e.key.blob == key.blob]
    if not mine:
        raise OwnerSigError("sig-key", "the key %s is not listed for %s (currently unlisted)" % (key.fingerprint, principal))
    mine = [e for e in mine if namespace in e.namespaces]
    if not mine:
        raise OwnerSigError("sig-namespace", "the key %s is not listed for %s in namespace %s" % (key.fingerprint, principal, namespace))
    live = [e for e in mine if e.valid_before is None or when < e.valid_before]
    if not live:
        raise OwnerSigError("sig-expired", "the line of the key %s is valid before %s UTC, not at %s"
                            % (key.fingerprint, mine[0].valid_before_text, when.strftime("%Y-%m-%dT%H:%M:%SZ")))
    if key.type in SK_TYPES:
        if not isinstance(application, str) or not application:
            raise OwnerSigError("sig-application", "no application is configured for %s: an sk key is refused" % namespace)
        if key.application != application:
            raise OwnerSigError("sig-application", "the key's application is %r, not %r" % (key.application, application))
    return live[0]


def verify(message, armored, *, signers, principal, namespace, application=None, require_uv=False, now=None, keygen=None,
           git_object=False):
    """The receipt (dict) of an owner signature ARMORED over MESSAGE (bytes) by PRINCIPAL in NAMESPACE, checked against the snapshot
    SIGNERS (Signers) as the module's header says; OwnerSigError otherwise. APPLICATION is the project's application for this row (sk
    keys are refused without one). REQUIRE_UV can only add user verification to the row's flags. NOW (an aware datetime, default the
    current time) is used for valid-before and for ssh-keygen's -O verify-time. KEYGEN: an absolute path, default the ssh-keygen found
    at import. GIT_OBJECT: only the tag and commit verifiers pass it; `git` is refused without it."""
    if not isinstance(signers, Signers):
        raise OwnerSigError("usage", "signers is a snapshot from read_signers()")
    if not isinstance(message, (bytes, bytearray)):
        raise OwnerSigError("usage", "the message is bytes")
    if namespace not in POLICY:
        raise OwnerSigError("sig-namespace", "%r is not an owner namespace (%s)" % (namespace, ", ".join(POLICY)))
    if namespace == NS_GIT and git_object is not True:
        raise OwnerSigError("sig-reserved", "the git namespace is reserved for signed tag and commit objects; release files use %s"
                            % NS_FILE)
    if not isinstance(principal, str) or set(principal) & _PATTERN_CHARS or not _PRINCIPAL.match(principal):
        raise OwnerSigError("usage", "the principal %r is not a literal principal" % (principal,))
    if not isinstance(require_uv, bool):
        raise OwnerSigError("usage", "require_uv is True or False")
    keygen = KEYGEN if keygen is None else keygen
    if not keygen:
        e = KEYGEN_REFUSAL
        raise OwnerSigError(e.code if e else "keygen-missing", "at import: %s" % (str(e).split(": ", 1)[-1] if e else "no ssh-keygen"))
    if not os.path.isabs(keygen):
        raise OwnerSigError("usage", "the key tool is an absolute path, not %r" % keygen)
    when = _utc(now)
    row = POLICY[namespace]

    sig = parse_signature(armored)
    if sig.namespace != namespace:
        raise OwnerSigError("sig-namespace", "the signature is for namespace %r, not %r" % (sig.namespace, namespace))
    key = sig.key
    entry = _listed(signers, principal, namespace, key, when, application)

    rc, out = _keygen_verify(keygen, signers, _rearmor(sig), bytes(message), principal, namespace, when)
    first = out.strip().splitlines()[0] if out.strip() else ""
    good = 'Good "%s" signature for %s with ' % (namespace, principal)
    if rc != 0 or not first.startswith(good):
        raise OwnerSigError("sig-invalid", "ssh-keygen does not verify the signature (status %d): %s"
                            % (rc, "".join(c for c in first if " " <= c <= "~")[:200]))
    named = first[len(good):].split()[-1:]                    # `TYPE key SHA256:...`: the key the tool verified with, its last word
    if named != [key.fingerprint]:
        raise OwnerSigError("sig-tool-key", "ssh-keygen verifies the signature with the key %s, and the signature carries the key %s: the "
                            "key tool and the parser do not agree about which key signed"
                            % ("".join(c for c in (named[0] if named else "(none named)") if " " <= c <= "~")[:120], key.fingerprint))

    need = None
    if key.type in SK_TYPES:
        need = row["sk_flags"] | (FLAG_UV if require_uv else 0)
        if sig.flags & need != need:
            raise OwnerSigError("sig-flags", "flags 0x%02x lack 0x%02x: %s needs %s" % (sig.flags, need & ~sig.flags, namespace, _flag_words(need)))
    elif require_uv:
        raise OwnerSigError("sig-flags", "user verification is required and a software key shows no flags")

    return {
        "schema": RECEIPT_SCHEMA,
        "principal": principal,
        "namespace": namespace,
        "key_fingerprint": key.fingerprint,
        "key_type": key.type,
        "application": key.application,
        "flags": sig.flags,
        "flags_required": need,
        "counter": sig.counter,
        "software_key": key.software,
        "note": SOFTWARE_NOTE if key.software else _flag_words(sig.flags & (FLAG_UP | FLAG_UV)),
        "line": entry.lineno,
        "valid_before": entry.valid_before_text,
        "message_sha256": hashlib.sha256(bytes(message)).hexdigest(),
        "signers_path": signers.path,
        "signers_sha256": signers.sha256,
        "unprotected": signers.unprotected,
        "verified_at": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def _rearmor(sig):
    """The armoured text of SIG's blob as ssh-keygen writes it (the bytes the parser read, re-armoured canonically)."""
    text = base64.b64encode(sig.blob).decode("ascii")
    return (BEGIN + "\n" + "\n".join(text[i:i + 70] for i in range(0, len(text), 70)) + "\n" + END + "\n").encode("ascii")


def _flag_words(flags):
    words = [w for bit, w in ((FLAG_UP, "touch"), (FLAG_UV, "PIN")) if flags & bit]
    return " and ".join(words) if words else "no touch or PIN"


# ---- Git objects by identity (design section 5) -------------------------------------------------------------------

GIT_TIMEOUT = 30
MAX_OBJECT = 1024 * 1024          # bytes of a tag or commit object
OBJECT_KINDS = ("tag", "commit")
_HASHES = {"sha1": 40, "sha256": 64}
_SIG_HEADERS = {"sha1": b"gpgsig", "sha256": b"gpgsig-sha256"}     # the commit signature header of each object format, as git names it
_OID_TEXT = re.compile(r"[0-9a-f]{40}([0-9a-f]{24})?\Z")
_TAG_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+@/-]{0,254}\Z")
_PERSON = re.compile(rb"[^<>\n]*<[^<>\n]*> [0-9]{1,20} [+-][0-9]{4}\Z")
_SIG_BEGIN = b"-----BEGIN "       # every armour git knows (PGP, X.509, SSH) starts so; one, SSH, is allowed, once, at the end


def _object_error(code, oid, why):
    raise OwnerSigError(code, "object %s: %s" % (oid, why))


def _git_env(home):
    """The environment of every git call of verify_object(), built from nothing: no GIT_* variable of the caller (GIT_DIR,
    GIT_OBJECT_DIRECTORY, GIT_ALTERNATE_OBJECT_DIRECTORIES, GIT_REPLACE_REF_BASE, GIT_CONFIG_* and the rest) reaches git; no system or
    global configuration; replacement objects off; no lazy fetch from a promisor remote (that would run a transport of the subject
    repository's configuration)."""
    return {"PATH": "/usr/bin:/bin", "HOME": home, "LANG": "C", "LC_ALL": "C", "TZ": "UTC",
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_NO_REPLACE_OBJECTS": "1", "GIT_NO_LAZY_FETCH": "1",
            "GIT_TERMINAL_PROMPT": "0", "GIT_ATTR_NOSYSTEM": "1", "GIT_OPTIONAL_LOCKS": "0"}


def _git_read(git, git_dir, args, stdin, home, oid):
    """The stdout (bytes) of `git ARGS` on GIT_DIR with STDIN, run with _git_env() from the private directory HOME, written to a file
    there and read back bounded (at most MAX_OBJECT and a header line); OwnerSigError object-read when git fails or says more."""
    out_path = os.path.join(home, "out")
    argv = [git, "--no-replace-objects", "-c", "protocol.allow=never", "-c", "core.fsmonitor=false", "--git-dir=" + git_dir] + args
    fd = os.open(out_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        try:
            p = subprocess.run(argv, input=stdin, stdout=fd, stderr=subprocess.PIPE, env=_git_env(home), cwd=home,
                               timeout=GIT_TIMEOUT, start_new_session=True)
        except subprocess.TimeoutExpired:
            _object_error("object-read", oid, "git did not answer within %d s" % GIT_TIMEOUT)
        except OSError as e:
            raise OwnerSigError("git-missing", "cannot run %s: %s" % (git, e.strerror or e)) from None
    finally:
        os.close(fd)
    if p.returncode != 0:
        err = p.stderr.decode("utf-8", "replace").strip().splitlines()
        _object_error("object-read", oid, "git %s exited %d: %s" % (args[0], p.returncode,
                      "".join(c for c in (err[0] if err else "") if " " <= c <= "~")[:200]))
    with open(out_path, "rb") as f:
        data = f.read(MAX_OBJECT + 256)
        if f.read(1):
            _object_error("object-read", oid, "git said more than %d bytes" % (MAX_OBJECT + 256))
    return data


def _read_object(git, git_dir, oid, home):
    """(object format, type, raw bytes) of the object OID of GIT_DIR, read by git with replacement objects off, and checked: the object
    format is the one OID's length names, the grafts file is absent or empty, and the id recomputed from type, length and bytes is OID."""
    lines = _git_read(git, git_dir, ["rev-parse", "--show-object-format", "--git-path", "info/grafts"], b"", home, oid).split(b"\n")
    if len(lines) != 3 or lines[2] != b"":
        _object_error("object-read", oid, "git rev-parse did not answer with the object format and the grafts path")
    fmt, grafts = lines[0].decode("ascii", "replace"), os.fsdecode(lines[1])
    if fmt not in _HASHES:
        _object_error("object-read", oid, "the repository's object format %r is not sha1 or sha256" % fmt)
    if len(oid) != _HASHES[fmt]:
        _object_error("object-id", oid, "not a full %s object id (%d hexadecimal digits) of this %s repository" % (fmt, _HASHES[fmt], fmt))
    grafts = grafts if os.path.isabs(grafts) else os.path.join(home, grafts)
    try:
        st = os.lstat(grafts)
    except FileNotFoundError:
        st = None
    except OSError as e:
        _object_error("object-grafts", oid, "cannot read the grafts file %s: %s" % (grafts, e.strerror or e))
    if st is not None and (not stat.S_ISREG(st.st_mode) or st.st_size):
        _object_error("object-grafts", oid, "the repository has a grafts file (%s): its history is rewritten; refused" % grafts)

    head = _git_read(git, git_dir, ["cat-file", "--batch-check"], oid.encode("ascii") + b"\n", home, oid)
    fields = head.rstrip(b"\n").split(b" ")
    if not head.endswith(b"\n") or head.count(b"\n") != 1 or len(fields) != 3 or fields[0] != oid.encode("ascii"):
        _object_error("object-read", oid, "git cannot read it (%s)" % _show(head.strip()))
    otype, size = fields[1], fields[2]
    if otype not in (b"tag", b"commit", b"tree", b"blob") or not size.isdigit():
        _object_error("object-read", oid, "git answered %s" % _show(head.strip()))
    if int(size) > MAX_OBJECT:
        _object_error("object-shape", oid, "%d bytes, over %d" % (int(size), MAX_OBJECT))
    raw = _git_read(git, git_dir, ["cat-file", "--batch"], oid.encode("ascii") + b"\n", home, oid)
    first, nl, rest = raw.partition(b"\n")
    if not nl or first.split(b" ") != fields or len(rest) != int(size) + 1 or not rest.endswith(b"\n"):
        _object_error("object-read", oid, "git's answer is not the object it described")
    content = rest[:-1]
    h = hashlib.new(fmt, b"%s %d\x00" % (otype, len(content)) + content).hexdigest()
    if h != oid:
        _object_error("object-id", oid, "the bytes git read are the %s object %s: a substitution (a replaced, altered or foreign object) "
                      "is refused" % (otype.decode("ascii"), h))
    return fmt, otype.decode("ascii"), content


def _no_other_armour(lines, oid, where):
    if any(ln.startswith(_SIG_BEGIN) for ln in lines):
        _object_error("object-sig", oid, "%s holds a signature block: one signature, in its place, is allowed" % where)


def _tag_parts(content, oid, fmt, tag_name, target):
    """(payload, armoured signature) of the annotated tag CONTENT: the header is exactly `object TARGET`, `type commit`, `tag TAG_NAME`
    and a tagger; the message holds one SSH signature, the last thing in the object; the payload is every byte before it."""
    header, sep, body = content.partition(b"\n\n")
    if not sep:
        _object_error("object-shape", oid, "a tag object has a header, an empty line and a message")
    fields = header.split(b"\n")
    names = [f.split(b" ", 1)[0] for f in fields]
    if names != [b"object", b"type", b"tag", b"tagger"] or any(b" " not in f for f in fields):
        _object_error("object-shape", oid, "a tag's header is exactly object, type, tag and tagger, in that order (found %s)"
                      % _show(b", ".join(names)))
    values = [f.split(b" ", 1)[1] for f in fields]
    if not re.fullmatch(rb"[0-9a-f]{%d}" % _HASHES[fmt], values[0]):
        _object_error("object-shape", oid, "the tag's object is not a full object id")
    if values[1] != b"commit":
        _object_error("object-target", oid, "the tag is of type %s, not commit" % _show(values[1]))
    if values[0] != target.encode("ascii"):
        _object_error("object-target", oid, "the tag points at %s, not at %s" % (_show(values[0]), target))
    if values[2] != tag_name.encode("ascii"):
        _object_error("object-tag-name", oid, "the tag is named %s, not %s" % (_show(values[2]), tag_name))
    if not _PERSON.match(values[3]):
        _object_error("object-shape", oid, "the tagger is not NAME <EMAIL> SECONDS ZONE")
    lines = body.split(b"\n")
    starts = [i for i, ln in enumerate(lines) if ln.startswith(_SIG_BEGIN)]
    if not starts:
        _object_error("object-sig", oid, "the tag is not signed")
    if len(starts) != 1:
        _object_error("object-sig", oid, "the tag holds %d signature blocks: one is allowed" % len(starts))
    if lines[starts[0]] != BEGIN.encode("ascii"):
        _object_error("object-sig", oid, "the tag's signature is not an SSH signature (%s)" % _show(lines[starts[0]]))
    sig = b"\n".join(lines[starts[0]:])
    if not sig.endswith(b"\n" + END.encode("ascii") + b"\n") or sig.count(END.encode("ascii")) != 1:
        _object_error("object-sig", oid, "the SSH signature is not the last thing in the tag object")
    payload = content[:len(content) - len(sig)]
    return payload, sig


def _commit_parts(content, oid, fmt):
    """(payload, armoured signature, tree, parents) of the signed commit CONTENT: tree, parents, author and committer in git's order,
    then at most one encoding and exactly one signature header of this object format (gpgsig, or gpgsig-sha256 in a sha256 repository);
    no other header (mergetag, the other format's signature, any unknown one). The payload is the commit without that header, as git
    defines it; the message holds no signature block."""
    header, sep, body = content.partition(b"\n\n")
    if not sep:
        _object_error("object-shape", oid, "a commit object has a header, an empty line and a message")
    entries = []                                               # [name, value, continuation lines]
    for ln in header.split(b"\n"):
        if ln.startswith(b" "):
            if not entries:
                _object_error("object-shape", oid, "the header starts with a continuation line")
            entries[-1][2].append(ln[1:])
            continue
        name, space, value = ln.partition(b" ")
        if not space or not name:
            _object_error("object-shape", oid, "a header line is not NAME VALUE")
        entries.append([name, value, []])
    names = [e[0] for e in entries]
    n_parents = 0
    while 1 + n_parents < len(names) and names[1 + n_parents] == b"parent":
        n_parents += 1
    core = [b"tree"] + [b"parent"] * n_parents + [b"author", b"committer"]
    if names[:len(core)] != core:
        _object_error("object-shape", oid, "a commit's header is tree, parents, author and committer, in that order")
    oid_re = rb"[0-9a-f]{%d}" % _HASHES[fmt]
    for name, value, cont in entries[:len(core)]:
        if cont:
            _object_error("object-shape", oid, "the %s header has continuation lines" % name.decode("ascii"))
        if name in (b"tree", b"parent") and not re.fullmatch(oid_re, value):
            _object_error("object-shape", oid, "the %s is not a full object id" % name.decode("ascii"))
        if name in (b"author", b"committer") and not _PERSON.match(value):
            _object_error("object-shape", oid, "the %s is not NAME <EMAIL> SECONDS ZONE" % name.decode("ascii"))
    sig_name = _SIG_HEADERS[fmt]
    rest = entries[len(core):]
    for name, value, cont in rest:
        if name == b"encoding":
            if cont:
                _object_error("object-shape", oid, "the encoding header has continuation lines")
        elif name != sig_name:
            _object_error("object-shape", oid, "the header %s is refused in a signed bootstrap commit of this %s repository (only encoding "
                          "and %s)" % (_show(name), fmt, sig_name.decode("ascii")))
    if [e[0] for e in rest].count(b"encoding") > 1:
        _object_error("object-shape", oid, "the encoding header is given twice")
    sigs = [e for e in rest if e[0] == sig_name]
    if not sigs:
        _object_error("object-sig", oid, "the commit is not signed (no %s header)" % sig_name.decode("ascii"))
    if len(sigs) != 1:
        _object_error("object-sig", oid, "the commit has %d %s headers: one is allowed" % (len(sigs), sig_name.decode("ascii")))
    _, first, cont = sigs[0]
    if first != BEGIN.encode("ascii"):
        _object_error("object-sig", oid, "the commit's signature is not an SSH signature (%s)" % _show(first))
    _no_other_armour(body.split(b"\n"), oid, "the commit's message")
    sig = b"\n".join([first] + cont) + b"\n"
    kept, in_sig = [], False
    for ln in header.split(b"\n"):                             # git's payload: the header without the signature header and its lines
        if ln.startswith(sig_name + b" "):
            in_sig = True
        elif not (in_sig and ln.startswith(b" ")):
            in_sig = False
            kept.append(ln)
    payload = b"\n".join(kept) + b"\n\n" + body
    return payload, sig, entries[0][1].decode("ascii"), [v.decode("ascii") for n, v, _ in entries[1:1 + n_parents]]


def _inside(path, roots):
    real = os.path.realpath(path)
    return any(real == r or real.startswith(r.rstrip("/") + "/") for r in roots)


def _load_object(git_dir, oid, kind, signers, tag_name, target, keygen, git, signers_optional=False):
    """(keygen, git, object format, type, raw bytes) of the object OID of GIT_DIR: verify_object()'s checks of its arguments (usage), of where the
    signers file, the key tool and git are (object-trust) and the read of the object (_read_object()), in that order and once. KEYGEN and GIT are
    returned with their defaults filled in. SIGNERS_OPTIONAL (tag_state() only) lets SIGNERS be None, for a signers file that was refused; there
    is then no signers file to check against the repository."""
    if not isinstance(git_dir, str) or not os.path.isabs(git_dir) or os.path.normpath(git_dir) != git_dir:
        raise OwnerSigError("usage", "the git directory is an absolute normal path, not %r" % (git_dir,))
    if not isinstance(oid, str) or not _OID_TEXT.match(oid):
        raise OwnerSigError("usage", "the object is named by its full object id (40 or 64 lower-case hexadecimal digits), never by a ref, "
                            "a name or an abbreviation: %r" % (oid,))
    if kind not in OBJECT_KINDS:
        raise OwnerSigError("usage", "kind is tag or commit, not %r" % (kind,))
    if kind == "tag":
        if not isinstance(tag_name, str) or not _TAG_NAME.match(tag_name) or ".." in tag_name:
            raise OwnerSigError("usage", "a tag is verified with its exact name (tag_name=), not %r" % (tag_name,))
        if not isinstance(target, str) or not _OID_TEXT.match(target):
            raise OwnerSigError("usage", "a tag is verified with the full id of the commit it must point at (target=), not %r" % (target,))
    elif tag_name is not None or target is not None:
        raise OwnerSigError("usage", "tag_name and target are for a tag, not for a commit")
    if not isinstance(signers, Signers) and not (signers_optional and signers is None):
        raise OwnerSigError("usage", "signers is a snapshot from read_signers()")
    keygen = KEYGEN if keygen is None else keygen
    git = system_git() if git is None else git
    if not isinstance(git, str) or not os.path.isabs(git):
        raise OwnerSigError("usage", "the git tool is an absolute path, not %r" % (git,))
    subject = [os.path.realpath(git_dir)]
    if os.path.basename(subject[0]) == ".git":
        subject.append(os.path.dirname(subject[0]))            # the work tree of a repository's .git directory
    paths = (("the owner signers file", signers.path if signers is not None else None), ("the key tool", keygen), ("the git tool", git))
    for what, path in paths:
        if isinstance(path, str) and os.path.isabs(path) and _inside(path, subject):
            raise OwnerSigError("object-trust", "%s %s is inside the repository being verified: signers, principal, application and "
                                "executables never come from it" % (what, path))

    home = tempfile.mkdtemp(prefix="owner-object.")
    try:
        os.chmod(home, 0o700)
        fmt, otype, content = _read_object(git, git_dir, oid, home)
    finally:
        shutil.rmtree(home, ignore_errors=True)
    return keygen, git, fmt, otype, content


def _object_receipt(oid, kind, fmt, otype, content, *, signers, principal, application, tag_name, target, now, keygen):
    """verify_object()'s receipt of the object _load_object() read (its FMT, OTYPE and CONTENT): the type is KIND, the tag's or the commit's
    parts, then verify() in namespace git with git_object=True; OwnerSigError otherwise."""
    if otype != kind:
        _object_error("object-type", oid, "a %s object, not a %s%s" % (otype, kind, " (an annotated tag is required)" if kind == "tag" else ""))
    if kind == "tag":
        if len(target) != _HASHES[fmt]:
            raise OwnerSigError("usage", "the target %s is not a full %s object id" % (target, fmt))
        payload, sig = _tag_parts(content, oid, fmt, tag_name, target)
        tree, parents = None, None
    else:
        payload, sig, tree, parents = _commit_parts(content, oid, fmt)
    receipt = verify(payload, sig, signers=signers, principal=principal, namespace=NS_GIT, application=application, now=now,
                     keygen=keygen, git_object=True)
    receipt.update(object_id=oid, object_type=otype, object_format=fmt, tag_name=tag_name, target=target, tree=tree, parents=parents)
    return receipt


def verify_object(git_dir, oid, kind, *, signers, principal, application, tag_name=None, target=None, now=None, keygen=None, git=None):
    """The receipt (dict) of the owner's signature on the Git object OID of the repository GIT_DIR, KIND "tag" (a signed release tag) or
    "commit" (the signed bootstrap commit), as the module's header says; OwnerSigError otherwise. TAG_NAME and TARGET (a full commit id)
    are required for a tag and refused for a commit. SIGNERS (Signers), PRINCIPAL and APPLICATION are the caller's, never the subject
    repository's (a signers file, key tool or git below it is refused, object-trust). NOW is the verification time (verify()'s). KEYGEN
    and GIT: absolute paths for tests; the defaults are the key tool found at import and system_git()."""
    keygen, git, fmt, otype, content = _load_object(git_dir, oid, kind, signers, tag_name, target, keygen, git)
    return _object_receipt(oid, kind, fmt, otype, content, signers=signers, principal=principal, application=application, tag_name=tag_name,
                           target=target, now=now, keygen=keygen)


# ---- the state of a release tag's signature (shown at release and upgrade; it refuses nothing) ----------------------------------------------

TAG_STATES = {"signed": "signed", "unsigned": "unsigned", "no-key": "no key in use", "not-verified": "does not verify", "not-checked": "not checked"}
NO_GIT_KEY = "no-git-key"          # tag_state()'s code: the signers file lists no key for git (for the principal given)
_NOT_CHECKED = ("usage", "object-read", "object-trust", "git-missing", "git-unsafe", "keygen-missing", "keygen-unsafe")
_SIGNERS_REFUSED = ("signers-missing", "signers-unsafe", "signers-grammar", "signers-not-distinct")


def _state(out, state, code, why):
    out.update(state=state, code=code, why=why)
    if state != "signed":
        out.update(receipt=None, application_checked=None)
    return out


def _unsigned_block(content):
    """True when the message of the tag object CONTENT holds no line that starts a signature block (the test of _tag_parts())."""
    return not any(ln.startswith(_SIG_BEGIN) for ln in content.partition(b"\n\n")[2].split(b"\n"))


def tag_state(git_dir, oid, tag_name, target, *, signers, signers_refusal=None, principal=None, application=None, now=None, keygen=None,
              git=None):
    """What the signature of the release tag TAG_NAME, the object OID of GIT_DIR that must name the commit TARGET, is on this host, as the
    module's header says: a dict {state, code, why, oid, object_type, receipt, signers_path, unprotected, application_checked, principal_from}.
    It never raises: a failure of its own is the state not-checked. SIGNERS is a snapshot of read_signers(), or None with SIGNERS_REFUSAL, the
    OwnerSigError that read_signers() raised. PRINCIPAL and APPLICATION: a project's owner answers, or None (the principal of the signers line)."""
    out = {"state": None, "code": None, "why": "", "oid": oid if isinstance(oid, str) and _OID_TEXT.match(oid) else None, "object_type": None,
           "receipt": None, "signers_path": None, "unprotected": None, "application_checked": None, "principal_from": None}
    try:
        return _tag_state(out, git_dir, oid, tag_name, target, signers, signers_refusal, principal, application, now, keygen, git)
    except OwnerSigError as e:
        why = str(e)[len(e.code) + 2:]
        if e.code in _NOT_CHECKED:
            return _state(out, "not-checked", e.code, why)
        if e.code in _SIGNERS_REFUSED:
            return _state(out, "no-key", e.code, why)
        return _state(out, "not-verified", e.code, why)
    except Exception as e:                                     # the helper itself failed: never one of the four states
        return _state(out, "not-checked", "error", "%s: %s" % (type(e).__name__, "".join(c for c in str(e) if " " <= c <= "~")[:200]))


def _tag_state(out, git_dir, oid, tag_name, target, signers, refusal, principal, application, now, keygen, git):
    if signers is None and not isinstance(refusal, OwnerSigError):
        raise OwnerSigError("usage", "the signers snapshot, or the refusal of the signers file (signers_refusal=), is given")
    if signers is not None and refusal is not None:
        raise OwnerSigError("usage", "either the signers snapshot or the refusal of the signers file is given, not both")
    if principal is not None and (not isinstance(principal, str) or set(principal) & _PATTERN_CHARS or not _PRINCIPAL.match(principal)):
        raise OwnerSigError("usage", "the principal %r is not a literal principal" % (principal,))
    if principal is None and application is not None:
        raise OwnerSigError("usage", "an application is given with its principal")
    keygen, git, fmt, otype, content = _load_object(git_dir, oid, "tag", signers, tag_name, target, keygen, git, signers_optional=True)
    out["object_type"] = otype
    if signers is not None:
        out.update(signers_path=signers.path, unprotected=signers.unprotected)
    if otype == "commit":                                      # a lightweight tag names its commit: no tag object, no signature
        if oid != target:
            _object_error("object-target", oid, "a lightweight tag of the commit %s, not of %s" % (oid, target))
        return _state(out, "unsigned", "lightweight", "a lightweight tag (no tag object, so no signature)")
    if otype != "tag":
        _object_error("object-type", oid, "a %s object, not a tag or a commit" % otype)
    if len(target) != _HASHES[fmt]:
        raise OwnerSigError("usage", "the target %s is not a full %s object id" % (target, fmt))
    try:
        _, armored = _tag_parts(content, oid, fmt, tag_name, target)
    except OwnerSigError as e:
        if e.code == "object-sig" and _unsigned_block(content):
            return _state(out, "unsigned", "annotated", "an annotated tag with no signature")
        raise
    key = parse_signature(armored).key
    if signers is None:                                        # the refusal of the signers file: no key in use (any other code: not checked)
        why = str(refusal)[len(refusal.code) + 2:]
        return _state(out, "no-key" if refusal.code in _SIGNERS_REFUSED else "not-checked", refusal.code, why)
    git_lines = [e for e in signers.entries if NS_GIT in e.namespaces]
    if principal is not None:
        if not [e for e in git_lines if e.principal == principal]:
            return _state(out, "no-key", NO_GIT_KEY, "the owner signers file %s lists no key for git for %s" % (signers.path, principal))
        out["principal_from"] = "given"
    else:
        if not git_lines:
            return _state(out, "no-key", NO_GIT_KEY, "the owner signers file %s lists no key for git" % signers.path)
        mine = [e for e in git_lines if e.key.blob == key.blob]   # at most one: the grammar refuses a key given on two lines
        if not mine:
            raise OwnerSigError("sig-key", "the key %s is not listed for git in %s (currently unlisted)" % (key.fingerprint, signers.path))
        principal, application = mine[0].principal, key.application
        out["principal_from"] = "line"
    receipt = _object_receipt(oid, "tag", fmt, otype, content, signers=signers, principal=principal, application=application,
                              tag_name=tag_name, target=target, now=now, keygen=keygen)
    checked = None if key.software else out["principal_from"] == "given"
    why = "signed by %s %s, listed for git as %s (line %d of %s%s)" % (
        receipt["key_type"], receipt["key_fingerprint"], receipt["principal"], receipt["line"], signers.path,
        "; not protected: this user can rewrite it" if signers.unprotected else "")
    if checked is False:
        why += "; application %s, not compared: no principal and application were given" % key.application
    out.update(receipt=receipt, application_checked=checked)
    return _state(out, "signed", None, why)


# ---- signing ------------------------------------------------------------------------------------------------------

SIGN_TIMEOUT = 300        # seconds ssh-keygen may wait for the touch, the PIN or the passphrase
MAX_KEY_FILE = 16 * 1024  # bytes of a private key file (an sk key's file holds a handle, not the key)
MAX_SHOW = 200            # characters of one displayed value
MAX_SHOW_LINES = 60       # lines of a grant record shown
PRIVATE_BEGIN = "-----BEGIN OPENSSH PRIVATE KEY-----"
PRIVATE_END = "-----END OPENSSH PRIVATE KEY-----"
PRIVATE_MAGIC = b"openssh-key-v1\x00"
_TERM = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}\Z")
_HEX_OID = re.compile(rb"([0-9a-f]{40}|[0-9a-f]{64})\Z")


class SignContext:
    """What sign() reads of the process it runs in: TOOL_ROOT (the real tool root of this code), INSTALLED_ROOT (the one install.sh
    recorded, or None), TERMINAL (stdin is a terminal and the process has one), MEMBER_RUN (lib/marshal_refs.py's rule, shared with the
    guard), KEYGEN (None: system_keygen() at the call), QARGI_DIRS (the directories a software owner key may not be below), UID and OUT
    (where the display is written). accept() reads TOOL_ROOT, INSTALLED_ROOT, MEMBER_RUN and KEYGEN of it, no other field. live() reads
    the process; only tests build one (tests/owner_sig_harness.py)."""

    FIELDS = ("tool_root", "installed_root", "terminal", "member_run", "keygen", "qargi_dirs", "uid", "out")

    def __init__(self, **kv):
        if set(kv) != set(self.FIELDS):
            raise OwnerSigError("usage", "a sign context has exactly the fields %s" % ", ".join(self.FIELDS))
        for k, v in kv.items():
            setattr(self, k, v)

    @classmethod
    def live(cls):
        import marshal_refs                                    # the member-run rule of lib/guard.py (lib/marshal_refs.py)
        import paths                                           # the qargi locations (lib/paths.py)
        tool_root = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
        installed = paths.installed_tool_root()
        dirs = [paths.root(), paths.conf(), paths.state(), paths.live_root(), paths.live_conf(), paths.tool_root(), tool_root, installed]
        return cls(tool_root=tool_root, installed_root=installed, terminal=_has_terminal(), member_run=marshal_refs.in_member_run(),
                   keygen=None, qargi_dirs=[d for d in dirs if d], uid=os.geteuid(), out=sys.stderr)


def _has_terminal():
    if not os.isatty(0):
        return False
    try:
        fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY | os.O_CLOEXEC)
    except OSError:
        return False
    os.close(fd)
    return True


def _owner_context(ctx, environ, terminal=True):
    """OwnerSigError sign-context, sign-checkout or sign-terminal unless CTX and the caller's ENVIRON are the owner's own signing context
    (design section 4). TERMINAL=False leaves out the terminal (accept(): nothing is asked here). These refusals prevent mistakes; they do
    not authenticate anyone."""
    act = "sign with an owner key" if terminal else "take in an owner signature"
    if ctx.member_run:
        raise OwnerSigError("sign-context", "a member run cannot %s: %s" % (act, "the owner signs at their own terminal" if terminal else
                            "the lead or the owner takes in the signature the owner made elsewhere"))
    if environ.get("QARGI_NESTED"):
        raise OwnerSigError("sign-context", "QARGI_NESTED is set: a nested call cannot %s" % act)
    if environ.get("QARGI_ACTOR"):
        raise OwnerSigError("sign-context", "QARGI_ACTOR is set: a coordinator session cannot %s" % act)
    tool = os.path.realpath(ctx.tool_root) if ctx.tool_root else None
    installed = os.path.realpath(ctx.installed_root) if ctx.installed_root else None
    if installed is None:
        raise OwnerSigError("sign-checkout", "no installed tool root is recorded (install.sh --user records it): owner signing runs only "
                            "from the installed copy of qargi")
    if tool != installed:
        raise OwnerSigError("sign-checkout", "this code runs from %s, not from the installed tool root %s: owner signing never runs "
                            "from a checkout" % (tool, installed))
    if terminal and not ctx.terminal:
        raise OwnerSigError("sign-terminal", "stdin is not a terminal: the owner signs at their own terminal (ssh-keygen asks there)")


def _owner_key(msg):
    raise OwnerSigError("owner-key", msg)


def _read_key_file(path, uid):
    """(bytes, real path, stat) of the private key file PATH: a regular file of UID, opened by its real path without following a link."""
    real = os.path.realpath(path)
    try:
        fd = os.open(real, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC)
    except OSError as e:
        _owner_key("%s: cannot open: %s" % (path, e.strerror or e))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            _owner_key("%s is not a regular file" % path)
        if st.st_uid != uid:
            _owner_key("%s is owned by uid %d, not this user (%d)" % (path, st.st_uid, uid))
        data = os.read(fd, MAX_KEY_FILE + 1)
        if len(data) > MAX_KEY_FILE:
            _owner_key("%s is over %d bytes: not a private key file" % (path, MAX_KEY_FILE))
        return data, real, st
    finally:
        os.close(fd)


def parse_private_key(data, what="the key file"):
    """(cipher name, Key) of an OpenSSH private key file DATA (openssh-key-v1, one key): the public key is read from the file's clear
    header, nothing is decrypted. OwnerSigError owner-key when it is not such a file or its key is not an owner type."""
    try:
        text = bytes(data).decode("ascii")
    except UnicodeDecodeError:
        _owner_key("%s is not ASCII: not an OpenSSH private key" % what)
    lines = [ln.strip() for ln in text.strip().splitlines()]
    if len(lines) < 3 or lines[0] != PRIVATE_BEGIN or lines[-1] != PRIVATE_END:
        _owner_key("%s is not an OpenSSH private key (%s)" % (what, PRIVATE_BEGIN))
    try:
        blob = base64.b64decode("".join(lines[1:-1]), validate=True)
    except ValueError:
        _owner_key("%s: the key is not base64" % what)
    if not blob.startswith(PRIVATE_MAGIC):
        _owner_key("%s is not in the openssh-key-v1 format" % what)
    try:
        r = _Reader(blob[len(PRIVATE_MAGIC):], what)
        cipher, kdf = r.name(), r.name()
        r.string(MAX_KEY_FILE)                                 # kdf options
        n = r.u32()
        if n != 1:
            _owner_key("%s holds %d keys, not one" % (what, n))
        pub = r.string(MAX_KEY_BLOB)
        r.string(MAX_KEY_FILE)                                 # the private section (encrypted unless the cipher is none)
        r.end()
        key = parse_key_blob(pub, "the key of %s" % what)
    except OwnerSigError as e:
        if e.code == "owner-key":
            raise
        _owner_key(str(e).split(": ", 1)[1])
    if (cipher == "none") != (kdf == "none"):
        _owner_key("%s: the cipher %s and the kdf %s do not go together" % (what, cipher, kdf))
    return cipher, key


def _below(path, root):
    root = os.path.realpath(root)
    return path == root or path.startswith(root.rstrip("/") + "/")


def _git_dir(p):
    """True when P is what git takes for a repository: a directory with HEAD, objects and refs, or a `gitdir:` file (a linked work tree
    or a submodule). An empty directory named .git is not one."""
    if os.path.isfile(p):
        try:
            with open(p, "rb") as f:
                return f.read(8) == b"gitdir: "
        except OSError:
            return False
    return os.path.isdir(p) and os.path.isfile(os.path.join(p, "HEAD")) and all(
        os.path.isdir(os.path.join(p, n)) for n in ("objects", "refs"))


def _software_rules(path, real, st, cipher, ctx):
    """OwnerSigError owner-key-unprotected unless the software owner key file PATH (real path REAL, stat ST) keeps R13's rules."""
    def no(why):
        raise OwnerSigError("owner-key-unprotected", "the software owner key %s %s (R13: passphrase-encrypted, mode 0600, outside every "
                            "work tree, run directory and qargi directory)" % (path, why))
    if cipher == "none":
        no("is not passphrase-encrypted")
    if st.st_mode & 0o077:
        no("has mode %o: group or others can reach it" % stat.S_IMODE(st.st_mode))
    if st.st_nlink != 1:
        no("has %d links, not one" % st.st_nlink)
    d = os.path.dirname(real)
    while True:
        if _git_dir(os.path.join(d, ".git")):
            no("is inside the git work tree %s" % d)
        if _git_dir(d):
            no("is inside the git repository %s" % d)
        if os.path.isfile(os.path.join(d, "ability")) and os.path.isfile(os.path.join(d, "refs.before")):
            no("is inside the member run directory %s" % d)
        if d == os.path.dirname(d):
            break
        d = os.path.dirname(d)
    for q in ctx.qargi_dirs:
        if _below(real, q):
            no("is inside the qargi directory %s" % q)


def _show(value):
    """VALUE (bytes or text) as printable ASCII: every other byte (and the backslash) escaped as \\xNN, at most MAX_SHOW characters."""
    b = value if isinstance(value, (bytes, bytearray)) else str(value).encode("utf-8", "replace")
    out = "".join(chr(c) if 0x20 <= c <= 0x7E and c != 0x5C else "\\x%02x" % c for c in b)
    return out if len(out) <= MAX_SHOW else out[:MAX_SHOW] + "... (%d characters)" % len(out)


def _payload(why):
    raise OwnerSigError("sign-payload", why)


def _describe_git(payload):
    header, sep, body = payload.partition(b"\n\n")
    if not sep:
        _payload("the git namespace signs a tag or commit object; this payload has no header and message")
    fields = header.split(b"\n")
    msg = body.split(b"\n")
    if fields[0].startswith(b"object "):
        names = [f.split(b" ", 1)[0] for f in fields]
        if names != [b"object", b"type", b"tag", b"tagger"] or any(b" " not in f for f in fields):
            _payload("a tag object's header is object, type, tag and tagger, in that order")
        if not _HEX_OID.match(fields[0].split(b" ", 1)[1]):
            _payload("the tag's object is not a full object id")
        out = ["  tag object"]
        out += ["    %-9s %s" % (n.decode("ascii"), _show(f.split(b" ", 1)[1])) for n, f in zip(names, fields)]
    elif fields[0].startswith(b"tree "):
        out, seen, other = ["  commit object"], [], []
        for f in fields:
            if f.startswith(b" "):
                continue                                       # the continuation of a multi-line header
            n, _, v = f.partition(b" ")
            if n in (b"tree", b"parent", b"author", b"committer"):
                seen.append(n)
                out.append("    %-9s %s" % (n.decode("ascii"), _show(v)))
            else:
                other.append(_show(n))
        if seen.count(b"tree") != 1 or seen.count(b"author") != 1 or seen.count(b"committer") != 1:
            _payload("a commit object's header has one tree, one author and one committer")
        if other:
            out.append("    other     %s" % ", ".join(other))
    else:
        _payload("the git namespace signs a tag or commit object; this payload is neither")
    count = len(msg) - (1 if msg[-1] == b"" else 0)
    out.append("    message   %s (%d lines)" % (_show(msg[0]) if msg[0] else "(empty first line)", count))
    return out


def describe(namespace, payload, *, key=None, principal, name=None, lines=(), key_file=None):
    """The lines sign() prints before it signs (the module's header); OwnerSigError sign-payload when PAYLOAD is not what NAMESPACE
    signs. KEY None: the signature is made on another machine (a request), so no key is shown, only what the signature must show."""
    if namespace not in POLICY:
        raise OwnerSigError("sig-namespace", "%r is not an owner namespace (%s)" % (namespace, ", ".join(POLICY)))
    if key is None and key_file is not None:
        raise OwnerSigError("usage", "a key file is shown with its key")
    payload = bytes(payload)
    row = POLICY[namespace]
    if key is None:
        first = "qargi: an owner signature is asked for; check what is signed before you sign it on the signing machine"
        soft = " or a listed software key (%s)" % SOFTWARE_NOTE if ED in row["types"] else ""
        shown = "none here: signed elsewhere, by a key of the owner signers file; an sk key must show %s%s" % (_flag_words(row["sk_flags"]), soft)
    else:
        first = "qargi: an owner signature is asked for; check what is signed before you touch the key or type the passphrase"
        if key.software:
            kind = SOFTWARE_NOTE + "; ssh-keygen asks for its passphrase"
        else:
            kind = "application %s; the device asks for %s" % (_show(key.application), _flag_words(row["sk_flags"]))
        shown = "%s %s (%s)" % (key.type, key.fingerprint, kind)
    out = [first,
           "  namespace   %s (%s)" % (namespace, row["use"]),
           "  principal   %s" % _show(principal),
           "  key         %s" % shown]
    if key_file:
        out.append("  key file    %s (ssh-keygen is given a private copy of it)" % _show(key_file))
    out.append("  payload     %d bytes, sha256 %s" % (len(payload), hashlib.sha256(payload).hexdigest()))
    if namespace == NS_GIT:
        out += _describe_git(payload)
    elif namespace == NS_FILE:
        if not isinstance(name, str) or not name:
            _payload("a release file is signed with its name: pass name=")
        out.append("  file        %s" % _show(name))
    else:
        text = payload.split(b"\n")
        if text and text[-1] == b"":
            text.pop()
        out.append("  record")
        out += ["    %s" % _show(t) for t in text[:MAX_SHOW_LINES]]
        if len(text) > MAX_SHOW_LINES:
            out.append("    ... %d more lines" % (len(text) - MAX_SHOW_LINES))
    if isinstance(lines, (str, bytes)):
        lines = [lines]
    if lines:
        out.append("  context")
        out += ["    %s" % _show(t) for t in lines]
    return out


def _sign_env(environ, home):
    term = environ.get("TERM", "")
    return {"PATH": "/usr/bin:/bin", "HOME": home, "TERM": term if _TERM.match(term) else "dumb", "LANG": "C", "LC_ALL": "C", "TZ": "UTC"}


def _private_write(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def _keygen_sign(keygen, key_data, payload, namespace, environ):
    """The armoured signature `ssh-keygen -Y sign` writes for PAYLOAD with the key file bytes KEY_DATA, both copied into a fresh private
    directory (the bytes that were checked are the bytes signed), with the environment of _sign_env and the caller's terminal."""
    d = tempfile.mkdtemp(prefix="owner-sign.")
    try:
        os.chmod(d, 0o700)
        kf, pf = os.path.join(d, "key"), os.path.join(d, "payload")
        _private_write(kf, key_data)
        _private_write(pf, payload)
        args = [keygen, "-Y", "sign", "-f", kf, "-n", namespace, pf]
        try:
            p = subprocess.Popen(args, env=_sign_env(environ, d), cwd=d, close_fds=True)    # stdin, stdout and stderr: the caller's terminal
        except OSError as e:
            raise OwnerSigError("keygen-missing", "cannot run %s: %s" % (keygen, e.strerror or e)) from None
        try:
            rc = p.wait(timeout=SIGN_TIMEOUT)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
            raise OwnerSigError("sign-failed", "ssh-keygen did not sign within %d s" % SIGN_TIMEOUT) from None
        if rc != 0:
            raise OwnerSigError("sign-failed", "ssh-keygen -Y sign exited %d: nothing was signed" % rc)
        try:
            fd = os.open(pf + ".sig", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError as e:
            raise OwnerSigError("sign-failed", "ssh-keygen wrote no signature: %s" % (e.strerror or e)) from None
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise OwnerSigError("sign-failed", "the signature ssh-keygen wrote is not a regular file")
            out = os.read(fd, MAX_ARMOR + 1)
        finally:
            os.close(fd)
        if len(out) > MAX_ARMOR:
            raise OwnerSigError("sign-failed", "the signature ssh-keygen wrote is over %d bytes" % MAX_ARMOR)
        return out
    finally:
        shutil.rmtree(d, ignore_errors=True)


def sign(key, namespace, payload, *, signers, principal, automated, environ, application=None, name=None, lines=(), git_object=False,
         now=None, context=None):
    """(signature bytes, receipt) of the owner's signature over PAYLOAD with the private key file KEY in NAMESPACE, as the module's header
    says; OwnerSigError otherwise. Nothing is asked of the device or the person until every check before signing has passed."""
    if not isinstance(signers, Signers):
        raise OwnerSigError("usage", "signers is a snapshot from read_signers()")
    if not isinstance(payload, (bytes, bytearray)):
        raise OwnerSigError("usage", "the payload is bytes")
    payload = bytes(payload)
    if namespace not in POLICY:
        raise OwnerSigError("sig-namespace", "%r is not an owner namespace (%s)" % (namespace, ", ".join(POLICY)))
    if namespace == NS_GIT and git_object is not True:
        raise OwnerSigError("sig-reserved", "the git namespace is reserved for signed tag and commit objects; release files use %s"
                            % NS_FILE)
    if not isinstance(principal, str) or set(principal) & _PATTERN_CHARS or not _PRINCIPAL.match(principal):
        raise OwnerSigError("usage", "the principal %r is not a literal principal" % (principal,))
    if not isinstance(key, str) or not os.path.isabs(key):
        raise OwnerSigError("usage", "the key file is an absolute path, not %r" % (key,))
    if not hasattr(environ, "get"):
        raise OwnerSigError("usage", "environ is the caller's environment (a mapping: its process environment)")
    ctx = SignContext.live() if context is None else context
    if not isinstance(ctx, SignContext):
        raise OwnerSigError("usage", "context is a SignContext")
    _owner_context(ctx, environ)
    keygen = system_keygen() if ctx.keygen is None else ctx.keygen
    if not isinstance(keygen, str) or not os.path.isabs(keygen):
        raise OwnerSigError("usage", "the key tool is an absolute path, not %r" % (keygen,))
    when = _utc(now)

    data, real, st = _read_key_file(key, ctx.uid)
    cipher, owner = parse_private_key(data, key)
    _listed(signers, principal, namespace, owner, when, application)
    source = _automated_source(owner, _known_automated(automated))
    if source is not None:
        raise OwnerSigError("owner-key-unprotected" if owner.software else "signers-not-distinct",
                            "the owner key %s is also a key of %s: an owner key is never an automated signer's key"
                            % (owner.fingerprint, source))
    if owner.software:
        _software_rules(key, real, st, cipher, ctx)
    shown = describe(namespace, payload, key=owner, principal=principal, name=name, lines=lines, key_file=key)
    ctx.out.write("\n".join(shown) + "\n")
    ctx.out.flush()

    armored = _keygen_sign(keygen, data, payload, namespace, environ)
    sig = parse_signature(armored)
    if sig.key.blob != owner.blob:
        raise OwnerSigError("sign-failed", "the signature is by the key %s, not by %s" % (sig.key.fingerprint, owner.fingerprint))
    receipt = verify(payload, armored, signers=signers, principal=principal, namespace=namespace, application=application, now=when,
                     keygen=keygen, git_object=git_object)
    return armored, receipt


# ---- a signature made elsewhere (a request) ---------------------------------------------------------------------------

ORIGIN_REQUEST = "request"
ELSEWHERE_NOTE = "signed elsewhere"


def canonical_armor(armored):
    """The armoured signature ARMORED (bytes or text: a signature file as it came back) in the form ssh-keygen writes, as the module's
    header says; OwnerSigError sig-armor, sig-malformed, sig-kind or sig-mismatch otherwise."""
    if isinstance(armored, (bytes, bytearray)):
        if len(armored) > MAX_ARMOR:
            raise OwnerSigError("sig-armor", "the signature is %d bytes, over %d" % (len(armored), MAX_ARMOR))
        try:
            armored = bytes(armored).decode("ascii")
        except UnicodeDecodeError:
            raise OwnerSigError("sig-armor", "the signature is not ASCII") from None
    if not isinstance(armored, str):
        raise OwnerSigError("sig-armor", "the signature is not text")
    if len(armored) > MAX_ARMOR:
        raise OwnerSigError("sig-armor", "the signature is %d characters, over %d" % (len(armored), MAX_ARMOR))
    lines = [ln[:-1] if ln.endswith("\r") else ln for ln in armored.split("\n")]     # CR LF (or a CR before the end) -> LF
    while lines and not lines[0].strip(" \t"):
        lines.pop(0)
    while lines and not lines[-1].strip(" \t"):
        lines.pop()
    begins = sum(1 for ln in lines if ln.startswith("-----BEGIN "))
    if begins > 1:
        raise OwnerSigError("sig-armor", "the file holds %d armours: one signature is allowed" % begins)
    return _rearmor(parse_signature("\n".join(lines) + "\n"))


def accept(namespace, payload, armored, *, signers, principal, application=None, environ, git_object=False, now=None, context=None):
    """(canonical armoured signature, receipt) of the owner's signature ARMORED over PAYLOAD, made on another machine, as the module's
    header says; OwnerSigError otherwise. Nothing is signed, asked or shown here."""
    if not isinstance(signers, Signers):
        raise OwnerSigError("usage", "signers is a snapshot from read_signers()")
    if not isinstance(payload, (bytes, bytearray)):
        raise OwnerSigError("usage", "the payload is bytes")
    payload = bytes(payload)
    if namespace not in POLICY:
        raise OwnerSigError("sig-namespace", "%r is not an owner namespace (%s)" % (namespace, ", ".join(POLICY)))
    if namespace == NS_GIT and git_object is not True:
        raise OwnerSigError("sig-reserved", "the git namespace is reserved for signed tag and commit objects; release files use %s"
                            % NS_FILE)
    if not isinstance(principal, str) or set(principal) & _PATTERN_CHARS or not _PRINCIPAL.match(principal):
        raise OwnerSigError("usage", "the principal %r is not a literal principal" % (principal,))
    if not hasattr(environ, "get"):
        raise OwnerSigError("usage", "environ is the caller's environment (a mapping: its process environment)")
    ctx = SignContext.live() if context is None else context
    if not isinstance(ctx, SignContext):
        raise OwnerSigError("usage", "context is a SignContext")
    _owner_context(ctx, environ, terminal=False)
    keygen = system_keygen() if ctx.keygen is None else ctx.keygen
    if not isinstance(keygen, str) or not os.path.isabs(keygen):
        raise OwnerSigError("usage", "the key tool is an absolute path, not %r" % (keygen,))
    when = _utc(now)
    if namespace == NS_GIT:
        _describe_git(payload)                                 # a tag or commit object, as sign() requires (sign-payload)

    canonical = canonical_armor(armored)
    receipt = verify(payload, canonical, signers=signers, principal=principal, namespace=namespace, application=application, now=when,
                     keygen=keygen, git_object=git_object)
    receipt["origin"] = ORIGIN_REQUEST
    if receipt["software_key"]:
        receipt["note"] = "%s; %s" % (SOFTWARE_NOTE, ELSEWHERE_NOTE)
    return canonical, receipt


# ---- what this host's key tool can verify (qargi doctor, make doctor) -----------------------------------------------

# Two fixed vectors, one of each sk type, copied from tests/fixtures/owner-sig/vectors.json (ske-owner-git-05 and skp-owner-git-05; tests/test_owner_signers_status.py
# keeps the copy equal to the fixture). They are here and not read from tests/ because an installed copy of the tool has no tests directory and the doctor must be
# able to run the probe there. Each is a signature in the namespace git over PROBE_MESSAGE by PROBE_PRINCIPAL, made with touch and PIN (flags 0x05).
PROBE_MESSAGE = b"qargi owner signature test vector\nthe bytes every vector signs\n"
PROBE_PRINCIPAL = "owner@test.invalid"
PROBE_APPLICATION = "ssh:qargi-owner"
SK_PROBES = (
    (SK_ED, "sk-ssh-ed25519@openssh.com AAAAGnNrLXNzaC1lZDI1NTE5QG9wZW5zc2guY29tAAAAIK+hekCk4Oto75s9NFXpfEpxpQESOOHotGJWBE362OzIAAAAD3NzaDpxYXJnaS1vd25lcg==",
     "U1NIU0lHAAAAAQAAAFUAAAAac2stc3NoLWVkMjU1MTlAb3BlbnNzaC5jb20AAAAgr6F6QKTg62jvmz00Vel8SnGlARI44ei0YlYETfrY7MgAAAAPc3NoOnFhcmdpLW93bmVyAAAAA2dpdAAAAAAAAAAGc2hhNTEyAAAAZwAAABpzay1zc2gtZWQyNTUxOUBvcGVuc3NoLmNvbQAAAECZ0OH4wmq+HtwfXT6ywBLIffVjepH7LxCuOmPAL/4bZURjaRaE1D+H7IvpAaBv6Pzx9t19sZeKpDaxD2D5v4MMBQAAAGU="),
    (SK_EC, "sk-ecdsa-sha2-nistp256@openssh.com AAAAInNrLWVjZHNhLXNoYTItbmlzdHAyNTZAb3BlbnNzaC5jb20AAAAIbmlzdHAyNTYAAABBBNJjHIquA/Tdz5zfIJA9mQXLOJrNOAldaiCupMTHkBy9PEg5KXvzof++lR/gJUACA6F5zDt/1klkuDBIPI4mi48AAAAPc3NoOnFhcmdpLW93bmVy",
     "U1NIU0lHAAAAAQAAAIoAAAAic2stZWNkc2Etc2hhMi1uaXN0cDI1NkBvcGVuc3NoLmNvbQAAAAhuaXN0cDI1NgAAAEEE0mMciq4D9N3PnN8gkD2ZBcs4ms04CV1qIK6kxMeQHL08SDkpe/Oh/76VH+AlQAIDoXnMO3/WSWS4MEg8jiaLjwAAAA9zc2g6cWFyZ2ktb3duZXIAAAADZ2l0AAAAAAAAAAZzaGE1MTIAAAB5AAAAInNrLWVjZHNhLXNoYTItbmlzdHAyNTZAb3BlbnNzaC5jb20AAABKAAAAIQDcmFK1ZfFlMGYO1N6FOpdU2th+uhVx4awGL/eEbSQjjQAAACEAk3fZXlNpADhqrCOqqd2/S1/ccYw3KPIp6MQ7beX2+8oFAAAAbA=="),
)
VERSION_TIMEOUT = 10
_OPENSSH_VERSION = re.compile(r"OpenSSH_([0-9][0-9A-Za-z._-]*?)[, ]")


def sk_probe(keygen=None):
    """[(key type, None or why not)] for the two sk types: whether the key tool KEYGEN (default system_keygen()'s) verifies the fixed signature of that
    type through verify(), as every caller does (the signature parsed here, authenticated by `ssh-keygen -Y verify`, the flags read from the same bytes);
    None means it does. OwnerSigError keygen-missing or keygen-unsafe when there is no key tool to ask."""
    keygen = system_keygen() if keygen is None else keygen
    out = []
    for key_type, public, body in SK_PROBES:
        line = ('%s namespaces="%s" %s\n' % (PROBE_PRINCIPAL, NS_GIT, public)).encode("ascii")
        armored = (BEGIN + "\n" + "\n".join(body[i:i + 70] for i in range(0, len(body), 70)) + "\n" + END + "\n").encode("ascii")
        try:
            signers = Signers("(the fixed vector)", False, line, parse_signers(line))
            verify(PROBE_MESSAGE, armored, signers=signers, principal=PROBE_PRINCIPAL, namespace=NS_GIT, application=PROBE_APPLICATION,
                   keygen=keygen, git_object=True)
            out.append((key_type, None))
        except OwnerSigError as e:
            out.append((key_type, str(e)))
    return out


def keygen_version(keygen):
    """The OpenSSH version of the key tool KEYGEN (10.0p2), read from `-V` of the client program next to it (the key tool has no version option), or None
    when that cannot be read. It runs with an environment built from nothing."""
    client = os.path.join(os.path.dirname(keygen), "ssh")
    try:
        p = subprocess.run([client, "-V"], stdin=subprocess.DEVNULL, capture_output=True, timeout=VERSION_TIMEOUT, cwd="/",
                           env={"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = _OPENSSH_VERSION.search((p.stdout + p.stderr).decode("ascii", "replace") + " ")
    return m.group(1) if m else None


# ---- qargi owner signers status ---------------------------------------------------------------------------------------

STATUS_KIND = "qargi-owner-signers-status"
STATUS_SCHEMA = 1
STATUS_USAGE = "usage: qargi owner signers status [--project NAME] [--json]"
# the three things an owner line may be accepted for: (the label shown, the namespace of POLICY)
ACCEPTS = (("git", NS_GIT), ("qargi-release-file/1", NS_FILE), ("grants", NS_GRANT))
_APP_ANSWER = {"owner": "application", "grant": "grant_application"}      # POLICY's application kind -> the project answer under owner.


def _accepted(entry, namespace, now, answers):
    """(True, "") when the line ENTRY would be accepted for NAMESPACE at NOW, else (False, why). ANSWERS ({principal, application, grant_application} of
    a project's owner answers) or None: with them the line's principal must be owner.principal and an sk key's application the answer of the row; without
    them neither is checked (the caller says so)."""
    row = POLICY[namespace]
    if namespace not in entry.namespaces:
        return False, "the line does not list the namespace %s" % namespace
    if entry.key.type not in row["types"]:
        return False, "a %s key does not sign %s, which admits only %s" % (entry.key.type, namespace, ", ".join(row["types"]))
    if entry.valid_before is not None and now >= entry.valid_before:
        return False, "valid-before %s has passed" % entry.valid_before_text
    if answers is not None:
        if entry.principal != answers.get("principal"):
            return False, "the principal is not owner.principal (%s)" % (answers.get("principal") or "not set")
        if entry.key.type in SK_TYPES:
            key = _APP_ANSWER[row["application"]]
            if not answers.get(key):
                return False, "owner.%s is not set" % key
            if entry.key.application != answers[key]:
                return False, "the application %s is not owner.%s (%s)" % (entry.key.application, key, answers[key])
    return True, ""


def signers_status(signers, now=None, answers=None, project=None):
    """The status document (a dict of the kind qargi-owner-signers-status) of the snapshot SIGNERS at NOW: where the file is and whether it is protected,
    its sha256, and for each line its principal, key type, fingerprint, application, namespaces, valid-before and, for git, qargi-release-file/1 and
    grants, whether it would be accepted (and why not). ANSWERS and PROJECT: the project's owner answers (see _accepted) and its name, or None."""
    if not isinstance(signers, Signers):
        raise OwnerSigError("usage", "signers is a snapshot from read_signers()")
    when = _utc(now)
    lines = []
    for e in signers.entries:
        accepted = {}
        for label, ns in ACCEPTS:
            ok, why = _accepted(e, ns, when, answers)
            accepted[label] = {"namespace": ns, "accepted": ok, "why": why or None}
        lines.append({"line": e.lineno, "principal": e.principal, "key_type": e.key.type, "key_fingerprint": e.key.fingerprint,
                      "application": e.key.application, "software_key": e.key.software, "namespaces": list(e.namespaces),
                      "valid_before": e.valid_before_text, "accepted": accepted})
    return {"kind": STATUS_KIND, "schema": STATUS_SCHEMA, "path": signers.path, "protected": not signers.unprotected,
            "sha256": signers.sha256, "checked_at": when.strftime("%Y-%m-%dT%H:%M:%SZ"), "project": project,
            "answers_checked": answers is not None, "lines": lines}


def status_text(doc):
    """The lines `qargi owner signers status` prints for the document DOC of signers_status()."""
    out = ["location: %s" % doc["path"],
           "protection: " + ("protected (root-owned, under /etc/qargi: this user cannot rewrite it)" if doc["protected"] else
                             "unprotected: not protected from this user (the file of the qargi home, which this user can rewrite; "
                             "/etc/qargi/owner_signers, owned by root, is the protected place)"),
           "sha256: %s" % doc["sha256"],
           "checked at: %s" % doc["checked_at"],
           "lines: %d" % len(doc["lines"])]
    if doc["answers_checked"]:
        out.append("project: %s (a line counts only for owner.principal, and an sk key only for the application its row asks for)" % doc["project"])
    else:
        out.append("project: none given (--project NAME also checks the principal and the application against the project's owner answers)")
    for ln in doc["lines"]:
        out.append("")
        out.append("line %d: %s  %s%s" % (ln["line"], ln["principal"], ln["key_type"], "  (software key: no touch or PIN)" if ln["software_key"] else ""))
        out.append("  key: %s%s" % (ln["key_fingerprint"], "  application %s" % ln["application"] if ln["application"] else ""))
        out.append("  namespaces: %s   valid-before: %s" % (", ".join(ln["namespaces"]), (ln["valid_before"] + " (UTC)") if ln["valid_before"] else "none"))
        for label, a in ln["accepted"].items():
            out.append("  accepted for %s: %s" % (label, "yes" if a["accepted"] else "no (%s)" % a["why"]))
    return out


def _project_answers(name):
    """(principal, application, grant_application) of the stored project NAME as a dict, or OwnerSigError usage when there is no such project."""
    import json
    import paths
    path = os.path.join(paths.conf(), "projects", name + ".json")
    if "/" in name or not os.path.isfile(path):
        raise OwnerSigError("usage", "no stored project '%s'" % name)
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        raise OwnerSigError("usage", "the answers of project %s cannot be read" % name) from None
    own = doc.get("owner") if isinstance(doc, dict) and isinstance(doc.get("owner"), dict) else {}
    return {k: own.get(k) if isinstance(own.get(k), str) else None for k in ("principal", "application", "grant_application")}


def _repo_around(path):
    """The work tree around PATH (the directory with a .git entry above it), or None."""
    path = os.path.realpath(path)
    while True:
        if os.path.lexists(os.path.join(path, ".git")):
            return path
        up = os.path.dirname(path)
        if up == path:
            return None
        path = up


def main(argv):
    """qargi owner signers status [--project NAME] [--json]: read only. Exit 0 with the status; 1 when the signers file is refused (the refusal code
    and text on standard error, nothing on standard output); 2 for a wrong call."""
    import json
    argv = list(argv)
    if argv[:1] == ["sk-probe"] and len(argv) == 1:           # make doctor: one line, always exit 0
        try:
            keygen = system_keygen()
        except OwnerSigError as e:
            print("expected: no ssh-keygen to verify an sk signature with (%s)" % e)
            return 0
        bad = [(t, why) for t, why in sk_probe(keygen) if why]
        version = keygen_version(keygen) or "of an unknown version"
        if bad:
            print("expected: ssh-keygen %s does not verify %s (owner keys of those types are refused; OpenSSH 8.2 or newer verifies sk signatures)"
                  % (version, " or ".join(t for t, _ in bad)))
        else:
            print("ok: ssh-keygen %s verifies an sk-ssh-ed25519 and an sk-ecdsa signature (the fixed vectors of tests/fixtures/owner-sig)" % version)
        return 0
    if argv[:2] != ["signers", "status"]:
        print(STATUS_USAGE, file=sys.stderr)
        return 2
    as_json, project = False, None
    rest = argv[2:]
    while rest:
        a = rest.pop(0)
        if a == "--json":
            as_json = True
        elif a == "--project" and rest and project is None:
            project = rest.pop(0)
        else:
            print("qargi owner signers status: unexpected %s\n%s" % (a, STATUS_USAGE), file=sys.stderr)
            return 2
    try:
        answers = _project_answers(project) if project is not None else None
    except OwnerSigError as e:
        print("qargi owner signers status: %s\n%s" % (str(e).split(": ", 1)[1], STATUS_USAGE), file=sys.stderr)
        return 2
    try:
        signers = read_signers(automated=automated_keys(repo=_repo_around(os.getcwd())))
        doc = signers_status(signers, answers=answers, project=project)
    except OwnerSigError as e:
        print("qargi owner signers status: refused: %s" % e, file=sys.stderr)
        return 1
    print(json.dumps(doc, indent=2, sort_keys=True) if as_json else "\n".join(status_text(doc)))
    return 0


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    sys.exit(main(sys.argv[1:]))
