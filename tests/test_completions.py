#!/usr/bin/env python3
"""The completion of the command surface of 0.3.21 (capability, discover research, skill|tool update, lint and import, packs outdated and check): the three
completion files (completions/) hold no list of their own, they ask `qargi __complete`, which reads lib/commands.py, so what is tested is that description:
every verb and every option it describes completes, the values of the new options complete, and the three files are still the thin callers they are.
Offline, a scratch home. Run: python3 tests/test_completions.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
LIB = os.path.join(ROOT, "lib")
BIN = os.path.join(ROOT, "bin", "qargi")
sys.path.insert(0, LIB)
import commands as C  # noqa: E402
import help as H  # noqa: E402


def offered(*words):
    return set(H.complete(list(words)))


class Surface(unittest.TestCase):
    def test_every_option_of_every_described_verb_completes(self):
        missing = []
        for cmd, spec in sorted(C.COMMANDS.items()):
            if cmd == "help":                      # its first word is a topic, a command or a verb: the words after it complete those, and its one option stays out of the list
                continue
            verbs = spec.get("verbs")
            forms = [(cmd, v, s["opts"]) for v, s in sorted(verbs.items())] if isinstance(verbs, dict) else [(cmd, None, spec.get("opts", []))]
            for c, v, opts in forms:
                got = offered(*([c] + ([v] if v else []) + ["--"]))
                missing += ["%s %s %s" % (c, v or "", o["flag"]) for o in opts if o["flag"] not in got]
        self.assertEqual(missing, [])

    def test_every_verb_of_the_new_surface_completes(self):
        self.assertEqual(offered("capability", ""), {"need", "list", "show", "interpret", "decide", "brief", "close", "supersede"})
        self.assertLessEqual({"sources", "search", "recommend", "show", "install", "research"}, offered("discover", ""))
        for kind in ("skill", "tool"):
            self.assertLessEqual({"import", "seal", "update", "lint", "show", "list"}, offered(kind, ""), kind)
        self.assertLessEqual({"check", "outdated", "link", "unlink", "seed", "load"}, offered("packs", ""))
        self.assertIn("capability", offered(""))

    def test_the_options_of_the_new_verbs_complete(self):
        cases = {
            ("capability", "need"): {"--project", "--role", "--kind", "--terms", "--source", "--evidence", "--from-noticed", "--json"},
            ("capability", "list"): {"--project", "--json"},
            ("capability", "show"): {"--project", "--json"},
            ("capability", "interpret"): {"--terms", "--online", "--candidate", "--project"},
            ("capability", "decide"): {"--candidate", "--action", "--why", "--project"},
            ("capability", "brief"): {"--name", "--kind", "--scripts", "--project"},
            ("capability", "close"): {"--project"},
            ("discover", "research"): {"--online", "--refresh", "--dry-run", "--quotes", "--json"},
            ("discover", "show"): {"--online", "--dry-run"},
            ("discover", "search"): {"--online", "--dry-run", "--kind", "--role"},
            ("discover", "install"): {"--online", "--dry-run", "--research", "--compatible", "--scope", "--project", "--role"},
            ("skill", "update"): {"--ref", "--commit", "--replace-local", "--research", "--capability", "--set-origin", "--path", "--plan-out", "--plan", "--approved"},
            ("tool", "update"): {"--ref", "--commit", "--replace-local", "--research", "--capability", "--set-origin", "--path", "--plan-out", "--tool-list", "--plan", "--approved"},
            ("skill", "import"): {"--from-run", "--commit", "--ref", "--research", "--capability", "--plan-out", "--compatible", "--name", "--path"},
            ("tool", "import"): {"--from-run", "--registry-entry", "--online", "--tool-list", "--commit", "--research", "--capability", "--plan-out"},
            ("skill", "seal"): {"--plan-out", "--compatible"},
            ("skill", "lint"): {"--name", "--json"},
            ("tool", "lint"): {"--draft"},
            ("packs", "outdated"): {"--online", "--json"},
            ("packs", "check"): {"--target", "--archive-unmanaged", "--plan", "--approved", "--json"},
        }
        for (cmd, verb), flags in sorted(cases.items()):
            self.assertLessEqual(flags, offered(cmd, verb, "--"), "%s %s" % (cmd, verb))

    def test_the_values_of_the_new_options_complete(self):
        self.assertEqual(offered("capability", "decide", "cap-1", "--action", ""), {"link", "install", "import", "author", "package", "agent-tool", "decline"})
        self.assertEqual(offered("capability", "need", "--kind", ""), {"skill", "mcp", "package", "agent-tool"})
        self.assertEqual(offered("capability", "need", "--source", ""), {"init", "lead", "noticed", "owner"})
        self.assertEqual(offered("capability", "brief", "cap-1", "--kind", ""), {"skill", "tool"})
        self.assertEqual(offered("capability", "need", "--role", ""), set(C.ROLES))
        self.assertEqual(H.complete(["skill", "import", "--from-run", ""]), ["@dir"])
        self.assertEqual(H.complete(["tool", "update", "x", "--tool-list", ""]), ["@file"])
        self.assertEqual(H.complete(["skill", "lint", ""]), ["@dir"])
        self.assertEqual(H.complete(["tool", "lint", ""]), ["@file"])
        self.assertEqual(H.complete(["skill", "update", "x", "--plan-out", ""]), ["@file"])

    def test_the_verbs_are_listed_with_a_description_for_zsh_and_fish(self):
        described = dict(H.complete_described(["capability", ""]))
        self.assertEqual(set(described), {"need", "list", "show", "interpret", "decide", "brief", "close", "supersede"})
        self.assertTrue(all(described.values()))
        self.assertTrue(all(dict(H.complete_described(["packs", "outdated", "--"])).values()))


class Files(unittest.TestCase):
    def test_the_three_files_ask_the_one_description(self):
        for name in ("qargi.bash", "_qargi", "qargi.fish"):
            with open(os.path.join(ROOT, "completions", name), encoding="utf-8") as f:
                text = f.read()
            self.assertIn("qargi __complete", text, name)
            for verb in ("capability", "outdated", "archive-unmanaged"):          # no list of verbs or flags of their own to go stale
                self.assertNotIn(verb, text, "%s names %s itself" % (name, verb))

    def test_the_command_that_the_files_call_answers_for_the_new_verbs(self):
        env = dict(os.environ, QARGI_HOME=tempfile.mkdtemp(), HOME=tempfile.mkdtemp())
        for args, want in ((["capability", ""], {"need", "close"}), (["packs", "outdated", "--"], {"--online", "--json"}), (["skill", "update", "--"], {"--set-origin", "--ref"}),
                           (["packs", "check", "--"], {"--archive-unmanaged"})):
            r = subprocess.run([BIN, "__complete"] + args, capture_output=True, text=True, stdin=subprocess.DEVNULL, env=env, timeout=30)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertLessEqual(want, set(r.stdout.split()), args)
        r = subprocess.run([BIN, "__complete", "--described", "capability", "decide", "--action", ""], capture_output=True, text=True, stdin=subprocess.DEVNULL, env=env, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("decline", r.stdout)


if __name__ == "__main__":
    unittest.main()
