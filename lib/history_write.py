#!/usr/bin/env python3
"""history_write.py suite|check|hand|review OPTIONS: append one entry to the history (lib/history.py); called by lib/gitflow.sh, lib/suite.sh and lib/review.sh.

--status is empty for a run that was interrupted. --host names another host that the run was made on, --ended its end there (without it: now). --gates and
--facts are files, --out the OUT of the run, whose report is kept for lib/signoff.py, --names a file or - for standard input. An option whose value may start with a hyphen is written with `=`. Exit 1 with a line on stderr when nothing could be written: the caller goes on, the history
is no gate."""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # -I does not put the script's directory on sys.path
import history as H


def exit_status(v):
    """Empty: the run was interrupted."""
    if v == "" or (v.isdigit() and len(v) <= 3 and int(v) <= 255):
        return v
    raise argparse.ArgumentTypeError("%r is not an exit status (0 to 255, or empty)" % v)


def keep_report(project, a, digest):
    import signoff
    try:
        signoff.keep_report(project, a.base, a.run, a.out, digest)
    except (signoff.Problem, OSError, ValueError) as e:
        print("qargi: warning: history: the text of the report was not kept: %s" % e, file=sys.stderr)


def write_main(argv):
    p = argparse.ArgumentParser(prog="history_write.py", allow_abbrev=False)
    sub = p.add_subparsers(dest="what", required=True)
    s = sub.add_parser("suite")
    s.add_argument("--project", required=True)
    s.add_argument("--verb", required=True, choices=H.VERBS)
    s.add_argument("--name", required=True)
    s.add_argument("--branch", required=True)
    s.add_argument("--head", required=True)
    s.add_argument("--tree", required=True)
    s.add_argument("--command", required=True)
    s.add_argument("--env-id", default="")
    s.add_argument("--result", required=True, choices=H.RESULTS)
    s.add_argument("--started", required=True)
    s.add_argument("--seconds", required=True, type=int)
    s.add_argument("--queue-wait-s", type=int, default=0)
    s.add_argument("--load-start", default="")
    s.add_argument("--log", default="")
    s.add_argument("--gates", default="")
    s.add_argument("--names", default="")
    s.add_argument("--host", default="")
    s.add_argument("--ended", default="")
    for kind in ("check", "hand"):
        c = sub.add_parser(kind)
        c.add_argument("--project", required=True)
        c.add_argument("--name", required=True)
        c.add_argument("--command", required=True)
        c.add_argument("--result", required=True, choices=H.RESULTS)
        c.add_argument("--status", default="", type=exit_status)
        c.add_argument("--started", required=True)
        c.add_argument("--seconds", required=True, type=int)
        c.add_argument("--queue-wait-s", type=int, default=0)
        c.add_argument("--load-start", default="")
        if kind == "check":
            c.add_argument("--head", required=True)
            c.add_argument("--tree", required=True)
            c.add_argument("--env-id", default="")
            c.add_argument("--log", default="")
            c.add_argument("--names", default="")
    r = sub.add_parser("review")
    r.add_argument("--project", required=True)
    r.add_argument("--run", required=True)
    r.add_argument("--slug", required=True)
    r.add_argument("--facts", required=True)
    r.add_argument("--out", default="")
    r.add_argument("--base", default="")
    r.add_argument("--base-sha", default="")
    r.add_argument("--role", default="")
    r.add_argument("--class", dest="cls", default="")
    r.add_argument("--profile", default="")
    r.add_argument("--runtime", default="")
    r.add_argument("--model", default="")
    a = p.parse_args(argv)
    try:
        project = H.check_project(a.project)
        if a.what == "suite":
            entry, number = H.suite_entry(project, a)
            H.append(project, entry, prepare=number)
            H.keep_logs(project)
        elif a.what in H.EVIDENCE_KINDS:
            H.append(project, H.evidence_entry(project, a, a.what))
            H.keep_logs(project)
        else:
            entry = H.review_entry(project, a)
            if a.out and a.base:
                keep_report(project, a, entry["report_sha256"])
            H.append(project, entry)
    except H.HistoryError as e:
        print("qargi: warning: history: %s; no entry was written" % e, file=sys.stderr)
        return 1
    return 0


def main(argv):
    return write_main(argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
