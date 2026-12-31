#!/usr/bin/env python3
"""One agent, one run (lib/run_owner.py and owner_refusal of lib/guard.py): the members of a session all start in the project's directory, so what keeps one out
of another's run is the id of the agent in the hook's input. Each case runs with the member's own hook command and with --managed.
Run: python3 tests/test_run_owner.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
# hermetic: allow-file tmp,lock (the commands and paths the guard judges are text; the fixtures make their own directories)
import hashlib, json, os, shutil, subprocess, sys, unittest

import test_guard as TG
import test_guard_managed as M
from test_guard import ACCEPTED, BIN, Verdict

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib")
OWN, MANAGED = M.OWN[M.BUILDER], ("--managed",)
PASS = Verdict(0, "", "")


class Owner(M.EmptiedEnvironment):
    """The world of the managed hook in its emptied environment, with a second open run of the same role. Nothing is cleared between two calls."""
    FRESH = False

    def setUp(self):
        super().setUp()
        w = self.w
        self.run_a = w.runs["build"]
        self.run_b = self.another("qargi.neighb")
        self.tmp_a, self.tmp_b = w.tmps["build"], self.tmp

    def another(self, name):
        w = self.w
        run = os.path.join(w.t, "runs", name)
        self.tmp = os.path.join(w.t, "shm", name.replace("qargi.", "qargi-run."))
        for d in ("clone/src", "out", "home", "contract"):
            os.makedirs(os.path.join(run, d))
        os.makedirs(self.tmp)
        for f, text in (("ability", "build\n"), ("class", "write\n"), ("refs.before", ""), ("clone/src/a.py", "x\n"), ("task.md", "t\n")):
            TG.put_text(os.path.join(run, f), text)
        w.register_build(run=run, slug=name, tmpdir=self.tmp)
        return run

    def at(self, args, tool, inp, agent="a1", cwd=None, **kw):
        return self.call(tool, inp, args=args, cwd=cwd or self.w.repo, agent_id=agent, **kw)

    def reaches(self, run, tmp):
        return [("Read", {"file_path": run + "/clone/src/a.py"}), ("Write", {"file_path": run + "/out/p.txt", "content": "x"}), ("Edit", {"file_path": run + "/clone/src/a.py"}),
                ("Write", {"file_path": tmp + "/p.txt", "content": "x"}), ("Grep", {"pattern": "x", "path": run + "/out"}), ("Glob", {"pattern": run + "/clone/**"}),
                ("Read", {"file_path": run + "/task.md"}), ("Bash", {"command": self.w.box(run, "ls")})]

    def owners(self):
        """{kind: {agent or run: record}} as the files say."""
        out = {}
        for kind, key in (("agents", "agent"), ("runs", "run")):
            d = os.path.join(self.w.state, "run-owners", kind)
            docs = []
            for f in os.listdir(d) if os.path.isdir(d) else []:
                with open(os.path.join(d, f)) as s:
                    docs.append(json.load(s))
            out[kind] = {doc[key]: doc for doc in docs}
        return out

    def file(self, kind, name):
        return os.path.join(self.w.state, "run-owners", kind, hashlib.sha256(name.encode()).hexdigest() + ".json")

    def reset(self):
        shutil.rmtree(os.path.join(self.w.state, "run-owners"), ignore_errors=True)

    def tool(self, *args):
        return subprocess.run([sys.executable, "-I", os.path.join(LIB, "run_owner.py"), *args], capture_output=True, text=True,
                              env={"PATH": os.environ["PATH"], "HOME": self.w.home, "QARGI_STATE": self.w.state})

    def both(self):
        for args in (MANAGED, OWN):
            self.reset()
            with self.subTest(args[0]):
                yield args


class Neighbour(Owner):
    def test_an_agent_does_not_reach_the_run_of_a_neighbour(self):
        for args in self.both():
            for tool, inp in self.reaches(self.run_a, self.tmp_a):
                self.assertEqual(self.at(args, tool, inp), PASS, (tool, inp))
            for tool, inp in self.reaches(self.run_b, self.tmp_b):
                self.refused(self.at(args, tool, inp), "this agent works in the run %s, and an agent works in one run" % self.run_a, "member-run-owner")
                self.refused(self.at(args, tool, inp, cwd=self.run_a + "/clone"), "", "member-box-run" if tool == "Bash" else "member-box-path")
            self.assertEqual(list(self.owners()["runs"]), [self.run_a])

    def test_each_kind_of_call_ties_the_agent(self):
        for args in self.both():
            for k, (tool, inp) in enumerate(self.reaches(self.run_a, self.tmp_a)):
                self.reset()
                self.assertEqual(self.at(args, tool, inp), PASS, tool)
                self.assertEqual({a: d["run"] for a, d in self.owners()["agents"].items()}, {"a1": self.run_a}, tool)
                self.refused(self.at(args, tool, inp, "a2"), "the run %s belongs to another agent" % self.run_a, "member-run-owner")
                self.assertEqual(self.at(args, *self.reaches(self.run_b, self.tmp_b)[k], "a2"), PASS, "a refused claim leaves the agent free")

    def test_a_refused_call_ties_nothing(self):
        w = self.w
        for args in self.both():
            for tool, inp in (("Bash", {"command": w.box(self.run_a, "git push")}), ("Write", {"file_path": self.run_a + "/task.md"}), ("Read", {"file_path": w.home + "/.ssh/id_x"}),
                              ("Read", {"file_path": w.runs["review"] + "/clone/src/a.py"}), ("Bash", {"command": w.box(w.runs["closed"], "ls")}), ("Bash", {"command": "ls"})):
                self.assertEqual(self.at(args, tool, inp).returncode, 2, inp)
            self.assertEqual(self.at(args, "ToolSearch", {"query": "x"}), PASS)
            self.assertEqual(self.owners(), {"agents": {}, "runs": {}})

    def test_the_directory_and_the_mark_come_before_the_tie(self):
        for args in self.both():
            self.assertEqual(self.at(args, "Read", {"file_path": self.run_a + "/clone/src/a.py"}), PASS)
            inside = {"cwd": self.run_b + "/clone"}
            for more in (inside, {"env": {"QARGI_MEMBER_RUN": self.run_b}}):
                for tool, inp in (("Read", {"file_path": self.run_b + "/clone/src/a.py"}), ("Bash", {"command": self.w.box(self.run_b, "ls")}), ("ToolSearch", {"query": "x"})):
                    self.refused(self.at(args, tool, inp, **more), "this agent works in the run " + self.run_a, "member-run-owner")
            self.assertEqual(self.at(args, "ToolSearch", {"query": "x"}, "a2", **inside), PASS)
            self.assertEqual(self.owners()["runs"][self.run_b]["agent"], "a2", "a call made in a run ties too")

    def test_with_the_owners_exception_the_file_tools_and_calls_in_a_run_are_held(self):
        self.w.answers(accept={"claude-code": ACCEPTED})
        for args in self.both():
            for tool, inp in self.reaches(self.run_a, self.tmp_a):
                self.assertEqual(self.at(args, tool, inp).returncode, 0, inp)
            for tool, inp in self.reaches(self.run_b, self.tmp_b) + [("Glob", {"pattern": self.run_b + "/clone/**"})]:
                self.refused(self.at(args, tool, inp), "this agent works in the run", "member-run-owner")
                if tool != "Bash":
                    self.refused(self.at(args, tool, inp, cwd=self.run_a + "/clone"), "the call reaches more than one run", "member-run-owner")
            self.refused(self.at(args, "Bash", {"command": "ls"}, cwd=self.run_b + "/clone"), "this agent works in the run", "member-run-owner")
            self.assertEqual(self.at(args, "Read", {"file_path": self.w.repo + "/x"}), PASS)

    def test_a_search_reaches_the_runs_inside_its_path(self):
        w = self.w
        w.answers(accept={"claude-code": ACCEPTED})
        above = os.path.dirname(self.run_a)
        for args in self.both():
            self.assertEqual(self.at(args, "Read", {"file_path": self.run_a + "/task.md"}), PASS)
            for tool, inp in (("Grep", {"pattern": "x", "path": above}), ("Glob", {"pattern": above + "/**"}), ("Grep", {"pattern": "x", "path": os.path.dirname(self.tmp_a)})):
                self.refused(self.at(args, tool, inp), "the call reaches more than one run", "member-run-owner")
            self.assertEqual(self.at(args, "Read", {"file_path": above + "/notes"}), PASS)
            self.assertEqual(self.at(args, "Grep", {"pattern": "x", "path": w.repo}), PASS)
            self.assertEqual(self.at(args, "Grep", {"pattern": "x", "path": self.run_a}), PASS)
        with open(os.path.join(w.state, "local-runs.jsonl"), "r+") as f:
            for row in [json.loads(line) for line in f]:
                if row["run"] != self.run_a:
                    f.write(json.dumps(dict(row, cleaned="2026-12-16T12:00:00Z")) + "\n")
        self.assertEqual(self.at(args, "Grep", {"pattern": "x", "path": above}), PASS)

    def test_a_run_another_registry_calls_cleaned_is_tied_as_well(self):
        """The box asks one registry, the other rules every place of the state: a line there must not switch the rule off."""
        w = self.w
        other = os.path.join(w.t, "zz")
        os.makedirs(other)
        shutil.copy(os.path.join(w.state, "local-runs.jsonl"), other)
        with open(os.path.join(w.state, "local-runs.jsonl"), "a") as f:
            f.write(json.dumps({"run": self.run_a, "cleaned": "2026-12-16T12:00:00Z"}) + "\n")
        env = {"QARGI_STATE": other}
        envelope = ("Bash", {"command": w.box(self.run_a, "ls")})
        self.assertEqual(self.at(OWN, *envelope, env=env), PASS)
        self.refused(self.at(OWN, *envelope, "a2", env=env), "belongs to another agent", "member-run-owner")


class Id(Owner):
    BAD = (Ellipsis, None, "", 7, True, ["a1"], {"id": "a1"}, "a 1", "a\n1", "../a1", ".", "x" * 201)

    def test_managed_refuses_every_call_without_an_id(self):
        for bad in self.BAD:
            for tool, inp in self.reaches(self.run_a, self.tmp_a)[:1] + [("ToolSearch", {"query": "x"})]:
                self.refused(self.at(MANAGED, tool, inp, bad), "names no agent (/agent_id is missing, empty or no id)", "member-agent-id")
        for good in ("a0123456789abcdef", "worker@team", "x" * 200):
            self.assertEqual(self.at(MANAGED, "ToolSearch", {}, good), PASS)

    def test_the_own_hook_refuses_it_in_a_run(self):
        for bad in self.BAD:
            for tool, inp in self.reaches(self.run_a, self.tmp_a):
                self.refused(self.at(OWN, tool, inp, bad), "names no agent, and the call works in the run " + self.run_a, "member-agent-id")
            self.refused(self.at(OWN, "ToolSearch", {}, bad, cwd=self.run_a + "/clone"), "names no agent", "member-agent-id")
            self.assertEqual(self.at(OWN, "ToolSearch", {}, bad), PASS)

    def test_a_runtime_that_names_no_agent(self):
        g = self.J.m
        with TG.patch.object(g, "DEFAULT_HOOK", {k: v for k, v in g.DEFAULT_HOOK.items() if k != "agent_pointer"}):
            for tool, inp in self.reaches(self.run_a, self.tmp_a) + self.reaches(self.run_b, self.tmp_b):
                self.assertEqual(self.at(OWN, tool, inp, Ellipsis), PASS)
            self.assertEqual(self.owners(), {"agents": {}, "runs": {}})
            self.refused(self.at(MANAGED, "ToolSearch", {}), "does not say where its hook names the agent (barrier.hook.agent_pointer)", "member-agent-id")

    def test_the_key_is_checked(self):
        g = self.J.m
        self.assertEqual(g.DEFAULT_HOOK["agent_pointer"], "/agent_id")
        for bad in ("", "agent_id", 1, None):
            self.assertIn("barrier.hook.agent_pointer", g.hook_problem(dict(g.DEFAULT_HOOK, agent_pointer=bad)) or "", bad)


class Record(Owner):
    READ = property(lambda self: ("Read", {"file_path": self.run_a + "/clone/src/a.py"}))

    def spoil(self, path, how):
        if os.path.lexists(path):
            os.remove(path)
        if how == "link":
            TG.put_text(self.w.t + "/elsewhere", self.good)
            os.symlink(self.w.t + "/elsewhere", path)
        elif how == "pipe":
            os.mkfifo(path)
        elif how == "directory":
            os.mkdir(path)
        elif how == "closed":
            TG.put_text(path, self.good)
            os.chmod(path, 0)
        else:
            TG.put_text(path, how)

    def test_a_half_that_cannot_be_read_refuses(self):
        for args in self.both():
            for kind, name in (("agents", "a1"), ("runs", self.run_a)):
                self.reset()
                self.assertEqual(self.at(args, *self.READ), PASS)
                path = self.file(kind, name)
                with open(path) as f:
                    self.good = f.read()
                doc = json.loads(self.good)
                hows = ["", "{", "[]", "x" * 40000, "[" * 20000, "link", "pipe", "directory"] + (["closed"] if os.geteuid() else []) + [json.dumps(d) for d in (
                    dict(doc, schema=2), dict(doc, agent="a2") if kind == "agents" else dict(doc, run="/x"), dict(doc, more=1), dict(doc, released=False),
                    {"schema": 1, "agent": "a1"}, dict(doc, agent=7), dict(doc, run=None))]
                for how in hows:
                    self.spoil(path, how)
                    self.refused(self.at(args, *self.READ), "cannot be read", "member-run-owner-record")
                    self.assertLess(len(self.at(args, *self.READ).stderr), 700)
                    os.rmdir(path) if how == "directory" else os.remove(path)

    def test_a_directory_that_cannot_be_used_refuses(self):
        top = os.path.join(self.w.state, "run-owners")
        for args in self.both():
            for d in (top, top + "/agents", top + "/runs"):
                self.reset()
                os.makedirs(os.path.dirname(d), exist_ok=True)
                os.makedirs(self.w.t + "/other", exist_ok=True)
                os.symlink(self.w.t + "/other", d)
                self.refused(self.at(args, *self.READ), "is no directory that only its owner writes", "member-run-owner-record")
                os.remove(d)
                TG.put_text(d, "")
                self.refused(self.at(args, *self.READ), "is no directory that only its owner writes", "member-run-owner-record")
                os.remove(d)
                os.makedirs(d)
                os.chmod(d, 0o777)
                self.refused(self.at(args, *self.READ), "is no directory that only its owner writes", "member-run-owner-record")
                if os.geteuid():
                    os.chmod(d, 0o500)
                    self.refused(self.at(args, *self.READ), "cannot be", "member-run-owner-record")
                    os.chmod(d, 0o700)
            self.assertEqual(os.listdir(self.w.t + "/other"), [])

    def test_a_hook_that_died_between_the_two_files(self):
        read_b = ("Read", {"file_path": self.run_b + "/clone/src/a.py"})
        for args in self.both():
            self.assertEqual(self.at(args, *self.READ), PASS)
            os.remove(self.file("runs", self.run_a))
            self.refused(self.at(args, *read_b), "this agent works in the run", "member-run-owner")
            self.assertEqual(self.at(args, *self.READ), PASS, "the same agent finishes it")
            self.assertEqual(self.owners()["runs"][self.run_a]["agent"], "a1")
            os.remove(self.file("runs", self.run_a))
            self.assertEqual(self.at(args, *self.READ, "a2"), PASS, "or another one takes the run")
            self.refused(self.at(args, *self.READ), "belongs to another agent", "member-run-owner")
            self.assertEqual(self.owners()["runs"][self.run_a]["agent"], "a2")

    def test_a_member_does_not_write_the_record(self):
        w = self.w
        w.answers(accept={"claude-code": ACCEPTED})
        path = os.path.join(w.state, "run-owners")
        for args in self.both():
            for p in (path, path + "/runs/x.json"):
                self.assertIn("which agent works in which run", self.at(args, "Write", {"file_path": p}).stderr)
                self.assertIn("which agent works in which run", self.at(args, "Bash", {"command": "rm -rf " + p}).stderr)
            self.assertEqual(self.at(args, "Bash", {"command": "qargi local reassign " + self.run_a}).returncode, 2)
            script, guard = (os.path.join(LIB, n) for n in ("run_owner.py", "guard.py"))
            for c in ("python3 %s reassign %s" % (script, self.run_b), "python3 -I %s forget %s" % (script, self.run_b), "%s reassign %s" % (script, self.run_b),
                      "cd %s && python3 -m run_owner reassign %s" % (LIB, self.run_b), "cd %s && python3 run_owner.py forget %s" % (LIB, self.run_b)):
                self.refused(self.at(args, "Bash", {"command": c}), "which agent works in which run", "member-lead-verb")
            for c in ("qargi __guard --managed < f", "cat f | %s __guard" % BIN, "python3 -I %s --managed < f" % guard, "cd %s && python3 -m guard < f" % LIB):
                self.refused(self.at(args, "Bash", {"command": c}), "is run by the hook", "member-lead-verb")
            for c in ("cat %s %s" % (script, guard), "python3 tests/test_run_owner.py", "python3 -m py_compile lib/guard.py", "python3 tools/guard.py"):
                self.assertEqual(self.at(args, "Bash", {"command": c}), PASS, c)

    def test_nothing_but_the_two_files_is_left(self):
        self.assertEqual(self.at(MANAGED, *self.READ), PASS)
        self.assertEqual(self.at(MANAGED, *self.READ, "a2").returncode, 2)
        self.assertEqual(sorted(len(f) for _, _, f in os.walk(self.w.state + "/run-owners")), [0, 1, 1])


class Race(Owner):
    CODE = """import sys, time
sys.path.insert(0, sys.argv[1])
import run_owner as R
sys.stdin.readline()
for agent, run in zip(sys.argv[2::2], sys.argv[3::2]):
    try:
        R.claim(agent, run); print("won")
    except R.Taken:
        print("taken")
"""

    def race(self, *claims):
        """The answers of processes that claim at once, each a list of (agent, run)."""
        ps = [subprocess.Popen([sys.executable, "-I", "-c", self.CODE, LIB, *(x for pair in c for x in pair)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                               env={"PATH": os.environ["PATH"], "HOME": self.w.home, "QARGI_STATE": self.w.state}) for c in claims]
        for p in ps:
            p.stdin.write("go\n")
            p.stdin.flush()
        return [p.communicate(timeout=60)[0].split() for p in ps]

    def test_two_agents_for_one_run(self):
        for k in range(6):
            runs = ["/r/%d.%d" % (k, n) for n in range(200)]
            got = self.race([("x%d.%d" % (k, n), r) for n, r in enumerate(runs)], [("y%d.%d" % (k, n), r) for n, r in enumerate(runs)])
            self.assertEqual({tuple(sorted(pair)) for pair in zip(*got)}, {("taken", "won")})
        self.assertEqual(len(self.owners()["agents"]), 1200, "the loser keeps nothing")

    def test_one_agent_for_two_runs(self):
        for k in range(6):
            agents = ["a%d.%d" % (k, n) for n in range(200)]
            got = self.race([(a, "/r/x." + a) for a in agents], [(a, "/r/y." + a) for a in agents])
            self.assertEqual({tuple(sorted(pair)) for pair in zip(*got)}, {("taken", "won")})
        self.assertEqual(len(self.owners()["runs"]), 1200)

    def test_one_agent_with_calls_side_by_side(self):
        self.assertEqual({a for got in self.race(*[[("a%d" % n, "/r/%d" % n) for n in range(300)]] * 3) for a in got}, {"won"})


class Lead(Owner):
    READ_A = property(lambda self: ("Read", {"file_path": self.run_a + "/clone/src/a.py"}))
    READ_B = property(lambda self: ("Read", {"file_path": self.run_b + "/clone/src/a.py"}))

    def reassign(self, run, **env):
        return subprocess.run([BIN, "local", "reassign", run], capture_output=True, text=True, cwd=self.w.repo,
                              env=self.w.env(PATH=os.path.dirname(BIN) + ":" + os.environ["PATH"], QARGI_CONF=self.w.conf, QARGI_STATE=self.w.state, **env))

    def test_reassign(self):
        for args in self.both():
            self.assertEqual(self.at(args, *self.READ_A), PASS)
            r = self.reassign(self.run_a)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("is free: the agent a1 reaches it no more, and no other run until this one is cleaned; a command it already started goes on", r.stdout)
            self.refused(self.at(args, *self.READ_A), "the lead took the run %s from this agent" % self.run_a, "member-run-owner")
            self.refused(self.at(args, *self.READ_B), "the lead took the run %s from this agent" % self.run_a, "member-run-owner")
            self.assertEqual(self.at(args, *self.READ_A, "a2"), PASS)
            self.refused(self.at(args, *self.READ_A), "belongs to another agent", "member-run-owner")
            self.refused(self.at(args, *self.READ_A, "a3"), "belongs to another agent", "member-run-owner")
        with open(os.path.join(self.w.state, "audit.log")) as f:
            self.assertIn('"local:reassign"', f.read())

    def test_reassign_of_a_free_a_damaged_and_an_unknown_run(self):
        r = self.reassign(self.run_a)
        self.assertEqual((r.returncode, "the record names no agent for it" in r.stdout), (0, True), r)
        self.assertEqual(self.at(MANAGED, *self.READ_A), PASS)
        TG.put_text(self.file("runs", self.run_a), "{")
        r = self.reassign(self.run_a)
        self.assertEqual((r.returncode, "the agent a1" in r.stdout), (0, True), r)
        self.refused(self.at(MANAGED, *self.READ_A), "the lead took the run", "member-run-owner")
        self.assertEqual(self.at(MANAGED, *self.READ_A, "a2"), PASS)
        r = self.reassign(self.w.t)
        self.assertEqual((r.returncode, "is not in the lead's registry" in r.stderr), (1, True), r)
        self.assertEqual(self.owners()["runs"][self.run_a]["agent"], "a2")

    def test_reassign_that_stopped_halfway_is_finished_by_the_next(self):
        self.assertEqual(self.at(MANAGED, *self.READ_A), PASS)
        with open(self.file("runs", self.run_a)) as f:
            its = f.read()
        self.reassign(self.run_a)
        TG.put_text(self.file("runs", self.run_a), its)
        self.refused(self.at(MANAGED, *self.READ_A), "the lead took the run", "member-run-owner")
        self.assertEqual(self.reassign(self.run_a).returncode, 0)
        self.assertEqual(self.at(MANAGED, *self.READ_A, "a2"), PASS)

    def test_reassign_of_a_run_that_two_agents_name(self):
        """What a hook leaves that stopped between its two files, once another agent took the run."""
        self.assertEqual(self.at(MANAGED, *self.READ_A), PASS)
        os.remove(self.file("runs", self.run_a))
        self.assertEqual(self.at(MANAGED, *self.READ_A, "a2"), PASS)
        self.assertIn("is free: the agents a1, a2 reach it no more, and no other run until this one is cleaned; a command they already", self.reassign(self.run_a).stdout)
        with open(os.path.join(self.w.state, "audit.log")) as f:
            self.assertIn("%s a1, a2" % self.run_a, f.read())

    def test_a_damaged_file_of_the_agent_that_held_the_run(self):
        path = self.file("agents", "a1")
        for verb in ("reassign", "forget"):
            for how in ("{", "directory"):
                with self.subTest(verb, how=how):
                    self.reset()
                    self.assertEqual(self.at(MANAGED, *self.READ_A), PASS)
                    os.remove(path)
                    os.mkdir(path) if how == "directory" else TG.put_text(path, how)
                    r = self.tool(verb, self.run_a)
                    self.assertEqual((r.returncode, r.stdout, "note: %s cannot be read" % path in r.stderr),
                                     (3 if (verb, how) == ("reassign", "directory") else 0, "a1\n" if verb == "reassign" else "", (verb, how) == ("reassign", "directory")), r)
                    if how == "directory":
                        self.refused(self.at(MANAGED, *self.READ_B), "cannot be read", "member-run-owner-record")
                    elif verb == "reassign":
                        self.refused(self.at(MANAGED, *self.READ_B), "the lead took the run", "member-run-owner")
                        self.assertEqual(self.tool("forget", self.run_a).returncode, 0)
                    if how != "directory":
                        self.assertEqual(self.at(MANAGED, *self.READ_B), PASS, "the run is cleaned, so its agent is free")
                    self.assertEqual(self.at(MANAGED, *self.READ_A, "a2"), PASS)

    def test_a_directory_in_place_of_the_agents_record_is_said_to_need_a_hand(self):
        path = self.file("agents", "a1")
        by_hand = "its agent is refused in every run. No reassign or clean settles that: remove the directory by hand once the agent has ended"
        self.assertEqual(self.at(MANAGED, *self.READ_A), PASS)
        os.remove(path)
        os.mkdir(path)
        r = self.reassign(self.run_a)
        self.assertEqual(r.returncode, 0, r)
        self.assertIn("the agent a1 reaches it no more, and no other run until the record that a note names is removed; a command", r.stdout)
        self.assertIn(by_hand, r.stderr)
        self.assertNotIn("cleaned", r.stdout + r.stderr)
        r = self.reassign(self.run_a)
        self.assertEqual((r.returncode, "the record names no agent for it" in r.stdout, by_hand in r.stderr), (0, True, True), r)
        self.assertEqual(self.tool("forget", self.run_a).returncode, 0)
        self.refused(self.at(MANAGED, *self.READ_B), "cannot be read", "member-run-owner-record")
        os.rmdir(path)
        self.assertEqual(self.at(MANAGED, *self.READ_B), PASS, "what the note says settles it")

    def test_a_directory_in_place_of_one_of_two_agents_records(self):
        self.assertEqual(self.at(MANAGED, *self.READ_A), PASS)
        os.remove(self.file("runs", self.run_a))
        self.assertEqual(self.at(MANAGED, *self.READ_A, "a2"), PASS)
        os.remove(self.file("agents", "a2"))
        os.mkdir(self.file("agents", "a2"))
        self.assertIn("the agents a1, a2 reach it no more, and no other run until this one is cleaned, or for the one whose record a note names, until that is removed; ",
                      self.reassign(self.run_a).stdout)

    def test_a_damaged_file_that_no_run_names_is_said_to_need_a_hand(self):
        self.assertEqual(self.at(MANAGED, *self.READ_A), PASS)
        TG.put_text(self.file("agents", "a9"), "{")
        r = self.reassign(self.run_a)
        self.assertIn("no other run until this one is cleaned;", r.stdout)
        self.assertIn("While the file of that agent's run still names it, qargi local reassign or clean of that run settles it; else remove the file by hand once the agent has ended", r.stderr)

    def test_a_damaged_file_that_nothing_ties_to_the_run_is_named_and_stays(self):
        self.assertEqual(self.at(MANAGED, *self.READ_B), PASS)
        path = self.file("agents", "a1")
        TG.put_text(path, "{")
        r = self.reassign(self.run_a)
        self.assertEqual((r.returncode, "names no agent" in r.stdout, "note: %s cannot be read" % path in r.stderr), (0, True, True), r)
        self.assertEqual(self.tool("forget", self.run_a).returncode, 0)
        self.refused(self.at(MANAGED, *self.READ_B), "cannot be read", "member-run-owner-record")

    def test_a_member_does_not_reassign(self):
        self.assertEqual(self.at(MANAGED, *self.READ_A), PASS)
        r = self.reassign(self.run_a, QARGI_MEMBER_RUN=self.run_b)
        self.assertEqual((r.returncode, "[member-lead-verb]" in r.stderr), (2, True), r)
        self.assertEqual(self.at(MANAGED, *self.READ_A), PASS)

    def test_forget(self):
        """What qargi local clean runs (tests/test_runs_close.sh cleans a real run)."""
        self.assertEqual(self.tool("forget", self.run_a).returncode, 0)
        self.assertEqual(self.owners(), {"agents": {}, "runs": {}})
        self.assertEqual(self.at(MANAGED, *self.READ_A), PASS)
        self.assertEqual(self.at(MANAGED, *self.READ_B, "a2"), PASS)
        self.reassign(self.run_a)
        self.assertEqual(self.at(MANAGED, *self.READ_A, "a3"), PASS)
        old, new = (os.path.join(self.w.state, "run-owners", "agents", ".new-" + n) for n in ("old", "now"))
        TG.put_text(old, "")
        TG.put_text(new, "")
        os.utime(old, (1, 1))
        shutil.rmtree(self.run_a)
        os.symlink(self.run_b, self.run_a)                                         # a link in its place must not make it forget the other run
        for _ in range(2):
            r = self.tool("forget", self.run_a)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertEqual((os.path.exists(old), os.path.exists(new)), (False, True))
        os.remove(new)
        os.remove(self.run_a)
        self.assertEqual({k: list(v) for k, v in self.owners().items()}, {"agents": ["a2"], "runs": [self.run_b]})
        self.assertEqual(self.at(MANAGED, *self.READ_B, "a2"), PASS)


for _c in (Neighbour, Id, Record, Race, Lead):                                     # the cases of the base classes run in tests/test_guard_managed.py
    for _n in [n for n in dir(_c) if n.startswith("test_") and n not in vars(_c)]:
        setattr(_c, _n, None)
del Owner, _c, _n

if __name__ == "__main__":
    unittest.main()
