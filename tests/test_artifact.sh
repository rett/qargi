#!/usr/bin/env bash
# qargi artifact: the lead's content-addressed store of a medium's binary items (lib/artifact.py), the text pointer that names one (kind
# qargi-artifact-pointer) and `qargi artifact check`. The tool is copied to a temporary directory (copy_tool) with a scratch configuration and state;
# the images are made here, with python's standard library (no fixture file, no network, no generator). Covers: import and its dedupe (stored, then
# present, the object never written over), the refusals of a source (a link, a linked directory, a FIFO, a file over the bound, a hard link, bytes that
# are not their media type), each format's malformed bytes refused (PNG, JPEG, WebP), the dimensions reported, a changed byte of the store found by
# check and by show, the pointer's own checks, the medium's media types and dimension bounds (--medium), a member's run (check reads no store and only
# a pointer of its own clone; import, show and list refused), the guard (check allowed; the other verbs, reads and writes of STATE/artifacts refused),
# the index append-only (a damaged index refused, never read in part), show and list, and no write by check. Offline, hermetic.
# Run: bash tests/test_artifact.sh
set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
# shellcheck source=hermetic.sh
. tests/hermetic.sh
T=$(mktemp -d); fail=0
trap 'rm -rf "$T" "$HERMETIC"' EXIT
# shellcheck source=fixtures.sh
. tests/fixtures.sh
JK="python3 -I $ROOT/lib/jsonkind.py"
FX=$ROOT/tests/fixtures/media

copy_tool "$ROOT" "$T/tool"
DA=$T/tool/bin/qargi
# The verbs run from the test's own directory: a checkout inside a run directory (a member's clone) would make every call a member's run, which
# section 9 makes on purpose and nothing else should
cd "$T" || exit 1
fresh() { rm -rf "$T/c" "$T/s"; export QARGI_CONF=$T/c QARGI_STATE=$T/s; mkdir -p "$T/c/projects" "$T/s"; STORE=$T/s/artifacts; }
run() { OUT=$("$@" 2>&1); RC=$?; }
has() { grep -Eq -- "$1" <<<"$OUT"; }
shown() { echo "$OUT" | head -14 | sed 's/^/       | /'; }
noword() { ! grep -qi 'verified' <<<"$OUT"; }
lines() { if [ -f "$STORE/index.jsonl" ]; then wc -l < "$STORE/index.jsonl"; else echo 0; fi; }
objects() { if [ -d "$STORE/sha256" ]; then find "$STORE/sha256" -type f ! -name '.tmp.*' | wc -l; else echo 0; fi; }
obj() { echo "$STORE/sha256/${1:0:2}/${1:2}"; }
sha() { sha256sum < "$1" | cut -c1-64; }
mode() { stat -c %a "$1"; }

# --- the images: good ones of each format and the malformed ones, made with the standard library
F=$T/img; mkdir -p "$F"
python3 -I - "$F" <<'PY'
import os, struct, sys, zlib
d = sys.argv[1]
def w(name, data):
    with open(os.path.join(d, name), "wb") as f:
        f.write(data)
def chunk(t, data, crc=None):
    c = zlib.crc32(t + data) & 0xFFFFFFFF if crc is None else crc
    return struct.pack(">I", len(data)) + t + data + struct.pack(">I", c)
SIG = b"\x89PNG\r\n\x1a\n"
def png(width=3, height=2, ihdr=None, idat=True, iend=True, tail=b"", idat_crc=None):
    raw = b"".join(b"\x00" + bytes(range(3 * width)) for _ in range(height))
    out = SIG + chunk(b"IHDR", ihdr if ihdr is not None else struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    if idat:
        out += chunk(b"IDAT", zlib.compress(raw), idat_crc)
    if iend:
        out += chunk(b"IEND", b"")
    return out + tail
good = png()
w("good.png", good)
w("bad-signature.png", b"\x88" + good[1:])
x = bytearray(good); x[8 + 8 + 13] ^= 1; w("bad-ihdr-crc.png", bytes(x))            # the CRC of IHDR
w("bad-idat-crc.png", png(idat_crc=1))
w("bad-no-iend.png", good[:-12])
w("bad-zero-width.png", png(ihdr=struct.pack(">IIBBBBB", 0, 2, 8, 2, 0, 0, 0)))
w("bad-depth.png", png(ihdr=struct.pack(">IIBBBBB", 3, 2, 3, 2, 0, 0, 0)))
w("bad-trailing.png", png(tail=b"extra"))
w("bad-no-idat.png", png(idat=False))
w("wide.png", png(width=40, height=2))

def seg(m, body):
    return b"\xff" + bytes([m]) + struct.pack(">H", len(body) + 2) + body
APP0 = seg(0xE0, b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00")
DQT = seg(0xDB, b"\x00" + bytes(range(1, 65)))
def sof(width, height, comps=1):
    return seg(0xC0, b"\x08" + struct.pack(">HH", height, width) + bytes([comps]) + b"".join(bytes([i + 1, 0x11, 0]) for i in range(comps)))
SOS = seg(0xDA, b"\x01\x01\x00\x00\x3f\x00")
SCAN = b"\x12\x34\xff\x00\x56\xff\xd0\x78"                      # a stuffed byte and a restart marker inside the scan
EOI = b"\xff\xd9"
w("good.jpg", b"\xff\xd8" + APP0 + DQT + sof(5, 4) + SOS + SCAN + EOI)
w("bad-no-soi.jpg", APP0 + DQT + sof(5, 4) + SOS + SCAN + EOI)
w("bad-no-eoi.jpg", b"\xff\xd8" + APP0 + DQT + sof(5, 4) + SOS + SCAN)
w("bad-sof-zero.jpg", b"\xff\xd8" + APP0 + DQT + sof(0, 4) + SOS + SCAN + EOI)
w("bad-sos-first.jpg", b"\xff\xd8" + APP0 + DQT + SOS + SCAN + sof(5, 4) + EOI)
w("bad-segment-length.jpg", b"\xff\xd8" + b"\xff\xe0\xff\xf0" + b"JFIF" + EOI)
w("bad-sof-components.jpg", b"\xff\xd8" + APP0 + seg(0xC0, b"\x08" + struct.pack(">HH", 4, 5) + b"\x03\x01\x11\x00") + SOS + SCAN + EOI)

def riff(chunks, size=None):
    body = b"WEBP" + b"".join(c + struct.pack("<I", len(x)) + x + (b"\x00" if len(x) & 1 else b"") for c, x in chunks)
    return b"RIFF" + struct.pack("<I", len(body) if size is None else size) + body
def vp8l(width, height, sig=0x2F):
    return bytes([sig]) + struct.pack("<I", (width - 1) | (height - 1) << 14) + b"\x00\x00\x00"
def vp8(width, height, start=b"\x9d\x01\x2a"):
    return bytes([0x10, 0x00, 0x00]) + start + struct.pack("<HH", width, height) + b"\x00" * 6
def vp8x(width, height, flags=0):
    return bytes([flags, 0, 0, 0]) + (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little")
w("good-lossless.webp", riff([(b"VP8L", vp8l(7, 6))]))
w("good-lossy.webp", riff([(b"VP8 ", vp8(9, 8))]))
w("good-extended.webp", riff([(b"VP8X", vp8x(11, 10)), (b"VP8L", vp8l(11, 10))]))
w("bad-riff-size.webp", riff([(b"VP8L", vp8l(7, 6))], size=99))
w("bad-form.webp", riff([(b"VP8L", vp8l(7, 6))]).replace(b"WEBP", b"WEBQ", 1))
w("bad-vp8l-signature.webp", riff([(b"VP8L", vp8l(7, 6, sig=0x2E))]))
w("bad-vp8-start.webp", riff([(b"VP8 ", vp8(9, 8, start=b"\x9d\x01\x2b"))]))
lossless = riff([(b"VP8L", vp8l(7, 6))])
w("bad-chunk-past-end.webp", lossless[:16] + struct.pack("<I", 200) + lossless[20:])       # the chunk's size, past the end of the file
w("bad-canvas.webp", riff([(b"VP8X", vp8x(12, 10)), (b"VP8L", vp8l(11, 10))]))
w("bad-first-chunk.webp", riff([(b"ALPH", b"\x00\x01"), (b"VP8L", vp8l(7, 6))]))
PY
[ -s "$F/good.png" ] && [ -s "$F/good.jpg" ] && [ -s "$F/good-extended.webp" ] && ok "the images are made with python's standard library" || no "the images were not made"
PNG=$(sha "$F/good.png"); JPG=$(sha "$F/good.jpg")

# --- 1. import: stored, the layout and its modes, the index line
fresh
run "$DA" artifact import "$F/good.png" --media-type image/png --from-run "$T/runs/qargi.Ab12Cd" --production-record "$(printf '%064d' 7)"
{ [ "$RC" = 0 ] && has "^stored sha256 $PNG \\($(wc -c < "$F/good.png") bytes, image/png 3x2\\)$" && has '"kind": "qargi-artifact-pointer"' && noword; } \
  && ok "import stores a PNG by its sha256 and reports its size and dimensions" || { no "import png (rc=$RC)"; shown; }
{ [ -f "$(obj "$PNG")" ] && cmp -s "$(obj "$PNG")" "$F/good.png" && [ "$(mode "$(obj "$PNG")")" = 400 ] && [ "$(mode "$STORE")" = 700 ] \
  && [ "$(mode "$STORE/sha256")" = 700 ] && [ "$(mode "$STORE/sha256/${PNG:0:2}")" = 700 ] && [ "$(mode "$STORE/index.jsonl")" = 600 ]; } \
  && ok "the object is STATE/artifacts/sha256/AB/REST, mode 400, its directories mode 700, the index mode 600" || no "store layout: $(cd "$T/s" && find . -printf '%p %m\n')"
[ -z "$(find "$STORE" -name '.tmp.*')" ] && ok "no temporary file is left in the store" || no "a temporary file is left: $(find "$STORE" -name '.tmp.*')"
jq -e --arg d "$PNG" --arg p "$(printf '%064d' 7)" -s 'length == 1 and (.[0] | .sha256 == $d and .stored == "new" and .run == "qargi.Ab12Cd" and .media_type == "image/png"
  and .width == 3 and .height == 2 and .production_record_sha256 == $p and (.at | test("^[0-9-]+T[0-9:]+Z$")) and (keys | length) == 10)' "$STORE/index.jsonl" >/dev/null \
  && ok "the index has one line: time, digest, size, media type, dimensions, the run's name, the production record and stored new" || no "index: $(cat "$STORE/index.jsonl")"
INDEX1=$(cat "$STORE/index.jsonl")
ino=$(stat -c %i "$(obj "$PNG")")
cp "$F/good.png" "$T/copy.png"
run "$DA" artifact import "$T/copy.png" --media-type image/png
{ [ "$RC" = 0 ] && has "^present sha256 $PNG " && [ "$(objects)" = 1 ] && [ "$(stat -c %i "$(obj "$PNG")")" = "$ino" ] && [ "$(lines)" = 2 ]; } \
  && ok "the same bytes again are present: one object, the same file, a second index line" || { no "dedupe (rc=$RC, objects $(objects), lines $(lines))"; shown; }
{ [ "$(head -n 1 "$STORE/index.jsonl")" = "$INDEX1" ] && jq -e -s '.[1].stored == "present" and .[1].run == null and .[1].production_record_sha256 == null' "$STORE/index.jsonl" >/dev/null; } \
  && ok "the index is appended to: its first line is as it was, the second says present" || no "index after dedupe: $(cat "$STORE/index.jsonl")"
for f in good.jpg:image/jpeg:5x4 good-lossless.webp:image/webp:7x6 good-lossy.webp:image/webp:9x8 good-extended.webp:image/webp:11x10; do
  IFS=: read -r name t dims <<<"$f"
  run "$DA" artifact import "$F/$name" --media-type "$t"
  { [ "$RC" = 0 ] && has "^stored sha256 $(sha "$F/$name") .*$t $dims\\)$"; } && ok "import stores $name ($t) and reports $dims" || { no "import $name (rc=$RC)"; shown; }
done

# --- 2. what import refuses: nothing is stored and the index is unchanged
n_obj=$(objects); n_idx=$(lines)
unchanged() { [ "$(objects)" = "$n_obj" ] && [ "$(lines)" = "$n_idx" ]; }
ln -s "$F/good-lossy.webp" "$T/link.webp"
run "$DA" artifact import "$T/link.webp" --media-type image/webp
{ [ "$RC" = 1 ] && has 'is a symbolic link' && has 'nothing was stored' && unchanged; } && ok "a symbolic link is refused" || { no "link (rc=$RC)"; shown; }
mkdir -p "$T/real"; cp "$F/good.png" "$T/real/x.png"; ln -s "$T/real" "$T/linked"
run "$DA" artifact import "$T/linked/x.png" --media-type image/png
{ [ "$RC" = 1 ] && has 'goes through linked, a symbolic link' && unchanged; } && ok "a path through a linked directory is refused" || { no "linked dir (rc=$RC)"; shown; }
mkfifo "$T/fifo.png"
OUT=$(timeout 20 "$DA" artifact import "$T/fifo.png" --media-type image/png 2>&1); RC=$?
{ [ "$RC" = 1 ] && has 'is not a regular file' && unchanged; } && ok "a FIFO is refused, and the import does not block on it" || { no "fifo (rc=$RC)"; shown; }
truncate -s $((32 * 1024 * 1024 + 1)) "$T/big.png"
run "$DA" artifact import "$T/big.png" --media-type image/png
{ [ "$RC" = 1 ] && has 'is larger than 33554432 bytes' && unchanged; } && ok "a file over the bound of its media type is refused before it is read" || { no "oversize (rc=$RC)"; shown; }
ln "$F/good-lossless.webp" "$T/hard.webp"
run "$DA" artifact import "$T/hard.webp" --media-type image/webp
{ [ "$RC" = 1 ] && has 'second name' && unchanged; } && ok "a file with a second name (a hard link) is refused" || { no "hard link (rc=$RC)"; shown; }
run "$DA" artifact import "$F/good.png" --media-type image/jpeg
{ [ "$RC" = 1 ] && has 'does not parse as image/jpeg' && unchanged; } && ok "bytes that are not their declared media type are refused" || { no "wrong type (rc=$RC)"; shown; }
for a in "--media-type image/gif" "--media-type image/png --from-run .x" "--media-type image/png --production-record abc" "" "--media-type image/png --media-type image/png"; do
  # shellcheck disable=SC2086  # the words of the case are split on purpose
  run "$DA" artifact import "$F/good.png" $a
  { [ "$RC" = 2 ] && unchanged; } && ok "import $a: a usage error (exit 2)" || { no "usage $a (rc=$RC)"; shown; }
done

# --- 3. each format's malformed bytes are refused (import parses what it stores)
for b in "$F"/bad-*; do
  name=${b##*/}
  case $name in *.png) t=image/png;; *.jpg) t=image/jpeg;; *.webp) t=image/webp;; esac
  run "$DA" artifact import "$b" --media-type "$t"
  { [ "$RC" = 1 ] && has "does not parse as $t \\(" && unchanged; } && ok "malformed $name is refused: $(grep -o 'does not parse.*' <<<"$OUT" | head -c 140)" || { no "malformed $name (rc=$RC)"; shown; }
done

# --- 4. check: a pointer of each format, its dimensions, and the pointer's own checks
R=$T/repo; mkdir -p "$R/images"
pointer() { # FILE PATH DIGEST SIZE TYPE [JQ]: a pointer document
  jq -n --arg p "$2" --arg d "$3" --argjson s "$4" --arg t "$5" '{schema:1, kind:"qargi-artifact-pointer", path:$p, sha256:$d, size:$s, media_type:$t,
    production_record_sha256:null, derived_from:[]}' | jq "${6:-.}" > "$1"
}
pointer "$R/images/page-1.png.pointer.json" images/page-1.png "$PNG" "$(wc -c < "$F/good.png")" image/png
before=$(cd "$T" && find s -printf '%p %s %m %T@\n' | LC_ALL=C sort)
run "$DA" artifact check "$R/images/page-1.png.pointer.json"
{ [ "$RC" = 0 ] && has '^pointer +pass$' && has '^name +pass$' && has '^store +pass$' && has '^size +pass$' && has '^format +pass  3x2$' \
  && has '^state: checked; judged: no; accepted: no$' && noword; } && ok "check of a good pointer: every check passes, 3x2, checked, neither judged nor accepted" || { no "check png (rc=$RC)"; shown; }
run "$DA" artifact check "$R/images/page-1.png.pointer.json" --json
DOC=$OUT
{ [ "$RC" = 0 ] && $JK validate qargi-artifact-check - <<<"$DOC" 2>"$T/v" && jq -e --arg d "$PNG" '.checked and .reads_store and (.judged|not) and (.accepted|not)
  and .width == 3 and .height == 2 and .item.sha256 == $d and ([.checks[].name] == ["pointer","name","store","size","format"]) and (.checks | all(.result == "pass"))' <<<"$DOC" >/dev/null; } \
  && ok "--json prints a valid qargi-artifact-check document with the width and height" || { no "check --json (rc=$RC)"; cat "$T/v"; echo "$DOC" | head -20; }
$JK validate qargi-artifact-pointer "$R/images/page-1.png.pointer.json" 2>"$T/v" && ok "the pointer is a valid qargi-artifact-pointer document" || { no "pointer kind"; cat "$T/v"; }
for f in good.jpg:image/jpeg:5x4 good-lossless.webp:image/webp:7x6 good-lossy.webp:image/webp:9x8 good-extended.webp:image/webp:11x10; do
  IFS=: read -r name t dims <<<"$f"
  pointer "$R/images/$name.pointer.json" "images/$name" "$(sha "$F/$name")" "$(wc -c < "$F/$name")" "$t"
  run "$DA" artifact check "$R/images/$name.pointer.json"
  { [ "$RC" = 0 ] && has "^format +pass  $dims\$" && has '^state: checked;'; } && ok "check of $name reports $dims and is checked" || { no "check $name (rc=$RC)"; shown; }
done
[ "$(cd "$T" && find s -printf '%p %s %m %T@\n' | LC_ALL=C sort)" = "$before" ] && ok "check writes nothing in the state" || no "check changed the state"
P=$R/images/page-1.png.pointer.json
badptr() { # NAME JQ CHECK TEXT: the pointer the program makes fails CHECK, with TEXT among its lines
  pointer "$T/$1.pointer.json" "$1" "$PNG" "$(wc -c < "$F/good.png")" image/png "$2"
  run "$DA" artifact check "$T/$1.pointer.json"
  { [ "$RC" = 1 ] && has "^$3 +fail" && has "$4" && has '^state: not checked'; } && ok "pointer $1: $3 fails" || { no "pointer $1 (rc=$RC)"; shown; }
}
badptr extra '.note = "x"' pointer 'a pointer does not have'
badptr badsha '.sha256 = "abc"' pointer 'qargi-artifact-pointer \(pattern-mismatch\)'
badptr parent '.path = "../x.png"' pointer 'pattern-mismatch'
badptr hidden '.path = "images/.x.png"' pointer 'pattern-mismatch'
badptr oversize '.size = 40000000' pointer 'bound of its media type'
badptr self '.derived_from = [.sha256]' pointer 'its own digest'
badptr gif '.media_type = "image/gif"' pointer 'enum-unknown'
badptr size '.size = 5' size 'the pointer says 5'
badptr unknown ".sha256 = \"$(printf '%064d' 1)\"" store 'holds no object'
pointer "$T/wrong.pointer.json" images/other.png "$PNG" "$(wc -c < "$F/good.png")" image/png
run "$DA" artifact check "$T/wrong.pointer.json"
{ [ "$RC" = 1 ] && has '^name +fail' && has 'other.png.pointer.json beside it' && has '^store +pass'; } \
  && ok "a pointer file not named after its item (PATH.pointer.json) fails name" || { no "pointer name (rc=$RC)"; shown; }
pointer "$T/x.pointer.json" x "$PNG" 1 image/png '.sha256 = 1'
run "$DA" artifact check "$T/x.pointer.json" --json
{ [ "$RC" = 1 ] && jq -e '.item == null and ([.checks[1:][] | .result] | all(. == "not-run"))' <<<"$OUT" >/dev/null; } \
  && ok "a file that is not a pointer runs none of the other checks (not-run), and its item is null" || { no "not-run after a bad pointer (rc=$RC)"; shown; }
run "$DA" artifact check "$T/none.pointer.json"
{ [ "$RC" = 1 ] && has 'cannot be read'; } && ok "a missing pointer file exits 1" || { no "missing pointer (rc=$RC)"; shown; }
ln -s "$P" "$T/linked.pointer.json"
run "$DA" artifact check "$T/linked.pointer.json"
{ [ "$RC" = 1 ] && has 'symbolic link'; } && ok "a pointer that is a symbolic link is not read" || { no "linked pointer (rc=$RC)"; shown; }

# --- 5. --medium: the medium's media types and the dimension bounds of generator_needs.constraints
rm -rf "$T/tool/packs"; mkdir -p "$T/tool/packs/media"; cp "$ROOT/packs/skill-rules.json" "$T/tool/packs/"
pic() { # NAME CONSTRAINTS: a render medium of PNG images with these bounds, from the fixture medium tale
  cp -r "$FX/tale" "$T/tool/packs/media/$1"
  jq --arg n "$1" --argjson c "$2" '.name = $n | .produce.output_media_types = ["image/png"] | .produce.mode = "render" | .produce.modality = "image"
    | .generator_needs = {modality: "image", unit: "images", constraints: $c}' "$FX/tale/medium.json" > "$T/tool/packs/media/$1/medium.json"
}
pic pic-narrow '{"width": {"min": 1, "max": 2}, "height": {"min": 1, "max": 100}}'
pic pic-wide '{"width": {"min": 3, "max": 4096}, "height": {"min": 2, "max": 4096}}'
pic pic-free '{}'
jq -n '{schema:1, packs:([("pic-narrow","pic-wide","pic-free") | {kind:"medium", name:., propose:"pictures", compatible_providers:["any"]}])}' > "$T/tool/packs/baseline.json"
"$DA" packs seed --install >/dev/null 2>&1 || no "seed the media of pictures"
run "$DA" artifact check "$P" --medium pic-wide
{ [ "$RC" = 0 ] && has '^media-type +pass$' && has '^dimensions +pass$' && has '^medium pic-wide 0\.1\.0 \(content [0-9a-f]{16}, approved\)$' && has '^state: checked'; } \
  && ok "--medium: the media type is the medium's and the image is within its bounds" || { no "medium wide (rc=$RC)"; shown; }
run "$DA" artifact check "$P" --medium pic-narrow --json
{ [ "$RC" = 1 ] && $JK validate qargi-artifact-check - <<<"$OUT" 2>/dev/null && jq -e '(.checked|not) and .medium.name == "pic-narrow"
  and (.checks[] | select(.name == "dimensions") | .result == "fail" and (.findings[0].text | test("width 3 is outside 1 to 2")))' <<<"$OUT" >/dev/null; } \
  && ok "--medium: an image wider than the medium's bound fails dimensions and is not checked" || { no "medium narrow (rc=$RC)"; shown; }
run "$DA" artifact check "$R/images/good.jpg.pointer.json" --medium pic-free
{ [ "$RC" = 1 ] && has '^media-type +fail' && has 'renders image/png, not image/jpeg' && ! has '^dimensions '; } \
  && ok "--medium: a media type the medium does not render fails; a medium with no bounds has no dimensions check" || { no "medium type (rc=$RC)"; shown; }
run "$DA" artifact check "$P" --medium nosuch
{ [ "$RC" = 1 ] && has 'no medium nosuch'; } && ok "--medium of an unknown medium exits 1" || { no "unknown medium (rc=$RC)"; shown; }
chmod u+w "$QARGI_CONF/packs/media/pic-wide/medium.json"; jq '.description = "changed"' "$QARGI_CONF/packs/media/pic-wide/medium.json" > "$T/m.json"
cat "$T/m.json" > "$QARGI_CONF/packs/media/pic-wide/medium.json"
run "$DA" artifact check "$P" --medium pic-wide
{ [ "$RC" = 1 ] && has 'medium-unapproved'; } && ok "--medium of a medium whose content moved from its approval is refused (medium-unapproved)" || { no "drift medium (rc=$RC)"; shown; }
mkdir -p "$T/lint"; cp -r "$T/tool/packs/media/pic-narrow" "$T/lint/pic-narrow"
jq '.generator_needs.constraints.width = {min: 5, max: 2}' "$T/tool/packs/media/pic-narrow/medium.json" > "$T/lint/pic-narrow/medium.json"
run "$DA" medium lint "$T/lint/pic-narrow"
{ [ "$RC" = 1 ] && has 'constraints\.width: min 5 is above max 2'; } && ok "the medium validator refuses a bound whose min is above its max" || { no "lint bounds (rc=$RC)"; shown; }
jq '.generator_needs.constraints.depth = {min: 1, max: 2}' "$T/tool/packs/media/pic-narrow/medium.json" > "$T/lint/pic-narrow/medium.json"
run "$DA" medium lint "$T/lint/pic-narrow"
{ [ "$RC" = 1 ] && has 'medium-invalid'; } && ok "and a constraint it does not define" || { no "lint unknown constraint (rc=$RC)"; shown; }

# --- 6. a changed byte of the store is found by check and by show; import never writes over it
o=$(obj "$JPG")
chmod u+w "$o"; printf '\x00' | dd of="$o" bs=1 seek=30 conv=notrunc status=none; chmod 400 "$o"
run "$DA" artifact check "$R/images/good.jpg.pointer.json"
{ [ "$RC" = 1 ] && has '^store +fail' && has 'its bytes changed in the store' && has '^state: not checked \(1 of 5 checks did not pass\)'; } \
  && ok "check finds a changed byte of the store: store fails, not checked" || { no "changed byte (rc=$RC)"; shown; }
run "$DA" artifact show "$JPG"
{ [ "$RC" = 1 ] && has '^store: not checked \(the object hashes to [0-9a-f]{64}: its bytes changed\)'; } && ok "show finds it too (exit 1)" || { no "show changed (rc=$RC)"; shown; }
changed=$(sha "$o")
run "$DA" artifact import "$F/good.jpg" --media-type image/jpeg
{ [ "$RC" = 1 ] && has 'does not hash to its name' && [ "$(sha "$o")" = "$changed" ] && [ "$(mode "$o")" = 400 ]; } \
  && ok "import of the same bytes refuses, and never writes over the object already there" || { no "import over changed (rc=$RC)"; shown; }
rm -f "$o"
run "$DA" artifact check "$R/images/good.jpg.pointer.json"
{ [ "$RC" = 1 ] && has '^store +fail' && has '^format +not-run'; } && ok "a missing object fails store, and its format is not run" || { no "missing object (rc=$RC)"; shown; }

# --- 7. show and list
run "$DA" artifact show "$PNG"
{ [ "$RC" = 0 ] && has "^artifact sha256 $PNG$" && has '^size: [0-9]+ bytes, media type image/png \(from the index\), 3x2$' && has '^store: checked \(the object hashes to its name\)$' \
  && has 'new +run qargi.Ab12Cd' && has 'present +run none'; } && ok "show prints the object, its dimensions, checked, and its two imports" || { no "show (rc=$RC)"; shown; }
run "$DA" artifact show "$(printf '%064d' 2)"
{ [ "$RC" = 1 ] && has 'holds no artifact'; } && ok "show of an unknown digest exits 1" || { no "show unknown (rc=$RC)"; shown; }
run "$DA" artifact show abc
[ "$RC" = 2 ] && ok "show of a word that is no digest is a usage error" || { no "show abc (rc=$RC)"; shown; }
run "$DA" artifact list
{ [ "$RC" = 0 ] && [ "$(wc -l <<<"$OUT")" = 5 ] && has "^$PNG +[0-9]+ image/png +3x2 .* 2 imports run qargi.Ab12Cd$" && has "^$JPG .*MISSING$"; } \
  && ok "list prints one line per object, its imports, and MISSING for one gone from the store" || { no "list (rc=$RC)"; shown; }

# --- 8. the index is append-only: a damaged index is reported and gets nothing
idx=$(cat "$STORE/index.jsonl"); n_obj=$(objects)
chmod u+w "$STORE/index.jsonl"; printf '{"half": \n' >> "$STORE/index.jsonl"
run "$DA" artifact list
{ [ "$RC" = 1 ] && has 'damaged at line 7 is not one JSON object'; } && ok "list reports a damaged index (the line and why) and lists nothing" || { no "damaged list (rc=$RC)"; shown; }
run "$DA" artifact import "$F/wide.png" --media-type image/png
{ [ "$RC" = 1 ] && has 'damaged' && has 'nothing was stored' && [ "$(objects)" = "$n_obj" ]; } && ok "import refuses a damaged index and stores nothing" || { no "damaged import (rc=$RC)"; shown; }
printf '%s\n' "$idx" > "$STORE/index.jsonl"
run "$DA" artifact import "$F/wide.png" --media-type image/png
{ [ "$RC" = 0 ] && [ "$(head -c ${#idx} "$STORE/index.jsonl")" = "$idx" ] && [ "$(lines)" = 7 ]; } && ok "every import appends: the lines before it are unchanged" || { no "append (rc=$RC)"; shown; }
grep -q 'O_APPEND' "$ROOT/lib/artifact.py" && grep -q 'LOCK_EX' "$ROOT/lib/artifact.py" && grep -q 'os.fsync(fd)' "$ROOT/lib/artifact.py" \
  && ok "the index is written on a descriptor opened with O_APPEND, under an flock, and fsynced" || no "the index writer"

# --- 9. a member's run: check reads no store and only a pointer of its own clone; import, show and list are the lead's
RUN=$T/runs/qargi.Mm11Nn; mkdir -p "$RUN/clone/images" "$RUN/out"; : > "$RUN/ability"; : > "$RUN/refs.before"
cp "$P" "$RUN/clone/images/"
run env QARGI_STATE="$T/no-state" bash -c "cd '$RUN/clone' && '$DA' artifact check images/page-1.png.pointer.json"
{ [ "$RC" = 0 ] && has '^pointer +pass$' && has '^name +pass$' && has '^store +not-run$' && has "a member's run reads no store" \
  && has "^state: not checked \\(a member's run reads no store: the pointer's form and name are checked" && [ ! -e "$T/no-state" ]; } \
  && ok "a member's check (found by its run directory) passes the pointer's form and name, reads no store, and is not checked" || { no "member check (rc=$RC)"; shown; }
run env QARGI_MEMBER_RUN="$RUN" bash -c "cd '$T' && '$DA' artifact check '$RUN/clone/images/page-1.png.pointer.json' --json"
{ [ "$RC" = 0 ] && jq -e '(.reads_store|not) and (.checked|not) and .width == null and ([.checks[] | select(.name == "store" or .name == "size" or .name == "format") | .result] | all(. == "not-run"))' <<<"$OUT" >/dev/null; } \
  && ok "its --json says reads_store false and checked false" || { no "member check --json (rc=$RC)"; shown; }
pointer "$RUN/clone/images/x.png.pointer.json" images/x.png "$PNG" 1 image/png '.extra = 1'
run bash -c "cd '$RUN/clone' && '$DA' artifact check images/x.png.pointer.json"
{ [ "$RC" = 1 ] && has '^pointer +fail'; } && ok "a member's pointer of a wrong form fails (exit 1)" || { no "member bad pointer (rc=$RC)"; shown; }
run bash -c "cd '$RUN/clone' && '$DA' artifact check '$P'"
{ [ "$RC" = 2 ] && has "of the run's own clone"; } && ok "a member's check of a pointer outside its clone is refused (exit 2)" || { no "member outside (rc=$RC)"; shown; }
run bash -c "cd '$RUN/clone' && '$DA' artifact check ../../../repo/images/page-1.png.pointer.json"
[ "$RC" = 2 ] && ok "and so is one named by a path that leaves it" || { no "member dotdot (rc=$RC)"; shown; }
n_obj=$(objects); n_idx=$(lines)
for c in "import $F/wide.png --media-type image/png" "show $PNG" "list"; do
  # shellcheck disable=SC2086  # the words of the case are split on purpose
  run env QARGI_MEMBER_RUN=1 "$DA" artifact $c
  { [ "$RC" = 2 ] && has "is the lead's" && ! has "$PNG [0-9]" && unchanged; } && ok "a member's run is refused artifact ${c%% *} (exit 2)" || { no "member ${c%% *} (rc=$RC)"; shown; }
done
QARGI_ACTOR=lead-1:coord:alpha:1 "$DA" artifact check "$P" >/dev/null 2>&1 && ok "a coordinator may run artifact check" || no "coordinator check"
QARGI_ACTOR=lead-1:coord:alpha:1 "$DA" artifact list >/dev/null 2>&1; [ $? = 2 ] && ok "and not artifact list" || no "coordinator list"

# --- 10. the guard: check allowed; the lead's verbs and the store refused
guard() { jq -nc --arg c "$1" '{tool_name:"Bash", tool_input:{command:$c}, cwd:"/"}' | "$DA" __guard >/dev/null 2>&1; }
gtool() { jq -nc --arg t "$1" --arg p "$2" '{tool_name:$t, tool_input:{file_path:$p, path:$p, pattern:"x"}, cwd:"/"}' | "$DA" __guard >/dev/null 2>&1; }
O=$(obj "$PNG")
g=1; for c in "qargi artifact check images/page-1.png.pointer.json" "qargi artifact check x.pointer.json --json" "qargi artifact check x.pointer.json --medium pic-wide" \
              "python3 -I $T/tool/lib/artifact.py check x.pointer.json" "ls $STORE" "ls -la $STORE/sha256" "stat $O" "test -f $O"; do
  guard "$c" || { g=0; no "the guard refused: $c"; }; done
[ "$g" = 1 ] && ok "the guard allows artifact check, and a look at the store (ls, stat, test)"
g=1; for c in "qargi artifact import x.png --media-type image/png" "qargi artifact show $PNG" "qargi artifact list" "qargi artifact remove $PNG" \
              "python3 -I $T/tool/lib/artifact.py import x.png --media-type image/png" "python3 $T/tool/lib/artifact.py list" "v=import; qargi artifact \$v x.png" \
              "echo list | xargs qargi artifact" "echo x | xargs qargi artifact check" \
              "cat $STORE/index.jsonl" "cat $O" "xxd $O" "cp $O $T/out.png" "head -c 8 $STORE/sha256/${PNG:0:2}/*" "grep -r x $STORE" "rg x $STORE" "grep -r x $T/s" \
              "cp -r $STORE $T/copy" "tar cf $T/a.tar $STORE" "find $STORE -type f -exec cat {} +" \
              "printf x > $STORE/index.jsonl" "printf x >> $STORE/index.jsonl" "cp $F/good.png $O" "rm $O" "chmod 600 $O" "touch $STORE/sha256/x" "mv $O $T/o.png"; do
  guard "$c" && { g=0; no "the guard allowed: $c"; }; done
[ "$g" = 1 ] && ok "the guard refuses the lead's verbs (by name, through lib/artifact.py, built or through xargs), and reads and writes of STATE/artifacts"
g=1; for tp in "Read:$STORE/index.jsonl" "Read:$O" "Grep:$STORE" "Grep:$T/s" "Write:$STORE/x" "Edit:$STORE/index.jsonl"; do
  gtool "${tp%%:*}" "${tp#*:}" && { g=0; no "the guard allowed the tool ${tp%%:*} on ${tp#*:}"; }; done
[ "$g" = 1 ] && ok "the guard refuses the Read, Grep, Write and Edit tools on the store"
guard "cat $T/s/x.json" && ok "the rest of the state stays readable" || no "the guard refused a read of the state outside the store"

# --- 11. help
run "$DA" artifact --help
{ [ "$RC" = 0 ] && has 'qargi artifact check POINTER_FILE' && has 'qargi artifact import FILE'; } && ok "qargi artifact --help describes the verbs" || { no "artifact --help (rc=$RC)"; shown; }
run "$DA" help json qargi-artifact-pointer
{ [ "$RC" = 0 ] && has 'derived_from' && has 'Read by'; } && ok "qargi help json shows the pointer kind, read and never printed" || { no "help json pointer (rc=$RC)"; shown; }
run "$DA" artifact
[ "$RC" = 2 ] && ok "qargi artifact with no verb is a usage error" || { no "no verb (rc=$RC)"; shown; }

exit "$fail"
