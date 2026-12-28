#!/usr/bin/env python3
"""tests/owner-first.json: the paths of this repository that only the owner changes at origin (docs/flow/push-requests.md, Set up). A workflow, the installer, an upgrade or a
signature check that starts to run another file fails here until a person has judged it. Reads files only.
Run: python3 tests/test_owner_first.py [--show]"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import ast
import json
import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import push_request as P  # noqa: E402

LIST = json.load(open(os.path.join(ROOT, "tests", "owner-first.json")))
PROGRAM = re.compile(r"\.(py|sh|bash|js|mjs|rb|pl|mk)$|^bin/[^/]+$|(^|/)Makefile$")


def tracked(*specs):
    out = subprocess.run(["git", "-C", ROOT, "ls-files", "-z", "--"] + list(specs), capture_output=True, text=True, check=True).stdout
    return set(filter(None, out.split("\0")))


def of(entries):
    return set().union(*(tracked(*P.owner_specs(e)) for e in entries))


def texts(path, body):
    if not path.endswith(".py"):
        return [ln for ln in body.split("\n") if not ln.lstrip().startswith("#")]
    tree, out = ast.parse(body), []
    docs = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, (str, bytes)) and id(n) not in docs:
            out.append(n.value if isinstance(n.value, str) else n.value.decode("latin-1"))
        elif isinstance(n, ast.Import):
            out += [a.name.split(".")[0] + ".py" for a in n.names]
        elif isinstance(n, ast.ImportFrom) and n.module:
            out.append(n.module.split(".")[0] + ".py")
        elif isinstance(n, ast.Call) and n.args and isinstance(n.args[0], ast.Constant) and getattr(n.func, "id", getattr(n.func, "attr", "")) in ("load_lib", "import_module", "spec_from_file_location"):
            out.append(str(n.args[0].value) + ".py")
    return out


def named(path, body, programs):
    """The files of PROGRAMS that BODY, the text of PATH, names. Where a name fits several, the one beside PATH when there is one."""
    by, found = {}, set()
    for f in programs:
        by.setdefault(os.path.basename(f), set()).add(f)
    for text in texts(path, body):
        for m in re.finditer(r"[\w./@${}-]*[\w-]", text):
            word = m[0]
            fits = by.get(os.path.basename(word), set())
            if "/" not in word and "." not in word:
                fits = {f for f in fits if f.endswith("Makefile")}
            tail = []
            for part in reversed(word.split("/")[:-1]):
                if not re.fullmatch(r"[\w.-]*\w[\w.-]*", part):
                    break
                tail.insert(0, part)
            fits = {f for f in fits if ("/" + f).endswith("/" + "/".join(tail + [os.path.basename(f)]))}
            beside = os.path.join(os.path.dirname(path), os.path.basename(word))
            found |= {beside} if beside in fits and len(fits) > 1 else fits
    return found - {path}


def runs():
    listed, programs = of(LIST["paths"]), {f for f in tracked() if PROGRAM.search(f)}
    out = {}
    for path in sorted(listed - of(LIST["not_read"])):
        with open(os.path.join(ROOT, path), encoding="utf-8") as f:
            for name in named(path, f.read(), programs) - listed:
                out.setdefault(name, []).append(path)
    return out


class OwnerFirst(unittest.TestCase):
    maxDiff = None

    def test_every_entry_is_one_that_the_answer_takes_and_names_something(self):
        self.assertEqual([e for e in LIST["paths"] if not P.owner_specs(e)], [])
        self.assertEqual([e for e in LIST["paths"] if not e.startswith("*.") and not of([e])], [], "renamed or gone: the program outside has to know the new name too")

    def test_what_the_listed_files_run_is_listed_or_known(self):
        found = runs()
        self.assertEqual({f: by for f, by in found.items() if f not in LIST["known"]}, {}, "a person judges each: put it into paths, or into known with what it is there for")
        self.assertEqual(sorted(set(LIST["known"]) - set(found)), [], "known, but no listed file names it any more")
        self.assertEqual([f for f, why in LIST["known"].items() if len(why) < 10], [])

    def test_a_new_program_in_each_place_is_found(self):
        programs = {"lib/new_step.py", "tests/new_step.sh", "bin/new-step", "lib/other.py"}
        for path, body, want in ((".github/workflows/x.yml", "      - run: bash tests/new_step.sh --all\n", "tests/new_step.sh"), ("install.sh", 'python3 -I "$here/lib/new_step.py" x\n', "lib/new_step.py"),
                                 ("Makefile", "\t./bin/new-step\n", "bin/new-step"), ("lib/upgrade.sh", 'python3 -I "$lib/new_step.py"\n', "lib/new_step.py"),
                                 ("lib/release_sign.py", "import new_step as N\n", "lib/new_step.py"), ("lib/owner_sig.py", "from new_step import x\n", "lib/new_step.py"),
                                 ("lib/marshal_sign.py", 'run([os.path.join(HERE, "new_step.py")])\n', "lib/new_step.py")):
            self.assertEqual(named(path, body, programs), {want}, path)
        self.assertEqual(named("install.sh", "# lib/other.py\n", programs) | named("lib/upgrade_auto.py", '"""lib/other.py"""\n', programs), set())


if __name__ == "__main__":
    if sys.argv[1:] == ["--show"]:
        for name, by in sorted(runs().items()):
            print("%s: %s" % (name, " ".join(by)))
    else:
        unittest.main()
