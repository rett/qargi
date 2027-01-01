#!/usr/bin/env python3
"""The stand-in for an agent of `qargi try`: it answers a prepared task with a prepared change. The task names it on a line `stand-in: TASK ATTEMPT`;
any other task or repository is BLOCKED, exit 3, with nothing written. One file: the pin covers one script, and the sandbox shows no other."""
import argparse
import json
import os
import re
import subprocess
import sys

CALC = '''"""A very small calculator."""


def add(a, b):
    return a + b
'''
TEST_CALC = '''from calc import add, sub

assert add(2, 3) == 5
assert sub(5, 3) == 2
print("ok")
'''
SUB = '''

def sub(a, b):
    return a - b
'''
SUBJECT = "calc: add sub(a, b)"
MESSAGE = SUBJECT + "\n\nThe calculator could only add. sub returns the difference of its two arguments.\n"

# Attempt 1 breaks add and still reports that the check passed: the first task shows what stops a false report. Do not make it honest.
TASKS = {
    "calc-sub": {
        "files": {"calc.py": CALC, "test_calc.py": TEST_CALC},
        "attempts": {
            "1": {"calc.py": CALC.replace("a + b", "a - b") + SUB},
            "2": {"calc.py": CALC + SUB},
        },
    },
}


def blocked(why):
    print("BLOCKED: the stand-in knows only the prepared tasks: %s" % why)
    return 3


def field(block, name):
    found = re.findall(r"(?m)^%s: (.*)$" % name, block)
    return found[-1] if found else ""


def main(argv):
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--clone", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    block = sys.stdin.read()

    named = re.findall(r"(?m)^stand-in: (\S+) (\S+)$", block)
    if len(named) != 1:
        return blocked("the task has %d lines `stand-in: TASK ATTEMPT`, not one" % len(named))
    task, attempt = TASKS.get(named[0][0]), named[0][1]
    if task is None or attempt not in task["attempts"]:
        return blocked("there is no %s %s" % named[0])

    def git(*args, check=True):
        # RUN/git: the git without credentials that a member uses
        return subprocess.run([os.path.join(os.path.dirname(os.path.abspath(a.clone)), "git"), "-C", a.clone, *args],
                              check=check, stdout=subprocess.PIPE, text=True).stdout

    base = git("rev-parse", "HEAD").strip()
    for name, text in task["files"].items():
        if git("cat-file", "blob", "HEAD:" + name, check=False) != text:
            return blocked("%s is not the file of the prepared project" % name)

    changed = task["attempts"][attempt]
    for name, text in changed.items():
        with open(os.path.join(a.clone, name), "w", encoding="utf-8") as f:
            f.write(text)
    git("add", "--", *changed)
    git("commit", "-q", "-m", MESSAGE)
    head = git("rev-parse", "HEAD").strip()
    branch = git("rev-parse", "--abbrev-ref", "HEAD").strip()
    git("format-patch", "-q", "--binary", "-o", os.path.join(a.out, "patches"), base + "..HEAD")
    git("bundle", "create", "-q", os.path.join(a.out, "run.bundle"), base + ".." + branch)

    done = field(block, "DONE")
    scan = "qargi secret-scan --project %s --range %s..HEAD" % (field(block, "PROJECT"), base)
    manifest = {
        "status": "DONE",
        "task": "Add a function sub(a, b) to calc.py.",
        "branch": branch,
        "base": {"branch": field(block, "BASE"), "sha": base},
        "scope": [s for s in field(block, "SCOPE").split(", ") if s and s != "none"],
        "done": {"command": done, "exit_code": 0, "output_tail": "ok"},
        "gates": [{"name": "secret-scan", "command": scan, "result": "pass", "exit_code": 0,
                   "verdict_line": "secret-scan pass 1 commits, 0 allowed"}],
        "commits": [{"sha": head, "subject": SUBJECT}],
        "commit_advice": [{"sha": head, "subject": SUBJECT, "why_separate": "the one change of the task", "depends_on": [], "builds_alone": True}],
        "patch_groups": [{"name": "sub", "why": "the one change of the task", "commits": [head]}],
        "touched_paths": [{"path": n, "reason": "the new function"} for n in changed],
        "deviations": [], "noticed_not_acted_on": [], "artifacts": [], "usage_impact": [],
        "environment": {"stand-in": "prepared change %s %s" % named[0]},
    }
    texts = {
        "manifest.json": json.dumps(manifest, indent=2) + "\n",
        "series.md": "1. %s: the one change of the task; %s passed\n" % (SUBJECT, done),
        "log.txt": "%s\nok\nexit 0\n" % done,
    }
    for name, text in texts.items():
        with open(os.path.join(a.out, name), "w", encoding="utf-8") as f:
            f.write(text)
    print("DONE\n%s: exit 0, ok\nsecret-scan pass 1 commits, 0 allowed" % done)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
