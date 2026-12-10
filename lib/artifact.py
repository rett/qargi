#!/usr/bin/env python3
"""The artifact store: the bytes of a medium's binary items (images in this stage), kept on the lead's side by their content, beside git. A binary
never goes into git or into a patch: a small text pointer (the kind qargi-artifact-pointer) goes through the patch chain unchanged, and the bytes it
names live in STATE/artifacts. Standard library only.

  artifact.py import FILE --media-type T [--from-run RUN] [--production-record SHA256]
                                         the lead's: read FILE once by descriptor (no link anywhere in its path, a regular file of one name, at
                                         most the bound of its media type, the descriptor still the entry lstat judged and unchanged by the read),
                                         parse the bytes read as their media type, and keep them at STATE/artifacts/sha256/AB/REST (AB the first
                                         two hex digits of their sha256, REST the other 62), mode 400, written to a temporary file in that directory
                                         and linked into place in one step, never over a file. An object already there is read again and must hash
                                         to its name (stored: present); it is never written over. Each import adds one line to the index
                                         (STATE/artifacts/index.jsonl), under an flock, by one write on a descriptor opened with O_APPEND, fsynced
  artifact.py check POINTER_FILE [--medium NAME] [--json]
                                         the checks of one pointer: its form, its file name, then the object in the store (there, hashing to the
                                         pointer's sha256), its size and its format (PNG, JPEG, WebP, parsed with the standard library; width and
                                         height reported), and with --medium the medium's media types and dimension bounds. In a member's run the
                                         store is never read: the pointer, which must be a file of the run's own clone, is checked for its form
                                         and name alone, and the lead runs the check on it. --json prints the document of kind qargi-artifact-check
  artifact.py show DIGEST                the lead's: one object of the store, its index lines and whether it still hashes to its name
  artifact.py list                       the lead's: the objects the index names, in the order of their first import

The vocabulary is checked or not checked: a check ran and its result decided. An object of the store is not judged and not accepted by any verb
here; those are separate states (docs/skills-tools-and-memory/media.md). Nothing here deletes an object: retention is a later stage.
Exit: 0 checked (or, in a member's run, a pointer of a valid form and name), 1 not checked or refused, 2 usage or a member's call of a lead's verb,
70 a document of check that fails its registry file."""
import errno
import hashlib
import json
import os
import re
import stat
import struct
import sys
import time
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

POINTER_KIND, CHECK_KIND = "qargi-artifact-pointer", "qargi-artifact-check"
POINTER_SUFFIX = ".pointer.json"
POINTER_MAX = 65536                   # a pointer is a few lines of text
INDEX = "index.jsonl"
INDEX_MAX = 64 << 20                  # the index is read whole; a larger one is reported, never read in part
MAX_DERIVED = 64
# The media types this stage stores, each with the bound of its size: a source larger than it is refused before a byte of it is read
LIMITS = {"image/png": 32 << 20, "image/jpeg": 32 << 20, "image/webp": 32 << 20}
HEX64 = re.compile(r"[0-9a-f]{64}\Z")
RUN_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,79}\Z")
PATH_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,127}(/[A-Za-z0-9_][A-Za-z0-9._-]{0,127}){0,31}\Z")
POINTER_KEYS = ("schema", "kind", "path", "sha256", "size", "media_type", "production_record_sha256", "derived_from")
INDEX_KEYS = ("schema", "at", "sha256", "size", "media_type", "width", "height", "run", "production_record_sha256", "stored")
MEMBER_STORE = "not run: a member's run reads no store (the bytes are the lead's); the lead runs qargi artifact check on this pointer"


class Usage(Exception):
    pass


class Bad(Exception):
    """The bytes do not parse as their media type: the reason, one sentence."""


def esc(text):
    import packs_check as C
    return C.esc(text if isinstance(text, str) else str(text))


def say(text):
    sys.stderr.write("qargi: %s\n" % esc(text))


def member_run():
    import medium as M
    return M.member_run()


def lead_only(verb):
    """None in the lead's session; exit status 2 after the message in a member's run."""
    if member_run():
        say("artifact %s is the lead's: it reads or writes the lead's artifact store (STATE/artifacts), which a member's run never reads; report the file "
            "in your task output and the lead imports it" % verb)
        return 2
    return None


# ---------------------------------------------------------------------------------------------------------------------------- the formats

PNG_SIG = b"\x89PNG\r\n\x1a\n"
PNG_DEPTHS = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
JPEG_SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def parse_png(b):
    """(width, height) of a PNG: the signature, IHDR first (13 bytes, its fields valid), the CRC of every chunk, an IDAT, IEND last and nothing after it."""
    if not b.startswith(PNG_SIG):
        raise Bad("it has no PNG signature")
    off, dims, idat = 8, None, False
    while True:
        if off + 8 > len(b):
            raise Bad("it ends at byte %d inside a chunk header, before IEND" % off)
        n, typ = struct.unpack(">I", b[off:off + 4])[0], b[off + 4:off + 8]
        if not all(65 <= c <= 90 or 97 <= c <= 122 for c in typ):
            raise Bad("the chunk at byte %d has a type that is not four letters" % off)
        name = typ.decode("ascii")
        if n > 0x7FFFFFFF or off + 12 + n > len(b):
            raise Bad("the chunk %s at byte %d is cut off (its length goes past the end of the file)" % (name, off))
        data = b[off + 8:off + 8 + n]
        if zlib.crc32(typ + data) & 0xFFFFFFFF != struct.unpack(">I", b[off + 8 + n:off + 12 + n])[0]:
            raise Bad("the CRC of the chunk %s at byte %d does not match its bytes" % (name, off))
        if dims is None:
            if name != "IHDR" or n != 13:
                raise Bad("the first chunk is not IHDR of 13 bytes")
            w, h, depth, color, comp, filt, inter = struct.unpack(">IIBBBBB", data)
            if not (0 < w <= 0x7FFFFFFF and 0 < h <= 0x7FFFFFFF):
                raise Bad("IHDR gives a width or height of 0 or over 2^31-1")
            if depth not in PNG_DEPTHS.get(color, ()):
                raise Bad("IHDR gives a bit depth %d that colour type %d does not have" % (depth, color))
            if comp or filt or inter not in (0, 1):
                raise Bad("IHDR gives a compression, filter or interlace method PNG does not define")
            dims = (w, h)
        elif name == "IHDR":
            raise Bad("it has a second IHDR chunk")
        idat = idat or name == "IDAT"
        off += 12 + n
        if name == "IEND":
            break
    if not idat:
        raise Bad("it has no IDAT chunk")
    if off != len(b):
        raise Bad("%d bytes follow its IEND chunk" % (len(b) - off))
    return dims


def parse_jpeg(b):
    """(width, height) of a JPEG: SOI first, the segments in order with lengths inside the file, one SOF with a width and a height that are not 0 and
    components that fill it, before the first SOS, the scan data walked to its next marker, and EOI as the last two bytes."""
    if b[:2] != b"\xff\xd8":
        raise Bad("it does not start with the SOI marker")
    off, n, dims = 2, len(b), None
    while True:
        if off >= n or b[off] != 0xFF:
            raise Bad("there is no marker at byte %d (no EOI at the end)" % off)
        while off < n and b[off] == 0xFF:
            off += 1                              # fill bytes before a marker
        if off >= n:
            raise Bad("it ends inside a marker, with no EOI")
        m, at = b[off], off - 1
        off += 1
        if m == 0xD9:
            if dims is None:
                raise Bad("it reaches EOI with no SOF segment")
            if off != n:
                raise Bad("%d bytes follow its EOI marker" % (n - off))
            return dims
        if m == 0xD8 or m == 0x00:
            raise Bad("it has a stray marker FF%02X at byte %d" % (m, at))
        if m == 0x01 or 0xD0 <= m <= 0xD7:
            continue                              # TEM and RST carry no length
        if off + 2 > n:
            raise Bad("the length of the segment FF%02X at byte %d is cut off" % (m, at))
        seg_len = b[off] << 8 | b[off + 1]
        if seg_len < 2 or off + seg_len > n:
            raise Bad("the segment FF%02X at byte %d has a length that goes past the end of the file" % (m, at))
        seg = b[off + 2:off + seg_len]
        if m in JPEG_SOF:
            if dims is not None:
                raise Bad("it has a second SOF segment")
            if len(seg) < 6:
                raise Bad("its SOF segment is too short")
            height, width, comps = seg[1] << 8 | seg[2], seg[3] << 8 | seg[4], seg[5]
            if not width or not height:
                raise Bad("its SOF segment gives a width or height of 0")
            if not comps or len(seg) != 6 + 3 * comps:
                raise Bad("its SOF segment's component count does not match its length")
            dims = (width, height)
        off += seg_len
        if m == 0xDA:
            if dims is None:
                raise Bad("its scan (SOS) comes before any SOF segment")
            while True:                           # the entropy-coded data, to the next marker: FF00 is a stuffed byte, FFD0 to FFD7 a restart
                k = b.find(b"\xff", off)
                if k < 0 or k + 1 >= n:
                    raise Bad("its scan data runs to the end of the file, with no EOI")
                if b[k + 1] == 0x00 or 0xD0 <= b[k + 1] <= 0xD7:
                    off = k + 2
                    continue
                off = k
                break


def vp8_dims(data):
    if len(data) < 10:
        raise Bad("its VP8 chunk is too short")
    tag = data[0] | data[1] << 8 | data[2] << 16
    if tag & 1:
        raise Bad("its VP8 frame is not a key frame")
    if data[3:6] != b"\x9d\x01\x2a":
        raise Bad("its VP8 chunk has no start code")
    if (tag >> 5) > len(data) - 10:
        raise Bad("its VP8 first partition goes past its chunk")
    w, h = (data[6] | data[7] << 8) & 0x3FFF, (data[8] | data[9] << 8) & 0x3FFF
    if not w or not h:
        raise Bad("its VP8 frame gives a width or height of 0")
    return w, h


def vp8l_dims(data):
    if len(data) < 5 or data[0] != 0x2F:
        raise Bad("its VP8L chunk has no signature")
    bits = int.from_bytes(data[1:5], "little")
    if bits >> 29:
        raise Bad("its VP8L chunk gives a version that is not 0")
    return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1


def parse_webp(b):
    """(width, height) of a WebP: RIFF, a size that is the file's, WEBP, chunks that fill the file exactly, the first one VP8, VP8L or VP8X with its
    dimensions; an extended file (VP8X) holds an image (VP8 or VP8L of the canvas's size) or, when it says it is animated, an animation frame."""
    if len(b) < 12 or b[:4] != b"RIFF" or b[8:12] != b"WEBP":
        raise Bad("it has no RIFF header of form WEBP")
    if int.from_bytes(b[4:8], "little") + 8 != len(b):
        raise Bad("its RIFF size is not the size of the file")
    off, chunks = 12, []
    while off < len(b):
        if off + 8 > len(b):
            raise Bad("it ends at byte %d inside a chunk header" % off)
        fourcc, size = b[off:off + 4], int.from_bytes(b[off + 4:off + 8], "little")
        if off + 8 + size + (size & 1) > len(b):
            raise Bad("the chunk at byte %d goes past the end of the file" % off)
        chunks.append((fourcc, b[off + 8:off + 8 + size]))
        off += 8 + size + (size & 1)
    if not chunks:
        raise Bad("it holds no chunk")
    first, data = chunks[0]
    if first == b"VP8 ":
        return vp8_dims(data)
    if first == b"VP8L":
        return vp8l_dims(data)
    if first != b"VP8X":
        raise Bad("its first chunk is not VP8, VP8L or VP8X")
    if len(data) < 10:
        raise Bad("its VP8X chunk is too short")
    dims = (1 + int.from_bytes(data[4:7], "little"), 1 + int.from_bytes(data[7:10], "little"))
    if data[0] & 0x02:
        if not any(c == b"ANMF" for c, _ in chunks):
            raise Bad("it says it is animated and holds no animation frame")
        return dims
    images = [(c, d) for c, d in chunks[1:] if c in (b"VP8 ", b"VP8L")]
    if len(images) != 1:
        raise Bad("its extended format holds %s image chunk" % ("no" if not images else "more than one"))
    c, d = images[0]
    if (vp8_dims(d) if c == b"VP8 " else vp8l_dims(d)) != dims:
        raise Bad("its image is not the size of its VP8X canvas")
    return dims


PARSERS = {"image/png": parse_png, "image/jpeg": parse_jpeg, "image/webp": parse_webp}


# ---------------------------------------------------------------------------------------------------------------------------- reading by descriptor

def read_file(path, limit, what):
    """The bytes of the file PATH, read once by descriptor, or OSError with the reason. Each part of the path is opened from the one before (from / for
    an absolute path, else from the current directory) without following a link, so a symbolic link anywhere in it is refused; the file must be a
    regular file of one name, at most limit bytes, and the descriptor read must still be the entry lstat judged, unchanged by the read
    (lib/packs_manifest.py read_at). A pipe or a device is never opened."""
    import packs_manifest as PM
    parts = [x for x in path.split("/") if x not in ("", ".")]
    if not parts:
        raise OSError(0, "it names no file")
    dfd = os.open("/" if path.startswith("/") else ".", PM.DIR_FLAGS)
    try:
        for part in parts[:-1]:
            try:
                nfd = os.open(part, PM.DIR_FLAGS, dir_fd=dfd)
            except OSError as e:
                try:
                    link = stat.S_ISLNK(os.stat(part, dir_fd=dfd, follow_symlinks=False).st_mode)
                except OSError:
                    link = False
                raise OSError(0, "its path goes through %s, a symbolic link" % esc(part) if link else (e.strerror or str(e))) from None
            os.close(dfd)
            dfd = nfd
        return read_in(dfd, parts[-1], limit, what)
    finally:
        os.close(dfd)


def read_in(dfd, name, limit, what):
    """The bytes of the entry name of the open directory dfd (read_file's rules), or OSError with the reason; FileNotFoundError when there is none."""
    import packs_manifest as PM
    lst = os.stat(name, dir_fd=dfd, follow_symlinks=False)
    if stat.S_ISLNK(lst.st_mode):
        raise OSError(0, "%s is a symbolic link" % what)
    if not stat.S_ISREG(lst.st_mode):
        raise OSError(0, "%s is not a regular file" % what)
    if lst.st_size > limit:
        raise OSError(0, "%s is larger than %d bytes" % (what, limit))
    why, _, _, _, raw = PM.read_at(dfd, name, lst, limit=limit, one_link=True)
    if why:
        raise OSError(0, "%s %s" % (what, {"hard-link": "has a second name (a hard link)", "not-regular": "is not a regular file",
                                          "changed": "changed while it was read"}.get(why, "cannot be read")))
    return raw


# ---------------------------------------------------------------------------------------------------------------------------- the store

def store_dir():
    import paths
    return os.path.join(paths.state(), "artifacts")


def open_store(create):
    """A descriptor of STATE/artifacts, opened without following a link; with create, the directory and its parents up to the state are made with
    mode 700 first. None when it is not there and create is false; OSError when it cannot be made or opened, or a link stands in its place."""
    import history as H
    import packs_manifest as PM
    d = store_dir()
    if create:
        missing, p = [], d
        while not os.path.isdir(p) or os.path.islink(p):
            missing.append(p)
            if os.path.dirname(p) == p:
                break
            p = os.path.dirname(p)
        for x in reversed(missing):
            try:
                H.make_dir(x)
            except H.HistoryError as e:
                raise OSError(0, str(e))
    try:
        fd = os.open(d, PM.DIR_FLAGS)
    except FileNotFoundError:
        if create:
            raise
        return None
    except OSError as e:
        if e.errno == errno.ELOOP:
            raise OSError(0, "%s is a symbolic link" % d)
        raise
    if stat.S_IMODE(os.fstat(fd).st_mode) & 0o077:
        os.fchmod(fd, 0o700)
    return fd


def sub_dir(dfd, name, create):
    """The directory name below the open directory dfd, opened without following a link (made with mode 700 when create); None when it is missing."""
    import packs_manifest as PM
    try:
        return os.open(name, PM.DIR_FLAGS, dir_fd=dfd)
    except FileNotFoundError:
        if not create:
            return None
    try:
        os.mkdir(name, 0o700, dir_fd=dfd)
    except FileExistsError:
        pass
    return os.open(name, PM.DIR_FLAGS, dir_fd=dfd)


def object_name(digest):
    return ("sha256", digest[:2], digest[2:])


def open_shard(root, digest, create):
    """A descriptor of the directory that holds the object digest (sha256/AB below the store's descriptor root), or None when it is missing."""
    top = sub_dir(root, "sha256", create)
    if top is None:
        return None
    try:
        return sub_dir(top, digest[:2], create)
    finally:
        os.close(top)


def read_object(root, digest, limit):
    """The bytes of the object digest, by descriptor (one name, regular, at most limit bytes, unchanged by the read). FileNotFoundError when the store
    holds none, OSError with the reason when it cannot be read as one."""
    shard = open_shard(root, digest, False)
    try:
        if shard is None:
            raise FileNotFoundError
        return read_in(shard, digest[2:], limit, "the object")
    except FileNotFoundError:
        raise FileNotFoundError(0, "the store holds no object %s" % digest) from None
    finally:
        if shard is not None:
            os.close(shard)


def put_object(root, digest, data):
    """Keeps data, whose sha256 is digest, as the object digest: written to a temporary file of its directory (mode 400, fsynced) and linked into place in
    one step, which never replaces a file. 'new' when it was kept, 'present' when the store held it already; an object already there must be the
    same bytes (OSError otherwise, and it is left as it is)."""
    shard = open_shard(root, digest, True)
    try:
        name = digest[2:]
        try:
            os.stat(name, dir_fd=shard, follow_symlinks=False)
            there = True
        except FileNotFoundError:
            there = False
        if not there:
            tmp = ".tmp.%d.%s" % (os.getpid(), os.urandom(6).hex())
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=shard)
            try:
                try:
                    view = memoryview(data)
                    while view:
                        view = view[os.write(fd, view):]
                    os.fsync(fd)
                    os.fchmod(fd, 0o400)
                finally:
                    os.close(fd)
                try:
                    os.link(tmp, name, src_dir_fd=shard, dst_dir_fd=shard, follow_symlinks=False)
                except FileExistsError:
                    there = True                    # made beside this call: it is checked below as any object already there
            finally:
                os.unlink(tmp, dir_fd=shard)
            os.fsync(shard)
            if not there:
                return "new"
        have = read_in(shard, name, max(LIMITS.values()), "the object already in the store")
        if hashlib.sha256(have).hexdigest() != digest:
            raise OSError(0, "the store's object %s does not hash to its name; it is left as it is, and nothing was imported (qargi artifact show %s)"
                          % (digest, digest))
        return "present"
    finally:
        os.close(shard)


# ---------------------------------------------------------------------------------------------------------------------------- the index

class Damaged(Exception):
    """The index holds a line that is not a row the import writes: [(line number, the reason)]. A damaged index is reported, never read in part."""

    def __init__(self, lines):
        Exception.__init__(self, "line %d %s" % lines[0])
        self.lines = lines

    def text(self):
        more = len(self.lines) - 1
        return "line %d %s%s" % (self.lines[0][0], self.lines[0][1], " (and %d more line%s)" % (more, "" if more == 1 else "s") if more else "")


def hex_or_null(v):
    return v is None or (isinstance(v, str) and bool(HEX64.match(v)))


def row_problem(raw):
    """None when the line raw (bytes) is a row the import could have written, else the reason."""
    try:
        row = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return "is not one JSON object"
    if not isinstance(row, dict) or tuple(sorted(row)) != tuple(sorted(INDEX_KEYS)):
        return "does not hold exactly the fields of an import"
    ints = all(isinstance(row[k], int) and not isinstance(row[k], bool) and row[k] > 0 for k in ("size", "width", "height"))
    if not (row["schema"] == 1 and isinstance(row["at"], str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", row["at"]) and HEX64.match(str(row["sha256"]))
            and ints and row["media_type"] in LIMITS and row["size"] <= LIMITS[row["media_type"]] and hex_or_null(row["production_record_sha256"])
            and (row["run"] is None or (isinstance(row["run"], str) and RUN_RE.match(row["run"]))) and row["stored"] in ("new", "present")):
        return "has a field of the wrong form"
    return None


def parse_index(data):
    rows, bad = [], []
    for n, raw in enumerate(data.split(b"\n"), 1):
        if not raw.strip():
            continue
        why = row_problem(raw)
        if why:
            bad.append((n, why))
        else:
            rows.append(json.loads(raw.decode("utf-8")))
    if bad:
        raise Damaged(bad)
    return rows


def read_index(root):
    """The rows of the index, in file order; no file is no row. Damaged when a line is not a row; OSError when it cannot be read."""
    try:
        raw = read_in(root, INDEX, INDEX_MAX, "the index")
    except FileNotFoundError:
        return []
    return parse_index(raw)


# ---------------------------------------------------------------------------------------------------------------------------- the verbs

def take(args, flags, switches=()):
    """(positional words, {flag: value}, {switch}) of args; a flag given twice, a missing value or an unknown option is Usage."""
    words, vals, on = [], {}, set()
    i = 0
    while i < len(args):
        a = args[i]
        if a in flags:
            if a in vals or i + 1 >= len(args):
                raise Usage("%s %s" % (a, "is given twice" if a in vals else "needs a value"))
            vals[a] = args[i + 1]
            i += 2
            continue
        if a in switches:
            if a in on:
                raise Usage("%s is given twice" % a)
            on.add(a)
        elif a.startswith("-") and a != "-":
            raise Usage("unknown option %s" % a)
        else:
            words.append(a)
        i += 1
    return words, vals, on


def keep(data, mtype, run=None, prod=None):
    """Import the bytes DATA of media type MTYPE into the store, as `import` does once it has read a file (and as `qargi render fetch` does with the
    bytes the render gate checked): they must parse as MTYPE (Bad otherwise) within its bound, then, under the index's lock, a damaged index takes
    nothing (Damaged), the object is kept (put_object) and one row is appended to the index, fsynced. Returns (new or present, the sha256, width,
    height); OSError when the store refuses them."""
    import fcntl
    import history as H
    if mtype not in LIMITS or len(data) > LIMITS[mtype]:
        raise Bad("it is not a media type the store keeps, or is larger than its bound")
    width, height = PARSERS[mtype](data)
    digest = hashlib.sha256(data).hexdigest()       # the bytes parsed are the bytes kept: one buffer, hashed and written
    root = open_store(True)
    try:
        fd = os.open(INDEX, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=root)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            os.fchmod(fd, 0o600)
            parse_index(H.read_all(fd))             # a damaged index gets nothing, and no object is stored beside it
            stored = put_object(root, digest, data)
            row = {"schema": 1, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "sha256": digest, "size": len(data), "media_type": mtype,
                   "width": width, "height": height, "run": run, "production_record_sha256": prod, "stored": stored}
            H.write_all(fd, json.dumps(row, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n")
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        os.close(root)
    return stored, digest, width, height


def cmd_import(args):
    usage ="usage: qargi artifact import FILE --media-type T [--from-run RUN] [--production-record SHA256]"
    words, vals, _ = take(args, ("--media-type", "--from-run", "--production-record"))
    if len(words) != 1 or "--media-type" not in vals:
        raise Usage(usage)
    rc = lead_only("import")
    if rc is not None:
        return rc
    src, mtype = words[0], vals["--media-type"]
    if mtype not in LIMITS:
        raise Usage("artifact import: --media-type is one of %s" % ", ".join(sorted(LIMITS)))
    run = vals.get("--from-run")
    if run is not None:
        run = os.path.basename(run.rstrip("/")) or run
        if not RUN_RE.match(run):
            raise Usage("artifact import: --from-run names a run (its id, qargi.XXXXXX, or its directory)")
    prod = vals.get("--production-record")
    if prod is not None and not HEX64.match(prod):
        raise Usage("artifact import: --production-record is the sha256 of the production record, 64 lower case hex digits")
    try:
        data = read_file(src, LIMITS[mtype], "the file")
    except OSError as e:
        say("artifact import: %s cannot be imported (%s); nothing was stored" % (src, e.strerror or e))
        return 1
    try:
        stored, digest, width, height = keep(data, mtype, run, prod)
    except Bad as e:
        say("artifact import: %s does not parse as %s (%s); nothing was stored" % (src, mtype, e))
        return 1
    except Damaged as e:
        say("artifact import: the index of the store (%s) is damaged at %s; nothing was stored" % (os.path.join(store_dir(), INDEX), e.text()))
        return 1
    except OSError as e:
        say("artifact import: the store %s: %s" % (store_dir(), e.strerror or e))
        return 1
    print("%s sha256 %s (%d bytes, %s %dx%d)" % ("stored" if stored == "new" else "present", digest, len(data), mtype, width, height))
    print("pointer: {\"schema\": 1, \"kind\": \"%s\", \"path\": PATH, \"sha256\": \"%s\", \"size\": %d, \"media_type\": \"%s\", "
          "\"production_record_sha256\": %s, \"derived_from\": []} in PATH%s" % (POINTER_KIND, digest, len(data), mtype, json.dumps(prod), POINTER_SUFFIX))
    return 0


def pointer_findings(raw):
    """(pointer or None, [findings]) of the bytes of a pointer file: its registry file (lib/kinds/qargi-artifact-pointer.json), then what the shape
    cannot say (exactly its fields, a size within its media type's bound, derived_from unique and never its own digest). A finding names a field and a
    rule, never a value of the file."""
    import jsonkind as K
    found = K.validate(K.registry_path(POINTER_KIND), raw)
    if found:
        return None, [{"where": f[1], "text": "breaks the form of %s (%s)" % (POINTER_KIND, f[0])} for f in found[:20]]
    doc = json.loads(raw.decode("utf-8"))
    out = []
    extra = sorted(k for k in doc if k not in POINTER_KEYS)
    if extra:
        out.append({"where": "$", "text": "holds %d field%s a pointer does not have" % (len(extra), "" if len(extra) == 1 else "s")})
    if not 0 < doc["size"] <= LIMITS[doc["media_type"]]:
        out.append({"where": "$.size", "text": "is not from 1 to the bound of its media type (%d bytes)" % LIMITS[doc["media_type"]]})
    d = doc["derived_from"]
    if len(set(d)) != len(d) or doc["sha256"] in d or len(d) > MAX_DERIVED:
        out.append({"where": "$.derived_from", "text": "names a digest twice, its own digest, or more than %d" % MAX_DERIVED})
    return (None if out else doc), out


def own_clone():
    """The real path of the clone of the member's run (RUN/clone), found from the current directory or from QARGI_MEMBER_RUN when it names the run;
    None when neither says. A run directory holds the files ability and refs.before (the rule of lib/marshal_refs.py in_member_run)."""
    cands = [os.getcwd()]
    env = os.environ.get("QARGI_MEMBER_RUN", "")
    if env.startswith("/"):
        cands.append(env)
    for c in cands:
        p = os.path.realpath(c)
        while p and p != os.path.dirname(p):
            if os.path.isfile(os.path.join(p, "ability")) and os.path.isfile(os.path.join(p, "refs.before")):
                return os.path.join(p, "clone")
            p = os.path.dirname(p)
    return None


def inside(path, base):
    return path == base or path.startswith(base.rstrip("/") + "/")


def medium_of(name):
    """(medium.json of the approved, valid medium NAME, read from a private copy, None) or (None, an exit status after the message)."""
    import shutil
    import tempfile
    import medium as M
    import packs_check as C
    import refusal
    verb = "artifact check"
    p = M.pack_of(verb, name)
    if p is None:
        return None, 1
    work = tempfile.mkdtemp(prefix="qargi-artifact.")
    try:
        copy = os.path.join(work, "pack")
        bad = M.copy_pack(p, copy)
        if bad:
            return None, M.refuse_invalid(verb, name, bad)
        want, have = C.approved_of(copy), C.content_hash(copy)
        if not want or want != have:
            return None, refusal.refuse("medium-unapproved", [("verb", verb), ("name", name), ("approval", "drift" if want else "unapproved")])
        found, pack = M.lint(copy, name)
        if found:
            return None, M.refuse_invalid(verb, name, found[0])
        m = pack["medium"]
        m["_content"] = have
        return m, None
    finally:
        shutil.rmtree(work, ignore_errors=True)


def row(name, result, findings=(), where=None):
    return {"name": name, "result": result, "findings": [{"where": where or name, "text": t} if isinstance(t, str) else t for t in findings]}


def cmd_check(args):
    usage = "usage: qargi artifact check POINTER_FILE [--medium NAME] [--json]"
    words, vals, on = take(args, ("--medium",), ("--json",))
    if len(words) != 1:
        raise Usage(usage)
    as_json, pfile, mname = "--json" in on, words[0], vals.get("--medium")
    member = member_run()
    if member:
        clone = own_clone()
        full = os.path.join(os.getcwd(), pfile) if not pfile.startswith("/") else pfile
        if clone is None or not inside(os.path.normpath(full), clone):
            say("artifact check: in a member's run the pointer is a file of the run's own clone (%s); nothing was read" % (clone or "the run cannot be found"))
            return 2
    try:
        raw = read_file(pfile, POINTER_MAX, "the pointer file")
    except OSError as e:
        say("artifact check: the pointer file %s cannot be read (%s)" % (pfile, e.strerror or e))
        return 1
    medium = None
    if mname is not None:
        medium, rc = medium_of(mname)
        if rc is not None:
            return rc
    ptr, found = pointer_findings(raw)
    rows = [row("pointer", "fail" if found else "pass", found)]
    width = height = None
    if ptr is None:
        rows += [row(n, "not-run", ["not run: the pointer file is not a pointer"]) for n in ("name", "store", "size", "format")]
    else:
        want = os.path.basename(ptr["path"]) + POINTER_SUFFIX
        rows.append(row("name", "pass" if os.path.basename(pfile) == want else "fail",
                        [] if os.path.basename(pfile) == want else ["the pointer of %s is the file %s beside it" % (esc(ptr["path"]), esc(want))], "the pointer file"))
        if member:
            rows += [row(n, "not-run", [MEMBER_STORE], "the store") for n in ("store", "size", "format")]
        else:
            data, why = None, None
            root = None
            try:
                root = open_store(False)
                if root is None:
                    raise FileNotFoundError(0, "there is no store (%s)" % store_dir())
                data = read_object(root, ptr["sha256"], LIMITS[ptr["media_type"]])
            except OSError as e:
                why = e.strerror or str(e)
            finally:
                if root is not None:
                    os.close(root)
            if data is None:
                rows.append(row("store", "fail", [why], "the store"))
                rows += [row(n, "not-run", ["not run: the store holds no object of this digest that can be read"], "the store") for n in ("size", "format")]
            else:
                have = hashlib.sha256(data).hexdigest()
                rows.append(row("store", "pass" if have == ptr["sha256"] else "fail",
                                [] if have == ptr["sha256"] else ["the object named %s hashes to %s: its bytes changed in the store" % (ptr["sha256"], have)], "the store"))
                rows.append(row("size", "pass" if len(data) == ptr["size"] else "fail",
                                [] if len(data) == ptr["size"] else ["the object has %d bytes, the pointer says %d" % (len(data), ptr["size"])], "the store"))
                try:
                    width, height = PARSERS[ptr["media_type"]](data)
                    rows.append(row("format", "pass"))
                except Bad as e:
                    rows.append(row("format", "fail", ["the object does not parse as %s: %s" % (ptr["media_type"], e)], "the store"))
    if medium is not None:
        if ptr is None:
            rows.append(row("media-type", "not-run", ["not run: the pointer file is not a pointer"], "the pointer"))
        else:
            out_types = medium["produce"].get("output_media_types") or []      # the types of what the medium renders, not media_types (the spec's)
            ok = ptr["media_type"] in out_types
            why = ("the medium %s renders %s, not %s" % (medium["name"], ", ".join(out_types), ptr["media_type"]) if out_types else
                   "the medium %s renders no binary items: it names no produce.output_media_types" % medium["name"])
            rows.append(row("media-type", "pass" if ok else "fail", [] if ok else [why], "$.media_type"))
        bounds = (medium.get("generator_needs") or {}).get("constraints") or {}
        if bounds:
            if width is None:
                rows.append(row("dimensions", "not-run", [MEMBER_STORE if member and ptr else "not run: the object's format was not read"], "the store"))
            else:
                bad = ["%s %d is outside %d to %d" % (k, v, bounds[k]["min"], bounds[k]["max"]) for k, v in (("width", width), ("height", height))
                       if k in bounds and not bounds[k]["min"] <= v <= bounds[k]["max"]]
                rows.append(row("dimensions", "fail" if bad else "pass", bad, "the store"))
    checked = not member and all(r["result"] == "pass" for r in rows)
    form_ok = all(r["result"] in ("pass",) or (member and r["findings"] and r["findings"][0]["text"] == MEMBER_STORE) for r in rows)
    doc = {"schema": 1, "kind": CHECK_KIND,
           "pointer": {"path": pfile, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)},
           "item": None if ptr is None else {k: ptr[k] for k in ("path", "sha256", "size", "media_type", "production_record_sha256", "derived_from")},
           "medium": None if medium is None else {"name": medium["name"], "version": medium["version"], "content": medium["_content"]},
           "reads_store": not member, "checks": rows, "width": width, "height": height, "checked": checked, "judged": False, "accepted": False}
    rc = 0 if checked or (member and form_ok) else 1
    if as_json:
        import jsonkind as K
        text = json.dumps(doc, indent=1, ensure_ascii=False)
        bad = K.validate(K.registry_path(CHECK_KIND), text)
        if bad:
            say("artifact check: the document breaks its registry file at %s %s; it is not printed" % (bad[0][0], bad[0][1]))
            return 70
        sys.stdout.write(text + "\n")
        return rc
    print(esc("pointer %s sha256 %s (%d bytes)" % (pfile, doc["pointer"]["sha256"], len(raw))))
    if ptr is not None:
        print(esc("item %s: sha256 %s, %d bytes, %s" % (ptr["path"], ptr["sha256"], ptr["size"], ptr["media_type"])))
    if medium is not None:
        print(esc("medium %s %s (content %s, approved)" % (medium["name"], medium["version"], medium["_content"])))
    for r in rows:
        extra = "  %dx%d" % (width, height) if r["name"] == "format" and r["result"] == "pass" else ""
        print("%-12s %s%s" % (r["name"], r["result"], extra))
        for f in r["findings"]:
            print(esc("  %s: %s" % (f["where"], f["text"])))
    if member:
        state = ("not checked (a member's run reads no store: the pointer's form and name %s, and the lead runs qargi artifact check on it)"
                 % ("are checked" if form_ok else "are not"))
    else:
        failed = sum(1 for r in rows if r["result"] != "pass")
        state = "checked" if checked else "not checked (%d of %d checks did not pass)" % (failed, len(rows))
    print("state: %s; judged: no; accepted: no" % state)
    return rc


def digest_arg(verb, args):
    if len(args) != 1 or not HEX64.match(args[0]):
        raise Usage("usage: qargi artifact %s DIGEST (the sha256 of the object, 64 lower case hex digits)" % verb)
    return args[0]


def cmd_show(args):
    digest = digest_arg("show", args)
    rc = lead_only("show")
    if rc is not None:
        return rc
    root = None
    try:
        root = open_store(False)
        rows = [r for r in read_index(root) if r["sha256"] == digest] if root is not None else []
        data, why = None, None
        if root is not None:
            try:
                data = read_object(root, digest, max(LIMITS.values()))
            except FileNotFoundError:
                why = "missing"
            except OSError as e:
                why = e.strerror or str(e)
    except Damaged as e:
        say("artifact show: the index of the store (%s) is damaged at %s" % (os.path.join(store_dir(), INDEX), e.text()))
        return 1
    except OSError as e:
        say("artifact show: the store %s cannot be read (%s)" % (store_dir(), e.strerror or e))
        return 1
    finally:
        if root is not None:
            os.close(root)
    if not rows and data is None:
        say("artifact show: the store holds no artifact %s (qargi artifact list)" % digest)
        return 1
    print("artifact sha256 %s" % digest)
    print("object: %s" % os.path.join(store_dir(), *object_name(digest)))
    ok = data is not None and hashlib.sha256(data).hexdigest() == digest
    if data is None:
        print(esc("store: not checked (the object %s)" % ("is missing" if why == "missing" else "cannot be read: %s" % why)))
    else:
        mtype = rows[0]["media_type"] if rows else None
        dims = ""
        if mtype:
            try:
                dims = ", %dx%d" % PARSERS[mtype](data)
            except Bad as e:
                dims = ", not %s (%s)" % (mtype, e)
        print("size: %d bytes%s%s" % (len(data), ", media type %s (from the index)" % mtype if mtype else ", no line of the index", dims))
        print("store: %s" % ("checked (the object hashes to its name)" if ok else "not checked (the object hashes to %s: its bytes changed)" % hashlib.sha256(data).hexdigest()))
    print("imports (the index, oldest first):" if rows else "imports: none in the index")
    for r in rows:
        print("  %s  %-7s run %s  production record %s" % (r["at"], r["stored"], r["run"] or "none", r["production_record_sha256"] or "none"))
    return 0 if ok else 1


def cmd_list(args):
    if args:
        raise Usage("usage: qargi artifact list")
    rc = lead_only("list")
    if rc is not None:
        return rc
    root = None
    try:
        root = open_store(False)
        rows = read_index(root) if root is not None else []
        first, count = {}, {}
        for r in rows:
            first.setdefault(r["sha256"], r)
            count[r["sha256"]] = count.get(r["sha256"], 0) + 1
        present = {}
        for d in first:
            shard = open_shard(root, d, False)
            try:
                present[d] = shard is not None and stat.S_ISREG(os.stat(d[2:], dir_fd=shard, follow_symlinks=False).st_mode)
            except OSError:
                present[d] = False
            finally:
                if shard is not None:
                    os.close(shard)
    except Damaged as e:
        say("artifact list: the index of the store (%s) is damaged at %s" % (os.path.join(store_dir(), INDEX), e.text()))
        return 1
    except OSError as e:
        say("artifact list: the store %s cannot be read (%s)" % (store_dir(), e.strerror or e))
        return 1
    finally:
        if root is not None:
            os.close(root)
    if not first:
        print("no artifacts in the store (qargi artifact import FILE --media-type T adds one)")
        return 0
    for d, r in first.items():
        print("%s %10d %-10s %11s %s %3d import%s run %s%s" % (d, r["size"], r["media_type"], "%dx%d" % (r["width"], r["height"]), r["at"], count[d],
                                                            " " if count[d] == 1 else "s", r["run"] or "none", "" if present[d] else "  MISSING"))
    return 0


VERBS = {"import": cmd_import, "check": cmd_check, "show": cmd_show, "list": cmd_list}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if not argv or argv[0] not in VERBS:
        sys.stderr.write("usage: qargi artifact import FILE --media-type T [--from-run RUN] [--production-record SHA256] | check POINTER_FILE [--medium NAME] [--json] "
                         "| show DIGEST | list\n")
        return 2
    try:
        return VERBS[argv[0]](argv[1:])
    except Usage as e:
        sys.stderr.write("qargi: %s\n" % e)
        return 2


if __name__ == "__main__":
    sys.exit(main())
