#!/usr/bin/env python3
"""The checks digest of check-record/2 (statement document, section 3.2), computed independently of any implementation.

    digest.py CHECKS [--pin FILE]...    print the digest (64 hex characters)
    digest.py --bytes CHECKS [--pin FILE]...
                                        print the canonical JSON the digest is the sha256 of
    digest.py --sha256 FILE             print the sha256 of a file

The digest is the sha256 of these canonical JSON bytes, with no trailing newline:

    {"file_sha256":"<sha256 of the checks file>","pins":[{"name":"<NAME>","sha256":"<sha256 of the pin>"},...],"schema":"check-record/2"}

NAME is the pin's basename. The pins are sorted bytewise by name; an empty list is []. The sandbox profile is not part of the digest.
Standard library only; exit 2 on a usage error or a file that is unreadable or not a regular one.
"""
import hashlib
import json
import os
import re
import stat
import sys

NAME_RE = re.compile(r"[A-Za-z0-9._-]{1,128}\Z")


def sha256_file(path):
    h = hashlib.sha256()
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK), "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise ValueError("%s is not a regular file" % path)
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical(obj):
    """The byte form of the statement document, section 2.1."""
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
    return canonical({"file_sha256": sha256_file(checks), "pins": entries, "schema": "check-record/2"})


def parse(argv):
    """(mode, checks file, [pin]), or None for a call that is not one of the usage."""
    if len(argv) == 2 and argv[0] == "--sha256":
        return "sha256", argv[1], []
    mode, files, pins, args = "digest", [], [], list(argv)
    while args:
        a = args.pop(0)
        if a == "--bytes":
            mode = "bytes"
        elif a == "--pin" and args:
            pins.append(args.pop(0))
        elif a.startswith("-"):
            return None
        else:
            files.append(a)
    return (mode, files[0], pins) if len(files) == 1 else None


def main(argv):
    call = parse(argv)
    if call is None:
        print(__doc__.split("\n\n")[0].strip(), file=sys.stderr)
        print("usage: digest.py [--bytes] CHECKS [--pin FILE]... | digest.py --sha256 FILE", file=sys.stderr)
        return 2
    mode, path, pins = call
    try:
        if mode == "sha256":
            print(sha256_file(path))
        elif mode == "bytes":
            sys.stdout.write(digest_bytes(path, pins).decode("ascii"))
        else:
            print(hashlib.sha256(digest_bytes(path, pins)).hexdigest())
    except (OSError, ValueError) as e:
        print("digest.py: %s" % e, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
