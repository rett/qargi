#!/usr/bin/env python3
"""Sandbox profiles of check-record/1 (spec section 6.4): write one in canonical form and print its sha256.

    profile.py builtin ID [--dir DIR]   ID is none, default or fix: print its sha256; with --dir, also write DIR/ID.json
                                        (none is never written: a file none.json is refused by an implementation)
    profile.py write ID [options]       write a profile and print its sha256
        --dir DIR | --out FILE          where (default: print the bytes to stdout instead and no sha256)
        --network loopback|host         default loopback
        --unshare a,b,c                 namespaces besides user and mount (default: ipc,net,pid for loopback, ipc,pid for host;
                                        an empty value, "", means none)
        --bind ro:PATH | overlay:PATH   repeatable
        --expose PATH                   repeatable; a path under /run, /var/run, /tmp or $XDG_RUNTIME_DIR that the step sees read-only
                                        (rev 3 D1); the field "expose" is left out of the bytes when there is none
        --terminal                      the step can make pseudo-terminals ("terminal":"private"); left out of the bytes otherwise
        --pass NAME                     repeatable; --pass-fix adds the 16 FIX_* names of the harness
        --set NAME=VALUE                repeatable
    profile.py sha256 FILE              print the sha256 of a file's bytes
    profile.py canonical FILE           exit 0 when the file is the canonical JSON of its own parse, else 1 (a file holding "expose":[] is
                                        not canonical: the field is left out when empty)

The bytes are the canonical JSON of spec section 7: sorted keys, no whitespace, ASCII only, no trailing newline. The lists inside
(unshare, binds, expose, env.pass, env.set) are sorted bytewise as the spec requires. profile.py writes what it is told and checks nothing
else, so a fixture can write a profile that an implementation must refuse. Standard library only.
"""
import hashlib
import json
import os
import sys

FIX_NAMES = [
    "FIX_CACHE", "FIX_GID", "FIX_GONE", "FIX_HARNESS_PID", "FIX_HOME", "FIX_KEY", "FIX_LEDGER", "FIX_PORT",
    "FIX_PROFILES", "FIX_REPO", "FIX_SECRET", "FIX_SOCK", "FIX_T1", "FIX_T2", "FIX_T3", "FIX_UID",
]


def canonical(obj):
    """The canonical bytes of a profile object (spec section 7, rev 3 D1): "expose" is left out when it is empty, so a profile that
    exposes nothing keeps its bytes and sha256, and a file holding "expose":[] is not canonical."""
    if isinstance(obj, dict) and obj.get("expose") == [] and "expose" in obj:
        obj = {k: v for k, v in obj.items() if k != "expose"}
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def build(pid, network="loopback", unshare=None, binds=(), passes=(), sets=(), expose=(), terminal=False):
    if unshare is None:
        unshare = ["ipc", "net", "pid"] if network == "loopback" else ["ipc", "pid"]
    profile = {
        "schema": "check-record-sandbox/1",
        "id": pid,
        "network": network,
        "unshare": sorted(unshare),
        "binds": sorted(({"mode": m, "path": p} for m, p in binds), key=lambda b: b["path"].encode("ascii")),
        "env": {
            "pass": sorted(passes),
            "set": sorted(({"name": n, "value": v} for n, v in sets), key=lambda s: s["name"].encode("ascii")),
        },
    }
    if expose:
        profile["expose"] = sorted(expose, key=lambda p: p.encode("ascii"))
    if terminal:
        profile["terminal"] = "private"
    return profile


def builtin(pid):
    if pid == "none":
        return build("none", network="host", unshare=[])
    if pid == "default":
        return build("default")
    if pid == "fix":
        return build("fix", passes=FIX_NAMES)
    raise ValueError("no built-in profile %r (none, default, fix)" % pid)


def usage():
    print(__doc__.strip(), file=sys.stderr)
    return 2


def emit(profile, dest_dir, dest_file):
    data = canonical(profile)
    path = dest_file or (os.path.join(dest_dir, profile["id"] + ".json") if dest_dir else None)
    if path is None:
        sys.stdout.write(data.decode("ascii"))
        return 0
    with open(path, "wb") as f:
        f.write(data)
    print(hashlib.sha256(data).hexdigest())
    return 0


def main(argv):
    if not argv:
        return usage()
    verb, rest = argv[0], argv[1:]
    try:
        if verb == "sha256" and len(rest) == 1:
            with open(rest[0], "rb") as f:
                print(hashlib.sha256(f.read()).hexdigest())
            return 0
        if verb == "canonical" and len(rest) == 1:
            with open(rest[0], "rb") as f:
                data = f.read()
            try:
                return 0 if canonical(json.loads(data.decode("ascii"))) == data else 1
            except ValueError:
                return 1
        if verb == "builtin" and rest:
            pid, opts = rest[0], rest[1:]
            profile = builtin(pid)
            if not opts:
                print(hashlib.sha256(canonical(profile)).hexdigest())
                return 0
            if len(opts) == 2 and opts[0] == "--dir" and pid != "none":
                return emit(profile, opts[1], None)
            return usage()
        if verb == "write" and rest:
            pid, opts = rest[0], rest[1:]
            network, unshare, binds, passes, sets, expose = "loopback", None, [], [], [], []
            dest_dir = dest_file = None
            terminal = False
            i = 0
            while i < len(opts):
                o = opts[i]
                if o == "--pass-fix":
                    passes.extend(FIX_NAMES)
                    i += 1
                    continue
                if o == "--terminal":
                    terminal = True
                    i += 1
                    continue
                if i + 1 >= len(opts):
                    return usage()
                v = opts[i + 1]
                i += 2
                if o == "--dir":
                    dest_dir = v
                elif o == "--out":
                    dest_file = v
                elif o == "--network":
                    network = v
                elif o == "--unshare":
                    unshare = [x for x in v.split(",") if x]
                elif o == "--bind":
                    mode, sep, path = v.partition(":")
                    if not sep:
                        return usage()
                    binds.append((mode, path))
                elif o == "--expose":
                    expose.append(v)
                elif o == "--pass":
                    passes.append(v)
                elif o == "--set":
                    name, sep, val = v.partition("=")
                    if not sep:
                        return usage()
                    sets.append((name, val))
                else:
                    return usage()
            return emit(build(pid, network, unshare, binds, passes, sets, expose, terminal), dest_dir, dest_file)
    except (OSError, ValueError) as e:
        print("profile.py: %s" % e, file=sys.stderr)
        return 2
    return usage()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
