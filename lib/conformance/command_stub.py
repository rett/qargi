#!/usr/bin/env python3
"""The command the conformance suite (lib/conformance/run.sh) has a run of a command runtime start in place of its client; it reaches no vendor.

It runs in the member box as `python3 -I COPY ARGS...`: it records what it got in TMPDIR/conformance/cmd.*, then runs the stub that command.json names."""
import json
import os
import sys


def check_private(path, sent, sets):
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
