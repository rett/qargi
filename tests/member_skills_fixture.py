"""Disposable descriptor/phase fixtures; no provider or live lifecycle state."""
import os
from pathlib import Path
from types import SimpleNamespace

import attempts as A


class DeliveryFixture:
    def __init__(self, root):
        root = Path(root)
        self.run, self.private = root / 'run', root / 'private'
        self.private.mkdir(mode=0o700)
        self.parent = self.run / 'home/.fake'
        self.parent.mkdir(parents=True, mode=0o700)
        self.delivery = self.parent / 'skills'
        self.record = self.private / 'skills-delivery.json'
        self.dispatch = dict(member=None, runner=dict(pid=os.getpid(), token=A.process(os.getpid())['token']), ended=None)
        self.store = SimpleNamespace(run=str(self.run), path=str(self.private),
            require_lock=lambda: None,
            show=lambda: dict(prepared=dict(identity='a' * 32), attempts=[dict(dispatch=self.dispatch)]),
            _owned_dispatch=lambda record: record['attempts'][-1]['dispatch'])

    def existing(self):
        self.delivery.mkdir(mode=0o700)
        (self.delivery / 'original').write_text('owned')
        self.record.write_bytes(A.encode(dict(path=str(self.delivery), parent=self.identity(self.parent),
            private=self.identity(self.private), identity='a' * 32, phase='published', inode=self.identity(self.delivery))))
        self.record.chmod(0o600)

    @staticmethod
    def identity(path):
        st = path.stat()
        return [st.st_dev, st.st_ino]

    def swap_root(self):
        self.delivery.rename(self.parent / 'owned-moved')
        self.delivery.mkdir(mode=0o700)
        (self.delivery / 'sentinel').write_text('foreign')

    def swap_parent(self):
        self.parent.rename(self.parent.with_name('parent-moved'))
        self.parent.mkdir(mode=0o700)
        self.delivery.mkdir(mode=0o700)
        (self.delivery / 'sentinel').write_text('foreign')


# The mixed project of a run's selection: a command runtime (cmdone, of the family fixturefam) and an in-session one (claude-code), each the
# project's own runtime and the extra one in turn, with five linked packs. A run selects by the runtime it is on, never the project's own.
MIXED_PACKS = {'for-command': ['cmdone'], 'for-session': ['claude-code'], 'for-family': ['fixturefam'], 'for-any': ['any'],
               'switched-off': ['any']}
MIXED_WANT = {'cmdone': {'for-command', 'for-family', 'for-any'}, 'claude-code': {'for-session', 'for-any'}}
MIXED_OFF = 'switched-off'


def mixed_project(case, own, extra):
    """Configure CASE (a MemberSkills test) as the mixed project with OWN as its own runtime and EXTRA as its extra one; the packs are made
    once and their links stay."""
    case.definitions['cmdone']['family'] = 'fixturefam'
    case.configure(own)
    for name, declared in MIXED_PACKS.items():
        if not (case.conf / 'packs/skills' / name).exists():
            case.pack(name, compatible=declared)
    case.answers['models']['extra_runtimes'] = {'local': [extra]}
    case.answers['roles']['review']['packs_off'] = ['skill:' + MIXED_OFF]
    case.save_answers()
