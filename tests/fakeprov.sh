# shellcheck shell=bash
# Sourced by the shell tests that need a runtime or a family that exists only in a copy of the tool. A runtime is a schema 2 definition
# (one runtime, one surface), so a fake one is built from the shipped claude-code (the local surface) or claude-platform (the cloud
# surface) under another name: it keeps their renderers, resources, barrier and adapter, and the test changes only what it is about with
# a jq filter. Needs jq. SRC is the checkout, TOOL a copy of it (TOOL/lib/providers is written).
#
#   fake_runtime SRC TOOL NAME SURFACE [FILTER]
#       TOOL/lib/providers/NAME.json: the shipped runtime of SURFACE named NAME, in no family and without its lead_session (the start
#       hook names the settings files and the shell variable of the shipped runtime, which a fake may change; a FILTER may set it), then
#       FILTER (jq, run on the whole definition). The adapter directory is copied under the new name (the adapter finds its definition by its directory name); a
#       FILTER that sets .adapter to null leaves it out, and the adapter_verbs with it.
#   fake_catalog SRC TOOL NAME [FILTER]
#       TOOL/lib/providers/catalogs/NAME.json: the claude catalog under the family name NAME, then FILTER.
#   fake_family SRC TOOL NAME [CATALOG_FILTER [LOCAL_FILTER [CLOUD_FILTER]]]
#       the catalog NAME and two runtimes of family NAME that use it, NAME-local and NAME-cloud; a project names them as
#       {"local": "NAME-local", "cloud": "NAME-cloud"}, or by the family name NAME alone (resolved with a notice).
#   native_copy DEST [bash|python3]
#       DEST: a copy (never a link) of the host's bash or python3 program, a native program a run may start (lib/runtime_exec.py).
#   pin_program ANSWERS RUNTIME PROGRAM [SCRIPT]
#       the owner's pin models.runtime_exec.local.RUNTIME in the project answers file ANSWERS, written as the fixture of a scratch
#       project (by fixture), with the sha256 of PROGRAM and of SCRIPT as they are now: a run of RUNTIME starts PROGRAM SCRIPT ARGS...
#       and never looks on PATH. unpin_program ANSWERS RUNTIME removes it.
#   pin_stubs TOOL ANSWERS [NAME...]
#       the stub of a fake command runtime (TOOL/stubs/NAME) is a script, which the ladder of a local run passes over: each NAME (every stub
#       of TOOL/stubs when none is given) is pinned in the project answers file ANSWERS (pin_program) to TOOL/native/bash, a native copy of
#       bash made once, with its stub as the pinned script. A run of NAME in that project starts bash STUB ARGS... and never looks on PATH;
#       pin again after a stub is changed (a changed stub is drift).
#   The host's clients are out of reach without anything here: tests/hermetic.sh puts a native stop of each runtime's client first on PATH,
#   which the ladder of a local run finds before a host client further down PATH (a plain launcher of the real codex).

# Stand-in for the process-box launcher. Record the public prefix, the command
# and its argv (never the environment). A marker beside it can suppress the probe
# or launch report.
fake_process_bwrap() {
  cat > "$1" <<'PY'
#!/usr/bin/python3 -I
import json, os, subprocess, sys
from pathlib import Path

root = Path(__file__).parent
report, fd = map(int, sys.argv[-2:])
with os.fdopen(fd) as f:
    spec = json.load(f)
cmd = spec["argv"]
with (root / "calls").open("a") as f:
    print(json.dumps({"prefix": sys.argv[1:sys.argv.index("--")], "command": cmd and cmd[0], "argv": cmd,
                      "cwd": spec["cwd"], "stdin": spec["expect"].get("stdin")}), file=f)
if (root / ("drop-launch" if cmd else "drop-probe")).exists():
    sys.exit(0)
os.write(report, b'{"phase":"contained"}\n')
code = subprocess.call(cmd, cwd=spec["cwd"], env=spec["env"]) if cmd else 0
os.write(report, (json.dumps(dict(phase="done", exit=code, left=False)) + "\n").encode())
PY
  chmod 755 "$1"
}

fake_runtime() {
  local src=$1 tool=$2 name=$3 surface=$4 filter=${5:-.} base
  case $surface in local) base=claude-code;; cloud) base=claude-platform;; *) echo "fake_runtime: surface local or cloud" >&2; return 2;; esac
  jq --arg n "$name" ".provider = \$n | .family = null | del(.lead_session) | ($filter) | if .adapter == null then del(.adapter_verbs) else . end" \
    "$src/lib/providers/$base.json" > "$tool/lib/providers/$name.json.new" || { rm -f "$tool/lib/providers/$name.json.new"; return 1; }
  mv "$tool/lib/providers/$name.json.new" "$tool/lib/providers/$name.json"
  rm -rf "${tool:?}/lib/providers/$name"
  if jq -e '.adapter != null' "$tool/lib/providers/$name.json" >/dev/null; then cp -r "$src/lib/providers/$base" "$tool/lib/providers/$name"; fi
}

fake_catalog() {
  local src=$1 tool=$2 name=$3 filter=${4:-.}
  mkdir -p "$tool/lib/providers/catalogs"
  jq --arg n "$name" ".family = \$n | ($filter)" "$src/lib/providers/catalogs/claude.json" > "$tool/lib/providers/catalogs/$name.json"
}

fake_family() {
  local src=$1 tool=$2 name=$3
  fake_catalog "$src" "$tool" "$name" "${4:-.}" || return 1
  fake_runtime "$src" "$tool" "$name-local" local ".family = \"$name\" | .models.catalog = \"$name\" | (${5:-.})" || return 1
  fake_runtime "$src" "$tool" "$name-cloud" cloud ".family = \"$name\" | .models.catalog = \"$name\" | (${6:-.})"
}

#   fake_command_runtime SRC TOOL NAME [FILTER]
#       TOOL/lib/providers/NAME.json: the shipped codex definition under another name, in no family (its model table is the openai catalog's),
#       a runtime of the local surface that qargi local run starts as a command. Its command is a stub, TOOL/stubs/NAME: it reads the prompt,
#       commits one file in the clone it is given with -C and writes the final message to the file it is given with -o, and nothing else. Its
#       sign-in source is a scratch file, ~/.NAME-members/auth.json of the test's HOME (the test makes it: the directory is not under ~/.codex),
#       and the variable of its run home is NAME_HOME in capitals, the dashes made underscores. FILTER (jq, run on the whole definition)
#       changes what the test is about: the barrier claim (.capabilities.read_only_barrier.value: yes, partial or no), the reads claim
#       (.dispatch.reads), the links, the override claims. For stubs invoked by name, keep the shipped private copy without
#       a refresh command (use dummy_signin.py). Absolute-path definition fixtures exercise the plain-link plan.
fake_command_runtime() {
  local src=$1 tool=$2 name=$3 filter=${4:-.} var
  var=$(tr 'a-z-' 'A-Z_' <<<"$name")_HOME
  mkdir -p "$tool/lib/providers" "$tool/stubs"
  jq --arg n "$name" --arg stub "$tool/stubs/$name" --arg v "$var" --arg from '~'"/.$name-members/auth.json" \
    ".provider = \$n | .family = null | .dispatch.argv[0] = \$stub | .dispatch.home.env = \$v
     | .dispatch.home.link[0].from = \$from | del(.dispatch.home.link[0].private.refresh) | .resources.skills.user_dir = \"~/.\(\$n)/skills\"
     | .resources.skills.exclusion.file = \"~/.\(\$n)/config.toml\" | .resources.instructions.user_file = \"~/.\(\$n)/AGENTS.md\" | ($filter)
     | if .dispatch.argv[0] == \$stub then del(.dispatch.home.link[]?.private) else . end" \
    "$src/lib/providers/codex.json" > "$tool/lib/providers/$name.json.new" || { rm -f "$tool/lib/providers/$name.json.new"; return 1; }
  mv "$tool/lib/providers/$name.json.new" "$tool/lib/providers/$name.json"
  rm -rf "${tool:?}/lib/providers/$name"
  cp -r "$src/lib/providers/codex" "$tool/lib/providers/$name"
  cat > "$tool/stubs/$name" <<'STUB'
#!/usr/bin/env bash
# the command of a fake command runtime: commits one file in the clone (-C) and writes the final message (-o)
clone='' final=''
while [ $# -gt 0 ]; do
  case $1 in -C) clone=$2; shift 2;; -o) final=$2; shift 2;; *) shift;; esac
done
cat > /dev/null
if [ -n "$clone" ]; then
  cd "$clone" || exit 1
  echo stub > stub.txt
  git add stub.txt
  git commit -q -m "Stub: a file"
fi
if [ -n "$final" ]; then echo "stub report" > "$final"; fi
STUB
  chmod +x "$tool/stubs/$name"
}

native_copy() { # DEST [bash|python3]: a copy of a native program of the host
  local src
  case ${2:-bash} in
    bash) src=$(type -P bash);;
    python3) src=$(python3 -I -c 'import os, sys; print(os.path.realpath(sys.executable))');;
    *) echo "native_copy: bash or python3" >&2; return 2;;
  esac
  src=$(readlink -f "$src") && mkdir -p "$(dirname "$1")" && cp "$src" "$1" && chmod 755 "$1"
}

pin_program() { # ANSWERS RUNTIME PROGRAM [SCRIPT]: the owner's pin of RUNTIME, as a fixture of a scratch project
  local rec
  rec=$(jq -n --arg p "$3" --arg h "$(sha256sum < "$3" | cut -c1-64)" '{program: $p, sha256: $h, by: "fixture", at: "2026-12-15T00:00:00Z"}') || return 1
  if [ -n "${4:-}" ]; then
    rec=$(jq --arg s "$4" --arg h "$(sha256sum < "$4" | cut -c1-64)" '. + {script: {path: $s, sha256: $h}}' <<<"$rec") || return 1
  fi
  jq --arg r "$2" --argjson rec "$rec" '.models.runtime_exec.local[$r] = $rec' "$1" > "$1.pin" && mv "$1.pin" "$1"
}

pin_stubs() { # TOOL ANSWERS [NAME...]: the fake command runtimes of TOOL/stubs pinned in ANSWERS to a native bash and their stubs
  local tool=$1 answers=$2 n
  shift 2
  [ $# -gt 0 ] || { for n in "$tool"/stubs/*; do [ -f "$n" ] && set -- "$@" "${n##*/}"; done; }
  [ -x "$tool/native/bash" ] || native_copy "$tool/native/bash" || return 1
  for n; do pin_program "$answers" "$n" "$tool/native/bash" "$tool/stubs/$n" || return 1; done
}

unpin_program() { # ANSWERS RUNTIME
  jq --arg r "$2" 'del(.models.runtime_exec.local[$r]) | if .models.runtime_exec.local == {} then del(.models.runtime_exec) else . end' "$1" > "$1.pin" \
    && mv "$1.pin" "$1"
}
