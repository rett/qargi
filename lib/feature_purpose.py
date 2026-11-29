#!/usr/bin/env python3
"""The purpose of a feature for `qargi feature list`, read the way the marshal reads its local record.

  feature_purpose.py FILE

FILE is the local record of a feature ($STATE/features/PROJECT-NAME.json). Prints the purpose of the record, or "no purpose recorded" when there is none: the
file is missing, is not JSON or not an object, is not a record of this release for the marshal (lib/marshal_store.py local_r2: "record" the integer 2, not
2.0 or "2", and a lead that is null or names a valid instance and no user and no host), or holds an empty purpose. The rule is the marshal's own, so the list
agrees with `marshal status` on which file is a record, whatever the jq of the host is (jq 1.6 prints 2.0 as 2). A purpose that is not a string is printed as
`jq -r` prints it (pretty JSON, two-space indent, the keys in file order); the spelling of a number follows Python, so it can differ from jq (and between
jq versions) for an exponent (1e2) and for -0. A record it cannot show is not a refusal of the list: the file is read under try, so a file that cannot be read
or parsed prints "no purpose recorded" and exits 0. A purpose that cannot be written (a lone surrogate in a string) ends the helper with exit 1 and a traceback
on stderr, before anything is printed; lib/feature.sh drops stderr and prints "no purpose recorded" in its place.

Run with `python3 -I`: lib/marshal_store.py is loaded by path, as lib/marshal_handoff.py does.
"""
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
    """The purpose of the record in `path`, or NONE."""
    try:
        ms = marshal_store()
        rec = ms.read_rec(path)
        if rec is None or not ms.local_r2(rec):
            return NONE
    except Exception:                       # a file that cannot be read or parsed is no record (marshal_store.Refuse, OSError, a recursion limit)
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
