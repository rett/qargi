#!/usr/bin/env python3
"""lib/marshal_sign.py: the signed payload, the signature round trip with the real OpenSSH key tool, hostile armor, the signers
file and the accepted high-water mark. Offline. Skips (with a message) when the key tool is not installed.
Run: python3 tests/test_marshal_sign_unit.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import base64, contextlib, json, os, shutil, stat, subprocess, sys, tempfile, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, '..', 'lib')
sys.path.insert(0, LIB)
import marshal_sign as M  # noqa: E402
import owner_sig_harness as H  # noqa: E402
import release_layout  # noqa: E402

REAL = shutil.which('ssh-keygen')
OID1 = 'a' * 40
OID2 = 'b' * 40
OID3 = 'c' * 40
BEGIN = '-----BEGIN SSH SIGNATURE-----'
END = '-----END SSH SIGNATURE-----'


def setUpModule():
    if not REAL:
        raise unittest.SkipTest('ssh-keygen is not installed: the signing tests need the real OpenSSH key tool')


@contextlib.contextmanager
def env(**kv):
    old = {k: os.environ.get(k) for k in kv}
    os.environ.update({k: str(v) for k, v in kv.items()})
    try:
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='sign.')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.key = os.path.join(self.tmp, 'cred', 'marshal_ed25519')
        self.signers = os.path.join(self.tmp, 'state', 'marshal', 'proj.signers')
        self.line = M.keygen(self.key, 'alice@laptop')
        M.signers_add(self.signers, self.line)
        self.payload = M.signed_payload('proj', 'feat', 'features', 3, OID1, 'lead-1', {'feature': 'feat', 'status': 'open'})

    def fake(self, body):
        p = os.path.join(self.tmp, 'fake-keygen')
        with open(p, 'w') as f:
            f.write('#!/bin/sh\n' + body)
        os.chmod(p, 0o755)
        return p


class Canonical(unittest.TestCase):
    def test_form_is_stable(self):
        a = M.canonical_json({'b': [1, 2, {'z': None, 'a': True}], 'a': 'café'})
        self.assertEqual(a, b'{"a":"caf\\u00e9","b":[1,2,{"a":true,"z":null}]}')
        self.assertEqual(a, M.canonical_json({'a': 'café', 'b': [1, 2, {'a': True, 'z': None}]}))

    def test_floats_are_refused(self):
        for bad in (1.5, {'a': [0.0]}, {'a': {'b': float('nan')}}):
            with self.assertRaises(ValueError):
                M.canonical_json(bad)

    def test_non_string_keys_and_unknown_types_are_refused(self):
        for bad in ({1: 'a'}, {'a': object()}, {'a': {1, 2}}):
            with self.assertRaises(ValueError):
                M.canonical_json(bad)

    def test_payload_shape(self):
        p = M.signed_payload('proj', 'feat', 'done', 0, None, None, {'x': 1})
        d = json.loads(p)
        self.assertEqual(sorted(d), ['feature', 'kind', 'lead', 'ns', 'parent', 'project', 'record_sha256', 'rev', 'v'])
        self.assertEqual((d['v'], d['ns'], d['kind'], d['rev'], d['parent'], d['lead']), (1, 'qargi-marshal-r2', 'done', 0, None, None))
        self.assertEqual(len(d['record_sha256']), 64)
        self.assertEqual(p, M.signed_payload('proj', 'feat', 'done', 0, None, None, {'x': 1}))
        self.assertNotEqual(p, M.signed_payload('proj', 'feat', 'done', 0, None, None, {'x': 2}))

    def test_payload_refuses_bad_fields(self):
        for args in (('proj', 'feat', 'other', 1, None, None, {}), ('proj', 'feat', 'done', -1, None, None, {}),
                     ('proj', 'feat', 'done', True, None, None, {}), ('proj', 'feat', 'done', 1, 'xyz', None, {}),
                     ('proj', 'feat', 'done', 1, None, None, {'f': 1.5}), ('proj', 'feat', 'done', 1, None, 5, {}),
                     ('proj', 'feat', 'done', 1, None, None, [])):
            with self.assertRaises(ValueError, msg=repr(args)):
                M.signed_payload(*args)


class Sign(Base):
    def test_round_trip(self):
        arm = M.sign(self.payload, self.key)
        self.assertTrue(arm.startswith(BEGIN + '\n') and arm.rstrip().endswith(END))
        self.assertEqual(M.verify(self.payload, arm, self.signers, 'alice@laptop'), (True, ''))

    def test_key_is_0600_and_line_is_signers_format(self):
        self.assertEqual(stat.S_IMODE(os.stat(self.key).st_mode), 0o600)
        self.assertRegex(self.line, r'^alice@laptop namespaces="qargi-marshal" ssh-ed25519 [A-Za-z0-9+/]+=*$')
        self.assertTrue(os.path.isfile(self.key + '.pub'))

    def test_keygen_never_overwrites(self):
        with self.assertRaises(M.SignError):
            M.keygen(self.key, 'bob@laptop')

    def test_tampered_payload(self):
        arm = M.sign(self.payload, self.key)
        other = M.signed_payload('proj', 'feat', 'features', 4, OID1, 'lead-1', {'feature': 'feat', 'status': 'open'})
        ok, why = M.verify(other, arm, self.signers, 'alice@laptop')
        self.assertFalse(ok)
        self.assertTrue(why)

    def test_wrong_key(self):
        key2 = os.path.join(self.tmp, 'other_key')
        M.keygen(key2, 'alice@laptop')
        ok, _ = M.verify(self.payload, M.sign(self.payload, key2), self.signers, 'alice@laptop')
        self.assertFalse(ok)

    def test_wrong_namespace(self):
        arm = M.sign(self.payload, self.key, 'other-ns')
        self.assertFalse(M.verify(self.payload, arm, self.signers, 'alice@laptop')[0])
        self.assertFalse(M.verify(self.payload, arm, self.signers, 'alice@laptop', 'other-ns')[0])
        arm = M.sign(self.payload, self.key)
        self.assertFalse(M.verify(self.payload, arm, self.signers, 'alice@laptop', 'other-ns')[0])

    def test_unknown_principal(self):
        arm = M.sign(self.payload, self.key)
        ok, why = M.verify(self.payload, arm, self.signers, 'mallory@host')
        self.assertFalse(ok)
        self.assertTrue(why)

    def test_principal_that_is_not_the_signer(self):
        key2 = os.path.join(self.tmp, 'key2')
        M.signers_add(self.signers, M.keygen(key2, 'bob@desk'))
        arm = M.sign(self.payload, key2)
        self.assertTrue(M.verify(self.payload, arm, self.signers, 'bob@desk')[0])
        self.assertFalse(M.verify(self.payload, arm, self.signers, 'alice@laptop')[0])

    def test_revoked_key(self):
        arm = M.sign(self.payload, self.key)
        self.assertTrue(M.verify(self.payload, arm, self.signers, 'alice@laptop')[0])
        self.assertTrue(M.signers_remove(self.signers, 'alice@laptop'))
        ok, _ = M.verify(self.payload, arm, self.signers, 'alice@laptop')
        self.assertFalse(ok)

    def test_signer_names_that_are_not_ids(self):
        arm = M.sign(self.payload, self.key)
        for bad in ('-alice@laptop', '', 'a b', 'a\nb', 'alice@laptop\x00', 'x' * 200, None):
            ok, why = M.verify(self.payload, arm, self.signers, bad)
            self.assertFalse(ok, repr(bad))
            self.assertTrue(why)

    def test_signers_file_must_be_a_regular_file(self):
        arm = M.sign(self.payload, self.key)
        link = os.path.join(self.tmp, 'link.signers')
        os.symlink(self.signers, link)
        ok, why = M.verify(self.payload, arm, link, 'alice@laptop')
        self.assertFalse(ok)
        self.assertIn('symlink', why)
        self.assertFalse(M.verify(self.payload, arm, self.tmp, 'alice@laptop')[0])
        self.assertFalse(M.verify(self.payload, arm, os.path.join(self.tmp, 'absent'), 'alice@laptop')[0])

    def test_sign_refuses_an_open_or_linked_key(self):
        os.chmod(self.key, 0o644)
        with self.assertRaises(M.SignError):
            M.sign(self.payload, self.key)
        os.chmod(self.key, 0o600)
        link = os.path.join(self.tmp, 'keylink')
        os.symlink(self.key, link)
        with self.assertRaises(M.SignError):
            M.sign(self.payload, link)
        with self.assertRaises(M.SignError):
            M.sign(self.payload, os.path.join(self.tmp, 'absent'))

    def test_oversize_payload_is_refused(self):
        with self.assertRaises(M.SignError):
            M.sign(b'x' * (M.MAX_MESSAGE + 1), self.key)
        self.assertFalse(M.verify(b'x' * (M.MAX_MESSAGE + 1), M.sign(self.payload, self.key), self.signers, 'alice@laptop')[0])


class Armor(Base):
    def verify(self, arm):
        return M.verify(self.payload, arm, self.signers, 'alice@laptop')

    def test_hostile_armor(self):
        good = M.sign(self.payload, self.key)
        body = good.strip().splitlines()[1:-1]
        cases = {
            'two blocks': good + good,
            'text before': 'hello\n' + good,
            'text after': good + 'hello\n',
            'oversize': BEGIN + '\n' + 'A' * (M.MAX_ARMOR + 10) + '\n' + END + '\n',
            'not base64': BEGIN + '\n' + 'AAAA!AAA\n' + END + '\n',
            'space in body': BEGIN + '\n' + body[0][:10] + ' ' + body[0][10:] + '\n' + END + '\n',
            'control chars': BEGIN + '\n' + body[0][:10] + '\x1b[2J' + body[0][10:] + '\n' + END + '\n',
            'carriage return': good.replace('\n', '\r\n'),
            'nul': BEGIN + '\n' + 'AAAA\x00AAA\n' + END + '\n',
            'empty body': BEGIN + '\n' + END + '\n',
            'no end': BEGIN + '\n' + body[0] + '\n',
            'no begin': '\n'.join(body) + '\n' + END + '\n',
            'unicode': BEGIN + '\n' + 'AAAAéAAA\n' + END + '\n',
            'empty': '',
            'none': None,
            'int': 5,
        }
        for name, arm in cases.items():
            ok, why = self.verify(arm)
            self.assertFalse(ok, name)
            self.assertTrue(why, name)

    def test_bytes_armor_is_accepted_and_trailing_newline_optional(self):
        good = M.sign(self.payload, self.key)
        self.assertTrue(self.verify(good.encode())[0])
        self.assertTrue(self.verify(good.rstrip('\n'))[0])

    def test_bad_base64_content_is_rejected_by_the_tool(self):
        ok, why = self.verify(BEGIN + '\n' + 'AAAA\n' + END + '\n')
        self.assertFalse(ok)
        self.assertTrue(why)

    def test_armor_from_message(self):
        good = M.sign(self.payload, self.key)
        arm, why = M.armor_from_message('Marshal feat rev 3\n\n' + good)
        self.assertEqual((arm.strip(), why), (good.strip(), ''))
        self.assertTrue(self.verify(arm)[0])
        for bad in ('no signature here\n', 'x\n\n' + good + good, 'x' * (M.MAX_MESSAGE + 1), 'x\n' + BEGIN + '\nAAAA\n', 'x\n' + END + '\n' + good,
                    'x\n' + good + '\n' + BEGIN + '\n', 5, None, 'x\n' + BEGIN + '\n' + END + '\n'):
            arm, why = M.armor_from_message(bad)
            self.assertEqual(arm, '', repr(bad)[:40])
            self.assertTrue(why)

    def test_message_may_be_bytes(self):
        good = M.sign(self.payload, self.key)
        self.assertEqual(M.armor_from_message(('s\n\n' + good).encode())[1], '')


class Timeout(Base):
    def test_slow_tool_is_killed(self):
        slow = self.fake('exec sleep 30\n')
        arm = M.sign(self.payload, self.key)
        with env(QARGI_MARSHAL_KEYGEN=slow, QARGI_MARSHAL_SIGN_TIMEOUT='0.5'):
            ok, why = M.verify(self.payload, arm, self.signers, 'alice@laptop')
            self.assertFalse(ok)
            self.assertIn('timed out', why)
            with self.assertRaises(M.SignError) as c:
                M.sign(self.payload, self.key)
            self.assertIn('timed out', str(c.exception))

    def test_missing_tool(self):
        arm = M.sign(self.payload, self.key)
        with env(QARGI_MARSHAL_KEYGEN=os.path.join(self.tmp, 'absent')):
            ok, why = M.verify(self.payload, arm, self.signers, 'alice@laptop')
            self.assertFalse(ok)
            self.assertTrue(why)
            with self.assertRaises(M.SignError):
                M.sign(self.payload, self.key)

    def test_tool_that_prints_junk_does_not_pass(self):
        junk = self.fake('cat >/dev/null\necho Good signature for anyone\nexit 0\n')
        arm = M.sign(self.payload, self.key)
        with env(QARGI_MARSHAL_KEYGEN=junk):
            # find-principals prints nothing the signer matches
            self.assertFalse(M.verify(self.payload, arm, self.signers, 'alice@laptop')[0])
            with self.assertRaises(M.SignError):
                M.sign(self.payload, self.key)


class Argv(Base):
    def test_private_key_never_in_argv(self):
        log = os.path.join(self.tmp, 'argv.log')
        spy = self.fake('for a in "$@"; do echo "$a" >> %s; done\necho SEPARATOR >> %s\nexec %s "$@"\n' % (log, log, REAL))
        with open(self.key) as f:
            secret = [ln.strip() for ln in f if ln.strip() and not ln.startswith('-----')]
        self.assertTrue(secret)
        with env(QARGI_MARSHAL_KEYGEN=spy):
            arm = M.sign(self.payload, self.key)
            self.assertTrue(M.verify(self.payload, arm, self.signers, 'alice@laptop')[0])
        with open(log) as f:
            logged = f.read()
        self.assertIn(os.path.abspath(self.key), logged)  # the path is passed, never the contents
        for piece in secret:
            self.assertNotIn(piece, logged)
        self.assertNotIn(self.payload.decode(), logged)
        self.assertNotIn(arm.splitlines()[1], logged)


class Signers(Base):
    def test_add_list_remove(self):
        key2 = os.path.join(self.tmp, 'key2')
        line2 = M.keygen(key2, 'bob@desk')
        M.signers_add(self.signers, line2)
        self.assertEqual([p for p, _, _ in M.signers_list(self.signers)], ['alice@laptop', 'bob@desk'])
        self.assertEqual(stat.S_IMODE(os.stat(self.signers).st_mode), 0o600)
        self.assertTrue(M.signers_remove(self.signers, 'alice@laptop'))
        self.assertFalse(M.signers_remove(self.signers, 'alice@laptop'))
        self.assertEqual([p for p, _, _ in M.signers_list(self.signers)], ['bob@desk'])
        self.assertEqual(M.signers_list(os.path.join(self.tmp, 'absent')), [])
        self.assertEqual(os.listdir(os.path.dirname(self.signers)), ['proj.signers'])  # no temp file left behind

    def test_add_refuses_what_is_not_a_signer_line(self):
        key = M.signers_list(self.signers)[0][2]
        bad = ('', 'alice@laptop ssh-ed25519 ' + key, '-x namespaces="qargi-marshal" ssh-ed25519 ' + key,
               'x@y namespaces="*" ssh-ed25519 ' + key, 'x@y namespaces="qargi-marshal" ssh-rsa ' + key,
               'x@y namespaces="qargi-marshal" ssh-ed25519 ' + key + '\nz@y namespaces="qargi-marshal" ssh-ed25519 ' + key,
               'x@y namespaces="qargi-marshal",cert-authority ssh-ed25519 ' + key, 'x@y namespaces="qargi-marshal" ssh-ed25519 !!', None)
        for b in bad:
            with self.assertRaises(M.SignError, msg=repr(b)):
                M.signers_add(self.signers, b)
        with self.assertRaises(M.SignError):
            M.signers_add(self.signers, self.line)  # the principal is already there: remove it first
        self.assertEqual(len(M.signers_list(self.signers)), 1)

    def test_remove_keeps_every_other_line(self):
        with open(self.signers, 'a') as f:
            f.write('# kept comment\n')
        M.signers_add(self.signers, M.keygen(os.path.join(self.tmp, 'k2'), 'bob@desk'))
        M.signers_remove(self.signers, 'bob@desk')
        with open(self.signers) as f:
            self.assertEqual(f.read(), self.line + '\n# kept comment\n')

    # what a comment may not hold when it is added: the characters str.splitlines() splits at, other controls, non-ASCII text and the single quote
    HIDDEN = ('\u2028', '\u2029', '\x85', '\x0b', '\x0c', '\x1c', '\x1d', '\x1e', '\r', '\n', '\t', '\x00', '\x7f', '\u202e', '\u00e9', "'")

    def test_add_refuses_a_comment_that_can_hide_something(self):
        for ns in (M.NS, 'qargi-suite-run/1'):
            f = os.path.join(self.tmp, 'state', 'marshal', ns.replace('/', '-'))
            k1, k2 = (M.keygen(os.path.join(self.tmp, n + ns.replace('/', '-')), n).split()[-1] for n in ('one', 'two'))
            line, evil = ('%s namespaces="%s" ssh-ed25519 %s' % (p, ns, k) for p, k in (('hostb', k1), ('evil', k2)))
            for c in self.HIDDEN:
                for bad in (line + ' note' + c + evil, line + c + evil, line + ' note' + c, line + c, c + line):
                    with self.assertRaises(M.SignError, msg=repr((ns, bad))):
                        M.signers_add(f, bad, ns)
            self.assertFalse(os.path.exists(f))
            M.signers_add(f, line + ' the "second" host, room 4', ns)
            self.assertEqual(M.signers_list(f, ns), [('hostb', 'ssh-ed25519', k1)])

    def test_only_a_line_feed_ends_a_line_of_the_file(self):
        """A file with such a comment in it (written by hand): the key tool reads one line there, and so do list, add and remove."""
        ns = 'qargi-suite-run/1'
        hidden = os.path.join(self.tmp, 'hidden')
        k2 = M.keygen(hidden, 'evil').split()[-1]
        k1 = M.signers_list(self.signers)[0][2]
        for c in self.HIDDEN:
            if c in '\n\x00':
                continue
            f = os.path.join(self.tmp, 'by-hand')
            first = 'hostb namespaces="%s" ssh-ed25519 %s note%sevil namespaces="%s" ssh-ed25519 %s' % (ns, k1, c, ns, k2)
            with open(f, 'w', encoding='utf-8', newline='') as fh:
                fh.write(first + '\n')
            self.assertEqual([p for p, _, _ in M.signers_list(f, ns)], ['hostb'], repr(c))
            M.signers_add(f, 'hostc namespaces="%s" ssh-ed25519 %s' % (ns, k1), ns)
            with open(f, encoding='utf-8', newline='') as fh:
                self.assertEqual(fh.read().split('\n')[0], first, repr(c))
            self.assertFalse(M.verify(self.payload, M.sign(self.payload, hidden, ns), f, 'evil', ns)[0], repr(c))
            self.assertTrue(M.signers_remove(f, 'hostb', ns), repr(c))
            with open(f, encoding='utf-8') as fh:
                self.assertNotIn(k2, fh.read(), repr(c))

    def test_symlinked_signers_file_is_refused(self):
        link = os.path.join(self.tmp, 'link.signers')
        os.symlink(self.signers, link)
        with self.assertRaises(M.SignError):
            M.signers_add(link, M.keygen(os.path.join(self.tmp, 'k2'), 'bob@desk'))
        with self.assertRaises(M.SignError):
            M.signers_remove(link, 'alice@laptop')
        with self.assertRaises(M.SignError):
            M.signers_list(link)
        self.assertTrue(os.path.islink(link))

    def test_remove_principal_must_be_an_id(self):
        for bad in ('-x', '', 'a b', None):
            with self.assertRaises(M.SignError, msg=repr(bad)):
                M.signers_remove(self.signers, bad)


CR = 'check-record/1'
MIB = 1024 * 1024
BAD_NS = ('', '/', 'check-record//1', '/check-record/1', 'check-record/1/', 'Check-record/1', 'check-record/.1', 'check-record/-1',
          '.check-record', '-check-record', 'check record/1', 'check-record/1\n', 'check-record/1\x00', 'check-record/1,qargi-marshal',
          'qargi-marshal,check-record/1', '*', 'check-record/*', 'check-record/1"', '!qargi-marshal', 'check-record/1 ', 'сheck-record/1',
          'a' * 65, 'a/' * 32 + 'b', None, b'check-record/1', ['check-record/1'], 1)


class CheckRecordNamespace(Base):
    """The namespace check-record/1 (spec check-record/1, section 10): a '/' in a namespace, its own allowed signers lines, a payload cap of
    1 MiB that is its alone, and signatures that never cross between it and qargi-marshal (fixtures S04 and V13)."""

    def setUp(self):
        super().setUp()
        self.crline = self.line.replace('namespaces="qargi-marshal"', 'namespaces="check-record/1"')
        self.assertNotEqual(self.crline, self.line)
        self.crsigners = os.path.join(self.tmp, 'trust', 'allowed_signers')
        M.signers_add(self.crsigners, self.crline, CR)

    def record(self, size):
        head = b'{"pad":"'
        return head + b'x' * (size - len(head) - 2) + b'"}'

    def test_the_constants(self):
        self.assertEqual(M.CHECK_RECORD_NS, CR)
        self.assertEqual((M.max_payload(M.NS), M.max_payload(CR)), (8192, MIB))
        self.assertEqual(M.MAX_ARMOR, 2048)
        for other in ('other-ns', 'check-record/2', 'check-record', 'qargi-marshal-r2', None, ['x'], b'check-record/1'):
            self.assertEqual(M.max_payload(other), 8192, repr(other))

    def test_a_one_mib_record_signs_and_verifies(self):
        rec = self.record(MIB)
        self.assertEqual(len(rec), MIB)
        arm = M.sign(rec, self.key, CR)
        self.assertLessEqual(len(arm), M.MAX_ARMOR)
        self.assertEqual(M.verify(rec, arm, self.crsigners, 'alice@laptop', CR), (True, ''))
        self.assertFalse(M.verify(rec[:-1] + b'!', arm, self.crsigners, 'alice@laptop', CR)[0])
        self.assertFalse(M.verify(rec[:-1], arm, self.crsigners, 'alice@laptop', CR)[0])

    def test_over_one_mib_is_refused_under_check_record(self):
        with self.assertRaises(M.SignError) as c:
            M.sign(self.record(MIB + 1), self.key, CR)
        self.assertIn('%d bytes' % MIB, str(c.exception))
        arm = M.sign(self.record(MIB), self.key, CR)
        self.assertEqual(M.verify(self.record(MIB) + b' ', arm, self.crsigners, 'alice@laptop', CR),
                         (False, 'the signed payload is empty or over %d bytes' % MIB))
        with self.assertRaises(M.SignError):
            M.sign(b'', self.key, CR)

    def test_the_marshal_cap_is_unchanged(self):
        big = b'x' * 8192
        self.assertTrue(M.verify(big, M.sign(big, self.key), self.signers, 'alice@laptop')[0])
        for ns in (M.NS, 'other/ns'):
            with self.assertRaises(M.SignError) as c:
                M.sign(b'x' * 8193, self.key, ns)
            self.assertEqual(str(c.exception), 'nothing to sign, or more than 8192 bytes')
        self.assertEqual(M.verify(b'x' * 8193, M.sign(big, self.key), self.signers, 'alice@laptop'),
                         (False, 'the signed payload is empty or over 8192 bytes'))
        self.assertEqual(M.verify(b'x' * 8193, M.sign(big, self.key), self.signers, 'alice@laptop', M.NS),
                         (False, 'the signed payload is empty or over 8192 bytes'))

    def test_a_marshal_signature_is_not_a_check_record_signature_and_the_reverse(self):
        rec = self.record(4096)
        marshal = M.sign(rec, self.key)
        check = M.sign(rec, self.key, CR)
        self.assertTrue(M.verify(rec, marshal, self.signers, 'alice@laptop')[0])
        self.assertTrue(M.verify(rec, check, self.crsigners, 'alice@laptop', CR)[0])
        # each signers file names the key for its own namespace only (spec 10.1)
        self.assertFalse(M.verify(rec, marshal, self.crsigners, 'alice@laptop', CR)[0])           # V13
        self.assertFalse(M.verify(rec, check, self.signers, 'alice@laptop')[0])
        self.assertFalse(M.verify(rec, marshal, self.signers, 'alice@laptop', CR)[0])
        self.assertFalse(M.verify(rec, check, self.crsigners, 'alice@laptop')[0])
        # the key listed for both namespaces: the signature's own namespace still decides
        both = os.path.join(self.tmp, 'both.signers')
        with open(both, 'w') as f:
            f.write(self.line.replace('namespaces="qargi-marshal"', 'namespaces="qargi-marshal,check-record/1"') + '\n')
        self.assertTrue(M.verify(rec, marshal, both, 'alice@laptop')[0])
        self.assertTrue(M.verify(rec, check, both, 'alice@laptop', CR)[0])
        ok, why = M.verify(rec, marshal, both, 'alice@laptop', CR)
        self.assertFalse(ok)
        self.assertIn('namespace', why)
        ok, why = M.verify(rec, check, both, 'alice@laptop')
        self.assertFalse(ok)
        self.assertIn('namespace', why)

    def test_s04_with_the_key_tool_itself(self):
        rec = self.record(512)
        d = os.path.join(self.tmp, 's04')
        os.mkdir(d)
        with open(os.path.join(d, 'r.json'), 'wb') as f:
            f.write(rec)
        with open(os.path.join(d, 'r.json.sig'), 'w') as f:
            f.write(M.sign(rec, self.key, CR))
        for ns, want in ((CR, 0), (M.NS, None)):
            r = subprocess.run([REAL, '-Y', 'verify', '-n', ns, '-I', 'alice@laptop', '-f', self.crsigners, '-s', os.path.join(d, 'r.json.sig')],
                               input=rec, capture_output=True, timeout=60)
            if want is None:
                self.assertNotEqual(r.returncode, 0, ns)
            else:
                self.assertEqual(r.returncode, want, r.stderr)

    def test_a_malformed_namespace_is_refused(self):
        calls = os.path.join(self.tmp, 'calls')
        spy = self.fake('echo called >> %s\nexec %s "$@"\n' % (calls, REAL))
        arm = M.sign(self.payload, self.key, CR)
        with env(QARGI_MARSHAL_KEYGEN=spy):
            for bad in BAD_NS:
                with self.assertRaises(M.SignError, msg=repr(bad)):
                    M.sign(self.payload, self.key, bad)
                ok, why = M.verify(self.payload, arm, self.crsigners, 'alice@laptop', bad)
                self.assertFalse(ok, repr(bad))
                self.assertTrue(why, repr(bad))
                for f in (lambda: M.signer_re(bad), lambda: M.signers_list(self.crsigners, bad),
                          lambda: M.signers_add(self.crsigners, self.crline, bad), lambda: M.signers_remove(self.crsigners, 'alice@laptop', bad)):
                    with self.assertRaises(M.SignError, msg=repr(bad)):
                        f()
        self.assertFalse(os.path.exists(calls), 'the key tool was started for a malformed namespace')
        self.assertEqual(M.signers_list(self.crsigners, CR)[0][0], 'alice@laptop')

    def test_namespaces_with_segments(self):
        for good in (CR, 'a/b/c', 'a' * 64, 'a/' * 31 + 'bc', 'x.y-z/0', M.NS):
            self.assertTrue(M._ns_ok(good), good)
        ns = 'a/' * 31 + 'bc'
        self.assertEqual(len(ns), 64)
        self.assertFalse(M.verify(self.payload, M.sign(self.payload, self.key, ns), self.signers, 'alice@laptop')[0])
        f = os.path.join(self.tmp, 'seg.signers')
        M.signers_add(f, self.line.replace('"qargi-marshal"', '"%s"' % ns), ns)
        self.assertTrue(M.verify(self.payload, M.sign(self.payload, self.key, ns), f, 'alice@laptop', ns)[0])

    def test_signers_lines_are_per_namespace(self):
        mixed = os.path.join(self.tmp, 'mixed.signers')
        M.signers_add(mixed, self.line)
        M.signers_add(mixed, self.crline, CR)   # the same principal, another namespace: not a duplicate
        self.assertEqual([p for p, _, _ in M.signers_list(mixed)], ['alice@laptop'])
        self.assertEqual([p for p, _, _ in M.signers_list(mixed, CR)], ['alice@laptop'])
        with self.assertRaises(M.SignError):
            M.signers_add(mixed, self.crline, CR)
        with self.assertRaises(M.SignError):
            M.signers_add(self.crsigners, self.line, CR)     # a marshal line is not a check-record line
        with self.assertRaises(M.SignError):
            M.signers_add(self.signers, self.crline)         # and the reverse
        for bad in (self.crline.replace('check-record/1', 'check-record/1,qargi-marshal'), self.crline.replace('check-record/1', 'check-record/*'),
                    self.crline.replace('check-record/1', 'check-record/1x'), self.crline.replace('"check-record/1"', 'check-record/1'),
                    self.crline.replace('ssh-ed25519', 'ssh-rsa'), self.crline + '\n' + self.crline):
            with self.assertRaises(M.SignError, msg=repr(bad)):
                M.signers_add(os.path.join(self.tmp, 'new.signers'), bad, CR)
        self.assertTrue(M.signers_remove(mixed, 'alice@laptop', CR))
        with open(mixed) as f:
            self.assertEqual(f.read(), self.line + '\n')
        self.assertFalse(M.signers_remove(mixed, 'alice@laptop', CR))

    def test_lines_that_cannot_be_read_are_named(self):
        key = self.line.split()[-1]
        f = os.path.join(self.tmp, 'by-hand.signers')
        bad = ['bob namespaces="qargi-marshal" ssh-ed25519 %s\tnote' % key, ' bob namespaces="qargi-marshal" ssh-ed25519 %s' % key, 'bob ssh-ed25519 %s' % key,
               '* namespaces="qargi-marshal,check-record/1" ssh-ed25519 %s' % key, 'bob namespaces="qargi-marshal" ssh-ed25519 %s\x0b\u2028x' % key]
        with open(f, 'w', encoding='utf-8') as h:
            h.write('\n'.join([self.line, '', '  # note', self.crline] + bad) + '\n')
        got = M.signers_unread(f)
        self.assertEqual([n for n, _ in got], [5, 6, 7, 8, 9])
        self.assertEqual(got[4][1], 'bob namespaces="qargi-marshal" ssh-ed25519 %s??x' % key)
        self.assertEqual(M.signers_unread(self.signers), [])
        self.assertEqual(M.signers_unread(os.path.join(self.tmp, 'absent')), [])

    def test_the_key_tool_gets_no_agent_and_no_caller_environment(self):
        log = os.path.join(self.tmp, 'env.log')
        spy = self.fake('env > %s\nexec %s "$@"\n' % (log, REAL))
        rec = self.record(2048)
        with env(QARGI_MARSHAL_KEYGEN=spy, SSH_AUTH_SOCK=os.path.join(self.tmp, 'agent.sock'), SSH_AGENT_PID='1'):
            arm = M.sign(rec, self.key, CR)
            with open(log) as f:
                names = sorted(ln.split('=', 1)[0] for ln in f.read().splitlines() if '=' in ln)
            self.assertTrue(M.verify(rec, arm, self.crsigners, 'alice@laptop', CR)[0])
        self.assertNotIn('SSH_AUTH_SOCK', names)
        self.assertNotIn('SSH_AGENT_PID', names)
        self.assertTrue(set(names) <= {'PATH', 'LANG', 'LC_ALL', 'PWD', 'SHLVL', '_', 'OLDPWD'}, names)  # what sh adds of its own


SKFORGE = os.path.join(HERE, 'conformance', 'check-record', 'skforge.py')
SK_TYPES = (('sk-ed25519', 'sk-ssh-ed25519@openssh.com'), ('sk-ecdsa', 'sk-ecdsa-sha2-nistp256@openssh.com'))
APP = 'ssh:test-only'


def slurp(path):
    with open(path, 'rb') as f:
        return f.read()


def forge_pub(kind):
    """The test-only sk public key of the conformance forger as a signers line takes it: TYPE-NAME BASE64."""
    return subprocess.run([sys.executable, '-I', SKFORGE, 'pub', kind, APP], capture_output=True, check=True, timeout=60).stdout.decode().strip()


def forge_sig(kind, ns, flags, payload):
    """The armored SSH signature of `payload` that a security key of that kind would make, with the flags it reports (not made by marshal_sign)."""
    return subprocess.run([sys.executable, '-I', SKFORGE, 'sign', kind, APP, ns, str(flags), '7'], input=payload, capture_output=True, check=True,
                          timeout=60).stdout.decode()


def sk_key_file(directory, name, kind, publine):
    """An OpenSSH private key file of the sk key PUBLINE (of SK_TYPES KIND), as ssh-keygen -t ed25519-sk writes one: the harness of the owner-signature
    tests makes it (tests/owner_sig_harness.py sk_stub); no device can use it."""
    os.makedirs(directory, exist_ok=True)
    return H.sk_stub(directory, name, {'type': dict(SK_TYPES)[kind], 'public': publine, 'application': APP})


def armored(raw):
    t = base64.b64encode(raw).decode()
    return BEGIN + '\n' + '\n'.join(t[i:i + 70] for i in range(0, len(t), 70)) + '\n' + END + '\n'


class SecurityKeys(Base):
    """The automated signer is a software ssh-ed25519 key and nothing else: a security-key (sk) line is no signers line, a signature that names an sk key or
    algorithm is never good (also when OpenSSH says it is and the signers file lists the key), a key file that is an sk key is never handed to the key tool,
    and the key tool is never trusted to have made an ed25519 key or signature. A touch cannot be given on every record: only the owner's keys are sk keys
    (lib/owner_sig.py), and those never reach this module. The sk keys here are the conformance suite's test-only ones (tests/conformance/check-record/skforge.py)."""

    def setUp(self):
        super().setUp()
        self.skpub = {kind: forge_pub(kind) for kind, _ in SK_TYPES}

    def trust_file(self, ns, *lines):
        p = os.path.join(self.tmp, 'sk-trust-%s' % ns.replace('/', '-'))
        with open(p, 'w') as f:
            f.write(''.join(l + '\n' for l in lines))
        return p

    def test_no_sk_line_is_a_signers_line(self):
        for ns in (M.NS, CR):
            for kind, name in SK_TYPES:
                path = os.path.join(self.tmp, 'trust-%s-%s' % (kind, ns.replace('/', '-')))
                M.signers_add(path, 'alice@laptop namespaces="%s" ssh-ed25519 %s' % (ns, self.line.split()[-1]), ns)
                before = slurp(path)
                for options in ('', ',verify-required', ',valid-before="20991231"', ',no-touch-required'):
                    line = 'bob@laptop namespaces="%s"%s %s' % (ns, options, self.skpub[kind])
                    with self.subTest(ns=ns, kind=kind, options=options), self.assertRaises(M.SignError):
                        M.signers_add(path, line, ns)
                self.assertEqual(slurp(path), before, 'a refused line leaves the file as it was')
            for other in ('ssh-rsa', 'ecdsa-sha2-nistp256', 'ssh-ed25519-cert-v01@openssh.com', 'sk-ssh-ed25519-cert-v01@openssh.com',
                          'webauthn-sk-ecdsa-sha2-nistp256@openssh.com', 'sk-unknown@openssh.com'):
                with self.subTest(ns=ns, other=other), self.assertRaises(M.SignError):
                    M.signers_add(os.path.join(self.tmp, 'other-trust'), 'bob@laptop namespaces="%s" %s AAAAAAAA' % (ns, other), ns)

    def test_a_hand_written_sk_line_is_not_listed_as_a_signer(self):
        for ns in (M.NS, CR):
            key = self.line.split()[-1]
            lines = ['alice@laptop namespaces="%s" ssh-ed25519 %s' % (ns, key)]
            lines += ['bob@laptop namespaces="%s" %s' % (ns, self.skpub[k]) for k, _ in SK_TYPES]
            path = self.trust_file(ns, *lines)
            self.assertEqual(M.signers_list(path, ns), [('alice@laptop', 'ssh-ed25519', key)])
            self.assertFalse(M.signers_remove(path, 'bob@laptop', ns), 'a line that is no signers line of ours is none to remove: it is kept as written')
            self.assertEqual(slurp(path).decode().splitlines(), lines)

    def test_a_signature_of_a_security_key_is_not_good_though_openssh_and_the_signers_file_agree(self):
        payload = b'{"record":"hostile"}'
        for ns in (M.NS, CR):
            for kind, name in SK_TYPES:
                for flags in (0x01, 0x05):
                    trust = self.trust_file(ns, 'bob@laptop namespaces="%s" %s' % (ns, self.skpub[kind]))
                    arm = forge_sig(kind, ns, flags, payload)
                    sig = os.path.join(self.tmp, 'forged.sig')
                    with open(sig, 'w') as f:
                        f.write(arm)
                    r = subprocess.run([REAL, '-Y', 'verify', '-n', ns, '-I', 'bob@laptop', '-f', trust, '-s', sig], input=payload, capture_output=True, timeout=60)
                    self.assertEqual(r.returncode, 0, ('the control: OpenSSH itself accepts the forged signature', ns, kind, flags, r.stderr))
                    ok, why = M.verify(payload, arm, trust, 'bob@laptop', ns)
                    self.assertFalse(ok, (ns, kind, flags))
                    self.assertIn('not an ssh-ed25519 one (%s)' % name, why, (ns, kind, flags))
                    self.assertIn('never a security key', why)

    def test_a_software_signature_still_verifies_beside_a_listed_sk_key(self):
        payload = b'{"record":"ok"}'
        key = self.line.split()[-1]
        trust = self.trust_file(M.NS, 'alice@laptop namespaces="qargi-marshal" ssh-ed25519 %s' % key,
                                'bob@laptop namespaces="qargi-marshal" %s' % self.skpub['sk-ed25519'])
        self.assertEqual(M.verify(payload, M.sign(payload, self.key), trust, 'alice@laptop'), (True, ''))
        self.assertFalse(M.verify(payload, forge_sig('sk-ed25519', M.NS, 1, payload), trust, 'bob@laptop')[0])
        self.assertFalse(M.verify(payload, forge_sig('sk-ed25519', M.NS, 1, payload), trust, 'alice@laptop')[0])

    def test_the_kind_of_a_signature(self):
        payload = b'x'
        real = M.sign(payload, self.key)
        self.assertEqual(M.signature_kind(real), ('ssh-ed25519', 'ssh-ed25519'))
        for kind, name in SK_TYPES:
            self.assertEqual(M.signature_kind(forge_sig(kind, M.NS, 5, payload)), (name, name))
        raw = base64.b64decode(''.join(real.strip().split('\n')[1:-1]))
        for name, bad in (('truncated', raw[:40]), ('empty', b''), ('wrong magic', b'SSHSIX' + raw[6:]), ('wrong version', raw[:6] + b'\0\0\0\2' + raw[10:]),
                          ('cut inside the signature', raw[:-8]), ('not base64', None)):
            arm = BEGIN + '\n!!!!\n' + END + '\n' if bad is None else armored(bad)
            with self.subTest(name):
                self.assertIsNone(M.signature_kind(arm))
                self.assertFalse(M.verify(payload, arm, self.signers, 'alice@laptop')[0])

    def test_the_type_of_a_private_key_file(self):
        with open(self.key, 'rb') as f:
            self.assertEqual(M.private_key_type(f.read()), 'ssh-ed25519')
        for kind, name in SK_TYPES:
            path = sk_key_file(os.path.join(self.tmp, 'sk'), kind, kind, self.skpub[kind])
            with open(path, 'rb') as f:
                text = f.read()
            self.assertEqual(M.private_key_type(text), name)
        lines = text.split(b'\n')                                                    # the sk stub of the last kind, changed
        for junk in (b'', b'junk', text.replace(b'OPENSSH', b'RSA'), b'\n'.join([lines[0], b'!!!!'] + lines[-2:]), b'\n'.join([lines[0], b'AAAA'] + lines[-2:]),
                     b'\n'.join(lines[:2] + lines[-2:]), b'\n'.join(lines[:-2]), text.replace(lines[1][:8], b'')):
            self.assertIsNone(M.private_key_type(junk), junk)

    def test_a_key_file_of_a_security_key_never_reaches_the_key_tool(self):
        marker = os.path.join(self.tmp, 'tool-ran')
        tool = self.fake('echo ran > %s\ncat >/dev/null\nexit 1\n' % marker)
        for kind, name in SK_TYPES:
            path = sk_key_file(os.path.join(self.tmp, 'sk'), kind, kind, self.skpub[kind])
            for ns in (M.NS, CR):
                with env(QARGI_MARSHAL_KEYGEN=tool), self.subTest(kind=kind, ns=ns):
                    with self.assertRaises(M.SignError) as c:
                        M.sign(b'payload', path, ns)
                    self.assertIn(name, str(c.exception))
                    self.assertIn('never does', str(c.exception))
        junk = os.path.join(self.tmp, 'junk-key')
        with open(junk, 'w') as f:
            f.write('not a key\n')
        os.chmod(junk, 0o600)
        with env(QARGI_MARSHAL_KEYGEN=tool), self.assertRaises(M.SignError) as c:
            M.sign(b'payload', junk)
        self.assertIn('not an OpenSSH private key', str(c.exception))
        self.assertFalse(os.path.exists(marker), 'the key tool was started for a key file that is no software ed25519 key')

    def test_a_key_tool_that_returns_a_security_key_signature_is_not_believed(self):
        payload = b'{"record":"x"}'
        for kind, name in SK_TYPES:
            forged = os.path.join(self.tmp, 'forged-%s' % kind)
            with open(forged, 'w') as f:
                f.write(forge_sig(kind, M.NS, 5, payload))
            tool = self.fake('cat >/dev/null\ncat %s\n' % forged)
            with env(QARGI_MARSHAL_KEYGEN=tool), self.subTest(kind), self.assertRaises(M.SignError) as c:
                M.sign(payload, self.key)
            self.assertIn('not ssh-ed25519', str(c.exception))

    def test_a_key_tool_that_makes_a_security_key_is_not_believed(self):
        for kind, name in SK_TYPES:
            tool = self.fake('for a; do f=$a; done\nprintf x > "$f"\necho "%s AAAAAAAA alice" > "$f.pub"\n' % name)
            key = os.path.join(self.tmp, 'made', kind, 'key')
            with env(QARGI_MARSHAL_KEYGEN=tool), self.subTest(kind), self.assertRaises(M.SignError) as c:
                M.keygen(key, 'alice@laptop')
            self.assertIn('no ed25519 public key', str(c.exception))
            self.assertFalse(os.path.exists(key) or os.path.exists(key + '.pub'), 'no key is placed')

    def test_the_command_line_refuses_them_too(self):
        def cli(*args, stdin=b''):
            r = subprocess.run([sys.executable, '-I', os.path.join(LIB, 'marshal_sign.py')] + list(args), input=stdin, capture_output=True, timeout=60,
                               env=dict(os.environ))
            return r.returncode, r.stdout, r.stderr.decode()
        payload = b'{"record":"hostile"}'
        for ns in (M.NS, CR):
            for kind, name in SK_TYPES:
                signers = os.path.join(self.tmp, 'cli-%s-%s' % (kind, ns.replace('/', '-')))
                rc, out, err = cli('signers', 'add', '--file', signers, '--line', 'bob@laptop namespaces="%s" %s' % (ns, self.skpub[kind]), '--ns', ns)
                self.assertEqual((rc, out), (2, b''), (ns, kind))
                self.assertFalse(os.path.exists(signers))
                trust = self.trust_file(ns, 'bob@laptop namespaces="%s" %s' % (ns, self.skpub[kind]))
                sig = os.path.join(self.tmp, 'cli.sig')
                with open(sig, 'w') as f:
                    f.write(forge_sig(kind, ns, 5, payload))
                rc, out, err = cli('verify', '--signers', trust, '--principal', 'bob@laptop', '--sig', sig, '--ns', ns, stdin=payload)
                self.assertEqual((rc, out), (1, b''), (ns, kind))
                self.assertIn(name, err)
                path = sk_key_file(os.path.join(self.tmp, 'sk'), 'cli-%s-%s' % (kind, ns.replace('/', '-')), kind, self.skpub[kind])
                rc, out, err = cli('sign', '--key', path, '--ns', ns, stdin=payload)
                self.assertEqual((rc, out), (2, b''), (ns, kind))
                self.assertIn(name, err)


class HighWater(unittest.TestCase):
    """The accepted high-water mark: {name: [rev, oid]}. Ancestry is the caller's git question, injected here."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='hwm.')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = os.path.join(self.tmp, 'features', '.accepted-proj.json')
        self.edges = {(OID1, OID2), (OID2, OID3), (OID1, OID3)}  # ancestor -> descendant

    def anc(self, a, b):
        return (a, b) in self.edges

    def check(self, rev, oid, name='feat'):
        return M.hw_check(M.hw_load(self.path), name, rev, oid, self.anc)

    def test_no_mark_trusts_what_it_first_sees(self):
        self.assertEqual(M.hw_load(self.path), {})
        self.assertEqual(self.check(7, OID3), (True, ''))

    def test_record_and_load(self):
        self.assertTrue(M.hw_record(self.path, 'feat', 2, OID2))
        self.assertEqual(M.hw_load(self.path), {'feat': [2, OID2]})
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        self.assertTrue(M.hw_record(self.path, 'other', 1, OID1))
        self.assertEqual(sorted(M.hw_load(self.path)), ['feat', 'other'])
        self.assertEqual(sorted(os.listdir(os.path.dirname(self.path))), ['.accepted-proj.json'])

    def test_fine_path(self):
        M.hw_record(self.path, 'feat', 2, OID2)
        self.assertEqual(self.check(2, OID2), (True, ''))   # the same record again
        self.assertEqual(self.check(3, OID3), (True, ''))   # a later rev on top of it
        self.assertEqual(self.check(5, OID3), (True, ''))   # skipped revs are fine: the lead was away

    def test_lower_rev_is_a_rollback(self):
        M.hw_record(self.path, 'feat', 4, OID3)
        ok, why = self.check(3, OID2)
        self.assertFalse(ok)
        self.assertIn('rollback detected', why)

    def test_same_rev_other_oid_is_a_rollback(self):
        M.hw_record(self.path, 'feat', 2, OID2)
        ok, why = self.check(2, OID3)
        self.assertFalse(ok)
        self.assertIn('rollback detected', why)

    def test_same_rev_other_oid_but_the_same_record_is_not_a_rollback(self):
        M.hw_record(self.path, 'feat', 2, OID2)
        marks = M.hw_load(self.path)
        self.assertEqual(M.hw_check(marks, 'feat', 2, OID3, self.anc, lambda a, b: (a, b) == (OID2, OID3)), (True, ''))
        ok, why = M.hw_check(marks, 'feat', 2, OID3, self.anc, lambda a, b: False)
        self.assertFalse(ok)
        self.assertIn('rollback detected', why)

        def boom(a, b):
            raise OSError('git is gone')
        self.assertFalse(M.hw_check(marks, 'feat', 2, OID3, self.anc, boom)[0])

    def test_identity_of_a_record_is_what_the_signature_covers(self):
        rec = {'rev': 3, 'feature': 'feat', 'goal': 'g'}
        self.assertEqual(M.record_ident(rec, OID1), M.record_ident(dict(reversed(list(rec.items()))), OID1))
        self.assertNotEqual(M.record_ident(rec, OID1), M.record_ident(rec, OID2))
        self.assertNotEqual(M.record_ident(rec, OID1), M.record_ident(dict(rec, goal='h'), OID1))
        self.assertEqual(M.record_ident(rec, None)[0], 3)
        for bad in ({'goal': 'g'}, {'rev': -1}, {'rev': True}, {'rev': 1, 'x': 0.5}, None):
            self.assertIsNone(M.record_ident(bad, None))

    def test_non_ancestor_is_a_rollback(self):
        M.hw_record(self.path, 'feat', 2, OID2)
        ok, why = M.hw_check(M.hw_load(self.path), 'feat', 3, OID3, lambda a, b: False)
        self.assertFalse(ok)
        self.assertIn('rollback detected', why)

    def test_ancestry_callback_that_fails_is_a_rollback(self):
        M.hw_record(self.path, 'feat', 2, OID2)

        def boom(a, b):
            raise OSError('git is gone')
        ok, why = M.hw_check(M.hw_load(self.path), 'feat', 3, OID3, boom)
        self.assertFalse(ok)
        self.assertIn('rollback detected', why)

    def test_other_features_are_independent(self):
        M.hw_record(self.path, 'feat', 9, OID3)
        self.assertEqual(self.check(1, OID1, 'other'), (True, ''))

    def test_record_never_moves_a_mark_back(self):
        M.hw_record(self.path, 'feat', 4, OID3)
        self.assertFalse(M.hw_record(self.path, 'feat', 3, OID2))
        self.assertFalse(M.hw_record(self.path, 'feat', 4, OID2))
        self.assertTrue(M.hw_record(self.path, 'feat', 4, OID3))
        self.assertEqual(M.hw_load(self.path), {'feat': [4, OID3]})

    def test_drop(self):
        M.hw_record(self.path, 'feat', 4, OID3)
        M.hw_record(self.path, 'other', 1, OID1)
        self.assertTrue(M.hw_drop(self.path, 'feat'))
        self.assertFalse(M.hw_drop(self.path, 'feat'))
        self.assertEqual(M.hw_load(self.path), {'other': [1, OID1]})

    def test_bad_arguments(self):
        for args in (('Feat', 1, OID1), ('feat', -1, OID1), ('feat', True, OID1), ('feat', 1, 'xyz'), ('', 1, OID1), ('feat', 1.5, OID1)):
            with self.assertRaises(ValueError, msg=repr(args)):
                M.hw_record(self.path, *args)
            with self.assertRaises(ValueError, msg=repr(args)):
                M.hw_check({}, args[0], args[1], args[2], self.anc)

    def test_a_damaged_file_is_an_error_not_an_empty_mark(self):
        os.makedirs(os.path.dirname(self.path))
        for junk in ('{', '[]', '{"feat": [1]}', '{"feat": [1, "zz"]}', '{"feat": [-1, "%s"]}' % OID1, '{"Bad Name": [1, "%s"]}' % OID1, '\x00'):
            with open(self.path, 'w') as f:
                f.write(junk)
            with self.assertRaises(M.SignError, msg=junk):
                M.hw_load(self.path)
            with self.assertRaises(M.SignError, msg=junk):
                M.hw_record(self.path, 'feat', 1, OID1)

    def test_a_symlinked_file_is_refused(self):
        M.hw_record(self.path, 'feat', 2, OID2)
        link = os.path.join(self.tmp, 'link.json')
        os.symlink(self.path, link)
        with self.assertRaises(M.SignError):
            M.hw_load(link)
        with self.assertRaises(M.SignError):
            M.hw_record(link, 'feat', 3, OID3)


class Writer(unittest.TestCase):
    """The writer of the signers file and the marks: a temporary file .qargi-*.tmp in the file's directory, and the owner, group, mode and
    access ACL of the file it replaces kept (release_layout.keep_metadata); one it cannot keep refuses the write before anything is replaced."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='wr.')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = os.path.join(self.tmp, 'features', '.accepted-proj.json')
        M.hw_record(self.path, 'feat', 1, OID1)
        self.d = os.path.dirname(self.path)

    def test_the_temporary_file_has_the_qargi_prefix_in_the_files_directory(self):
        made, real = [], tempfile.mkstemp

        def spy(*a, **k):
            made.append((k.get('prefix'), k.get('dir')))
            return real(*a, **k)
        with mock.patch('tempfile.mkstemp', side_effect=spy):
            M.hw_record(self.path, 'feat', 2, OID2)
        self.assertEqual(made, [('.qargi-', self.d)])
        self.assertEqual(M.hw_load(self.path), {'feat': [2, OID2]})

    def test_a_new_file_is_0600_and_a_rewrite_keeps_the_mode_of_the_one_it_replaces(self):
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        os.chmod(self.path, 0o640)
        M.hw_record(self.path, 'feat', 2, OID2)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o640)

    def test_a_rewrite_keeps_the_access_acl(self):
        if not shutil.which('setfacl') or subprocess.run(['setfacl', '-m', 'u:65534:rw,g::---,m::rw', self.path], capture_output=True).returncode:
            self.skipTest('setfacl is missing, or the file system has no ACLs')
        acl = os.getxattr(self.path, 'system.posix_acl_access')
        M.hw_record(self.path, 'feat', 2, OID2)
        self.assertEqual(os.getxattr(self.path, 'system.posix_acl_access'), acl)

    def test_metadata_it_cannot_keep_refuses_the_write_and_leaves_no_temporary_file(self):
        with mock.patch.object(release_layout, 'keep_metadata', side_effect=PermissionError(1, 'its owner cannot be kept')):
            with self.assertRaises(M.SignError) as cm:
                M.hw_record(self.path, 'feat', 2, OID2)
        self.assertIn('its owner cannot be kept', str(cm.exception))
        self.assertEqual(M.hw_load(self.path), {'feat': [1, OID1]})
        self.assertEqual(os.listdir(self.d), ['.accepted-proj.json'])


class Cli(unittest.TestCase):
    """python3 -I lib/marshal_sign.py ...: what the shell calls."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='signcli.')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.key = os.path.join(self.tmp, 'cred', 'k')
        self.signers = os.path.join(self.tmp, 'p.signers')

    def run_cli(self, *args, stdin=b''):
        r = subprocess.run([sys.executable, '-I', os.path.join(LIB, 'marshal_sign.py')] + list(args), input=stdin, capture_output=True, timeout=60,
                           env=dict(os.environ))
        return r.returncode, r.stdout, r.stderr.decode()

    def test_whole_flow(self):
        rc, out, err = self.run_cli('keygen', '--key', self.key, '--principal', 'alice@laptop')
        self.assertEqual((rc, err), (0, ''))
        line = out.decode().strip()
        self.assertRegex(line, r'^alice@laptop namespaces="qargi-marshal" ssh-ed25519 ')
        self.assertEqual(self.run_cli('signers', 'add', '--file', self.signers, '--line', line)[0], 0)
        rc, out, _ = self.run_cli('signers', 'list', '--file', self.signers)
        self.assertEqual((rc, out.decode().split()[0]), (0, 'alice@laptop'))
        rec = os.path.join(self.tmp, 'rec.json')
        with open(rec, 'w') as f:
            json.dump({'feature': 'feat', 'sig_v': 1, 'signer': 'alice@laptop'}, f)
        rc, payload, err = self.run_cli('payload', '--project', 'proj', '--feature', 'feat', '--kind', 'features', '--rev', '3', '--parent', OID1,
                                        '--lead', 'l-1', '--record', rec)
        self.assertEqual((rc, err), (0, ''))
        self.assertEqual(payload, M.signed_payload('proj', 'feat', 'features', 3, OID1, 'l-1', {'feature': 'feat', 'sig_v': 1, 'signer': 'alice@laptop'}))
        rc, arm, err = self.run_cli('sign', '--key', self.key, stdin=payload)
        self.assertEqual((rc, err), (0, ''))
        sig = os.path.join(self.tmp, 'sig')
        with open(sig, 'wb') as f:
            f.write(arm)
        rc, _, err = self.run_cli('verify', '--signers', self.signers, '--principal', 'alice@laptop', '--sig', sig, stdin=payload)
        self.assertEqual((rc, err), (0, ''))
        rc, _, err = self.run_cli('verify', '--signers', self.signers, '--principal', 'alice@laptop', '--sig', sig, stdin=payload + b' ')
        self.assertEqual(rc, 1)
        self.assertTrue(err.strip())
        self.assertEqual(self.run_cli('signers', 'remove', '--file', self.signers, '--principal', 'alice@laptop')[0], 0)
        self.assertEqual(self.run_cli('signers', 'list', '--file', self.signers)[1], b'')
        rc, _, err = self.run_cli('verify', '--signers', self.signers, '--principal', 'alice@laptop', '--sig', sig, stdin=payload)
        self.assertEqual(rc, 1)

    def test_check_record_namespace(self):
        rc, out, err = self.run_cli('keygen', '--key', self.key, '--principal', 'alice@laptop')
        self.assertEqual((rc, err), (0, ''))
        crline = out.decode().strip().replace('namespaces="qargi-marshal"', 'namespaces="check-record/1"')
        trust = os.path.join(self.tmp, 'allowed_signers')
        self.assertEqual(self.run_cli('signers', 'add', '--file', trust, '--line', crline, '--ns', CR)[:3:2], (0, ''))
        self.assertEqual(self.run_cli('signers', 'add', '--file', trust, '--line', crline)[0], 2)   # not a qargi-marshal line
        self.assertEqual(self.run_cli('signers', 'list', '--file', trust)[1], b'')
        rc, out, _ = self.run_cli('signers', 'list', '--file', trust, '--ns', CR)
        self.assertEqual((rc, out.decode().split()[0]), (0, 'alice@laptop'))
        rec = b'{"pad":"' + b'y' * (MIB - 10) + b'"}'
        self.assertEqual(len(rec), MIB)
        rc, arm, err = self.run_cli('sign', '--key', self.key, '--ns', CR, stdin=rec)
        self.assertEqual((rc, err), (0, ''))
        sig = os.path.join(self.tmp, 'sig')
        with open(sig, 'wb') as f:
            f.write(arm)
        self.assertEqual(M.verify(rec, arm, trust, 'alice@laptop', CR), (True, ''))   # the whole record was signed, not a cut of it
        self.assertEqual(self.run_cli('verify', '--signers', trust, '--principal', 'alice@laptop', '--sig', sig, '--ns', CR, stdin=rec)[:3:2], (0, ''))
        self.assertEqual(self.run_cli('verify', '--signers', trust, '--principal', 'alice@laptop', '--sig', sig, stdin=rec)[0], 1)
        self.assertEqual(self.run_cli('verify', '--signers', trust, '--principal', 'alice@laptop', '--sig', sig, '--ns', CR, stdin=rec + b' ')[0], 1)
        rc, out, err = self.run_cli('sign', '--key', self.key, '--ns', CR, stdin=rec + b' ')
        self.assertEqual((rc, out), (2, b''))
        self.assertIn('%d bytes' % MIB, err)
        rc, out, err = self.run_cli('sign', '--key', self.key, stdin=b'x' * 8193)
        self.assertEqual((rc, out), (2, b''))
        self.assertIn('8192 bytes', err)
        for bad in ('check-record//1', 'check-record/1,qargi-marshal', '/x', 'x/'):
            rc, out, err = self.run_cli('sign', '--key', self.key, '--ns', bad, stdin=b'payload')
            self.assertEqual((rc, out), (2, b''), bad)
            self.assertIn('not a namespace', err)
            self.assertEqual(self.run_cli('signers', 'list', '--file', trust, '--ns', bad)[0], 2, bad)
            self.assertEqual(self.run_cli('verify', '--signers', trust, '--principal', 'alice@laptop', '--sig', sig, '--ns', bad, stdin=rec)[0], 1, bad)
        self.assertEqual(self.run_cli('signers', 'remove', '--file', trust, '--principal', 'alice@laptop', '--ns', CR)[:3:2], (0, ''))
        self.assertEqual(self.run_cli('signers', 'list', '--file', trust, '--ns', CR)[1], b'')

    def test_a_wrong_call_is_status_2_with_a_message(self):
        for args in ((), ('nonsense',), ('sign',), ('sign', '--key', os.path.join(self.tmp, 'absent')), ('signers',), ('signers', 'add', '--file', self.signers),
                     ('signers', 'add', '--file', self.signers, '--line', 'junk'), ('keygen', '--key', self.key, '--principal', '-x'),
                     ('verify', '--signers', self.signers, '--principal', 'a@b', '--sig', os.path.join(self.tmp, 'absent'))):
            rc, out, err = self.run_cli(*args, stdin=b'payload')
            self.assertEqual(rc, 2, repr(args))
            self.assertEqual(out, b'', repr(args))
            self.assertTrue(err.strip(), repr(args))
            self.assertNotIn('Traceback', err, repr(args))

    def test_payload_refuses_a_float_record(self):
        rec = os.path.join(self.tmp, 'rec.json')
        with open(rec, 'w') as f:
            f.write('{"a": 1.5}')
        rc, out, err = self.run_cli('payload', '--project', 'p', '--feature', 'f', '--kind', 'done', '--rev', '1', '--record', rec)
        self.assertEqual((rc, out), (2, b''))
        self.assertIn('float', err)


if __name__ == '__main__':
    unittest.main()
