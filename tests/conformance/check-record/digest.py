#!/usr/bin/env python3
"""The checks digest of check-record/1 (spec section 5), computed independently of any implementation.

    digest.py CHECKS [--pin FILE]...    print the digest (64 hex characters)
    digest.py --bytes CHECKS [--pin FILE]...
                                        print the canonical JSON the digest is the sha256 of
    digest.py --sha256 FILE             print the sha256 of a file

The digest is the sha256 of these canonical JSON bytes, with no trailing newline:

    {"file_sha256":"<sha256 of the checks file>","pins":[{"name":"<NAME>","sha256":"<sha256 of the pin>"},...],"schema":"check-record/1"}

NAME is the pin's basename. The pins are sorted bytewise by name; an empty list is []. The sandbox profile is not part of the digest.
Standard library only; exit 2 on a usage error or an unreadable file.
"""
import hashlib
import json
import os
import re
import sys

NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical(obj):
    """The one byte form of spec section 7: sorted keys, no whitespace, ASCII only, integers only."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def digest_bytes(checks, pins):
    entries = []
    for pin in pins:
        name = os.path.basename(pin)
        if not NAME_RE.match(name):
            raise ValueError("pin name %r does not match [A-Za-z0-9._-]{1,128}" % name)
        entries.append({"name": name, "sha256": sha256_file(pin)})
    names = [e["name"] for e in entries]
    if len(set(names)) != len(names):
        raise ValueError("two pins with the same name")
    entries.sort(key=lambda e: e["name"].encode("ascii"))
    return canonical({"file_sha256": sha256_file(checks), "pins": entries, "schema": "check-record/1"})


def main(argv):
    show_bytes = False
    files = []
    pins = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--sha256":
            if len(argv) != 2:
                break
            print(sha256_file(argv[1]))
            return 0
        if a == "--bytes":
            show_bytes = True
        elif a == "--pin":
            i += 1
            if i >= len(argv):
                break
            pins.append(argv[i])
        elif a.startswith("-"):
            break
        else:
            files.append(a)
        i += 1
    else:
        if len(files) == 1:
            try:
                data = digest_bytes(files[0], pins)
            except (OSError, ValueError) as e:
                print("digest.py: %s" % e, file=sys.stderr)
                return 2
            if show_bytes:
                sys.stdout.write(data.decode("ascii"))
            else:
                print(hashlib.sha256(data).hexdigest())
            return 0
    print(__doc__.split("\n\n")[0].strip(), file=sys.stderr)
    print("usage: digest.py [--bytes] CHECKS [--pin FILE]... | digest.py --sha256 FILE", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
