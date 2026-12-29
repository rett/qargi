#!/usr/bin/env bash
# install.sh shows first and says what is missing: --dry-run writes nothing and lists what the real run then writes and removes; a first
# install takes the runtimes whose programs are on PATH, or the command alone; the closing rows name the missing tools, with the package line
# of the Makefile's bootstrap, printed and never run. Hermetic homes and a copy of the tool. Run: tests/test_install_shows.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
unset XDG_DATA_HOME
ROOT=$PWD; T=$(mktemp -d); fail=0
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
PATH=${PATH#"$HERMETIC/bin:"}   # the real python3: the bytecode these runs write, or must not write, is what a user's run writes

TL=$T/tool; copy_tool "$ROOT" "$TL"; cp "$ROOT/install.sh" "$ROOT/Makefile" "$TL/"; mkdir -p "$TL/completions" "$TL/man"; cp "$ROOT"/completions/* "$TL/completions/"; cp "$ROOT/man/qargi.1" "$TL/man/"
cp -r "$ROOT/examples" "$TL/"
find "$TL" -name __pycache__ -prune -exec rm -rf {} +
mkdir -p "$T/sudo"; printf '#!/bin/sh\ntouch "%s/sudo-ran"\n' "$T" > "$T/sudo/sudo"; chmod 755 "$T/sudo/sudo"; PATH=$T/sudo:$PATH

H=$T/home1; mkdir -p "$H"
inst() { env -u QARGI_CONF -u QARGI_STATE -u QARGI_HOME HOME="$H" XDG_CONFIG_HOME="$H/.config" bash "$TL/install.sh" "$@"; }
paths() { find "$H" "$TL" | sort; }
sums() { paths; find "$H" "$TL" -type f -exec md5sum {} + | sort; }
# dry NAME FLAGS...: a dry run that must change nothing, then the real run; what it made and removed against what was listed
shows() {
  local what=$1; shift
  local before out rc
  before=$(sums); out=$(inst --user "$@" --dry-run 2>&1); rc=$?
  { [ "$rc" = 0 ] && [ "$(sums)" = "$before" ]; } && ok "$what: --dry-run changes nothing in the home or the tool" || no "$what dry run (rc=$rc): $(diff <(echo "$before") <(sums) | head -5)"
  sed -n 's/^would write //p' <<<"$out" | sort > "$T/write"; sed -n 's/^would remove //p' <<<"$out" | sort > "$T/remove"
  paths > "$T/before"; out=$(inst --user "$@" 2>&1); rc=$?; paths > "$T/after"
  [ "$rc" = 0 ] || no "$what: the real run (rc=$rc): $out"
  comm -13 "$T/before" "$T/after" > "$T/made"; comm -23 "$T/before" "$T/after" > "$T/gone"
}
lists() { [ -s "$T/write" ] && [ -z "$(comm -23 "$T/made" "$T/write")" ]; }
shows "a first install"
{ lists && [ -z "$(comm -13 "$T/made" "$T/write")" ]; } && ok "and lists exactly the paths the real run then makes" || no "listed and made differ: $(diff "$T/write" "$T/made" | head -10)"
shows "--copy over links" --copy
{ lists && [ -z "$(comm -23 "$T/gone" <(sort -u "$T/remove" "$T/write"))" ]; } && ok "over an install: it lists the paths made and those removed" || no "copy: $(comm -23 "$T/made" "$T/write" | head -5) / $(comm -23 "$T/gone" "$T/remove" | head -5)"
shows "links over the copy"
{ lists && [ -s "$T/gone" ] && [ -z "$(comm -23 "$T/gone" <(sort -u "$T/remove" "$T/write"))" ]; } && ok "back to links: the removal of the tool copy is listed" || no "relink: $(comm -23 "$T/gone" "$T/remove" | head -5)"
out=$(inst --user --uninstall --dry-run 2>&1); rc=$?
{ [ "$rc" = 2 ] && [ -L "$H/.local/bin/qargi" ]; } && ok "--dry-run with --uninstall is refused and removes nothing" || no "uninstall --dry-run (rc=$rc): $out"
out=$(inst --project "$T/p" --dry-run 2>&1); rc=$?
{ [ "$rc" = 2 ] && [ ! -e "$T/p" ]; } && ok "--dry-run with --project is refused and writes nothing" || no "project --dry-run (rc=$rc): $out"
inst --user --uninstall >/dev/null 2>&1

# --- no agent program: the command alone, which later bare runs keep so
ALL=$PATH
NONE=$(python3 -I tests/hermetic.py hide "$T/noagent" claude codex) || exit 1
H=$T/home2; mkdir -p "$H"
PATH=$NONE; out=$(inst --user 2>&1); rc=$?; PATH=$ALL
R=$H/.qargi/config/install.d
{ [ "$rc" = 0 ] && [ -L "$H/.local/bin/qargi" ] && [ "$(ls "$R")" = shared.manifest ] && [ ! -e "$H/.claude" ] && [ ! -e "$H/.codex" ] \
  && grep -q "no agent program found on PATH (looked for claude, codex)" <<<"$out" && grep -q "install.sh --user --runtime NAME" <<<"$out"; } \
  && ok "with no agent program: the command, man page and completions, and no skills directory" || no "command only (rc=$rc): $out $(ls -A "$H" "$R" 2>&1)"
out=$(inst --user 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$(ls "$R")" = shared.manifest ] && [ ! -e "$H/.claude" ]; } && ok "a later bare run, the programs on PATH now, adds no runtime" || no "rerun added a runtime (rc=$rc): $(ls "$R")"
out=$(inst --user --uninstall 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$H/.local/bin" ] && [ ! -e "$R" ] && [ ! -e "$H/.qargi/config/install.json" ]; } && ok "uninstall from the command-only state removes what was recorded" || no "uninstall command only (rc=$rc): $out"
H=$T/home3; mkdir -p "$H"
PATH=$(python3 -I tests/hermetic.py hide "$T/nocodex" codex); out=$(inst --user 2>&1); rc=$?; PATH=$ALL
{ [ "$rc" = 0 ] && [ -L "$H/.claude/skills/qargi-task" ] && [ ! -e "$H/.codex" ] && grep -q "agent programs found on PATH: claude -> claude-code$" <<<"$out"; } \
  && ok "with one program on PATH only that runtime's skills" || no "claude only (rc=$rc): $out"
out=$(inst --user 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ ! -e "$H/.codex" ]; } && ok "and a later bare run keeps to the recorded runtime" || no "rerun added codex (rc=$rc): $out"

# --- the missing tools and the package line
H=$T/home4; mkdir -p "$H"
sed -i "s#/etc/os-release#$T/os-release#g" "$TL/install.sh"
BARE=$(python3 -I tests/hermetic.py hide "$T/bare" git jq flock setsid timeout ssh-keygen bwrap gitleaks) || exit 1
rows() { local p=$PATH; PATH=$1; inst --user --dry-run 2>&1 | grep -v '^would '; PATH=$p; }
devonly=' bash shellcheck ShellCheck python python3 python-yaml python3-yaml python3-pyyaml '
for d in 'arch:ID=arch' 'debian:ID=ubuntu\nID_LIKE=debian' 'fedora:ID="fedora"'; do
  printf '%b\n' "${d#*:}" > "$T/os-release"
  want=''; for w in $(make -s -n -C "$ROOT" bootstrap OS_IDS="${d%%:*}"); do [[ $devonly == *" $w "* ]] || want="$want $w"; done
  out=$(rows "$BARE")
  got=$(sed -n '/install them/{n;p;}' <<<"$out")
  { [ -n "$want" ] && [ "$got" = "   $want" ] && grep -q "missing  git, jq, flock, setsid, timeout, ssh-keygen, bwrap, gitleaks" <<<"$out"; } \
    && ok "${d%%:*}: the package line is the bootstrap's, less the packages only a contributor needs" || no "${d%%:*}: got '$got', want '$want': $out"
  [ "$(grep -cE '^ *(sudo|doas|su) ' <<<"$out")" = 1 ] && ok "${d%%:*}: that is the only line that starts a privileged command" || no "${d%%:*}: $out"
done
echo 'ID=other' > "$T/os-release"; out=$(rows "$BARE")
{ grep -q "missing  git," <<<"$out" && [ "$(grep -cE '^ *(sudo|doas|su) ' <<<"$out")" = 0 ]; } && ok "an unknown distribution gets the list and no package line" || no "unknown distribution: $out"
mkdir -p "$T/oldgit"; printf '#!/bin/sh\necho git version 2.34.1\n' > "$T/oldgit/git"; chmod 755 "$T/oldgit/git"
echo 'ID=debian' > "$T/os-release"; out=$(rows "$T/oldgit:$PATH")
grep -q "missing  .*git (2.36 or newer; 2.34.1 is here)" <<<"$out" && ok "an older git counts as missing" || no "old git: $out"
[ ! -e "$T/sudo-ran" ] && ok "the installer never ran sudo" || no "sudo ran"

[ "$fail" = 0 ] && echo "test_install_shows: all passed" || { echo "test_install_shows: FAILED"; exit 1; }
