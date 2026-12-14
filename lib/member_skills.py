#!/usr/bin/env python3
"""Opt-in managed member skills. Canonical links select; private lifecycle bytes deliver.

Limits: 64 skills, 4096 tree entries, 2,000,000 bytes per file, 16 MiB
aggregate (including records), 1 MiB manifest, 16 path components/512 bytes.
The canonical review's tighter per-pack limits still apply. Approval hashes
retain their existing meaning; full SHA256s and normalized modes protect copies.
No provider name, rendered union, RUN mirror or pack prose grants authority.
"""
import hashlib
import contextlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import packs_check as C
import packs_compat
import packs_mcp as M
import packs_render
import paths
import provider as P
import role as R
import linker

MAX_SKILLS = 64
MAX_ENTRIES = 4096
MAX_FILE = 2_000_000
MAX_TOTAL = 16 * 1024 * 1024
MAX_MANIFEST = 1024 * 1024


class Invalid(ValueError):
    """Refuse without changing authority; re-prepare after drift."""


def need(ok, message):
    if not ok:
        raise Invalid("member skills: " + message)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode() + b"\n"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def safe_path(name):
    return (isinstance(name, str) and len(name.encode('utf-8')) <= 512
            and len(name.split('/')) <= 16 and all(
                re.fullmatch(r'[A-Za-z0-9_.-]+', p) and p not in ('.', '..') for p in name.split('/')))


def enabled(project, conf=None):
    doc = P.project_answers(project, conf or paths.conf())
    need(isinstance(doc, dict), "project answers unavailable")
    packs = doc.get('packs')
    if packs is None:
        packs = {}
    need(isinstance(packs, dict), "packs must be an object")
    value = packs.get('member_skills', False)
    need(type(value) is bool, "packs.member_skills must be boolean")
    return value


def destination(comp):
    disp = comp['definition'].get('dispatch') or {}
    need(disp.get('mode') == 'command', "opt-in requires command dispatch; in-session delivery is unsupported")
    home = disp.get('home')
    need(isinstance(home, dict) and 'skills_dir' in home,
         "command runtime needs dispatch.home.skills_dir")
    bad = P.home_problems(home, disp.get('env_pass', [])) + P.run_config_problems(
        disp, comp['definition'].get('resources'))
    need(not bad, '; '.join(bad))
    return 'home/' + home['dir'] + '/' + home['skills_dir']


def collect(root, budget=None, prefix=''):
    """Bounded nofollow reads; reject hardlinks/specials before opening a body."""
    import attempts as A
    fd = A.directory(os.path.abspath(root), private_leaf=False)
    files, dirs = {}, []
    # The caller shares [entries, bytes] across included packs. Check the
    # advertised size before reading, and bound reads by the remaining bytes.
    budget = [0, 0] if budget is None else budget

    def walk(dfd, relative_prefix=''):
        names = os.listdir(dfd)
        need(len(names) <= MAX_ENTRIES, "too many entries")
        for name in sorted(names):
            rel = relative_prefix + name
            budget[0] += 1
            need(budget[0] <= MAX_ENTRIES, 'too many entries')
            need(safe_path(prefix + rel), 'unsafe path: ' + (prefix + rel)[:512])
            st = os.stat(name, dir_fd=dfd, follow_symlinks=False)
            need(st.st_uid == os.geteuid(), "source is not owner-owned")
            if stat.S_ISDIR(st.st_mode):
                dirs.append(rel)
                child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dfd)
                try:
                    need((st.st_dev, st.st_ino) == (os.fstat(child).st_dev, os.fstat(child).st_ino), "directory changed")
                    walk(child, rel + '/')
                finally:
                    os.close(child)
            else:
                need(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_size <= MAX_FILE,
                     "symlink, hardlink, special or oversized file: " + rel)
                need(budget[1] + st.st_size <= MAX_TOTAL, 'aggregate content exceeds 16 MiB')
                child = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd)
                try:
                    now = os.fstat(child)
                    need((now.st_dev, now.st_ino) == (st.st_dev, st.st_ino), "file changed")
                    data = b''
                    limit = min(MAX_FILE, MAX_TOTAL - budget[1])
                    while len(data) <= limit:
                        chunk = os.read(child, min(65536, limit + 1 - len(data)))
                        if not chunk:
                            break
                        data += chunk
                    need(len(data) <= limit and stat.S_ISREG(now.st_mode) and now.st_nlink == 1,
                         'file changed or exceeds bound')
                    after = os.fstat(child)
                    need((after.st_size, after.st_mtime_ns, after.st_ctime_ns) ==
                         (now.st_size, now.st_mtime_ns, now.st_ctime_ns), "file changed while reading")
                finally:
                    os.close(child)
                budget[1] += len(data)
                files[rel] = (data, 0o700 if st.st_mode & 0o111 else 0o600)
    try:
        walk(fd)
    finally:
        os.close(fd)
    return files, dirs


def descriptions(files):
    return [dict(path=p, sha256=sha(data), size=len(data), mode=mode)
            for p, (data, mode) in sorted(files.items())]


def linked(conf, project, role):
    """The skill packs linked to the role (every scope that reaches it, less its packs_off), bounded before any pack is read."""
    entries = M.effective(conf, project, role)
    need(len(entries) <= MAX_ENTRIES, "too many links")
    skills = []
    for entry in entries:
        kind, sep, name = entry.partition(':')
        need(sep and kind in ('skill', 'tool') and M.PACK_NAME.fullmatch(name), "unsupported linked kind/name")
        if kind == 'tool':
            continue
        skills.append(name)
    need(len(skills) <= MAX_SKILLS, 'too many skills')
    return skills


def pack_record(conf, name):
    """(the bytes of the pack's record, the record, its compatible_providers): a bounded nofollow read; a malformed record or declaration refuses."""
    import attempts as A
    fd = A.directory(os.path.join(conf, 'packs', 'skills', name), private_leaf=False)
    try:
        metadata = A.read_at(fd, '.pack.json', MAX_FILE)
    finally:
        os.close(fd)
    try:
        rec = json.loads(metadata)
    except (ValueError, UnicodeError) as e:
        raise Invalid('member skills: malformed pack record') from e
    need(isinstance(rec, dict), 'malformed pack record')
    declared = rec.get('compatible_providers')
    need(packs_compat.problem(declared) is None, "invalid compatibility: " + name)
    return metadata, rec, declared


def compatible(declared, project, runtime):
    """(ok, why): the one compatibility test of a member's selection. The declaration is matched against RUNTIME, the runtime the run is on,
    never the project's own runtime: a run on another runtime than the project's own would otherwise get the packs written for that one
    and lose its own. There is no fallback to the project's answers."""
    need(isinstance(runtime, str) and packs_compat.NAME_RE.fullmatch(runtime), 'the run names no runtime to match packs against')
    return packs_compat.evaluate(declared, None, project, ['local'], runtime=runtime)


def selection(project, role, runtime, comp=None):
    """Read only. Full file identity is compared to the copy that passed review.

    Compatibility uses the same declaration/evaluation rules as C.usable, on
    bounded nofollow metadata, matched against the run's runtime (compatible()).
    Tool packs stay with existing MCP policy.
    """
    conf = paths.conf()
    comp = comp or P.compose(runtime, 'local', project)
    dest = destination(comp)
    skills = linked(conf, project, role)
    links_path = os.path.join(conf, 'packs', 'links.json')
    links = M._load(links_path, 'pack links')['links'] if os.path.exists(links_path) else []
    relevant = [x for x in links if M.reaches(x, project, role)]
    answers = P.project_answers(project, conf)
    off = ((answers.get('roles') or {}).get(role) or {}).get('packs_off', [])
    packs, bodies, dirs, skipped = [], {}, [], []
    budget = [0, 0]
    for name in skills:
        root = os.path.join(conf, 'packs', 'skills', name)
        metadata, rec, declared = pack_record(conf, name)
        ok, reason = compatible(declared, project, runtime)
        if not ok:
            skipped.append(dict(name=name, reason=reason.strip()))
            packs.append(dict(name=name, approved=None, files=[], dirs=[], included=False, compatibility=declared))
            continue
        approval = rec.get('sha256')
        need(isinstance(approval, str) and re.fullmatch(r'[0-9a-f]{16}', approval), "missing/empty content approval [library-unapproved]: " + name)
        budget[0] += 1  # The pack directory is part of the cross-pack inventory.
        need(budget[0] <= MAX_ENTRIES, 'too many entries')
        files, subdirs = collect(root, budget, name + '/')
        need('.pack.json' in files and 'SKILL.md' in files, "missing record or SKILL.md: " + name)
        # the one rule of import, seal, check and the render (packs_check.nested_skill_md): a client would list a SKILL.md below the top
        # folder as a skill no qargi list names, so the snapshot refuses and delivers nothing
        nested = C.nested_skill_md(files)
        need(not nested, "[skill-md-nested] skill pack %s holds a SKILL.md below its top folder: %s; nothing is delivered"
             % (name, ", ".join(C.nested_skill_text(nested).split(','))))
        need(files['.pack.json'][0] == metadata, 'compatibility metadata changed: ' + name)
        packs.append(dict(name=name, approved=approval, files=descriptions(files), dirs=subdirs, included=True, compatibility=declared))
        for p, value in files.items():
            bodies[name + '/' + p] = value
        dirs.extend([name] + [name + '/' + d for d in subdirs])
    home = comp['definition']['dispatch']['home']
    facts = dict(project=project, role=role, runtime=runtime, composition=sha(encode(comp)),
                 delivery_root='home/' + home['dir'] + '/' + home['skills_dir'].split('/')[0],
                 destination=dest, links=sorted(relevant, key=lambda x: encode(x)), exclusions=off,
                 packs=packs, skipped=skipped)
    need(len(encode(facts)) <= MAX_MANIFEST, "manifest exceeds 1 MiB")
    return facts, bodies, dirs


def put_tree(root, files, dirs):
    """Only inside an exclusively created owned tree."""
    import attempts as A
    top = os.dup(root) if type(root) is int else A.directory(root)

    def parent(path):
        need(safe_path(path), 'unsafe copy path')
        fd = os.dup(top)
        try:
            for component in path.split('/')[:-1]:
                child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                os.close(fd)
                fd = child
            return os.dup(fd)
        finally:
            os.close(fd)
    try:
        for d in sorted(dirs, key=lambda p: (p.count('/'), p)):
            fd = parent(d)
            try:
                os.mkdir(d.split('/')[-1], 0o700, dir_fd=fd)
            finally:
                A.sync_dir(fd, 'skill copy')
                os.close(fd)
        for p, (data, mode) in files.items():
            fd = parent(p)
            try:
                child = os.open(p.split('/')[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode, dir_fd=fd)
                with os.fdopen(child, 'wb') as target:
                    target.write(data)
                    target.flush()
                    os.fchmod(target.fileno(), mode)
                    os.fsync(target.fileno())
            finally:
                A.sync_dir(fd, 'skill copy')
                os.close(fd)
    finally:
        os.close(top)


def qualify(root, facts):
    """Review the bounded safe private copy, explicitly require matching approval."""
    for pack in facts['packs']:
        if not pack['included']:
            continue
        p = os.path.join(root, pack['name'])
        need(C.approved_of(p) == pack['approved'] and C.content_hash(p) == pack['approved'],
             "content/approval drift: " + pack['name'])
        need(C.review('skill', p)[1] == 0, "fails review: " + pack['name'])
        import attempts as A
        fd = A.directory(p)
        try:
            body = A.read_at(fd, 'SKILL.md', MAX_FILE)
        finally:
            os.close(fd)
        try:
            packs_render.check_front_matter(pack['name'], body)
        except SystemExit as e:
            raise Invalid('member skills: invalid canonical skill name/front matter') from e


def delivery(project, runtime):
    """Whether to snapshot, and the notice when the opted-in runtime lacks verified support."""
    if not enabled(project) or P.is_extra(runtime, project):
        return False, None
    if P.effective(runtime, 'local', 'skills') not in ('yes', 'partial'):
        return False, 'none (%s: skills claim unverified)' % runtime
    return True, None


def delivered(project, runtime):
    return delivery(project, runtime)[0]


def chosen(facts):
    """[[name, approval hash]] of the packs a selection includes, in its order: what the approval plan, the frozen snapshot, the task block's SKILLS:
    line (the names) and dispatch.json say of a run."""
    return [[p['name'], p['approved']] for p in facts['packs'] if p['included']]


def digest(facts):
    """The digest of a selection over its included names and their approval hashes: prepare hands it to the lifecycle init, whose freeze compares it."""
    return sha(encode(chosen(facts)))


def freeze(store, request, expected=None):
    """Init owns store.path exclusively and removes that tree on any failure. A run on an extra runtime of the project (models.extra_runtimes.local)
    is given no managed skills: they are delivered to the project's own runtime only. EXPECTED is the digest of the selection prepare made and
    wrote the task block's SKILLS: line from (None when it selected none): freeze makes its own selection and refuses one that differs, so the
    line, the snapshot and the run record never name two selections."""
    if not delivered(request['project'], request['runtime']):
        need(expected is None, 'prepare selected managed skills and the lifecycle selects none (the opt-in or the runtime changed between the two reads); re-prepare')
        return None
    facts, files, dirs = selection(request['project'], request['role'], request['runtime'])
    need(expected == digest(facts), 'the selection changed between prepare and the freeze (a link, an exclusion, a compatibility or an approval); re-prepare')
    root = store.path + '/skills'
    os.mkdir(root, 0o700)
    put_tree(root, files, dirs)
    qualify(root, facts)
    manifest = dict(schema=1, facts=facts, files=descriptions(files), dirs=dirs)
    data = encode(manifest)
    need(len(data) <= MAX_MANIFEST, 'manifest exceeds 1 MiB')
    import attempts as A
    fd = A.directory(store.path)
    try:
        A.atomic(fd, 'skills.json', data)
    finally:
        os.close(fd)
    return dict(manifest='skills.json', sha256=sha(data))


def manifest(store, ref, full=False):
    import attempts as A
    need(type(ref) is dict and set(ref) == {'manifest', 'sha256'} and ref['manifest'] == 'skills.json'
         and isinstance(ref['sha256'], str) and re.fullmatch(r'[0-9a-f]{64}', ref['sha256']), 'invalid manifest reference')
    fd = A.directory(store.path)
    try:
        data = A.read_at(fd, 'skills.json', MAX_MANIFEST, 0o600)
    finally:
        os.close(fd)
    need(sha(data) == ref['sha256'], 'manifest identity changed')
    doc = A.decode(data)
    need(type(doc) is dict and set(doc) == {'schema', 'facts', 'files', 'dirs'} and type(doc['schema']) is int and doc['schema'] == 1,
         'invalid manifest')
    facts = doc['facts']
    need(type(facts) is dict and set(facts) == set('project role runtime composition destination delivery_root links exclusions packs skipped'.split()),
         'invalid manifest facts')
    need(all(isinstance(facts[k], str) for k in ('project', 'role', 'runtime', 'composition', 'destination', 'delivery_root'))
         and P._plain_relative(facts['destination']) and P._plain_relative(facts['delivery_root'])
         and (facts['destination'] == facts['delivery_root'] or facts['destination'].startswith(facts['delivery_root'] + '/')),
         'invalid manifest destination')
    need(type(doc['files']) is list and type(doc['dirs']) is list
         and len(doc['files']) + len(doc['dirs']) <= MAX_ENTRIES, 'invalid manifest inventory')
    need(type(facts['packs']) is list and len(facts['packs']) <= MAX_SKILLS, 'invalid manifest skills')
    for pack in facts['packs']:
        need(type(pack) is dict and set(pack) == {'name', 'approved', 'files', 'dirs', 'included', 'compatibility'}
             and isinstance(pack['name'], str) and M.PACK_NAME.fullmatch(pack['name'])
             and type(pack['included']) is bool and packs_compat.problem(pack['compatibility']) is None
             and (isinstance(pack['approved'], str) and re.fullmatch(r'[0-9a-f]{16}', pack['approved']) if pack['included'] else
                  pack['approved'] is None and pack['files'] == [] and pack['dirs'] == []), 'invalid manifest skill')
    if full:
        files, dirs = collect(store.path + '/skills')
        need(descriptions(files) == doc['files'] and sorted(dirs) == sorted(doc['dirs']), 'snapshot bytes changed')
        for path in [''] + dirs:
            st = os.stat(store.path + '/skills/' + path, follow_symlinks=False)
            need(stat.S_ISDIR(st.st_mode) and stat.S_IMODE(st.st_mode) == 0o700, 'snapshot directory mode changed')
        # Modes in private evidence are normalized and owner-only.
        for row in doc['files']:
            need(stat.S_IMODE(os.stat(store.path + '/skills/' + row['path']).st_mode) == row['mode'], 'snapshot mode changed')
    return doc


def current(store, prepared, project, runtime):
    ref = prepared.get('skills')
    on, notice = delivery(project, runtime)
    need(on == (ref is not None), 'opt-in changed or skills verification changed; re-prepare')
    if ref is None:
        return None, notice
    doc = manifest(store, ref, full=True)
    qualify(store.path + '/skills', doc['facts'])
    fresh, _, _ = selection(project, prepared['request']['role'], runtime)
    need(fresh == doc['facts'], 'selection/content/approval/runtime drift; re-prepare')
    return doc, None


DELIVERY_RECORD = 'skills-delivery.json'
DELIVERY_STAGE = 'skills.stage'
PRESERVE = '; preserve skills-delivery.json and skills.stage; inspect ownership, then re-prepare in a fresh run'


def identity(st):
    return [st.st_dev, st.st_ino]


def entry(fd, name):
    import attempts as A
    return A.Store._work_entry(fd, name)


def matched(st, expected):
    return st is not None and stat.S_ISDIR(st.st_mode) and identity(st) == expected


def anchored(path, fd):
    """A moved anchor remains safe to use, but no longer qualifies for launch."""
    import attempts as A
    check = A.directory(path, private_leaf=False)
    try:
        need(identity(os.fstat(check)) == identity(os.fstat(fd)), 'delivery parent replaced' + PRESERVE)
    finally:
        os.close(check)


@contextlib.contextmanager
def delivery_state(store, dest):
    """Hold original private and delivery parents through every mutation.

    The private lifecycle directory is controller-only cooperative authority,
    as for init's partial copies. Never infer creation ownership in RUN. The
    allocation phase covers only children of that exclusive private directory;
    an identity is persisted before any tree can leave it.
    """
    import attempts as A
    path = store.run + '/' + dest
    parent, name = os.path.split(path)
    with contextlib.ExitStack() as stack:
        private = A.directory(store.path)
        stack.callback(os.close, private)
        try:
            owner = A.decode(A.read_at(private, DELIVERY_RECORD, 4096, 0o600))
        except FileNotFoundError:
            owner = None
        if owner is not None:
            need(type(owner) is dict and set(owner) == {'path', 'parent', 'private', 'identity', 'phase', 'inode'}
                 and owner['path'] == path and owner['identity'] == store.show()['prepared']['identity']
                 and owner['phase'] in ('allocating', 'ready', 'published', 'cleaning'), 'invalid delivery ownership')
            for key in ('parent', 'private', 'inode'):
                value = owner[key]
                valid = type(value) is list and len(value) == 2 and all(type(n) is int and n >= 0 for n in value)
                need((value is None if owner['phase'] == 'allocating' else valid) if key == 'inode' else valid,
                     'invalid delivery identity')
            need(owner['private'] == identity(os.fstat(private)), 'private delivery parent replaced' + PRESERVE)
        try:
            pfd = A.directory(parent, private_leaf=False)
            stack.callback(os.close, pfd)
        except FileNotFoundError:
            need(owner is None, 'delivery parent missing' + PRESERVE)
            need(entry(private, DELIVERY_STAGE) is None, 'unrecorded private delivery staging' + PRESERVE)
            yield None, None, private
            return
        if owner is not None:
            need(owner['parent'] == identity(os.fstat(pfd)), 'delivery parent replaced' + PRESERVE)
        source, stage = entry(pfd, name), entry(private, DELIVERY_STAGE)
        if owner is None:
            need(source is None and stage is None, 'foreign delivery or missing ownership' + PRESERVE)
        else:
            if source is not None:
                need(owner['phase'] != 'allocating' and matched(source, owner['inode']), 'foreign/replaced delivery' + PRESERVE)
            if stage is not None:
                # A partial allocation never left exclusive private authority.
                # It is cleaned there, never adopted as a publishable snapshot.
                need(owner['phase'] == 'allocating' and matched(stage, identity(stage))
                     and stage.st_uid == os.geteuid() and stat.S_IMODE(stage.st_mode) == 0o700
                     and stage.st_dev == os.fstat(private).st_dev
                     or owner['phase'] != 'allocating' and matched(stage, owner['inode']),
                     'staged delivery identity mismatch' + PRESERVE)
            need(source is None or stage is None, 'ambiguous delivery/staging' + PRESERVE)
        yield owner, pfd, private


def ownership(store, dest):
    """Read-only inspection, including recoverable absent and partial states."""
    with delivery_state(store, dest) as (owner, _, __):
        return owner


def cleanup_quiescent(store, dispatch_state=None):
    import attempts as A
    store.require_lock()
    record = store.show()
    d = record['attempts'][-1]['dispatch']
    need(d is not None, 'delivery cleanup requires native attempt begin' + PRESERVE)
    need(not dispatch_state or not dispatch_state['spawned'] or dispatch_state['recorded'],
         'member group was never recorded; cleanup membership unknown' + PRESERVE)
    if d['member'] is not None:
        try:
            alive = A.group_alive(d['member']['pid'])
        except A.Refuse as e:
            raise Invalid('member skills: cleanup group membership unknown' + PRESERVE) from e
        need(not alive, 'member process group is present; skill cleanup refused' + PRESERVE)
    else:
        store._owned_dispatch(record)  # Only this native pre-spawn runner may recover.


def remove_staged(private, expected):
    """Private anchored tombstone; retain mounted filesystems and mismatches."""
    import attempts as A
    need(shutil.rmtree.avoids_symlink_attacks, 'safe cleanup unavailable' + PRESERVE)
    child = os.open(DELIVERY_STAGE, os.O_RDONLY | os.O_DIRECTORY | A.NOFOLLOW, dir_fd=private)
    try:
        need(matched(os.fstat(child), expected) and matched(entry(private, DELIVERY_STAGE), expected),
             'staged delivery identity mismatch' + PRESERVE)
        # Same anchored-parent, one-filesystem deletion as lifecycle clean_work.
        try:
            subprocess.run(['rm', '-rf', '--one-file-system', '--',
                            '/proc/self/fd/%d/%s' % (private, DELIVERY_STAGE)],
                           env={'PATH': A.clean_path()}, pass_fds=(private,), close_fds=True, check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
            raise Invalid('member skills: skill cleanup incomplete; retained staging' + PRESERVE) from e
        need(entry(private, DELIVERY_STAGE) is None, 'skill cleanup incomplete; retained mounted filesystem' + PRESERVE)
        A.sync_dir(private, 'skill staging deletion')
    finally:
        os.close(child)


def move_new(source, name, target, new):
    """Use existing Linux no-replace support, with both parents held open."""
    try:
        moved = linker.renameat2(source, name, '/proc/self/fd/%d/%s' % (target, new), 1)
    except FileExistsError as e:
        raise Invalid('member skills: foreign delivery/staging already exists' + PRESERVE) from e
    need(moved, 'atomic no-replace directory rename unavailable' + PRESERVE)


def clear(store, dest, dispatch_state=None):
    import attempts as A
    ownership(store, dest)  # Advisory read; mutations acquire and revalidate their own anchors.
    with delivery_state(store, dest) as (owner, parent, private):
        if owner is None:
            return
        cleanup_quiescent(store, dispatch_state)
        path, name = os.path.split(owner['path'])
        anchored(path, parent)
        source, stage = entry(parent, name), entry(private, DELIVERY_STAGE)
        if source is not None:
            root = os.open(name, os.O_RDONLY | os.O_DIRECTORY | A.NOFOLLOW, dir_fd=parent)
            try:
                need(matched(os.fstat(root), owner['inode']), 'foreign/replaced delivery' + PRESERVE)
                owner['phase'] = 'cleaning'
                A.atomic(private, DELIVERY_RECORD, encode(owner))  # Intent precedes rename.
                move_new(parent, name, private, DELIVERY_STAGE)
                A.sync_dir(parent, 'skill cleanup rename')
                A.sync_dir(private, 'skill cleanup rename')
                need(matched(entry(private, DELIVERY_STAGE), owner['inode']), 'staged delivery identity mismatch' + PRESERVE)
            finally:
                os.close(root)
            stage = entry(private, DELIVERY_STAGE)
        if stage is not None:
            expected = identity(stage) if owner['phase'] == 'allocating' else owner['inode']
            remove_staged(private, expected)
        anchored(path, parent)
        need(entry(parent, name) is None, 'foreign/replaced delivery during cleanup' + PRESERVE)
        os.unlink(DELIVERY_RECORD, dir_fd=private)
        A.sync_dir(private, 'skill delivery record retirement')


def launch_ready(store, prepared):
    doc = manifest(store, prepared['skills'])
    dest = doc['facts']['delivery_root']
    with delivery_state(store, dest) as (owner, parent, _):
        need(owner is not None and owner['phase'] == 'published'
             and matched(entry(parent, os.path.basename(owner['path'])), owner['inode']),
             'delivery incomplete or missing before launch' + PRESERVE)
        anchored(os.path.dirname(owner['path']), parent)


def deliver(store, prepared):
    import attempts as A
    doc = manifest(store, prepared['skills'], full=True)
    dest = doc['facts']['delivery_root']
    clear(store, dest)
    cleanup_quiescent(store)
    with delivery_state(store, dest) as (owner, parent, private):
        need(owner is None and parent is not None, 'delivery parent unavailable' + PRESERVE)
        need(os.fstat(parent).st_dev == os.fstat(private).st_dev,
             'delivery and private state must share a filesystem; use --scratch on the state filesystem')
        owner = dict(path=store.run + '/' + dest, parent=identity(os.fstat(parent)), private=identity(os.fstat(private)),
                     identity=store.show()['prepared']['identity'], phase='allocating', inode=None)
        A.atomic(private, DELIVERY_RECORD, encode(owner))
        try:
            # Only allocate inside existing exclusive lifecycle authority. A
            # foreign RUN replacement can never become our creation identity.
            os.mkdir(DELIVERY_STAGE, 0o700, dir_fd=private)
            root = os.open(DELIVERY_STAGE, os.O_RDONLY | os.O_DIRECTORY | A.NOFOLLOW, dir_fd=private)
            try:
                owner.update(inode=identity(os.fstat(root)), phase='ready')
                A.sync_dir(private, 'skill allocation')
                A.atomic(private, DELIVERY_RECORD, encode(owner))
                target = os.dup(root)
                try:
                    nested = doc['facts']['destination'][len(dest):].strip('/')
                    if nested:
                        for part in nested.split('/'):
                            os.mkdir(part, 0o700, dir_fd=target)
                            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | A.NOFOLLOW, dir_fd=target)
                            A.sync_dir(target, 'nested skill allocation')
                            os.close(target)
                            target = child
                    files, dirs = collect(store.path + '/skills')
                    need(descriptions(files) == doc['files'] and sorted(dirs) == sorted(doc['dirs']), 'snapshot bytes changed during delivery')
                    names = {p['name'] for p in doc['facts']['packs'] if p['included']}
                    put_tree(target, {p: v for p, v in files.items() if p.split('/')[0] in names and p.split('/', 1)[1] != '.pack.json'},
                             [d for d in dirs if d.split('/')[0] in names])
                finally:
                    os.close(target)
                anchored(os.path.dirname(owner['path']), parent)
                name = os.path.basename(owner['path'])
                need(entry(parent, name) is None, 'foreign delivery before publication' + PRESERVE)
                move_new(private, DELIVERY_STAGE, parent, name)
                A.sync_dir(private, 'skill publication')
                A.sync_dir(parent, 'skill publication')
                need(matched(entry(parent, name), owner['inode']), 'foreign/replaced delivery after publication' + PRESERVE)
                anchored(os.path.dirname(owner['path']), parent)
                owner['phase'] = 'published'
                A.atomic(private, DELIVERY_RECORD, encode(owner))
            finally:
                os.close(root)
        except BaseException:
            # Native retries recover recorded partial work. Do not destroy
            # evidence on a crash; ordinary caught failures can clean safely.
            if sys.exc_info()[0] not in (KeyboardInterrupt, SystemExit):
                clear(store, dest)
            raise
    launch_ready(store, prepared)


RUN_ID = re.compile(r'qargi\.[A-Za-z0-9]{6}\Z')
FACT_KEYS = set('project role runtime composition destination delivery_root links exclusions packs skipped'.split())
PACK_KEYS = {'name', 'approved', 'files', 'dirs', 'included', 'compatibility'}


def _snapshot_facts(path):
    """(the facts of the snapshot manifest at path, its mtime) when it is one: a regular file of this user, read without following a link, at
    most MAX_MANIFEST bytes, of the shape manifest() checks; else (None, 0). Read only."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None, 0
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_size > MAX_MANIFEST:
            return None, 0
        data = os.read(fd, MAX_MANIFEST + 1)
    except OSError:
        return None, 0
    finally:
        os.close(fd)
    try:
        doc = json.loads(data.decode('utf-8'))
    except (ValueError, UnicodeDecodeError, RecursionError):
        return None, 0
    if not (type(doc) is dict and set(doc) == {'schema', 'facts', 'files', 'dirs'} and doc['schema'] == 1 and type(doc['facts']) is dict
            and set(doc['facts']) == FACT_KEYS and all(isinstance(doc['facts'][k], str) for k in ('project', 'role', 'runtime'))
            and type(doc['facts']['packs']) is list and len(doc['facts']['packs']) <= MAX_SKILLS):
        return None, 0
    for p in doc['facts']['packs']:
        if not (type(p) is dict and set(p) == PACK_KEYS and isinstance(p['name'], str) and type(p['included']) is bool
                and (not p['included'] or (isinstance(p['approved'], str) and re.fullmatch(r'[0-9a-f]{16}', p['approved'])))):
            return None, 0
    return doc['facts'], st.st_mtime_ns


def snapshot_approval(project, role, runtime, name, state=None):
    """What the newest member-skill snapshot of a run prepared for the project's role on runtime says of the skill name: the approved hash it
    froze when it includes the skill (the bytes deliver() hands the member), "" when it does not, None when there is no such snapshot or
    member skills are not enabled for the project. The snapshots are the manifests (skills.json) of the lifecycle store STATE/attempts/RUN
    and of the saved copies STATE/runs/RUN; one that does not read is no evidence. Read only."""
    try:
        if not enabled(project):
            return None
    except (Invalid, OSError, ValueError, P.ProviderError):
        return None
    root = state or paths.state()
    best = None
    for area in ('attempts', 'runs'):
        try:
            names = os.listdir(os.path.join(root, area))
        except OSError:
            continue
        for n in names:
            if not RUN_ID.fullmatch(n):
                continue
            facts, mtime = _snapshot_facts(os.path.join(root, area, n, 'skills.json'))
            if facts is None or (facts['project'], facts['role'], facts['runtime']) != (project, role, runtime):
                continue
            if best is None or mtime > best[0]:
                best = (mtime, facts)
    if best is None:
        return None
    for p in best[1]['packs']:
        if p['name'] == name:
            return p['approved'] if p['included'] else ''
    return ''


def role_inventory(answers):
    """Inventory prepare's catalogue, without granting or restricting access."""
    declarations = answers.get('roles') or {}
    rows = []
    for name in sorted(set(R.role_names()) | set(declarations)):
        if name == 'lead':
            continue
        directory = R.role_dir(name) if R.NAME.fullmatch(name) else None
        cls = R.role_class(name) if directory else None
        problems = R.check_one(name)[0] if directory else ['role files unavailable']
        applicable = directory is not None and cls in ('write', 'read-only')
        rows.append(dict(role=name, declared=name in declarations, cls=cls,
                         status='qualified' if applicable else 'invalid' if directory else 'unavailable',
                         metadata='invalid' if problems else 'valid', problems=problems))
    return rows


def gate(project, choice):
    """Recomputed plan; disabling never loads new pack content or runtime data."""
    old = enabled(project)
    if choice is None:
        return dict(project=project, old=old, new=old)
    answers = P.project_answers(project)
    inventory = role_inventory(answers)
    roles = [r['role'] for r in inventory if r['status'] == 'qualified']
    config = dict(inventory=inventory, models={k: (answers.get('models') or {}).get(k) for k in ('provider', 'extensions')},
                  roles={r: dict(exclusions=((answers.get('roles') or {}).get(r) or {}).get('packs_off', []),
                                 selected=M.effective(paths.conf(), project, r)) for r in roles})
    link_file = os.path.join(paths.conf(), 'packs', 'links.json')
    links = M._load(link_file, 'pack links')['links'] if os.path.exists(link_file) else []
    config['links'] = sorted([x for x in links if any(M.reaches(x, project, r) for r in roles)], key=encode)
    facts = []
    if choice:
        runtime = P.resolve_project(answers, 'local', project)[0]
        comp = P.compose(runtime, 'local', project)
        destination(comp)
        for role in roles:
            selected, files, dirs = selection(project, role, runtime, comp)
            with tempfile.TemporaryDirectory(prefix='member-skills-') as tmp:
                put_tree(tmp, files, dirs)
                qualify(tmp, selected)
            facts.append(selected)
    else:
        # Revocation shows bounded approval metadata when available, never
        # loading new bodies, composing a runtime or requiring a passing review.
        import attempts as A
        for role in roles:
            packs = []
            for entry in config['roles'][role]['selected']:
                kind, _, name = entry.partition(':')
                if kind != 'skill' or not M.PACK_NAME.fullmatch(name):
                    continue
                approved = 'unavailable'
                try:
                    fd = A.directory(os.path.join(paths.conf(), 'packs', 'skills', name), private_leaf=False)
                    try:
                        rec = A.decode(A.read_at(fd, '.pack.json', MAX_FILE))
                    finally:
                        os.close(fd)
                    value = rec.get('sha256') if isinstance(rec, dict) else None
                    if isinstance(value, str) and re.fullmatch(r'[0-9a-f]{16}', value):
                        approved = value
                except (OSError, A.Refuse, ValueError):
                    pass
                packs.append(dict(name=name, approved=approved, included=False))
            facts.append(dict(role=role, destination='disabled (runtime not qualified)', packs=packs))
    result = dict(project=project, old=old, new=choice, roles=facts, config=config)
    if choice:
        result['runtime'] = runtime
        result['composition'] = sha(encode(comp))
    return result


def effective(project, role, runtime):
    """What `qargi skill effective PROJECT ROLE --runtime RUNTIME` prints: (the names a run of the role on RUNTIME selects, [(name, why)] of the
    linked skills it skips, a note on the runtime). The same steps as selection(): the links, the role's packs_off, each record's declaration
    and compatible() against RUNTIME. Approval, review and bodies are not read here: prepare checks them (qargi skill check reports them)."""
    conf = paths.conf()
    need(P.project_answers(project, conf) is not None, 'no stored answers for project %s' % project)
    need(isinstance(runtime, str) and packs_compat.NAME_RE.fullmatch(runtime), 'unknown runtime')
    disp = P.definition(runtime, 'local').get('dispatch') or {}     # an unknown runtime is refused here
    need(P.resolve_runtime(runtime, 'local') == runtime, '%s is not a runtime name (a family name stands for no one run)' % runtime)
    names, skipped = [], []
    for name in linked(conf, project, role):
        ok, why = compatible(pack_record(conf, name)[2], project, runtime)
        if ok:
            names.append(name)
        else:
            skipped.append((name, why.strip()))
    try:
        own, extra = P.local_runtimes_of(project, conf)
    except P.ProviderError:
        own, extra = None, []
    place = ('the own runtime of %s' % project if runtime == own else 'an extra runtime of %s' % project if runtime in extra
             else 'not a runtime of %s: no member runs on it until qargi provider enable %s --runtime %s' % (project, project, runtime))
    if not enabled(project):
        state = 'off for %s' % project
    elif runtime != own and runtime not in extra:
        state = 'none (no run)'
    elif runtime in extra:
        state = 'none delivered on an extra runtime (the own runtime only)'
    elif disp.get('mode') != 'command' or 'skills_dir' not in (disp.get('home') or {}):
        state = 'none: %s has no member skills directory (a command runtime with dispatch.home.skills_dir)' % runtime
    else:
        _, notice = delivery(project, runtime)
        state = notice or 'delivered to its runs'
    return names, skipped, 'selection for runtime %s (%s); member skills: %s' % (runtime, place, state)


CHECKOUT_DIR = '.agents/skills'      # a client (Codex) loads the skills a checkout commits here on its own
CHECKOUT_MAX_NAME = 255
GIT_TIMEOUT = 60


def _listed(name):
    """A checkout's skill name as it is listed: control characters, commas and slashes as '?', so that one line holds the list and no name can
    read as the note of an unlisted checkout (_unlisted_note, which holds a slash); None for one that is empty or too long."""
    name = re.sub(r'[\x00-\x1f\x7f,/]', '?', name.strip())
    return name if name and len(name.encode('utf-8')) <= CHECKOUT_MAX_NAME else None


def _unlisted_note(why):
    """The entry the checkout list holds for a checkout whose skills could not all be listed (WHY): it names CHECKOUT_DIR, so it has a slash, which
    no listed name has (_listed), and it is bounded and on one line like a name."""
    note = re.sub(r'[\x00-\x1f\x7f,]', '?', '%s: not all listed (%s)' % (CHECKOUT_DIR, why))
    return note.encode('utf-8')[:CHECKOUT_MAX_NAME].decode('utf-8', 'ignore')


# a line of front matter at the left margin that _front_names reads whole: a plain key or one in simple quotes (no escape), a colon, the value
_KEY_LINE = re.compile(r'''(?:([A-Za-z0-9_][A-Za-z0-9_. -]*)|"([^"\\]*)"|'([^']*)')[ \t]*:(?:[ \t]+(.*))?''')
_BREAKS = re.compile('[\x85  ]')   # the line breaks of YAML 1.1 that are not a line feed: this reader does not split on them
_NAME_AFTER = re.compile(r'''(?:^|[\s"'&!?{,])n(?:ame["']?[ \t]*:|\\)''')   # a key name (or an escaped one) in a line after a closing --- with spaces
_INDICATORS = tuple('-?:,[]{}#&*!|>\'"%@`')       # a first character that makes a value other than a plain scalar


def _plain_name(value):
    """The text of the name: VALUE (one line, stripped) when it is a plain scalar or one in simple quotes (no escape, no doubled quote), a comment
    after it dropped; '' for none (a YAML null); None for any other form: a tag, an anchor, an alias, a block or a flow value, an escape, a quoted
    value that does not close on the line, a plain one that a colon would make a mapping."""
    m = re.fullmatch(r'''(?:"([^"\\]*)"|'([^']*)')(?:[ \t]+#.*)?''', value)
    if m:
        return m.group(1) if m.group(1) is not None else m.group(2)
    value = re.sub(r'(?:^|[ \t]+)#.*$', '', value)
    if value[:1] in _INDICATORS or re.search(r':(?:[ \t]|$)', value):
        return None
    return value


def _front_names(data):
    """(the name: values of the front matter of a SKILL.md, whether that front matter is in the plain subset this reader reads whole).
    The plain subset: an opening line --- (blank lines and a byte-order mark before it dropped), then up to a closing line that is --- (with
    spaces after it or not), each line at the left margin is a comment, a list item under a key other than name, or a key: value line whose
    key is plain (spaces inside it allowed) or in simple quotes, with no escape, and whose value
    does not start with an anchor (&), an alias (*) or a tag (!); a line more indented continues the value of the key above it (a description
    over several lines, a nested mapping), except under name:, whose value is one line, plain or in simple quotes (_plain_name). Anything else
    is outside it: an escape, an anchor, an alias, a tag on a key or a value, a complex (?) or a merge (<<) key, a flow or an indented
    mapping, a block, folded or multi-line name, a tab, an opening line with more than ---, a line holding U+0085, U+2028 or U+2029 (line breaks
    of YAML 1.1), anything but a key or a list item at the margin; after a closing --- with spaces a line that holds a key name, in any form,
    since a client that closes only on an exact --- would read it. A full YAML
    reader could take a name from such front matter that this one does not, so the caller counts the
    checkout's list incomplete, which refuses a selection beside it: the reader fails closed instead of reading more YAML. The other way round
    is safe: a plain front matter may give a name a YAML reader would not (a line at the margin inside a quoted value over several lines, say),
    which only refuses more. More than one name is kept (each could be the one a client takes); ([], True) for a body without front matter."""
    text = data.decode('utf-8', 'replace')
    text = text[1:] if text.startswith('﻿') else text
    lines = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    while lines and not lines[0].strip():                   # a client may skip blank lines before the opening: reading on only adds names
        lines.pop(0)
    if not lines or not lines[0].strip().startswith('---'):
        return [], True
    if lines[0].strip() != '---':                           # ----, --- {name: ...}: a client may take either for an opening
        return [], False
    names, key = [], None                                   # key: that of the last line at the margin, None before the first
    for i, ln in enumerate(lines[1:], 1):
        if ln == '---':
            break
        if re.fullmatch(r'---[ \t]+', ln):                  # closes, as a client reads it; a client that does not close here reads on
            for later in lines[i + 1:]:
                if later == '---':
                    break
                if _NAME_AFTER.search(later):
                    return names, False
            break
        if _BREAKS.search(ln):                              # a line break to a YAML 1.1 reader, which this reader does not split on
            return names, False
        if not ln.strip():
            continue
        if ln[0] == ' ':                                    # more indented: the value of the key above goes on
            if key is None or key == 'name':
                return names, False
            continue
        if ln[0] == '#':
            continue
        if (ln == '-' or ln.startswith('- ')) and key not in (None, 'name'):   # a list at the margin: the value of the key above
            continue
        m = _KEY_LINE.fullmatch(ln)
        if not m:
            return names, False
        key = next(g for g in m.groups()[:3] if g is not None).strip()
        value = (m.group(4) or '').strip()
        if value[:1] in ('&', '*', '!'):
            return names, False
        if key == 'name':
            name = _plain_name(value)
            if name is None:
                return names, False
            if name:
                names.append(name)
    return names, True


def checkout_skills(clone, base_sha):
    """(the skill names the checkout CLONE commits under .agents/skills at BASE_SHA, sorted; why they could not all be listed, or None).
    Listed: each entry there that is not a plain file (a directory, a link or a submodule) by its name; the directory of a SKILL.md deeper down by
    its name (a client may list a nested skill); and the name: of the front matter of every SKILL.md there, at any depth (the name a client shows).
    Not all listed (the reason names the path) when .agents, .agents/skills or anything under it is a symbolic link or a submodule (what it
    brings is not in the commit), when the tree holds more than MAX_ENTRIES entries, when a SKILL.md is larger than MAX_FILE or the bodies
    together than MAX_TOTAL, or when the front matter of a SKILL.md is outside the plain subset _front_names reads whole (an escape, an anchor,
    an alias, a tag, a complex or merge key, a folded or multi-line name...): a selection beside it is refused (prepared). Read only: git reads
    the objects of the commit, never the work tree."""
    need(isinstance(base_sha, str) and re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', base_sha), 'invalid base commit')

    def git(args, data=None):
        p = subprocess.run(['git', '-C', clone, *args], input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           timeout=GIT_TIMEOUT, env=dict(os.environ, GIT_OPTIONAL_LOCKS='0'))
        need(p.returncode == 0, 'could not read %s of the checkout at the base' % CHECKOUT_DIR)
        return p.stdout

    def entries(data):
        """(mode, kind, object, size or None, path) of each row of ls-tree -z, with or without -l."""
        out = []
        for row in data.split(b'\0'):
            if row:
                meta, _, path = row.partition(b'\t')
                cols = meta.decode().split()
                size = int(cols[3]) if len(cols) > 3 and cols[3].isdigit() else None
                out.append((cols[0], cols[1], cols[2], size, path.decode('utf-8', 'replace')))
        return out

    def opaque(mode, kind):
        return 'a symbolic link' if mode == '120000' else 'a submodule' if kind == 'commit' else None

    tree, walked = base_sha, []
    for part in CHECKOUT_DIR.split('/'):                    # one level at a time: each step names the one entry it reads
        walked.append(part)
        found = [e for e in entries(git(['ls-tree', '-z', tree, '--', part])) if e[4] == part]
        if not found:
            return [], None
        mode, kind, tree, _, _ = found[0]
        if opaque(mode, kind):
            return [], '%s is %s' % ('/'.join(walked), opaque(mode, kind))
        if kind != 'tree':
            return [], None
    rows = entries(git(['ls-tree', '-z', tree]))
    need(len(rows) <= MAX_ENTRIES, 'too many entries in %s of the checkout' % CHECKOUT_DIR)
    names, why = set(), None
    for mode, kind, obj, _, path in rows:
        if mode in ('100644', '100755'):
            continue                                        # a plain file there is no skill
        name = _listed(path)
        if name:
            names.add(name)
    deep = entries(git(['ls-tree', '-r', '-l', '-z', tree]))
    if len(deep) > MAX_ENTRIES:
        return sorted(names), '%s holds more than %d entries' % (CHECKOUT_DIR, MAX_ENTRIES)
    bodies, total, first_path = [], 0, {}                   # first_path: the path a body's reason names (the first that holds it)
    for mode, kind, obj, size, path in deep:
        where = '%s/%s' % (CHECKOUT_DIR, path)
        if opaque(mode, kind):
            why = why or '%s is %s' % (where, opaque(mode, kind))
            continue
        parts = path.split('/')
        if parts[-1] != 'SKILL.md' or kind != 'blob':
            continue
        if len(parts) > 2:                                  # a nested skill directory, by its name
            name = _listed(parts[-2])
            if name:
                names.add(name)
        if size is None or size > MAX_FILE or total + size > MAX_TOTAL:
            why = why or '%s is larger than can be read' % where
            continue
        total += size
        bodies.append(obj)
        first_path.setdefault(obj, where)
    bodies = sorted(set(bodies))
    if bodies:
        # one batch: a body is never read past MAX_FILE (the sizes above), all of them never past MAX_TOTAL
        out = git(['cat-file', '--batch'], ''.join(o + '\n' for o in bodies).encode())
        at = 0
        for obj in bodies:
            head_end = out.index(b'\n', at)
            size = int(out[at:head_end].split()[2])
            body = out[head_end + 1:head_end + 1 + size]
            at = head_end + 1 + size + 1
            found, plain = _front_names(body)
            for value in found:
                name = _listed(value)
                if name:
                    names.add(name)
            if not plain:
                why = why or '%s has front matter outside the plain subset' % first_path[obj]
    return sorted(names), why


def _same(name):
    """A skill name as names are compared for a collision: in one Unicode form and one case (a client or a model may not tell the two apart)."""
    import unicodedata
    return unicodedata.normalize('NFKC', name).casefold()


def prepared(request, clone, base_sha):
    """What prepare binds of a run's skills, before the task block is written and the lifecycle initialized: {selected: None for a run that is given
    none (no command request, the opt-in off, an extra runtime), else {names, digest} of the one selection the SKILLS: line is written from and the
    freeze compares; checkout: the names the clone commits under .agents/skills at the base (checkout_skills), and, when they could not all be
    listed, a note that says so and why (_unlisted_note); unlisted: that reason, or None; collisions: the selected names the checkout also commits,
    compared in one case and Unicode form}. A selection that cannot be read, or a non-empty selection beside a checkout whose skills could not all
    be listed (a link or a submodule under .agents/skills, for example), refuses (Invalid)."""
    selected = notice = None
    if request is not None:
        import prepared_request
        prepared_request.validate(request)
        on, notice = delivery(request['project'], request['runtime'])
        if on:
            facts, _, _ = selection(request['project'], request['role'], request['runtime'])
            selected = dict(names=[n for n, _ in chosen(facts)], digest=digest(facts))
    checkout, unlisted = checkout_skills(clone, base_sha)
    need(not (unlisted and selected and selected['names']),
         'the skills a client loads from %s of the checkout beside the managed ones cannot all be listed (%s at the base), so a same-named one '
         'could not be refused' % (CHECKOUT_DIR, unlisted))
    seen = {_same(n) for n in checkout}
    collisions = sorted(n for n in selected['names'] if _same(n) in seen) if selected else []
    record = checkout
    if unlisted or len(record) > MAX_ENTRIES:
        # the record says the list is not complete; it stays within the bound of the lifecycle record (attempts.checkout_names)
        record = sorted(record[:MAX_ENTRIES - 1] + [_unlisted_note(unlisted or 'more than %d names' % (MAX_ENTRIES - 1))])
    result = dict(selected=selected, checkout=record, unlisted=unlisted, collisions=collisions)
    if notice:
        result['member_skills'] = notice
    return result


def main(argv):
    import attempts as A
    try:
        if len(argv) == 3 and argv[0] == 'prepare':
            data = sys.stdin.buffer.read(MAX_MANIFEST + 1)
            need(len(data) <= MAX_MANIFEST, 'oversized request')
            print(encode(prepared(A.decode(data), argv[1], argv[2])).decode(), end='')
            return 0
        if len(argv) == 4 and argv[0] == 'effective':
            names, skipped, note = effective(*argv[1:])
            print(note, file=sys.stderr)
            print(''.join(n + '\n' for n in names) + ''.join('skipped skill %s: %s\n' % s for s in skipped), end='')
            return 0
        need(len(argv) == 3 and argv[0] == 'plan' and argv[2] in ('enable', 'disable', 'status'),
             'usage: plan PROJECT enable|disable|status | effective PROJECT ROLE RUNTIME | prepare CLONE BASE_SHA < REQUEST')
        print(encode(gate(argv[1], {'enable': True, 'disable': False, 'status': None}[argv[2]])).decode(), end='')
        return 0
    except (Invalid, A.Refuse, M.McpError, P.ProviderError, OSError, ValueError, subprocess.TimeoutExpired) as e:
        print('qargi: ' + str(e)[:1000], file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
