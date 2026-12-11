#!/usr/bin/env python3
"""qargi gate merge: the merge flow of check-record/1 (spec section 12, with the any-digest refusal of 11.3), the verb behind
`qargi gate merge`. lib/gate.py parses the command line and calls merge(gate_module, opts, merger_argv) -> the exit status; the gate
phase runs through gate.Gate, exactly as `run` does (spec 6.1), with the preview commit as its subject.

  merge --repo DIR --into BRANCH --from BRANCH --checks FILE [--pin FILE]... [the options of run] -- MERGER ARGV...

The order (spec 12):
  1. Resolve. --into and --from are branches, resolved only as full refnames (refs/heads/NAME, spec 6.10): a name under refs/ but not
     refs/heads/, or one holding `..`, is refused, and a tag or a remote ref of the same short name is never used. O and F are their
     commits. The merger argv must hold the argument {expect-tree}. The configuration is checked as run checks it (spec 6.1 step 3),
     with O as the trusted revision. Every problem here is exit 2 with nothing made: no preview, no ledger change, no status line.
  2. Preview. M, the merge commit with parents exactly (O, F), is built by `merge --no-ff` in a temporary detached worktree of O in the
     real repository, with hooks, rerere, fsmonitor, signing and the autostash off. A conflict, or a source that is already merged, is
     `refused` (exit 1, nothing recorded). refs/check-record/preview/<M> keeps M reachable from the moment it exists (it is created,
     compare-and-swap against the zero oid, before the worktree that holds M as its HEAD is removed) until the verb exits, on every
     path, a signal included; it is then deleted with a compare-and-swap against M. T is the tree of M.
  3. The any-digest refusal (11.3) over (T, O, env): a fail under any checks digest, else an invalid one, else a busy one, is that word
     (exit 1), and the message names the digest that decided. Nothing is run, recorded or landed, and no key directory is made.
  4. Gate. gate.Gate configured on M (its key is (T, O, digest, env), its trusted revision M^1 = O) and executed as run is: the fetch,
     the per-key lock, the verdict, the subject ref refs/check-record/subject/<run id>, the pending record, the private clone, the steps
     and the final record. A verdict other than pass is that word (exit 1), and nothing is merged.
  5. Re-check. Both refnames are resolved again: if O or F moved, `refused`. The key's verdict is verified again, signatures included,
     and the any-digest refusal is applied again (a fail of another digest that appeared during the gate refuses as well): anything but
     pass is `refused`. The pass of (T, O) stays in the ledger whatever happens after it.
  6. Land. Every argument {expect-tree} of the merger is replaced by T and every {expect-base} by O, and the merger runs outside the
     sandbox with the caller's environment minus every GIT_* and CHECK_RECORD_* variable; its standard output goes to this verb's
     standard error, so that the last line of standard output stays the status line.
  7. Confirm. When the merger exited non-zero and the target is still O, `refused`. Otherwise the target must be a commit N with
     tree(N) = T and parents exactly (O, F): `merged`, exit 0. Anything else is `mismatch`, exit 1: the branch holds an ungated tree.

Refs under refs/check-record/ of the real repository never take part in the re-check or the confirm (spec 6.2): only the two branch
refs are read. Every git command on the real repository runs with every GIT_* variable removed and core.hooksPath=/dev/null (gate.git).
A gate stopped by SIGTERM, SIGINT or SIGHUP exits 128 + the signal with no status line; the preview ref and the worktree are removed,
and the gate phase leaves what run leaves (its pending record, which a later run turns into an interrupted fail)."""
import os, shutil, subprocess, sys, tempfile  # noqa: E401

PREVIEW_PREFIX = 'refs/check-record/preview/'
EXPECT_TREE, EXPECT_BASE = '{expect-tree}', '{expect-base}'
# The settings of the preview merge in its worktree: no hook (gate.git adds core.hooksPath=/dev/null), no rerere, no fsmonitor, no
# signature, a fixed identity (the preview's identity and dates are no part of the key; only its tree and parents are).
PREVIEW_CONFIG = ['-c', 'rerere.enabled=false', '-c', 'rerere.autoUpdate=false', '-c', 'core.fsmonitor=false',
                  '-c', 'commit.gpgSign=false', '-c', 'merge.autoStash=false', '-c', 'user.useConfigOnly=false',
                  '-c', 'user.name=check-record preview', '-c', 'user.email=preview@check-record.invalid']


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


def configuration(G, repo, o, base):
    """Spec 12 step 1: the configuration checked as run checks it (spec 6.1 steps 2 and 3), with BASE (O, the target's head) as the
    trusted revision. It is checked again by gate.Gate.configure on the preview commit, whose first parent is O, so the trusted revision
    is the same; this check comes first so that a configuration problem is exit 2 before anything is made. -> the private root.
    Raises gate.Usage, check_record.UsageError or gate_sandbox.Refused (all exit 2)."""
    CR, GS = G.CR, G.GS
    ledger_root = os.path.abspath(o.get('--ledger') or G.default_ledger())
    root = CR.check_private_root(CR.private_root(o.get('--private-root')), [ledger_root, repo.top, repo.common])
    priv = CR.make_private(root, o['--checks'], o.get('--pin', []))
    trust = None
    try:
        keyfile = CR.key_path(o.get('--key'), default=G.default_key())
        signer = CR.Signer(keyfile)
        signer.probe()
        d = CR.trust_dir(o.get('--trust'))
        trust = CR.Trust.from_dir(d) if d else repo.gr.trust(base)
        trust.require_signer(signer)
        env = o.get('--env') or 'none'
        _, tree, _ = repo.subject(base)
        CR.check_key(CR.Key(tree, base, priv.digest, env))       # the env id's form; the key itself is the preview's
        trust.require_env(env)
        profiles_dir = os.path.abspath(o.get('--profiles') or G.default_profiles())
        profile, _, profile_sha = GS.load_profile(o.get('--sandbox') or 'default', profiles_dir)
        trust.require_profile(profile['id'], profile_sha)
        xdg = os.environ.get('XDG_RUNTIME_DIR') or None
        protected = GS.protected_paths(key_file=keyfile, ledger=ledger_root, profiles_dir=profiles_dir, private_dir=priv.dir,
                                       repo_worktree=repo.top, common_git_dir=repo.common, xdg_runtime_dir=xdg,
                                       state_dirs=GS.qargi_state_dirs())
        GS.check_bind_paths(profile, os.environ.get('HOME'), protected, xdg or '')
        GS.check_binds_exist(profile)
        GS.refuse_root(profile)
        GS.check_available(profile, priv.dir, home=os.environ.get('HOME'), xdg_runtime_dir=xdg or '')
        if o.get('--remote') and G.record_refs() is None:
            raise G.Usage('--remote needs lib/gate_refs.py (the record refs), which this checkout does not hold')
        G._instance_id()
    finally:
        if trust is not None:
            trust.close()
        CR.remove_private(priv.dir)
    return root


class Merge:
    """One merge (spec 12): the preview, the gate phase, the re-check, the landing and the confirm. cleanup() removes the preview
    worktree and the preview ref whatever happened."""

    def __init__(self, G, repo, o, into, frm, base, source, root, merger):
        self.G, self.repo, self.o = G, repo, o
        self.into, self.frm, self.base, self.source = into, frm, base, source
        self.root, self.merger = root, merger
        self.wt_parent = self.wt = self.wt_admin = None
        self.preview_ref = self.preview = None
        self.gate = None

    def say(self, msg):
        self.G.say(msg)

    def end(self, word, key=None, why=None):
        if why:
            self.say(why)
        self.G.status(word, key)
        return 0 if word == 'merged' else 1

    # -- step 2: the preview --------------------------------------------------------------------------------------------------------

    def make_preview(self):
        """-> M, or (word, why) when there is no preview: `refused` for a conflict or a source already merged, `error` otherwise."""
        G, repo, O, F = self.G, self.repo, self.base, self.source
        rc, _, _ = G.git(repo.path, 'merge-base', '--is-ancestor', F, O)
        if rc == 0:
            return 'refused', '%s (%s) is already merged into %s (%s): already up to date' % (self.frm, F, self.into, O)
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
        msg = 'check-record/1 preview: merge %s into %s' % (self.frm, self.into)
        rc, _, err = G.git(wt, *(PREVIEW_CONFIG + ['merge', '--no-ff', '--no-edit', '--no-squash', '--no-verify-signatures',
                                                   '--no-gpg-sign', '--no-rerere-autoupdate', '--no-log', '--no-stat', '-q', '-m', msg,
                                                   '--end-of-options', F]))
        if rc != 0:
            urc, unmerged, _ = G.git(wt, 'ls-files', '--unmerged', '-z')
            if urc == 0 and unmerged:
                return 'refused', 'the merge of %s (%s) into %s (%s) conflicts' % (self.frm, F, self.into, O)
            return 'error', 'the preview merge of %s into %s failed: %s' % (self.frm, self.into, err or 'exit status %d' % rc)
        rc, out, err = G.git(wt, 'rev-parse', '--verify', '--quiet', 'HEAD^{commit}')
        M = out.decode('ascii', 'replace').strip() if rc == 0 else ''
        if not M:
            return 'error', 'the preview worktree has no HEAD after the merge: %s' % (err or 'exit status %d' % rc)
        if M == O:
            return 'refused', '%s (%s) is already merged into %s (%s): already up to date' % (self.frm, F, self.into, O)
        s = repo.gr.subject(M)
        if s is None or s[2] != [O, F]:
            return 'error', 'the preview merge %s does not have the parents (%s, %s)' % (M, O, F)
        ref = PREVIEW_PREFIX + M
        try:
            with G.SIGNALS.held():
                repo.create_ref(ref, M)
                self.preview_ref, self.preview = ref, M
        except OSError as e:
            return 'error', 'cannot hold the preview: %s' % e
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

    def run(self):
        G, CR, GS = self.G, self.G.CR, self.G.GS
        O, F = self.base, self.source
        # step 2: the preview
        got = self.make_preview()
        if isinstance(got, tuple):
            return self.end(got[0], None, got[1])
        M = got
        # the gate of M, configured (its trusted revision is M^1 = O)
        g = G.Gate(self.o, verb='merge')
        self.gate = g
        try:
            g.configure(commit=M)
        except (G.Usage, CR.UsageError, GS.Refused) as e:
            g.close()
            self.gate = None
            raise G.Usage(str(e))
        key, T = g.key, g.tree
        if g.base != O or g.parents != [O, F]:
            g.close()
            self.gate = None
            return self.end('error', key, 'the preview %s does not have the parents (%s, %s)' % (M, O, F))
        # step 3: the any-digest refusal
        try:
            word, digest = self.any_digest(g)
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
        # step 4: the gate
        word = g.execute()
        self.gate = None
        if word != 'pass':
            return self.end(word, key, 'the gate of the preview %s gave %s: nothing is merged' % (M, word))
        # step 5: the re-check
        O2, F2 = resolve(G, self.repo, self.into), resolve(G, self.repo, self.frm)
        if O2 != O or F2 != F:
            moved = ['%s moved from %s to %s' % (r, a, b or '(gone)') for r, a, b in ((self.into, O, O2), (self.frm, F, F2)) if a != b]
            return self.end('refused', key, '%s during the gate: nothing is merged (the pass of the tree %s on %s stays in the ledger)'
                            % ('; '.join(moved), T, O))
        try:
            res = CR.verify_key(g.ledger, key, g.trust, objects=g.repo.gr.subject)
            again, digest = self.any_digest(g)
        except (OSError, ValueError, CR.UsageError) as e:
            return self.end('refused', key, 'the verdict of the key cannot be verified again: %s' % e)
        if res.verdict != 'pass':
            return self.end('refused', key, 'the verdict of the key is %s on the re-check, not pass: nothing is merged' % res.verdict)
        if again:
            return self.end('refused', key, 'the checks digest %s of tree %s on base %s under env %s has the verdict %s on the re-check '
                                            '(spec 11.3): nothing is merged' % (digest, T, O, g.env, again))
        # step 6: the landing
        argv = [T if a == EXPECT_TREE else O if a == EXPECT_BASE else a for a in self.merger]
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_') and not k.startswith('CHECK_RECORD_')}
        sys.stdout.flush()
        try:
            rc = subprocess.run(argv, env=env, stdout=sys.stderr.fileno()).returncode
        except OSError as e:
            self.say('the merger %s cannot be started: %s' % (argv[0], e.strerror or e))
            rc = 127
        # step 7: the confirm
        N = resolve(G, self.repo, self.into)
        if rc != 0 and N == O:
            return self.end('refused', key, 'the merger exited %d and %s is still %s: nothing is merged' % (rc, self.into, O))
        s = self.repo.gr.subject(N) if N else None
        if s is not None and s[1] == T and s[2] == [O, F]:
            return self.end('merged', key)
        if N is None:
            what = '%s no longer exists' % self.into
        elif N == O:
            what = 'the merger exited 0 but %s is still %s' % (self.into, O)
        else:
            what = '%s is now %s, with the tree %s and the parents (%s), not the gated tree %s with the parents (%s, %s): ' \
                   'the branch holds an ungated tree' % (self.into, N, s[1] if s else '?', ', '.join(s[2]) if s else '?', T, O, F)
        return self.end('mismatch', key, 'mismatch: %s (the merger exited %d)' % (what, rc))

    def abandon(self):
        """After a signal: the gate phase stopped as run stops it."""
        if self.gate is not None:
            self.gate.abandon()
            self.gate = None


def merge(G, o, merger):
    """The verb (spec 12). G is lib/gate.py as loaded (its Gate, git, Usage, status and SIGNALS), o the options, merger the argv after
    `--`. -> the exit status: 0 merged, 1 any other word, 128 + the signal when stopped. Raises gate.Usage (exit 2) for a usage or
    configuration error, before anything is made."""
    if EXPECT_TREE not in merger:
        raise G.Usage('the merger command after -- must hold the argument %s' % EXPECT_TREE)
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
        root = configuration(G, repo, o, base)
        m = Merge(G, repo, o, into, frm, base, source, root, merger)
        rc = m.run()
    except G.Terminated as t:
        if m is not None:
            m.abandon()
        G.say('stopped by signal %d: nothing is merged' % t.signum)
        rc = 128 + t.signum
    finally:
        if m is not None:
            try:
                with G.SIGNALS.held():
                    m.cleanup()
            except G.Terminated as t:          # a signal during the clean-up, deferred to its end
                rc = rc if rc is not None and rc >= 128 else 128 + t.signum
    return rc
