#!/usr/bin/env python3
"""qargi gate merge: the merge flow of check-record/1 (spec section 12, with the any-digest refusal of 11.3), the verb behind
`qargi gate merge`. lib/gate.py parses the command line and calls merge(gate_module, opts, merger_argv) -> the exit status; the gate
phase runs through gate.Gate, as `run` does (spec 6.1), with M as its subject.

  merge --repo DIR --into BRANCH --from BRANCH --checks FILE [--message-file FILE] [the options of run] -- MERGER ARGV...

The commit M that is tested is the commit that lands. The order (spec 12):
  1. Resolve. --into and --from are branches, resolved only as full refnames (refs/heads/NAME, spec 6.10): a tag or a remote ref of the
     same short name is never used. O and F are their commits. The message file, the caller's git identity and the configuration are
     checked, the latter by gate.Gate.configure with no subject commit and O as the trusted revision. Every problem is exit 2 with nothing made.
  2. Build. T is the tree of `merge --no-ff` of F into O in a temporary detached worktree of O in the real repository. M has T, the parents
     exactly (O, F), the caller as author and committer and the later committer date of O and F: the same call gives the same commit,
     whenever it is made. A conflict, or a source that is already merged, is `refused` (exit 1, nothing recorded).
     refs/check-record/preview/<32 random hex> keeps M until the verb exits, on every path, a signal included.
  3. The any-digest refusal (11.3) over (T, O, env): a fail under any checks digest, else an invalid one, else a busy one, is that word,
     and the message names the digest. A record of another commit than M under any of these digests is `refused`, since CI looks for the
     commit of each. Nothing is run, recorded or landed, and no key directory is made.
  4. Gate. gate.Gate configured on M and executed as run is. The refusal of another commit is applied again under the per-key lock,
     and with --remote to the fetched record ref too (Gate.guard). A verdict other than pass is that word (exit 1), and nothing is merged.
  5. Re-check. With --remote, the push and what CI will say of M (ci_look); records that would only make CI refuse an M that it accepts now
     stay in the ledger (judge). Then both refnames are resolved again, the key's verdict is verified again,
     and both refusals of step 3 are applied again: anything but a pass of M is `refused`. The pass of (T, O) stays in the ledger.
  6. Land. Every argument {expect-commit} of the merger is replaced by M and every {expect-base} by O. The merger builds nothing: it
     moves the target from O to M with a compare-and-swap. It runs outside the sandbox with the caller's environment minus every GIT_* and
     CHECK_RECORD_* variable; its standard output goes to standard error, so that the last line of standard output stays the status line.
  7. Confirm. When the merger exited non-zero and the target is still O, `refused`. When the target is M, `merged`, exit 0. Anything else
     is `mismatch`, exit 1.

Refs under refs/check-record/ of the real repository never take part in the re-check or the confirm (spec 6.2). Every git command on the
real repository runs through gate.git: the objects are read as stored, never a replacement.
A gate stopped by a signal exits 128 + the signal, with no status line but one printed before (it holds); a started merger may have
moved the target. The gate phase leaves what run leaves (its pending record, which a later run turns into an interrupted fail)."""
import os, re, secrets, shutil, subprocess, sys, tempfile, time  # noqa: E401

PREVIEW_PREFIX = 'refs/check-record/preview/'
MAX_MESSAGE = 1 << 20
MAX_AHEAD = 86400      # seconds that the source's committer date may lie ahead of the clock: every later merge would take the date over
MAX_DATE = (1 << 63) - 1     # git writes no commit object with a later one (fsck: badDateOverflow)
# The settings of the trial merge in its worktree: no hook (gate.git adds core.hooksPath=/dev/null), no rerere, no fsmonitor.
TRIAL_CONFIG = ['-c', 'rerere.enabled=false', '-c', 'rerere.autoUpdate=false', '-c', 'core.fsmonitor=false', '-c', 'merge.autoStash=false']
NONE_REMOTE = 'CI accepts no pass under the sandbox profile none: merge without --remote, or with a sandboxed profile (a key that has its pass stays as ' \
              'it is: then a new commit is needed)'


def read_message(G, path):
    """The bytes of --message-file, read once. Usage for a file that cannot be the message of a commit as it stands."""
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
    """`NAME <EMAIL>` of the caller from the git configuration, as bytes. Usage when there is none: git would guess one from the host."""
    rc, out, err = G.git(repo.path, '-c', 'user.useConfigOnly=true', 'var', 'GIT_COMMITTER_IDENT')
    m = re.fullmatch(rb'(.+ <[^<>\n]*>) \d+ [+-]\d{4}\n?', out) if rc == 0 else None
    if not m:
        raise G.Usage('the merge commit needs your name, and git has none: set user.name and user.email with git config (the GIT_* variables are not read)%s'
                      % (': ' + err.splitlines()[-1] if err else ''))
    return m.group(1)


def committer_date(repo, commit):
    """The seconds of COMMIT's committer date; 0 when there is none, or a negative one, and MAX_DATE + 1 for any that is far too
    large. git log gives nothing for some of these."""
    rc, out, _ = repo.gr.run('cat-file', 'commit', commit)
    if rc != 0:
        raise ValueError('the commit %s cannot be read' % commit)
    m = re.search(rb'^committer .*> *(\d+)(?: |$)', out.split(b'\n\n', 1)[0], re.M)
    n = m.group(1).lstrip(b'0') if m else b''
    return int(n or 0) if len(n) < 20 else MAX_DATE + 1      # int refuses a text of thousands of digits


def full_refname(G, repo, opt, name):
    """Spec 6.10: the full refname of the branch NAME given to OPT -> refs/heads/NAME. Usage for a name under refs/ but not refs/heads/,
    for one holding `..`, and for one that is not a valid refname."""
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
    """The commit a full refname names (rev-parse --verify --quiet REFNAME^{commit}), or None."""
    rc, out, _ = G.git(repo.path, 'rev-parse', '--verify', '--quiet', '--end-of-options', refname + '^{commit}')
    oid = out.decode('ascii', 'replace').strip() if rc == 0 else ''
    return oid or None


class Merge:
    """One merge (spec 12): the merge commit, the gate phase, the re-check, the landing and the confirm. cleanup() removes the preview
    worktree and the preview ref whatever happened."""

    def __init__(self, G, repo, o, into, frm, base, source, root, merger, who, message):
        self.G, self.repo, self.o = G, repo, o
        self.into, self.frm, self.base, self.source = into, frm, base, source
        self.root, self.merger, self.who, self.message = root, merger, who, message
        self.wt_parent = self.wt = self.wt_admin = None
        self.preview_ref = self.preview = None
        self.gate = self.g = None         # the gate while it may have something to clean up, and the same gate for what it wrote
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

    # -- step 2: the merge commit --------------------------------------------------------------------------------------------------------

    def build(self):
        """-> M, or (word, why) when there is none: `refused` for a conflict, a source already merged or one from the future, `error` otherwise."""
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
        # written as an object, not with git commit: no hook, setting or variable can change a byte of it
        who = b'%s %d +0000' % (self.who, date)
        data = b'tree %s\nparent %s\nparent %s\nauthor %s\ncommitter %s\n\n%s' % (T.encode(), O.encode(), F.encode(), who, who, self.message)
        rc, out, err = G.git(repo.path, 'hash-object', '-t', 'commit', '-w', '--stdin', data=data)
        M = out.decode('ascii', 'replace').strip()
        if rc != 0 or not M:
            return 'error', 'the merge commit cannot be written: %s' % (err or 'exit status %d' % rc)
        ref = PREVIEW_PREFIX + secrets.token_hex(16)      # not M: every call with the same values makes the same M
        try:
            with G.SIGNALS.held():
                repo.create_ref(ref, M)
                self.preview_ref, self.preview = ref, M
        except OSError as e:
            return 'error', 'cannot hold the merge commit: %s' % e
        self.remove_worktree()
        return M

    def remove_worktree(self):
        """The preview worktree and its administrative directory removed (worktree remove, else by hand)."""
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
        """Before the verb exits: the worktree removed, the preview ref deleted (compare-and-swap against M)."""
        self.remove_worktree()
        if self.preview_ref:
            with self.G.SIGNALS.held():
                why = self.repo.delete_ref(self.preview_ref, self.preview)
                if why:
                    self.say('the preview ref %s was not deleted: %s' % (self.preview_ref, why))
                self.preview_ref = None

    # -- steps 2 to 7 ---------------------------------------------------------------------------------------------------------------

    def any_digest(self, g):
        """Spec 11.3 over (T, O, env) -> (word, digest) or (None, None)."""
        return self.G.CR.any_digest(g.ledger, g.tree, g.base, g.env, g.trust, objects=g.repo.gr.subject)

    def other_commit(self, g, subjects, M, where, first=''):
        """Why the merge stops when a record of SUBJECTS ({commit: checks digests}) is one of another commit than M, or None. FIRST is what to
        look at before the ways out."""
        others = sorted(set(subjects) - {M})
        if not others:
            return None
        S, way = others[0], ''
        if all(g.contains(c) for c in others):
            return self.branch_tested(g, subjects, S, M, where)
        if len(subjects) == 1:
            way = 'When `qargi gate check --commit %s` says pass, that commit is the tested one and can be landed: git update-ref %s %s %s. Else ' \
                  % (S, self.into, S, self.base)
        return '%s has a record of the commit %s, not of the merge commit %s, under the checks digest %s, and CI looks for the commit of every record. %schange ' \
               'what is merged: a new commit on either branch gives a new key' % (where, S, M, min(subjects[S]), first + (way or 'To go on, '))

    def branch_tested(self, g, subjects, S, M, where):
        """other_commit for the commit S of an up-to-date branch, which is part of M. Every command in it has to work as things are: a `gate run
        --remote` on S is refused once a record names M, one on a merge commit writes nothing when the ledger has a verdict of M, and CI refuses S
        while the record ref names M."""
        out = '%s has a record of the commit %s, which is part of the merge commit %s and has its tree and base (checks digest %s). This verb lands only a ' \
              'commit that it tested itself. ' % (where, S, M, min(subjects[S]))
        land = 'move the target to it: git update-ref %s %%s %s' % (self.into, self.base)
        by_hand = 'Or make the merge commit with git merge --no-ff on a branch of its own at %s, gate it with `qargi gate run%s`, and move the target to ' \
                  'that. ' % (self.base, '' if g.remote is None else ' --remote %s' % g.remote)
        end = 'A new commit on either branch gives a new key'
        mine = self.G.CR.subject_commits(g.ledger, g.tree, g.base, g.env, skip=True)
        if g.remote is None:
            return out + 'When %s has its pass, %s. ' % (S, land % S) + ('' if M in mine else by_hand) + end
        try:
            there, S_ok, M_ok = self.on_remote(g, S, M)
        except (self.G.RemoteError, self.G.CR.UsageError, ValueError, OSError) as e:
            return out + 'What CI accepts on %s cannot be told now (%s), so call again when it can' % (g.remote, e)
        if S_ok:
            return out + 'CI accepts %s with the records on %s (checks digest %s), so %s. ' % (S, g.remote, S_ok, land % S) + ('' if M in mine else by_hand) + end
        if M in there:
            return out + 'CI refuses %s while the record ref of %s names %s, and ' % (S, g.remote, M) + \
                ('accepts that one (checks digest %s), so %s. ' % (M_ok, land % M) if M_ok else 'does not accept that one either as things are. ') + end
        c = S if set(mine) | set(there) <= {S} else M
        return out + 'CI does not accept %s with the records on %s. When its pass was made without --remote, a passing `qargi gate run --commit %s --remote ' \
                     '%s --checks FILE`, FILE being one with no verdict yet, brings it there. Then %s. ' % (S, g.remote, c, g.remote, land % c) + end

    def on_remote(self, g, S, M):
        """(the commits that the record ref names under (T, O, env) now, a checks digest with which CI accepts S, one with which it accepts M)."""
        CR = self.G.CR
        f = self.G.remote_fetch(self.repo, g.remote, g.tree)
        names = CR.mirror_subject_commits(f.mirror, g.base, g.env, 'the record ref', skip=True)

        def ok(c):
            digests = sorted({d for ds in names.values() for d in ds}, key=lambda d: (d != g.key.digest, d))
            return next((d for d in digests if self.repo.gr.ci(c, d, g.env, self.base, ref=f.tip)[0].accepted), None)
        return names, ok(S) if set(names) == {S} else None, ok(M) if M in names else None

    def ledger_other(self, g, M):
        """other_commit over the records of the ledger under (T, O, env)."""
        return self.other_commit(g, self.G.CR.subject_commits(g.ledger, g.tree, g.base, g.env), M, 'the ledger')

    def mirror_other(self, g, mirror, M):
        """other_commit over the records of the record ref under (T, O, env)."""
        where = 'the record ref refs/check-record/1/%s of %s' % (g.tree, g.remote)
        return self.other_commit(g, self.G.CR.mirror_subject_commits(mirror, g.base, g.env, where), M, where,
                                 'The same merge may have landed there already: fetch %s and look. ' % self.into)

    def under_lock(self, g, M):
        """Gate.guard: why this run must not go on, since what it pushes could block a commit that CI accepts now, or None."""
        try:
            return self.ledger_other(g, M) or (self.mirror_other(g, g.fetched.mirror, M) if g.fetched is not None else None)
        except (OSError, ValueError) as e:
            return 'the commits that the records of (%s, %s, %s) name cannot be read: %s' % (g.tree, g.base, g.env, e)

    def judge(self, g, M, checks, tip, joined, new):
        """Gate.judge: the ref TIP is to become JOINED, with the ledger's records NEW -> why they stay here, or None. They stay when CI accepts M
        now and would refuse it afterwards. A record that names a missing one is pushed all the same: CI has to see it."""
        def look(ref):
            ci = self.repo.gr.ci(M, g.key.digest, g.env, self.base, ref=ref, checks=checks)[0]
            return ci, ci.reasons + ci.notes if not ci.accepted else [x for x in [self.mirror_other(g, self.repo.gr.mirror(ref), M)] if x]
        try:
            if look(tip)[1]:
                return None
        except (self.G.CR.UsageError, ValueError, OSError):      # no decision, so nothing that this push could spoil
            return None
        ci, why = look(joined)
        if not why or ci.evidence:
            return None
        return '%s: CI accepts %s on refs/check-record/1/%s of %s as it is, and would refuse it with them. A later `qargi gate run --remote` that ' \
               'writes a record of this tree still pushes them, and blocks the commit then. Why: %s%s' \
               % (self.G.held(new), M, g.tree, g.remote, '; '.join(why)[:1000], self.G.listed(new))

    def ci_look(self, g, M, checks):
        """With --remote, before the landing: the missing records pushed (or held, see judge), the ref fetched again, and CI's own decision -> why CI
        would refuse M, or None."""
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
            if fetched.tip is None:             # GitRepo.ci would look at the local ref then
                return '%s has no refs/check-record/1/%s' % (g.remote, g.tree)
            if g.other:
                return self.mirror_other(g, fetched.mirror, M) or \
                    'the record ref changed while the merge looked at it, and the records of %s are not on it: call again' % M
            ci, _, _ = self.repo.gr.ci(M, g.key.digest, g.env, self.base, ref=fetched.tip, checks=checks)
            if ci.accepted:                     # GitRepo.ci finds a commit that only this repository holds, and CI does not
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
        # step 2: the merge commit
        got = self.build()
        if isinstance(got, tuple):
            return self.end(got[0], None, got[1])
        M = got
        self.say('merge commit %s (parents %s, %s): it is to be tested, and only this commit can land' % (M, O, F))
        if self.G.git(self.repo.path, 'config', '--type=bool', '--get', 'commit.gpgsign')[1].strip() == b'true':
            self.say('commit.gpgsign is set, but the merge commit of this verb is not signed')
        # the gate of M, configured (its trusted revision is M^1 = O)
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
        # step 3: the any-digest refusal, and the one of a record of another commit
        try:
            word, digest = self.any_digest(g)
            other = None if word else self.ledger_other(g, M)
            if not (word or other) and g.remote is not None and g.profile['id'] == 'none' \
                    and CR.verify_key(g.ledger, key, g.trust, objects=g.repo.gr.subject, checks=g.priv).verdict != 'pass':
                other = NONE_REMOTE           # before the key gets a pass that no profile can replace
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
        # step 4: the gate
        g.guard = lambda: self.under_lock(g, M)
        checks = g.priv.as_item10()           # execute removes the private copies
        g.judge = lambda tip, joined, new: self.judge(g, M, checks, tip, joined, new)
        word = g.execute()
        self.gate, self.passed = None, word == 'pass'
        if word != 'pass':
            return self.end(word, key, 'the gate of %s gave %s: nothing is merged' % (M, word))
        # step 5: what CI will say (it uses the network, so it comes first), then the re-check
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
            again, digest = self.any_digest(g)
            other = None if again else self.ledger_other(g, M)
        except (OSError, ValueError, CR.UsageError) as e:
            return self.end('refused', key, 'the verdict of the key cannot be verified again: %s' % e)
        if res.verdict != 'pass':
            return self.end('refused', key, 'the verdict of the key is %s on the re-check, not pass: nothing is merged' % res.verdict)
        if again:
            return self.end('refused', key, 'the checks digest %s of tree %s on base %s under env %s has the verdict %s on the re-check '
                                            '(spec 11.3): nothing is merged' % (digest, T, O, g.env, again))
        if other:
            return self.end('refused', key, other + '. Nothing is merged')
        # step 6: the landing
        argv = [{'{expect-commit}': M, '{expect-base}': O}.get(a, a) for a in self.merger]
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_') and not k.startswith('CHECK_RECORD_')}
        sys.stdout.flush()
        self.landing = M
        try:
            rc = subprocess.run(argv, env=env, stdout=sys.stderr.fileno()).returncode
        except OSError as e:
            self.say('the merger %s cannot be started: %s' % (argv[0], e.strerror or e))
            rc = 127
            self.landing = None
        # step 7: the confirm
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
        """What a signal left of the target. The merger is killed with the gate, but not when the signal came in the moment of its start, and not
        a program that it started."""
        if self.ended:
            return 'the status line was printed before, and it holds'
        if self.landing is None:
            return 'nothing is merged' + self.unpushed()
        now = resolve(self.G, self.repo, self.into)
        where = 'cannot be read, it was %s' % self.base if now is None else 'is still %s' % now if now == self.base else 'moved from %s to %s' % (self.base, now)
        return 'the landing had begun, and nothing is confirmed. %s %s. Look at it before you go on (the tested commit is %s); ' \
               'the merger, or a program that it started, may still move it' % (self.into, where, self.landing)

    def unpushed(self):
        """With --remote, what stopped() says of records whose push did not end."""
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
        """After a signal: the gate phase stopped as run stops it."""
        if self.gate is not None:
            self.gate.abandon()
            self.gate = None


def merge(G, o, merger):
    """The verb (spec 12). G is lib/gate.py as loaded (its Gate, git, Usage, status and SIGNALS), o the options, merger the argv after
    `--`. -> the exit status: 0 merged, 1 any other word, 128 + the signal when stopped. Raises gate.Usage (exit 2) for a usage or
    configuration error, before anything is made."""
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
        # spec 12 step 1: the configuration, checked by the one path run takes (gate.Gate.configure), with O as the trusted revision and
        # no subject yet; the gate checks it again on M, whose first parent is O. A problem is exit 2 with nothing made.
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
            except G.Terminated as t:          # a signal during the clean-up, deferred to its end
                rc = 128 + t.signum
    return rc
