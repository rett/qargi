#!/usr/bin/env python3
"""The command the conformance suite (lib/conformance/run.sh, cases 12 to 15) has a run of a command runtime start in place of its client.

A run starts a native program only (lib/runtime_exec.py), so the suite's scratch project pins the real python3 as the runtime's program and a
copy of this file as its script (models.runtime_exec.local.RUNTIME: program, script and the flag -I), as qargi provider accept RUNTIME --surface
local --executable PATH --script PATH --flag -I stores it. The run starts `python3 -I COPY ARGS...` in the member box, where the suite's
directory is hidden: the copy, command.json beside it and the stub directory it names lie in a directory the project lists in
sandbox.member.binds (read only in the box), and what this file records goes to the run's TMP (TMPDIR, read and write in the box), in
TMPDIR/conformance/, where the suite reads it back after the run:
  cmd.env     the environment the command got, one NAME=VALUE line each
  cmd.home    the names of the links of the run home (the directory the variable command.json names as "home_env" holds), one a line
  cmd.copies  the names of the regular files there that are no links, one a line
  cmd.sent    for each private link of the definition (command.json "private": [[NAME, [PATH...]]]), NAME ok, NAME leak (a path the definition
              sets still holds the sentinel: no placeholder was put in) or NAME unreadable, appended at each start (a run that asks the
              client its version first starts it twice)
  cmd.cfg     a copy of the run's configuration file as the command finds it in its run home (command.json "config"), when it is there
  cmd.log     the stub's own log of its calls (QARGI_STUB_LOG, see tests/providers/lib/stub.py)
Then it runs the stub (command.json "stub") with the same arguments, standard input and output; the stub replays the fixtures beside it.
Stdlib only; run isolated (python3 -I). It reaches no vendor."""
import json
import os
import sys


def check_private(path, sent, sets):
    """ok, leak or unreadable: does a path of the JSON object at path, of the dotted paths sets, still hold sent?"""
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return "unreadable"
    for dotted in sets:
        cur = doc
        for part in dotted.split("."):
            cur = cur.get(part) if isinstance(cur, dict) else None
        if isinstance(cur, str) and sent in cur:
            return "leak"
    return "ok"


def main(argv):
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "command.json"), encoding="utf-8") as f:
        conf = json.load(f)
    rec = os.path.join(os.environ["TMPDIR"], "conformance")
    os.makedirs(rec, exist_ok=True)

    def put(name, text, mode="w"):
        with open(os.path.join(rec, name), mode, encoding="utf-8") as f:
            f.write(text)

    put("cmd.env", "".join("%s=%s\n" % kv for kv in os.environ.items()))
    d = os.environ.get(conf["home_env"]) if conf.get("home_env") else None
    if d is not None:
        names = sorted(os.listdir(d)) if os.path.isdir(d) else []
        put("cmd.home", "".join(n + "\n" for n in names if os.path.islink(os.path.join(d, n))))
        put("cmd.copies", "".join(n + "\n" for n in names if os.path.isfile(os.path.join(d, n)) and not os.path.islink(os.path.join(d, n))))
        put("cmd.sent", "".join("%s %s\n" % (n, check_private(os.path.join(d, n), conf["sentinel"], sets)) for n, sets in conf.get("private", [])),
            "a")
        cfg = conf.get("config")
        if cfg and os.path.isfile(os.path.join(d, cfg)):
            with open(os.path.join(d, cfg), "rb") as f:
                data = f.read()
            with open(os.path.join(rec, "cmd.cfg"), "wb") as f:
                f.write(data)
    os.environ["QARGI_STUB_LOG"] = os.path.join(rec, "cmd.log")
    os.execv(conf["stub"], [conf["stub"]] + argv)


if __name__ == "__main__":
    main(sys.argv[1:])
