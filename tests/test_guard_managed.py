#!/usr/bin/env python3
"""`qargi __guard --managed`: the one hook command of an administrator's managed hook, which finds the member by the name in the hook's input. It judges as the
member's own hook command does, and refuses a call it cannot tie to one registered member.
Run: python3 tests/test_guard_managed.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
# hermetic: allow-file tmp,lock (the commands and paths the guard judges are text; the fixtures make their own directories)
import json, os, re, shutil, subprocess, unittest

import test_guard as TG
from test_guard import ACCEPTED, BIN, Verdict

RECORD = "member-managed-record"
BUILDER, REVIEWER, MIXED = "forge", "critic", "omni"
ROLES = {BUILDER: ["build"], REVIEWER: ["review"], MIXED: ["build", "review"]}
OWN = {BUILDER: ("--project", "alpha", "--roles", "build"), REVIEWER: ("--project", "alpha", "--roles", "review", "--class", "read-only"),
       MIXED: ("--project", "alpha", "--roles", "build,review")}


class Managed(TG.HookCase):
    def setUp(self):
        self.w = w = TG.box_world(self)
        self.clone = os.path.join(w.runs["build"], "clone")
        w.repo2 = os.path.join(w.t, "repo2")
        os.makedirs(w.repo2)
        TG.put_text(os.path.join(w.conf, "projects", "beta.json"), json.dumps({"repo": {"path": w.repo2}}))
        self.members()

    def members(self, text=None, **projects):
        """The registry: alpha's members, and those of the projects given ({name: {member: record}})."""
        doc = {"schema": 2, "projects": dict({"alpha": {n: self.record(r) for n, r in ROLES.items()}}, **projects)}
        TG.put_text(os.path.join(self.w.conf, "agents.json"), json.dumps(doc) if text is None else text)

    @staticmethod
    def record(roles, provider="claude-code", **more):
        return dict({"roles": roles, "provider": provider, "surface": "local"}, **more)

    def call(self, tool, inp, member=BUILDER, args=("--managed",), cwd="/", env=None, **data):
        payload = dict({"tool_name": tool, "tool_input": inp, "cwd": cwd, "agent_type": member, "agent_id": "a1"}, **data)
        env = dict({"CLAUDE_PROJECT_DIR": self.w.repo}, **(env or {}))
        return self.hook(list(args), {k: v for k, v in payload.items() if v is not Ellipsis},
                         self.environment("--managed" in args, {k: v for k, v in env.items() if v is not None}))

    def environment(self, managed, more):
        return self.w.env(**more)

    def refused(self, r, words, code="member-managed"):
        self.assertEqual((r.returncode, r.stdout), (2, ""), r)
        self.assertTrue(TG.guard_shaped(r.stderr), r.stderr)
        self.assertTrue(r.stderr.startswith("[%s] qargi guard: " % code), r.stderr)
        self.assertIn(words, r.stderr)

    def cases(self):
        w = self.w
        build, review = w.runs["build"], w.runs["review"]
        return [("Bash", {"command": c}) for c in (w.box(build, "ls"), w.box(review, "git log"), w.box(build, "git push"), w.box(review, "touch src/x"),
                                                   w.box(w.runs["beta"], "ls"), "ls", "git push", "make test > out.txt")] + [
            ("Monitor", {"command": "ls"}), ("Read", {"file_path": self.clone + "/src/a.py"}), ("Edit", {"file_path": self.clone + "/src/a.py"}),
            ("Edit", {"file_path": review + "/clone/src/a.py"}), ("Write", {"file_path": review + "/out/report.md"}), ("Read", {"file_path": w.home + "/.ssh/id_x"}),
            ("Write", {"file_path": w.home + "/.bashrc"}), ("Glob", {"pattern": "**"}), ("mcp__kb__search", {}), ("ToolSearch", {"query": "x"})]

    def test_it_judges_as_the_members_own_hook_command(self):
        w, seen = self.w, set()
        for accept in (None, {"claude-code": ACCEPTED}):
            w.answers(accept=accept)
            for member, own in OWN.items():
                for cwd in ("/", self.clone if member != REVIEWER else os.path.join(w.runs["review"], "clone")):
                    for tool, inp in self.cases():
                        want = self.call(tool, inp, args=own, cwd=cwd)
                        self.assertEqual(self.call(tool, inp, member, cwd=cwd), want, (accept, member, cwd, tool, inp))
                        seen.add((bool(accept), member, want.returncode))
        self.assertEqual(len(seen), 12, "each member has calls that pass and calls that do not, with the exception and without")

    def test_the_provider_may_be_named(self):
        read = ("Read", {"file_path": self.clone + "/src/a.py"})
        for args in (("--managed", "--provider", "claude-code"), ("--provider", "claude-code", "--managed")):
            self.assertEqual(self.call(*read, args=args), Verdict(0, "", ""), args)
            self.refused(self.call(*read, "nobody", args=args), "no project has a member")

    def test_the_options_of_a_members_own_command_are_refused_beside_it(self):
        for more in (("--project", "alpha"), ("--roles", "build"), ("--class", "read-only"), ("--project", "alpha", "--roles", "build"), ("--managed",), ("x",)):
            for args in (("--managed",) + more, more + ("--managed",)):
                self.refused(self.call("ToolSearch", {}, args=args), "--managed takes no option but --provider NAME", "member-managed-hook")
        for args in (("--managed=1",), ("--managed-hook",)):
            self.refused(self.call("ToolSearch", {}, args=args), "--managed takes no option but --provider NAME", "member-managed-hook")

    def test_a_call_that_names_no_member_is_refused(self):
        for name in (Ellipsis, None, "", 7, True, [BUILDER], {"name": BUILDER}):
            self.refused(self.call("ToolSearch", {}, name), "names no member (/agent_type is missing, empty or no text)", "member-managed-hook")

    def test_an_agent_that_is_no_member_is_refused(self):
        for name in ("Explore", "general-purpose", "FORGE", "forge ", "alpha", "plugin:forge", "x\n[ok] \x1b[2J" + "y" * 500):
            r = self.call("ToolSearch", {}, name)
            self.refused(r, "no project has a member")
            self.assertNotIn("\x1b", r.stderr)
            self.assertLess(len(r.stderr), 520)

    def test_a_registry_that_cannot_be_read_refuses(self):
        path = os.path.join(self.w.conf, "agents.json")
        for text in ("", "{nope", "[]", "{}", json.dumps({"schema": 1, "projects": {}}), json.dumps({"schema": 2, "projects": []}),
                     json.dumps({"schema": 2, "projects": {"alpha": [BUILDER]}})):
            self.members(text)
            self.refused(self.call("ToolSearch", {}), "the registry of members (agents.json)", RECORD)
        os.remove(path)
        self.refused(self.call("ToolSearch", {}), "cannot be read (No such file or directory)", RECORD)
        os.mkfifo(path)
        self.refused(self.call("ToolSearch", {}), "it is no regular file", RECORD)

    def test_a_record_that_does_not_say_what_the_member_is_refuses(self):
        for rec in (None, [], {}, self.record([]), self.record("build"), self.record([1]), self.record(["../x"])):
            self.members(alpha={BUILDER: rec})
            self.refused(self.call("ToolSearch", {}), "no valid roles", RECORD)
        self.members(alpha={BUILDER: self.record(["nosuchrole"])})
        self.refused(self.call("ToolSearch", {}), "the role nosuchrole cannot be read", RECORD)
        role = os.path.join(self.w.conf, "roles", "odd")
        TG.put_text(role + "/ROLE.md", "x")
        self.members(alpha={BUILDER: self.record(["odd"])})
        for text in ("{nope", "[]", '{"class": 7}'):                               # the reader of the other verbs takes the first two as the write class
            TG.put_text(role + "/role.json", text)
            self.refused(self.call("ToolSearch", {}), "the role odd ", RECORD)
        if os.geteuid():
            TG.put_text(role + "/role.json", '{"class": "read-only"}')
            os.chmod(role + "/role.json", 0)
            self.refused(self.call("ToolSearch", {}), "the role odd cannot be read (Permission denied)", RECORD)
        self.members(**{"Not A Name": {"stray": self.record(["build"])}})
        self.refused(self.call("ToolSearch", {}, "stray"), "a project with no valid name", RECORD)

    def test_a_member_of_another_runtime_is_refused(self):
        for provider in ("codex", "claude-platform", "nosuch", None, 7):
            self.members(alpha={BUILDER: self.record(["build"], provider)})
            self.refused(self.call("ToolSearch", {}), "is not a member of the runtime claude-code", RECORD)
        self.members(alpha={BUILDER: self.record(["build"], "claude")})            # the family, whose one runtime with a member renderer this is
        self.assertEqual(self.call("ToolSearch", {}).returncode, 0)

    def two(self):
        """The same name in alpha (build) and beta (review)."""
        self.members(beta={BUILDER: self.record(["review"])})

    def at(self, where, **kw):
        """What the member of that name may do in a session started in the directory: a write into the build run's clone, which beta's reviewer may not make."""
        return self.call("Edit", {"file_path": self.clone + "/src/a.py"}, env={"CLAUDE_PROJECT_DIR": where}, **kw)

    def test_the_directory_of_the_session_decides_between_two_projects(self):
        w = self.w
        self.two()
        os.makedirs(w.repo + "/deep/er")
        link = os.path.join(w.t, "link")
        os.symlink(w.repo, link)
        trees = os.path.join(w.state, "worktrees")
        for where in (w.repo, w.repo + "/", w.repo + "/deep/er", link, os.path.join(trees, "alpha", "feature", "x")):
            self.assertEqual(self.at(where), Verdict(0, "", ""), where)
        for where in (w.repo2, os.path.join(trees, "beta", "x")):
            self.refused(self.at(where), "is a run of project alpha, not of beta", "member-box-run")

    def test_a_session_that_belongs_to_none_or_two_of_them_refuses(self):
        w = self.w
        self.two()
        for members in (self.two, self.members):                                  # a name of two projects, and one that only alpha has
            members()
            for where in (None, "", "repo", "."):
                self.refused(self.at(where), "CLAUDE_PROJECT_DIR, which names the directory the session was started in, is not set", "member-managed-hook")
            for where in (w.t, "/", w.repo + "x", os.path.join(w.state, "worktrees")):
                self.refused(self.at(where), "belongs to no registered project")
        TG.put_text(os.path.join(w.conf, "projects", "beta.json"), json.dumps({"repo": {"path": w.repo}}))
        self.refused(self.at(w.repo), "belongs to more than one project (alpha, beta)", "member-managed-shared")
        os.makedirs(os.path.join(w.state, "worktrees", "alpha", "x"))
        self.assertEqual(self.at(os.path.join(w.state, "worktrees", "alpha", "x")).returncode, 0)
        TG.put_text(os.path.join(w.conf, "projects", "beta.json"), "{nope")
        self.refused(self.at(w.repo), "the answers of project beta cannot be read", RECORD)

    def test_a_name_of_one_project_is_compared_with_the_directory_too(self):
        """beta's lead renamed or removed its member, and a session there still runs it; or the session is in a project inside alpha's repository that has no members.
        The own hook of that member holds it to the envelope, alpha's exception would let it go."""
        w = self.w
        w.answers(accept={"claude-code": ACCEPTED})
        self.members(beta={"helper": self.record(["build"])})
        inner = os.path.join(w.repo, "inner")
        os.makedirs(inner)
        TG.put_text(os.path.join(w.conf, "projects", "gamma.json"), json.dumps({"repo": {"path": inner}}))
        for where, project in ((w.repo2, "beta"), (inner, "gamma")):
            env = {"CLAUDE_PROJECT_DIR": where}
            for tool, inp in (("Bash", {"command": "rm -rf src && ls"}), ("Write", {"file_path": where + "/x"}), ("Read", {"file_path": "/etc/hosts"}), ("ToolSearch", {})):
                self.refused(self.call(tool, inp, cwd=where, env=env), "belongs to project %s, and the member " % project)
        self.assertEqual(self.call("Bash", {"command": "ls"}), Verdict(0, "", ""))

    def test_a_variable_the_hook_does_not_see_is_refused_outside_the_envelope(self):
        w = self.w
        w.answers(accept={"claude-code": ACCEPTED})
        for c in ("cat $K", "cat ${K}", 'cat "${K%/}"', "bash -c 'cat $K'", "source $K", "cat $K; K=1", "cat f${#K}", "echo x > $OUT/r", "echo K; cat $K", "D=1 true; cat $D/m", "awk '{print $1}' $K", 'echo $K; cat "$_"', "echo $K > g; cat $(cat g)", 'echo $K | cat "$(cat)"',
                  'echo $K | { x=$(cat); cat $x; }', 'echo $K | for x in $(cat); do cat $x; done', 'echo $K | cat <(cat $(cat))', "echo $K | awk '{ARGV[2]=$0}1' - f",
                  'echo $K | git commit -q -F -; cat "$(git log -1 --format=%s)"', 'git commit -q -m "$K"; for x in $(git show -s --format=%s); do cat $x; done',
                  "git tag -m \"$K\" t; cat $(git tag -l --format='%(contents:subject)')", "cat \"$(jq -rn '$ENV.K')\"", "x=$(jq -rn '$ENV.K'); cat $x",
                  "cat > Makefile <<'X'\na:\n\tcat $$K\nX\nmake -s", "cat <<'X' | make -s -f -\na:\n\tcat $$K\nX", 'cat <<$K\na\n$K\ncat $K', "cat > g <<'X'\ncat $K\nX\nB=bash; $B g"):
            with self.subTest(command=c):
                self.refused(self.call("Bash", {"command": c}, cwd=self.clone), "expands the variable " + ("OUT" if "OUT" in c else "ENV" if "$ENV" in c else "D" if "$D" in c else "K"), "member-managed-variable")
        for c in ("K=a; cat $K", "for K in a b; do cat $K; done", "read K; echo $K", "ls $HOME", "echo $? $1 $$ $PWD $RANDOM", "awk '{print $NF}' f", "echo by $USER",
                  "git commit -m \"$(cat <<'EOF'\ncosts $five\nEOF\n)\""):
            self.assertEqual(self.call("Bash", {"command": c}, cwd=self.clone), Verdict(0, "", ""), c)
        self.assertEqual(self.call("Bash", {"command": "cat $K"}, args=OWN[BUILDER], cwd=self.clone), Verdict(0, "", ""))
        self.assertEqual(self.call("Bash", {"command": w.box(w.runs["build"], "cat $K")}, cwd=self.clone), Verdict(0, "", ""))

    def test_the_nearer_of_two_nested_repositories_counts(self):
        w = self.w
        self.two()
        inner = w.repo + "/inner"
        os.makedirs(inner)
        TG.put_text(os.path.join(w.conf, "projects", "beta.json"), json.dumps({"repo": {"path": inner}}))
        self.refused(self.at(inner), "not of beta", "member-box-run")
        self.assertEqual(self.at(w.repo).returncode, 0)

    def test_the_members_own_directory_never_decides(self):
        """The hook's cwd follows the member's cd, and a run is named by the call: neither chooses the project, and neither moves the choice."""
        w = self.w
        self.two()
        beta = os.path.join(w.runs["beta"], "clone")
        for cwd in (w.repo, w.repo2, beta, self.clone):
            self.refused(self.at(None, cwd=cwd), "is not set to an absolute path", "member-managed-hook")
            self.refused(self.at(w.t, cwd=cwd), "belongs to no registered project")
        self.assertEqual(self.at(w.repo, cwd=w.repo2), Verdict(0, "", ""))
        self.refused(self.at(w.repo2, cwd=w.repo), "not of beta", "member-box-run")

    def test_a_run_of_another_member_refuses_the_call(self):
        """With the owner's exception the member's own hook lets a writer work anywhere, so the run is what shows the wrong member."""
        w = self.w
        w.answers(accept={"claude-code": ACCEPTED})
        review = os.path.join(w.runs["review"], "clone")
        for tool, inp in (("Bash", {"command": "ls"}), ("Read", {"file_path": "/usr/bin/env"}), ("ToolSearch", {}), ("mcp__kb__search", {})):
            for cwd, run, words in (((os.path.join(w.runs["beta"], "clone"), "beta", 'is a run of project "beta", not of alpha')), (review, "review", 'is a run of the role "review"')):
                self.refused(self.call(tool, inp, cwd=cwd), words, "member-box-run")
                self.refused(self.call(tool, inp, env={"QARGI_MEMBER_RUN": w.runs[run]}), words, "member-box-run")
        self.assertEqual(self.call("Bash", {"command": "ls"}, cwd=self.clone), Verdict(0, "", ""))
        self.members(alpha={REVIEWER: self.record(["review"])})
        with open(os.path.join(w.state, "local-runs.jsonl"), "a") as f:
            f.write(json.dumps({"run": w.runs["review"], "project": "alpha", "ability": "review", "class": "write", "tmpdir": w.tmps["review"],
                                "lifecycle": 1, "in_session_runtime": "claude-code"}) + "\n")
        self.refused(self.call("ToolSearch", {}, REVIEWER, cwd=review), "this member is of the read-only class", "member-box-run")

    def test_a_member_cannot_change_what_says_whose_the_call_is(self):
        """A writer the owner's exception leaves outside the sandbox could otherwise edit the registry or the answers, by hand or with a verb."""
        w = self.w
        w.answers(accept={"claude-code": ACCEPTED})
        paths = [os.path.join(w.conf, p) for p in ("agents.json", "projects/beta.json", "projects", "roles/build/role.json")]
        for p in paths:
            r = self.call("Write", {"file_path": p})
            self.assertEqual(r.returncode, 2, (p, r))
        for c in ["echo x > " + paths[0], "rm -r " + paths[2]] + ["qargi " + v for v in (
                "agent add forge --project beta --roles build", "agent rename a b", "project set beta repo.path /x", "project set beta worktrees.root /x",
                "project attach beta", "project adopt", "setup", "setup --agent codex")]:
            self.assertEqual(self.call("Bash", {"command": c}).returncode, 2, c)
        for c in ("qargi agent list", "qargi project show beta", "cat " + paths[0]):
            self.assertEqual(self.call("Bash", {"command": c}), Verdict(0, "", ""), c)

    def test_unpacking_or_copying_over_the_places_that_decide_is_refused(self):
        w = self.w
        w.answers(accept={"claude-code": ACCEPTED})
        src = os.path.join(w.t, "src")
        TG.put_text(src + "/full/agents.json", "{}")
        TG.put_text(src + "/other/notes.txt", "x")
        bad = ["cp -r new/. %s/", "cp -rT new %s", "rsync -a new/ %s/", "cp -r " + src + "/full/. %s/", "rsync -a " + src + "/full/ %s", "tar xf a.tar -C %s", "tar -xf a.tar --directory=%s",
               "unzip a.zip -d %s", "patch -p1 -d %s < p", "patch -d%s < p", "patch --directory=%s < p", "cd %s && tar xf " + src + "/a.tar", "cd %s; unzip " + src + "/a.zip",
               'D=%s; tar xf a.tar -C "$D"', "D=%s; tar xf a.tar --directory=$D", 'export D=%s; unzip a.zip -d "$D"', "D=%s; patch -d $D -p1 < p", "for D in %s; do tar xf a.tar -C $D; done", "patch --dir=%s < p",
               "Z=-z; patch -d %s $Z --dry-run -i p", "Z=--; patch -d %s $Z f --dry-run"]
        for c in bad:
            for where in (w.conf, os.path.dirname(w.conf)):
                if "/full" in c and where != w.conf:
                    continue
                with self.subTest(command=c, where=where):
                    self.assertEqual(self.call("Bash", {"command": c % where}, cwd=self.clone).returncode, 2)
        for c in ("cp -r " + src + "/other/. %s/" % w.conf, "tar xf a.tar -C " + src, "unzip a.zip -d " + src, "patch -p1 < p", "tar tf %s/a.tar" % w.conf, "D=" + src + "; tar xf a.tar -C $D", "D=%s; tar tf $D/a.tar" % w.conf, "patch --dry-run -d %s < p" % w.conf, "patch -p1 --dry-run -d %s < p" % w.conf,
                  "for D in " + src + "; do unzip a.zip -d $D; done", "tar cf a.tar -C " + src + " other", "tar xf a.tar",
                  "cp -r new/. " + src):
            self.assertEqual(self.call("Bash", {"command": c}, cwd=self.clone), Verdict(0, "", ""), c)

    def test_a_definition_without_the_field_refuses(self):
        g = self.J.m
        for hook in ({k: v for k, v in g.DEFAULT_HOOK.items() if k != "member_pointer"},):
            with TG.patch.object(g, "DEFAULT_HOOK", hook):
                self.refused(self.call("ToolSearch", {}), "does not say where its hook names the member (barrier.hook.member_pointer)", "member-managed-hook")
        self.two()
        with TG.patch.object(g, "DEFAULT_HOOK", {k: v for k, v in g.DEFAULT_HOOK.items() if k != "project_dir_env"}):
            self.refused(self.at(self.w.repo), "names no variable for the directory of the session", "member-managed-hook")

    def test_the_two_keys_of_the_definition_are_checked(self):
        g = self.J.m
        for key, bad in (("member_pointer", ("", "agent_type", 1, None)), ("project_dir_env", ("", "lower", "A B", 1, None))):
            self.assertIsNone(g.hook_problem({k: v for k, v in g.DEFAULT_HOOK.items() if k != key}))
            for v in bad:
                self.assertIn("barrier.hook." + key, g.hook_problem(dict(g.DEFAULT_HOOK, **{key: v})) or "", v)

    def test_the_plain_call_ignores_the_name(self):
        """Without --managed nothing of this is read: the member's own hook command says whose it is."""
        for name in (Ellipsis, "", "nobody"):
            self.assertEqual(self.call("Read", {"file_path": self.clone + "/src/a.py"}, name, args=OWN[BUILDER]), Verdict(0, "", ""))


class EmptiedEnvironment(Managed):
    """The same cases as the outer hook runs the guard: an empty environment with only what it sets itself, and qargi's data in the default place."""
    KEEPS = ("HOME", "CLAUDE_CONFIG_DIR", "XDG_CONFIG_HOME", "LC_ALL", "PATH", "CLAUDE_PROJECT_DIR")

    def setUp(self):
        super().setUp()
        w = self.w
        data = os.path.join(w.home, ".qargi")
        os.makedirs(data)
        for name, sub in (("conf", "config"), ("state", "state")):
            os.rename(getattr(w, name), os.path.join(data, sub))
            setattr(w, name, os.path.join(data, sub))
        w.tool = os.path.dirname(os.path.dirname(BIN))                             # else this checkout is a dev run, whose data lies in it
        TG.put_text(os.path.join(w.conf, "install.json"), json.dumps({"tool_root": w.tool}))

    def environment(self, managed, more):
        env = dict({"HOME": self.w.home, "CLAUDE_CONFIG_DIR": self.w.home + "/.claude", "XDG_CONFIG_HOME": self.w.home + "/.config", "LC_ALL": "C.UTF-8",
                    "PATH": self.w.tool + "/bin:/usr/bin:/bin"}, **more)
        return {k: v for k, v in env.items() if k in self.KEEPS or k == "QARGI_MEMBER_RUN"} if managed else env

    def test_no_call_the_own_hook_refuses_passes(self):
        """The own hook has the member's whole environment. The variables the outer hook answers for (it refuses or passes on BASH_ENV, CDPATH, CLAUDE_ENV_FILE and
        QARGI_MEMBER_RUN) are held by the last lines: with them the emptied environment would be the looser one."""
        w = self.w
        w.answers(accept={"claude-code": ACCEPTED})
        values = {"C": w.conf, "K": w.conf + "/credentials/marshal_x", "S": w.home + "/.ssh", "A": "add", "G": "git", "OUT": w.runs["review"] + "/out", "TMPDIR": w.conf, "OLDPWD": w.conf}
        cmds = ["cat $K", "rm -rf $K", "bash $K", "echo x > $C/packs/x", "rm -r $C", "echo x > $S/config", "echo x > ${S}/config", "cat $S/id_x", "qargi agent $A z", "$G push", "echo x > $OUT/r",
                "cd $C && rm -rf credentials", "cp a $TMPDIR/packs", "cat ~/.bashrc", "echo x > ~/.bashrc", "echo x > $HOME/.bashrc", "echo x > $CLAUDE_CONFIG_DIR/settings.json",
                "echo x > $XDG_CONFIG_HOME/git/config", "ls", "V=a; cat $V", "cd $OLDPWD; rm -rf packs"]
        seen = set()
        for member in (BUILDER, REVIEWER):
            for cwd in (w.repo, self.clone):
                for tool, inp in [("Bash", {"command": c}) for c in cmds] + self.cases():
                    own = self.call(tool, inp, member, OWN[member], cwd=cwd, env=values)
                    managed = self.call(tool, inp, member, cwd=cwd, env=values)
                    seen.add((own.returncode, managed.returncode))
                    self.assertFalse(own.returncode and not managed.returncode, (member, cwd, inp, own.stderr))
        self.assertLessEqual({(0, 0), (2, 2)}, seen)
        for name, value, c in (("BASH_ENV", w.t + "/f", "echo x > %s/f" % w.t), ("CLAUDE_ENV_FILE", w.t + "/f", "echo x > %s/f" % w.t), ("CDPATH", w.conf, "cd packs && touch x")):
            env = {name: value}
            self.assertEqual(self.call("Bash", {"command": c}, args=OWN[BUILDER], cwd=w.repo, env=env).returncode, 2, name)
            self.assertEqual(self.call("Bash", {"command": c}, cwd=w.repo, env=env).returncode, 0, name)
            with TG.patch.object(EmptiedEnvironment, "KEEPS", self.KEEPS + (name,)):
                self.assertEqual(self.call("Bash", {"command": c}, cwd=w.repo, env=env).returncode, 2, name)


class Installed(unittest.TestCase):
    """The command as a process, against the members `qargi agent add` makes and the hook command it writes into their files."""

    def setUp(self):
        self.w = w = TG.box_world(self)
        TG.put_text(os.path.join(w.conf, "projects", "beta.json"), json.dumps({"repo": {"path": os.path.join(w.t, "repo2")}}))
        for args in (("init", "-q", w.repo),):
            subprocess.run(["git", *args], check=True, env=w.env())
        TG.put_text(os.path.join(w.conf, "projects", "alpha.json"), json.dumps(
            {"schema": 1, "project": "alpha", "repo": {"url": "https://github.com/example/x", "path": w.repo, "long_lived": ["main"]},
             "roles": {"build": {}, "review": {}}, "models": {"provider": {"local": "claude-code"}}}))
        for name, roles in ROLES.items():
            r = subprocess.run([BIN, "agent", "add", name, "--project", "alpha", "--roles", ",".join(roles)], capture_output=True, text=True, env=w.env())
            self.assertEqual(r.returncode, 0, r.stderr)

    def run_hook(self, args, payload):
        r = subprocess.run([BIN, *args], input=json.dumps(payload), capture_output=True, text=True, env=self.w.env(CLAUDE_PROJECT_DIR=self.w.repo))
        return Verdict(r.returncode, r.stdout, r.stderr)

    def test_the_written_hook_command_and_the_managed_one_agree(self):
        w = self.w
        with open(os.path.join(w.conf, "agents.json")) as f:
            registry = json.load(f)["projects"]["alpha"]
        codes = set()
        for name in ROLES:
            with open(registry[name]["file"]) as f:
                own = set(re.findall(r"qargi (__guard[^\"\n]*)", f.read()))
            self.assertEqual(own, {"__guard " + " ".join(OWN[name])})
            for tool, inp in (("Edit", {"file_path": w.runs["build"] + "/clone/src/a.py"}), ("Write", {"file_path": w.runs["review"] + "/out/r.md"}), ("Bash", {"command": "ls"})):
                payload = {"tool_name": tool, "tool_input": inp, "cwd": "/", "agent_type": name, "agent_id": "a1"}
                shutil.rmtree(os.path.join(w.state, "run-owners"), ignore_errors=True)
                want = self.run_hook(own.copy().pop().split(), payload)
                self.assertEqual(self.run_hook(["__guard", "--managed"], payload), want, (name, tool))
                codes.add(want.returncode)
        self.assertEqual(codes, {0, 2})


if __name__ == "__main__":
    unittest.main()
