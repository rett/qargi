#!/usr/bin/env python3
"""`handseal.py DIR...` or seal(DIR): write the record `qargi provider seal` leaves for hand-built library packs (without one qargi does not use a
pack). Files with an executable mode are recorded as approved."""
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import provider as P


def seal(d):
    with open(os.path.join(d, "definition.json")) as f:
        kind = json.load(f).get("kind", "provider")
    ex = {}
    for dp, _, fns in os.walk(d):
        for fn in fns:
            p = os.path.join(dp, fn)
            if os.stat(p).st_mode & 0o111 and fn != ".pack.json":
                with open(p, "rb") as f:
                    ex[os.path.relpath(p, d)] = hashlib.sha256(f.read()).hexdigest()
    with open(os.path.join(d, ".pack.json"), "w") as f:
        json.dump({"kind": kind, "name": os.path.basename(d), "source": "test", "sealed": True, "sha256": P.tree_hash(d), "executables": ex}, f)


if __name__ == "__main__":
    for d in sys.argv[1:]:
        seal(d)
