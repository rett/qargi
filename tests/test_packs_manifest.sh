#!/usr/bin/env bash
# qargi packs manifest [PROJECT ROLE | --all] [--json]: the read-only pack-manifest record (lib/packs_manifest.py, the kind qargi-pack-manifest). Output stable
# from run to run, content_sha256 as the docs define it (checked here by an independent computation), an exec bit change changing it, a symbolic link and a
# pipe listed as refused entries and never read, drift and unapproved as `check` reports them, the packs of a role as `effective` prints them, a document that
# validates, the verb open to a member and the guard, and nothing in the configuration or the state changed. Offline, hermetic.
# Run: tests/test_packs_manifest.sh
set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); trap 'rm -rf "$T" "$HERMETIC"' EXIT; fail=0
# shellcheck source=fixtures.sh
. tests/fixtures.sh
export QARGI_CONF=$T/c QARGI_STATE=$T/s; mkdir -p "$T/c/projects" "$T/s" "$T/bin" "$T/w"
printf '#!/usr/bin/env bash\ncase "$1" in auth) exit 0;; *) echo "{}";; esac\n' > "$T/bin/ant"; chmod 755 "$T/bin/ant"; export PATH=$T/bin:$PATH
DA=$ROOT/bin/qargi; PK=$T/c/packs; SD=$PK/skills/style
cd "$T/w" || exit 1   # not below the checkout: when that is a member's run directory, every verb here would be refused as a member's
JK="python3 -I $ROOT/lib/jsonkind.py"
proj() { jq -n --arg p "$1" '{schema:1,project:$p,repo:{url:"https://github.com/example/x",path:"",long_lived:["main"]},
  roles:{build:{base:"@dispatcher",push:{mode:"none"},model:"claude-sonnet-5-5",effort:"high",apt:[],skills:[]},
         write:{base:"gh-pages",push:{mode:"none"},model:"claude-opus-5-5",effort:"medium",apt:[],skills:["pdf"]}},
  memory:{memory_store:"",reference_store:""},budget_cents:500}' > "$T/c/projects/$1.json"; }
proj alpha
seal() { local tok; tok=$($DA "$1" seal "$2" | tok_of); $DA "$1" seal "$2" --plan "$tok" --approved test >/dev/null; }
man() { "$DA" packs manifest "$@"; }
# the state of the configuration and the state directories: every path with its type, mode, size and time, and the bytes of every file
snap() { { find "$T/c" "$T/s" -printf '%p %y %m %s %T@\n'; find "$T/c" "$T/s" -type f -print0 | sort -z | xargs -0 -r sha256sum; } | sort | sha256sum; }

# --- a library of two packs: a skill with a script and a subdirectory, and a tool
$DA skill new style --compatible any >/dev/null
mkdir -p "$SD/sub" "$SD/bin"
printf -- '---\nname: style\ndescription: Use when writing release notes in the house style.\n---\n# style\nBe brief.\n' > "$SD/SKILL.md"
printf '#!/bin/sh\necho hi\n' > "$SD/bin/run.sh"; chmod 755 "$SD/bin/run.sh"
printf 'the SECRET-PAYLOAD-7731 text\n' > "$SD/sub/doc.md"
seal skill style
$DA skill link style --scope user >/dev/null
printf '%s' '{"name":"issues","url":"https://mcp.example.net/","tools":{"list_issues":"always_ask"}}' > "$T/t.json"
tok=$($DA tool import "$T/t.json" --compatible any | tok_of); $DA tool import "$T/t.json" --compatible any --plan "$tok" --approved test >/dev/null
$DA tool link issues --scope project-role --project alpha --role build >/dev/null
[ -f "$PK/tools/issues.json" ] && ok "the library holds the skill style and the tool issues" || no "test setup: no tool"

# --- the document: valid, of the kind, one row for each pack, skills before tools
man --json > "$T/m1.json" 2> "$T/e"; rc=$?
{ [ "$rc" = 0 ] && $JK validate qargi-pack-manifest "$T/m1.json" 2>"$T/v"; } && ok "--json prints a document that validates against its registry file" || { no "--json (rc=$rc)"; head -c 600 "$T/m1.json" "$T/e" "$T/v"; }
[ "$(jq -r '[.kind, .schema, .scope, .project, .role] | map(tostring) | join(" ")' "$T/m1.json")" = "qargi-pack-manifest 1 library null null" ] && ok "kind, schema and the library scope" || no "envelope: $(head -c 200 "$T/m1.json")"
[ "$(jq -r '[.packs[] | .pack_kind + ":" + .name] | join(",")' "$T/m1.json")" = "skill:style,tool:issues" ] && ok "one row for each pack, skills before tools" || no "rows: $(jq -c '[.packs[].name]' "$T/m1.json")"

# --- the same twice, in text and in JSON, with --all or with no argument
man --json > "$T/m2.json" 2>/dev/null; cmp -s "$T/m1.json" "$T/m2.json" && ok "the document is the same on a second run" || no "unstable JSON"
man --all --json > "$T/m3.json" 2>/dev/null; cmp -s "$T/m1.json" "$T/m3.json" && ok "--all is the same as no argument" || no "--all differs"
man > "$T/t1" 2>/dev/null; man > "$T/t2" 2>/dev/null; { [ -s "$T/t1" ] && cmp -s "$T/t1" "$T/t2"; } && ok "the text is the same on a second run" || no "unstable text"
[ "$(grep -c '^[a-z]' "$T/t1")" = 2 ] && grep -q '^skill style: approved, manifest sha256 [0-9a-f]\{64\}, content sha256 [0-9a-f]\{64\}, hash [0-9a-f]\{16\}, exec bits bound, compatible any, ' "$T/t1" \
  && grep -q '^  1 [0-9a-f]\{64\} [0-9]* bin/run.sh$' "$T/t1" && ok "the text is one line for each pack and one for each of its files" || { no "text form"; cat "$T/t1"; }

# --- content_sha256 as the docs define it, computed apart: the lines `<exec bit> <sha256 of the file> <path>`, sorted by path, of the regular files but .pack.json
lines() { (cd "$SD" && find . -type f ! -path ./.pack.json -print | sed 's#^\./##' | LC_ALL=C sort | while IFS= read -r f; do
  if [ -x "$f" ]; then b=1; else b=0; fi; printf '%s %s %s\n' "$b" "$(sha256sum < "$f" | cut -d' ' -f1)" "$f"; done); }
want=$(lines | sha256sum | cut -d' ' -f1)
[ "$(jq -r '.packs[0].content_sha256' "$T/m1.json")" = "$want" ] && ok "content_sha256 is the SHA-256 of the sorted lines '<exec bit> <sha256> <path>'" || no "content_sha256 $(jq -r '.packs[0].content_sha256' "$T/m1.json") != $want"
[ "$(jq -r '.packs[0].files | map(.path) | join(",")' "$T/m1.json")" = "SKILL.md,bin/run.sh,sub/doc.md" ] && ok "the files are listed by path, a subdirectory's too, the record left out" || no "files: $(jq -c '.packs[0].files | map(.path)' "$T/m1.json")"
f=$(jq -c '.packs[0].files[] | select(.path == "bin/run.sh") | [.exec, .size, .refused]' "$T/m1.json")
[ "$f" = "[true,$(wc -c < "$SD/bin/run.sh"),null]" ] && ok "a file has its exec bit from the mode and its size" || no "run.sh entry: $f"
want=$(printf '0 %s issues.json\n' "$(sha256sum < "$PK/tools/issues.json" | cut -d' ' -f1)" | sha256sum | cut -d' ' -f1)
[ "$(jq -r '.packs[1].content_sha256' "$T/m1.json")" = "$want" ] && [ "$(jq -r '.packs[1].files | map(.path) | join(",")' "$T/m1.json")" = "issues.json" ] \
  && ok "a tool pack's one file is its JSON file" || no "tool content_sha256: $(jq -c '.packs[1]' "$T/m1.json")"
[ "$(jq -r '.packs[0].content_hash' "$T/m1.json")" = "$(python3 -I "$ROOT/lib/packs_check.py" hash "$SD")" ] && [ "$(jq -r '.packs[1].content_hash' "$T/m1.json")" = "$(python3 -I "$ROOT/lib/packs_check.py" hash "$PK/tools/issues.json")" ] \
  && ok "content_hash is the 16-hex hash that approval stores" || no "content_hash"
[ "$(jq -c '[.packs[] | .compatible_providers]' "$T/m1.json")" = '[["any"],["any"]]' ] && ok "compatible_providers is the record's list" || no "compatible_providers: $(jq -c '[.packs[].compatible_providers]' "$T/m1.json")"
[ "$(jq -c '[.packs[] | [.approval, .drift]]' "$T/m1.json")" = '[["approved",false],["approved",false]]' ] && ok "approved packs are approved, not drift" || no "approval: $(jq -c '[.packs[] | [.approval, .drift]]' "$T/m1.json")"

# --- the origin comes from the record (null when it names none)
jq -e '.packs[0].origin | type == "object" and (.type | type == "string") and has("url") and has("restored")' "$T/m1.json" >/dev/null && ok "the origin of a pack that has one is an object with its type" || no "origin: $(jq -c '.packs[0].origin' "$T/m1.json")"
cp "$SD/.pack.json" "$T/rec.bak"; jq 'del(.origin)' "$T/rec.bak" > "$SD/.pack.json"
[ "$(man --json | jq -c '.packs[0].origin')" = null ] && ok "a record with no origin gives origin null" || no "no-origin pack"
jq '.origin = {type:"git", url:"https://user:pw@forge.example/a/b.git", ref:"main", commit:"0123456789012345678901234567890123456789", path:"x"}' "$T/rec.bak" > "$SD/.pack.json"
o=$(man --json | jq -c '.packs[0].origin'); { jq -e '.type == "git" and .url == null and .ref == "main" and .path == "x"' <<<"$o" >/dev/null && ! grep -q 'pw@' <<<"$(man --json)"; } && ok "a URL with a user or a password is not printed" || no "origin url: $o"
jq '.origin = {type:"git", url:"https://forge.example/a/b.git", ref:"main", commit:"0123456789012345678901234567890123456789"}' "$T/rec.bak" > "$SD/.pack.json"
[ "$(man --json | jq -r '.packs[0].origin.url')" = https://forge.example/a/b.git ] && ok "a git origin carries its URL, ref and commit" || no "git origin"
# only what the validators of an import take, and only the fields of the origin's type: a query or a fragment (which can carry a credential), an
# absolute local path, a ref with a line break are null; a dir origin gives no source; a type that is no word is unknown
o1() { jq --argjson o "$1" '.origin = $o' "$T/rec.bak" > "$SD/.pack.json"; man --json | jq -c '.packs[0].origin'; }
c=1
for u in 'https://forge.example/a/b.git?token=QSECRET-4417' 'https://forge.example/a/b.git#QSECRET-4417' 'http://forge.example/a/b.git' 'https://forge.example/a/../b.git'; do
  o=$(o1 "$(jq -nc --arg u "$u" '{type:"git", url:$u, ref:"main"}')"); jq -e '.url == null and .ref == "main"' <<<"$o" >/dev/null || { c=0; no "git url $u: $o"; }
done
o=$(o1 '{"type":"git","url":"https://forge.example/a/b.git","ref":"main\nfake: line","commit":"xyz","path":"/home/someone/secret"}')
jq -e '.url == "https://forge.example/a/b.git" and .ref == null and .commit == null and .path == null' <<<"$o" >/dev/null || { c=0; no "git fields: $o"; }
o=$(o1 '{"type":"dir","source":"/home/someone/src","path":"/abs/sub","url":"https://forge.example/a/b.git","ref":"main"}')
[ "$o" = '{"commit":null,"id":null,"path":null,"ref":null,"restored":false,"type":"dir","url":null,"version":null}' ] || { c=0; no "dir origin: $o"; }
o=$(o1 '{"type":"dir","source":"/home/someone/src","path":"skills/x"}'); jq -e '.path == "skills/x"' <<<"$o" >/dev/null || { c=0; no "dir path: $o"; }
o=$(o1 '{"type":"registry","remote_url":"https://mcp.example.net/mcp?key=QSECRET-4417","id":"io.example/server","version":"1.2.0","url":"https://x.example/y"}')
jq -e '.url == null and .id == "io.example/server" and .version == "1.2.0"' <<<"$o" >/dev/null || { c=0; no "registry origin: $o"; }
o=$(o1 '{"type":"Not A Word\nx","url":"https://forge.example/a/b.git"}'); jq -e '.type == "unknown" and .url == null' <<<"$o" >/dev/null || { c=0; no "odd type: $o"; }
{ [ "$c" = 1 ] && ! man --json | grep -q 'QSECRET\|/home/someone'; } && ok "an origin gives only the valid fields of its type: no query, fragment, absolute path or line break, no dir source"
# compatible_providers: only a declaration packs_compat takes; a name with a line break makes no second line of the text
jq '.compatible_providers = ["any", "bad\nskill other: approved"]' "$T/rec.bak" > "$SD/.pack.json"
{ [ "$(man --json | jq -c '.packs[0].compatible_providers')" = null ] && [ "$(man | grep -c '^skill ')" = 1 ]; } \
  && ok "a compatible_providers that is no valid declaration is null, and no value makes a second line" || no "compatible_providers: $(man --json | jq -c '.packs[0].compatible_providers') $(man | grep -c '^skill ')"
cp "$T/rec.bak" "$SD/.pack.json"

# --- an exec bit change changes content_sha256 (and, as the approval binds the bit, is drift)
before=$(man --json | jq -r '.packs[0].content_sha256'); chmod 755 "$SD/SKILL.md"
after=$(man --json | jq -r '.packs[0].content_sha256')
{ [ "$before" != "$after" ] && [ "$(man --json | jq -r '.packs[0].files[] | select(.path == "SKILL.md") | .exec')" = true ]; } && ok "an exec bit change changes content_sha256 and shows in the file" || no "chmod: $before $after"
[ "$(man --json | jq -r '.packs[0].approval')" = drift ] && ok "and it is drift, as the content hash binds the exec bit" || no "chmod drift"
chmod 644 "$SD/SKILL.md"; [ "$(man --json | jq -r '.packs[0].content_sha256')" = "$before" ] && [ "$(man --json | jq -r '.packs[0].approval')" = approved ] && ok "undone, it is the same and approved again" || no "chmod undone"
# exec_bound: whether the approval covers the exec bits. A record approved before the bit was bound (no exec field) stays approved after a chmod,
# and says so with exec_bound false, so a reader does not take a new exec bit for an approved one
[ "$(man --json | jq -c '[.packs[0].exec_bound, .packs[0].approval]')" = '[true,"approved"]' ] && ok "a pack sealed now has exec_bound true" || no "exec_bound: $(man --json | jq -c '.packs[0] | [.exec_bound, .approval]')"
jq 'del(.exec)' "$T/rec.bak" > "$SD/.pack.json"; h=$(python3 -I "$ROOT/lib/packs_check.py" hash "$SD"); jq --arg h "$h" 'del(.exec) | .sha256 = $h' "$T/rec.bak" > "$SD/.pack.json"
chmod 755 "$SD/SKILL.md"
{ [ "$(man --json | jq -c '[.packs[0].exec_bound, .packs[0].approval]')" = '[false,"approved"]' ] && man | grep -q '^skill style: approved, .* exec bits not bound, '; } \
  && ok "an approval made before the bit was bound: approved with a new exec bit, and exec_bound false says the bit is not covered" || no "unbound exec: $(man --json | jq -c '.packs[0] | [.exec_bound, .approval]')"
chmod 644 "$SD/SKILL.md"; cp "$T/rec.bak" "$SD/.pack.json"

# --- a symbolic link, a link to a directory and a pipe are refused entries and never read; the pack is not modified
printf 'host-name-line-4417\n' > "$T/outside.txt"; mkdir "$T/outdir"; printf 'inner-line-4417\n' > "$T/outdir/behind-the-link-4417.txt"
ln -s "$T/outside.txt" "$SD/link.md"; ln -s "$T/outdir" "$SD/linkdir"; mkfifo "$SD/pipe"
snap_pack() { find "$PK" -printf '%p %y %m %s %T@\n' | sort | sha256sum; }
sp=$(snap_pack)
timeout 20 "$DA" packs manifest --json > "$T/m4.json" 2>"$T/e"; rc=$?
[ "$rc" = 0 ] && $JK validate qargi-pack-manifest "$T/m4.json" 2>/dev/null && ok "a pack with a link and a pipe still gives a valid document (and a pipe blocks nothing)" || { no "refused entries (rc=$rc)"; head -c 400 "$T/e"; }
[ "$(jq -c '[.packs[0].files[] | select(.refused != null) | [.path, .refused, .sha256, .size, .exec]]' "$T/m4.json")" = '[["link.md","symlink",null,null,false],["linkdir","symlink",null,null,false],["pipe","not-regular",null,null,false]]' ] \
  && ok "a symlink (to a file or a directory) and a pipe are listed as refused entries" || no "refused list: $(jq -c '[.packs[0].files[] | select(.refused != null)]' "$T/m4.json")"
! grep -q 'behind-the-link-4417\|inner-line-4417\|host-name-line-4417' "$T/m4.json" && ok "nothing behind a link is read or listed" || no "a link was followed"
[ "$(jq -r '.packs[0].content_sha256' "$T/m4.json")" = "$before" ] && ok "a refused entry is no line of content_sha256" || no "hash with refused entries changed"
[ "$(snap_pack)" = "$sp" ] && ok "the pack directory is not modified" || no "the library changed"
rm -f "$SD/link.md" "$SD/linkdir" "$SD/pipe"
printf 'x\n' > "$SD/$(printf 'bad\nname')"; printf 'y\n' > "$SD/$(printf 'bad\377byte')"
man --json > "$T/m4b.json" 2>/dev/null; [ "$(jq -c '[.packs[0].files[] | select(.refused != null) | [.path, .refused]]' "$T/m4b.json")" = '[["bad\\x0aname","unsafe-name"],["bad\\xffbyte","unsafe-name"]]' ] \
  && ok "a name with a newline or a byte that is no UTF-8 is a refused entry, written with the bytes escaped" || no "unsafe names: $(jq -c '[.packs[0].files[] | select(.refused != null)]' "$T/m4b.json")"
man | grep -c '^  refused unsafe-name ' | grep -qx 2 && ok "and the text keeps each on one line" || no "unsafe names in the text"
[ "$(jq -c '.packs[0] | [.content_hash, .approval, .drift]' "$T/m4b.json")" = '[null,"unverified",false]' ] \
  && ok "a file that was not read (an unsafe name) leaves no content hash: the approval is unverified, never approved or drift" || no "unsafe names, approval: $(jq -c '.packs[0] | [.content_hash, .approval]' "$T/m4b.json")"
rm -f "$SD"/bad*

# --- one collection: the content hash is computed from the bytes and modes the files list shows, never by a second read
ln -s "$T/outside.txt" "$SD/link.md"; mkfifo "$SD/pipe"; mkdir "$SD/emptydir"
[ "$(man --json | jq -r '.packs[0].content_hash')" = "$(python3 -I "$ROOT/lib/packs_check.py" hash "$SD")" ] && ok "with a link, a pipe and an empty directory the content hash is still the one approval computes" || no "content hash parity"
rm -rf "$SD/link.md" "$SD/pipe" "$SD/emptydir"
# entries the content hash binds and qargi takes in no pack with: an empty directory, and a file or record with a second name (a hard link), which can be
# changed through that name. Each is a refused entry, so the hash and the files list agree on what the pack holds
mkdir "$SD/emptydir"; man --json > "$T/m4g.json" 2>/dev/null
{ [ "$(jq -c '[.packs[0].files[] | select(.refused != null) | [.path, .refused]]' "$T/m4g.json")" = '[["emptydir","empty-dir"]]' ] && [ "$(jq -r '.packs[0].approval' "$T/m4g.json")" = drift ] \
  && [ "$(jq -r '.packs[0].content_hash' "$T/m4g.json")" = "$(python3 -I "$ROOT/lib/packs_check.py" hash "$SD")" ]; } \
  && ok "an empty directory is a refused entry (empty-dir), and the drift it is to the approval shows" || no "empty directory: $(jq -c '.packs[0] | [.approval, [.files[] | select(.refused != null)]]' "$T/m4g.json")"
rmdir "$SD/emptydir"
ln "$SD/SKILL.md" "$T/second-name"; man --json > "$T/m4h.json" 2>/dev/null; rm -f "$T/second-name"
[ "$(jq -c '[.packs[0].files[] | select(.path == "SKILL.md") | [.refused, .sha256]] + [.packs[0].approval, .packs[0].content_hash]' "$T/m4h.json")" = '[["hard-link",null],"unverified",null]' ] \
  && ok "a file with a second name is refused (hard-link), not read, and the approval is unverified" || no "hard-linked file: $(jq -c '.packs[0] | [.approval, .content_hash, [.files[] | select(.path == "SKILL.md")]]' "$T/m4h.json")"
ln "$SD/.pack.json" "$T/second-record"; man --json > "$T/m4i.json" 2>/dev/null; rm -f "$T/second-record"
[ "$(jq -c '[.packs[0].files[] | select(.path == ".pack.json") | .refused] + [.packs[0].approval, .packs[0].origin]' "$T/m4i.json")" = '["hard-link","unverified",null]' ] \
  && ok "so is a record with a second name: its approval and origin are not read" || no "hard-linked record: $(jq -c '.packs[0] | [.approval, .origin, [.files[] | select(.path == ".pack.json")]]' "$T/m4i.json")"
[ "$(man --json | jq -r '.packs[0].approval')" = approved ] || no "test setup: the pack is not approved again"
# a hook in the reader: DURING appends to SKILL.md while it is read; AFTER puts the approved SKILL.md back once the changed one was read (a second
# read of the pack would see the approved bytes)
race() { python3 -I - "$ROOT/lib" "$PK" "$SD/SKILL.md" "$1" "$T/approved.md" <<'EOF'
import os, sys
sys.path.insert(0, sys.argv[1])
import packs_manifest as M
packs, target, mode, approved = sys.argv[2:6]
ino, real_read, done = os.stat(target).st_ino, os.read, []
def hooked(fd, n):
    data = real_read(fd, n)
    if not done and os.fstat(fd).st_ino == ino and (data if mode == "during" else not data):
        done.append(1)
        if mode == "during":
            with open(target, "ab") as f:
                f.write(b"a line appended while it was read\n")
        else:
            with open(approved, "rb") as f, open(target + ".new", "wb") as g:
                g.write(f.read())
            os.rename(target + ".new", target)
    return data
os.read = hooked
sys.exit(M.main([packs, "--json"]))
EOF
}
cp "$SD/SKILL.md" "$T/approved.md"
race during > "$T/m4c.json" 2>/dev/null
[ "$(jq -c '[.packs[0].files[] | select(.path == "SKILL.md") | .refused] + [.packs[0].approval, .packs[0].content_hash]' "$T/m4c.json")" = '["changed","unverified",null]' ] \
  && ok "a file that changes while it is read is refused as changed, and the approval is unverified" || no "change during the read: $(jq -c '.packs[0] | [.approval, .content_hash, [.files[] | select(.path == "SKILL.md")]]' "$T/m4c.json")"
cp "$T/approved.md" "$SD/SKILL.md"; echo "an edit nobody approved" >> "$SD/SKILL.md"; edited=$(sha256sum < "$SD/SKILL.md" | cut -d' ' -f1)
race after > "$T/m4d.json" 2>/dev/null
r=$(jq -r --arg e "$edited" '.packs[0] | [.approval, ([.files[] | select(.path == "SKILL.md") | .sha256] | first // "none")] | join(" ")' "$T/m4d.json")
[ "$r" != "approved $edited" ] && [ "$(jq -r '.packs[0].approval' "$T/m4d.json")" = unverified ] \
  && ok "a pack replaced after its files were read is never approved with the bytes it listed (one collection; the change is seen)" || no "swap after the read: $r"
cp "$T/approved.md" "$SD/SKILL.md"; [ "$(man --json | jq -r '.packs[0].approval')" = approved ] || no "test setup: SKILL.md not restored"

# --- nothing is read through a link above or at the pack: not a linked skills directory, nor the record behind a linked pack
ln -s "$SD" "$PK/skills/alias"
man --json > "$T/m4e.json" 2>/dev/null
jq -e '.packs[] | select(.name == "alias") | .approval == "unverified" and .origin == null and .compatible_providers == null and .content_hash == null and (.files | map(.refused) == ["symlink"])' "$T/m4e.json" >/dev/null \
  && ok "a skill that is a link: refused, and its target's record is not read (no approval, origin or compatible_providers from it)" || no "linked skill: $(jq -c '.packs[] | select(.name == "alias")' "$T/m4e.json")"
rm -f "$PK/skills/alias"
mkdir -p "$T/elsewhere/skills/hidden"; printf -- '---\nname: hidden\ndescription: x\n---\nhidden-pack-4417\n' > "$T/elsewhere/skills/hidden/SKILL.md"
mv "$PK/skills" "$T/skills.real"; ln -s "$T/elsewhere/skills" "$PK/skills"
man --json > "$T/m4f.json" 2>/dev/null
! jq -e '.packs[] | select(.name == "hidden")' "$T/m4f.json" >/dev/null 2>&1 && ok "a skills directory that is a link is not followed: no pack behind it is listed" || no "linked skills directory followed: $(head -c 300 "$T/m4f.json")"
rm -f "$PK/skills"; mv "$T/skills.real" "$PK/skills"
ln -s "$PK/tools/issues.json" "$PK/tools/aliased.json"
man --json > "$T/m5.json" 2>/dev/null; jq -e '[.packs[] | select(.name == "aliased")] | length == 1 and (.[0].files | length == 1 and .[0].refused == "symlink" and .[0].sha256 == null)' "$T/m5.json" >/dev/null \
  && ok "a tool pack that is itself a link is a refused entry" || no "linked tool pack: $(jq -c '.packs[] | select(.name == "aliased")' "$T/m5.json")"
rm -f "$PK/tools/aliased.json"

# --- drift and unapproved, as check reports them
echo "more" >> "$SD/SKILL.md"
{ [ "$(man --json | jq -c '.packs[0] | [.approval, .drift]')" = '["drift",true]' ] && ! $DA skill check alpha build >/dev/null 2>&1; } && ok "a changed pack is drift, as skill check says" || no "drift"
man | grep -q '^skill style: drift, ' && ok "the text says drift" || no "text drift"
sed -i '$d' "$SD/SKILL.md"
[ "$(man --json | jq -r '.packs[0].approval')" = approved ] && ok "reverted, it is approved again" || no "revert"
jq 'del(.sha256)' "$T/rec.bak" > "$SD/.pack.json"
{ [ "$(man --json | jq -c '.packs[0] | [.approval, .drift]')" = '["unapproved",false]' ] && $DA skill check alpha build 2>&1 | grep -q 'library-unapproved'; } && ok "a record with no approval is unapproved, as skill check says" || no "unapproved"
cp "$T/rec.bak" "$SD/.pack.json"

# --- the packs of a role, as effective prints them
[ "$(man alpha build --json | jq -r '[.scope, .project, .role, ([.packs[] | .name] | join(","))] | join(" ")')" = "role alpha build style,issues" ] && ok "PROJECT ROLE lists the packs the role gets" || no "role scope: $(man alpha build --json | jq -c '[.scope, .project, .role, [.packs[].name]]')"
[ "$(man alpha build --json | jq -r '[.packs[] | .name] | sort | join(",")')" = "$({ $DA skill effective alpha build; $DA tool effective alpha build; } | sort | paste -sd, -)" ] && ok "the same names as skill effective and tool effective" || no "differs from effective"
[ "$(man alpha write --json | jq -r '[.packs[] | .name] | join(",")')" = style ] && ok "a role that does not get the tool does not list it" || no "alpha write"
man alpha build --json > "$T/m6.json"; $JK validate qargi-pack-manifest "$T/m6.json" 2>/dev/null && ok "the document of a role validates too" || no "role document invalid"
man alpha build | grep -q '^tool issues: ' && ok "the text of a role lists its packs" || no "role text"
$DA skill disable alpha build style >/dev/null; [ "$(man alpha build --json | jq -r '[.packs[] | .name] | join(",")')" = issues ] && ok "a pack the role disabled is not listed" || no "disabled pack listed"
$DA skill enable alpha build style >/dev/null
cp "$PK/links.json" "$T/links.bak"
$DA skill new narrow --compatible nosuchruntime >/dev/null; printf -- '---\nname: narrow\ndescription: Use for a runtime nobody here uses.\n---\n# narrow\n' > "$PK/skills/narrow/SKILL.md"
seal skill narrow; $DA skill link narrow --scope user >/dev/null
{ [ "$(man alpha build --json | jq -r '[.packs[] | .name] | join(",")')" = style,issues ] && [ "$($DA skill effective alpha build 2>&1 | paste -sd, -)" = "style,skipped skill narrow: project alpha names no provider to match against (it declares nosuchruntime)" ]; } \
  && ok "a pack the project's provider cannot use is left out, as effective leaves it out" || no "compatibility filter: $(man alpha build --json | jq -c '[.packs[].name]') effective: $($DA skill effective alpha build 2>&1 | paste -sd, -)"
# a record that is a pipe: the role's packs are decided from the records read through descriptors, so nothing blocks on it
mkdir -p "$PK/skills/piped"; printf -- '---\nname: piped\ndescription: x\n---\n' > "$PK/skills/piped/SKILL.md"; mkfifo "$PK/skills/piped/.pack.json"
jq '.links += [{pack: "skill:piped", scope: "user"}]' "$T/links.bak" > "$PK/links.json"
timeout 20 "$DA" packs manifest alpha build --json > "$T/m6b.json" 2>"$T/e"; rc=$?
{ [ "$rc" = 0 ] && jq -e '.packs[] | select(.name == "piped") | .approval == "unverified" and (.files | map(select(.path == ".pack.json")) | .[0].refused == "not-regular")' "$T/m6b.json" >/dev/null; } \
  && ok "a linked pack whose record is a pipe blocks nothing: its record is refused and its approval unverified" || no "pipe record (rc=$rc): $(head -c 300 "$T/e") $(jq -c '.packs[] | select(.name == "piped")' "$T/m6b.json" 2>/dev/null)"
rm -rf "$PK/skills/piped" "$PK/skills/narrow"
# links.json that is not what qargi writes: the verb fails, it prints no empty document
for bad in 'not json' '{"links": {}}' '{"links": [{"scope": "user", "pack": 7}]}' '{"links": [{"scope": "user", "pack": "skill:../x"}]}'; do
  printf '%s' "$bad" > "$PK/links.json"; out=$(man alpha build --json 2>/dev/null); rc=$?
  { [ "$rc" = 1 ] && [ -z "$out" ]; } && ok "links.json $bad: exit 1 and no document" || no "damaged links.json ($bad): rc=$rc $(head -c 100 <<<"$out")"
done
cp "$T/links.bak" "$PK/links.json"
# a linked pack the library does not hold is a row of its own, not a note on standard error
jq '.links += [{pack: "skill:ghost", scope: "user"}]' "$T/links.bak" > "$PK/links.json"
man alpha build --json > "$T/m6c.json" 2>"$T/e"; rc=$?
{ [ "$rc" = 0 ] && $JK validate qargi-pack-manifest "$T/m6c.json" 2>/dev/null \
  && jq -e '[.packs[] | select(.name == "ghost")] | length == 1 and .[0].approval == "missing" and .[0].files == [] and .[0].content_sha256 == null and .[0].manifest_sha256 == null and .[0].manifest_rule == "skill-manifest/1" and .[0].drift == false' "$T/m6c.json" >/dev/null; } \
  && ok "a linked pack missing from the library is a row with approval missing" || no "missing pack (rc=$rc): $(jq -c '.packs[] | select(.name == "ghost")' "$T/m6c.json" 2>/dev/null) $(head -c 200 "$T/e")"
man alpha build | grep -qx 'skill ghost: missing (linked, but the library holds no such pack)' && ok "and the text says so on its line" || no "missing pack text: $(man alpha build 2>&1 | head -3)"
cp "$T/links.bak" "$PK/links.json"
# a library that is there but cannot be read is a failure, never an empty document
chmod 000 "$PK/skills"; out=$(man --json 2>"$T/e"); rc=$?; chmod 755 "$PK/skills"
{ [ "$rc" = 1 ] && [ -z "$out" ] && grep -q 'skills directory of the pack library cannot be read' "$T/e"; } && ok "an unreadable skills directory: exit 1, no document" || no "unreadable skills (rc=$rc): $(head -c 200 <<<"$out") $(cat "$T/e")"
mv "$PK/skills" "$T/skills.real"; ln -s "$T/skills.real" "$PK/skills"; out=$(man alpha build --json 2>"$T/e"); rc=$?; rm -f "$PK/skills"; mv "$T/skills.real" "$PK/skills"
{ [ "$rc" = 1 ] && [ -z "$out" ]; } && ok "a skills directory that is a link: exit 1, no document (for a role too)" || no "linked skills directory (rc=$rc): $(head -c 200 <<<"$out")"

# --- manifest_sha256 under the rule skill-manifest/1: the lines `path TAB sha256 TAB exec LF` sorted by path bytes, exec from the OWNER's execute bit,
# of a small fixture pack in a library of its own. Computed apart by a short python one-liner (mf: `new` is the rule, `old` the lines of content_sha256),
# and pinned, so a change of the rule fails here
FX=$T/f; P=$FX/c/packs/skills/fx; mkdir -p "$P/bin" "$P/Dir with space" "$FX/s"
printf 'alpha\n' > "$P/a.txt"; printf '#!/bin/sh\necho hi\n' > "$P/bin/run.sh"; chmod 755 "$P/bin/run.sh"; printf 'bravo\n' > "$P/Dir with space/b.md"; printf 'zed\n' > "$P/Zed.txt"
chmod 644 "$P/a.txt" "$P/Dir with space/b.md" "$P/Zed.txt"
mf() { python3 -I -c 'import hashlib, os, sys
r, old = sys.argv[1], sys.argv[2] == "old"
def line(p):
    f = os.path.join(r, p); h = hashlib.sha256(open(f, "rb").read()).hexdigest(); m = os.stat(f).st_mode
    return "%d %s %s\n" % (bool(m & 0o111), h, p) if old else "%s\t%s\t%d\n" % (p, h, bool(m & 0o100))
ps = sorted(os.path.relpath(os.path.join(d, f), r) for d, _, fs in os.walk(r) for f in fs if f != ".pack.json")
print(hashlib.sha256("".join(map(line, ps)).encode()).hexdigest())' "$1" "$2"; }
fman() { QARGI_CONF=$FX/c QARGI_STATE=$FX/s "$DA" packs manifest --json; }
fj() { fman | jq -r ".packs[0] | $1"; }
PIN=bf4a09d9b12b5b1c5ecd8f0032a7be67379d1dc49abd8b363f0a943d988d9ccf
[ "$(fj .manifest_sha256)" = "$(mf "$P" new)" ] && [ "$(fj .manifest_sha256)" = "$PIN" ] && ok "manifest_sha256 is the SHA-256 of the lines 'path TAB sha256 TAB exec LF' sorted by path bytes (an independent computation, and the pinned digest)" || no "manifest_sha256 $(fj .manifest_sha256) != $(mf "$P" new) / $PIN"
[ "$(fj .manifest_rule)" = skill-manifest/1 ] && [ "$(fj '.files | map(.path) | join(",")')" = "Dir with space/b.md,Zed.txt,a.txt,bin/run.sh" ] \
  && ok "manifest_rule names the rule, and the paths sort by bytes (a capital before a small letter, a space in a name kept)" || no "rule/order: $(fj .manifest_rule) $(fj '.files | map(.path)')"
[ "$(fj .content_sha256)" = "$(mf "$P" old)" ] && ok "content_sha256 is unchanged: the old lines, the old hash" || no "content_sha256 changed: $(fj .content_sha256) != $(mf "$P" old)"
[ "$(jq -c '[.packs[] | select(.approval != "missing") | [.manifest_rule, (.manifest_sha256 | test("^[0-9a-f]{64}$"))]] | unique' "$T/m1.json")" = '[["skill-manifest/1",true]]' ] \
  && ok "every pack of the library has its manifest_sha256 and manifest_rule (a tool pack too)" || no "library rows: $(jq -c '[.packs[] | [.name, .manifest_rule, .manifest_sha256]]' "$T/m1.json")"
{ [ "$(fj '.files | map(select(.path == "bin/run.sh") | [.exec, .owner_exec]) | .[0] | tostring')" = '[true,true]' ] && [ "$(fj '.files | map(select(.path == "a.txt") | [.exec, .owner_exec]) | .[0] | tostring')" = '[false,false]' ]; } \
  && ok "a file row has its owner_exec beside exec" || no "owner_exec: $(fj '.files')"
man | grep -q '^skill style: approved, manifest sha256 [0-9a-f]\{64\}, ' && ok "the text of a pack gives its manifest sha256" || no "text: manifest sha256"
# a mode change alters it, and only the owner's bit counts: a group or other execute bit changes content_sha256 and not the manifest
m0=$(fj .manifest_sha256); c0=$(fj .content_sha256)
chmod 755 "$P/a.txt"; m1=$(fj .manifest_sha256)
[ "$m1" != "$m0" ] && [ "$m1" = "$(mf "$P" new)" ] && ok "a mode change (the owner's execute bit) alters manifest_sha256" || no "chmod 755: $m0 $m1"
chmod 654 "$P/a.txt"
{ [ "$(fj .manifest_sha256)" = "$m0" ] && [ "$(fj .content_sha256)" != "$c0" ] && [ "$(fj '.files | map(select(.path == "a.txt") | [.exec, .owner_exec]) | .[0] | tostring')" = '[true,false]' ]; } \
  && ok "a group execute bit with no owner bit: exec is true, owner_exec false, manifest_sha256 as it was (the owner's bit decides)" || no "chmod 654: $(fj .manifest_sha256) $(fj '.files')"
chmod 644 "$P/a.txt"; [ "$(fj .manifest_sha256)" = "$m0" ] || no "test setup: a.txt is not back at 644"
# a path that breaks the rule is a refused entry, and the pack has no manifest_sha256; the file was read, so content_sha256 keeps its line
nonascii=$(printf 'caf\303\251.txt'); bad=1
for spec in "$nonascii:non-ascii" 'q"uote:bad-char' 'back\slash:bad-char' 'lt<x:bad-char' 'gt>x:bad-char' 'amp&x:bad-char' "$(printf 'lf\nname'):unsafe-name"; do
  n=${spec%:*}; why=${spec##*:}; printf 'x\n' > "$P/$n"
  r=$(fj '[.manifest_sha256, ([.files[] | select(.refused != null) | .refused] | join(","))] | join("|")')
  [ "$r" = "|$why" ] || { bad=0; no "path $(printf %q "$n"): $r (want |$why)"; }
  if [ "$why" != unsafe-name ]; then [ "$(fj .content_sha256)" = "$(mf "$P" old)" ] || { bad=0; no "content_sha256 of $(printf %q "$n") changed"; }; fi
  rm -f "$P/$n"
done
[ "$bad" = 1 ] && ok "a non-ASCII name, a quote, a backslash, <, > and & in a name (and a line feed) are refused, manifest_sha256 is null, content_sha256 is as it was"
[ "$(fj .manifest_sha256)" = "$m0" ] || no "test setup: the fixture pack is not as it was"
printf 'x\n' > "$P/Case.txt"; printf 'y\n' > "$P/case.txt"
r=$(fj '[.manifest_sha256, ([.files[] | select(.refused != null) | .path + ":" + .refused] | join(","))] | join("|")')
[ "$r" = "|Case.txt:case-collision,case.txt:case-collision" ] && ok "two paths that differ only by ASCII case are both refused (case-collision), and manifest_sha256 is null" || no "case collision: $r"
rm -f "$P/Case.txt" "$P/case.txt"; mkdir "$P/Sub" "$P/sub"; printf 'x\n' > "$P/Sub/f.txt"; printf 'y\n' > "$P/sub/f.txt"
[ "$(fj '[.manifest_sha256, ([.files[] | select(.refused != null) | .path] | join(","))] | join("|")')" = "|Sub/f.txt,sub/f.txt" ] && ok "the collision is of whole paths, in a subdirectory too" || no "subdirectory collision: $(fj '.files')"
rm -rf "$P/Sub" "$P/sub"
# the names above a path count: directory names that differ only by case collide (Docs/a with docs/b), and so do a file and a directory (A with a/x)
mkdir "$P/Docs" "$P/docs"; printf 'x\n' > "$P/Docs/a"; printf 'y\n' > "$P/docs/b"
[ "$(fj '[.manifest_sha256, ([.files[] | select(.refused != null) | .path + ":" + .refused] | join(","))] | join("|")')" = "|Docs/a:case-collision,docs/b:case-collision" ] \
  && ok "directory names that differ only by case collide: Docs/a and docs/b are both refused" || no "prefix collision: $(fj '.files')"
rm -rf "$P/Docs" "$P/docs"; mkdir "$P/a"; printf 'x\n' > "$P/A"; printf 'y\n' > "$P/a/x"
[ "$(fj '[.manifest_sha256, ([.files[] | select(.refused != null) | .path + ":" + .refused] | join(","))] | join("|")')" = "|A:case-collision,a/x:case-collision" ] \
  && ok "a file and a directory that differ only by case collide: A and a/x are both refused" || no "file/dir case collision: $(fj '.files')"
rm -rf "$P/A" "$P/a"
# depth: 32 parts are taken, a 33rd is refused (the directory at 32 parts is the refused entry, too-deep, and nothing in it is read)
deep() { local d="$P" i; for ((i = 1; i < $1; i++)); do d=$d/d; done; mkdir -p "$d"; printf 'deep\n' > "$d/f"; }
deep 32
{ [ "$(fj .manifest_sha256)" != null ] && [ "$(fj .manifest_sha256)" = "$(mf "$P" new)" ] && [ "$(fj '[.files[] | .refused] | map(select(. != null)) | length')" = 0 ]; } \
  && ok "a path of 32 parts is taken, and in the manifest" || no "32 parts: $(fj .manifest_sha256) $(fj '.files | map(.refused)')"
rm -rf "$P/d"; deep 33
{ [ "$(fj .manifest_sha256)" = null ] && [ "$(fj '[.files[] | select(.refused != null) | .refused] | join(",")')" = too-deep ] && [ "$(fj '.files | map(select(.sha256 == null and .refused == null)) | length')" = 0 ]; } \
  && ok "a path of 33 parts is refused (too-deep), and manifest_sha256 is null" || no "33 parts: $(fj .manifest_sha256) $(fj '.files | map(.refused)')"
rm -rf "$P/d"; [ "$(fj .manifest_sha256)" = "$m0" ] || no "test setup: the fixture pack is not as it was after the depth cases"
# the rules a directory cannot show (it holds no file and directory of one name), checked on the rows: a path that is a file and a directory, a path
# of 33 parts, and the case rules for the names above a path
r=$(python3 -I -c 'import sys
sys.path.insert(0, sys.argv[1] + "/lib")
import packs_manifest as M
def run(*paths):
    rows = [M.entry(p, "a" * 64, False, 1) for p in paths]
    h = M.apply_manifest_rule(rows)
    return ("hash" if h else "null") + ":" + ",".join("%s=%s" % (r["path"], r["refused"]) for r in rows)
print(run("a", "a/b", "c"))
print(run("a/b/c", "a/b", "d"))
print(run("/".join(["d"] * 32 + ["f"])), run("/".join(["d"] * 31 + ["f"])).split(":")[0])
print(run("Docs/a", "docs/b", "x"))
print(run("a/B/c", "a/b/d"))
print(run("a/b", "a/c", "A.txt", "a.txt"))
print(run("ok/a", "ok/b", "z"))
print(M.path_problem("/".join(["d"] * 33)), M.path_problem("/".join(["d"] * 32)), M.MAX_DEPTH)' "$ROOT")
want="null:a=file-dir-conflict,a/b=file-dir-conflict,c=None
null:a/b/c=file-dir-conflict,a/b=file-dir-conflict,d=None
null:$(printf 'd/%.0s' $(seq 32))f=too-deep hash
null:Docs/a=case-collision,docs/b=case-collision,x=None
null:a/B/c=case-collision,a/b/d=case-collision
null:a/b=None,a/c=None,A.txt=case-collision,a.txt=case-collision
hash:ok/a=None,ok/b=None,z=None
too-deep None 31"
[ "$r" = "$want" ] && ok "a name that is a file and a directory, a path of 33 parts and the case of directory names are refused on the rows; the walk enters directories to 31 deep" || { no "row rules"; diff <(printf '%s\n' "$want") <(printf '%s\n' "$r"); }
ln -s "$T/outside.txt" "$P/link.md"
[ "$(fj '[.manifest_sha256, ([.files[] | select(.refused != null) | .refused] | join(","))] | join("|")')" = "|symlink" ] && ok "a symbolic link is still refused, and the pack has no manifest_sha256" || no "symlink: $(fj '.files')"
rm -f "$P/link.md"; [ "$(fj .manifest_sha256)" = "$m0" ] || no "test setup: the fixture pack is not as it was after the link"
# an empty pack, with a record or without, has no manifest and a refused entry empty-pack; a pack with only an empty directory too (it is refused as empty-dir)
mkdir -p "$FX/c/packs/skills/nothing" "$FX/c/packs/skills/recordonly"; printf '{}' > "$FX/c/packs/skills/recordonly/.pack.json"
for e in nothing recordonly; do
  [ "$(fman | jq -c --arg n "$e" '.packs[] | select(.name == $n) | [.manifest_sha256, .manifest_rule, [.files[] | [.path, .refused]]]')" = '[null,"skill-manifest/1",[[".","empty-pack"]]]' ] \
    && ok "an empty pack ($e) is refused as empty-pack: manifest_sha256 null" || no "empty pack $e: $(fman | jq -c --arg n "$e" '.packs[] | select(.name == $n)')"
done
mkdir -p "$FX/c/packs/skills/onlydir/d"
[ "$(fman | jq -c '.packs[] | select(.name == "onlydir") | [.manifest_sha256, [.files[] | .refused]]')" = '[null,["empty-dir"]]' ] && ok "a pack of an empty directory has no manifest_sha256 either" || no "only an empty directory"
fman > "$T/mf.json"; $JK validate qargi-pack-manifest "$T/mf.json" 2>/dev/null && ok "the document with the new refusals validates" || no "the new refusals break the registry file"
# the path rule on its own, for the forms a directory cannot hold (no absolute path, no `.` or `..` part, nothing a normalisation would change)
r=$(python3 -I -c 'import sys
sys.path.insert(0, sys.argv[1] + "/lib")
import packs_manifest as M
bad = ["/abs", "../up", "a/../b", "./a", "a//b", "a/", "", "café", "a\"b", "a\\b", "a<b", "a>b", "a&b", "a\tb"]
good = ["a", "a b/c.d", "a-b_c.d/E", "~x!#$%()*+,-.:;=?@[]^`{|}"]
print(" ".join(str(M.path_problem(p)) for p in bad), "|", " ".join(str(M.path_problem(p)) for p in good))' "$ROOT")
[ "$r" = "bad-path bad-path bad-path bad-path bad-path bad-path bad-path non-ascii bad-char bad-char bad-char bad-char bad-char non-ascii | None None None None" ] && ok "path_problem: absolute, dot, dot-dot and empty parts, non-ASCII, a tab and the five characters are refused; plain printable ASCII is taken" || no "path_problem: $r"

# --- calls that are wrong
man alpha >/dev/null 2>&1; [ $? = 2 ] && ok "one argument is a usage error (exit 2)" || no "one argument accepted"
man alpha build --all >/dev/null 2>&1; [ $? = 2 ] && ok "PROJECT ROLE with --all is a usage error" || no "--all with PROJECT ROLE"
man nosuch build >/dev/null 2>&1; [ $? != 0 ] && ok "a project with no stored answers is refused" || no "unknown project"
man alpha nosuchrole >/dev/null 2>&1; [ $? = 2 ] && ok "a role that is not one is a usage error" || no "unknown role"
man --online >/dev/null 2>&1; [ $? = 2 ] && ok "an option the verb has not is refused" || no "--online accepted"
man --target claude-code >/dev/null 2>&1; [ $? = 2 ] && ok "so is an option of another verb (--target)" || no "--target accepted"
$DA skill manifest >/dev/null 2>&1; [ $? = 2 ] && ok "skill manifest is no verb" || no "skill manifest"
o=1; for opt in "--ref main" "--path sub" "--name x" "--commit 0123456789012345678901234567890123456789" "--plan-out f" "--research r" "--draft" "-x" "--al"; do
  # shellcheck disable=SC2086  # the option and its value are two words
  man $opt >/dev/null 2>&1; [ $? = 2 ] || { o=0; no "packs manifest took $opt"; }
  # shellcheck disable=SC2086
  man alpha build $opt >/dev/null 2>&1; [ $? = 2 ] || { o=0; no "packs manifest PROJECT ROLE took $opt"; }
done; [ "$o" = 1 ] && ok "every option but --all and --json is refused (exit 2), --ref and --path among them"

# --- it prints no content, no credential, no path of the state
# the credential-looking string is joined here, so that no line of this file holds one that a secret scan reports
tok="gh""p_""abcdefghijklmnopqrstuvwxyz0123456789"
printf '%s and sk-ant-secret\n' "$tok" > "$SD/sub/creds.md"
all=$(man --json; man; man alpha build --json; man alpha build 2>&1)
{ ! grep -q 'SECRET-PAYLOAD-7731\|ghp_abcdef\|'"$tok"'\|sk-ant-secret\|the SECRET' <<<"$all" && ! grep -qF "$T" <<<"$all" && ! grep -q '/home/\|vlt_' <<<"$all"; } && ok "no file content, no credential and no path outside the pack names is printed" || no "leak: $(grep -n "$T\|SECRET" <<<"$all" | head -3)"
rm -f "$SD/sub/creds.md"

# --- nothing is written: no configuration, state, plan or audit line, and no library made where there is none
a=$(snap); man >/dev/null 2>&1; man --json >/dev/null 2>&1; man alpha build >/dev/null 2>&1; man alpha build --json >/dev/null 2>&1; man --all >/dev/null 2>&1
[ "$(snap)" = "$a" ] && ok "the configuration and the state are the same before and after (files, directories, modes and times)" || no "state changed"
n=$(wc -l < "$T/s/audit.log" 2>/dev/null || echo 0); man --json >/dev/null; [ "$(wc -l < "$T/s/audit.log" 2>/dev/null || echo 0)" = "$n" ] && ok "no audit line is written" || no "audit line written"
E=$T/empty; mkdir -p "$E/c" "$E/s"
out=$(QARGI_CONF=$E/c QARGI_STATE=$E/s "$DA" packs manifest 2>&1); rc=$?
{ [ "$rc" = 0 ] && [ "$out" = "no packs" ] && [ -z "$(find "$E/c" "$E/s" -mindepth 1)" ]; } && ok "on a configuration with no library it says no packs and makes nothing" || no "empty: rc=$rc $out $(find "$E" | head -5)"
QARGI_CONF=$E/c QARGI_STATE=$E/s "$DA" packs manifest --json | jq -e '.packs == []' >/dev/null && ok "and its document has no packs" || no "empty document"
E2=$T/empty2; mkdir -p "$E2/c/packs/skills" "$E2/s"
QARGI_CONF=$E2/c QARGI_STATE=$E2/s "$DA" packs manifest --json | jq -e '.packs == []' >/dev/null && ok "a library with an empty skills directory and no tools directory is empty, exit 0" || no "empty library parts"
# --json written before the verb (the global flag of bin/qargi): the same document, and still nothing made; packs.sh called with an option for its verb
# refuses before any setup
out=$(QARGI_CONF=$E/c QARGI_STATE=$E/s "$DA" packs --json manifest 2>&1); rc=$?
{ [ "$rc" = 0 ] && jq -e '.kind == "qargi-pack-manifest" and .packs == []' <<<"$out" >/dev/null && [ -z "$(find "$E/c" "$E/s" -mindepth 1)" ]; } \
  && ok "qargi packs --json manifest is the verb's own document and makes nothing" || no "packs --json manifest: rc=$rc $(head -c 200 <<<"$out") $(find "$E" -mindepth 2 | head -5)"
out=$(QARGI_CONF=$E/c QARGI_STATE=$E/s "$DA" packs --json manifest alpha build 2>&1); rc=$?
{ [ "$rc" != 0 ] && [ -z "$(find "$E/c" "$E/s" -mindepth 1)" ]; } && ok "and with a project that has no answers it fails, making nothing" || no "packs --json manifest alpha build: rc=$rc $(find "$E" -mindepth 2 | head -5)"
QARGI_CONF=$E/c QARGI_STATE=$E/s "$ROOT/lib/packs.sh" packs --json manifest >/dev/null 2>&1; rc=$?
{ [ "$rc" = 2 ] && [ -z "$(find "$E/c" "$E/s" -mindepth 1)" ]; } && ok "lib/packs.sh with an option where the verb goes is exit 2 before any setup" || no "packs.sh packs --json manifest: rc=$rc $(find "$E" -mindepth 2 | head -5)"

# --- a member may run it
a=$(snap); mout=$(QARGI_MEMBER_RUN=1 man --json 2>&1); mrc=$?
{ [ "$mrc" = 0 ] && [ "$mout" = "$(cat "$T/m1.json")" ] && [ "$(snap)" = "$a" ]; } && ok "a member's run gets the same document and changes nothing" || no "member run (rc=$mrc): $(head -c 300 <<<"$mout")"
mrole=$(QARGI_MEMBER_RUN=1 man alpha build 2>&1); { [ $? = 0 ] && grep -q '^tool issues: ' <<<"$mrole"; } && ok "a member may ask for a role's packs" || no "member role: $mrole"
guard() { jq -nc --arg c "$1" '{tool_name:"Bash", tool_input:{command:$c}, cwd:"/"}' | $DA __guard 2>&1; }
g=1; for c in "qargi packs manifest" "qargi packs manifest --all --json" "qargi packs manifest alpha build --json" "bash lib/packs.sh packs manifest alpha build" "python3 -I lib/packs_manifest.py /x/packs --json"; do
  guard "$c" >/dev/null || { g=0; no "the guard refused: $c"; }; done
[ "$g" = 1 ] && ok "the guard allows packs manifest and its script"
guard "qargi packs seed" >/dev/null && no "the guard allowed packs seed" || ok "and still refuses packs seed (a member gains no write)"
guard "qargi packs apply --target claude-code alpha" >/dev/null && no "the guard allowed packs apply" || ok "and packs apply"

# --- the help, the completion and the document are described
$DA packs manifest --help 2>&1 | grep -q 'qargi-pack-manifest' && ok "help describes the verb and its kind" || no "help"
$DA help json qargi-pack-manifest 2>&1 | grep -q 'content_sha256' && ok "qargi help json lists its fields" || no "help json"

[ "$fail" = 0 ] && echo "all ok" || { echo "FAILED"; exit 1; }
