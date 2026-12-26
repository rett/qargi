#!/usr/bin/env bash
# What each form of each JSON kind writes (the `writes` of lib/kinds/*.json, registry format 2) against what the verb really writes.
# Every form of every live kind but the emitter (the refusal line) is run, in a fresh copy of a prepared world each time, and the world is compared
# before and after the call: its configuration and state directories, the files of the repository's work tree, the refs of the repository and of
# its remote, the audit log. Each path that changed or was made must belong to a target the form lists (a glob for each target of the vocabulary),
# a temporary file must be gone, the audit log gets one line at most, a form listed as `[]` (--no-write) changes nothing at all, not even the time
# of a file, and some calls must show the writes they are listed for (the bound is real, not just generous). The worlds are not warmed up: the
# setup of qargi (the files and the releases directory the first load makes) is missing in each, and the handoff forms run on a cache that no
# status call has touched (no observation cache, no lock file, no acceptance marks).
#   1. the local backend, with a record whose branch is gone (the one write of a read), and the shared refs backend with integrity off and with
#      integrity advisory (a signed record, so the acceptance marks are written), each also with a remote that cannot be reached;
#   2. every form of status, check and handoff on each, and the other kinds (the run plan, the history, the list of local runs, the suite queue);
#   3. calls that carry options the forms ignore (--project, --as, --all, --brief) or two options of `precedence` map to an existing key by the
#      `forms` of the registry, and what they write is judged against that key's list;
#   4. every option of `forms` is one the verb accepts (lib/marshal.sh).
# The checks run from a checkout that is not inside a run directory (a marshal verb refuses inside one).
# Run: tests/test_kinds_writes.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0; DA=$PWD/bin/qargi; TOOL=$PWD
trap 'jobs -p | xargs -r kill 2>/dev/null; rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.net GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.net
export TMPDIR=$T/tmp; mkdir -p "$TMPDIR" "$T/pristine"
WORDS="the shared refs are fine for this project"

# ---------------------------------------------------------------- the judge: snapshots of a world, what a target is, what a form lists
cat > "$T/kw.py" <<'PY'
import fnmatch, hashlib, json, os, re, subprocess, sys

# the paths of each target of the vocabulary (lib/jsonkind.py WRITE_TARGETS), relative to a world: c is its QARGI_CONF, s its QARGI_STATE, app the project's
# repository, out the directory of the files a call is asked to make
GLOBS = {
    "marshal-record": ["s/features/app-*.json", "s/features/app-*.json.lock"],
    "refs-cache": ["ref:refs/qargi/*", "s/marshal/app.remote"],
    "observation-cache": ["s/features/.observed-app.json", "s/features/.refs-app.lock"],
    "acceptance-marks": ["s/features/.accepted-r2-app.json"],
    "audit-log": ["s/audit.log", "s/audit.log.lock"],
    "named-file": ["out/note.json"],
    "handoff-stamp": ["s/handoff/app.json"],
    "qargi-setup": ["c", "s", "c/instances.json", "c/agents.json", "s/sessions.json", "s/releases", "c/packs", "c/packs/*"],
    "temp-file": ["s/.marshal-override.*", "s/.marshal-audit.*"],
}
SKIP = ("app/.git",)
VALUE_OPTS = ("--project", "--as", "--write")


def refs(git_args):
    p = subprocess.run(["git"] + git_args + ["for-each-ref", "--format=%(refname) %(objectname)"], capture_output=True, text=True)
    return sorted(p.stdout.split("\n"))


def snap(root, origin):
    out = {}

    def walk(d):
        for e in sorted(os.scandir(d), key=lambda e: e.name):
            rel = os.path.relpath(e.path, root)
            if rel in SKIP:
                continue
            st = e.stat(follow_symlinks=False)
            if e.is_symlink():
                out[rel] = ["l", os.readlink(e.path)]
            elif e.is_dir(follow_symlinks=False):
                out[rel] = ["d", oct(st.st_mode & 0o7777)]
                walk(e.path)
            else:
                with open(e.path, "rb") as f:
                    h = hashlib.sha256(f.read()).hexdigest()
                out[rel] = ["f", oct(st.st_mode & 0o7777), st.st_size, st.st_mtime_ns, h]
    walk(root)
    refs_local = refs(["-C", os.path.join(root, "app")])
    refs_origin = refs(["--git-dir", origin])
    audit = os.path.join(root, "s", "audit.log")
    lines = len(open(audit, encoding="utf-8", errors="replace").read().splitlines()) if os.path.exists(audit) else 0
    return {"files": out, "refs": refs_local, "origin": refs_origin, "audit_lines": lines}


def glob_match(rel, pat):
    return fnmatch.fnmatchcase(rel, pat)


def targets_of(rel, kind):
    """The targets whose paths this path is (or, for a directory, holds)."""
    found = set()
    for t, pats in GLOBS.items():
        for pat in pats:
            if pat.startswith("ref:"):
                continue
            if glob_match(rel, pat) or (kind == "d" and (pat.startswith(rel + "/"))):
                found.add(t)
    return found


def judge(before, after, tool, kind, key, need):
    reg = json.load(open(os.path.join(tool, "lib", "kinds", kind + ".json")))
    listed = reg["writes"].get(key)
    if listed is None:
        return False, "the registry of %s has no form %r" % (kind, key)
    allowed = {e["target"] for e in listed}
    problems, seen = [], set()
    b, a = before["files"], after["files"]
    for rel in sorted(set(b) | set(a)):
        x, y = b.get(rel), a.get(rel)
        if x == y:
            continue
        what = "removed" if y is None else ("made" if x is None else "changed")
        kind_of = (y or x)[0]
        ts = targets_of(rel, kind_of)
        if re.search(r"\.tmp\.[0-9]+$", rel):
            problems.append("a temporary file was left: %s" % rel)
        elif kind_of == "d" and what == "changed":
            continue            # a directory's mode: only the setup or a target's own directory (below) may change it
        elif not ts:
            problems.append("%s %s: it belongs to no target" % (what, rel))
        elif not (ts & allowed):
            problems.append("%s %s: it belongs to %s, which the form does not list" % (what, rel, "/".join(sorted(ts))))
        else:
            seen |= ts & allowed
        if re.search(r"(^|/)\.marshal-(override|audit)\.", rel) and y is not None:
            problems.append("a temporary file was left: %s" % rel)
    # a directory that changed its mode (not made, not removed) is the setup mending it, and only that
    for rel in sorted(set(b) & set(a)):
        if b[rel] != a[rel] and a[rel][0] == "d" and b[rel][0] == "d":
            if "qargi-setup" not in allowed or rel not in ("c", "s"):
                problems.append("changed the mode of the directory %s" % rel)
            else:
                seen.add("qargi-setup")
    if before["refs"] != after["refs"]:
        old, new = set(before["refs"]), set(after["refs"])
        for line in sorted(old ^ new):
            ref = line.split(" ")[0]
            if not ref:
                continue
            if ref.startswith("refs/qargi/") and "refs-cache" in allowed:
                seen.add("refs-cache")
            else:
                problems.append("a ref of the repository changed: %s" % ref)
    if before["origin"] != after["origin"]:
        problems.append("the remote changed: %s" % sorted(set(before["origin"]) ^ set(after["origin"]))[:3])
    if after["audit_lines"] - before["audit_lines"] > 1:
        problems.append("the audit log got %d lines, one at most" % (after["audit_lines"] - before["audit_lines"]))
    if not allowed and (before["files"] != after["files"] or before["refs"] != after["refs"]):
        problems.append("a form that lists nothing changed something")
    missing = [t for t in need.split(",") if t and t not in seen]
    if missing:
        problems.append("expected to write %s and did not" % "/".join(missing))
    return (not problems), ("; ".join(problems) if problems else (", ".join(sorted(seen)) or "nothing"))


def option_arity(tok):
    return 1 if tok in VALUE_OPTS else 0


def form_key(tool, kind, tokens):
    """The key of `writes` that a call maps to: the registry's `forms` applied as the docs say (drop `ignore` with the value, keep the first of `precedence`)."""
    reg = json.load(open(os.path.join(tool, "lib", "kinds", kind + ".json")))
    ignore, prec = reg["forms"]["ignore"], reg["forms"]["precedence"]
    head, rest = tokens[:2], tokens[2:]
    carried, name, i, jsn = [], None, 0, False
    value = None
    while i < len(rest):
        t = rest[i]
        if t in ignore:
            i += 1 + option_arity(t)
            continue
        if t in prec:
            carried.append(t)
            if option_arity(t):
                value = "FILE"
                i += 1
            i += 1
            continue
        if t == "--json":
            jsn = True
        elif t.startswith("--"):
            raise SystemExit("an option the form does not know: " + t)
        elif name is None:
            name = "NAME"
        i += 1
    kept = [p for p in prec if p in carried][:1]
    key = " ".join(head + ([name] if name else []) + (["--json"] if jsn else []) + kept + ([value] if kept and kept[0] == "--write" else []))
    if key not in reg["writes"]:
        raise SystemExit("no form %r in %s" % (key, kind))
    return key


def main(argv):
    cmd = argv[0]
    if cmd == "snap":
        json.dump(snap(argv[1], argv[2]), open(argv[3], "w"))
    elif cmd == "judge":
        ok, msg = judge(json.load(open(argv[1])), json.load(open(argv[2])), *argv[3:7])
        print(msg)
        return 0 if ok else 1
    elif cmd == "key":
        print(form_key(argv[1], argv[2], argv[3:]))
    elif cmd == "options":
        # every option of `forms` of the kind is one that lib/marshal.sh accepts for the verb
        tool, kind, verb = argv[1:4]
        reg = json.load(open(os.path.join(tool, "lib", "kinds", kind + ".json")))
        text = open(os.path.join(tool, "lib", "marshal.sh")).read()
        m = re.search(r"^\s+%s\) want='([^']*)'" % verb, text, re.M)
        want = set(m.group(1).split())
        extra = [o for o in reg["forms"]["ignore"] + reg["forms"]["precedence"] if o not in want]
        print("the options of forms that marshal %s does not take: %s" % (verb, extra) if extra else "ok")
        return 1 if extra else 0
    return 0


sys.exit(main(sys.argv[1:]))
PY

# ---------------------------------------------------------------- the worlds
export QARGI_PROJECT=app QARGI_LEAD=op QARGI_REMOTE_TIMEOUT=3
# M WORLD ARGS...: qargi in the world (its repository is the current directory)
M() { local w=$1; shift; (cd "$T/m/$w/app" && env HOME="$T/m/$w/home" QARGI_CONF="$T/m/$w/c" QARGI_STATE="$T/m/$w/s" "$DA" "$@"); }
# own WORLD VERB...: an owner verb of the marshal, the plan and then the apply with its token and the words
own() { local w=$1 tk; shift; tk=$(M "$w" marshal "$@" | sed -n 's/^plan token: \([0-9a-f]*\).*/\1/p'); [ -n "$tk" ] || { echo "no plan token for marshal $*"; return 1; }; M "$w" marshal "$@" --plan "$tk" --approved "$WORDS"; }
origin_of() { echo "$T/origin-$1.git"; }
setup_machine() { # WORLD: its own remote (the worlds share no records), the machine, the answers with a runtime for each surface (the handoff needs one), two feature branches and the directory of the files a call makes
  ORIGIN=$(origin_of "$1"); make_origin "$ORIGIN"
  make_machine "$1"
  git -C "$T/m/$1/app" remote set-url origin "$ORIGIN"
  jq '.models = {provider: {local: "claude-code", cloud: "claude-platform"}}' "$T/m/$1/c/projects/app.json" > "$T/p.tmp" && cp "$T/p.tmp" "$T/m/$1/c/projects/app.json"
  for n in r1 r2; do git -C "$T/m/$1/app" branch "feature/$n" develop; done
  mkdir -p "$T/m/$1/out"
  printf '%s\n' '{"kind": "qargi-run-plan", "schema": 1, "project": "app", "target_feature": "r1", "nodes": [{"id": "a", "task": "do a", "role": "build", "scope": ["lib/"], "done": "true", "review_kind": "none"}]}' > "$T/m/$1/out/plan.json"
}
cold() { # WORLD: the caches no status call has touched and the setup of qargi that its first load makes: none of it is there
  local w=$T/m/$1
  rm -f "$w/s/features/.observed-app.json" "$w/s/features/.refs-app.lock" "$w/s/features/.accepted-r2-app.json" "$w/c/instances.json" "$w/c/agents.json" "$w/s/sessions.json"
  rm -rf "$w/s/releases" "$w/s/handoff"
}
keep_world() { cp -a "$T/m/$1" "$T/pristine/$1"; }
# restore WORLD: the prepared world again, as it was before any call
restore() { rm -rf "$T/m/$1" && cp -a "$T/pristine/$1" "$T/m/$1"; }

setup_machine lo
M lo marshal claim r1 --as alice --goal "the first" >/dev/null 2>&1 || no "setup: claim r1 (local)"
M lo marshal claim r2 --as bob --goal "the second" >/dev/null 2>&1 || no "setup: claim r2 (local)"
git -C "$T/m/lo/app" branch -D feature/r2 >/dev/null 2>&1       # the branch of r2 is gone: its record is a ghost, which a read marks abandoned
cold lo; keep_world lo

setup_machine ro
own ro enable >/dev/null 2>&1 || no "setup: enable (integrity off)"
M ro marshal claim r1 --as alice --goal "shared" >/dev/null 2>&1 || no "setup: claim r1 (refs, integrity off)"
M ro marshal status --all --json >/dev/null 2>&1 || no "setup: the first read (refs, integrity off)"
cold ro; keep_world ro

setup_machine ra
own ra enable >/dev/null 2>&1 || no "setup: enable (integrity advisory)"
line=$(own ra key init --principal k@kinds | grep -m1 'namespaces="qargi-marshal" ssh-ed25519 ' | sed 's/^[[:space:]]*//')
[ -n "$line" ] && own ra signers add --line "$line" >/dev/null 2>&1 || no "setup: the key and the signer (integrity advisory)"
jq '.integrity = "advisory"' "$T/m/ra/s/marshal/app.enabled" > "$T/en.tmp" && cp "$T/en.tmp" "$T/m/ra/s/marshal/app.enabled"
M ra marshal claim r1 --as alice --goal "signed" >/dev/null 2>&1 || no "setup: claim r1 (refs, integrity advisory)"
M ra marshal status r1 --json >/dev/null 2>&1 || no "setup: the read that accepts the signed record (integrity advisory)"
cold ra; keep_world ra
[ -s "$T/pristine/ra/s/marshal/app.signers" ] && [ ! -e "$T/pristine/ra/s/features/.accepted-r2-app.json" ] && ok "setup: three worlds, none warmed up (no setup file, no observation cache, no acceptance marks)" || no "setup: the advisory world has no signers file or still has its marks"

# ---------------------------------------------------------------- one call, judged
# call KIND KEY WORLD CONTEXT NEED RCS -- ARGS...: the prepared WORLD again, qargi ARGS in it (context unreach: the remote of the repository cannot be reached),
# and what changed judged against the targets that the form KEY of KIND lists; NEED: the targets (comma separated) that the call must be seen to write
call() {
  local kind=$1 key=$2 world=$3 ctx=$4 need=$5 rcs=$6 rc=0 msg; shift 7
  restore "$world"
  [ "$ctx" != unreach ] || git -C "$T/m/$world/app" remote set-url origin "$T/nowhere.git"
  python3 "$T/kw.py" snap "$T/m/$world" "$(origin_of "$world")" "$T/before.json"
  M "$world" "$@" >"$T/o" 2>"$T/e" </dev/null || rc=$?
  python3 "$T/kw.py" snap "$T/m/$world" "$(origin_of "$world")" "$T/after.json"
  case ",$rcs," in *",$rc,"*) ;; *) no "$kind: $key [$world/$ctx]: exit $rc, not $rcs: $(head -c 300 "$T/e")"; return;; esac
  if msg=$(python3 "$T/kw.py" judge "$T/before.json" "$T/after.json" "$TOOL" "$kind" "$key" "$need"); then ok "$kind: $key [$world/$ctx] writes: $msg"; else no "$kind: $key [$world/$ctx]: $msg"; fi
}
# the targets that the plain forms must be seen to write in each world and context
need_plain() { # WORLD CONTEXT -> NEED
  case $1 in lo) echo "qargi-setup,marshal-record";; ro) [ "$2" = unreach ] && echo "qargi-setup,observation-cache" || echo "qargi-setup,observation-cache,refs-cache";;
    ra) [ "$2" = unreach ] && echo "qargi-setup,observation-cache,acceptance-marks" || echo "qargi-setup,observation-cache,refs-cache,acceptance-marks";; esac
}
need_nofetch() { case $1 in lo) echo "qargi-setup,marshal-record";; ro) echo "qargi-setup,observation-cache";; ra) echo "qargi-setup,observation-cache,acceptance-marks";; esac; }

# ---------------------------------------------------------------- (1)(2) status, check and handoff: every form, in every world and context
for world in lo ro ra; do
  contexts="normal"; [ "$world" = lo ] || contexts="normal unreach"
  name=r1; [ "$world" = lo ] && name=r2        # the local world has a ghost: r2
  for ctx in $contexts; do
    plain=$(need_plain "$world" "$ctx"); nofetch=$(need_nofetch "$world")
    # status
    call qargi-marshal-status "marshal status --json" "$world" "$ctx" "$plain" 0 -- marshal status --json
    call qargi-marshal-status "marshal status NAME --json" "$world" "$ctx" "$plain" 0 -- marshal status "$name" --json
    call qargi-marshal-status "marshal status --json --no-fetch" "$world" "$ctx" "$nofetch" 0 -- marshal status --json --no-fetch
    call qargi-marshal-status "marshal status NAME --json --no-fetch" "$world" "$ctx" "$nofetch" 0 -- marshal status "$name" --json --no-fetch
    call qargi-marshal-status "marshal status --json --no-write" "$world" "$ctx" "" 0 -- marshal status --json --no-write
    call qargi-marshal-status "marshal status NAME --json --no-write" "$world" "$ctx" "" 0 -- marshal status "$name" --json --no-write
    # check: a remote that cannot be asked is a refusal (exit 3) unless the call says it may go on
    crc=0; [ "$ctx" != unreach ] || crc=3
    call qargi-marshal-check "marshal check --json" "$world" "$ctx" "qargi-setup" "$crc" -- marshal check --json
    call qargi-marshal-check "marshal check NAME --json" "$world" "$ctx" "qargi-setup" "$crc" -- marshal check "$name" --as alice --json
    call qargi-marshal-check "marshal check --json --no-fetch" "$world" "$ctx" "$nofetch" 0 -- marshal check --json --no-fetch
    call qargi-marshal-check "marshal check NAME --json --no-fetch" "$world" "$ctx" "$nofetch" 0 -- marshal check "$name" --as alice --json --no-fetch
    call qargi-marshal-check "marshal check --json --no-write" "$world" "$ctx" "" 0 -- marshal check --json --no-write
    call qargi-marshal-check "marshal check NAME --json --no-write" "$world" "$ctx" "" 0 -- marshal check "$name" --as alice --json --no-write
    assume=$plain; [ "$ctx" != unreach ] || assume="$plain,audit-log"
    call qargi-marshal-check "marshal check --json --assume-unreachable-ok" "$world" "$ctx" "$assume" 0 -- marshal check --json --assume-unreachable-ok
    call qargi-marshal-check "marshal check NAME --json --assume-unreachable-ok" "$world" "$ctx" "$assume" 0 -- marshal check "$name" --as alice --json --assume-unreachable-ok
  done
  # handoff: on a cache that no earlier call has written
  call qargi-handoff "marshal handoff --json" "$world" normal "qargi-setup" 0 -- marshal handoff --json
  call qargi-handoff "marshal handoff NAME --json" "$world" normal "qargi-setup" 0 -- marshal handoff "$name" --json
  call qargi-handoff "marshal handoff --json --write FILE" "$world" normal "qargi-setup,named-file,handoff-stamp" 0 -- marshal handoff --json --write "$T/m/$world/out/note.json"
  call qargi-handoff "marshal handoff NAME --json --write FILE" "$world" normal "qargi-setup,named-file,handoff-stamp" 0 -- marshal handoff "$name" --json --write "$T/m/$world/out/note.json"
done

# the handoff on the refs backend makes no lock file, no observation cache and no acceptance marks, by name
for world in ro ra; do
  restore "$world"; M "$world" marshal handoff --json >"$T/o" 2>"$T/e" </dev/null
  [ ! -e "$T/m/$world/s/features/.refs-app.lock" ] && [ ! -e "$T/m/$world/s/features/.observed-app.json" ] && [ ! -e "$T/m/$world/s/features/.accepted-r2-app.json" ] \
    && ok "handoff [$world]: no lock file, no observation cache and no acceptance marks were made" || no "handoff [$world]: it wrote the lock file, the observation cache or the marks: $(ls -A "$T/m/$world/s/features")"
done
# a check that does not fetch makes no temporary file for an override: mktemp is logged, and the call that fetches shows that the log works
mkdir -p "$T/shim"
{ echo '#!/bin/sh'; echo 'echo "$*" >> "$T_MKTEMP_LOG"'; echo "exec $(type -P mktemp) \"\$@\""; } > "$T/shim/mktemp"; chmod 755 "$T/shim/mktemp"
for form in "--no-fetch --assume-unreachable-ok" "--assume-unreachable-ok"; do
  restore ro; : > "$T/mk.log"
  # shellcheck disable=SC2086  # the words of the options
  (cd "$T/m/ro/app" && env PATH="$T/shim:$PATH" T_MKTEMP_LOG="$T/mk.log" HOME="$T/m/ro/home" QARGI_CONF="$T/m/ro/c" QARGI_STATE="$T/m/ro/s" "$DA" marshal check r1 --as alice --json $form) >"$T/o" 2>"$T/e" </dev/null
  made=$(grep -c 'marshal-override' "$T/mk.log")
  case $form in
    --no-fetch*) [ "$made" = 0 ] && ok "check $form makes no temporary file for an override" || no "check $form made the temporary file of the override";;
    *) [ "$made" = 1 ] && ok "check $form makes the temporary file of the override (the log of mktemp works)" || no "check $form: the log of mktemp says $made override files: $(cat "$T/mk.log")";;
  esac
done

# ---------------------------------------------------------------- the other kinds: the forms of the drafts, in the local world
PLAN=$T/m/lo/out/plan.json
call qargi-run-plan "flow plan check FILE" lo normal "" "0,1" -- flow plan check "$PLAN"
call qargi-run-plan-check "flow plan check FILE --json" lo normal "" "0,1" -- flow plan check "$PLAN" --json
call qargi-history "history --json" lo normal "" "0,1" -- history --json
call qargi-history-entry "history show ID --json" lo normal "" "0,1" -- history show abcd1234 --project app --json
call qargi-history-stats "history stats --json" lo normal "" "0,1" -- history stats --project app --json
call qargi-local-list "local list --json" lo normal "qargi-setup" "0,1" -- local list --json
call qargi-local-list "local list --lanes --json" lo normal "qargi-setup" "0,1" -- local list --lanes --json
call qargi-suite-queue "suite status --json" lo normal "qargi-setup" "0,1" -- suite status --json
call qargi-report-approvals "report approvals --json" lo normal "" "0" -- report approvals --json

# ---------------------------------------------------------------- (3) a call maps to its key by `forms`, and what it writes is judged against that key's list
# sample KIND WORLD TOKENS...: the key of the call, found by the forms of the registry, and the call run and judged against it
sample() {
  local kind=$1 world=$2 key; shift 2
  key=$(python3 "$T/kw.py" key "$TOOL" "$kind" "$@" 2>&1) || { no "forms: $* maps to no key ($key)"; return; }
  ok "forms: $* is the key '$key'"
  call "$kind" "$key" "$world" normal "" "0,1,3" -- "$@"
}
for world in lo ro; do
  sample qargi-marshal-status "$world" marshal status --all --history --brief --json --project app --as bob --no-fetch
  sample qargi-marshal-status "$world" marshal status --project app --as bob --all --json --no-write --no-fetch
  sample qargi-marshal-status "$world" marshal status --json --no-fetch --no-write
  sample qargi-marshal-check "$world" marshal check --as alice --project app --json --no-fetch --assume-unreachable-ok
  sample qargi-marshal-check "$world" marshal check --json --assume-unreachable-ok --no-write
  sample qargi-marshal-check "$world" marshal check r1 --as alice --project app --json --assume-unreachable-ok --no-fetch
  sample qargi-handoff "$world" marshal handoff r1 --as x --project app --json --write "$T/m/$world/out/note.json"
  sample qargi-handoff "$world" marshal handoff --project app --as x --json
done
[ "$(python3 "$T/kw.py" key "$TOOL" qargi-marshal-check marshal check r1 --json --no-fetch --assume-unreachable-ok)" = "marshal check NAME --json --no-fetch" ] \
  && ok "forms: check NAME --json --no-fetch --assume-unreachable-ok is the key of --no-fetch (the first of precedence that the call carries)" || no "forms: the precedence of check"

# ---------------------------------------------------------------- (4) the options of `forms` are the verb's own
for kv in "qargi-marshal-status status" "qargi-marshal-check check" "qargi-handoff handoff"; do
  # shellcheck disable=SC2086  # the two words
  set -- $kv
  msg=$(python3 "$T/kw.py" options "$TOOL" "$1" "$2") && ok "forms of $1: every option is one that marshal $2 accepts" || no "forms of $1: $msg"
done

[ "$fail" = 0 ] && echo "all ok" || { echo "FAILED"; exit 1; }
