# The artifact store

A medium's binary items, the images of a picture book for example, never go into git or into a patch. Each item gets a small text **pointer**, a JSON file in the project's repository that goes through the patch chain unchanged: `review check`, `review apply`, a feature and a release see a few lines of text, as for any other file. The bytes the pointer names live in the lead's **artifact store**, `STATE/artifacts`, found by their SHA-256. This page describes the store, the pointer and the three verbs: `qargi artifact import`, `qargi artifact check`, and `show` and `list`. It belongs to [Media and medium packs](media.md).

The store is not a run directory. `qargi local clean` removes a run, its saved output and its attempt state, and never touches the store, so an item you keep outlives the run that made it.

- [The store](#the-store)
- [Importing a file](#importing-a-file)
- [The pointer](#the-pointer)
- [Checking a pointer](#checking-a-pointer)
- [Members and the lead](#members-and-the-lead)
- [show and list](#show-and-list)
- [What this stage does not do](#what-this-stage-does-not-do)

## The store

| Path | What it holds | Mode |
|---|---|---|
| `STATE/artifacts/` | the store | 700 |
| `STATE/artifacts/sha256/AB/` | the objects whose SHA-256 starts with the two hex digits `AB` | 700 |
| `STATE/artifacts/sha256/AB/REST` | one object: the bytes, named by the other 62 hex digits of their SHA-256 | 400 |
| `STATE/artifacts/index.jsonl` | one line per import, append-only | 600 |

Only `qargi artifact import` writes the store. An object is written once: a file of the store is never replaced, and no verb deletes one in this stage. The store belongs to the machine's state, so an item does not travel to another host with the shared records.

## Importing a file

`qargi artifact import FILE --media-type T [--from-run RUN] [--production-record SHA256]` is the lead's. `T` is `image/png`, `image/jpeg` or `image/webp`, each with a size bound of 32 MiB.

1. FILE is read once, by descriptor. Each part of its path is opened from the one before without following a link, so a symbolic link anywhere in the path is refused. The file must be a regular file with one name: a FIFO, a device and a file with a second name (a hard link) are refused before a byte is read, and so is a file over the bound of its media type. The descriptor must still be the entry that `lstat` judged, and its `fstat` after the read must equal the one before it.
2. The bytes read are parsed as their media type, with the checks of [Checking a pointer](#checking-a-pointer). Bytes that do not parse are refused, and nothing is stored.
3. The SHA-256 of those same bytes names the object. The bytes are written to a temporary file in the object's directory, fsynced, set to mode 400 and linked into place in one step, which never replaces a file.
4. An object that is already there is read again and must hash to its name: the import says `present` and writes nothing over it. An object that no longer hashes to its name is left as it is, and the import fails with nothing recorded.
5. Every import, a `present` one too, appends one line to the index: the time, the SHA-256, the size, the media type, the width and height, the run (`--from-run`: its id, or the name of its directory), the production record's SHA-256 (`--production-record`, or null) and `new` or `present`. The line is one write on a descriptor opened with `O_APPEND`, under an flock on the index, and fsynced. The import holds that flock from its check of the index to the write of its line. An index with a line that the import would not have written is damaged: the import refuses it, stores nothing, and `show` and `list` report it with no partial listing.

The import prints `stored` or `present` with the SHA-256, the size, the media type and the dimensions, then the fields of the pointer to commit. Exit 0, 1 when the file or the store refuses it, 2 on a usage error or in a member's run. The run named by `--from-run` is recorded as given: qargi does not check that the file came from it.

## The pointer

A pointer is a JSON document of the kind `qargi-artifact-pointer` (`qargi help json qargi-artifact-pointer`):

```json
{"schema": 1, "kind": "qargi-artifact-pointer", "path": "images/page-1.png",
 "sha256": "…64 hex digits…", "size": 48213, "media_type": "image/png",
 "production_record_sha256": null, "derived_from": []}
```

| Field | What it says |
|---|---|
| `path` | where the item belongs in the repository, relative to its root: printable ASCII names joined by `/`, none starting with a dot |
| `sha256` | the SHA-256 of the item's bytes, the name of its object in the store |
| `size` | the item's size in bytes, from 1 to the bound of its media type |
| `media_type` | `image/png`, `image/jpeg` or `image/webp` |
| `production_record_sha256` | the SHA-256 of the record of how the item was made, or null (a later stage writes production records) |
| `derived_from` | the SHA-256 of each item this one was made from, at most 64, none twice and never its own |

The pointer file is the item's path with `.pointer.json` added: the pointer of `images/page-1.png` is `images/page-1.png.pointer.json`. The binary itself stays out of the repository. A pointer holds exactly these fields; one with any other field is refused.

## Checking a pointer

`qargi artifact check POINTER_FILE [--medium NAME] [--json]` reads the pointer file as import reads a file (at most 64 KiB) and runs its checks in order:

| Check | Passes when |
|---|---|
| `pointer` | the file is a pointer: the form of the kind, exactly its fields, a size within its media type's bound, `derived_from` without repeats or its own digest |
| `name` | the file is named after its item: the base name of `path` with `.pointer.json` added |
| `store` | the store has an object of that SHA-256, a regular file of one name, and its bytes hash to it |
| `size` | the object's size is the pointer's |
| `format` | the bytes parse as the media type, and the width and height are reported |
| `media-type` | with `--medium`: the media types the medium renders (`produce.output_media_types`) include the pointer's; a medium that renders nothing fails it |
| `dimensions` | with `--medium`, when the medium declares bounds: the width and height are within them |

The formats are read with Python's standard library alone:

- **PNG**: the signature; `IHDR` first, 13 bytes, a width and height from 1 to 2^31-1, a bit depth its colour type has, compression and filter 0 and interlace 0 or 1; the CRC of every chunk; at least one `IDAT`; `IEND` last, with nothing after it.
- **JPEG**: `SOI` first; every segment with a length inside the file; one `SOF` before the first scan, with a width and height that are not 0 and components that fill it; each scan walked to its next marker, with stuffed bytes and restart markers skipped; `EOI` as the last two bytes.
- **WebP**: `RIFF` with the size of the file and the form `WEBP`; chunks that fill the file exactly; a first chunk `VP8` (a key frame with its start code), `VP8L` (its signature and version 0) or `VP8X`, which gives the dimensions. A `VP8X` file holds one image chunk of the canvas's size, or an animation frame when it says it is animated.

A medium declares its bounds in `generator_needs.constraints` of `medium.json` (mode `render` only): `width` and `height`, each `{"min": N, "max": M}` in pixels, from 1 to 65535 and min at most max. With `--medium` the medium must be approved, as for `qargi medium check`; a medium that is not is refused with `medium-unapproved` or `medium-invalid`.

The output ends with one line: `state: checked` when every check passed, else `state: not checked`, then `judged: no` and `accepted: no`. These three states are separate (see [The three states](media.md#the-three-states)), and the word a lead's re-run of a code check earns is not used for an artifact. `--json` prints the kind `qargi-artifact-check` ([JSON output](../reference/json-output.md#an-artifact-pointer-and-its-check)). Exit 0 when checked, 1 when not, or when the pointer file or the medium cannot be read, 2 on a usage error. The check writes nothing.

## Members and the lead

A member never reads or writes the store. The guard refuses a member's write into `STATE/artifacts` as it refuses a write into the history. It refuses a read below it as it refuses a read of the judge state (`media/judge`): a direct read of the index or an object, a search or a recursive copy that starts at the store or at a directory above it while the store is there, and the Read and Grep tools. `ls`, `stat` and `test` of the store stay allowed. `qargi artifact import`, `show` and `list` are refused to a member by the guard and by the verbs themselves (exit 2).

`qargi artifact check` is open to a member, with two limits. In a member's run it reads only a pointer file of the run's own clone (exit 2 for any other file), and it never reads the store: `store`, `size`, `format` and `dimensions` are `not-run`, `reads_store` is false and the state is `not checked`. The exit status is 0 when the pointer's form and name pass (and its media type, with `--medium`), so a member can use the check as its DONE for the pointers it writes.

The member's pass says only that the pointer is well formed. The lead decides the rest. After the bytes are imported, from the run's output or from a render on the lead's side (a later stage), the lead runs `qargi artifact check` on the pointer in its own session, from a checkout outside any run: at verify, or on the applied tree after `review apply`. That check reads the store and decides `checked`. A coordinator may run `qargi artifact check`, and not the other verbs.

On a runtime whose hook does not run the guard (a Codex member), the member is held by its sandbox, which confines its writes and not its reads; the verbs still refuse `import`, `show` and `list` in a member's run.

## show and list

`qargi artifact show DIGEST` (the full SHA-256) reads the object by descriptor and hashes it again. It prints its path, size, media type (from the index), width and height, `store: checked` when it hashes to its name, and the index lines that name it, oldest first. Exit 0 when the object is there and hashes to its name, and 1 when it is missing, changed or unknown.

`qargi artifact list` prints one line per object the index names, in the order of its first import: the SHA-256, the size, the media type, the width and height, the time of the first import, the number of imports, the run, and `MISSING` when the object is gone from the store. It reads the index and the directory entries and hashes nothing: use `show` or `check` for that.

Both are the lead's and write nothing.

## What this stage does not do

- **No retention and no deletion.** Nothing removes an object or a line of the index. A retention verb, and the policies that tell an accepted item from an abandoned candidate, are a later stage. Until then the store only grows.
- **No render.** Nothing here calls a generator or spends: a file is imported from a run's output or from anywhere the lead names.
- **No acceptance.** An object is checked or not checked; acceptance by your token over the hashes is a later stage.
- **No export, import or signing of the store.** The store is per machine, and the production record and its signature are later stages.
- **Images only.** The media types are PNG, JPEG and WebP; audio comes with the voice stage.
