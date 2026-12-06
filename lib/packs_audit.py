#!/usr/bin/env python3
"""Which skills would a session of the project's provider, opened in the project's checkout, load, and who vouches for each?

qargi manages the skills of its library and renders them for a project, but a session loads more than that: the skills in the
checkout's project skills directory, in the render, and in the user's skills directory. Where those are, and how the provider's own
configuration hides a skill, come from the skills resource of its definition (resources.skills in lib/providers/NAME.json, read
through lib/provider.py); nothing here names a provider. The exclusion forms are
read-only: qargi never writes a provider's configuration.

  settings-key   a map in a settings file (pointer, off value), the file being one of resources.settings.files by scope
  config-list    a list of entries in one configuration file; an entry hides the skill its match names when it holds the off fields
  deny-list      a list of skill names in one configuration file
  none, adapter  nothing is read (adapter: its read-exclusion verb is not called yet); the section says so
Files are JSON or TOML (TOML needs Python 3.11); a YAML file is noted as unreadable. A provider without a project skills directory,
or without verified skills support, is refused with exit status 3; one without a user skills directory or a way to hide a skill is
audited without those and the section says so.
This audit lists every skill with exactly one state:

  qargi       a library pack with approved content and the same content hash, or a skill under the qargi install's skills/
  accepted    the owner accepted this name with this content (accepted.json)
  drifted     the owner accepted this name, but the content changed since (a finding)
  excluded    switched off in one of the provider's settings files, as its layout says (hidden from the session, never a finding)
  unmanaged   anything else

Content is compared with strict_hash(), not with the shell's content_hash (the hash the library's approvals and the renders record,
which sees regular files only and drops the top-level .pack.json): strict_hash covers symbolic links (path and target), the
executable bit of a file, empty directories and every .pack.json but the library pack's own record (the top-level one, skipped when
the library pack is hashed). The rule is the same everywhere: the top-level .pack.json of a library pack is qargi's record and no part
of the skill (import ignores one in its source and does not copy it); a .pack.json deeper in the tree is skill content that counts in every hash and
fails the review. A skill that differs in any of those is not the library pack, and an acceptance covers exactly this
content. The library's approval itself is still the shell's: lib.approved == lib.hash says the pack was not edited since it was approved.

Called by packs.sh, which holds the facts only the shell knows (the library) in an inputs file:
  {project, provider, state, home, checkout, accepted, skills:[{name, where[], shown, real, hash, lib:{hash,approved}|null}]}
  (`scan` finds the skill directories and hashes them with strict_hash, `report` and `target` judge them; lib.hash and lib.approved
  are the shell's content hash of the library pack and the one recorded when it was approved.)

  packs_audit.py scan   INPUTS OUT                     write the visible skill directories as JSON
  packs_audit.py report INPUTS                         print the section; exit 1 when a skill is drifted
  packs_audit.py target INPUTS NAME SCOPE OUT          the skill `skill accept` would record (refuses other states); writes it to OUT
  packs_audit.py acceptance FILE SCOPE PROJECT NAME    print one stored acceptance as JSON, or exit 1
  packs_audit.py store accept|unaccept FILE SCOPE PROJECT NAME [HASH PATH APPROVED AT]   the only writer of accepted.json

The checkout inventory (`packs check PROJECT` prints it, `--json` as the kind qargi-checkout-inventory) observes every place
resources.checkout of each local runtime of the project lists (its own and models.extra_runtimes.local), read from the runtime's
definition alone: it does not ask whether a skills claim is verified, so it reports while a render would be refused, and a place a
runtime reads only under a trust condition is observed whether or not that condition holds (the row carries the condition as data).
A place that is a directory is listed one entry deep; each entry, or the file at a place, is one row with one ownership:

  tracked     the repository tracks it (or something below it): the repository's own, never moved
  managed     a record of qargi's names it: an exact anchored line of the repository's exclude file (git rev-parse --git-path
              info/exclude; escapes undone, no pattern), a link into qargi's state or configuration directory (a render, a member
              copy), the copy manifest of a linked place (PLACE.qargi-copy.json), a member file of the agents registry, a path an
              install record of the checkout lists
  accepted    an acceptance of accepted.json names its path, or (a skills place) its name and strict content hash
  unmanaged   anything else: reported only
A link whose target lies outside the checkout is reported with its target and not followed (nothing below it is listed or read); a
link inside the checkout is followed, and what lies through it is never archived. The inventory reads only.

The archive (`packs check PROJECT --archive-unmanaged`) plans the untracked, unmanaged paths that are reached through no link and can
be read; its token covers the project, the checkout and each path with its content (strict_hash for a directory, the bytes and the
executable bit of a file, the target of a link). Applied with that token and the owner's words, it moves each path to
STATE/backups/checkout/PROJECT/STAMP/files/PATH (a rename, or a copy that is checked before the original is removed when the state
lies on another file system: nothing is deleted) and records the move, the token and the words in STAMP/archive.json, written
before the first move and after each one. A path that changed since the plan, a member run and a missing word refuse before anything moves.

  packs_audit.py inventory INPUTS [--json]            print the inventory (INPUTS: {project, checkout, state[, conf, runtimes]}); exit 0
  packs_audit.py archive-plan INPUTS TOKENFILE        print the archive plan; write its token to TOKENFILE (empty: nothing to archive)
  packs_audit.py archive-apply INPUTS TOKEN WORDS     re-plan, refuse unless TOKEN is still its token, then move and record

An acceptance belongs to a resource (skills) and a provider (the project's): the record says so ({sha256, path, approved, at,
resource, provider}). It is stored under NAME; when that slot holds another provider's acceptance (a user acceptance reaches every
project, and projects differ in provider), under "resource/provider/NAME". A record that lacks its resource or its provider is
nobody's: it accepts nothing (the skill shows as not accepted, `acceptance` and `unaccept` say so), and is left as it is.

Settings files are only ever read. accepted.json is written atomically (temporary file, then rename): a new one mode 600, a rewrite
with the owner, group, mode and access ACL of the file it replaces (or refused before anything is replaced). `store` refuses in a
member run (a directory `qargi local prepare` made, at or above the working directory) and writes only <conf>/packs/accepted.json,
the configuration directory being the environment's (paths.conf(), as the shell's DA_CONF): another FILE is refused.
"""
import errno
import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import install_record  # noqa: E402  (read: the paths an install wrote in a project directory)
import marshal_refs  # noqa: E402  (in_member_run)
import paths  # noqa: E402
import packs_render  # noqa: E402  (render_dir)
import provider  # noqa: E402
import refusal  # noqa: E402

NAME_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*')   # used with fullmatch: a `$` would let a trailing newline through
PLACES = ("checkout", "render", "user")
CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")


def clean(s):
    """s without control characters: names and paths come from the checkout, the render and the home directory."""
    return CTRL_RE.sub("", s) if isinstance(s, str) else str(s)


def say(text=""):
    """print text with the control characters removed from every line (the newlines between lines stay)."""
    print("\n".join(clean(line) for line in text.split("\n")))


def q(s):
    """A word safe to paste into a shell: control characters out, then quoted."""
    return shlex.quote(clean(s))


def die(msg):
    print("qargi: " + clean(msg), file=sys.stderr)
    sys.exit(1)


def load(path):
    with open(path) as fh:
        return json.load(fh)


WOULD = "audit the skills a session would load"


def layout(inp):
    """The provider's layout (with ~ expanded for inp["home"]); exit 3 unless it can serve an audit."""
    project = inp.get("project")
    context = provider.render_context(project, inp["provider"]) if project else False
    provider.require_skills(inp["provider"], WOULD, project=project, render=context)
    provider.require(inp["provider"], "project_skills_dir", WOULD, project=project, render=context)
    return provider.layout(inp["provider"], home=inp.get("home") or None, project=project, render=context)


def expand(path, inp):
    """path with a leading ~ meaning the home directory of the inputs (default $HOME), as provider.layout() does."""
    home = inp.get("home") or os.path.expanduser("~")
    if isinstance(path, str) and (path == "~" or path.startswith("~/")):
        return home.rstrip("/") + path[1:]
    return path


def resources(inp):
    """The resources of the provider's local definition (its first surface when it has no local one), after the checks of layout()."""
    layout(inp)
    surfaces = provider.surfaces_of(inp["provider"])
    project = inp.get("project")
    res = provider.composed(inp["provider"], "local" if "local" in surfaces else surfaces[0], project,
                            render=provider.render_context(project, inp["provider"]) if project else False).get("resources")
    return res if isinstance(res, dict) else {}


def skills_resource(inp):
    sk = resources(inp).get("skills")
    return sk if isinstance(sk, dict) else {}


def places(inp):
    """[(label, directory)] of the three places a session would load skills from."""
    sk = skills_resource(inp)
    out = []
    co = inp.get("checkout") or ""
    if co and os.path.isabs(co) and os.path.isdir(co):
        out.append(("checkout", os.path.join(co, sk["project_dir"])))
    out.append(("render", os.path.join(packs_render.render_dir(inp["state"], inp["project"], inp["provider"]), sk["project_dir"])))
    if inp.get("home") and sk.get("user_dir"):
        out.append(("user", expand(sk["user_dir"], inp)))
    return out


def strict_hash(path, skip_record=False):
    """The strict content hash of the directory path (16 hex digits), or "" when something in it cannot be read. One line per entry,
    sorted by path and encoded as JSON (so no name can fake another line): a symbolic link as its target (it is never followed), a
    regular file as its sha256 and whether any executable bit is set, an empty directory as itself, anything else (a socket, a
    device) by its type. The mode bits other than the executable one, owners and times are not part of it. skip_record leaves out
    the top-level .pack.json: the library pack's record of its own approval, which is not part of the skill."""
    h = hashlib.sha256()

    def add(*rec):
        h.update((json.dumps(rec, ensure_ascii=True) + "\n").encode())

    def walk(d, rel):
        names = sorted(os.listdir(d))
        if not names and rel:
            add("D", rel)
        for n in names:
            r = rel + "/" + n if rel else n
            if skip_record and r == ".pack.json":
                continue
            full = os.path.join(d, n)
            st = os.lstat(full)
            if stat.S_ISLNK(st.st_mode):
                add("L", r, os.readlink(full))
            elif stat.S_ISDIR(st.st_mode):
                walk(full, r)
            elif stat.S_ISREG(st.st_mode):
                f = hashlib.sha256()
                with open(full, "rb") as fh:
                    for chunk in iter(lambda: fh.read(65536), b""):
                        f.update(chunk)
                add("F", r, bool(st.st_mode & 0o111), f.hexdigest())
            else:
                add("O", r, stat.S_IFMT(st.st_mode))

    try:
        walk(path, "")
    except OSError:
        return ""
    return h.hexdigest()[:16]


def library_hash(name, conf=None):
    """strict_hash of the library pack of that name (without its record), or None when the library has no such directory."""
    d = os.path.join(conf or paths.conf(), "packs", "skills", name)
    if not os.path.isdir(d) or os.path.islink(d):
        return None
    return strict_hash(d, skip_record=True)


def scan(inp):
    """The skill directories (a directory with SKILL.md, symbolic links to directories followed) of the three places. The same
    directory reached twice (the checkout's link to the render) is one entry that names both places."""
    found = {}
    for label, d in places(inp):
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            p = os.path.join(d, n)
            if os.path.isdir(p) and os.path.isfile(os.path.join(p, "SKILL.md")):
                real = os.path.realpath(p)
                e = found.setdefault((n, real), {"name": n, "where": [], "shown": p, "real": real})
                if label not in e["where"]:
                    e["where"].append(label)
    for e in found.values():
        e["hash"] = strict_hash(e["real"])
    return [found[k] for k in sorted(found)]


def shipped_roots():
    """The skills/ directories of the qargi install: the one this script runs from, and the one install.sh recorded."""
    roots = [os.path.realpath(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills"))]
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import paths
        t = paths.installed_tool_root()
        if t:
            roots.append(os.path.join(t, "skills"))
    except Exception:
        pass
    return roots


def under(path, root):
    root = os.path.realpath(root)
    return path == root or path.startswith(root + os.sep)


MISSING = object()
NO_WAY = "note: provider %s has no way to switch a skill off in a settings file: no skill is reported as excluded"


def exclusion(inp):
    """The skills resource's exclusion description (a dict with a form), or None when there is none or its form is none."""
    ex = skills_resource(inp).get("exclusion")
    return ex if isinstance(ex, dict) and ex.get("form") not in (None, "none") else None


def segments(pointer):
    """The reference tokens of a JSON pointer ("" is the whole document)."""
    if not isinstance(pointer, str) or (pointer and not pointer.startswith("/")):
        raise ValueError("'%s' is not a JSON pointer" % pointer)
    return [t.replace("~1", "/").replace("~0", "~") for t in pointer.split("/")[1:]] if pointer else []


def at(data, pointer):
    """The value a JSON pointer names in a parsed document, or MISSING when a key on the way is absent. Only objects are walked."""
    cur, segs = data, segments(pointer)
    for i, s in enumerate(segs):
        if not isinstance(cur, dict):
            raise ValueError("not an object" if i == 0 else "%s is not an object" % "/".join(segs[:i]))
        if s not in cur:
            return MISSING
        cur = cur[s]
    return cur


def read_doc(path, fmt):
    """The parsed configuration file: json, or toml (Python 3.11). OSError / ValueError for what cannot be read."""
    if fmt == "toml":
        try:
            import tomllib
        except ImportError:
            raise ValueError("toml files need Python 3.11 or later") from None
        with open(path, "rb") as fh:
            return tomllib.load(fh)
    if fmt == "json":
        return load(path)
    raise ValueError("%s files cannot be read here (an adapter would)" % fmt)


def match_regex(template):
    """The pattern of a config-list match value: the text with {name} standing for the skill name."""
    return re.compile("".join("(?P<name>.+)" if part == "{name}" else re.escape(part) for part in re.split(r"(\{name\})", template)))


def entry_name(item, match, off):
    """The skill name a config-list entry hides, or None: the entry holds every off field, and its fields match (a value with
    {name} in it gives the name)."""
    if not isinstance(item, dict) or not isinstance(off, dict) or not off:
        return None
    if any(k not in item or item[k] != v for k, v in off.items()):
        return None
    name = None
    for k, t in (match or {}).items():
        v = item.get(k)
        if not isinstance(v, str) or not isinstance(t, str):
            return None
        m = match_regex(t).fullmatch(v)
        if m is None:
            return None
        if "name" in m.groupdict():
            name = m.group("name")
    return name


def hidden_in(ex, data, label):
    """The skill names one parsed file hides under the exclusion ex (ValueError when the part of the file is not what the form needs)."""
    v = at(data, ex["pointer"])
    if v is MISSING:
        return []
    if ex["form"] == "settings-key":
        if not isinstance(v, dict):
            raise ValueError("%s is not an object" % label)
        return [k for k, x in v.items() if x == ex["off"]]
    if not isinstance(v, list):
        raise ValueError("%s is not a list" % label)
    if ex["form"] == "deny-list":
        return [x for x in v if isinstance(x, str)]
    return [n for n in (entry_name(i, ex.get("match"), ex.get("off")) for i in v) if n]


def listed_files(inp, ex):
    """[(scope, path as the definition has it, format)] of the files the exclusion reads, in the order it lists them. A form with one
    file has no scope of its own: it is the user's when its path is the home directory's or absolute, else the project's."""
    if ex["form"] != "settings-key":
        return [("user" if ex["file"].startswith("~/") or os.path.isabs(ex["file"]) else "project", ex["file"], ex["format"])]
    return [(f.get("scope"), f.get("path"), f.get("format") or "json") for sc in ex["files"]
            for f in (resources(inp).get("settings") or {}).get("files") or [] if isinstance(f, dict) and f.get("scope") == sc]


def exclusion_files(inp, ex):
    """The same, with the paths made absolute: a path is the home directory's (~/), absolute, or relative to the checkout; one
    relative with no checkout is left out."""
    co = inp.get("checkout") or ""
    out = []
    for scope, path, fmt in listed_files(inp, ex):
        path = expand(path, inp)
        if os.path.isabs(path):
            out.append((scope, path, fmt))
        elif co and os.path.isabs(co):
            out.append((scope, os.path.join(co, path), fmt))
    return out


def read_settings(inp):
    """({skill name: configuration file that switches it off}, [notes]). The files, the pointer and the off value are the exclusion
    of the provider's skills resource (read only). Missing files are fine; unreadable or malformed ones are noted."""
    ex = exclusion(inp)
    if ex is None:
        return {}, [NO_WAY % inp["provider"]]
    if ex["form"] == "adapter":
        return {}, ["note: provider %s reads which skills are off with its adapter (read-exclusion), which qargi does not call yet: no skill is reported as excluded" % inp["provider"]]
    if not listed_files(inp, ex):
        return {}, [NO_WAY % inp["provider"]]
    files, off, notes = exclusion_files(inp, ex), {}, []
    label = "/".join(segments(ex["pointer"])) or "the file"
    for _, f, fmt in files:
        if not os.path.lexists(f):
            continue
        try:
            names = hidden_in(ex, read_doc(f, fmt), label)
        except Exception as e:      # not only OSError and ValueError: a file nested too deeply for the parser is a RecursionError, and it is an audit, not a crash
            why = e.strerror if isinstance(e, OSError) and e.strerror else (str(e).split("\n")[0] or type(e).__name__)
            notes.append("note: cannot read %s (%s): the skills it hides are unknown" % (f, why))
            continue
        for k in names:
            off.setdefault(k, f)
    return off, notes


def read_accepted(path):
    """(the acceptances as {"user": {}, "projects": {}}, [notes]); a file that cannot be read accepts nothing."""
    empty = {"user": {}, "projects": {}}
    if not path or not os.path.lexists(path):
        return empty, []
    try:
        d = load(path)
        if not isinstance(d, dict) or not isinstance(d.get("user", {}), dict) or not isinstance(d.get("projects", {}), dict):
            raise ValueError("unexpected shape")
        return {"user": d.get("user", {}), "projects": d.get("projects", {})}, []
    except (OSError, ValueError) as e:
        return empty, ["note: cannot read %s (%s): nothing is treated as accepted" % (path, str(e).split("\n")[0])]


RESOURCE = "skills"


def acceptance_key(table, resource, prov, name):
    """The key of the acceptance of this resource item for this provider in a table, or None. A record is stored under the name,
    or under "resource/provider/name" when another provider's record holds the name. A record counts only when it names this
    resource and this provider: one that lacks either is nobody's."""
    k = "%s/%s/%s" % (resource, prov, name)
    if isinstance(table.get(k), dict) and table[k].get("resource") == resource and table[k].get("provider") == prov:
        return k
    r = table.get(name)
    if not isinstance(r, dict):
        return None
    if prov is None or (r.get("resource") == resource and r.get("provider") == prov):
        return name
    return None


def recorded(acc, project, name, prov, resource=RESOURCE):
    """[(scope, record)] of the acceptances of name that reach project, whose provider is prov."""
    out = []
    p = acc["projects"].get(project)
    for scope, table in (("project", p if isinstance(p, dict) else {}), ("user", acc["user"])):
        k = acceptance_key(table, resource, prov, name)
        r = table.get(k) if k is not None else None
        if isinstance(r, dict) and isinstance(r.get("sha256"), str) and r["sha256"]:
            out.append((scope, r))
    return out


def states(inp):
    """(skills with a state, notes). Each skill: the scanned entry plus state, detail."""
    off, notes = read_settings(inp)
    if not skills_resource(inp).get("user_dir"):
        notes.append("note: provider %s has no user skills directory: user-level skills are not listed" % inp["provider"])
    acc, n2 = read_accepted(inp.get("accepted"))
    notes += n2
    roots = shipped_roots()
    out = []
    for e in inp.get("skills", []):
        e = dict(e)
        h, lib, n = e.get("hash") or "", e.get("lib"), e["name"]
        recs = recorded(acc, inp["project"], n, inp["provider"])
        if h and lib and lib.get("approved") and lib["approved"] == lib.get("hash") and library_hash(n) == h:
            e["state"], e["detail"] = "qargi", "library pack"
        elif any(under(e["real"], r) for r in roots):
            e["state"], e["detail"] = "qargi", "shipped with qargi"
        elif n in off:
            e["state"], e["detail"] = "excluded", "off in " + off[n]
        elif h and any(r["sha256"] == h for _, r in recs):
            e["state"], e["detail"] = "accepted", "accepted for " + next(s for s, r in recs if r["sha256"] == h)
        elif recs:
            e["state"], e["detail"] = "drifted", "accepted as %s, content changed" % recs[0][1]["sha256"][:12]
        else:
            e["state"], e["detail"] = "unmanaged", ""
        out.append(e)
    return out, notes


LEGEND = {"qargi": "managed by qargi", "accepted": "you accepted this content", "drifted": "accepted, but the content changed (a finding)",
          "excluded": "hidden by {key}", "unmanaged": "not managed or accepted by anyone"}


def offers(inp, e):
    """The commands that would deal with a skill, as text to paste: every name and path quoted. A name that is not a pack name gets
    none ("skipped: unusual name"): it could not be imported or accepted by name, and its text is the repository's, not ours."""
    p, n = inp["project"], e["name"]
    secondary = inp.get("requested_target") and inp["provider"] != provider.provider_of_project(p, surface="local")
    target = " --target " + q(inp["requested_target"]) if secondary and inp.get("requested_target") else ""
    if e["state"] not in ("drifted", "unmanaged"):
        return []
    if not NAME_RE.fullmatch(n):
        return ["    skipped: unusual name (no command is offered for it)"]
    if e["state"] == "drifted":
        return ["    review it, then accept the new content: qargi skill accept %s %s%s%s" % (q(p), q(n), "" if "checkout" in e["where"] else " --user", target)]
    out = []
    if "checkout" in e["where"]:
        lib = e.get("lib")
        if lib is None:
            out += ["    to keep it in the library: qargi skill import %s" % q(e["shown"]),
                    "                               qargi skill link %s --scope project --project %s" % (q(n), q(p))]
        else:
            out += ["    a library pack of this name has other content or is not approved: qargi skill show %s" % q(n)]
        out += ["    or accept it as it is:      qargi skill accept %s %s%s" % (q(p), q(n), target)]
    else:
        out += ["    to accept it as it is: qargi skill accept %s %s --user%s" % (q(p), q(n), target)]
    return out + hide_offer(inp, e)


def nested(pointer, value):
    """The document that holds value at the JSON pointer."""
    for seg in reversed(segments(pointer)):
        value = {seg: value}
    return value


def hide_text(ex, name, fmt):
    """What the person adds to the file to switch the skill off, as text: the JSON document itself for a settings-key in a JSON file,
    otherwise words naming the pointer and the entry."""
    if ex["form"] == "settings-key":
        if fmt == "json":
            return json.dumps(nested(ex["pointer"], {name: ex["off"]}))
        return "set %s to %s" % ("/".join(segments(ex["pointer"]) + [name]), json.dumps(ex["off"]))
    if ex["form"] == "deny-list":
        entry = json.dumps(name)
    else:
        entry = {k: t.replace("{name}", name) if isinstance(t, str) else t for k, t in (ex.get("match") or {}).items()}
        entry = json.dumps(dict(entry, **(ex.get("off") or {})))
    return "add %s to the list at %s" % (entry, ex["pointer"])


def hide_offer(inp, e):
    """The line the person adds to a configuration file to switch the skill off, as text only (qargi never writes one): the form, the
    pointer and the off value are the provider's exclusion. For a settings-key the file is the unshared one of the checkout for a
    checkout skill and the user's for a user skill; a form with one file offers that file (for a user skill only when it is the
    user's). Nothing for a provider that cannot hide a skill."""
    ex = exclusion(inp)
    if ex is None or ex["form"] == "adapter":
        return []
    files = exclusion_files(inp, ex)
    for scope in (("project-local", "project", "user") if "checkout" in e["where"] else ("user",)):
        for sc, path, fmt in files:
            if sc == scope:
                return ["    to hide it instead:         %s in %s" % (hide_text(ex, e["name"], fmt), clean(path))]
    return []


def cmd_report(inp):
    sk, notes = states(inp)
    say("skills a session would load:")
    if not sk:
        say("  (none)")
    for e in sk:
        extra = ["+".join(e["where"]), (e.get("hash") or "unreadable")[:12]] + ([e["detail"]] if e["detail"] else [])
        say("  %-9s %s  (%s)" % (e["state"], clean(e["name"]), clean(", ".join(extra))))
        for o in offers(inp, e):
            say(o)
    for n in notes:
        say("  " + clean(n))
    present = [s for s in LEGEND if any(e["state"] == s for e in sk)]
    if present:
        ex = exclusion(inp)
        key = "/".join(segments(ex["pointer"])) if ex and ex.get("pointer") else "the provider's settings"
        say("  legend: " + "; ".join("%s: %s" % (s, LEGEND[s].replace("{key}", key)) for s in present))
    sys.exit(1 if any(e["state"] == "drifted" for e in sk) else 0)


def cmd_target(inp, name, scope, outfile):
    if not NAME_RE.fullmatch(name):
        die("not a skill name: " + name)
    sk, _ = states(inp)
    ents = [e for e in sk if e["name"] == name]
    if not ents:
        target = layout(inp)["render_target"]
        die("no skill named %s is visible to a session in %s%s" % (name, inp["project"], " (qargi packs check --target %s %s lists them)" % (target, inp["project"]) if target else ""))
    cand = [e for e in ents if e["state"] in ("unmanaged", "drifted")]
    if not cand:
        e = ents[0]
        hint = {"qargi": "it is managed by qargi already", "excluded": "it is hidden (%s), so a session does not load it" % e["detail"],
                "accepted": "it is accepted already (qargi skill unaccept %s %s%s first, to change the scope)" %
                (inp["project"], name, " --target " + inp["requested_target"] if inp.get("requested_target") else "")}[e["state"]]
        die("%s is %s: %s; nothing to accept" % (name, e["state"], hint))
    kept = [e for e in ents if e["state"] not in ("qargi", "excluded")]
    if len({e.get("hash") for e in kept}) > 1:
        die("%s is visible with different content in %s: an acceptance covers one name and one content; remove or rename the others first" %
            (name, ", ".join(sorted({" ".join(e["where"]) + " " + e["shown"] for e in kept}))))
    e = cand[0]
    if not e.get("hash"):
        die("cannot read the content of %s" % e["shown"])
    t = {"name": name, "hash": e["hash"], "path": e["shown"], "real": e["real"], "where": e["where"], "state": e["state"], "scope": scope}
    t["render_binding"] = {"project": inp["project"], **packs_render.binding(inp)}
    say("accept plan for %s: skill %s (%s, content %s)" % (clean(inp["project"]), name, e["state"], e["hash"]))
    say("  at:    %s" % clean(e["shown"]))
    say("  runtime: %s; target: %s" % (inp["provider"], layout(inp)["render_target"]))
    say("  scope: %s" % ("every project (--user)" if scope == "user" else "project " + inp["project"]))
    if e["state"] == "drifted":
        say("  %s" % clean(e["detail"]))
    say("  accepting records this name and content so that qargi stops reporting it; qargi does not manage the skill, and a later change drifts.")
    with open(outfile, "w") as fh:
        json.dump(t, fh)


def table(data, scope, project, create):
    if scope == "user":
        return data.setdefault("user", {}) if create else data.get("user", {})
    p = data.setdefault("projects", {}) if create else data.get("projects", {})
    return p.setdefault(project, {}) if create else p.get(project, {})


def read_for_write(path):
    if not os.path.lexists(path):
        return {"user": {}, "projects": {}}
    try:
        d = load(path)
    except (OSError, ValueError) as e:
        die("%s cannot be read (%s); fix or remove it first. Nothing was changed" % (path, str(e).split("\n")[0]))
    if not isinstance(d, dict) or not isinstance(d.get("user", {}), dict) or not isinstance(d.get("projects", {}), dict):
        die("%s has an unexpected shape; fix or remove it first. Nothing was changed" % path)
    return d


def write_atomic(path, data):
    """accepted.json whole, through the checked writer of the packs scripts (packs_render.write_whole); a failed write leaves it as it was. It is
    never a fresh file on purpose: a rewrite keeps the owner, group, mode and extended attributes (the access ACL among them) of the file it
    replaces, as a write in place would, or is refused before anything is replaced (keep); a new file is mode 600."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        packs_render.write_whole(path, json.dumps(data, indent=2, sort_keys=True) + "\n", None if os.path.exists(path) else 0o600)
    except OSError as e:
        die("cannot write %s: %s; it is unchanged" % (path, e.strerror or e))


def project_runtime(project, required, target=None):
    """The project's local runtime (what its acceptances belong to). None when it has none and that is not required: an acceptance can
    still be read and removed then."""
    if target:
        return provider.render_runtime(project, target, qualify=required)
    try:
        return provider.provider_of_project(project, paths.conf(), "local")
    except provider.ProviderError:
        if required:
            raise
        return None


def cmd_acceptance(path, scope, project, name, target=None):
    t = table(read_for_write(path), scope, project, False)
    prov = project_runtime(project, False, target)
    k = acceptance_key(t, RESOURCE, prov, name)
    r = t.get(k) if k is not None else None
    if not isinstance(r, dict):
        die("%s is not accepted %s" % (name, "for every project (--user)" if scope == "user" else "for project " + project))
    # the text fields are printed by the shell in the unaccept plan: no control character (a newline would forge a line of the plan)
    # Bind the raw provider-owned record and its exact slot/scope before sanitizing displayed fields. This is plan metadata,
    # never a new acceptance schema, and does not depend on current capability, layout or extension qualification.
    binding = {"project": project, "scope": scope, "runtime": prov, "target": target, "slot": k, "record": r}
    digest = hashlib.sha256(json.dumps(binding, sort_keys=True).encode()).hexdigest()
    print(json.dumps({k: clean(v) if k in ("path", "approved", "at") else v for k, v in r.items()} | {"record_binding": digest}))


def cmd_store(verb, path, scope, project, name, rest, target=None):
    if not NAME_RE.fullmatch(name):
        die("not a skill name: " + name)
    if marshal_refs.in_member_run():
        die("skill %s is not available in a member run: only the lead's session records which skills are accepted; nothing was changed" % verb)
    mine = os.path.join(os.path.abspath(paths.conf()), "packs", "accepted.json")
    if os.path.abspath(path) != mine:
        die("the acceptances are written to %s only, not to %s; nothing was changed" % (mine, path))
    data = read_for_write(path)
    if verb == "accept":
        h, p, approved, at = (rest + ["", "", "", ""])[:4]
        if not h:
            die("internal error: no content hash to record")
        prov = project_runtime(project, True, target)
        t = table(data, scope, project, True)
        slot = "%s/%s/%s" % (RESOURCE, prov, name)
        if not (isinstance(t.get(name), dict) and acceptance_key(t, RESOURCE, prov, name) != name):
            t.pop(slot, None)                        # unless another provider's acceptance holds the name, it goes under the name
            slot = name
        t[slot] = {"sha256": h, "path": p, "approved": approved, "at": at, "resource": RESOURCE, "provider": prov}
    else:
        t = table(data, scope, project, False)
        k = acceptance_key(t, RESOURCE, project_runtime(project, False, target), name)
        if k is None:
            die("%s is not accepted %s" % (name, "for every project (--user)" if scope == "user" else "for project " + project))
        del t[k]
        if scope != "user" and not t:
            data["projects"].pop(project, None)
    write_atomic(path, data)


# ---- the checkout inventory and the archive of unmanaged files ------------------------------------------------------------------------

PROJECT_RE = re.compile(r"[a-z][a-z0-9]{0,23}")      # with fullmatch: the project names of qargi-checkout-inventory
INVENTORY_KIND = "qargi-checkout-inventory"
OWNERSHIP_LEGEND = (("tracked", "the repository's own"),
                    ("managed", "a record of qargi's names it"),
                    ("accepted", "an acceptance names it"),
                    ("unmanaged", "no record of qargi's and no exclude line names it (reported only)"))
GIT_ENV_DROP = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
                "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT")
ARCHIVE_VERB = "packs check"
ARCHIVE_SCHEMA = 1


def esc(s):
    """A path from the checkout, printable: each control character (C0, DEL, C1) and each byte that is not UTF-8 (a name the file system
    gave with surrogateescape) as \\xNN, so that two paths never print alike and printing never fails."""
    def one(c):
        o = ord(c)
        if o < 0x20 or 0x7f <= o <= 0x9f:
            return "\\x%02x" % o
        if 0xdc80 <= o <= 0xdcff:
            return "\\x%02x" % (o - 0xdc00)
        return c
    return "".join(one(c) for c in str(s))


def git_out(base, *args):
    """(exit status, stdout bytes) of a git command in base: no repository override from the environment, pathspecs taken literally,
    no file system monitor. Never raises (no git: status 127)."""
    env = {k: v for k, v in os.environ.items() if k not in GIT_ENV_DROP and not k.startswith("GIT_CONFIG_KEY_") and not k.startswith("GIT_CONFIG_VALUE_")}
    try:
        r = subprocess.run(["git", "--literal-pathspecs", "-c", "core.fsmonitor=false", "-C", base] + list(args),
                           capture_output=True, env=env, stdin=subprocess.DEVNULL)
    except OSError:
        return 127, b""
    return r.returncode, r.stdout


def inside(path, root):
    """path (absolute, as the file system resolves it) is root or below it."""
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def unescape_exclude(line):
    """The path an exclude line names exactly, or None for a line that is a pattern, a comment, a negation or not anchored. The trailing
    blanks git drops are dropped, a backslash takes the next character as it is, and an unescaped * ? [ makes the line a pattern. One
    trailing / (a directory) is allowed."""
    if not line.startswith("/"):
        return None
    end = len(line)
    while end > 0 and line[end - 1] == " " and not (end >= 2 and line[end - 2] == "\\"):
        end -= 1
    out, i = [], 0
    while i < end:
        c = line[i]
        if c == "\\":
            if i + 1 >= end:
                return None
            out.append(line[i + 1])
            i += 2
            continue
        if c in "*?[":
            return None
        out.append(c)
        i += 1
    p = "".join(out)[1:]
    if p.endswith("/"):
        p = p[:-1]
    if not p or p.startswith("/") or "//" in p:
        return None
    return p


class Owners:
    """The records of who owns a file in the checkout, read once: what git tracks, the exact lines of the exclude file, the acceptances,
    the member files of the agents registry, the paths of the install records of this checkout, the state and configuration directories
    a link of qargi's points into. A record that cannot be read is a note, and owns nothing."""

    def __init__(self, inp, co):
        self.co, self.real = co, os.path.realpath(co)
        self.project = inp["project"]
        self.notes = []
        self.qargi_dirs = [(os.path.realpath(d), what) for d, what in ((inp.get("state") or paths.state(), "state"),
                                                                       (inp.get("conf") or paths.conf(), "configuration")) if d]
        self.git = git_out(co, "rev-parse", "--is-inside-work-tree")[0] == 0
        self.tracked_known = True
        self.tracked, self.tracked_dirs, self.excluded = set(), set(), set()
        if self.git:
            self._git_records()
        elif self._git_entry(co):                 # a repository git cannot open (a broken HEAD, another owner, an unreadable .git): unknown
            self.tracked_known = False
            self.notes.append("note: %s is in a git repository that git cannot read: nothing is reported as tracked" % esc(co))
        else:
            self.notes.append("note: %s is not a git work tree: nothing in it is tracked or named by an exclude line" % esc(co))
        conf = inp.get("conf") or paths.conf()
        self.acc, n = read_accepted(inp.get("accepted") or os.path.join(conf, "packs", "accepted.json"))
        self.notes += n
        bases = {self.real, os.path.normpath(co)}
        repo = self._repo_path(conf)
        if repo:
            bases |= {repo, os.path.realpath(repo)}
        self.agents = self._agents(conf, bases)
        self.installed = self._installed(conf, bases)

    @staticmethod
    def _git_entry(co):
        """True when the checkout or a directory above it holds a .git entry (of any type): there is a repository, readable or not."""
        cur = os.path.abspath(co)
        while True:
            if os.path.lexists(os.path.join(cur, ".git")):
                return True
            up = os.path.dirname(cur)
            if up == cur:
                return False
            cur = up

    def _git_records(self):
        rc, out = git_out(self.co, "ls-files", "-z")
        self.tracked_known = rc == 0            # the archive refuses to plan or move while what the repository tracks is not known
        if rc != 0:
            self.notes.append("note: git ls-files failed in %s: nothing is reported as tracked" % esc(self.co))
        self.tracked = {p.decode("utf-8", "surrogateescape") for p in out.split(b"\0") if p}
        for p in self.tracked:
            parts = p.split("/")
            for i in range(1, len(parts)):
                self.tracked_dirs.add("/".join(parts[:i]))
        rc, out = git_out(self.co, "rev-parse", "--git-path", "info/exclude")
        ex = out.decode("utf-8", "surrogateescape").strip() if rc == 0 else ""
        if not ex:
            return
        ex = ex if os.path.isabs(ex) else os.path.join(self.co, ex)
        self.exclude_file = ex
        try:
            with open(ex, encoding="utf-8", errors="surrogateescape") as fh:
                for line in fh.read().split("\n"):
                    p = unescape_exclude(line[:-1] if line.endswith("\r") else line)
                    if p:
                        self.excluded.add(p)
        except FileNotFoundError:
            pass
        except OSError as e:
            self.notes.append("note: cannot read %s (%s): no exclude line counts" % (esc(ex), e.strerror or e))

    def _repo_path(self, conf):
        try:
            a = load(os.path.join(conf, "projects", self.project + ".json"))
            rp = a["repo"]["path"]
        except (OSError, ValueError, KeyError, TypeError):
            return None
        if not isinstance(rp, str) or not rp:
            return None
        rp = os.path.expanduser(rp) if rp.startswith("~") else rp
        return os.path.normpath(rp) if os.path.isabs(rp) else None

    def _rel(self, p, bases):
        """p relative to the one base it lies below (the checkout, as written or resolved, or the project's repository), or None."""
        if not isinstance(p, str) or not os.path.isabs(p):
            return None
        p = os.path.normpath(p)
        for b in bases:
            if p != b and inside(p, b):
                return os.path.relpath(p, b)
        return None

    def _agents(self, conf, bases):
        f = os.path.join(conf, "agents.json")
        if not os.path.lexists(f):
            return set()
        try:
            members = load(f).get("projects", {}).get(self.project, {})
            files = [r.get("file") for r in members.values() if isinstance(r, dict)]
        except (OSError, ValueError, AttributeError) as e:
            self.notes.append("note: cannot read %s (%s): no member file counts as managed" % (esc(f), str(e).split("\n")[0]))
            return set()
        return {r for r in (self._rel(x, bases) for x in files) if r}

    def _installed(self, conf, bases):
        d = os.path.join(conf, "install.d")
        try:
            names = sorted(n for n in os.listdir(d) if n.startswith("project-") and n.endswith(".manifest"))
        except OSError:
            return set()
        out = set()
        for n in names:
            try:
                m = install_record.read(os.path.join(d, n))
            except install_record.Refused as e:
                self.notes.append("note: the install record %s is not used (%s)" % (esc(n), str(e).split(";")[0]))
                continue
            proj = m.header.get("project")
            if not isinstance(proj, str) or not ({proj, os.path.realpath(proj)} & bases):
                continue
            out |= {r for r in (self._rel(p, {proj}) for k, p, _ in m.lines if k in ("L", "C", "f", "d")) if r}
        return out

    def is_tracked(self, rel):
        return rel in self.tracked or rel in self.tracked_dirs

    def copied(self, place, name):
        """True when the copy manifest of the place (PLACE.qargi-copy.json, written by the link engine) lists name."""
        f = os.path.join(self.co, place + ".qargi-copy.json")
        try:
            st = os.lstat(f)
            if not stat.S_ISREG(st.st_mode):
                return False
            m = load(f)
            return m.get("schema") == 1 and isinstance(m.get("entries"), dict) and name in m["entries"]
        except (OSError, ValueError, AttributeError):
            return False

    def link_into_qargi(self, target):
        for d, what in self.qargi_dirs:
            if inside(target, d):
                return "a link into qargi's %s directory" % what
        return None

    def accepted(self, row, full):
        """The acceptance that names the path, or (a skills place) its name with this content, as words; or None."""
        p = self.acc["projects"].get(self.project)
        tables = (p if isinstance(p, dict) else {}, self.acc["user"])
        if any(isinstance(r, dict) and r.get("path") == full for t in tables for r in t.values()):
            return "an acceptance names its path"
        if row["type"] == "skills" and row["form"] == "directory" and row["place_parent"]:
            name = os.path.basename(row["path"])
            recs = recorded(self.acc, self.project, name, row["runtime"])
            if recs:
                h = strict_hash(full)
                if h and any(r["sha256"] == h for _, r in recs):
                    return "an acceptance names it with this content"
        return None

    def classify(self, row):
        """Fill row["ownership"] and row["evidence"] (None for a place that holds nothing)."""
        rel = row["path"]
        if rel is None:
            row["ownership"], row["evidence"] = None, None
            return
        full = os.path.join(self.co, rel)
        if self.is_tracked(rel):
            row["ownership"], row["evidence"] = "tracked", "git tracks it" if rel in self.tracked else "git tracks a file below it"
            return
        why = None
        if rel in self.excluded:
            why = "an exact line of the exclude file names it"
        elif row["form"] == "link" and row.get("resolved"):
            why = self.link_into_qargi(row["resolved"])
        if why is None and row["place_parent"] and self.copied(row["place"], os.path.basename(rel)):
            why = "the copy manifest of the place lists it"
        if why is None and rel in self.agents:
            why = "a member file of the agents registry"
        if why is None and rel in self.installed:
            why = "an install record lists it"
        if why:
            row["ownership"], row["evidence"] = "managed", why
            return
        why = None if row["through_link"] or row["outside_link"] else self.accepted(row, full)
        row["ownership"], row["evidence"] = ("accepted", why) if why else ("unmanaged", None)


def form_of(st):
    if stat.S_ISLNK(st.st_mode):
        return "link"
    if stat.S_ISDIR(st.st_mode):
        return "directory"
    if stat.S_ISREG(st.st_mode):
        return "file"
    return "other"


def observe(co, real, place):
    """[(path relative to the checkout or None, form, link target as written, resolved target, outside, through a link, an entry of the
    place)] of what is at a place: nothing (one row, path None), the file there, or one row per entry of the directory there. A link on
    the way whose target lies outside the checkout ends the walk at that link (it is reported, not followed); one inside it is followed,
    and what lies through it says so."""
    parts = place.split("/")
    cur, through = co, False
    for i, part in enumerate(parts):
        cur = os.path.join(cur, part)
        rel = "/".join(parts[:i + 1])
        try:
            st = os.lstat(cur)
        except OSError:
            return [(None, None, None, None, False, through, False)]
        if stat.S_ISLNK(st.st_mode):
            written, resolved = os.readlink(cur), os.path.realpath(cur)
            if not inside(resolved, real):
                return [(rel, "link", written, resolved, True, through, False)]
            if i == len(parts) - 1 and not os.path.isdir(cur):
                return [(rel, "link", written, resolved, False, through, False)]
            through = True
        elif i < len(parts) - 1 and not stat.S_ISDIR(st.st_mode):
            return [(None, None, None, None, False, through, False)]
    if not os.path.isdir(cur):
        return [(place, form_of(os.lstat(cur)), None, None, False, through, False)]
    try:
        names = sorted(os.listdir(cur))
    except OSError:
        return [(place, "directory", None, None, False, through, False)]
    if not names:
        return [(None, None, None, None, False, through, False)]
    out = []
    for n in names:
        full, rel = os.path.join(cur, n), place + "/" + n
        try:
            st = os.lstat(full)
        except OSError:
            continue
        if stat.S_ISLNK(st.st_mode):
            written, resolved = os.readlink(full), os.path.realpath(full)
            out.append((rel, "link", written, resolved, not inside(resolved, real), through, True))
        else:
            out.append((rel, form_of(st), None, None, False, through, True))
    return out


def runtimes_of(inp):
    """The local runtimes of the project: INPUTS' runtimes when it names them, else its own and its extra runtimes."""
    given = inp.get("runtimes")
    if isinstance(given, list) and given and all(isinstance(x, str) and x for x in given):
        return list(dict.fromkeys(given))
    primary, extra = provider.local_runtimes_of(inp["project"], inp.get("conf"))
    return [primary] + [x for x in extra if x != primary]


def checkout_places(runtime, project, notes):
    """resources.checkout of the runtime's local definition, with the extensions the project enabled; read without asking whether any
    claim is verified (no render qualification). A definition the extensions cannot be composed with is read alone, with a note."""
    try:
        d = provider.composed(runtime, "local", project)
    except provider.ProviderError as e:
        notes.append("note: runtime %s with the extensions of %s cannot be composed (%s): the places of its own definition are listed" % (runtime, project, str(e).split("\n")[0]))
        d = provider.definition(runtime, "local")
    places = (d.get("resources") or {}).get("checkout")
    return [p for p in places if isinstance(p, dict) and isinstance(p.get("path"), str)] if isinstance(places, list) else []


def checkout_of(inp):
    """The checkout (absolute, normalized), or None when INPUTS name none that is a directory."""
    co = inp.get("checkout") or ""
    if not isinstance(co, str) or not os.path.isabs(co) or not os.path.isdir(co):
        return None
    return os.path.normpath(co)


def inventory(inp, seen=None):
    """(rows, notes, checkout): one row for each place of each runtime and each entry found there (see observe), with its ownership. No
    checkout: no row, and a note."""
    project = inp.get("project")
    if not isinstance(project, str) or not PROJECT_RE.fullmatch(project):
        die("not a project name: %s" % esc(project))
    co = checkout_of(inp)
    if co is None:
        return [], ["note: %s has no checkout here (%s is not a directory): no place is observed" % (project, esc(inp.get("checkout") or "none"))], None
    owners = Owners(inp, co)
    if seen is not None:
        seen["owners"] = owners
    notes, rows = list(owners.notes), []
    for rt in runtimes_of(inp):
        places = checkout_places(rt, project, notes)
        if not places:
            notes.append("note: runtime %s lists no place it reads in a checkout" % rt)
        for p in places:
            for rel, form, written, resolved, outside, through, entry in observe(co, owners.real, p["path"]):
                row = {"runtime": rt, "place": p["path"], "type": p.get("type"), "reads": p.get("reads"), "condition": p.get("condition"),
                       "path": rel, "form": form, "outside_link": outside, "through_link": through, "place_parent": entry}
                if form == "link":
                    row["target"], row["resolved"] = written, resolved
                owners.classify(row)
                rows.append(row)
    return rows, notes, co


def inventory_doc(inp):
    rows, notes, co = inventory(inp)
    keys = ("runtime", "place", "type", "reads", "condition", "path", "form", "target", "ownership", "evidence", "outside_link", "through_link")
    return {"schema": 1, "kind": INVENTORY_KIND, "project": inp["project"], "checkout": co,
            "items": [{k: r.get(k) for k in keys} for r in rows], "notes": notes}


def cmd_inventory(inp, as_json=False):
    if as_json:
        print(json.dumps(inventory_doc(inp), indent=1))
        return
    rows, notes, co = inventory(inp)
    say("places the runtimes read in the checkout %s:" % (esc(co) if co else "(none)"))
    last = None
    for r in rows:
        if (r["runtime"], r["place"], r["type"]) != last:
            last = (r["runtime"], r["place"], r["type"])
            say("  %s %s (%s, reads %s)" % (r["runtime"], esc(r["place"]), r["type"], r["reads"]))
            if r["condition"]:
                say("    only when: %s" % esc(r["condition"]))
        if r["path"] is None:
            say("    nothing there")
            continue
        extra = [r["form"]]
        if r["form"] == "link":
            extra.append("to %s%s" % (esc(r["target"]), ", outside the checkout: not followed" if r["outside_link"] else ""))
        if r["through_link"]:
            extra.append("reached through a link")
        if r["evidence"]:
            extra.append(r["evidence"])
        say("    %-9s  %s  (%s)" % (r["ownership"], esc(r["path"]), "; ".join(extra)))
    for n in notes:
        say("  " + esc(n))
    seen = {r["ownership"] for r in rows if r["ownership"]}
    if seen:
        say("  legend: " + "; ".join("%s: %s" % (k, v) for k, v in OWNERSHIP_LEGEND if k in seen))
    loose = sorted({r["path"] for r in rows if r["ownership"] == "unmanaged"})
    if loose:
        say("  %d unmanaged path%s: reported only; qargi packs check %s --archive-unmanaged plans moving the untracked ones to the state directory"
            % (len(loose), "" if len(loose) == 1 else "s", inp["project"]))


def digest_of(full):
    """What the archive plan binds of a path (never following a link): ["link", target], ["file", sha256, executable], ["directory",
    strict_hash], ["other", type]; None when it cannot be read."""
    try:
        st = os.lstat(full)
        if stat.S_ISLNK(st.st_mode):
            return ["link", os.readlink(full)]
        if stat.S_ISDIR(st.st_mode):
            h = strict_hash(full)
            return ["directory", h] if h else None
        if stat.S_ISREG(st.st_mode):
            f = hashlib.sha256()
            with open(full, "rb") as fh:
                for chunk in iter(lambda: fh.read(65536), b""):
                    f.update(chunk)
            return ["file", f.hexdigest(), bool(st.st_mode & 0o111)]
        return ["other", stat.S_IFMT(st.st_mode)]
    except OSError:
        return None


def real_parents(co, rel):
    """True when every directory between the checkout and the path is a real directory (no link)."""
    cur = co
    for part in rel.split("/")[:-1]:
        cur = os.path.join(cur, part)
        try:
            if not stat.S_ISDIR(os.lstat(cur).st_mode):
                return False
        except OSError:
            return False
    return True


def archive_facts(inp):
    """(facts, held, rows, checkout): facts {op, project, checkout, items: [[path, digest]]} of the untracked, unmanaged paths the archive
    would move (a path below another one moves with it); held [(path, why)] of the unmanaged ones it leaves."""
    seen = {}
    rows, _, co = inventory(inp, seen)
    owners = seen.get("owners")
    if owners is not None and not owners.tracked_known:
        die("the files the repository of %s tracks cannot be listed (git cannot read the repository, or git ls-files failed): a tracked file "
            "could be taken for an unmanaged one, so nothing is planned or moved; fix the repository and plan again" % esc(co))
    owned = {}                                   # path -> the ownerships its rows give (one per runtime and type that lists it)
    for r in rows:
        if r["path"] is not None:
            owned.setdefault(r["path"], set()).add(r["ownership"])
    items, held = {}, []
    for r in rows:
        rel = r["path"]
        if rel is None or rel in items or owned[rel] != {"unmanaged"} or any(h == rel for h, _ in held):
            continue
        if r["through_link"] or not real_parents(co, rel):
            held.append((rel, "reached through a link"))
            continue
        if any(p.startswith(rel + "/") and o != {"unmanaged"} for p, o in owned.items()):
            held.append((rel, "holds a path that is not unmanaged"))
            continue
        d = digest_of(os.path.join(co, rel))
        if d is None:
            held.append((rel, "cannot be read"))
            continue
        items[rel] = d
    keep = sorted(p for p in items if not any(p.startswith(q + "/") for q in items if q != p))
    facts = {"op": "archive-unmanaged", "project": inp["project"], "checkout": os.path.realpath(co) if co else None, "items": [[p, items[p]] for p in keep]}
    return facts, sorted(set(held)), rows, co


def token_of(facts):
    return hashlib.sha256(json.dumps(facts, sort_keys=True, ensure_ascii=True).encode()).hexdigest()[:12]


def archive_root(inp):
    return os.path.join(os.path.abspath(inp.get("state") or paths.state()), "backups", "checkout", inp["project"])


def cmd_archive_plan(inp, tokenfile):
    facts, held, rows, co = archive_facts(inp)
    with open(tokenfile, "w") as fh:
        fh.write(token_of(facts) if facts["items"] else "")
    kinds = {}
    for r in rows:
        if r["path"] is not None:
            kinds.setdefault(r["path"], set()).add("%s %s" % (r["runtime"], r["type"]))
    if not facts["items"]:
        say("archive plan for %s: nothing to archive (no untracked, unmanaged path in the places the runtimes read in %s)" % (inp["project"], esc(co) if co else "no checkout"))
    else:
        say("archive plan for %s: move %d untracked, unmanaged path%s out of %s" % (inp["project"], len(facts["items"]), "" if len(facts["items"]) == 1 else "s", esc(co)))
        say("  into %s/<the time of the apply>/files/ (nothing is deleted; tracked, managed and accepted files stay)" % esc(archive_root(inp)))
        for p, d in facts["items"]:
            say("  move  %s  (%s; read by %s)" % (esc(p), d[0], ", ".join(sorted(kinds.get(p, ())))))
    for p, why in held:
        say("  keep  %s  (unmanaged, %s: not archived)" % (esc(p), why))


def stamp_dir(root):
    """A new directory root/STAMP (the time of the apply, in UTC; -2, -3 ... when that one exists), mode 700."""
    os.makedirs(root, mode=0o700, exist_ok=True)
    base = time.strftime("%Y-%m-%dT%H%M%SZ", time.gmtime())
    for n in range(1, 100):
        d = os.path.join(root, base if n == 1 else "%s-%d" % (base, n))
        try:
            os.mkdir(d, 0o700)
            return d
        except FileExistsError:
            continue
    die("cannot make a new directory in %s; nothing was moved" % esc(root))


def copy_aside(src, dst):
    """A copy of src at dst that keeps links as links and the executable bit, for a move across file systems."""
    st = os.lstat(src)
    if stat.S_ISLNK(st.st_mode):
        os.symlink(os.readlink(src), dst)
    elif stat.S_ISDIR(st.st_mode):
        shutil.copytree(src, dst, symlinks=True)
    else:
        shutil.copy2(src, dst, follow_symlinks=False)


def remove_original(src):
    st = os.lstat(src)
    if stat.S_ISDIR(st.st_mode):
        shutil.rmtree(src)
    else:
        os.unlink(src)


NOFOLLOW_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def _pinned_parent(top, rel, create=False):
    """(a descriptor of the directory that holds rel below top, the last name of rel): every directory below top is opened from the one
    above it without following a link (made, mode 700, when create), so a directory replaced by a link afterwards changes nothing."""
    fd = os.open(top, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        for part in rel.split("/")[:-1]:
            if create:
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            nfd = os.open(part, NOFOLLOW_DIR, dir_fd=fd)
            os.close(fd)
            fd = nfd
    except BaseException:
        os.close(fd)
        raise
    return fd, rel.split("/")[-1]


def _at(fd, name):
    """A path that reaches name in the directory held by fd, whatever happened to the directory's own path since it was opened."""
    return "/proc/self/fd/%d/%s" % (fd, name)


def move_item(co, rel, dst_root, digest):
    """Move the entry rel of the checkout co to dst_root/rel (which must not exist) through directories pinned by descriptors: the entry is
    checked against the plan's digest where it is, moved by its name in the pinned directory, and checked again where it lands; a
    replacement that was moved is put back and the move refused. Across file systems: copied to rel.part, the copy checked, renamed, and
    the original removed only while it is still what the plan saw: the content is in the archive before it leaves the checkout."""
    sfd, name = _pinned_parent(co, rel)
    try:
        dfd, dname = _pinned_parent(dst_root, rel, create=True)
        try:
            if digest_of(_at(sfd, name)) != digest:
                raise OSError(errno.ESTALE, "changed since the plan", rel)
            if os.path.lexists(_at(dfd, dname)):
                raise OSError(errno.EEXIST, "the archive already holds this path", rel)
            try:
                os.rename(name, dname, src_dir_fd=sfd, dst_dir_fd=dfd)
            except OSError as e:
                if e.errno != errno.EXDEV:
                    raise
                part = dname + ".part"
                copy_aside(_at(sfd, name), _at(dfd, part))
                if digest_of(_at(dfd, part)) != digest:
                    raise OSError(errno.EIO, "the copy in the archive is not what the plan saw; the original stays", rel)
                os.rename(part, dname, src_dir_fd=dfd, dst_dir_fd=dfd)
                if digest_of(_at(sfd, name)) != digest:
                    raise OSError(errno.ESTALE, "the original changed while it was copied; it stays, and the copy is in the archive", rel)
                if stat.S_ISDIR(os.lstat(_at(sfd, name)).st_mode):
                    shutil.rmtree(name, dir_fd=sfd)
                else:
                    os.unlink(name, dir_fd=sfd)
                return
            if digest_of(_at(dfd, dname)) != digest:           # what was moved is not what was checked: put it back
                os.rename(dname, name, src_dir_fd=dfd, dst_dir_fd=sfd)
                raise OSError(errno.ESTALE, "the entry was replaced while it was moved; the replacement was put back", rel)
        finally:
            os.close(dfd)
    finally:
        os.close(sfd)


def write_record(path, rec):
    packs_render.write_whole(path, json.dumps(rec, indent=1, sort_keys=True) + "\n", 0o600, keep=False)


def cmd_archive_apply(inp, token, words):
    if marshal_refs.in_member_run():
        die("the archive of unmanaged files is not available in a member run: only the lead's session moves files out of a checkout; nothing was moved")
    if not words.strip():
        die("the archive needs the owner's words (--approved); nothing was moved")
    facts, _, _, co = archive_facts(inp)
    now = token_of(facts) if facts["items"] else ""
    if now != token:
        pairs = [("verb", ARCHIVE_VERB), ("moved", "items"), ("context", "lead")]
        return refusal.refuse("plan-stale", pairs + ([("token", now)] if now else []), verb=ARCHIVE_VERB, project=inp["project"])
    if not facts["items"]:
        say("nothing to archive")
        return 0
    dest = stamp_dir(archive_root(inp))
    recfile = os.path.join(dest, "archive.json")
    rec = {"schema": ARCHIVE_SCHEMA, "project": inp["project"], "checkout": facts["checkout"], "token": token, "approved": words,
           "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "files": "files",
           "items": [{"path": p, "digest": d, "moved": False} for p, d in facts["items"]]}
    write_record(recfile, rec)
    os.makedirs(os.path.join(dest, "files"), mode=0o700, exist_ok=True)
    for it in rec["items"]:
        try:
            if not real_parents(co, it["path"]):
                raise OSError(errno.ESTALE, "changed since the plan", it["path"])
            move_item(co, it["path"], os.path.join(dest, "files"), it["digest"])
        except OSError as e:
            done = [x["path"] for x in rec["items"] if x["moved"]]
            print("qargi: cannot move %s (%s); %s; the record is %s. Plan again to archive the rest"
                  % (esc(it["path"]), e.strerror or e, "moved before it: " + ", ".join(esc(x) for x in done) if done else "nothing was moved",
                     esc(recfile)), file=sys.stderr)
            return 1
        it["moved"] = True
        write_record(recfile, rec)
    say("archived %d path%s of %s into %s" % (len(rec["items"]), "" if len(rec["items"]) == 1 else "s", esc(co), esc(dest)))
    for it in rec["items"]:
        say("  moved %s" % esc(it["path"]))
    say("  the record: %s (put a path back with mv when it is wanted again)" % esc(recfile))
    return 0


def main():
    a = sys.argv[1:]
    if len(a) in (2, 3) and a[0] == "inventory" and a[2:] in ([], ["--json"]):
        try:
            cmd_inventory(load(a[1]), as_json=a[2:] == ["--json"])
        except provider.ProviderError as e:
            die(str(e))
        except (OSError, ValueError) as e:
            die("%s: %s" % (getattr(e, "filename", None) or "error", getattr(e, "strerror", None) or e))
        return
    if (len(a) == 3 and a[0] == "archive-plan") or (len(a) == 4 and a[0] == "archive-apply"):
        try:
            if a[0] == "archive-plan":
                cmd_archive_plan(load(a[1]), a[2])
            else:
                sys.exit(cmd_archive_apply(load(a[1]), a[2], a[3]))
        except provider.ProviderError as e:
            die(str(e))
        except (OSError, ValueError) as e:
            die("%s: %s" % (getattr(e, "filename", None) or "error", getattr(e, "strerror", None) or e))
        return
    target = None
    if len(a) >= 2 and a[-2] == "--target":
        target, a = a[-1], a[:-2]
    try:
        if len(a) == 3 and a[0] == "scan":
            with open(a[2], "w") as fh:
                json.dump(scan(load(a[1])), fh)
        elif len(a) == 2 and a[0] == "report":
            cmd_report(load(a[1]))
        elif len(a) == 5 and a[0] == "target":
            cmd_target(load(a[1]), a[2], a[3], a[4])
        elif len(a) == 5 and a[0] == "acceptance":
            cmd_acceptance(*a[1:], target=target)
        elif len(a) >= 6 and a[0] == "store" and a[1] in ("accept", "unaccept"):
            cmd_store(a[1], a[2], a[3], a[4], a[5], a[6:], target=target)
        else:
            die("usage: packs_audit.py scan|report|target|acceptance|store ...")
    except provider.Unsupported as e:
        print("qargi: %s" % e, file=sys.stderr)
        sys.exit(3)
    except provider.ProviderError as e:
        die(str(e))
    except (OSError, ValueError) as e:
        die("%s: %s" % (getattr(e, "filename", None) or "error", getattr(e, "strerror", None) or e))


if __name__ == "__main__":
    main()
