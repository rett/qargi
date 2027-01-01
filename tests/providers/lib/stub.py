#!/usr/bin/env python3
"""The conformance suite's stub transport: `$QARGI_TRANSPORT METHOD TARGET [ARG...]` answers from NAME/fixtures/ and logs to $QARGI_STUB_LOG; exit 4 with no fixture."""
import json
import os
import re
import sys
import time

READ = ("GET", "HEAD", "OPTIONS", "LIST", "SHOW", "RETRIEVE", "DESCRIBE", "READ")


def main(argv):
    if not argv:
        print("usage: stub.py PROVIDER_TEST_DIR METHOD TARGET [ARG...]", file=sys.stderr)
        return 2
    base, call = argv[0], argv[1:]
    body = "" if sys.stdin.isatty() else sys.stdin.read()
    log = os.environ.get("QARGI_STUB_LOG")
    if log:
        with open(log, "a") as f:
            f.write(json.dumps({"argv": call, "stdin": body}) + "\n")
    flag = os.environ.get("QARGI_STUB_FINAL_FLAG")
    if flag and flag in call[:-1]:
        src = os.environ.get("QARGI_STUB_FINAL", os.path.join(base, "final-message.md"))
        if src:
            with open(src, "rb") as f, open(call[call.index(flag) + 1], "wb") as g:
                g.write(f.read())
    delay = os.environ.get("QARGI_STUB_DELAY")
    if delay:
        time.sleep(float(delay))
    method = call[0] if call else ""
    slug = re.sub(r"[^A-Za-z0-9]+", "_", call[1] if len(call) > 1 else "").strip("_")
    for name in ("%s_%s.json" % (method, slug), "default.json"):
        path = os.path.join(base, "fixtures", name)
        if os.path.isfile(path):
            with open(path) as f:
                sys.stdout.write(f.read())
            return 0
    print("stub: no fixture for %s" % " ".join(call), file=sys.stderr)
    return 4


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
