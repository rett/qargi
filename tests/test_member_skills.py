#!/usr/bin/env python3
"""Managed member snapshots through public offline prepare/run/verify paths."""
import hermetic  # noqa: F401
import json
import fcntl
import hashlib
import os
from pathlib import Path
import re
import shutil
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import prepared_request_cases
from dummy_signin import signin
from member_skills_fixture import DeliveryFixture, MIXED_OFF, MIXED_PACKS, MIXED_WANT, mixed_project

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'lib'))
import attempts as A
import member_skills as MS
import packs_check as C
import provider as P
import local_run as R
from attempt_fixture import attempt

TOKEN = '.qargi-generation'     # the file prepare leaves in a run's TMP (attempts.TMP_TOKEN)

# Front matter outside the plain subset member_skills reads whole, in which a full YAML reader finds the name fixture: the seven forms of the
# second review first (an escaped key, a complex key, a merge key, an alias value, an escape in a double-quoted value, a tag or an anchor on the
# key, an escaped line fold), then forms the reader once took apart itself.
NOT_PLAIN = {
    'an escaped key': '---\n"n\\x61me": fixture\n---\n',
    'a key with a unicode escape': '---\n"n\\u0061me": fixture\n---\n',
    'a complex key': '---\n? name\n: fixture\n---\n',
    'a merge key': '---\n<<: {name: fixture}\n---\n',
    'an alias value': '---\nmetadata:\n  x: &a fixture\nname: *a\n---\n',
    'an escape in a double-quoted value': '---\nname: "fixtur\\x65"\n---\n',
    'a tag on the key': '---\n!!str name: fixture\n---\n',
    'an anchor on the key': '---\n&k name: fixture\n---\n',
    'an escaped line fold in a double-quoted value': '---\nname: "fix\\\n  ture"\n---\n',
    'an indented mapping': '---\n  description: x\n  name: fixture\n---\n',
    'a flow mapping': '---\n{"name": "fixture", "description": "x"}\n---\n',
    'a tagged value with a comment': '---\nname: !!str fixture # the pack\n---\n',
    'a folded value': '---\nname: >-\n  fixture\n---\n',
    'a next line (U+0085) before the name': '---\ndescription: A helper.\x85name: fixture\n---\n',
    'a line separator (U+2028) before the name': '---\ndescription: A helper.\u2028name: fixture\n---\n',
    'a paragraph separator (U+2029) before the name': '---\ndescription: A helper.\u2029name: fixture\n---\n',
}


class SnapshotPaths(unittest.TestCase):
    def test_depth_boundary_counts_the_pack_prefix_once(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pack = root / 'fixture'
            relative = '/'.join(['d'] * 14 + ['support.txt'])
            support = pack / relative
            support.parent.mkdir(parents=True)
            support.write_bytes(b'bounded support\n')

            files, _ = MS.collect(str(pack), prefix='fixture/')
            frozen, _ = MS.collect(str(root))
            self.assertEqual(files[relative][0], b'bounded support\n')
            self.assertEqual(frozen['fixture/' + relative][0], files[relative][0])
            with self.assertRaisesRegex(MS.Invalid, 'unsafe path:'):
                MS.collect(str(pack), prefix='fixture/extra/')

    def test_byte_boundary_counts_the_pack_prefix_once(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pack = root / 'fixture'
            relative = '/'.join(['a' * 200, 'b' * 200, 'c' * 102])
            support = pack / relative
            support.parent.mkdir(parents=True)
            support.write_bytes(b'bounded support\n')

            self.assertEqual(len(('fixture/' + relative).encode()), 512)
            files, _ = MS.collect(str(pack), prefix='fixture/')
            frozen, _ = MS.collect(str(root))
            self.assertEqual(files[relative][0], b'bounded support\n')
            self.assertEqual(frozen['fixture/' + relative][0], files[relative][0])
            with self.assertRaisesRegex(MS.Invalid, 'unsafe path:'):
                MS.collect(str(pack), prefix='fixturex/')


class DeliveryOwnership(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.f = DeliveryFixture(self.tmp.name)

    def test_checked_root_swap_preserves_foreign_tree(self):
        self.f.existing()
        original = MS.ownership
        def swapped(store, dest):
            result = original(store, dest)
            self.f.swap_root()
            return result
        with mock.patch.object(MS, 'ownership', side_effect=swapped):
            with self.assertRaisesRegex(MS.Invalid, 'replaced'):
                MS.clear(self.f.store, 'home/.fake/skills')
        self.assertEqual((self.f.delivery / 'sentinel').read_text(), 'foreign')
        self.assertTrue(self.f.record.exists())

    def test_member_removed_delivery_can_retire_record(self):
        self.f.existing()
        shutil.rmtree(self.f.delivery)
        MS.ownership(self.f.store, 'home/.fake/skills')
        self.assertTrue(self.f.record.exists())
        MS.clear(self.f.store, 'home/.fake/skills')
        self.assertFalse(self.f.record.exists())

    def test_root_swap_after_open_is_validated_after_staging(self):
        self.f.existing()
        move = MS.move_new
        def swap(source, name, target, new):
            self.f.swap_root()
            move(source, name, target, new)
        with mock.patch.object(MS, 'move_new', side_effect=swap):
            with self.assertRaisesRegex(MS.Invalid, 'staged delivery identity mismatch'):
                MS.clear(self.f.store, 'home/.fake/skills')
        self.assertEqual((self.f.private / 'skills.stage/sentinel').read_text(), 'foreign')
        self.assertEqual((self.f.parent / 'owned-moved/original').read_text(), 'owned')
        self.assertTrue(self.f.record.exists())

    def test_parent_swap_after_check_never_deletes_replacement(self):
        self.f.existing()
        move = MS.move_new
        def swap(source, name, target, new):
            self.f.swap_parent()
            move(source, name, target, new)
        with mock.patch.object(MS, 'move_new', side_effect=swap):
            with self.assertRaisesRegex(MS.Invalid, 'parent replaced'):
                MS.clear(self.f.store, 'home/.fake/skills')
        self.assertEqual((self.f.delivery / 'sentinel').read_text(), 'foreign')
        self.assertTrue(self.f.record.exists())

    def test_staged_replacement_is_preserved_before_deletion(self):
        self.f.existing()
        remove = MS.remove_staged
        def swap(private, expected):
            stage = self.f.private / 'skills.stage'
            stage.rename(self.f.private / 'original-stage')
            stage.mkdir(mode=0o700)
            (stage / 'sentinel').write_text('foreign')
            remove(private, expected)
        with mock.patch.object(MS, 'remove_staged', side_effect=swap):
            with self.assertRaisesRegex(MS.Invalid, 'staged delivery identity mismatch'):
                MS.clear(self.f.store, 'home/.fake/skills')
        self.assertEqual((self.f.private / 'skills.stage/sentinel').read_text(), 'foreign')
        self.assertTrue(self.f.record.exists())

    def test_cleanup_crash_windows_and_read_only_inspection(self):
        for point in ('intent', 'rename', 'delete', 'retirement'):
            with self.subTest(point=point):
                self.f.existing()
                if point == 'intent':
                    original = A.atomic
                    def crash(fd, name, data):
                        original(fd, name, data)
                        if name == MS.DELIVERY_RECORD:
                            raise SystemExit('crash after intent')
                    patch = mock.patch.object(A, 'atomic', side_effect=crash)
                elif point == 'rename':
                    original = MS.move_new
                    def crash(*args):
                        original(*args)
                        raise SystemExit('crash after rename')
                    patch = mock.patch.object(MS, 'move_new', side_effect=crash)
                elif point == 'delete':
                    original = MS.remove_staged
                    def crash(*args):
                        original(*args)
                        raise SystemExit('crash after deletion')
                    patch = mock.patch.object(MS, 'remove_staged', side_effect=crash)
                else:
                    original = os.unlink
                    def crash(name, *args, **kwargs):
                        original(name, *args, **kwargs)
                        if name == MS.DELIVERY_RECORD:
                            raise SystemExit('crash after retirement')
                    patch = mock.patch.object(os, 'unlink', side_effect=crash)
                with patch, self.assertRaises(SystemExit):
                    MS.clear(self.f.store, 'home/.fake/skills')
                before = self.f.record.read_bytes() if self.f.record.exists() else None
                MS.ownership(self.f.store, 'home/.fake/skills')
                self.assertEqual(before, self.f.record.read_bytes() if self.f.record.exists() else None)
                MS.clear(self.f.store, 'home/.fake/skills')
                self.assertFalse(self.f.record.exists())
                self.assertFalse(self.f.delivery.exists())

    def test_surviving_and_unknown_group_refuse_cleanup(self):
        self.f.existing()
        child = subprocess.Popen([sys.executable, '-c', 'import select; select.select([], [], [], 20)'], start_new_session=True)
        try:
            self.f.dispatch['member'] = dict(pid=child.pid)
            with self.assertRaisesRegex(MS.Invalid, 'member process group is present'):
                MS.clear(self.f.store, 'home/.fake/skills')
            with mock.patch.object(A, 'group_alive', side_effect=A.Refuse('unknown')):
                with self.assertRaisesRegex(MS.Invalid, 'cleanup group membership unknown'):
                    MS.clear(self.f.store, 'home/.fake/skills')
            self.assertTrue((self.f.delivery / 'original').exists())
            self.assertTrue(self.f.record.exists())
        finally:
            child.terminate()
            child.wait(timeout=10)
        MS.clear(self.f.store, 'home/.fake/skills')
        self.assertFalse(self.f.record.exists())

    def test_unrecorded_spawn_and_absent_native_attempt_cannot_recover(self):
        self.f.existing()
        with self.assertRaisesRegex(MS.Invalid, 'cleanup membership unknown'):
            MS.clear(self.f.store, 'home/.fake/skills', dict(spawned=True, recorded=False))
        self.f.dispatch = None
        with self.assertRaisesRegex(MS.Invalid, 'requires native attempt begin'):
            MS.clear(self.f.store, 'home/.fake/skills')
        self.assertTrue((self.f.delivery / 'original').exists())


class MemberSkills(unittest.TestCase):
    setUp = prepared_request_cases.PreparedRequests.setUp
    pin = prepared_request_cases.PreparedRequests.pin
    pin_python = prepared_request_cases.PreparedRequests.pin_python
    git = prepared_request_cases.PreparedRequests.git
    save_answers = prepared_request_cases.PreparedRequests.save_answers
    install = prepared_request_cases.PreparedRequests.install
    cmd = prepared_request_cases.PreparedRequests.cmd
    prepare = prepared_request_cases.PreparedRequests.prepare

    def configure(self, runtime='cmdone', on=True):
        self.answers['models']['provider']['local'] = runtime
        self.answers['packs'] = {'member_skills': on}
        self.answers['roles'] = {r: {'base': 'main', 'push': {'mode': 'none'}, 'effort': 'high'} for r in ('build', 'review', 'write')}
        self.answers['repo']['url'] = 'https://git.test/demo.git'
        self.answers['budget_cents'] = 100
        self.save_answers()
        for name, doc in self.definitions.items():
            doc['capabilities']['skills'] = dict(value='yes' if name == 'cmdone' else 'partial', source='fixture')
            doc['dispatch']['home'] = {'env': 'FAKE_HOME', 'dir': '.fake', 'skills_dir': 'skills', 'link': []}
            self.install(name, doc)
            exe = doc['dispatch']['argv'][0]
            (self.bin / exe).write_text('#!/usr/bin/env python3\nimport json,os,time,shutil\nfrom pathlib import Path\n'
                'home=Path(os.environ["FAKE_HOME"]); run=Path.cwd().parent\n'
                'files={str(p.relative_to(home/"skills")):p.read_text() for p in (home/"skills").rglob("*") if p.is_file()}\n'
                '(run/"out/report.md").write_text("DONE\\n")\nprint(json.dumps(files,sort_keys=True))\n'
                'if (run/"hold").exists():\n'
                ' (run/"ready").touch(); deadline=time.monotonic()+15\n'
                ' while not (run/"release").exists() and time.monotonic()<deadline: time.sleep(.02)\n'
                'if (run/"replace").exists():\n'
                ' (home/"skills").rename(home/"owned-moved"); (home/"skills").mkdir(); (home/"skills/keep").write_text("foreign")\n'
                'if (run/"delete").exists(): shutil.rmtree(home/"skills")\n')
            (self.bin / exe).chmod(0o755)

    def pack(self, name, scopes=('project',), role=None, compatible=None):
        p = self.conf / 'packs/skills' / name
        p.mkdir(parents=True)
        (p / 'SKILL.md').write_text(f'---\nname: {name}\ndescription: Offline fixture guidance\n---\nRead the supporting reference.\n')
        (p / 'reference.txt').write_text('bounded support\n')
        (p / '.pack.json').write_text(json.dumps({'compatible_providers': compatible or ['any']}))
        self.seal(p)
        links_path = self.conf / 'packs/links.json'
        links = json.loads(links_path.read_text()) if links_path.exists() else {'links': []}
        for scope in scopes:
            links['links'].append(dict(pack='skill:' + name, scope=scope, project='demo', role=role))
        links_path.write_text(json.dumps(links))
        return p

    def seal(self, p):
        rec = json.loads((p / '.pack.json').read_text())
        rec['sha256'] = C.content_hash(str(p))
        (p / '.pack.json').write_text(json.dumps(rec))

    def ref(self):
        return self.store.show()['prepared'].get('skills')

    def transcript(self):
        return json.loads((self.run / 'out/transcript').read_text())

    def test_default_old_shape_and_enabled_empty_two_command_runtimes(self):
        self.prepare('--role', 'review')
        self.assertIsNone(self.ref())
        self.cmd('local', 'run', self.run)
        self.configure()
        self.assertIn('re-prepare', self.cmd('local', 'run', self.run, '--dry-run', code=2))
        self.configure(on=False)
        self.prepare('--role', 'review')
        self.answers['packs']['member_skills'] = True
        self.save_answers()
        self.assertIn('opt-in changed', self.cmd('local', 'run', self.run, '--dry-run', code=2))
        for runtime in ('cmdone', 'cmdtwo'):
            self.configure(runtime)
            self.prepare('--role', 'review')
            self.assertIsNotNone(self.ref())
            self.cmd('local', 'run', self.run)
            self.assertEqual(self.transcript(), {})
            self.assertFalse((self.run / 'home/.fake/skills').exists())

    def test_verification_loss_after_freeze_requires_reprepare(self):
        self.configure()
        self.pack('fixture')
        self.prepare_task()
        self.assertIsNotNone(self.ref())
        verified = P.verification('cmdone')
        P.record_verification('cmdone', {k: v for k, v in verified.items() if k != 'skills'})
        self.assertFalse(MS.delivered('demo', 'cmdone'))
        self.assertIn('verification changed', self.cmd('local', 'run', self.run, code=2))
        notice = 'none (cmdone: skills claim unverified)'
        self.assertIn(notice, self.effective('--runtime', 'cmdone')[2])
        assignments, separator, notes = self.prepare_task().partition('\n\n')
        self.assertTrue(separator)
        self.assertNotIn('MEMBER_SKILLS=', assignments)
        self.assertIn('MEMBER_SKILLS=' + notice, notes.splitlines())
        self.assertIsNone(self.ref())
        self.assertEqual(self.skills_lines(), [])
        self.assertIn('MEMBER_SKILLS=' + notice, self.cmd('local', 'run', self.run, '--dry-run'))
        self.assertIn('MEMBER_SKILLS=' + notice, self.cmd('local', 'run', self.run))
        self.assertEqual(self.transcript(), {})
        self.assertEqual(self.dispatch_record()['member_skills'], notice)
        self.assertNotIn('skills', self.dispatch_record())
        P.record_verification('cmdone', verified)
        self.assertIn('verification changed', self.cmd('local', 'run', self.run, '--again', code=2))

    def test_four_scopes_roles_classes_lead_exclusion_and_support(self):
        self.configure()
        self.pack('broad-user', ('user',))
        self.pack('broad-project')
        self.pack('builder', ('user-role', 'project-role'), 'build')
        self.pack('reviewer', ('project-role',), 'review')
        self.pack('management', ('project-role',), 'lead')
        for role, expected in [('build', {'broad-user', 'broad-project', 'builder'}),
                               ('review', {'broad-user', 'broad-project', 'reviewer'})]:
            self.prepare('--role', role)
            self.cmd('local', 'run', self.run)
            files = self.transcript()
            self.assertEqual({p.split('/')[0] for p in files}, expected)
            self.assertTrue(all(not p.endswith('.pack.json') for p in files))
            self.assertTrue(all(name + '/reference.txt' in files for name in expected))

    def test_public_gate_token_boolean_and_disable_bad_content(self):
        self.configure(on=False)
        p = self.pack('fixture')
        out = self.cmd('packs', 'member-skills', 'demo', '--enable')
        token = out.split('plan token: ')[1].split()[0]
        self.assertIn('fixture', out)
        (p / 'reference.txt').write_text('changed\n')
        self.assertIn('drift', self.cmd('packs', 'member-skills', 'demo', '--enable', '--plan', token, '--approved', 'fixture', code=2))
        self.seal(p)
        self.assertIn('plan changed', self.cmd('packs', 'member-skills', 'demo', '--enable', '--plan', token, '--approved', 'fixture', code=1))
        out = self.cmd('packs', 'member-skills', 'demo', '--enable')
        token = out.split('plan token: ')[1].split()[0]
        self.cmd('packs', 'member-skills', 'demo', '--enable', '--plan', token, '--approved', 'fixture')
        self.assertTrue(MS.enabled('demo'))
        shutil.rmtree(p)
        self.answers = json.loads((self.conf / 'projects/demo.json').read_text())
        self.answers['models']['provider']['local'] = 'missing'
        self.save_answers()
        out = self.cmd('packs', 'member-skills', 'demo', '--disable')
        token = out.split('plan token: ')[1].split()[0]
        self.cmd('packs', 'member-skills', 'demo', '--disable', '--plan', token, '--approved', 'fixture')
        self.assertFalse(MS.enabled('demo'))
        self.cmd('packs', 'member-skills', 'demo', '--enable', '--disable', code=2)

    def test_dry_run_no_writes_mirrors_cannot_select_and_retry_same_snapshot(self):
        self.configure()
        self.pack('fixture')
        self.prepare('--role', 'review')
        (self.run / 'skills.json').write_text('{"forged":true}')
        (self.run / 'request.json').write_text('{}')
        def snapshot():
            return {str(p): (p.stat().st_mtime_ns, p.read_bytes()) for root in (self.run, self.state, self.conf)
                    for p in root.rglob('*') if p.is_file()}
        before = snapshot()
        out = self.cmd('local', 'run', self.run, '--dry-run')
        self.assertIn('MEMBER_SKILLS=fixture:', out)
        self.assertEqual(before, snapshot())
        self.cmd('local', 'run', self.run)
        original = self.transcript()
        self.cmd('local', 'run', self.run, '--again')
        self.assertEqual(original, self.transcript())

    def test_compatibility_exclusions_and_names_have_no_lead_metadata(self):
        self.configure()
        self.pack('qargi-lead-instructions')
        self.pack('other-client', compatible=['cmdtwo'])
        self.pack('off')
        self.answers['roles']['review']['packs_off'] = ['skill:off']
        self.save_answers()
        self.prepare('--role', 'review')
        self.cmd('local', 'run', self.run)
        self.assertEqual({p.split('/')[0] for p in self.transcript()}, {'qargi-lead-instructions'})

    def effective(self, *args, code=0):
        """qargi skill effective demo review ARGS: (names, skipped names, standard error)."""
        p = subprocess.run([str(ROOT / 'bin/qargi'), 'skill', 'effective', 'demo', 'review', *args], env=self.env, cwd=self.repo,
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        lines = p.stdout.splitlines()
        return ({l for l in lines if l and not l.startswith('skipped ')},
                {l.split()[2].rstrip(':') for l in lines if l.startswith('skipped skill ')}, p.stderr)

    def test_mixed_project_selects_by_the_runs_runtime_in_both_directions(self):
        # A security property: a selection made by the project's own runtime would hand a run on the other runtime the instructions written
        # for the own one, and withhold its own.
        for own, extra in (('claude-code', 'cmdone'), ('cmdone', 'claude-code')):
            with self.subTest(own=own, extra=extra):
                mixed_project(self, own, extra)
                facts, files, _ = MS.selection('demo', 'review', 'cmdone')
                self.assertEqual(facts['runtime'], 'cmdone')
                self.assertEqual({p['name'] for p in facts['packs'] if p['included']}, MIXED_WANT['cmdone'])
                self.assertEqual({p['name'] for p in facts['skipped']}, {'for-session'})
                self.assertTrue(all('not compatible with cmdone ' in p['reason'] for p in facts['skipped']), facts['skipped'])
                self.assertEqual({p.split('/')[0] for p in files}, MIXED_WANT['cmdone'])
                self.assertNotIn(MIXED_OFF, {p['name'] for p in facts['packs']})
                self.assertEqual(facts['exclusions'], ['skill:' + MIXED_OFF])
                for runtime in ('cmdone', 'claude-code'):
                    names, skipped, err = self.effective('--runtime', runtime)
                    self.assertEqual(names, MIXED_WANT[runtime])
                    self.assertEqual(skipped, set(MIXED_PACKS) - MIXED_WANT[runtime] - {MIXED_OFF})
                    self.assertIn('selection for runtime %s (%s runtime of demo)' % (runtime, 'the own' if runtime == own else 'an extra'), err)
                # without --runtime the answer is the own runtime's, and it says a run on the extra one selects by that one
                names, _, err = self.effective()
                self.assertEqual(names, MIXED_WANT[own])
                self.assertIn('a run on an extra runtime (%s) selects by that runtime' % extra, err)
                self.assertIn('--runtime NAME', err)
                if own == 'cmdone':
                    self.prepare('--role', 'review')
                    self.cmd('local', 'run', self.run)
                    self.assertEqual({p.split('/')[0] for p in self.transcript()}, MIXED_WANT['cmdone'])
                    self.assertIn('member skills: delivered to its runs', self.effective('--runtime', 'cmdone')[2])
                else:
                    # today a run on an extra runtime is given none (freeze); its selection is still by its own runtime
                    self.assertIn('member skills: none delivered on an extra runtime', self.effective('--runtime', 'cmdone')[2])

    def test_effective_runtime_refusals(self):
        mixed_project(self, 'cmdone', 'claude-code')
        self.assertIn('unknown provider', self.effective('--runtime', 'nosuch', code=2)[2].lower().replace("'", ''))
        self.assertIn('--runtime', self.cmd('tool', 'effective', 'demo', 'review', '--runtime', 'cmdone', code=2))
        self.assertIn('--runtime', self.cmd('skill', 'list', '--runtime', 'cmdone', code=2))
        self.assertIn('runtime name', self.effective('--runtime', 'Bad_Name', code=2)[2])
        names, skipped, err = self.effective('--runtime', 'cmdtwo')
        self.assertEqual((names, skipped), ({'for-any'}, {'for-command', 'for-session', 'for-family'}))
        self.assertIn('not a runtime of demo', err)
        self.assertIn('member skills: none (no run)', err)
        self.configure('cmdone', on=False)
        self.assertIn('member skills: off for demo', self.effective('--runtime', 'cmdone')[2])
        with self.assertRaisesRegex(MS.Invalid, 'names no runtime'):
            MS.compatible(['cmdone'], 'demo', None)

    def test_incompatible_unapproved_bad_body_is_excluded_until_inclusion(self):
        self.configure()
        p = self.pack('other-client', compatible=['cmdtwo'])
        (p / 'SKILL.md').write_text('invalid body for an excluded runtime')
        rec = json.loads((p / '.pack.json').read_text())
        rec.pop('sha256')
        (p / '.pack.json').write_text(json.dumps(rec))
        self.prepare('--role', 'review')
        self.assertFalse((Path(self.store.path) / 'skills/other-client').exists())
        self.cmd('local', 'run', self.run, '--dry-run')
        rec['compatible_providers'] = ['cmdone']
        (p / '.pack.json').write_text(json.dumps(rec))
        self.assertIn('approval', self.cmd('local', 'run', self.run, '--dry-run', code=2))

    def test_enable_inventory_includes_dispatchable_undeclared_review_role(self):
        self.configure()
        self.pack('fixture')
        del self.answers['roles']['review']
        self.answers['roles']['unavailable'] = {}
        self.save_answers()
        plan = MS.gate('demo', True)
        self.assertIn('review', [x['role'] for x in plan['roles']])
        self.assertNotIn('lead', [x['role'] for x in plan['roles']])
        self.assertEqual(next(x for x in plan['config']['inventory'] if x['role'] == 'unavailable')['status'], 'unavailable')
        self.prepare('--role', 'review')
        self.assertEqual(self.store.show()['prepared']['request']['role'], 'review')
        self.cmd('local', 'run', self.run)
        self.assertIn('fixture/SKILL.md', self.transcript())

    def test_enable_inventory_recomputes_new_roles_and_reports_invalid_metadata(self):
        self.configure()
        before = MS.gate('demo', True)
        for name, metadata in [('extra', {'class': 'read-only'}), ('defaultclass', {}), ('invalidclass', {'class': 'invalid'})]:
            root = self.conf / 'roles' / name
            root.mkdir(parents=True)
            (root / 'ROLE.md').write_text('Offline fixture role.\n')
            (root / 'role.json').write_text(json.dumps(metadata))
        after = MS.gate('demo', True)
        self.assertNotEqual(before, after)
        rows = {x['role']: x for x in after['config']['inventory']}
        self.assertEqual(rows['extra']['status'], 'qualified')
        self.assertEqual(rows['defaultclass']['cls'], 'write')
        self.assertEqual(rows['defaultclass']['metadata'], 'invalid')
        self.assertEqual(rows['invalidclass']['status'], 'invalid')
        self.assertIn('extra', [x['role'] for x in after['roles']])
        self.assertNotIn('invalidclass', [x['role'] for x in after['roles']])

    def test_selection_bounds_before_body_collection(self):
        self.configure()
        with mock.patch.object(MS.M, 'effective', return_value=['skill:p' + str(i) for i in range(MS.MAX_SKILLS + 1)]), \
                mock.patch.object(MS, 'collect') as collect:
            with self.assertRaisesRegex(MS.Invalid, 'too many skills'):
                MS.selection('demo', 'review', 'cmdone')
            collect.assert_not_called()
        for bad in ('unknown:a', 'skill:../escape'):
            with mock.patch.object(MS.M, 'effective', return_value=['skill:first', bad]), \
                    mock.patch.object(MS, 'collect') as collect:
                with self.assertRaisesRegex(MS.Invalid, 'unsupported linked kind/name'):
                    MS.selection('demo', 'review', 'cmdone')
                collect.assert_not_called()

    def test_native_malformed_links_refuse_without_traceback(self):
        self.configure()
        self.pack('fixture')
        self.prepare('--role', 'review')
        (self.conf / 'packs/links.json').write_text('invalid links JSON')
        for args in [('packs', 'member-skills', 'demo', '--enable'),
                     ('local', 'run', self.run, '--dry-run'), ('local', 'run', self.run)]:
            out = self.cmd(*args, code=2)
            self.assertIn('cannot be read', out)
            self.assertNotIn('Traceback', out)

    def test_unknown_member_context_refuses_before_plan_or_token(self):
        self.configure(on=False)
        self.pack('fixture')
        shim = self.bin / 'python3'
        shim.write_text('#!/bin/bash\ncase "$*" in *marshal_refs.in_member_run*) exit 7;; esac\nexec ' +
                        shlex.quote(sys.executable) + ' "$@"\n')
        shim.chmod(0o755)
        out = self.cmd('packs', 'member-skills', 'demo', '--enable', code=2)
        self.assertIn('could not tell whether this is a member run', out)
        self.assertNotIn('plan token:', out)
        self.assertNotIn('member skills for demo:', out)
        self.assertFalse(MS.enabled('demo'))

    def test_private_path_and_provider_failures_are_native_refusals(self):
        self.configure()
        self.pack('fixture')
        alias = self.root / 'conf-alias'
        alias.symlink_to(self.conf, target_is_directory=True)
        with mock.patch.dict(self.env, QARGI_CONF=str(alias)):
            out = self.cmd('packs', 'member-skills', 'demo', '--enable', code=2)
        self.assertIn('canonical absolute path', out)
        self.assertNotIn('Traceback', out)
        with mock.patch.object(MS.P, 'compose', side_effect=P.ProviderError('injected provider refusal')):
            with mock.patch.object(sys, 'stderr') as err:
                self.assertEqual(MS.main(['plan', 'demo', 'enable']), 2)
            self.assertIn('injected provider refusal', ''.join(x.args[0] for x in err.write.call_args_list))

    def test_actual_entry_depth_length_and_cross_pack_byte_bounds(self):
        self.configure()
        tree = self.root / 'bounds'
        tree.mkdir(mode=0o700)
        for i in range(MS.MAX_ENTRIES + 1):
            (tree / ('e' + str(i))).touch()
        with self.assertRaisesRegex(MS.Invalid, 'too many entries'):
            MS.collect(str(tree))
        shutil.rmtree(tree)
        tree.mkdir(mode=0o700)
        for components in (['d'] * 17, ['x' * 255, 'y' * 255, 'z']):
            path = tree.joinpath(*components)
            path.mkdir(parents=True)
            with self.assertRaisesRegex(MS.Invalid, 'unsafe path:'):
                MS.collect(str(tree))
            shutil.rmtree(tree)
            tree.mkdir(mode=0o700)
        # Each pack passes the canonical 2 MB/100-file review and the 16 MiB
        # collector individually; the ninth exceeds the shared byte budget.
        for i in range(9):
            p = self.pack('bytes' + str(i))
            (p / 'reference.txt').write_text('support text\n' * 73_000)
            (p / 'second.txt').write_text('support text\n' * 73_000)
            self.seal(p)
            self.assertEqual(C.review('skill', str(p))[1], 0)
            MS.collect(str(p))
        with self.assertRaisesRegex(MS.Invalid, 'aggregate content exceeds 16 MiB'):
            MS.selection('demo', 'review', 'cmdone')

    def test_cross_pack_entry_budget(self):
        self.configure()
        for i in range(59):
            p = self.pack('entries' + str(i))
            for j in range(68):
                (p / ('e' + str(j))).touch()
            self.seal(p)
            self.assertEqual(C.review('skill', str(p))[1], 0)
        with self.assertRaisesRegex(MS.Invalid, 'too many entries'):
            MS.selection('demo', 'review', 'cmdone')

    def test_content_approval_scope_optin_and_exclusion_drift(self):
        self.configure()
        p = self.pack('fixture')
        for change in ('body', 'approval', 'scope', 'off', 'opt-in', 'runtime'):
            with self.subTest(change=change):
                original_answers = json.loads(json.dumps(self.answers))
                links = (self.conf / 'packs/links.json').read_text()
                body = (p / 'reference.txt').read_text()
                rec = (p / '.pack.json').read_text()
                self.prepare('--role', 'review')
                if change == 'body':
                    (p / 'reference.txt').write_text('new body')
                elif change == 'approval':
                    d = json.loads(rec); d['sha256'] = '0' * 16
                    (p / '.pack.json').write_text(json.dumps(d))
                elif change == 'scope':
                    d = json.loads(links); d['links'][0]['scope'] = 'user'
                    (self.conf / 'packs/links.json').write_text(json.dumps(d))
                elif change == 'off':
                    self.answers['roles']['review']['packs_off'] = ['skill:fixture']
                elif change == 'opt-in':
                    self.answers['packs']['member_skills'] = False
                else:
                    self.answers['models']['provider']['local'] = 'cmdtwo'
                self.save_answers()
                self.assertIn('re-prepare', self.cmd('local', 'run', self.run, '--dry-run', code=2))
                self.answers = original_answers
                self.save_answers()
                (self.conf / 'packs/links.json').write_text(links)
                (p / 'reference.txt').write_text(body)
                (p / '.pack.json').write_text(rec)

    def test_unrelated_answers_and_unrelated_links_do_not_drift(self):
        self.configure()
        self.pack('fixture')
        self.prepare('--role', 'review')
        self.answers['budget_cents'] += 10
        self.answers['roles']['write']['purpose'] = 'unrelated'
        self.save_answers()
        links = self.conf / 'packs/links.json'
        doc = json.loads(links.read_text())
        doc['links'].append({'scope': 'project-role', 'project': 'demo', 'role': 'lead', 'pack': 'skill:absent'})
        links.write_text(json.dumps(doc))
        self.cmd('local', 'run', self.run)

    def test_project_paths_types_whole_file_and_native_member_refusal(self):
        self.configure(on=False)
        for value in ('true', 'false', 'null', '1', '[]'):
            self.assertIn('member-skills', self.cmd('project', 'set', 'demo', 'packs.member_skills', value, code=2))
        self.cmd('project', 'unset', 'demo', 'packs.member_skills', code=2)
        self.cmd('project', 'set', 'demo', 'packs', '{"member_skills":true}', code=2)
        import gated_answers as G
        with mock.patch.dict(os.environ, QARGI_MEMBER_RUN='fixture'):
            with self.assertRaises(G.Refused):
                G.store('demo', 'packs.member_skills', True)
        with mock.patch.dict(self.env, QARGI_MEMBER_RUN='fixture'):
            self.cmd('packs', 'member-skills', 'demo', '--disable', code=1)
        for value in ('yes', 1, [], {}, None):
            self.answers['packs']['member_skills'] = value
            self.save_answers()
            self.cmd('project', 'validate', 'demo', code=1)
        self.answers['packs']['member_skills'] = False
        self.save_answers()
        self.cmd('project', 'set', 'demo', 'budget_cents', '200')
        # Whole-file unchanged/removal can narrow; addition or boolean change cannot.
        file = self.root / 'answers.json'
        file.write_text(json.dumps(self.answers))
        self.cmd('project', 'init', 'demo', '--answers', file, '--force')
        self.answers['packs']['member_skills'] = True
        file.write_text(json.dumps(self.answers))
        self.assertIn('packs.member_skills', self.cmd('project', 'init', 'demo', '--answers', file, '--force', code=1))
        self.save_answers()
        self.cmd('project', 'init', 'demo', '--answers', file, '--force')
        self.answers['packs']['member_skills'] = False
        file.write_text(json.dumps(self.answers))
        self.cmd('project', 'init', 'demo', '--answers', file, '--force', code=1)
        del self.answers['packs']['member_skills']
        file.write_text(json.dumps(self.answers))
        self.cmd('project', 'init', 'demo', '--answers', file, '--force')
        self.answers['packs']['member_skills'] = False
        file.write_text(json.dumps(self.answers))
        self.cmd('project', 'init', 'demo', '--answers', file, '--force')

    def test_a_mode_change_is_drift_once_the_approval_binds_the_bit(self):
        """A record with exec binds which files are executable: the snapshot's copy keeps the bit, so a chmod after the approval no longer
        qualifies. A record without exec was approved on the bytes alone, and its modes are delivered as the library has them."""
        self.configure()
        p = self.pack('fixture')
        script = p / 'run.sh'
        script.write_text('#!/bin/sh\necho run\n')
        script.chmod(0o755)
        rec = json.loads((p / '.pack.json').read_text())
        (p / '.pack.json').write_text(json.dumps(dict(rec, exec=['run.sh'])))
        self.seal(p)
        self.cmd('packs', 'member-skills', 'demo', '--enable')
        script.chmod(0o644)
        self.assertIn('content/approval drift: fixture', self.cmd('packs', 'member-skills', 'demo', '--enable', code=2))
        script.chmod(0o755)
        self.cmd('packs', 'member-skills', 'demo', '--enable')
        (p / '.pack.json').write_text(json.dumps(rec))
        self.seal(p)
        script.chmod(0o644)
        self.cmd('packs', 'member-skills', 'demo', '--enable')

    def test_missing_empty_approval_bad_review_and_unsupported_links(self):
        self.configure()
        p = self.pack('fixture')
        rec = json.loads((p / '.pack.json').read_text())
        for approval in (None, '', False):
            d = dict(rec)
            if approval is None:
                del d['sha256']
            else:
                d['sha256'] = approval
            (p / '.pack.json').write_text(json.dumps(d))
            self.assertIn('approval [library-unapproved]', self.cmd('packs', 'member-skills', 'demo', '--enable', code=2))
        (p / '.pack.json').write_text(json.dumps(rec))
        (p / 'SKILL.md').write_text('no front matter')
        self.seal(p)
        self.assertIn('review', self.cmd('packs', 'member-skills', 'demo', '--enable', code=2))
        # the canonical review reads the front matter strictly (lib/skill_meta.py): another name, an unquoted ': ' and a description only the body
        # holds fail it before the snapshot's own front matter check is reached
        for md in ('---\nname: different\ndescription: Valid description\n---\nText.\n',
                   '---\nname: fixture\ndescription: Use for: a fixture\n---\nText.\n',
                   '---\nname: fixture\n---\ndescription: Valid description\n'):
            (p / 'SKILL.md').write_text(md)
            self.seal(p)
            self.assertIn('fails review: fixture', self.cmd('packs', 'member-skills', 'demo', '--enable', code=2))
        for entry in ('unknown:fixture', 'skill:../fixture', 'skill:/escape'):
            (self.conf / 'packs/links.json').write_text(json.dumps({'links': [{'scope': 'project', 'project': 'demo', 'pack': entry}]}))
            self.assertIn('unsupported', self.cmd('packs', 'member-skills', 'demo', '--enable', code=2))

    def test_a_pack_with_a_nested_skill_md_refuses_the_snapshot_and_delivers_nothing(self):
        # the pack holds the bytes its approval covers, so only the rule (packs_check.nested_skill_md) stops it, at every read of the selection
        self.configure()
        p = self.pack('fixture')
        self.prepare('--role', 'review')                      # a SKILL.md only at the top: delivered
        self.cmd('local', 'run', self.run)
        self.assertIn('fixture/SKILL.md', self.transcript())
        self.assertIn('fixture', self.cmd('packs', 'member-skills', 'demo', '--enable'))
        self.prepare('--role', 'build')                       # prepared before the pack changed, run after
        prepared = self.run
        (p / 'inner').mkdir()
        (p / 'inner' / 'SKILL.md').write_text('---\nname: inner\ndescription: A skill no list names\n---\nHidden.\n')
        (p / 'deep' / 'er').mkdir(parents=True)
        (p / 'deep' / 'er' / 'skill.md').write_text('lower case\n')
        self.seal(p)
        for args in (('packs', 'member-skills', 'demo', '--enable'), ('local', 'run', prepared, '--dry-run')):
            with self.subTest(args=args[:2]):
                out = self.cmd(*args, code=2)
                self.assertIn('[skill-md-nested] skill pack fixture holds a SKILL.md below its top folder: deep/er/skill.md, inner/SKILL.md', out)
        out = self.cmd('local', 'prepare', '--repo', self.repo, '--base', 'main', '--slug', 'fixture-nested', '--scratch', self.root,
                       '--done', 'true', '--role', 'build', code=1)
        self.assertIn('[skill-md-nested]', out)
        self.assertNotIn('RUN=', out)
        self.assertIn('[skill-md-nested]', self.cmd('local', 'run', prepared, code=2))
        self.assertFalse((prepared / 'home/.fake/skills').exists(), 'nothing of the snapshot is delivered')
        self.assertFalse((prepared / 'out/transcript').exists(), 'the member never started')

    def test_destination_validation_and_structural_support(self):
        self.configure()
        doc = self.definitions['cmdone']
        for path in ('../escape', '/absolute', 'a//b', 'a/./b', '~/.skills'):
            home = dict(doc['dispatch']['home'], skills_dir=path)
            self.assertTrue(P.home_problems(home))
        for path in ('auth.json/sub', 'auth.json.from-run/sub'):
            home = dict(doc['dispatch']['home'], skills_dir=path, link=[{'from': '~/.fake/auth.json', 'to': 'auth.json'}])
            self.assertTrue(P.home_problems(home))
        disp = dict(doc['dispatch'], home=dict(doc['dispatch']['home'], skills_dir='config.toml/sub'),
                    run_config={'in': 'home', 'file': 'config.toml'})
        self.assertIn('overlaps', ' '.join(P.run_config_problems(disp, {})))
        for mode, home in [('in-session', doc['dispatch']['home']), ('command', None)]:
            comp = {'definition': {'dispatch': {'mode': mode, 'home': home}}}
            with self.assertRaises(MS.Invalid):
                MS.destination(comp)
        self.answers['models']['provider']['local'] = 'claude-code'
        self.save_answers()
        self.assertIn('in-session', self.cmd('packs', 'member-skills', 'demo', '--enable', code=2))
        self.assertIn('in-session', self.cmd('local', 'prepare', '--repo', self.repo, '--base', 'main',
            '--slug', 'session-refused', '--scratch', self.root, '--role', 'review', code=1))

    def test_reject_symlink_hardlink_special_unsafe_path_and_bounds(self):
        self.configure()
        p = self.pack('fixture')
        target = p / 'entry'
        for kind in ('symlink', 'hardlink', 'fifo', 'unsafe', 'oversize', 'count'):
            with self.subTest(kind=kind):
                if kind == 'symlink': target.symlink_to(p / 'SKILL.md')
                elif kind == 'hardlink': os.link(p / 'SKILL.md', target)
                elif kind == 'fifo': os.mkfifo(target)
                elif kind == 'unsafe': target = p / 'bad name'; target.write_text('bad')
                elif kind == 'oversize': target.write_bytes(b'x' * (MS.MAX_FILE + 1))
                else:
                    for i in range(100): (p / ('extra-' + str(i))).write_text('x')
                    self.seal(p)
                reason = ('unsafe path:' if kind == 'unsafe' else 'fails review: fixture' if kind == 'count'
                          else 'symlink, hardlink, special or oversized file:')
                self.assertIn(reason, self.cmd('packs', 'member-skills', 'demo', '--enable', code=2))
                if kind == 'count':
                    for i in range(100): (p / ('extra-' + str(i))).unlink()
                else: target.unlink()
                target = p / 'entry'
        # Aggregate limits apply across otherwise ordinary packs too.
        with mock.patch.object(MS, 'MAX_TOTAL', 10):
            with self.assertRaisesRegex(MS.Invalid, 'aggregate content exceeds 16 MiB'):
                MS.selection('demo', 'review', 'cmdone')

    def test_private_body_tamper_refuses_launch_and_save(self):
        self.configure()
        self.pack('fixture')
        self.prepare('--role', 'review')
        body = Path(self.store.path) / 'skills/fixture/reference.txt'
        body.write_text('forged private body')
        self.assertIn('snapshot bytes', self.cmd('local', 'run', self.run, '--dry-run', code=2))
        self.cmd('local', 'verify', self.run, code=1)

    def test_completed_output_saves_with_changed_configuration(self):
        for on in (False, True):
            with self.subTest(on=on):
                self.configure(on=on)
                if on:
                    self.pack('fixture')
                self.prepare('--role', 'review')
                self.cmd('local', 'run', self.run)
                self.answers['packs']['member_skills'] = not on
                self.answers['models']['provider']['local'] = 'missing'
                self.save_answers()
                links = self.conf / 'packs/links.json'
                links.write_text('malformed current links')
                self.cmd('local', 'verify', self.run)
                self.cmd('local', 'verify', '--saved', self.run.name)
                links.unlink()

    def test_frozen_evidence_does_not_requalify_current_review(self):
        self.configure()
        self.pack('fixture')
        self.prepare('--role', 'review')
        self.cmd('local', 'run', self.run)
        fd = self.store.open_lock()
        os.dup2(fd, 7)
        if fd != 7:
            os.close(fd)
        fcntl.flock(7, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            gate = self.store.gate()
            refs = (Path(self.store.path) / gate['baseline']).read_bytes()
            with mock.patch.object(C, 'review', side_effect=AssertionError('current review used for frozen evidence')):
                A.save_product(self.store, refs)
                saved = self.store.saved_copy()
                self.assertTrue((Path(saved) / 'skills/fixture/SKILL.md').exists())
            with mock.patch.object(C, 'review', return_value=([], 1)):
                with self.assertRaisesRegex(MS.Invalid, 'fails review: fixture'):
                    MS.current(self.store, self.store.show()['prepared'], 'demo', 'cmdone')
        finally:
            os.close(7)

    def test_foreign_delivery_symlink_parent_and_missing_ownership(self):
        self.configure()
        self.pack('fixture')
        for kind in ('foreign', 'symlink', 'parent'):
            self.prepare('--role', 'review')
            home = self.run / 'home/.fake'
            home.mkdir(parents=True)
            target = home / 'skills'
            if kind == 'foreign': target.mkdir(); (target / 'keep').write_text('foreign')
            elif kind == 'symlink': target.symlink_to(self.repo)
            else: home.rmdir(); home.symlink_to(self.repo)
            self.cmd('local', 'run', self.run, '--dry-run', code=2)
            self.assertTrue(target.is_dir() if kind == 'foreign' else target.is_symlink() if kind == 'symlink' else home.is_symlink())

    def test_saved_evidence_retry_generations_and_owned_cleanup(self):
        self.configure()
        self.pack('fixture')
        self.prepare('--role', 'review')
        self.cmd('local', 'run', self.run)
        self.cmd('local', 'verify', self.run)
        saved = self.state / 'runs' / self.run.name
        self.assertEqual((saved / 'skills.json').read_bytes(), (Path(self.store.path) / 'skills.json').read_bytes())
        self.assertTrue((saved / 'skills/fixture/reference.txt').is_file())
        self.cmd('local', 'run', self.run, '--again')
        self.cmd('local', 'verify', self.run)
        self.assertTrue(list(Path(self.store.path).glob('a*.saved.*')))
        self.cmd('local', 'clean', self.run, '--discard')
        self.assertFalse(saved.exists() or self.run.exists() or Path(self.store.path).exists())

    def test_failed_initialization_and_materialization_remove_only_owned_partial(self):
        self.configure()
        self.pack('fixture')
        self.prepare('--role', 'review')
        prepared = self.store.show()['prepared']
        home = self.run / 'home/.fake'
        home.mkdir(parents=True)
        with attempt(self.run) as pending:
            self.store.begin(pending['pending'], pending['refs'].encode())
            try:
                with mock.patch.object(MS, 'put_tree', side_effect=OSError('injected copy failure')):
                    with self.assertRaises(OSError): MS.deliver(self.store, prepared)
            finally:
                self.store.end('not-started')
        self.assertFalse((home / 'skills').exists())
        self.assertFalse((Path(self.store.path) / 'skills-delivery.json').exists())
        selected = MS.digest(MS.selection('demo', 'review', 'cmdone')[0])
        with mock.patch.object(MS, 'MAX_MANIFEST', 10):
            with self.assertRaises(MS.Invalid): MS.freeze(self.store, prepared['request'], selected)

    def test_public_init_failure_cleans_exclusive_private_state(self):
        self.configure()
        p = self.pack('fixture')
        (p / 'reference.txt').write_text('unapproved change')
        out = self.cmd('local', 'prepare', '--repo', self.repo, '--base', 'main', '--slug', 'failed-init',
                       '--scratch', self.root, '--role', 'review', code=1)
        self.assertIn('cannot initialize prepared authority', out)
        self.assertEqual(list((self.state / 'attempts').glob('qargi.*')), [])

    def test_replacement_is_preserved_and_retry_refuses_without_adoption(self):
        self.configure()
        self.pack('fixture')
        self.prepare('--role', 'review')
        (self.run / 'replace').touch()
        self.assertIn('replaced', self.cmd('local', 'run', self.run, code=2))
        foreign = self.run / 'home/.fake/skills/keep'
        self.assertEqual(foreign.read_text(), 'foreign')
        self.cmd('local', 'run', self.run, '--again', code=2)
        self.assertEqual(foreign.read_text(), 'foreign')
        self.assertTrue((self.run / 'home/.fake/owned-moved/fixture/SKILL.md').exists())

    def test_member_deletes_delivery_success_and_normal_retry(self):
        self.configure()
        self.pack('fixture')
        self.prepare('--role', 'review')
        (self.run / 'delete').touch()
        self.cmd('local', 'run', self.run)
        self.assertEqual(json.loads((self.run / 'dispatch.json').read_text())['outcome'], 'ok')
        self.assertFalse((Path(self.store.path) / MS.DELIVERY_RECORD).exists())
        self.cmd('local', 'run', self.run, '--again')
        self.cmd('local', 'verify', self.run)

    def versioned(self, version='exit0'):
        """The command runtime of the fixture asked for its version: dispatch.version_argv is --version, and the stub prints a version line (exit0), prints
        nothing and exits 1 (exit1) or prints nothing (empty) when it is given that argument; any other call is the member as before."""
        doc = self.definitions['cmdone']
        doc['dispatch']['version_argv'] = ['--version']
        self.install('cmdone', doc)
        exe = self.bin / doc['dispatch']['argv'][0]
        body = exe.read_text().split('\n', 1)[1]
        stub = {'exit0': 'print("qfake 3.1.4 (fixture)\\n\\n")', 'exit1': 'print("broken", file=sys.stderr); sys.exit(1)', 'empty': 'pass'}[version]
        exe.write_text('#!/usr/bin/env python3\nimport sys\nif sys.argv[1:] == ["--version"]:\n ' + stub + '\n sys.exit(0)\n' + body)
        return exe

    @staticmethod
    def digest(path):
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()

    def dispatch_record(self):
        return json.loads((self.run / 'dispatch.json').read_text())

    def test_dispatch_records_the_skills_the_client_and_the_hashes_of_the_run(self):
        self.configure()
        pack = self.pack('fixture')
        exe = self.versioned()
        self.prepare('--role', 'review')
        self.cmd('local', 'run', self.run)
        record = self.dispatch_record()
        approved = json.loads((pack / '.pack.json').read_text())['sha256']
        self.assertEqual(record['skills'], dict(destination=os.path.join(os.path.realpath(self.run), 'home/.fake/skills'),
                                                manifest_sha256=self.ref()['sha256'], skills=[dict(name='fixture', approved=approved)]))
        self.assertEqual(self.digest(Path(self.store.path) / 'skills.json'), record['skills']['manifest_sha256'])
        pin = self.pins['cmdone']                                # the run starts the owner's pinned program, with the script that hands over to exe
        self.assertEqual(record['client'], dict(executable=pin['program'], sha256=self.digest(pin['program']), argv=['--version'], version='qfake 3.1.4 (fixture)',
                                                source='answer', prefix=[pin['script']['path']], chain=[], passed=[], notes=[]))
        self.assertTrue(exe.is_file())
        self.assertEqual(record['catalog_settings'], dict(omit_skill_descriptions='unset', compress_skill_paths='unset'))
        self.assertEqual(record['transcript_sha256'], self.digest(self.run / 'out/transcript'))
        self.assertEqual(record['report_sha256'], self.digest(self.run / 'out/report.md'))
        self.assertNotIn('Read the supporting reference', json.dumps(record))      # names and hashes, never a content
        self.cmd('local', 'verify', self.run)

    def test_a_run_without_delivery_has_no_skills_key_and_no_client_version_without_a_version_argv(self):
        self.configure(on=False)
        self.pack('fixture')
        self.prepare('--role', 'review')
        self.cmd('local', 'run', self.run)
        record = self.dispatch_record()
        self.assertNotIn('skills', record)                       # absent, not an empty list
        # the client record says which program the ladder resolved (here the owner's pin), and asks no version without a version_argv
        pin = self.pins['cmdone']
        self.assertEqual(record['client'], dict(executable=pin['program'], sha256=pin['sha256'], source='answer', prefix=[pin['script']['path']],
                                                chain=[], passed=[], notes=[]))
        self.assertEqual(record['catalog_settings'], dict(omit_skill_descriptions='unset', compress_skill_paths='unset'))
        self.assertEqual(record['transcript_sha256'], self.digest(self.run / 'out/transcript'))

    def test_a_client_that_cannot_tell_its_version_is_recorded_null_with_the_reason_and_the_run_goes_on(self):
        self.configure()
        self.pack('fixture')
        for how, reason in (('exit1', 'exited with status 1'), ('empty', 'printed no version')):
            with self.subTest(how=how):
                exe = self.versioned(how)
                self.prepare('--role', 'review')
                self.cmd('local', 'run', self.run)
                record = self.dispatch_record()
                self.assertEqual(record['outcome'], 'ok')
                self.assertEqual(record['client']['version'], None)
                self.assertIn(reason, record['client']['reason'])
                self.assertEqual(record['client']['executable'], self.pins['cmdone']['program'])     # the pinned program, which hands over to exe
                self.assertTrue(exe.is_file())
                self.assertIn('skills', record)
                self.cmd('local', 'verify', self.run)

    def test_the_client_hash_is_of_the_file_before_it_is_started_and_the_catalog_settings_are_the_run_configurations(self):
        self.configure()
        self.pack('fixture')
        exe = self.versioned()
        program = Path(self.pins['cmdone']['program'])           # the run starts the owner's pinned program (a native bash), which hands over to exe
        before = self.digest(program)
        self.prepare('--role', 'review')
        self.cmd('local', 'run', self.run)
        self.assertEqual(self.dispatch_record()['client']['sha256'], before)
        self.assertRegex(before, '^[0-9a-f]{64}$')
        # another program has another hash, so the field says which executable the run started: here the owner pins a native python3 with a copy of exe as its script
        exe.write_text(exe.read_text() + '# another file\n')
        self.pin_python('cmdone', exe.name)
        self.save_answers()
        self.prepare('--role', 'review')
        self.cmd('local', 'run', self.run)
        record = self.dispatch_record()['client']
        script = self.pins['cmdone']['script']['path']
        self.assertEqual((record['executable'], record['sha256'], record['prefix']), (self.pins['cmdone']['program'], self.digest(self.pins['cmdone']['program']), [script]))
        self.assertEqual(Path(script).read_bytes(), exe.read_bytes())
        self.assertNotEqual(record['sha256'], before)
        # the value a run configuration sets is recorded in place of unset, read from the file qargi writes (here TOML), the other feature stays unset
        doc = self.definitions['cmdone']
        doc['resources'] = {'mcp': {'file': 'mcp.toml', 'format': 'toml', 'root_pointer': '/mcp_servers', 'entry': {'url': '{url}'},
                                    'permission_rule': 'mcp__{server}__{tool}', 'name_key': 'nonword-underscore', 'tool_lists': {'allow': '/enabled_tools'}}}
        doc['dispatch']['run_config'] = {'in': 'run', 'file': 'config.toml', 'baseline': {'features': {'compress_skill_paths': True, 'apps': False}}}
        self.install('cmdone', doc)
        self.prepare('--role', 'review')
        self.cmd('local', 'run', self.run)
        record = self.dispatch_record()
        self.assertEqual(record['catalog_settings'], dict(omit_skill_descriptions='unset', compress_skill_paths=True))
        self.assertIn('compress_skill_paths = true', (self.run / 'config/config.toml').read_text())
        self.cmd('local', 'verify', self.run)

    def prepare_task(self, *args, code=0):
        """local prepare with a task block (--task-file, --done true), which the run keeps as prepare wrote it: the output; the run on success."""
        self.sequence += 1
        task = self.root / 'task.txt'
        task.write_text('Offline fixture task.\n')
        out = self.cmd('local', 'prepare', '--repo', self.repo, '--base', 'main', '--slug', 'task-' + str(self.sequence),
                       '--scratch', self.root, '--task-file', task, '--done', 'true', *args, code=code)
        if code == 0:
            self.run = Path(next(l[4:] for l in out.splitlines() if l.startswith('RUN=')))
            self.store = A.Store(self.run)
        return out

    def skills_lines(self):
        return [l for l in (self.run / 'task.md').read_text().splitlines() if l.startswith('SKILLS:')]

    def made(self):
        """What prepare leaves of its runs: the lines of the lead's registry, the lifecycle stores and the run directories."""
        registry = self.state / 'local-runs.jsonl'
        return (registry.read_text().count('\n') if registry.exists() else 0,
                sorted(p.name for p in (self.state / 'attempts').glob('qargi.*')), sorted(p.name for p in self.root.glob('qargi.??????')))

    def commit_checkout_skills(self, names):
        """Commit, in the fixture repository's main, the skills NAMES maps to under .agents/skills: directory -> the name of its front matter
        (none: no .agents at all)."""
        top = self.repo / '.agents'
        if top.exists():
            shutil.rmtree(top)
        for directory, name in (names or {}).items():
            body = self.repo / '.agents/skills' / directory / 'SKILL.md'
            body.parent.mkdir(parents=True, exist_ok=True)
            body.write_text(f'---\nname: {name}\ndescription: Offline fixture of a committed skill\n---\nBody.\n')
        self.git('add', '-A')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'checkout skills', '--allow-empty')

    def test_one_selection_in_the_plan_the_snapshot_the_task_block_and_dispatch(self):
        # The approval plan, the frozen snapshot, the SKILLS: line and dispatch.json name the same skills with the same approval hashes.
        self.configure()
        packs = {name: self.pack(name) for name in ('second', 'fixture')}
        self.pack('other-client', compatible=['cmdtwo'])          # linked, not compatible with the run's runtime: in none of the four
        approved = {name: json.loads((p / '.pack.json').read_text())['sha256'] for name, p in packs.items()}
        plan = next(r for r in MS.gate('demo', True)['roles'] if r['role'] == 'review')
        in_plan = MS.chosen(plan)
        self.assertEqual(sorted(in_plan), sorted([n, approved[n]] for n in packs))
        self.prepare_task('--role', 'review')
        self.assertEqual(self.skills_lines(), ['SKILLS: ' + ', '.join(n for n, _ in in_plan)])
        snapshot = json.loads((Path(self.store.path) / 'skills.json').read_text())
        self.assertEqual(MS.chosen(snapshot['facts']), in_plan)
        self.cmd('local', 'run', self.run)
        self.assertEqual([[s['name'], s['approved']] for s in self.dispatch_record()['skills']['skills']], in_plan)
        self.assertNotIn('checkout_skills', self.dispatch_record())   # the clone commits no skill
        # an empty selection says so; a selection is the run's, never another run's
        (self.conf / 'packs/links.json').unlink()
        self.prepare_task('--role', 'review')
        self.assertEqual(self.skills_lines(), ['SKILLS: none'])
        self.assertEqual(MS.chosen(json.loads((Path(self.store.path) / 'skills.json').read_text())['facts']), [])

    def test_a_link_changed_between_prepares_selection_and_the_freeze_fails_prepare_and_registers_nothing(self):
        self.configure()
        self.pack('fixture')
        links = self.conf / 'packs/links.json'
        only_fixture = links.read_bytes()
        self.pack('late')
        both = links.read_bytes()
        shim = self.bin / 'python3'
        for name, before, after in (('a link added', only_fixture, both), ('a link removed', both, only_fixture)):
            with self.subTest(name):
                links.write_bytes(before)
                (self.root / 'links-after.json').write_bytes(after)
                # the lifecycle init (lc init) is the freeze's read; prepare's own selection was made before it
                shim.write_text('#!/bin/bash\ncase "$*" in *"/lib attempts init "*) cp ' + shlex.quote(str(self.root / 'links-after.json')) + ' '
                                + shlex.quote(str(links)) + ';; esac\nexec ' + shlex.quote(sys.executable) + ' "$@"\n')
                shim.chmod(0o755)
                was = self.made()
                out = self.prepare_task('--role', 'review', code=1)
                self.assertIn('the selection changed between prepare and the freeze', out)
                self.assertIn('cannot initialize prepared authority', out)
                self.assertEqual(self.made(), was)
                shim.unlink()
                self.prepare_task('--role', 'review')                 # the same links twice: one selection
                self.assertEqual(self.skills_lines(), ['SKILLS: ' + ', '.join(n for n, _ in MS.chosen(
                    json.loads((Path(self.store.path) / 'skills.json').read_text())['facts']))])
        # the freeze refuses a selection prepare did not make, and one prepare made when it selects none
        request = self.store.show()['prepared']['request']
        facts = MS.selection('demo', 'review', 'cmdone')[0]
        for expected in (None, 'f' * 64):
            with self.assertRaisesRegex(MS.Invalid, 'selection changed'):
                MS.freeze(SimpleNamespace(path=str(self.root / 'unused')), request, expected)
        self.assertNotEqual(MS.digest(facts), 'f' * 64)
        self.configure(on=False)
        with self.assertRaisesRegex(MS.Invalid, 'selects none'):
            MS.freeze(SimpleNamespace(path=str(self.root / 'unused')), request, MS.digest(facts))

    def test_a_committed_skill_with_the_name_of_a_selected_pack_refuses_prepare(self):
        self.configure()
        self.pack('fixture')
        for case, names in (('by its directory', {'fixture': 'fixture'}), ('by its front matter', {'elsewhere': 'fixture'})):
            with self.subTest(case):
                self.commit_checkout_skills(names)
                was = self.made()
                out = self.prepare_task('--role', 'review', code=1)
                self.assertIn('[member-skills-name-collision]', out)
                self.assertIn('qargi-refusal/1', out)
                self.assertEqual(self.made(), was)
        # a committed skill of another name is listed and goes with the run's record; the managed one is still delivered
        self.commit_checkout_skills({'unrelated': 'unrelated'})
        out = self.prepare_task('--role', 'review')
        self.assertIn('CHECKOUT_SKILLS=unrelated\n', out)
        self.assertEqual(self.skills_lines(), ['SKILLS: fixture'])
        self.cmd('local', 'run', self.run)
        record = self.dispatch_record()
        self.assertEqual(record['checkout_skills'], ['unrelated'])
        self.assertEqual([s['name'] for s in record['skills']['skills']], ['fixture'])

    def test_a_run_without_delivery_has_no_skills_line_and_no_collision(self):
        self.configure(on=False)
        self.pack('fixture')
        self.commit_checkout_skills({'fixture': 'fixture'})
        out = self.prepare_task('--role', 'review')
        self.assertIn('CHECKOUT_SKILLS=fixture\n', out)
        self.assertNotIn('member-skills-name-collision', out)
        self.assertEqual(self.skills_lines(), [])
        self.cmd('local', 'run', self.run)
        record = self.dispatch_record()
        self.assertNotIn('skills', record)
        self.assertEqual(record['checkout_skills'], ['fixture'])

    def commit_checkout(self, files=None, links=None, submodules=()):
        """Commit, in the fixture repository's main, a checkout made of FILES (path -> text) and LINKS (path -> target) and a submodule at each
        path of SUBMODULES (a gitlink to the current commit), after removing what an earlier call committed under .agents and tools."""
        for top in ('.agents', 'tools'):
            if os.path.lexists(self.repo / top):
                if (self.repo / top).is_symlink():
                    (self.repo / top).unlink()
                else:
                    shutil.rmtree(self.repo / top)
        self.git('rm', '-rq', '--cached', '--ignore-unmatch', '.agents', 'tools')
        for path, text in (files or {}).items():
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / path).write_text(text)
        for path, target in (links or {}).items():
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            os.symlink(target, self.repo / path)
        self.git('add', '-A')
        for path in submodules:
            self.git('update-index', '--add', '--cacheinfo', '160000,%s,%s' % (self.git('rev-parse', 'HEAD').strip(), path))
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'checkout', '--allow-empty')
        return self.git('rev-parse', 'HEAD').strip()

    def test_a_same_named_checkout_skill_is_refused_however_it_is_committed(self):
        # The collision refusal reads what a client could list, not one form of it: a quoted key, a quoted value, a byte-order mark, a comment
        # after the value, another case, a nested skill directory and the front matter of a nested SKILL.md all name the selected pack. A link or
        # a submodule under .agents/skills (or .agents/skills or .agents itself a link) brings what the commit does not hold, so beside a selection
        # it refuses: a linked SKILL.md or a linked entry directory could otherwise give a managed skill's name unseen. So does front matter
        # outside the plain subset the reader reads whole (NOT_PLAIN): a full YAML reader could find the name in it where the reader does not.
        self.configure()
        self.pack('fixture')
        real = {'tools/real/SKILL.md': '---\nname: fixture\ndescription: elsewhere\n---\nBody.\n'}
        collide = {
            'a quoted key': {'.agents/skills/quoted/SKILL.md': '---\n"name": fixture\n---\n'},
            'a single-quoted key and value': {'.agents/skills/quoted/SKILL.md': "---\n'name': 'fixture'\n---\n"},
            'a byte-order mark': {'.agents/skills/marked/SKILL.md': '﻿---\nname: fixture\n---\n'},
            'a value with a comment after a folded description and a nested mapping': {'.agents/skills/plain/SKILL.md': (
                '---\ndescription: >\n  Over two\n  lines.\nmetadata:\n  name: inner\nname: fixture # the pack\n---\n')},
            'another case': {'.agents/skills/cased/SKILL.md': '---\nname: Fixture\n---\n'},
            'a nested directory': {'.agents/skills/group/fixture/SKILL.md': 'Body.\n'},
            'the front matter of a nested SKILL.md': {'.agents/skills/group/inner/deeper/SKILL.md': '---\nname: fixture\n---\n'},
        }
        for case, files in collide.items():
            with self.subTest(case):
                self.commit_checkout(files)
                was = self.made()
                out = self.prepare_task('--role', 'review', code=1)
                self.assertIn('[member-skills-name-collision]', out)
                self.assertIn('selected for this run (fixture)', out)
                self.assertEqual(self.made(), was)
        unlisted = {
            'a linked SKILL.md': (real, {'.agents/skills/innocent/SKILL.md': '../../../tools/real/SKILL.md'}, (),
                                  '.agents/skills/innocent/SKILL.md is a symbolic link'),
            'a linked entry directory': (real, {'.agents/skills/aliasdir': '../../tools/real'}, (), '.agents/skills/aliasdir is a symbolic link'),
            'a link deeper down': ({'.agents/skills/ok/SKILL.md': '---\nname: ok\n---\n', **real}, {'.agents/skills/ok/ref/more': '../../../../tools'},
                                   (), '.agents/skills/ok/ref/more is a symbolic link'),
            'a submodule': ({}, {}, ('.agents/skills/sub',), '.agents/skills/sub is a submodule'),
            'a linked .agents/skills': ({'tools/fixture/SKILL.md': real['tools/real/SKILL.md']}, {'.agents/skills': '../tools'}, (),
                                        '.agents/skills is a symbolic link'),
            'a linked .agents': ({'tools/skills/fixture/SKILL.md': real['tools/real/SKILL.md']}, {'.agents': 'tools'}, (), '.agents is a symbolic link'),
        }
        # front matter outside the plain subset the reader reads whole, in which a full YAML reader may find the name fixture: the list is not
        # complete and the selection beside it refuses, as for a link (the forms of the second review, then forms the reader once took apart)
        for case, text in NOT_PLAIN.items():
            unlisted['front matter with ' + case] = ({'.agents/skills/odd/SKILL.md': text}, {}, (),
                                                     '.agents/skills/odd/SKILL.md has front matter outside the plain subset')
        for case, (files, links, subs, why) in unlisted.items():
            with self.subTest(case):
                self.commit_checkout(files, links, subs)
                was = self.made()
                out = self.prepare_task('--role', 'review', code=1)
                self.assertIn('cannot all be listed (%s at the base)' % why, out)
                self.assertIn('the managed member skills of the run could not be selected', out)
                self.assertEqual(self.made(), was)
        # what refuses is the selection beside it: with an empty selection the run is prepared, its block says SKILLS: none, and the record says
        # the checkout's skills are not all listed
        self.commit_checkout(real, {'.agents/skills/aliasdir': '../../tools/real'})
        (self.conf / 'packs/links.json').unlink()
        out = self.prepare_task('--role', 'review')
        self.assertEqual(self.skills_lines(), ['SKILLS: none'])
        self.assertIn('CHECKOUT_SKILLS=.agents/skills: not all listed (.agents/skills/aliasdir is a symbolic link),aliasdir\n', out)

    def test_a_checkout_whose_skills_cannot_all_be_listed_is_recorded_without_a_selection(self):
        # Without a selection nothing is refused, and the CHECKOUT_SKILLS= line and dispatch.json say that what the client loads from the
        # checkout was not all listed, and why, beside the names that were
        self.configure(on=False)
        self.pack('fixture')
        self.commit_checkout({'tools/fixture/SKILL.md': '---\nname: fixture\n---\n'}, {'.agents/skills': '../tools'})
        out = self.prepare_task('--role', 'review')
        note = '.agents/skills: not all listed (.agents/skills is a symbolic link)'
        self.assertIn('CHECKOUT_SKILLS=%s\n' % note, out)
        self.assertNotIn('member-skills-name-collision', out)
        self.cmd('local', 'run', self.run)
        self.assertEqual(self.dispatch_record()['checkout_skills'], [note])
        self.commit_checkout({'.agents/skills/plain/SKILL.md': '---\nname: plain\n---\n'}, {'.agents/skills/aliasdir': '../../tools'})
        out = self.prepare_task('--role', 'review')
        listed = ['.agents/skills: not all listed (.agents/skills/aliasdir is a symbolic link)', 'aliasdir', 'plain']
        self.assertIn('CHECKOUT_SKILLS=%s\n' % ','.join(listed), out)
        self.cmd('local', 'run', self.run)
        self.assertEqual(self.dispatch_record()['checkout_skills'], listed)

    def test_checkout_bounds_make_the_list_incomplete_not_silent(self):
        # A SKILL.md too large to read, or a tree past the entry bound, is not skipped quietly: the checkout is not all listed, which refuses a
        # selection beside it. A name cannot pass for the note: a listed name never holds a slash.
        sha = self.commit_checkout({'.agents/skills/big/SKILL.md': '---\nname: fixture\n---\n' + 'x' * 64,
                                    '.agents/skills/other/SKILL.md': '---\nname: ".agents/skills: not all listed (forged)"\n---\n'})
        self.assertEqual(MS.checkout_skills(str(self.repo), sha), (['.agents?skills: not all listed (forged)', 'big', 'fixture', 'other'], None))
        with mock.patch.object(MS, 'MAX_FILE', 80):
            self.assertEqual(MS.checkout_skills(str(self.repo), sha),
                             (['.agents?skills: not all listed (forged)', 'big', 'other'], '.agents/skills/big/SKILL.md is larger than can be read'))
        with mock.patch.object(MS, 'MAX_TOTAL', 100):
            self.assertEqual(MS.checkout_skills(str(self.repo), sha)[1], '.agents/skills/other/SKILL.md is larger than can be read')
        with mock.patch.object(MS, 'MAX_ENTRIES', 1):
            with self.assertRaisesRegex(MS.Invalid, 'too many entries'):
                MS.checkout_skills(str(self.repo), sha)
        sha = self.commit_checkout({'.agents/skills/big/SKILL.md': 'Body.\n', '.agents/skills/big/ref/a.txt': 'a\n'})
        with mock.patch.object(MS, 'MAX_ENTRIES', 1):
            self.assertEqual(MS.checkout_skills(str(self.repo), sha), (['big'], '.agents/skills holds more than 1 entries'))
        self.assertEqual(MS.prepared(None, str(self.repo), sha), dict(selected=None, checkout=['big'], unlisted=None, collisions=[]))
        # the note is one bounded line like a name: a long path is cut, a comma in it is not a separator
        long = 'a,' + 'n' * 240
        record = MS.prepared(None, str(self.repo), self.commit_checkout({}, {'.agents/skills/' + long: 'elsewhere'}))
        self.assertEqual(record['unlisted'], '.agents/skills/%s is a symbolic link' % long)
        self.assertEqual(len(record['checkout']), 2)
        self.assertTrue(all(0 < len(n.encode()) <= 255 and ',' not in n for n in record['checkout']), record['checkout'])
        self.assertTrue(record['checkout'][0].startswith('.agents/skills: not all listed (.agents/skills/a?nnn'))

    def test_verify_names_a_transcript_or_a_report_changed_after_the_run(self):
        self.configure()
        self.pack('fixture')
        self.prepare('--role', 'review')
        self.cmd('local', 'run', self.run)
        for name in ('transcript', 'report.md'):
            path = self.run / 'out' / name
            kept = path.read_bytes()
            path.write_bytes(kept + b'changed after the run\n')
            said = self.cmd('local', 'verify', self.run, code=1)
            self.assertIn(f'{path} changed after the run', said)
            path.write_bytes(kept)
            self.cmd('local', 'verify', self.run)
        (self.run / 'out/report.md').unlink()                     # a report the run recorded, gone
        self.assertIn('out/report.md is missing', self.cmd('local', 'verify', self.run, code=1))

    def test_a_run_from_before_the_hashes_were_recorded_is_noted_and_not_failed(self):
        self.configure()
        self.pack('fixture')
        self.prepare('--role', 'review')
        self.cmd('local', 'run', self.run)
        record = self.dispatch_record()
        for key in ('transcript_sha256', 'report_sha256'):
            del record[key]
        (self.run / 'dispatch.json').write_text(json.dumps(record))
        (self.run / 'out/transcript').write_text('anything\n')
        said = self.cmd('local', 'verify', self.run)
        self.assertEqual(said.count('records no transcript or report hash'), 1)

    def test_tmp_replaced_during_delivery_is_refused_before_the_member_starts(self):
        self.configure()
        self.pack('fixture')
        self.prepare('--role', 'review')
        plan = R.build(str(self.run), 'demo', 'cmdone', 'read-only', None, None, None, None, [])
        tmp = Path(plan['env']['TMPDIR'])
        away = tmp.with_name(tmp.name + '.away')
        deliver = MS.deliver
        def swapped(*args):
            deliver(*args)
            tmp.rename(away)                                     # the prepared directory goes, another one takes its name
            tmp.mkdir(mode=0o700)
        with attempt(self.run) as pending:
            with mock.patch.object(MS, 'deliver', side_effect=swapped):
                self.assertEqual(R.run_it(plan, str(self.run), pending), 2)
        self.assertIsNone(self.store.show()['attempts'][-1]['dispatch']['member'])
        dispatch = json.loads((self.run / 'dispatch.json').read_text())
        self.assertEqual(dispatch['outcome'], 'refused')
        self.assertIn('replaced by another directory', dispatch['error'])
        transcript = self.run / 'out/transcript'
        self.assertTrue(not transcript.exists() or not transcript.read_text())     # the member never ran
        tmp.rmdir()
        away.rename(tmp)
        self.cmd('local', 'run', self.run, '--again')
        self.assertEqual(json.loads((self.run / 'dispatch.json').read_text())['outcome'], 'ok')

    def refused_launch(self, plan):
        """run_it of an attempt on PLAN: the exit status, the dispatch record and the member's transcript (the fake runtime prints a line when it starts)."""
        with attempt(self.run) as pending:
            code = R.run_it(plan, str(self.run), pending)
        dispatch = json.loads((self.run / 'dispatch.json').read_text())
        transcript = self.run / 'out/transcript'
        return code, dispatch, transcript.read_text() if transcript.exists() else ''

    def test_a_real_launch_needs_the_lifecycle_record_at_the_last_check(self):
        self.configure()
        self.prepare('--role', 'review')
        plan = R.build(str(self.run), 'demo', 'cmdone', 'read-only', None, None, None, None, [])
        registry = self.state / 'local-runs.jsonl'
        kept, launch_tmp = registry.read_text(), R.launch_tmp
        def vanished(store, run, *args, **kwargs):
            registry.write_text('')                          # the private registry row is gone just as the last check reads it
            try:
                return launch_tmp(store, run, *args, **kwargs)
            finally:
                registry.write_text(kept)
        with mock.patch.object(R, 'launch_tmp', side_effect=vanished):
            code, dispatch, transcript = self.refused_launch(plan)
        self.assertEqual(code, 2)
        self.assertEqual(dispatch['outcome'], 'refused')
        self.assertIn('no lifecycle record', dispatch['error'])
        self.assertIsNone(self.store.show()['attempts'][-1]['dispatch']['member'])
        self.assertEqual(transcript, '')                     # the member never ran

    def test_launch_tmp_of_a_real_run_has_no_legacy_fallback_and_a_dry_run_keeps_it(self):
        self.configure()
        self.prepare('--role', 'review')
        registry = self.state / 'local-runs.jsonl'
        kept = registry.read_text()
        tmp = json.loads(kept.splitlines()[-1])['tmpdir']
        registry.write_text('')
        try:
            with self.assertRaisesRegex(R.Stop, 'no lifecycle record'):
                R.launch_tmp(A.Store(str(self.run)), str(self.run))
            with self.assertRaisesRegex(R.Stop, 'no lifecycle record'):
                R.build(str(self.run), 'demo', 'cmdone', 'read-only', None, None, None, None, [])
            self.assertEqual(R.launch_tmp(A.Store(str(self.run)), str(self.run), real=False), os.path.join(str(self.run), 'tmp'))
        finally:
            registry.write_text(kept)
        self.assertEqual(R.launch_tmp(A.Store(str(self.run)), str(self.run)), tmp)

    def refused_generation(self, token, expect):
        """Replace TMP by a new directory of the lead's with mode 700 and the TOKEN file in it (None: no file; a string: its content, mode 600; a function
        of (directory, the right token): makes the entry itself), and make the identity checks see the recorded device and inode, as a filesystem that
        recycled the inode of the removed directory would. The run is refused for the generation (EXPECT in the error), its member never starts, and with
        the prepared directory back the same run starts."""
        self.configure()
        self.prepare('--role', 'review')
        plan = R.build(str(self.run), 'demo', 'cmdone', 'read-only', None, None, None, None, [])
        tmp = Path(plan['env']['TMPDIR'])
        away = tmp.with_name(tmp.name + '.away')
        item = json.loads((Path(self.store.path) / 'work.json').read_text())['tmp']
        recorded = {k: item[k] for k in ('path', 'inode', 'parent')}
        right = item.get('generation', 'a' * 32)
        tmp.rename(away)
        tmp.mkdir(mode=0o700)
        if callable(token):
            token(tmp, right)
        elif token is not None:
            (tmp / TOKEN).write_text(token)
            (tmp / TOKEN).chmod(0o600)
        real_open = getattr(A.Store, 'open_work', None)
        def open_work(path, private_leaf=True):
            fd, _ = real_open(path, private_leaf)
            return fd, dict(recorded)
        with mock.patch.object(A.Store, '_work_identity', return_value=recorded), mock.patch.object(A.Store, 'open_work', side_effect=open_work, create=True):
            code, dispatch, transcript = self.refused_launch(plan)
        self.assertEqual((code, dispatch['outcome']), (2, 'refused'), dispatch.get('error'))
        self.assertIn(expect, dispatch['error'])
        self.assertIsNone(self.store.show()['attempts'][-1]['dispatch']['member'])
        self.assertEqual(transcript, '')                     # the member never ran
        shutil.rmtree(tmp)
        away.rename(tmp)
        self.cmd('local', 'run', self.run, '--again')        # the prepared directory back: the same run starts
        self.assertEqual(json.loads((self.run / 'dispatch.json').read_text())['outcome'], 'ok')

    def test_prepare_leaves_a_generation_token_in_tmp_and_records_its_value(self):
        self.configure()
        self.prepare('--role', 'review')
        item = json.loads((Path(self.store.path) / 'work.json').read_text())['tmp']
        token = Path(item['path']) / TOKEN
        self.assertEqual(A.TMP_TOKEN, TOKEN)
        self.assertEqual(token.read_text(), item['generation'] + '\n')
        self.assertRegex(item['generation'], r'^[0-9a-f]{32}$')
        self.assertEqual(token.stat().st_mode & 0o7777, 0o600)
        self.assertEqual(token.stat().st_uid, os.geteuid())

    def test_a_run_whose_record_has_no_generation_token_is_refused_at_a_launch_and_still_cleaned(self):
        self.configure()
        self.prepare('--role', 'review')
        path = Path(self.store.path) / 'work.json'
        work = json.loads(path.read_text())
        del work['tmp']['generation']
        path.write_text(json.dumps(work))
        for args in ((), ('--dry-run',)):
            out = self.cmd('local', 'run', self.run, *args, code=2)
            self.assertIn('has no generation token', out)
            self.assertIn('re-prepare', out)
        self.assertFalse((self.run / 'dispatch.json').exists())
        self.cmd('local', 'clean', self.run, '--discard')
        self.assertFalse(self.run.exists())

    def test_a_new_directory_that_has_the_recorded_inode_is_refused_for_its_generation(self):
        self.refused_generation(None, 'no usable generation token')
        self.refused_generation('0' * 32 + '\n', 'is not the generation prepare made')

    def test_the_generation_token_must_be_a_plain_private_file_of_the_lead_and_never_stops_the_lead(self):
        def link(tmp, right):
            real = self.root / 'token-elsewhere'
            real.write_text(right + '\n')
            real.chmod(0o600)
            (tmp / TOKEN).symlink_to(real)                            # the right token, reached through a link
        def pipe(tmp, right):
            os.mkfifo(tmp / TOKEN, 0o600)                             # a writer would never come
        def open_mode(tmp, right):
            (tmp / TOKEN).write_text(right + '\n')
            (tmp / TOKEN).chmod(0o644)
        def second_name(tmp, right):
            (tmp / TOKEN).write_text(right + '\n')
            (tmp / TOKEN).chmod(0o600)
            os.link(tmp / TOKEN, tmp / 'other-name')
        for how in (link, pipe, open_mode, second_name):
            with self.subTest(how=how.__name__):
                self.refused_generation(how, 'no usable generation token')

    def test_the_signin_refresh_makes_no_scratch_in_a_tmp_that_is_not_the_prepared_directory(self):
        self.configure()
        self.prepare('--role', 'review')
        plan = R.build(str(self.run), 'demo', 'cmdone', 'read-only', None, None, None, None, [])
        tmp = Path(plan['env']['TMPDIR'])
        away = tmp.with_name(tmp.name + '.away')
        tmp.rename(away)
        tmp.symlink_to(away, target_is_directory=True)        # a link to a directory: it is one, and writable, but it is not what prepare made
        src = self.root / 'signin' / 'auth.json'
        src.parent.mkdir()
        src.write_text('{}')
        home = {'run': str(self.run), 'runtime': 'cmdone', 'private': {'auth.json': {'refresh': {'argv': ['qfakeone'], 'prompt': 'ok', 'timeout_seconds': 5}}},
                'from': {'auth.json': str(src)}, 'refresh_tried': set(), 'locked': {str(src.parent / R.LOCK_NAME)}}
        with mock.patch.object(R, 'load_copy', return_value=(b'{}', 0)), mock.patch.object(R, 'digest_of', return_value='x'), \
                mock.patch.object(R.tempfile, 'mkdtemp', side_effect=AssertionError('a scratch directory was made')):
            with self.assertRaisesRegex(R.Stop, 'a link now'):
                R.refresh_signin(home, 'auth.json', str(src), plan, None, b'{}', 0, 100)
        self.assertEqual(os.listdir(away), [TOKEN])           # nothing was written through the link

    def test_interrupted_cleanup_retains_evidence_then_public_again_recovers(self):
        self.configure()
        self.pack('fixture')
        self.prepare('--role', 'review')
        plan = R.build(str(self.run), 'demo', 'cmdone', 'read-only', None, None, None, None, [])
        original = MS.remove_staged
        def interrupted(*args):
            original(*args)
            raise SystemExit('injected interruption after deletion')
        with attempt(self.run) as pending:
            with mock.patch.object(MS, 'remove_staged', side_effect=interrupted), self.assertRaises(SystemExit):
                R.run_it(plan, str(self.run), pending)
        owner = Path(self.store.path) / MS.DELIVERY_RECORD
        self.assertTrue(owner.exists())
        before = owner.read_bytes()
        self.cmd('local', 'run', self.run, '--dry-run')
        self.assertEqual(before, owner.read_bytes())
        self.cmd('local', 'run', self.run, '--again')
        self.assertFalse(owner.exists())

    def test_population_and_publish_swaps_never_write_foreign_delivery(self):
        self.configure()
        self.pack('fixture')
        for when in ('copy', 'publish', 'parent', 'empty-before-publish'):
            with self.subTest(when=when):
                self.prepare('--role', 'review')
                home = self.run / 'home/.fake'
                home.mkdir(parents=True)
                target = home / 'skills'
                def foreign():
                    if target.exists():
                        target.rename(home / 'owned-moved')
                    target.mkdir(mode=0o700)
                    if when != 'empty-before-publish':
                        (target / 'sentinel').write_text('foreign')
                put, move = MS.put_tree, MS.move_new
                def copy(fd, files, dirs):
                    self.assertIs(type(fd), int)
                    if when == 'parent':
                        home.rename(home.with_name('parent-moved'))
                        home.mkdir(mode=0o700)
                    foreign()
                    put(fd, files, dirs)
                def publish(source, name, destination, new):
                    if name == MS.DELIVERY_STAGE:
                        if when == 'empty-before-publish':
                            foreign()
                        move(source, name, destination, new)
                        if when == 'publish':
                            foreign()
                    else:
                        move(source, name, destination, new)
                with attempt(self.run) as pending:
                    self.store.begin(pending['pending'], pending['refs'].encode())
                    try:
                        with mock.patch.object(MS, 'put_tree', side_effect=copy if when in ('copy', 'parent') else put), \
                                mock.patch.object(MS, 'move_new', side_effect=publish):
                            with self.assertRaisesRegex(MS.Invalid, 'foreign|replaced'):
                                MS.deliver(self.store, self.store.show()['prepared'])
                    finally:
                        self.store.end('not-started')
                self.assertTrue(target.is_dir())
                self.assertFalse((target / 'fixture').exists())
                if when != 'empty-before-publish':
                    self.assertEqual((target / 'sentinel').read_text(), 'foreign')
                self.assertTrue((Path(self.store.path) / MS.DELIVERY_RECORD).exists())
                self.assertFalse((self.run / 'out/transcript').exists())

    def test_partial_creation_copy_and_publication_recover_after_native_begin(self):
        self.configure()
        self.pack('fixture')
        for point in ('intent', 'mkdir', 'identity', 'copy', 'publish'):
            with self.subTest(point=point):
                self.prepare('--role', 'review')
                (self.run / 'home/.fake').mkdir(parents=True)
                if point in ('intent', 'identity'):
                    original = A.atomic
                    def crash(fd, name, data):
                        original(fd, name, data)
                        if name == MS.DELIVERY_RECORD and json.loads(data)['phase'] == ('allocating' if point == 'intent' else 'ready'):
                            raise SystemExit('injected crash at ' + point)
                    patch = mock.patch.object(A, 'atomic', side_effect=crash)
                elif point == 'mkdir':
                    original = os.mkdir
                    def crash(name, *args, **kwargs):
                        original(name, *args, **kwargs)
                        if name == MS.DELIVERY_STAGE:
                            raise SystemExit('injected crash after private mkdir')
                    patch = mock.patch.object(os, 'mkdir', side_effect=crash)
                elif point == 'copy':
                    original = MS.put_tree
                    def crash(root, files, dirs):
                        original(root, {}, dirs)
                        raise SystemExit('injected crash during copy')
                    patch = mock.patch.object(MS, 'put_tree', side_effect=crash)
                else:
                    original = MS.move_new
                    def crash(*args):
                        original(*args)
                        raise SystemExit('injected crash after publication')
                    patch = mock.patch.object(MS, 'move_new', side_effect=crash)
                with attempt(self.run) as pending:
                    self.store.begin(pending['pending'], pending['refs'].encode())
                    try:
                        with patch, self.assertRaises(SystemExit):
                            MS.deliver(self.store, self.store.show()['prepared'])
                    finally:
                        # This fixture knows no Popen occurred. A killed runner
                        # with unknown spawn membership must still refuse.
                        self.store.end('not-started')
                owner = Path(self.store.path) / MS.DELIVERY_RECORD
                before = owner.read_bytes()
                self.cmd('local', 'run', self.run, '--dry-run')
                self.assertEqual(before, owner.read_bytes())
                self.cmd('local', 'run', self.run, '--again')
                self.assertFalse(owner.exists())

    def test_killed_runner_cleanup_is_recovered_by_public_again(self):
        self.configure()
        self.pack('fixture')
        self.prepare('--role', 'review')
        shim = self.bin / 'python3'
        shim.write_text('#!' + sys.executable + '\nimport os,sys,signal\n'
            'if len(sys.argv)>2 and sys.argv[1]=="-I" and sys.argv[2].endswith("/local_run.py"):\n'
            ' sys.path.insert(0,os.path.dirname(sys.argv[2])); import local_run as R; import member_skills as M\n'
            ' sys.path.insert(0,' + repr(str(ROOT / 'tests')) + '); from attempt_fixture import as_run; as_run(R.PR)\n'   # the runner is this shim, not lib/local_run.py
            ' original=M.remove_staged\n'
            ' def killed(*args):\n'
            '  original(*args); os.kill(os.getpid(),signal.SIGKILL)\n'
            ' M.remove_staged=killed; sys.exit(R.main(sys.argv[3:]))\n'
            'os.execv(sys.executable,[sys.executable]+sys.argv[1:])\n')
        shim.chmod(0o755)
        try:
            result = subprocess.run([str(ROOT / 'bin/qargi'), 'local', 'run', str(self.run)],
                env=self.env, cwd=self.repo, text=True, capture_output=True, timeout=30)
            self.assertIn(result.returncode, (-9, 137), result.stdout + result.stderr)
        finally:
            shim.unlink()
        owner = Path(self.store.path) / MS.DELIVERY_RECORD
        self.assertTrue(owner.exists())
        self.assertFalse((self.run / 'home/.fake/skills').exists())
        before = owner.read_bytes()
        self.cmd('local', 'run', self.run, '--dry-run')
        self.assertEqual(before, owner.read_bytes())
        self.cmd('local', 'run', self.run, '--again')
        self.assertFalse(owner.exists())

    def shown_scratch(self, runtime):
        """A scratch directory for a run of the shipped runtime that its sandbox does not hide from the member (dispatch.hidden_paths: /dev
        for codex, which refuses a read-only run there). The test's root lies under TMPDIR, which may be such a place (a tmpfs under /dev); then a
        directory under the test's HOME, when that is not hidden either; else the test is skipped, saying why."""
        with open(ROOT / 'lib/providers' / (runtime + '.json'), encoding='utf-8') as f:
            disp = json.load(f)['dispatch']
        if P.hidden_prefix_of(disp, str(self.root)) is None:
            return self.root
        home = os.environ['HOME']
        hidden = P.hidden_prefix_of(disp, home)
        if hidden is not None:
            self.skipTest('the sandbox of %s hides %s, and both the scratch %s (under TMPDIR) and HOME %s lie there: no place to prepare '
                          'its run; run the test with TMPDIR elsewhere' % (runtime, hidden, self.root, home))
        scratch = Path(tempfile.mkdtemp(prefix='scratch.', dir=home))
        self.addCleanup(shutil.rmtree, scratch, True)
        return scratch

    def test_shipped_codex_skills_auth_refresh_and_in_home_config(self):
        self.configure('codex')
        self.pack('fixture')
        self.root = self.shown_scratch('codex')                 # prepare() makes the run under self.root (--scratch)
        user_home = self.root / 'user-home'
        auth = user_home / '.codex-members/auth.json'          # the members' sign-in the shipped definition copies, never ~/.codex
        auth.parent.mkdir(parents=True)
        fixture = signin()                                     # dummy tokens: a JWT-shaped access token that lives ten days
        auth.write_text(fixture)
        auth.chmod(0o600)
        (auth.parent / 'config.toml').write_text('unrelated_user_setting = true\n')
        self.env['HOME'] = str(user_home)
        fake = self.bin / 'codex'
        fake.write_text('#!/usr/bin/env python3\nimport json,os,sys,tomllib\nfrom pathlib import Path\n'
            'home=Path(os.environ["CODEX_HOME"]); auth=home/"auth.json"\n'
            'assert not auth.is_symlink() and json.loads(auth.read_text())["tokens"]["refresh_token"]=="qargi-no-refresh"\n'
            'config=tomllib.loads((home/"config.toml").read_text())\n'
            'assert config["approval_policy"]=="never" and config["web_search"]=="disabled"\n'
            'assert "unrelated_user_setting" not in config\n'
            'skills=sorted(str(p.relative_to(home/"skills")) for p in (home/"skills").rglob("*") if p.is_file())\n'
            'auth.unlink(); auth.write_text("harmless refreshed fixture\\n")\n'
            'scans=[line for line in sys.stdin.read().splitlines() if line.startswith("SECRET_SCAN=")]\n'
            'assert len(scans)==1, "expected exactly one SECRET_SCAN= line in stdin"\n'
            'report="DONE\\n# Findings\\nNone.\\n# Checked\\n"+scans[0]+"\\nverdict: accept\\n"\n'
            'Path(sys.argv[sys.argv.index("-o")+1]).write_text(report)\n'
            'print(json.dumps({"skills":skills,"auth_copy":True,"config_in_home":True}))\n')
        fake.chmod(0o755)
        self.pin('codex', 'codex')               # a run of codex starts the owner's pin, never the codex further down PATH
        self.save_answers()
        self.prepare('--role', 'review')
        self.cmd('local', 'run', self.run)
        observed = self.transcript()
        self.assertEqual(observed['skills'], ['fixture/SKILL.md', 'fixture/reference.txt'])
        self.assertTrue(observed['auth_copy'] and observed['config_in_home'])
        home = self.run / 'home/.codex'
        self.assertFalse((home / 'skills').exists() or (home / 'auth.json').exists())
        self.assertFalse((home / 'auth.json.from-run').exists())       # a private copy the member rewrote goes with the run: nothing is kept, nothing written back
        self.assertEqual(auth.read_text(), fixture)
        self.assertTrue((home / 'config.toml').is_file())
        self.cmd('local', 'verify', self.run)

    def test_legacy_no_request_opt_in_refuses_before_launch(self):
        self.configure()
        self.prepare('--role', 'review')
        from types import SimpleNamespace
        legacy = SimpleNamespace(registry=lambda: {'lifecycle': 1}, show=lambda: {'prepared': {'identity': 'a' * 32}})
        with mock.patch.object(R.A, 'Store', return_value=legacy), mock.patch.object(R, 'launch_tmp', return_value=str(self.run / 'tmp')):
            with self.assertRaisesRegex(MS.Invalid, 'enabled request has no snapshot; re-prepare'):
                R.build(str(self.run), 'demo', 'cmdone', 'read-only', None, None, None, None, [])

    def test_last_prelaunch_check_refuses_replacement_without_starting_member(self):
        self.configure()
        self.pack('fixture')
        self.prepare('--role', 'review')
        plan = R.build(str(self.run), 'demo', 'cmdone', 'read-only', None, None, None, None, [])
        deliver = MS.deliver
        def replaced(*args):
            deliver(*args)
            home = self.run / 'home/.fake'
            (home / 'skills').rename(home / 'owned-moved')
            (home / 'skills').mkdir()
            (home / 'skills/sentinel').write_text('foreign')
        with attempt(self.run) as pending:
            with mock.patch.object(MS, 'deliver', side_effect=replaced):
                self.assertEqual(R.run_it(plan, str(self.run), pending), 2)
        self.assertIsNone(self.store.show()['attempts'][-1]['dispatch']['member'])
        dispatch = json.loads((self.run / 'dispatch.json').read_text())
        self.assertEqual(dispatch['outcome'], 'refused')
        self.assertIn('replaced', dispatch['error'])
        self.assertNotEqual(dispatch['error'], 'unexpected runner error')
        self.assertEqual((self.run / 'home/.fake/skills/sentinel').read_text(), 'foreign')

    def test_parallel_runs_and_concurrent_attempt_lock(self):
        self.configure()
        self.pack('fixture')
        self.prepare('--role', 'review')
        first = self.run
        self.prepare('--role', 'review')
        second = self.run
        children = []
        try:
            for run in (first, second):
                (run / 'hold').touch()
                children.append(subprocess.Popen([str(ROOT / 'bin/qargi'), 'local', 'run', str(run)],
                    env=self.env, cwd=self.repo, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT))
            deadline = time.monotonic() + 15
            while not all((r / 'ready').exists() for r in (first, second)):
                self.assertLess(time.monotonic(), deadline, 'fake runtimes did not start')
                time.sleep(.02)
            self.assertTrue(all((r / 'home/.fake/skills/fixture/SKILL.md').exists() for r in (first, second)))
            busy = subprocess.run([str(ROOT / 'bin/qargi'), 'local', 'run', str(first), '--again'], env=self.env,
                                  cwd=self.repo, capture_output=True, text=True, timeout=10)
            self.assertNotEqual(busy.returncode, 0)
            self.assertIn('busy', busy.stdout + busy.stderr)
            for run in (first, second): (run / 'release').touch()
            for child in children:
                output, _ = child.communicate(timeout=15)
                self.assertEqual(child.returncode, 0, output)
            self.assertTrue(all(not (r / 'home/.fake/skills').exists() for r in (first, second)))
        finally:
            for child in children:
                if child.poll() is None: child.kill()
                child.communicate(timeout=10)

    def test_nested_destination_private_modes_and_saved_copy_integrity(self):
        self.configure()
        doc = self.definitions['cmdone']
        doc['dispatch']['home'].update(dir='.fake/nested', skills_dir='managed/skills')
        self.install('cmdone', doc)
        exe = self.bin / doc['dispatch']['argv'][0]
        exe.write_text(exe.read_text().replace('home/"skills"', 'home/"managed/skills"'))
        self.pack('fixture')
        self.prepare('--role', 'review')
        self.cmd('local', 'run', self.run)
        self.assertIn('fixture/reference.txt', self.transcript())
        self.assertFalse((self.run / 'home/.fake/nested/managed').exists())
        self.cmd('local', 'verify', self.run)
        saved = self.state / 'runs' / self.run.name
        (saved / 'skills/fixture/reference.txt').write_text('changed saved evidence')
        self.cmd('local', 'verify', '--saved', self.run.name, code=3)
        body = Path(self.store.path) / 'skills/fixture/reference.txt'
        body.chmod(0o644)
        self.assertIn('mode changed', self.cmd('local', 'run', self.run, '--dry-run', code=2))


class NestedSkillFile(unittest.TestCase):
    """One SKILL.md per skill pack, at its top folder: a client lists one below it as a skill no qargi list names. The one rule
    (packs_check.nested_skill_md) refuses it at import, seal, check and the render, as MemberSkills shows for the member snapshot; a pack with a
    SKILL.md only at its top passes each of them. Scratch conf and state; offline."""

    NESTED = ('inner/SKILL.md', 'a/b/skill.md', 'c/Skill.MD')

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='nested.'))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.conf, self.state = self.tmp / 'conf', self.tmp / 'state'
        (self.conf / 'projects').mkdir(parents=True)
        self.state.mkdir()
        self.env = dict(os.environ, QARGI_CONF=str(self.conf), QARGI_STATE=str(self.state))
        doc = {'schema': 1, 'project': 'alpha', 'repo': {'url': 'https://github.com/example/x', 'path': '', 'long_lived': ['main']},
               'roles': {'build': {'base': '@dispatcher', 'push': {'mode': 'none'}, 'model': 'claude-sonnet-5-5', 'effort': 'high', 'apt': [], 'skills': []}},
               'models': {'provider': 'claude-code'}, 'memory': {'memory_store': '', 'reference_store': ''}, 'budget_cents': 500}
        (self.conf / 'projects/alpha.json').write_text(json.dumps(doc))

    def qargi(self, *args, code=0):
        p = subprocess.run([str(ROOT / 'bin/qargi'), *map(str, args)], env=self.env, cwd=str(self.tmp), capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        return p.stdout + p.stderr

    def source(self, name, nested=()):
        d = self.tmp / 'src' / name
        d.mkdir(parents=True)
        (d / 'SKILL.md').write_text('---\nname: %s\ndescription: Use when testing where a skill file may lie.\n---\nBody.\n' % name)
        (d / 'ref').mkdir()
        (d / 'ref/notes.md').write_text('support\n')
        for rel in nested:
            (d / rel).parent.mkdir(parents=True, exist_ok=True)
            (d / rel).write_text('---\nname: hidden\ndescription: A skill no list names.\n---\nHidden.\n')
        return d

    def library(self, name, nested=()):
        """A pack in the library whose approval covers its content and that is linked to the project: one approved before the rule."""
        d = self.conf / 'packs/skills' / name
        shutil.copytree(self.source(name, nested), d)
        (d / '.pack.json').write_text(json.dumps({'kind': 'skill', 'source': 'created', 'compatible_providers': ['any']}))
        rec = json.loads((d / '.pack.json').read_text())
        rec['sha256'] = C.content_hash(str(d))
        (d / '.pack.json').write_text(json.dumps(rec))
        links = self.conf / 'packs/links.json'
        doc = json.loads(links.read_text()) if links.exists() else {'links': []}
        doc['links'].append({'pack': 'skill:' + name, 'scope': 'project', 'project': 'alpha', 'role': None})
        links.write_text(json.dumps(doc))
        return d

    def refused(self, out, verb, name):
        self.assertIn('qargi-refusal/1 ', out)
        self.assertIn('"code":"skill-md-nested"', out)
        self.assertIn('qargi: refused [skill-md-nested] %s: skill pack %s holds a SKILL.md below its top folder: ' % (verb, name), out)
        self.assertNotIn('plan token', out)
        for rel in self.NESTED:                       # the review's lines name each path, relative to the pack
            self.assertIn('FAIL: [skill-md-nested] %s: ' % rel, out)

    def test_the_rule_matches_the_file_name_as_the_runtimes_name_it_in_any_case_below_the_top(self):
        for f in sorted((ROOT / 'lib/providers').glob('*.json')):
            entry = ((json.loads(f.read_text()).get('resources') or {}).get('skills') or {}).get('entry')
            if entry is not None:
                self.assertEqual(entry, C.SKILL_ENTRY, f.name)
        rels = ['SKILL.md', 'ref/notes.md', 'a/SKILL.md', 'b/skill.md', 'c/d/Skill.Md', 'skill.md', 'SKILL.md.txt', 'e/SKILL.mdx', 'f/my-SKILL.md']
        self.assertEqual(C.nested_skill_md(rels), ['a/SKILL.md', 'b/skill.md', 'c/d/Skill.Md', 'skill.md'])
        self.assertEqual(C.nested_skill_md([r.encode() for r in rels]), C.nested_skill_md(rels))
        self.assertEqual(C.nested_skill_md(['SKILL.md', 'ref/notes.md']), [])
        self.assertEqual(C.nested_skill_text(['a,b/SKILL.md', 'c\nd/SKILL.md']), 'a%2Cb/SKILL.md,c\\nd/SKILL.md')
        top = self.source('top')
        self.assertEqual(C.nested_skill_md_at(str(top)), [])
        self.assertEqual(C.nested_skill_md_at(str(self.source('deep', self.NESTED))), sorted(self.NESTED, key=str.encode))
        (top / 'dir.md').mkdir()
        (top / 'ref/SKILL.md').mkdir()                # a directory of that name is no file a client opens
        self.assertEqual(C.nested_skill_md_at(str(top)), [])

    def test_import_refuses_it_and_stores_nothing(self):
        out = self.qargi('skill', 'import', self.source('nest', self.NESTED), '--compatible', 'any', code=1)
        self.refused(out, 'skill import', 'nest')
        self.assertFalse((self.conf / 'packs/skills/nest').exists())
        out = self.qargi('skill', 'import', self.source('top'), '--compatible', 'any')
        self.assertIn('plan token', out)
        self.assertNotIn('skill-md-nested', out)

    def test_seal_refuses_a_stored_pack_that_holds_one(self):
        self.library('top')
        self.assertIn('plan token', self.qargi('skill', 'seal', 'top'))
        d = self.library('nest')
        for rel in self.NESTED:
            (d / rel).parent.mkdir(parents=True, exist_ok=True)
            (d / rel).write_text('---\nname: hidden\ndescription: Added after the approval.\n---\n')
        self.refused(self.qargi('skill', 'seal', 'nest', code=1), 'skill seal', 'nest')

    def test_check_reports_each_path_of_an_approved_pack(self):
        self.library('top')
        self.library('nest', self.NESTED)
        out = self.qargi('skill', 'check', 'alpha', 'build', code=1)
        self.assertIn('ok   skill:top\n', out)
        self.assertNotIn('ok   skill:nest', out)
        for rel in self.NESTED:
            self.assertIn('skill:nest: FAIL: [skill-md-nested] %s: a skill pack holds one SKILL.md, at its top folder' % rel, out)
        self.assertNotIn('skill:top: FAIL', out)

    def test_the_render_refuses_it_and_writes_nothing(self):
        self.library('top')
        out = self.qargi('packs', 'apply', '--target', 'claude-code', 'alpha')
        token = out.split('plan token: ')[1].split()[0]
        self.qargi('packs', 'apply', '--target', 'claude-code', 'alpha', '--plan', token, '--approved', 'fixture')
        live = self.state / 'render/alpha/claude-code'
        rendered = sorted(str(f.relative_to(live)) for f in live.rglob('*'))
        self.library('nest', self.NESTED)
        out = self.qargi('packs', 'apply', '--target', 'claude-code', 'alpha', code=1)
        self.assertIn('qargi: refused [skill-md-nested] packs apply: skill pack nest holds a SKILL.md below its top folder: a/b/skill.md, c/Skill.MD, inner/SKILL.md', out)
        self.assertNotIn('plan token', out)
        self.assertEqual(sorted(str(f.relative_to(live)) for f in live.rglob('*')), rendered, 'the render is unchanged')
        out = self.qargi('packs', 'check', '--target', 'claude-code', 'alpha', code=1)
        self.assertIn('skill:nest: [skill-md-nested] holds a SKILL.md below its top folder (a/b/skill.md, c/Skill.MD, inner/SKILL.md)', out)


class FrontMatterNames(unittest.TestCase):
    """The name: values member_skills reads from a checkout's SKILL.md, and whether its front matter is in the plain subset the reader reads whole:
    outside it the checkout's list is not complete, which refuses a selection beside it."""

    def test_plain_forms_of_the_name_key_and_value(self):
        for body, names in (
                (b'---\nname: plain\ndescription: x\n---\n', ['plain']),
                (b'\xef\xbb\xbf---\nname: marked\n---\n', ['marked']),
                (b'---\r\n"name": quoted-key\r\n---\r\n', ['quoted-key']),
                (b"---\n'name': 'single'\n---\n", ['single']),
                (b'---\nname: "a \'quoted\' name" # a comment\n---\n', ["a 'quoted' name"]),
                (b'---\nname   : spaced # a comment\n---\n', ['spaced']),
                (b'---\nmetadata:\n  name: inner\nname: outer\n---\n', ['outer']),
                (b'---\ndescription: >\n  folded\n  text\nallowed-tools: [Read, Grep]\nname: after-a-fold\n---\n', ['after-a-fold']),
                (b'---\ndescription: one\n  two\n# a comment\nname: after-a-comment\n---\n', ['after-a-comment']),
                (b'---\nname: one\nname: two\n---\n', ['one', 'two']),
                (b'---\nname:\n---\n', []),
                (b'---\n# name: commented\n---\n', []),
                (b'no front matter\nname: body\n', []),
                (b'---\n---\nname: after\n', []),
                (b'\n\n---\nname: after-blank-lines\n---\n', ['after-blank-lines']),
                # common, harmless front matter the subset accepts: a list at the margin under a key other than name, a closing line with
                # spaces after it, a key with a space in it; a name beside each is still read
                (b'---\nallowed-tools:\n- Read\n-\n- Grep\nname: after-a-list\n---\n', ['after-a-list']),
                (b'---\nname: before-a-list\nallowed-tools:\n- Read\n---\n', ['before-a-list']),
                (b'---\nname: closed\n---  \nBody.\n', ['closed']),
                (b'---\nname: closed-with-a-tab\n---\t\nBody.\nA line about a name that is not a key.\n', ['closed-with-a-tab']),
                (b'---\nmy key: a value\nname: after-a-spaced-key\n---\n', ['after-a-spaced-key']),
                (b'---\nname: before a spaced key\nmy other key: x\n---\n', ['before a spaced key'])):
            with self.subTest(body=body):
                self.assertEqual(MS._front_names(body), (names, True))

    def test_front_matter_outside_the_plain_subset_fails_closed(self):
        # each form of NOT_PLAIN gives the name fixture to a full YAML reader; the reader does not read it, it says the front matter is not plain
        for case, text in NOT_PLAIN.items():
            with self.subTest(case):
                self.assertEqual(MS._front_names(text.encode()), ([], False))
        for body in (b'---\n"name\\x00": x\n---\n',                         # an escape in a key, even one that is not name
                     b"---\n'na''me': x\n---\n",                             # a doubled quote
                     b"---\nname: 'it''s'\n---\n",
                     b'---\nx: &b {name: fixture}\n<<: *b\n---\n',           # an anchor on any value, a merge of it
                     b'---\nx: fixture\nname: *a\n---\n',
                     b'---\nname: |\n  literal\n---\n',
                     b'---\nname:\n  next-line\n---\n',
                     b'---\nname: a: b\n---\n',                               # a plain value a colon would make a mapping
                     b'---\nname: "unclosed\n---\n',
                     b'---\n\tname: tab\n---\n',
                     b'---\n- name: listed\n---\n',
                     b'---\n...\nname: after-the-end\n---\n',
                     b'---\n  ---\nname: x\n---\n',                            # a client that closes only on --- at the margin reads on
                     b'----\nname: x\n----\n',
                     b'--- {name: fixture}\n---\n'):
            with self.subTest(body=body):
                self.assertFalse(MS._front_names(body)[1])
        # the names read before the front matter left the subset are kept; the closing line is exactly ---
        self.assertEqual(MS._front_names(b'---\nname: first\n--- \nname: second\n---\n'), (['first'], False))
        # a name that a plain subset form could hide is found or the front matter fails closed: a list at the margin under name (its value),
        # a name after a closing line with spaces (a client that closes only on an exact --- reads it, in any form), a name after a list or a key with a space
        self.assertEqual(MS._front_names(b'---\nname:\n- fixture\n---\n'), ([], False))
        self.assertEqual(MS._front_names(b'---\nallowed-tools:\n- Read\nname: fixture\n---\n'), (['fixture'], True))
        self.assertEqual(MS._front_names(b'---\nmy key: x\nname: fixture\n---\n'), (['fixture'], True))
        for body in (b'---\nx: y\n--- \n"name": fixture\n---\n',
                     b'---\nx: y\n--- \n"n\\x61me": fixture\n---\n',
                     b'---\nx: y\n---\t\n&k name: fixture\n',
                     b'---\nx: y\n---  \nname : fixture\n'):
            with self.subTest(body=body):
                self.assertFalse(MS._front_names(body)[1])
        self.assertEqual(MS._front_names(b'---\nx: y\n--- \nname: fixture\n---\nname: later\n'), ([], False))

    def test_the_reason_names_the_skill_whose_front_matter_is_not_plain(self):
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary)
            git = lambda *a: subprocess.run(['git', '-C', str(repo), *a], check=True, capture_output=True, text=True).stdout  # noqa: E731
            git('init', '-q')
            for path, text in (('.agents/skills/ok/SKILL.md', '---\nname: ok\n---\n'),
                               ('.agents/skills/odd/SKILL.md', NOT_PLAIN['a merge key']),
                               ('.agents/skills/twin/SKILL.md', NOT_PLAIN['a merge key'])):
                (repo / path).parent.mkdir(parents=True, exist_ok=True)
                (repo / path).write_text(text)
            git('add', '-A')
            git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'checkout')
            sha = git('rev-parse', 'HEAD').strip()
            self.assertEqual(MS.checkout_skills(str(repo), sha),
                             (['odd', 'ok', 'twin'], '.agents/skills/odd/SKILL.md has front matter outside the plain subset'))
            self.assertEqual(MS.prepared(None, str(repo), sha)['checkout'],
                             ['.agents/skills: not all listed (.agents/skills/odd/SKILL.md has front matter outside the plain subset)',
                              'odd', 'ok', 'twin'])

    def test_a_listed_name_is_one_line_without_a_separator_or_a_slash(self):
        self.assertEqual(MS._listed(' a,b/c\x00 '), 'a?b?c?')
        self.assertIsNone(MS._listed('   '))
        self.assertIsNone(MS._listed('n' * 256))
        note = MS._unlisted_note('x,\n' + 'y' * 300)
        self.assertTrue(note.startswith('.agents/skills: not all listed (x??'))
        self.assertLessEqual(len(note.encode()), 255)


class OwnAnswersInAMemberRun(unittest.TestCase):
    """gated_answers.store() itself refuses the owner's own answers in a member run, whatever the guard lets through: packs.member_skills and
    models.reads_ack with every path under it, before the path is checked or a project read."""

    def test_reads_ack_and_member_skills_are_refused_in_a_member_run(self):
        import gated_answers as G
        ack = {'by': 'owner', 'at': '2026-12-01T00:00:00Z'}
        with tempfile.TemporaryDirectory() as conf:
            paths = ('models.reads_ack.local.codex', 'models.reads_ack.local', 'models.reads_ack', 'models.reads_ack.cloud.codex',
                     'packs.member_skills', 'packs.member_skills.x')
            with mock.patch.dict(os.environ, QARGI_MEMBER_RUN='fixture'):
                for path in paths:
                    with self.subTest(path=path):
                        own = '.'.join(path.split('.')[:2])
                        with self.assertRaisesRegex(G.Refused, r'^%s is not stored in a member run$' % re.escape(own)):
                            G.store('demo', path, ack, conf=conf)
            # outside a member run the same store goes on to the project, which this conf does not have; a near name is not under the key
            with mock.patch('marshal_refs.in_member_run', return_value=False):
                with self.assertRaisesRegex(G.Refused, 'no readable stored answers'):
                    G.store('demo', 'models.reads_ack.local.codex', ack, conf=conf)
            with mock.patch.dict(os.environ, QARGI_MEMBER_RUN='fixture'):
                with self.assertRaisesRegex(G.Refused, r'^models\.reads_acks is not stored here'):
                    G.store('demo', 'models.reads_acks', ack, conf=conf)


if __name__ == '__main__':
    unittest.main()
