"""`qargi setup [DIR]`: a front for `project attach`, `project set` of the members' runtime and `agent add`, with one plan, one token and one approval.

It approves nothing itself: `project attach`, the one verb of them that asks, gets the owner's words of the call with a token of its own, and the plan names every
verb, since the token stands for all. It stores nothing on its own, so a set-up that stopped half way is seen from what is stored: the next plan holds what is left."""
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys

import attach
import codex_version
import install_record
import paths
import procenv
import provider as PV
import refusal

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OPTIONS = ("--name", "--url", "--flow", "--test", "--agent", "--plan", "--approved")
FLOWS = ("plain", "gitflow")
MEMBERS = (("worker", "build", "build, write, test"), ("reviewer", "review", "review, read only"))      # the name, the role it is looked for by, what the plan says
USAGE = "usage: qargi setup [DIR] [--name NAME] [--url URL] [--flow plain|gitflow] [--test COMMAND] [--agent NAME] [--plan TOKEN --approved WORDS]"


class Stop(Exception):
    pass


def say(text=""):
    print(PV.vis(text), flush=True)


def row(name, value, why, flag=""):
    say(("  %-14s  %-18s  %-50s  %s" % (name, attach.one_line(value), why, flag)).rstrip())


def verb(*words):
    """(exit status, standard output, standard error) of one of the verbs setup stands for."""
    script = {"project": "project.sh", "agent": "agent.sh"}[words[0]]
    p = subprocess.run([os.path.join(HERE, script), *words[1:]], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def stored_projects():
    """{name: answers} of every stored project; one that cannot be read stops the set-up, since it could hold this repository."""
    d, out = os.path.join(paths.conf(), "projects"), {}
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if f.endswith(".json") and not f.startswith("."):
            try:
                out[f[:-5]] = load(os.path.join(d, f))
                out[f[:-5]]["repo"].get("path")
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                raise Stop("the stored answers %s cannot be read, so whether this repository is set up already cannot be told: nothing stored" % os.path.join(d, f)) from None
    return out


def path_of(answers):
    p = answers["repo"].get("path")
    return os.path.realpath(os.path.expanduser(p)) if isinstance(p, str) and p else ""


class Setup:
    def __init__(self, directory, opts):
        self.dir, self.opts, self.needed, self.notes = directory, opts, [], []
        self.top = attach.git(directory, *"rev-parse --show-toplevel".split()) if os.path.isdir(directory) else ""
        if not self.top:
            raise Stop("%s is not in a git repository. Go to yours, or make one: git init, then a first commit" % attach.one_line(directory))
        if not directory.isprintable():
            raise Stop("the name of the directory holds a line break or another character that is not printable: %s. Nothing is stored; rename it" % ascii(directory))
        self.top = os.path.realpath(self.top)
        self.read_project()
        self.read_agent()
        self.steps = self.plan_steps()

    # -------------------------------------------------------------------------------------------------- what is there

    def need(self, name, why):
        self.needed.append((name, why))

    def read_project(self):
        projects = stored_projects()
        here = [n for n, a in projects.items() if path_of(a) == self.top]
        name = self.opts.get("--name") or (here[0] if len(here) == 1 else attach.project_name(self.top, attach.git(self.top, "remote", "get-url", "origin")))
        if not refusal.PROJECT_RE.fullmatch(name):
            raise Stop("the name %s is not valid: lower-case letters and digits, a letter first, at most 24" % ascii(name))
        self.name, self.stored = name, projects.get(name) if name in here else None
        if len(here) > 1 and not self.opts.get("--name"):
            self.need("name", "this repository is stored as %s. Choose one: --name NAME" % ", ".join(here))
        elif name in projects and name not in here:
            self.need("name", "%s is the project of %s. Choose another: --name NAME" % (name, path_of(projects[name]) or "a repository with no stored path"))
        elif here and name not in here:
            raise Stop("this repository is set up already as %s: qargi setup --name %s" % (", ".join(here), here[0]))
        flow = self.opts.get("--flow") or (self.stored or {}).get("methodology")
        if not flow:
            flow = "gitflow" if "develop" in attach.detect(self.top, name, "plain")["found"]["branches"] else "plain"
        self.flow = flow
        self.found = attach.detect(self.top, name, flow, answers=self.stored)["found"]
        self.commit = attach.git(self.top, *"rev-parse --verify -q".split(), self.found["ref"] + "^{commit}") if self.found["ref"] else ""
        self.base = re.sub(r"^origin/", "", self.found["ref"])
        if not self.commit:
            self.need("a commit", "the repository has none yet, and a task starts from one: git add and git commit first")
        elif not self.found["long_lived"] and not self.stored:
            self.need("branches", "none of master, main, trunk or develop is here. Three steps: store the project with\n"
                                  "    qargi project attach%s --name %s --methodology %s\n  name the branch that tasks start from with\n"
                                  "    qargi project set %s repo.long_lived '[\"BRANCH\"]'\n  then run qargi setup again" % (
                                      "" if self.dir == "." else " " + shlex.quote(self.dir), name, flow, name))
        if not self.stored and (attach.holds_sign_in(self.opts["--url"]) if "--url" in self.opts else self.found["sign_in"]):
            self.need("url", "the address of the repository holds a sign-in, which is not stored. Give it without: --url https://HOST/OWNER/REPO")
        if self.stored:
            self.same_as_stored()

    def same_as_stored(self):
        s = self.stored
        for flag, key, value in (("--url", "repo.url", s["repo"].get("url")), ("--flow", "methodology", s.get("methodology")), ("--test", "test_command", s.get("test_command"))):
            if flag in self.opts and self.opts[flag] != value:
                raise Stop("%s is stored with %s %s, and setup changes no stored answer: qargi project set %s %s VALUE" % (self.name, key, json.dumps(url_shown(value)), self.name, key))

    def read_agent(self):
        """The members' runtime: the stored one, else a shipped one whose program is on PATH."""
        self.runtime, self.program, self.version, self.why, chosen = "", None, "", "", self.opts.get("--agent")
        if self.stored:
            try:
                self.runtime = PV.resolve_project(self.stored, "local", self.name)[0]
                self.why = "stored"
            except PV.NoProvider:
                pass
            if self.runtime and chosen and chosen != self.runtime:
                raise Stop("%s is stored with the agent program %s, and setup changes no stored answer: qargi project set %s models.provider.local %s" % (self.name, self.runtime, self.name, chosen))
        self.set_runtime = not self.runtime
        if not self.set_runtime:
            return
        shipped = install_record.programs(PV.PROVIDERS)
        on_path = {}
        for runtime, program, there in shipped:
            if there:
                on_path.setdefault(runtime, program)
        self.looked = ", ".join(p for _, p, _ in shipped)
        names = sorted({r for r, _, _ in shipped})
        if chosen and chosen not in names:
            raise Stop("--agent %s: setup knows %s. Another runtime: qargi project attach --provider-local NAME (qargi provider list)" % (ascii(chosen), " and ".join(names)))
        if chosen and chosen not in on_path:
            raise Stop("--agent %s: its program is not on PATH (looked for %s). Install it, then run qargi setup again" % (chosen, ", ".join(p for r, p, _ in shipped if r == chosen)))
        if not chosen and len(on_path) > 1:
            self.need("agent program", "%d found: %s. Choose one: %s" % (len(on_path), ", ".join(sorted(on_path.values())), "   or   ".join("--agent %s" % r for r in sorted(on_path))))
        elif on_path:
            self.runtime = chosen or next(iter(on_path))
            self.why = "chosen with --agent" if chosen else "the only one on PATH"
            self.program = codex_version.launch(on_path[self.runtime])
            if not self.program:
                raise Stop("the program %s on PATH cannot be read: nothing stored" % on_path[self.runtime])
            # only a runtime whose definition gives a version command is asked: another program may do more than print one
            q = PV.client_qualification(self.runtime)
            self.version = (q or {}).get("version") or ""

    def plan_steps(self):
        """[(the verb and its arguments, what the plan says of it)], in their order."""
        out = []
        if not self.stored:
            words = ["project", "attach", self.top, *("--name %s --methodology %s" % (self.name, self.flow)).split()]
            for flag in ("--url", "--test"):
                if flag in self.opts:
                    words += [flag, self.opts[flag]]
            out.append((words + (("--provider-local " + self.runtime).split() if self.runtime else []), "stores these answers in %s, outside the repository (run alone, it prints them in full)" % self.answers_file()))
        elif self.runtime and self.set_runtime:
            out.append((["project", "set", self.name, "models.provider.local", self.runtime], "the members of %s run on %s" % (self.name, self.runtime)))
        agents = PV.definition(self.runtime, "local")["resources"].get("agents") if self.runtime else None
        if not agents:
            return out
        registry = os.path.join(paths.conf(), "agents.json")
        have = (load(registry).get("projects") or {}).get(self.name) or {} if os.path.exists(registry) else {}
        in_checkout = agents["link"]["project"] == "none"
        for name, role, does in MEMBERS:
            if any(role in (m.get("roles") or []) for m in have.values()):
                continue
            rel = os.path.join(agents["project_dir"], name + agents["ext"])
            if name in have or in_checkout and os.path.lexists(os.path.join(self.top, rel)):
                self.notes.append("%s is there already and is left alone, so no member has the role %s. Add one: qargi agent add NAME --roles %s --project %s" % (rel, role, role, self.name))
                continue
            out.append((("agent add %s --project %s" % (name, self.name)).split(),
                        "%s; writes %s%s" % (does, rel, " here, hidden from git (.git/info/exclude)" if in_checkout else " in the member files of qargi")))
        return out

    def answers_file(self):
        return os.path.join(paths.conf(), "projects", self.name + ".json")

    # -------------------------------------------------------------------------------------------------- the plan

    def bind(self):
        """The token: over the repository's commit, the answers with the token of project attach, the agent program and every step."""
        self.attach_token, answers = "", json.dumps(self.stored, sort_keys=True)
        if not self.stored:
            rc, out, err = verb(*self.steps[0][0], "--data")
            if rc or not out:
                raise Stop("qargi project attach gives no plan for this repository:\n%s" % err.strip())
            plan = json.loads(out)
            self.attach_token, self.answers = plan["token"], plan["answers"]
            answers = json.dumps(self.answers, sort_keys=True)
        else:
            self.answers = self.stored
        lines = [("project", "name", self.name), ("path", "path", self.top), ("commit", "sha", "%s %s" % (self.found["ref"], self.commit)),
                 ("answers", "sha", "%s %s" % (self.attach_token or "stored", hashlib.sha256(answers.encode()).hexdigest())),
                 ("agent-program", "name", json.dumps([self.runtime, self.version, self.program], sort_keys=True))]
        lines += [("steps", "name", json.dumps(words)) for words, _ in self.steps] + [("notes", "name", json.dumps(self.notes))]
        text = "\n".join(value for _, _, value in lines)
        self.token = procenv.plan_token(text)
        try:
            refusal.basis_store(self.token, [(label, kind) for label, kind, _ in lines], text, "setup", (self.name, "setup"))
        except (refusal.Defect, OSError) as e:
            print("qargi: note: the plan could not be kept, so a stale token will not say what moved (%s)" % PV.vis(str(e)), file=sys.stderr)

    def check(self, given):
        if given == self.token:
            return 0
        if not given:
            return refusal.refuse("plan-missing", [("token", self.token)], verb="setup")
        moved = refusal.basis_moved(given, self.token) if re.fullmatch(r"[0-9a-f]{12}", given) else None
        return refusal.refuse("plan-stale", [("moved", ",".join(moved) if moved else "unrecorded"), ("token", self.token)], verb="setup")

    def show(self):
        a = self.answers if hasattr(self, "answers") else self.stored or {"repo": {"url": "", "long_lived": self.found["long_lived"]}, "test_command": self.opts.get("--test") or self.found["test_command"]}
        held = "stored" if self.stored else ""
        say("qargi setup: read %s. Nothing is changed yet.\n\nfound" % self.top)
        row("name", self.name, held or ("given" if "--name" in self.opts else "from the remote" if self.found["remote"] and not self.found["sign_in"] else "the directory's name"), "--name NAME")
        row("branches", ", ".join(a["repo"]["long_lived"]) or "none", "%s: tasks start from %s" % (self.flow, self.base or "a commit"), "--flow %s" % ("plain" if self.flow == "gitflow" else "gitflow"))
        test = a.get("test_command")
        row("test command", test or "none", held or ("given" if "--test" in self.opts else self.found["test_command_from"]) if test else "none recognised; tasks work without it", "--test 'COMMAND'")
        if self.runtime:
            row("agent program", (self.runtime + " " + self.version).strip(), self.why, "--agent NAME")
        elif not any(n == "agent program" for n, _ in self.needed):
            row("agent program", "none", "no %s on PATH: stored without one" % self.looked.replace(", ", " or "))
        if not any(n == "url" for n, _ in self.needed):
            url = a["repo"].get("url") or self.opts.get("--url") or self.found["url"]
            row("remote", url_shown(url) or "none", held or ("" if url else "a local repository is fine; cloud agents need a URL"), "--url URL")
        if self.needed:
            say("\nneeded")
            for name, why in self.needed:
                row(name, "", why)
            say("\nno plan yet, and nothing stored: run qargi setup again with what is needed")
            return
        say("defaults, changeable later (qargi project show %s)\n  agents never push: they return patches, and you apply them; cloud agents are off" % self.name)
        say("to know\n  An agent started on this machine can read what your account can read. Its copy of the repository stops an\n"
            "  ordinary push; that is an obstacle, not a proof. See docs/members-and-providers/README.md.\n"
            "  Before a task is merged, qargi runs its check itself, in a sandbox without network. See docs/flow/task-check.md.")
        for n in self.notes:
            say("  " + n)
        say("the plan: one approval for %s" % ("this command" if len(self.steps) == 1 else "these %d commands" % len(self.steps)))
        for words, does in self.steps:
            say("  qargi %s\n      %s" % (" ".join(shown(words)), does))
        command = ["qargi", "setup"] + ([self.dir] if self.dir != "." else []) + [w for f in OPTIONS[:-2] if f in self.opts for w in (f, self.opts[f])]
        say('plan token: %s   (apply with: %s --plan %s --approved "your go-ahead, in your own words")' % (self.token, " ".join(shown(command)), self.token))

    # -------------------------------------------------------------------------------------------------- the apply

    def apply(self, words):
        done = []
        for argv, _ in self.steps:
            extra = ["--plan", self.attach_token, "--approved", words] if argv[1] == "attach" else []
            rc, out, err = verb(*argv, *extra)
            if rc:
                print(PV.vis("qargi setup: qargi %s failed:\n%s" % (" ".join(shown(argv)), "\n".join("  " + x for x in (err.strip() or out.strip()).splitlines()))), file=sys.stderr)
                print(PV.vis(self.half_way(argv, done)), file=sys.stderr)
                return 1
            done.append(argv)
        procenv.audit("setup", "%s (%d steps)" % (self.name, len(done)), approved=words)
        say("stored: project %s (approved: %s)" % (self.name, words))
        return 0

    def half_way(self, failed, done):
        """What is stored after a failure, read from the disk: a verb can fail after it stored."""
        if not os.path.exists(self.answers_file()):
            return "nothing is stored. Go on, once that is put right, with: qargi setup"
        what = ["the answers of %s (%s)" % (self.name, self.answers_file())] + ["the member " + a[2] for a in done if a[0] == "agent"]
        left = [" ".join(["qargi"] + shown(a)) for a, _ in self.steps if a not in done]
        return "stored: %s\nnot done: %s\nGo on, once that is put right, with qargi setup: its plan then holds only what is left. Undo: qargi project remove %s" % (", ".join(what), "; ".join(left), self.name)

    def first_task(self):
        test = (self.stored or self.answers).get("test_command") or "YOUR CHECK"
        for n in self.notes:
            say(n)
        if self.flow == "gitflow":
            gaps = len(attach.detect(self.top, self.name, self.flow, answers=load(self.answers_file()))["gaps"])
            if gaps:
                say("the repository lacks %d thing%s of gitflow: qargi project adopt %s shows them, and changes nothing before you approve" % (gaps, "" if gaps == 1 else "s", self.name))
        if not self.runtime:
            say("no agent program yet: qargi try shows a first task without one. Once one is installed (docs/install-and-upgrade/README.md), run qargi setup again")
            return
        doc = PV.definition(self.runtime, "local")
        if doc["dispatch"]["mode"] == "in-session":
            skills = doc["resources"]["skills"]
            if not any(os.path.exists(os.path.join(d, "qargi-task")) for d in (os.path.expanduser(skills["user_dir"]), os.path.join(self.top, skills["project_dir"]))):
                say("its skills are not installed yet: %s --user --runtime %s" % (shlex.quote(os.path.join(ROOT, "install.sh")), self.runtime))
            say("your first task, with %s: open it in this repository and type\n  /qargi-task \"Describe one small change here.\" --done %s" % (self.runtime, shlex.quote(test)))
            return
        problem = PV.home_source_problem(doc, self.runtime)
        if problem:
            say("before the first task: " + problem)
        say("your first task, with %s: describe one small change in a file, ~/task.md, then" % self.runtime)
        say("  RUN=$(qargi local prepare --repo %s --base %s --slug first --role build --task-file ~/task.md --done %s | sed -n 's/^RUN=//p')" % (shlex.quote(self.top), shlex.quote(self.base), shlex.quote(test)))
        say("  qargi local run $RUN && qargi local verify $RUN\n  qargi review check $RUN/out && qargi review apply $RUN")


def url_shown(value):
    return "(holds a sign-in)" if isinstance(value, str) and attach.holds_sign_in(value) else value


def shown(words):
    return [shlex.quote(w) for w in words]


def parse(argv):
    opts, directory = {}, None
    while argv:
        word, argv = argv[0], argv[1:]
        if word in OPTIONS:
            if not argv:
                raise ValueError("%s needs a value" % word)
            opts[word], argv = argv[0], argv[1:]
        elif word.startswith("-") or directory is not None:
            raise ValueError("unknown option or argument %s" % ascii(word))
        else:
            directory = word
    for flag in OPTIONS[:-2]:
        if flag in opts and (not opts[flag].strip() or not opts[flag].isprintable()):
            raise ValueError("%s needs one line of text" % flag)
    if opts.get("--flow", "plain") not in FLOWS:
        raise ValueError("--flow is one of %s" % ", ".join(FLOWS))
    return directory or ".", opts


def main(argv):
    try:
        directory, opts = parse(list(argv))
    except ValueError as e:
        print("qargi setup: %s\n%s" % (e, USAGE), file=sys.stderr)
        return 2
    # lib/lib.sh holds the whole test of a member's call (its registry of runs too)
    lead = subprocess.run(["bash", "-c", '. "$1/lib.sh"; lead_apply setup', os.path.join(HERE, "project.sh"), HERE], stdin=subprocess.DEVNULL).returncode
    if lead:
        return lead
    try:
        s = Setup(directory, opts)
        if s.needed:
            s.show()
            return 1
        if not s.steps:
            say("%s is set up already (%s); nothing to store" % (s.name, s.answers_file()))
            s.first_task()
            return 0
        s.bind()
        words = opts.get("--approved", "").strip()
        if "--approved" in opts and not words:
            return refusal.refuse("approval-missing", [("token", s.token)], verb="setup")
        if not words:
            s.show()
            if "--plan" in opts:
                print("qargi setup: nothing stored: --plan takes --approved with the owner's words", file=sys.stderr)
            return 1 if "--plan" in opts else 0
        rc = s.check(opts.get("--plan", "")) or s.apply(words)
        if not rc:
            s.first_task()
        return rc
    except (Stop, PV.ProviderError, SystemExit) as e:
        print(PV.vis("qargi setup: %s" % e), file=sys.stderr)
        return 1
    except (OSError, ValueError) as e:
        print(PV.vis("qargi setup: stopped: %s" % e), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
