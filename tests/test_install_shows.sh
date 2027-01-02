#!/usr/bin/env bash
# install.sh shows first and says what is missing, on hermetic homes and a copy of the tool. Run: tests/test_install_shows.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
unset XDG_DATA_HOME
ROOT=$PWD; T=$(mktemp -d); fail=0
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
PATH=${PATH#"$HERMETIC/bin:"}  # the real python3: these runs write, or must not write, what a user's run writes

TL=$T/tool; copy_tool "$ROOT" "$TL"; cp "$ROOT/install.sh" "$ROOT/Makefile" "$TL/"; mkdir -p "$TL/completions" "$TL/man"; cp "$ROOT"/completions/* "$TL/completions/"; cp "$ROOT/man/qargi.1" "$TL/man/"
cp -r "$ROOT/examples" "$TL/"
VR=tests/conformance/check-record/verify-record.py; TY=tests/conformance/check-record/golden/check-record-2/predicate-type
for f in "$VR" "$TY"; do mkdir -p "$TL/${f%/*}"; cp "$ROOT/$f" "$TL/$f"; done
find "$TL" -name __pycache__ -prune -exec rm -rf {} +
mkdir -p "$T/sudo"; printf '#!/bin/sh\ntouch "%s/sudo-ran"\n' "$T" > "$T/sudo/sudo"; chmod 755 "$T/sudo/sudo"; PATH=$T/sudo:$PATH

H=$T/home1; mkdir -p "$H"
inst() { env -u QARGI_CONF -u QARGI_STATE -u QARGI_HOME HOME="$H" XDG_CONFIG_HOME="$H/.config" bash "$TL/install.sh" "$@"; }
paths() { find "$H" "$TL" | sort; }
sums() { paths; find "$H" "$TL" -type f -exec md5sum {} + | sort; }
stamps() { find "$H" "$TL" ! -type d -printf '%p\t%s %T@ %i\n' | sort; }
# shows NAME FLAGS...: a dry run that changes nothing, then the real run, compared with what was listed
shows() {
  local what=$1; shift
  local before out rc
  before=$(sums); out=$(inst --user "$@" --dry-run --verbose 2>&1); rc=$?; short=$(inst --user "$@" --dry-run 2>&1)
  summed "$what"
  { [ "$rc" = 0 ] && [ "$(sums)" = "$before" ]; } && ok "$what: --dry-run changes nothing in the home or the tool" || no "$what dry run (rc=$rc): $(diff <(echo "$before") <(sums) | head -5)"
  sed -n 's/^would write //p' <<<"$out" | sort > "$T/write"; sed -n 's/^would remove //p' <<<"$out" | sort > "$T/remove"
  paths > "$T/before"; stamps > "$T/s0"; out=$(inst --user "$@" 2>&1); rc=$?; paths > "$T/after"; stamps > "$T/s1"
  [ "$rc" = 0 ] || no "$what: the real run (rc=$rc): $out"
  { comm -13 "$T/before" "$T/after"; comm -13 "$T/s0" "$T/s1" | cut -f1; } | sort -u > "$T/made"; comm -23 "$T/before" "$T/after" > "$T/gone"
}
# summed NAME: the list $short is $out but for the .pyc files, given as a number and directories
summed() {
  local v n want=0 rest='s#^would \(write\|remove\) .*/__pycache__\(/[^/]*\.pyc\)\?$##; /^would [a-z]* [0-9]* compiled copies/d; /^$/d; /^checking this machine/,$d'
  for v in write remove; do
    n=$(grep -c "^would $v .*/__pycache__/[^/]*\.pyc$" <<<"$out")
    [ "$n" = 0 ] || { want=$((want + 1)); [ "$(sed -n "s/^would $v $n compiled copies .* in \(.*\); --verbose lists each$/\1/p" <<<"$short" | sed 's/, /\n/g' | sort)" = "$(sed -n "s#^would $v \(.*/__pycache__\)/[^/]*\.pyc\$#\1#p" <<<"$out" | sort -u)" ] || { no "$1: the $v line of the compiled files: $short"; return; }; }
  done
  { [ "$(grep -c " compiled copies " <<<"$short")" = "$want" ] && ! grep -q '__pycache__/' <<<"$short" && [ "$(sed "$rest" <<<"$short")" = "$(sed "$rest" <<<"$out")" ]; } \
    && ok "$1: without --verbose the compiled files are $want line(s) with their number and directories, and the rest is the same" || no "$1 summed: $(diff <(echo "$out") <(echo "$short") | head -8)"
}
lists() { [ -s "$T/write" ] && [ -z "$(comm -23 "$T/made" "$T/write")" ]; }
shows "a first install"
{ lists && [ -z "$(comm -13 "$T/made" "$T/write")" ]; } && ok "and lists exactly the paths the real run then makes" || no "listed and made differ: $(diff "$T/write" "$T/made" | head -10)"
shows "the same install again"
lists && ok "a rerun: every file it writes or rewrites is listed" || no "rerun: $(comm -23 "$T/made" "$T/write" | head -5)"
grep -qF "The command, its manual page, the completions and the skills would be symbolic links to the files in $TL, so keep that directory" <<<"$short" && ok "the dry run says what is linked to what" || no "links: $(head -3 <<<"$short")"
shows "--copy over links" --copy
grep -qF "would be copies of the files in $TL" <<<"$short" && ok "and with --copy what is copied" || no "copies: $(head -3 <<<"$short")"
{ lists && [ -z "$(comm -23 "$T/gone" <(sort -u "$T/remove" "$T/write"))" ]; } && ok "over an install: it lists the paths made and those removed" || no "copy: $(comm -23 "$T/made" "$T/write" | head -5) / $(comm -23 "$T/gone" "$T/remove" | head -5)"
{ grep -qx "$H/.local/share/qargi/$VR" "$T/write" && cmp -s "$ROOT/$VR" "$H/.local/share/qargi/$VR" && cmp -s "$ROOT/$TY" "$H/.local/share/qargi/$TY" \
  && [ "$(find "$H/.local/share/qargi/tests" -type f | sort)" = "$(printf '%s\n' "$H/.local/share/qargi/$TY" "$H/.local/share/qargi/$VR" | sort)" ]; } \
  && ok "the copy holds the program that checks a record, and the dry run lists it" || no "verifier: $(grep /tests "$T/write") $(find "$H/.local/share/qargi/tests" 2>&1)"
shows "--copy again" --copy
lists && ok "a --copy rerun: the rewritten copies and their bytecode are listed" || no "copy rerun: $(comm -23 "$T/made" "$T/write" | head -5)"
shows "links over the copy"
{ lists && [ -s "$T/gone" ] && [ -z "$(comm -23 "$T/gone" <(sort -u "$T/remove" "$T/write"))" ]; } && ok "back to links: the removal of the tool copy is listed" || no "relink: $(comm -23 "$T/gone" "$T/remove" | head -5)"
out=$(inst --user --uninstall --dry-run 2>&1); rc=$?
{ [ "$rc" = 2 ] && [ -L "$H/.local/bin/qargi" ]; } && ok "--dry-run with --uninstall is refused and removes nothing" || no "uninstall --dry-run (rc=$rc): $out"
inst --user --uninstall >/dev/null 2>&1
git init -q "$T/repo"
for P in "$T/repo/new/dir" "$T/plain"; do
  all() { find "$H" "$TL" "$T/repo" "$T/plain" ! -type d -printf '%p\t%s %T@ %i\n' 2>/dev/null | sort; find "$H" "$TL" "$T/repo" "$T/plain" -type d 2>/dev/null; }
  all | sort > "$T/before"; out=$(inst --project "$P" --dry-run --verbose 2>&1); rc=$?; all | sort > "$T/after"
  { [ "$rc" = 0 ] && cmp -s "$T/before" "$T/after"; } && ok "--project ${P##*/}: --dry-run changes nothing" || no "project dry run (rc=$rc): $out"
  sed -n 's/^would write //p' <<<"$out" | sort > "$T/write"; inst --project "$P" >/dev/null 2>&1; all | sort > "$T/after"
  comm -13 "$T/before" "$T/after" | cut -f1 | sort -u > "$T/made"
  { grep -q qargi-task "$T/made" && [ -z "$(comm -23 "$T/made" "$T/write")" ]; } && ok "--project ${P##*/}: and lists every path the run writes" || no "project: $(comm -23 "$T/made" "$T/write" | head -5)"
  inst --project "$P" --uninstall >/dev/null 2>&1
done

H=$T/home0; mkdir -p "$H"; out=$(inst --help 2>/dev/null); rc=$?
{ [ "$rc" = 0 ] && [ -z "$(ls -A "$H")" ] && [ "$(sed -nE 's/^  (--[a-z-]+)( [A-Z]+)?  +[^ ].*/\1/p' <<<"$out" | sort)" = "$({ echo --help; sed -nE 's/^    (--[a-z-]+)\).*/\1/p' "$TL/install.sh"; } | sort)" ]; } \
  && ok "--help has a line for each option and writes nothing" || no "--help (rc=$rc): $out"
out=$(inst --nonsense 2>&1); rc=$?; { [ "$rc" = 2 ] && [ "$(wc -l <<<"$out")" = 1 ] && grep -q "^usage: install.sh " <<<"$out"; } && ok "an unknown option: the usage line, exit 2" || no "unknown option (rc=$rc): $out"

ALL=$PATH
NONE=$(python3 -I tests/hermetic.py hide "$T/noagent" claude codex) || exit 1
H=$T/home2; mkdir -p "$H"
PATH=$NONE; out=$(inst --user 2>&1); rc=$?; PATH=$ALL
R=$H/.qargi/config/install.d
{ [ "$rc" = 0 ] && [ -L "$H/.local/bin/qargi" ] && [ "$(ls "$R")" = shared.manifest ] && [ ! -e "$H/.claude" ] && [ ! -e "$H/.codex" ] \
  && grep -q "no agent program found on PATH (looked for claude, codex)" <<<"$out" && grep -q "install.sh --user --runtime NAME" <<<"$out" && { ! python3 -I -B "$TL/lib/sandbox_help.py" >/dev/null || grep -q "^next: qargi try " <<<"$out"; }; } \
  && ok "with no agent program: the command, man page and completions, no skills directory, and qargi try as the next step" || no "command only (rc=$rc): $out $(ls -A "$H" "$R" 2>&1)"
out=$(inst --user 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(ls "$R")" = shared.manifest ] && [ ! -e "$H/.claude" ]; } && ok "a later bare run, the programs on PATH now, adds no runtime" || no "rerun added a runtime (rc=$rc): $(ls "$R")"
out=$(inst --user --uninstall 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$H/.local/bin" ] && [ ! -e "$R" ] && [ ! -e "$H/.qargi/config/install.json" ]; } && ok "uninstall from the command-only state removes what was recorded" || no "uninstall command only (rc=$rc): $out"
H=$T/home7; mkdir -p "$H"; BOXED=$(python3 -I -B "$TL/lib/sandbox_help.py" >/dev/null && echo 1)
printf '#!/bin/sh\n[ "$1" != --version ] || { echo bubblewrap 0.9.0; exit 0; }\necho "bwrap: setting up uid map: Permission denied" >&2\nexit 1\n' > "$T/nobox"; chmod 755 "$T/nobox"
PATH=$NONE; out=$(QARGI_BWRAP=$T/nobox inst --user 2>&1); rc=$?; PATH=$ALL
{ [ "$rc" = 0 ] && grep -q "^this machine does not let qargi set up its sandbox, so no task can be checked or merged here yet" <<<"$out" && grep -q "^  to do " <<<"$out" \
  && [ "$(grep '^next: ' <<<"$out")" = "next: let the sandbox work (\"to do\" above), then run this again: $TL/install.sh --user" ]; } \
  && ok "where the sandbox fails the install ends well, says so, and does not name qargi try" || no "no sandbox (rc=$rc): $out"
mkdir -p "$H/.qargi/config/projects" "$H/.cache/qargi-try"; echo '{}' > "$H/.qargi/config/projects/x.json"; before=$(find "$TL" -name '*.pyc' | wc -l)
echo mine > "$TL/lib/__pycache__/mine.cpython-1.pyc"; out=$(inst --user --uninstall 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$before" -gt 100 ] && [ "$(find "$TL" -name '*.pyc')" = "$TL/lib/__pycache__/mine.cpython-1.pyc" ]; } && ok "the uninstall removes the compiled files of the install, and no other" || no "compiled files (rc=$rc, $before): $(find "$TL" -name '*.pyc' | head -3)"
{ grep -q "^kept, because" <<<"$out" && grep -q "^  $H/.qargi    your data" <<<"$out" && grep -q "qargi setup wrote in your repositories" <<<"$out" && grep -q "qargi try --clean" <<<"$out" && grep -q "^  $TL    the files qargi" <<<"$out"; } \
  && ok "and it names what stays, and why" || no "kept: $out"
rm -r "$TL/lib/__pycache__"
H=$T/home3; mkdir -p "$H"
PATH=$(python3 -I tests/hermetic.py hide "$T/nocodex" codex); out=$(inst --user 2>&1); rc=$?; PATH=$ALL
{ [ "$rc" = 0 ] && [ -L "$H/.claude/skills/qargi-task" ] && [ ! -e "$H/.codex" ] && grep -q "agent programs found on PATH: claude -> claude-code$" <<<"$out" \
  && { [ -z "$BOXED" ] || grep -q "^next: cd your-repository && qargi setup " <<<"$out"; } && ! grep -q "qargi agent add" <<<"$out"; } \
  && ok "with one program on PATH only that runtime's skills" || no "claude only (rc=$rc): $out"
out=$(inst --user 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$H/.codex" ]; } && ok "and a later bare run keeps to the recorded runtime" || no "rerun added codex (rc=$rc): $out"

H=$T/home4; mkdir -p "$H"
sed -i "s#/etc/os-release#$T/os-release#g" "$TL/install.sh"
mkdir -p "$T/root/etc" "$T/root/sys"; sed -i "s#proc_sys=\"/proc/sys\"#proc_sys=\"$T/root/sys\"#; s#root=\"/\"#root=\"$T/root\"#" "$TL/lib/sandbox_help.py"
BARE=$(python3 -I tests/hermetic.py hide "$T/bare" git jq flock setsid timeout cmp ssh-keygen bwrap gitleaks) || exit 1
rows() { local p=$PATH; PATH=$1; inst --user --dry-run 2>&1 | grep -v '^would '; PATH=$p; }
devonly=' bash shellcheck ShellCheck python python3 python-yaml python3-yaml python3-pyyaml curl ca-certificates '
for d in 'arch:ID=arch' 'debian:ID=ubuntu\nID_LIKE=debian' 'fedora:ID="fedora"'; do
  printf '%b\n' "${d#*:}" > "$T/os-release"
  want=''; for w in $(make -s -n -C "$ROOT" bootstrap OS_IDS="${d%%:*}" | grep '^sudo'); do [[ $devonly == *" $w "* ]] || want="$want $w"; done
  out=$(rows "$BARE")
  got=$(sed -n '/install them/{n;p;}' <<<"$out")
  { [ -n "$want" ] && [ "$got" = "   $want" ] && grep -q "missing  git, jq, flock, setsid, timeout, cmp, ssh-keygen, bwrap, gitleaks" <<<"$out"; } \
    && ok "${d%%:*}: the package line is the bootstrap's, less the packages only a contributor needs" || no "${d%%:*}: got '$got', want '$want': $out"
  [ "$(grep -cE '^ *(sudo|doas|su) ' <<<"$out")" = 1 ] && ok "${d%%:*}: that is the only line that starts a privileged command" || no "${d%%:*}: $out"
  if [ "${d%%:*}" = debian ]; then
    { grep -q "your distribution's package is too old" <<<"$out" && grep -q "^    curl -sSfLO https://.*/gitleaks_.*\.tar\.gz$" <<<"$out" && grep -q 'sha256sum -c - && .*-C ~/.local/bin gitleaks$' <<<"$out"; } \
      && ok "debian: its gitleaks is too old, so the lines that fetch a release into ~/.local/bin" || no "debian scanner lines: $out"
  else
    ! grep -q "sha256sum" <<<"$out" && ok "${d%%:*}: its gitleaks package is named, no download" || no "${d%%:*}: $out"
  fi
done
printf 'ID=ubuntu\nVERSION_ID="24.04"\nID_LIKE=debian\n' | tee "$T/os-release" > "$T/root/etc/os-release"; mkdir "$T/root/sys/kernel"; echo 1 > "$T/root/sys/kernel/apparmor_restrict_unprivileged_userns"
out=$(rows "$BARE")
{ grep -q "^then the sandbox, which this system does not allow as it is" <<<"$out" && grep -q "^             sudo apparmor_parser -r " <<<"$out" && grep -q "^    sudo apt-get install .* bubblewrap" <<<"$out"; } \
  && ok "Ubuntu 24.04: the lines for the sandbox come with the packages, in the first round" || no "Ubuntu 24.04, first round: $out"
rm -r "$T/root/sys/kernel"
echo 'ID=other' > "$T/os-release"; out=$(rows "$BARE")
{ grep -q "missing  git," <<<"$out" && [ "$(grep -cE '^ *(sudo|doas|su) ' <<<"$out")" = 0 ]; } && ok "an unknown distribution gets the list and no package line" || no "unknown distribution: $out"
mkdir -p "$T/oldgit"; printf '#!/bin/sh\necho git version 2.34.1\n' > "$T/oldgit/git"; chmod 755 "$T/oldgit/git"
echo 'ID=debian' > "$T/os-release"; out=$(rows "$T/oldgit:$PATH")
grep -q "missing  .*git (2.36 or newer; 2.34.1 is here)" <<<"$out" && ok "an older git counts as missing" || no "old git: $out"
mkdir -p "$T/oldgl"; printf '#!/bin/sh\necho gitleaks version 8.26.0\n' > "$T/oldgl/gitleaks"; chmod 755 "$T/oldgl/gitleaks"
echo 'ID=arch' > "$T/os-release"; out=$(rows "$T/oldgl:$PATH")
{ grep -q "missing  .*gitleaks (gitleaks 8.26.0 .* is older than 8.27.0" <<<"$out" && grep -q "sha256sum -c -" <<<"$out" && ! grep -q "^    sudo .* gitleaks" <<<"$out"; } \
  && ok "an older gitleaks counts as missing, with the lines that replace it" || no "old gitleaks: $out"
NOGL=$(python3 -I tests/hermetic.py hide "$T/nogl" gitleaks) || exit 1
mkdir -p "$H/.local/bin"; printf '#!/bin/sh\necho gitleaks version 8.30.1\n' > "$H/.local/bin/gitleaks"; chmod 755 "$H/.local/bin/gitleaks"
out=$(rows "$NOGL"); ! grep -q "missing  .*gitleaks" <<<"$out" && ok "a gitleaks in ~/.local/bin counts before the directory is on PATH" || no "the local bin directory: $out"
out=$(rows "$T/oldgl:$H/.local/bin:$PATH")
{ ! grep -q "missing  .*gitleaks" <<<"$out" && grep -q "^gitleaks 8.26.0 ($T/oldgl/gitleaks) is older .*~/.local/bin/gitleaks is new enough, but PATH finds the older one first and that one is used" <<<"$out" \
  && grep -qxF '    export PATH="$HOME/.local/bin:$PATH"' <<<"$out"; } && ok "an older gitleaks before it on PATH: which one is used, and the line that changes it" || no "hidden gitleaks: $out"

echo 'ID=debian' > "$T/os-release"; H=$T/home6; mkdir -p "$H"
FRESH=$(python3 -I tests/hermetic.py hide "$T/fresh" claude codex bwrap gitleaks) || exit 1
PATH=$FRESH; out=$(inst --user 2>&1); rc=$?; PATH=$ALL
{ [ "$rc" = 0 ] && [ "$(wc -l <<<"$out")" -le 12 ] && [ "$(grep '^next: ' <<<"$out")" = "next: install what is missing (above), then run this again: $TL/install.sh --user" ] && [ "$(grep -A1 'does not have ~/.local/bin' <<<"$out" | tail -n 1)" = '    export PATH="$HOME/.local/bin:$PATH"' ] \
  && [ "$(grep -n 'export PATH=' <<<"$out" | cut -d: -f1)" -lt "$(grep -n '^next: ' <<<"$out" | head -n 1 | cut -d: -f1)" ] && ! grep -q "installed the command at\|^note:" <<<"$out"; } \
  && ok "a fresh --user install: at most 12 lines, the PATH line before the next command, which is the installer again while a tool is missing" || no "fresh install (rc=$rc, $(wc -l <<<"$out") lines): $out"
out=$(inst --user --verbose 2>&1); rc=$?
{ [ "$rc" = 0 ] && grep -q "installed the command at " <<<"$out" && grep -q "^checking this machine" <<<"$out"; } && ok "--verbose names every part and the tools found" || no "verbose (rc=$rc): $out"
out=$(PATH=$H/.local/bin:$PATH; inst --user 2>&1); ! grep -q "export PATH" <<<"$out" && ok "with ~/.local/bin on PATH there is no PATH line" || no "PATH line: $out"
got=$(cd "$TL" && python3 -I -B -c 'import sys; sys.path.insert(0, "lib"); import gitleaks as G; print("\n".join(G.lines("aarch64") + G.lines("riscv64")))')
{ grep -q "linux_arm64.tar.gz" <<<"$got" && grep -q "^echo \"e4a487ee" <<<"$got" && grep -q "^# no build for this machine" <<<"$got"; } && ok "arm64 has its own file and checksum; another machine gets a note" || no "arches: $got"

echo 'ID=debian' > "$T/os-release"
H=$T/home5; mkdir -p "$H"
# needs TOOL PACKAGE FLAGS...
needs() {
  local t=$1 pkg=$2 p before out rc; shift 2
  p=$(python3 -I tests/hermetic.py hide "$T/no-$t-$#" "$t") || exit 1
  before=$(sums); local all=$PATH; PATH=$p; out=$(inst "$@" 2>&1); rc=$?; PATH=$all
  { [ "$rc" = 1 ] && [ "$(sums)" = "$before" ] && grep -q "$t.*; nothing was written" <<<"$out" && grep -qE "^    sudo apt-get install -y (.* )?$pkg( |\$)" <<<"$out" && grep -q "^then run this again: .*install.sh $1" <<<"$out" && ! grep -q "another install" <<<"$out"; } \
    && ok "without $t, install.sh $1 names it and writes nothing" || no "without $t, $* (rc=$rc): $out"
}
needs flock util-linux --user
needs flock util-linux --user --uninstall
needs jq jq --user
needs git git --project "$T/nogit"
needs python3 python3 --user
p=$(python3 -I tests/hermetic.py hide "$T/three" jq bwrap gitleaks) || exit 1
all=$PATH; PATH=$p; out=$(inst --user 2>&1); rc=$?; PATH=$all
{ [ "$rc" = 1 ] && grep -q "missing  jq, bwrap, gitleaks" <<<"$out" && grep -qx "    sudo apt-get install -y jq bubblewrap" <<<"$out" && grep -q "sha256sum -c -" <<<"$out"; } \
  && ok "stopped for jq, it names everything missing at once, the scanner included" || no "all at once (rc=$rc): $out"
[ ! -e "$T/sudo-ran" ] && ok "the installer never ran sudo" || no "sudo ran"

[ "$fail" = 0 ] && echo "test_install_shows: all passed" || { echo "test_install_shows: FAILED"; exit 1; }
