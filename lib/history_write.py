#!/usr/bin/env python3
"""The writers of the history (lib/history.py): what feature verify, release verify (lib/gitflow.sh), qargi suite run (lib/suite.sh) and review check (lib/review.sh) call to append an entry.

  history_write.py suite  --project P --verb V --name N --branch B --head H --tree T --command=C [--env-id=E] --result R --started S --seconds N
                          [--queue-wait-s N] [--load-start X] [--log FILE] [--gates FILE] [--names FILE|-] [--host PRINCIPAL --ended T]
  history_write.py check  --project P --name N --head H --tree T --command=C [--env-id=E] --result R --status N --started S --seconds N [--queue-wait-s N]
                          [--load-start X] [--log FILE] [--names FILE|-]
  history_write.py hand   --project P --name N --command=C --result R --status N --started S --seconds N [--queue-wait-s N] [--load-start X]
  history_write.py review --project P --run ID --slug S --facts FILE [--base B] [--base-sha H] [--role R] [--class C] [--profile=P] [--runtime=R] [--model=M]

check is a run of `qargi suite run --at REV`, hand one of a plain `qargi suite run`: evidence, which no verb accepts as a verdict. --status is the exit status of the
command, empty for a run that was interrupted. --host names the host a run was made on when that is not this one, and --ended says when that run ended there (without it: now). An option whose value may start with a hyphen is written with `=`. The entry is built here (lib/history.py), checked against its registry file and
appended; the log of a suite run is kept and the logs over the cap are removed. Exit status: 0, or 1 with a line on standard error when nothing could be
written: the caller goes on, the history is evidence and no gate. Standard library and lib/history.py only."""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # -I does not put the script's directory on sys.path
import history as H  # noqa: E402


def exit_status(v):
    """An exit status 0 to 255, or empty (the run was interrupted)."""
    if v == "" or (v.isdigit() and len(v) <= 3 and int(v) <= 255):
        return v
    raise argparse.ArgumentTypeError("%r is not an exit status (0 to 255, or empty)" % v)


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
            H.append(project, H.review_entry(project, a))
    except H.HistoryError as e:
        print("qargi: warning: history: %s; no entry was written" % e, file=sys.stderr)
        return 1
    return 0


def main(argv):
    return write_main(argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
