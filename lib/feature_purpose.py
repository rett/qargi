#!/usr/bin/env python3
"""The purpose of a feature for `qargi feature list`: `python3 -I feature_purpose.py FILE`, or "no purpose recorded" for a file that is no record.

The rule is the marshal's own (lib/marshal_store.py local_r2) and not jq's: jq 1.6 prints 2.0 as 2. Exit 1 when the purpose cannot be written."""
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
NONE = "no purpose recorded"


def marshal_store():
    spec = importlib.util.spec_from_file_location("marshal_store", os.path.join(HERE, "marshal_store.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["marshal_store"] = mod
    spec.loader.exec_module(mod)
    return mod


def purpose_of(path):
    try:
        ms = marshal_store()
        rec = ms.read_rec(path)
        if rec is None or not ms.local_r2(rec):
            return NONE
    except Exception:                       # marshal_store.Refuse, OSError, a recursion limit: no record
        return NONE
    p = rec.get("purpose")
    if p is None or p == "":
        return NONE
    return p if isinstance(p, str) else json.dumps(p, indent=2, ensure_ascii=False)


def main(argv):
    if len(argv) != 2:
        sys.stderr.write("usage: feature_purpose.py FILE\n")
        return 2
    sys.stdout.write(purpose_of(argv[1]) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
