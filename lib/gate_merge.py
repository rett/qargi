#!/usr/bin/env python3
"""The verb behind `qargi gate merge` (check-record/2, spec section 12): lib/gate.py calls merge(gate_module, opts, merger_argv) -> the exit status.
The merge commit M that is tested is the commit that lands; the merger only moves the target, with a compare-and-swap."""
import os, re, secrets, shutil, subprocess, sys, tempfile, time

PREVIEW_PREFIX = 'refs/check-record/preview/'
MAX_MESSAGE = 1 << 20
MAX_AHEAD = 86400  # seconds; every later merge takes over the date of a source that lies ahead of the clock
MAX_DATE = (1 << 63) - 1  # git writes no commit object with a later date (fsck: badDateOverflow)
TRIAL_CONFIG = ['-c', 'rerere.enabled=false', '-c', 'rerere.autoUpdate=false', '-c', 'core.fsmonitor=false', '-c', 'merge.autoStash=false']
NONE_REMOTE = 'CI accepts no pass under the sandbox profile none: merge without --remote, or with a sandboxed profile (a key that has its pass stays as ' \
              'it is: then it takes a commit that changes the content, or any commit on the target)'


def read_message(G, path):
    fd = G.CR._open_regular(path, 'message file')
    try:
        data = G.CR._read_fd(fd, MAX_MESSAGE)
    except OSError as e:
        raise G.Usage('cannot read the message file %s: %s' % (path, e.strerror or e))
    finally:
        os.close(fd)
    why = 'is empty' if not data else 'is larger than 1 MiB' if len(data) > MAX_MESSAGE else 'holds a NUL byte' if b'\0' in data \
        else 'does not end with a newline' if not data.endswith(b'\n') else None
    if why:
        raise G.Usage('the message file %s %s' % (path, why))
    return data


def identity(G, repo):
    """Usage when git has no identity: it would guess one from the host."""
    rc, out, err = G.git(repo.path, '-c', 'user.useConfigOnly=true', 'var', 'GIT_COMMITTER_IDENT')
    m = re.fullmatch(rb'(.+ <[^<>\n]*>) \d+ [+-]\d{4}\n?', out) if rc == 0 else None
    if not m:
        raise G.Usage('the merge commit needs your name, and git has none: set user.name and user.email with git config (the GIT_* variables are not read)%s'
                      % (': ' + err.splitlines()[-1] if err else ''))
    return m.group(1)


def committer_date(repo, commit):
    """git log gives nothing for some dates: 0 for none or a negative one, MAX_DATE + 1 for one that is far too large."""
    rc, out, _ = repo.gr.run('cat-file', 'commit', commit)
    if rc != 0:
        raise ValueError('the commit %s cannot be read' % commit)
    m = re.search(rb'^committer .*> *(\d+)(?: |$)', out.split(b'\n\n', 1)[0], re.M)
    n = m.group(1).lstrip(b'0') if m else b''
    return int(n or 0) if len(n) < 20 else MAX_DATE + 1  # int refuses a text of thousands of digits


def full_refname(G, repo, opt, name):
    if not name or '..' in name:
        raise G.Usage('%s %r: a branch name must not be empty or hold ".."' % (opt, name))
    if name.startswith('refs/'):
        if not name.startswith('refs/heads/'):
            raise G.Usage('%s %s: only a branch (refs/heads/NAME) can be merged or merged into' % (opt, name))
        full = name
    else:
        full = 'refs/heads/' + name
    rc, _, _ = G.git(repo.path, 'check-ref-format', full)
    if rc != 0:
        raise G.Usage('%s %s: %s is not a valid branch refname' % (opt, name, full))
    return full


def resolve(G, repo, refname):
    rc, out, _ = G.git(repo.path, 'rev-parse', '--verify', '--quiet', '--end-of-options', refname + '^{commit}')
    oid = out.decode('ascii', 'replace').strip() if rc == 0 else ''
    return oid or None


class Merge:
    def __init__(self, G, repo, o, into, frm, base, source, root, merger, who, message):
        self.G, self.repo, self.o = G, repo, o
        self.into, self.frm, self.base, self.source = into, frm, base, source
        self.root, self.merger, self.who, self.message = root, merger, who, message
        self.wt_parent = self.wt = self.wt_admin = None
        self.preview_ref = self.preview = None
        self.gate = self.g = None  # self.gate only while it may have something to clean up
        self.passed = False
        self.landing, self.ended = None, False

    def say(self, msg):
        self.G.say(msg)

    def end(self, word, key=None, why=None):
        if why:
            self.say(why)
        with self.G.SIGNALS.held():
            self.G.status(word, key)
            self.ended = True
        return 0 if word == 'merged' else 1

    def build(self):
        """-> M, or (word, why) when there is none."""
        G, repo, O, F = self.G, self.repo, self.base, self.source
        rc, _, _ = G.git(repo.path, 'merge-base', '--is-ancestor', F, O)
        if rc == 0:
            return 'refused', '%s (%s) is already merged into %s (%s): already up to date' % (self.frm, F, self.into, O)
        try:
            theirs = committer_date(repo, F)
            date = max(committer_date(repo, O), theirs)
        except ValueError as e:
            return 'error', str(e)
        if theirs > time.time() + MAX_AHEAD:
            return 'refused', '%s (%s) has a committer date more than a day ahead of the clock of this machine, and the merge commit would take it over: ' \
                              'correct the clock, or make that commit again' % (self.frm, F)
        if date > MAX_DATE:
            return 'refused', '%s (%s) has a committer date that git cannot write into the merge commit' % (self.into, O)
        try:
            self.wt_parent = tempfile.mkdtemp(prefix='check-record-preview.', dir=self.root)
        except OSError as e:
            return 'error', 'cannot make the directory of the preview worktree: %s' % (e.strerror or e)
        wt = os.path.join(self.wt_parent, 'wt')
        with G.SIGNALS.held():
            rc, _, err = G.git(repo.path, '-c', 'core.fsmonitor=false', 'worktree', 'add', '-q', '--detach', wt, O)
            if rc == 0 or os.path.isdir(wt):
                self.wt = wt
        if rc != 0:
            return 'error', 'cannot make the preview worktree of %s: %s' % (O, err or 'exit status %d' % rc)
        rc, out, _ = G.git(wt, 'rev-parse', '--absolute-git-dir')
        if rc == 0 and out.strip():
            self.wt_admin = os.fsdecode(out.strip())
        rc, _, err = G.git(wt, *(TRIAL_CONFIG + ['merge', '--no-ff', '--no-commit', '--no-squash', '--no-verify-signatures',
                                                 '--no-rerere-autoupdate', '--no-stat', '-q', '--end-of-options', F]))
        if rc != 0:
            urc, unmerged, _ = G.git(wt, 'ls-files', '--unmerged', '-z')
            if urc == 0 and unmerged:
                return 'refused', 'the merge of %s (%s) into %s (%s) conflicts' % (self.frm, F, self.into, O)
            return 'error', 'the merge of %s into %s failed: %s' % (self.frm, self.into, err or 'exit status %d' % rc)
        rc, out, err = G.git(wt, 'write-tree')
        T = out.decode('ascii', 'replace').strip()
        if rc != 0 or not T:
            return 'error', 'the tree of the merge cannot be written: %s' % (err or 'exit status %d' % rc)
        # an object, not git commit: no hook, setting or variable can change a byte of it
        who = b'%s %d +0000' % (self.who, date)
        data = b'tree %s\nparent %s\nparent %s\nauthor %s\ncommitter %s\n\n%s' % (T.encode(), O.encode(), F.encode(), who, who, self.message)
        rc, out, err = G.git(repo.path, 'hash-object', '-t', 'commit', '-w', '--stdin', data=data)
        M = out.decode('ascii', 'replace').strip()
        if rc != 0 or not M:
            return 'error', 'the merge commit cannot be written: %s' % (err or 'exit status %d' % rc)
        ref = PREVIEW_PREFIX + secrets.token_hex(16)  # random, not made from M: every call with the same values makes the same M
        try:
            with G.SIGNALS.held():
                repo.create_ref(ref, M)
                self.preview_ref, self.preview = ref, M
        except OSError as e:
            return 'error', 'cannot hold the merge commit: %s' % e
        self.remove_worktree()
        return M

    def remove_worktree(self):
        G = self.G
        if self.wt:
            with G.SIGNALS.held():
                rc, _, err = G.git(self.repo.path, 'worktree', 'remove', '--force', '--force', self.wt)
                if rc != 0 or os.path.lexists(self.wt):
                    shutil.rmtree(self.wt, ignore_errors=True)
                    if self.wt_admin and os.path.basename(os.path.dirname(self.wt_admin)) == 'worktrees':
                        shutil.rmtree(self.wt_admin, ignore_errors=True)
                    if os.path.lexists(self.wt) or (self.wt_admin and os.path.lexists(self.wt_admin)):
                        self.say('the preview worktree %s was not removed: %s' % (self.wt, err or 'exit status %d' % rc))
                self.wt = None
        if self.wt_parent:
            shutil.rmtree(self.wt_parent, ignore_errors=True)
            self.wt_parent = None

    def cleanup(self):
        self.remove_worktree()
        if self.preview_ref:
            with self.G.SIGNALS.held():
                why = self.repo.delete_ref(self.preview_ref, self.preview)
                if why:
                    self.say('the preview ref %s was not deleted: %s' % (self.preview_ref, why))
                self.preview_ref = None

    def any_digest(self, g):
        return self.G.CR.any_digest(g.ledger, g.tree, g.base, g.env, g.trust, objects=g.repo.gr.subject)

    def other_commit(self, g, subjects, M, where, first=''):
        """-> why the merge stops for a record of another commit than M, or None. SUBJECTS is {commit: checks digests}."""
        others = sorted(set(subjects) - {M})
        if not others:
            return None
        S = others[0]
        if all(g.contains(c) for c in others):
            return '%s has a record of the commit %s, which is part of the merge commit %s and has its tree and base (checks digest %s). This verb lands ' \
                   'only a commit that it tested itself. The ways on are in docs/flow/gate.md, "When the source is up to date and was gated itself"' \
                   % (where, S, M, min(subjects[S]))
        return '%s has a record of the commit %s, not of the merge commit %s, under the checks digest %s, and CI looks for the commit of every record. ' \
               '%sThe ways on are in docs/flow/gate.md, "When the merge did not land". A commit that changes the content, or any commit on the target, ' \
               'gives a new key' % (where, S, M, min(subjects[S]), first)

    def ledger_other(self, g, M):
        return self.other_commit(g, self.G.CR.subject_commits(g.ledger, g.tree, g.base, g.env), M, 'the ledger')

    def old_in_ledger(self, g):
        return self.G.refuse_old(g.ledger.root, g.tree, g.base, g.env)

    def mirror_other(self, g, mirror, M):
        where = 'the record ref %s of %s' % (self.G.GR.ref_name(g.tree), g.remote)
        return self.other_commit(g, self.G.CR.mirror_subject_commits(mirror, g.base, g.env, where), M, where,
                                 'The same merge may have landed there already: fetch %s and look. ' % self.into)

    def under_lock(self, g, M):
        """Gate.guard -> why this run must not go on (what it pushes could block a commit that CI accepts now), or None."""
        try:
            return self.ledger_other(g, M) or (self.mirror_other(g, g.fetched.mirror, M) if g.fetched is not None else None)
        except (OSError, ValueError) as e:
            return 'the commits that the records of (%s, %s, %s) name cannot be read: %s' % (g.tree, g.base, g.env, e)

    def judge(self, g, M, checks, tip, old, joined, new):
        """Gate.judge: why the records NEW stay here, or None. They stay only when CI accepts M now and would refuse it with them.
        Evidence against M (a fail, a missing record) is pushed all the same: CI has to see it."""
        def look(ref):
            ci = self.repo.gr.ci(M, g.key.digest, g.env, self.base, tip=ref, old_tip=old, checks=checks)[0]
            return ci, ci.reasons + ci.notes if not ci.accepted else [x for x in [self.mirror_other(g, self.repo.gr.mirror(ref), M)] if x]
        try:
            if look(tip)[1]:
                return None
        except (self.G.CR.UsageError, ValueError, OSError):  # no decision, so nothing that this push could spoil
            return None
        ci, why = look(joined)
        if not why or ci.evidence:
            return None
        return '%s: CI accepts %s on refs/check-record/2/%s of %s as it is, and would refuse it with them. A later `qargi gate run --remote` that ' \
               'writes a record of this tree still pushes them, and blocks the commit then. Why: %s%s' \
               % (self.G.held(new), M, g.tree, g.remote, '; '.join(why)[:1000], self.G.listed(new))

    def ci_look(self, g, M, checks):
        G, CR = self.G, self.G.CR
        res = g.push_records()
        if res.status == 'held':
            self.say(res.detail)
            if g.other and not g.contains(g.other):
                return 'CI would refuse %s beside %s' % (M, g.other)
        elif not res.ok:
            return 'the records of %s were not pushed to %s (%s: %s), and CI looks for them there' % (g.tree, g.remote, res.status, res.detail)
        try:
            fetched = G.remote_fetch(self.repo, g.remote, g.tree)
            if fetched.tip is None:
                return '%s has no %s' % (g.remote, G.GR.ref_name(g.tree))
            if g.other:
                return self.mirror_other(g, fetched.mirror, M) or \
                    'the record ref changed while the merge looked at it, and the records of %s are not on it: call again' % M
            ci, _, _ = self.repo.gr.ci(M, g.key.digest, g.env, self.base, tip=fetched.tip, old_tip=fetched.old_tip, checks=checks)
            if ci.accepted:  # GitRepo.ci finds a commit that only this repository holds, and CI does not
                return self.mirror_other(g, fetched.mirror, M)
        except (G.RemoteError, CR.UsageError, ValueError, OSError) as e:
            return 'CI\'s decision cannot be made: %s' % e
        out = 'CI would refuse %s: %s' % (M, '; '.join(ci.reasons + ci.notes)[:2000])
        if any(r.startswith('item 5:') for r in ci.reasons):
            out += '. ' + NONE_REMOTE
        if CR.trust_dir(self.o.get('--trust')):
            out += '. CI reads the trust set of the target %s, whatever --trust or CHECK_RECORD_TRUST says' % self.base
        return out

    def run(self):
        G, CR, GS = self.G, self.G.CR, self.G.GS
        O, F = self.base, self.source
        got = self.build()
        if isinstance(got, tuple):
            return self.end(got[0], None, got[1])
        M = got
        self.say('merge commit %s (parents %s, %s): it is to be tested, and only this commit can land' % (M, O, F))
        if self.G.git(self.repo.path, 'config', '--type=bool', '--get', 'commit.gpgsign')[1].strip() == b'true':
            self.say('commit.gpgsign is set, but the merge commit of this verb is not signed')
        g = G.Gate(self.o, verb='merge')
        self.gate = self.g = g
        try:
            g.configure(commit=M)
        except (G.Usage, CR.UsageError, GS.Refused):
            g.close()
            self.gate = None
            raise
        key, T = g.key, g.tree
        if g.base != O or g.parents != [O, F]:
            g.close()
            self.gate = None
            return self.end('error', key, 'the merge commit %s does not have the parents (%s, %s)' % (M, O, F))
        try:
            old = self.old_in_ledger(g)
            word, digest = (None, None) if old else self.any_digest(g)
            other = old or (None if word else self.ledger_other(g, M))
            if not (word or other) and g.remote is not None and g.profile['id'] == 'none' \
                    and CR.verify_key(g.ledger, key, g.trust, objects=g.repo.gr.subject, checks=g.priv).verdict != 'pass':
                other = NONE_REMOTE  # before the key gets a pass that no profile can replace
        except (OSError, ValueError) as e:
            g.close()
            self.gate = None
            return self.end('error', key, 'the key directories of (%s, %s, %s) cannot be read: %s' % (T, O, g.env, e))
        if word:
            g.close()
            self.gate = None
            return self.end(word, key, 'tree %s on base %s under env %s has the verdict %s under the checks digest %s: the merge is '
                                       'refused under every checks digest (spec 11.3); nothing is run, recorded or landed'
                            % (T, O, g.env, word, digest))
        if other:
            g.close()
            self.gate = None
            return self.end('refused', key, other + '. Nothing is run, recorded or landed')
        g.guard = lambda: self.under_lock(g, M)
        checks = g.priv.as_item10()  # execute removes the private copies
        g.judge = lambda tip, old, joined, new: self.judge(g, M, checks, tip, old, joined, new)
        word = g.execute()
        self.gate, self.passed = None, word == 'pass'
        if word != 'pass':
            return self.end(word, key, 'the gate of %s gave %s: nothing is merged' % (M, word))
        # what CI will say uses the network, so it comes before the branches and the verdict are read again
        why = self.ci_look(g, M, checks) if g.remote is not None else None
        if why:
            return self.end('refused', key, '%s. Nothing is merged' % why)
        O2, F2 = resolve(G, self.repo, self.into), resolve(G, self.repo, self.frm)
        if O2 != O or F2 != F:
            moved = ['%s moved from %s to %s' % (r, a, b or '(gone)') for r, a, b in ((self.into, O, O2), (self.frm, F, F2)) if a != b]
            return self.end('refused', key, '%s during the gate: nothing is merged (the pass of the tree %s on %s stays in the ledger)'
                            % ('; '.join(moved), T, O))
        try:
            res = CR.verify_key(g.ledger, key, g.trust, objects=g.repo.gr.subject)
            old = self.old_in_ledger(g)
            again, digest = (None, None) if old else self.any_digest(g)
            other = old or (None if again else self.ledger_other(g, M))
        except (OSError, ValueError, CR.UsageError) as e:
            return self.end('refused', key, 'the verdict of the key cannot be verified again: %s' % e)
        if res.verdict != 'pass':
            return self.end('refused', key, 'the verdict of the key is %s on the re-check, not pass: nothing is merged' % res.verdict)
        if again:
            return self.end('refused', key, 'the checks digest %s of tree %s on base %s under env %s has the verdict %s on the re-check '
                                            '(spec 11.3): nothing is merged' % (digest, T, O, g.env, again))
        if other:
            return self.end('refused', key, other + '. Nothing is merged')
        argv = [{'{expect-commit}': M, '{expect-base}': O}.get(a, a) for a in self.merger]
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_') and not k.startswith('CHECK_RECORD_')}
        sys.stdout.flush()  # the merger writes to stderr, so that the last line of stdout stays the status line
        self.landing = M
        try:
            rc = subprocess.run(argv, env=env, stdout=sys.stderr.fileno()).returncode
        except OSError as e:
            self.say('the merger %s cannot be started: %s' % (argv[0], e.strerror or e))
            rc = 127
            self.landing = None
        N = resolve(G, self.repo, self.into)
        if rc != 0 and N == O:
            return self.end('refused', key, 'the merger exited %d and %s is still %s: nothing is merged' % (rc, self.into, O))
        if N == M:
            if rc != 0:
                self.say('the merger exited %d, but %s is the tested commit: see what the merger left undone' % (rc, self.into))
            return self.end('merged', key)
        s = self.repo.gr.subject(N) if N else None
        if N is None:
            what = '%s no longer exists' % self.into
        elif N == O:
            what = 'the merger exited 0 but %s is still %s' % (self.into, O)
        else:
            what = '%s is now %s, with the tree %s and the parents (%s), not the tested commit %s: %s' \
                   % (self.into, N, s[1] if s else '?', ', '.join(s[2]) if s else '?', M,
                      'the commit cannot be read' if s is None else 'this tree was not gated here' if s[1] != T else
                      'the tree is the tested one, but the parents are not (%s, %s)' % (O, F) if s[2] != [O, F] else
                      'it has the tree and the parents of the tested commit, but no record of this ledger names it, and CI accepts only a commit that the records name')
        return self.end('mismatch', key, 'mismatch: %s (the merger exited %d)' % (what, rc))

    def stopped(self):
        """The merger is killed with the gate, but not when the signal came at the moment of its start, and not a program that it started."""
        if self.ended:
            return 'the status line was printed before, and it holds'
        if self.landing is None:
            return 'nothing is merged' + self.unpushed()
        now = resolve(self.G, self.repo, self.into)
        where = 'cannot be read, it was %s' % self.base if now is None else 'is still %s' % now if now == self.base else 'moved from %s to %s' % (self.base, now)
        return 'the landing had begun, and nothing is confirmed. %s %s. Look at it before you go on (the tested commit is %s); ' \
               'the merger, or a program that it started, may still move it' % (self.into, where, self.landing)

    def unpushed(self):
        g = self.g
        if g is None or getattr(g, 'remote', None) is None or g.push == 'done' or not (self.passed or g.pending_written or g.last_written):
            return ''
        if self.passed or g.last_written in ('pass', 'aborted'):
            way = 'the same call again pushes them'
        elif g.last_written:
            way = 'the next `qargi gate run --remote` that writes a record of this tree pushes them'
        else:
            way = '`qargi gate run --remote` on the merge commit %s writes the fail of the stopped run and pushes them' % g.commit
        return '. Records of this tree may be missing on %s: %s' % (g.remote, way)

    def abandon(self):
        if self.gate is not None:
            self.gate.abandon()
            self.gate = None


def merge(G, o, merger):
    """-> 0 merged, 1 any other word, 128 + the signal when stopped. gate.Usage (exit 2) comes before anything is made."""
    m, rc = None, None
    try:
        repo = G.Repo(o['--repo'])
        into = full_refname(G, repo, '--into', o['--into'])
        frm = full_refname(G, repo, '--from', o['--from'])
        base, source = resolve(G, repo, into), resolve(G, repo, frm)
        if base is None:
            raise G.Usage('--into %s: %s is not a branch of %s' % (o['--into'], into, repo.path))
        if source is None:
            raise G.Usage('--from %s: %s is not a branch of %s' % (o['--from'], frm, repo.path))
        who = identity(G, repo)
        message = read_message(G, o['--message-file']) if '--message-file' in o else \
            os.fsencode("Merge branch '%s' into %s\n" % (frm[len('refs/heads/'):], into[len('refs/heads/'):]))
        # before anything is made, with O as the trusted revision and no subject yet; the gate checks it again on M
        pre = G.Gate(o, verb='merge')
        try:
            pre.configure(base=base, tree=repo.subject(base)[1])
            root = pre.private_root
        finally:
            pre.close()
        m = Merge(G, repo, o, into, frm, base, source, root, merger, who, message)
        rc = m.run()
    except G.Terminated as t:
        if m is not None:
            m.abandon()
        G.say('stopped by signal %d: %s' % (t.signum, m.stopped() if m is not None else 'nothing is merged'))
        rc = 128 + t.signum
    finally:
        if m is not None:
            try:
                with G.SIGNALS.held():
                    m.cleanup()
            except G.Terminated as t:  # a signal during the clean-up, deferred to its end
                rc = 128 + t.signum
    return rc
