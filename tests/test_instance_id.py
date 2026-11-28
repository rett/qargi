#!/usr/bin/env python3
"""lib/instance_id.py: the opaque id of one qargi state directory on one machine. ensure makes the file and read never does; the modes; the file is
never overwritten (the link race leaves one id and no temporary); a symlink or a malformed file is refused; QARGI_INSTANCE replaces only the id and is
never written; read answers ok, none or moved (the bind of the machine fingerprint and the OS user), and the bind word machine or none; under
QARGI_DRY=1 ensure makes nothing. Offline, standard library only. No test-only environment variable: the tests replace FINGERPRINT_FILES and the uid
function in process.
Run: python3 tests/test_instance_id.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import contextlib, hashlib, json, os, re, stat, subprocess, sys, tempfile, shutil, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, '..', 'lib')
sys.path.insert(0, LIB)
import instance_id as I  # noqa: E402

SCRIPT = os.path.join(LIB, 'instance_id.py')
HEX32 = re.compile(r'^[0-9a-f]{32}$')
GOOD = {"instance": 1, "id": "0123456789abcdef0123456789abcdef", "made_at": "2026-11-28T00:00:00Z", "salt": "ab" * 32, "bind": "none"}


@contextlib.contextmanager
def env(**kv):
    old = {k: os.environ.get(k) for k in kv}
    for k, v in kv.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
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
        self.tmp = tempfile.mkdtemp(prefix='instance.')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.state = os.path.join(self.tmp, 'state')
        self.file = os.path.join(self.state, 'marshal', 'instance.json')
        self.mid = os.path.join(self.tmp, 'machine-id')
        self.set_machine('0123abcd' * 4)
        self.uid = 1000
        for name, new in (('FINGERPRINT_FILES', (self.mid,)), ('uid', lambda: self.uid)):
            old = getattr(I, name)
            setattr(I, name, new)
            self.addCleanup(setattr, I, name, old)
        os.makedirs(self.state)

    def set_machine(self, text):
        with open(self.mid, 'w') as f:
            f.write(text + '\n')

    def no_machine(self):
        I.FINGERPRINT_FILES = ()

    def raw(self):
        with open(self.file, 'rb') as f:
            return f.read()

    def slurp(self, p):
        with open(p) as f:
            return json.load(f)

    def good(self, **kw):
        return dict(GOOD, bind=I.bind_now(), **kw)

    def stored(self):
        with open(self.file) as f:
            return json.load(f)

    def put(self, rec, mode=0o600):
        os.makedirs(os.path.dirname(self.file), mode=0o700, exist_ok=True)
        with open(self.file, 'w') as f:
            f.write(rec if isinstance(rec, str) else json.dumps(rec))
        os.chmod(self.file, mode)

    def listing(self):
        d = os.path.dirname(self.file)
        return sorted(os.listdir(d)) if os.path.isdir(d) else None


class Make(Base):
    def test_ensure_makes_the_file_and_read_never_does(self):
        self.assertEqual(I.read(self.state), (None, 'none', None))
        self.assertFalse(os.path.exists(os.path.dirname(self.file)), 'read made the directory')
        i = I.ensure(self.state)
        self.assertRegex(i, HEX32)
        rec = self.stored()
        self.assertEqual(sorted(rec), ['bind', 'id', 'instance', 'made_at', 'salt'])
        self.assertEqual((rec['instance'], rec['id']), (1, i))
        self.assertRegex(rec['salt'], r'^[0-9a-f]{64}$')
        self.assertRegex(rec['bind'], r'^[0-9a-f]{16}$')
        self.assertRegex(rec['made_at'], r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
        self.assertEqual(I.read(self.state), (i, 'ok', 'machine'))
        before = os.stat(self.file).st_mtime_ns
        self.assertEqual(I.read(self.state), (i, 'ok', 'machine'))
        self.assertEqual(os.stat(self.file).st_mtime_ns, before)

    def test_two_states_have_two_ids_and_salts(self):
        other = os.path.join(self.tmp, 'other')
        a, b = I.ensure(self.state), I.ensure(other)
        self.assertNotEqual(a, b)
        with open(os.path.join(other, 'marshal', 'instance.json')) as f:
            self.assertNotEqual(json.load(f)['salt'], self.stored()['salt'])

    def test_modes_are_600_and_700_and_no_temporary_is_left(self):
        I.ensure(self.state)
        self.assertEqual(stat.S_IMODE(os.stat(self.file).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(self.file)).st_mode), 0o700)
        self.assertEqual(self.listing(), ['instance.json'])

    def test_the_mode_is_600_under_a_loose_umask(self):
        old = os.umask(0)
        try:
            I.ensure(self.state)
        finally:
            os.umask(old)
        self.assertEqual(stat.S_IMODE(os.stat(self.file).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(self.file)).st_mode), 0o700)

    def test_a_wider_existing_directory_is_refused_and_nothing_is_made(self):
        d = os.path.dirname(self.file)
        for mode in (0o755, 0o710, 0o707):
            os.makedirs(d, exist_ok=True)
            os.chmod(d, mode)
            with self.assertRaises(I.InstanceInvalid) as cm:
                I.ensure(self.state)
            self.assertIn('chmod 700', str(cm.exception))
            self.assertEqual(self.listing(), [], oct(mode))
        os.chmod(d, 0o700)
        I.ensure(self.state)

    def test_an_existing_file_is_never_overwritten(self):
        i = I.ensure(self.state)
        raw = self.raw()
        for _ in range(3):
            self.assertEqual(I.ensure(self.state), i)
        self.assertEqual(self.raw(), raw)
        self.put(self.good())
        self.assertEqual(I.ensure(self.state), GOOD['id'])
        self.assertEqual(self.stored(), self.good())

    def test_the_link_race_gives_one_id_and_leaves_no_temporary(self):
        """Another process links its file between the check and the link: the loser reads the winner's, and its temporary is removed."""
        real = os.link

        def racing(src, dst, *a, **kw):
            if dst == self.file:
                with open(self.file, 'w') as f:
                    json.dump(self.good(), f)
            return real(src, dst, *a, **kw)
        os.link = racing
        self.addCleanup(setattr, os, 'link', real)
        self.assertEqual(I.ensure(self.state), GOOD['id'])
        self.assertEqual(self.listing(), ['instance.json'])
        self.assertEqual(self.stored()['id'], GOOD['id'])

    def test_the_link_race_with_a_moved_winner_refuses(self):
        real = os.link

        def racing(src, dst, *a, **kw):
            if dst == self.file:
                with open(self.file, 'w') as f:
                    json.dump(dict(GOOD, bind='f' * 16), f)
            return real(src, dst, *a, **kw)
        os.link = racing
        self.addCleanup(setattr, os, 'link', real)
        with self.assertRaises(I.InstanceMoved):
            I.ensure(self.state)
        self.assertEqual(self.listing(), ['instance.json'])

    def test_many_processes_make_one_id(self):
        procs = [subprocess.Popen([sys.executable, '-I', SCRIPT, 'ensure', '--state', self.state], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                  env=dict(os.environ, QARGI_INSTANCE='')) for _ in range(12)]
        outs = [p.communicate() for p in procs]
        self.assertEqual([p.returncode for p in procs], [0] * 12, outs)
        ids = {o[0].strip() for o in outs}
        self.assertEqual(len(ids), 1, ids)
        self.assertEqual(ids, {self.stored()['id']})
        self.assertEqual(self.listing(), ['instance.json'])

    def test_a_symlink_is_refused(self):
        real = os.path.join(self.tmp, 'real.json')
        with open(real, 'w') as f:
            json.dump(GOOD, f)
        os.makedirs(os.path.dirname(self.file))
        os.symlink(real, self.file)
        for fn in (I.read, I.ensure):
            with self.assertRaises(I.InstanceInvalid):
                fn(self.state)
        self.assertTrue(os.path.islink(self.file))
        self.assertEqual(self.slurp(real), GOOD)

    def test_a_dangling_symlink_is_refused_and_not_followed(self):
        gone = os.path.join(self.tmp, 'gone.json')
        os.makedirs(os.path.dirname(self.file))
        os.symlink(gone, self.file)
        for fn in (I.read, I.ensure):
            with self.assertRaises(I.InstanceInvalid):
                fn(self.state)
        self.assertFalse(os.path.exists(gone))
        self.assertEqual(self.listing(), ['instance.json'])

    def test_a_special_file_is_refused(self):
        os.makedirs(os.path.dirname(self.file))
        os.mkdir(self.file)
        for fn in (I.read, I.ensure):
            with self.assertRaises(I.InstanceInvalid):
                fn(self.state)
        os.rmdir(self.file)
        os.mkfifo(self.file)
        for fn in (I.read, I.ensure):
            with self.assertRaises(I.InstanceInvalid):
                fn(self.state)


class Malformed(Base):
    BAD = {
        'empty': '', 'not json': 'id: 1', 'binary': '\xff\xfe', 'a list': '[]', 'a string': '"x"', 'null': 'null',
        'instance 2': dict(GOOD, instance=2), 'instance true': dict(GOOD, instance=True), 'instance a string': dict(GOOD, instance='1'),
        'instance 1.5': dict(GOOD, instance=1.5), 'no instance': {k: v for k, v in GOOD.items() if k != 'instance'},
        'no id': {k: v for k, v in GOOD.items() if k != 'id'}, 'id upper': dict(GOOD, id='0123456789ABCDEF0123456789ABCDEF'),
        'id short': dict(GOOD, id='0123456789abcdef'), 'id long': dict(GOOD, id='0' * 33), 'id a number': dict(GOOD, id=1), 'id with a newline': dict(GOOD, id='0' * 31 + '\n'),
        'no salt': {k: v for k, v in GOOD.items() if k != 'salt'}, 'salt short': dict(GOOD, salt='ab' * 16), 'salt upper': dict(GOOD, salt='AB' * 32),
        'no bind': {k: v for k, v in GOOD.items() if k != 'bind'}, 'bind long': dict(GOOD, bind='a' * 17), 'bind upper': dict(GOOD, bind='A' * 16),
        'bind None': dict(GOOD, bind='None'), 'bind null': dict(GOOD, bind=None), 'too large': json.dumps(dict(GOOD, pad='x' * 5000)),
    }

    def test_a_malformed_file_is_refused_by_read_and_ensure_and_never_repaired(self):
        for what, rec in self.BAD.items():
            if what == 'binary':
                os.makedirs(os.path.dirname(self.file), exist_ok=True)
                with open(self.file, 'wb') as f:
                    f.write(b'\xff\xfe\x00')
                raw = b'\xff\xfe\x00'
            else:
                self.put(rec)
                raw = self.raw()
            for fn in (I.read, I.ensure):
                with self.assertRaises(I.InstanceInvalid, msg=what) as cm:
                    fn(self.state)
                self.assertIn(self.file, str(cm.exception), what)
                self.assertIn('remove %s yourself' % self.file, str(cm.exception), what)
            self.assertEqual(self.raw(), raw, what)
            self.assertEqual(self.listing(), ['instance.json'], what)

    def test_a_malformed_file_is_refused_with_an_instance_set_and_under_a_dry_run(self):
        self.put('{')
        with env(QARGI_INSTANCE='mine'):
            for fn in (I.read, I.ensure):
                with self.assertRaises(I.InstanceInvalid):
                    fn(self.state)
        with env(QARGI_DRY='1'):
            for fn in (I.read, I.ensure):
                with self.assertRaises(I.InstanceInvalid):
                    fn(self.state)

    def test_extra_keys_are_allowed_and_kept(self):
        self.put(self.good(extra='x'))
        self.assertEqual(I.ensure(self.state), GOOD['id'])
        self.assertEqual(self.stored()['extra'], 'x')

    def test_a_removed_file_is_made_new(self):
        a = I.ensure(self.state)
        os.unlink(self.file)
        self.assertEqual(I.read(self.state).state, 'none')
        b = I.ensure(self.state)
        self.assertNotEqual(a, b)


class Variable(Base):
    def test_a_valid_value_replaces_only_the_id(self):
        for v in ('app-1', 'a', 'A.b_c@d:e+f-g', 'x' * 128, '0123456789abcdef0123456789abcdef'):
            with env(QARGI_INSTANCE=v):
                self.assertEqual(I.ensure(self.state), v)
                self.assertEqual(I.read(self.state), (v, 'ok', 'machine'))
        with env(QARGI_INSTANCE=None):
            self.assertEqual(I.read(self.state).id, self.stored()['id'])
        self.assertNotIn(v, self.raw().decode())

    def test_an_invalid_value_refuses_everything_and_makes_nothing(self):
        for v in ('a b', 'x' * 129, 'a/b', 'é', 'a\nb', 'a;b', ' ', '$(x)'):
            with env(QARGI_INSTANCE=v):
                for fn in (I.read, I.ensure):
                    with self.assertRaises(I.InstanceInvalid, msg=repr(v)) as cm:
                        fn(self.state)
                    self.assertIn('QARGI_INSTANCE', str(cm.exception))
                self.assertFalse(os.path.exists(self.file))
        with env(QARGI_INSTANCE='a b', QARGI_DRY='1'):
            with self.assertRaises(I.InstanceInvalid):
                I.ensure(self.state)

    def test_an_empty_value_is_unset(self):
        with env(QARGI_INSTANCE=''):
            self.assertEqual(I.read(self.state), (None, 'none', None))
            i = I.ensure(self.state)
        self.assertEqual(i, self.stored()['id'])

    def test_it_is_never_written(self):
        with env(QARGI_INSTANCE='app-1'):
            I.ensure(self.state)
            I.ensure(self.state)
        self.assertNotIn('app-1', self.raw().decode())
        self.assertRegex(self.stored()['id'], HEX32)
        self.assertEqual(self.listing(), ['instance.json'])

    def test_with_no_file_read_says_ok_with_the_value_and_no_salt(self):
        with env(QARGI_INSTANCE='app-1'):
            self.assertEqual(I.read(self.state), ('app-1', 'ok', None))
            self.assertIsNone(I.salt(self.state))
            self.assertIsNone(I.worktree_key(self.state, '/w'))
            self.assertFalse(os.path.exists(self.file))

    def test_ensure_still_makes_the_file_and_a_moved_file_is_refused(self):
        with env(QARGI_INSTANCE='app-1'):
            self.assertEqual(I.ensure(self.state), 'app-1')
            self.assertTrue(os.path.isfile(self.file))
            self.set_machine('another machine')
            self.assertEqual(I.read(self.state), (None, 'moved', 'machine'))
            with self.assertRaises(I.InstanceMoved):
                I.ensure(self.state)

    def test_the_principal_and_the_salt_come_from_the_file(self):
        fid = I.ensure(self.state)
        with env(QARGI_INSTANCE='a:b'):
            self.assertEqual(I.principal(self.state), 'qargi-' + fid[:16])
            self.assertEqual(I.salt(self.state), self.stored()['salt'])
        self.assertRegex(I.principal(self.state), r'^[A-Za-z0-9][A-Za-z0-9._+@-]{0,127}$')
        self.assertEqual(len(I.principal(self.state)), 22)


class Bind(Base):
    def test_read_answers_none_ok_and_moved(self):
        self.assertEqual(I.read(self.state), (None, 'none', None))
        i = I.ensure(self.state)
        self.assertEqual(I.read(self.state), (i, 'ok', 'machine'))
        self.set_machine('a different machine id')
        self.assertEqual(I.read(self.state), (None, 'moved', 'machine'))
        self.set_machine('0123abcd' * 4)
        self.assertEqual(I.read(self.state), (i, 'ok', 'machine'))
        self.uid = 1001
        self.assertEqual(I.read(self.state), (None, 'moved', 'machine'))
        self.uid = 1000
        self.assertEqual(I.read(self.state), (i, 'ok', 'machine'))

    def test_ensure_refuses_a_moved_file_and_leaves_it(self):
        I.ensure(self.state)
        raw = self.raw()
        self.set_machine('a different machine id')
        with self.assertRaises(I.InstanceMoved) as cm:
            I.ensure(self.state)
        self.assertIn('Remove %s yourself' % self.file, str(cm.exception))
        self.assertIn('qargi marshal takeover NAME --approved WORDS', str(cm.exception))
        self.assertEqual(self.raw(), raw)
        self.assertEqual(self.listing(), ['instance.json'])

    def test_the_bind_is_the_hash_of_the_fingerprint_and_the_uid(self):
        I.ensure(self.state)
        want = hashlib.sha256(b'qargi-instance-bind\0' + b'0123abcd' * 4 + b'\0' + b'1000').hexdigest()[:16]
        self.assertEqual(self.stored()['bind'], want)

    def test_the_first_readable_non_empty_file_is_the_fingerprint(self):
        empty, blank, gone = (os.path.join(self.tmp, n) for n in ('empty', 'blank', 'gone'))
        open(empty, 'w').close()
        with open(blank, 'w') as f:
            f.write(' \n')
        I.FINGERPRINT_FILES = (empty, blank, gone, self.mid, os.path.join(self.tmp, 'later'))
        with open(os.path.join(self.tmp, 'later'), 'w') as f:
            f.write('later\n')
        a = I.bind_now()
        I.FINGERPRINT_FILES = (self.mid,)
        self.assertEqual(I.bind_now(), a)
        self.assertNotEqual(a, 'none')
        I.FINGERPRINT_FILES = (empty, blank, gone)
        self.assertEqual(I.bind_now(), 'none')

    def test_the_two_fingerprint_files_of_the_default_are_the_machine_id_ones(self):
        import importlib
        fresh = importlib.reload(I)
        self.addCleanup(importlib.reload, I)
        self.assertEqual(tuple(fresh.FINGERPRINT_FILES), ('/etc/machine-id', '/var/lib/dbus/machine-id'))

    def test_with_no_fingerprint_file_the_bind_is_none_and_read_returns_the_word_none(self):
        self.no_machine()
        i = I.ensure(self.state)
        self.assertEqual(self.stored()['bind'], 'none')
        self.assertEqual(I.read(self.state), (i, 'ok', 'none'))
        self.assertEqual(I.read(self.state).bind, 'none')

    def test_the_bind_word_is_machine_with_a_fingerprint_and_none_with_no_file(self):
        self.assertIsNone(I.read(self.state).bind)
        I.ensure(self.state)
        self.assertEqual(I.read(self.state).bind, 'machine')

    def test_the_four_none_pairs(self):
        """The check compares the stored and the current value as strings: none = none passes, anything else but equal is a mismatch."""
        # stored none, current none: ok
        self.no_machine()
        i = I.ensure(self.state)
        self.assertEqual(I.read(self.state), (i, 'ok', 'none'))
        self.assertEqual(I.ensure(self.state), i)
        # stored none, current a machine: moved (a state made in a sandbox and read on a host)
        I.FINGERPRINT_FILES = (self.mid,)
        self.assertEqual(I.read(self.state), (None, 'moved', 'none'))
        with self.assertRaises(I.InstanceMoved):
            I.ensure(self.state)
        # stored a machine, current none: moved (a host's state read in a sandbox)
        os.unlink(self.file)
        j = I.ensure(self.state)
        self.assertEqual(I.read(self.state), (j, 'ok', 'machine'))
        self.no_machine()
        self.assertEqual(I.read(self.state), (None, 'moved', 'machine'))
        with self.assertRaises(I.InstanceMoved):
            I.ensure(self.state)
        # stored a machine, current another machine: moved (and the same machine again: ok)
        I.FINGERPRINT_FILES = (self.mid,)
        self.assertEqual(I.read(self.state), (j, 'ok', 'machine'))
        self.set_machine('another')
        self.assertEqual(I.read(self.state), (None, 'moved', 'machine'))

    def test_a_moved_file_has_no_salt_principal_or_work_tree_key(self):
        I.ensure(self.state)
        self.set_machine('another')
        self.assertEqual((I.salt(self.state), I.principal(self.state), I.worktree_key(self.state, '/w')), (None, None, None))

    def test_the_bind_edited_in_a_copied_file_reads_moved(self):
        I.ensure(self.state)
        rec = self.stored()
        rec['bind'] = '0' * 16
        self.put(rec)
        self.assertEqual(I.read(self.state), (None, 'moved', 'machine'))


class Dry(Base):
    def test_a_dry_run_makes_nothing_and_returns_what_read_returns(self):
        with env(QARGI_DRY='1'):
            self.assertIsNone(I.ensure(self.state))
            self.assertEqual(os.listdir(self.state), [])
            with env(QARGI_INSTANCE='app-1'):
                self.assertEqual(I.ensure(self.state), 'app-1')
                self.assertEqual(os.listdir(self.state), [])
        i = I.ensure(self.state)
        with env(QARGI_DRY='1'):
            self.assertEqual(I.ensure(self.state), i)

    def test_a_dry_run_does_not_raise_for_a_moved_file(self):
        I.ensure(self.state)
        self.set_machine('another')
        with env(QARGI_DRY='1'):
            self.assertIsNone(I.ensure(self.state))

    def test_only_exactly_one_is_a_dry_run(self):
        for v in ('0', '', 'yes', 'true'):
            with env(QARGI_DRY=v):
                self.assertRegex(I.ensure(self.state), HEX32)
            shutil.rmtree(os.path.dirname(self.file))


class Derived(Base):
    def test_the_work_tree_key_is_salted(self):
        I.ensure(self.state)
        salt = self.stored()['salt']
        want = hashlib.sha256(salt.encode() + b'\0' + b'/work/app').hexdigest()[:16]
        self.assertEqual(I.worktree_key(self.state, '/work/app'), want)
        self.assertNotEqual(I.worktree_key(self.state, '/work/app'), hashlib.sha256(b'/work/app').hexdigest()[:16])
        other = os.path.join(self.tmp, 'other')
        I.ensure(other)
        self.assertNotEqual(I.worktree_key(other, '/work/app'), want)
        self.assertEqual(I.worktree_key(self.state, '/work/app'), want)

    def test_nothing_without_a_file(self):
        self.assertEqual((I.salt(self.state), I.principal(self.state), I.worktree_key(self.state, '/w')), (None, None, None))


class Command(Base):
    def run_cli(self, *args, **e):
        return subprocess.run([sys.executable, '-I', SCRIPT] + list(args), capture_output=True, text=True, env=dict(os.environ, **e))

    def test_read_and_ensure_run_under_python_dash_i(self):
        r = self.run_cli('read', '--state', self.state)
        self.assertEqual((r.returncode, r.stdout), (0, ' none \n'), r.stderr)
        e = self.run_cli('ensure', '--state', self.state)
        self.assertEqual(e.returncode, 0, e.stderr)
        i = e.stdout.strip()
        self.assertRegex(i, HEX32)
        r = self.run_cli('read', '--state', self.state)
        self.assertEqual(r.stdout.split()[:2], [i, 'ok'])

    def test_a_refusal_is_a_line_and_exit_1(self):
        self.put('{')
        r = self.run_cli('ensure', '--state', self.state)
        self.assertEqual(r.returncode, 1)
        self.assertTrue(r.stderr.startswith('qargi: '), r.stderr)
        self.assertEqual(self.run_cli('nope').returncode, 2)

    def test_the_module_imports_only_the_standard_library(self):
        code = ("import sys; sys.path.insert(0, %r); before = set(sys.modules); import instance_id; "
                "print(sorted(m for m in set(sys.modules) - before if not m.startswith('_') and '.' not in m and "
                "getattr(sys.modules[m], '__file__', None) and 'site-packages' in sys.modules[m].__file__))") % LIB
        r = subprocess.run([sys.executable, '-I', '-c', code], capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, '[]'), r.stderr)


if __name__ == '__main__':
    unittest.main()
