#!/usr/bin/env python3
"""The packs renderer: a project's enabled skills and tools as a directory its local runtime loads, with a manifest and a drift check.

Called by packs.sh with an INPUTS file: prep INPUTS | plan INPUTS TOKENFILE | swap INPUTS STAGEFILE TOKEN | check INPUTS (read only, exit 1 on any
finding) | label PROVIDER [PROJECT]. The runtime's definition decides what is written; the caller holds the project's lock for plan and swap."""
import copy
import ctypes
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*$')
PROV_RE = re.compile(r'^[a-z][a-z0-9-]*$')
TOOL_RE = re.compile(r'^[A-Za-z0-9_.-]{1,64}$')            # a name that goes into a rule as written (a definition with no name_key)
SKIP = ".pack.json"


def die(msg):
    print("qargi: " + msg, file=sys.stderr)
    sys.exit(1)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load(path):
    with open(path) as f:
        return json.load(f)


def write_whole(path, data, mode=None, keep=True):
    """Replaces the file whole; on any failure path is as it was. A symbolic link at path is replaced, not followed: resolve path first to write through one.
    keep: a file the caller may not write is refused, and its owner, group and extended attributes are kept or the write is refused."""
    d = os.path.dirname(os.path.abspath(path))
    try:
        st = os.stat(path)
    except FileNotFoundError:
        st = None
    if st is not None and keep:
        os.close(os.open(path, os.O_WRONLY))
        RL = release_layout_module()
        xattrs = RL.xattrs_of(path)
    if mode is None:
        if st is not None:
            mode = stat.S_IMODE(st.st_mode)
        else:
            mask = os.umask(0)
            os.umask(mask)
            mode = 0o666 & ~mask
    fd, tmp = tempfile.mkstemp(prefix=".qargi-", suffix=".tmp", dir=d)   # a bounded name: the file's own may be 255 bytes long
    try:
        with os.fdopen(fd, "wb") as fh:
            if st is not None and keep:
                RL.keep_metadata(fh.fileno(), st, xattrs, mode)
            else:
                os.fchmod(fh.fileno(), mode)
            fh.write(data.encode("utf-8") if isinstance(data, str) else data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def render_dir(state, project, runtime):
    """The one place that says so; the link, the audit and the handoff read it from here."""
    if not isinstance(project, str) or not NAME_RE.match(project) or ".." in project:
        die("not a project name: %s" % (project,))
    if not isinstance(runtime, str) or not PROV_RE.match(runtime):
        die("not a provider name: %s" % (runtime,))
    return os.path.join(os.path.abspath(state), "render", project, runtime)


def release_layout_module():
    """python -I does not put this directory on sys.path."""
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import release_layout
    return release_layout


def provider_module():
    """python -I does not put this directory on sys.path."""
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import provider
    return provider


WOULD = "render the project's packs for a local session"
POINTER_KEYS = ("allow_pointer", "ask_pointer", "deny_pointer")


def pointer_parts(ptr):
    """None when it is not a pointer into nested objects."""
    if not isinstance(ptr, str) or not ptr.startswith("/") or ptr == "/":
        return None
    parts = [x.replace("~1", "/").replace("~0", "~") for x in ptr[1:].split("/")]
    return None if any(x == "" for x in parts) else parts


def put(doc, ptr, value):
    """TypeError when something on the way is not an object."""
    parts = pointer_parts(ptr)
    for k in parts[:-1]:
        doc = doc.setdefault(k, {})
        if not isinstance(doc, dict):
            raise TypeError("%s runs through a value that is not an object" % ptr)
    if parts[-1] in doc:
        raise TypeError("%s is set twice" % ptr)
    doc[parts[-1]] = value


# the standard library reads TOML, it does not write it

class TomlError(ValueError):
    pass


BARE_KEY = re.compile(r"[A-Za-z0-9_-]+\Z")
TOML_ESCAPES = {'"': '\\"', "\\": "\\\\", "\b": "\\b", "\t": "\\t", "\n": "\\n", "\f": "\\f", "\r": "\\r"}
TOML_INT = (-(1 << 63), (1 << 63) - 1)


def toml_string(s):
    """Every control character is escaped, so no text ends the string or starts a line of its own."""
    out = []
    for ch in s:
        o = ord(ch)
        if 0xD800 <= o <= 0xDFFF:
            raise TomlError("%s holds a lone surrogate, which is not text" % json.dumps(s))
        out.append(TOML_ESCAPES.get(ch) or ("\\u%04x" % o if o < 0x20 or o == 0x7F else ch))
    return '"' + "".join(out) + '"'


def toml_key(k):
    if not isinstance(k, str) or not k:
        raise TomlError("%s is not a key (a non-empty text)" % json.dumps(k))
    return k if BARE_KEY.match(k) else toml_string(k)


def toml_value(v, where):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        if not TOML_INT[0] <= v <= TOML_INT[1]:
            raise TomlError("%s: %d is out of the range of a TOML integer" % (where, v))
        return str(v)
    if isinstance(v, str):
        return toml_string(v)
    if isinstance(v, list) and all(isinstance(x, str) for x in v):
        return "[" + ", ".join(toml_string(x) for x in v) + "]"
    raise TomlError("%s: %s is not a text, a whole number, a boolean or a list of texts" % (where, json.dumps(v)[:80]))


def toml_dumps(doc):
    """Anything but a text, a whole number, a boolean, a list of texts or an object is refused (TomlError), never written in another form."""
    if not isinstance(doc, dict):
        raise TomlError("the document is not an object")
    lines = []

    def table(d, path):
        plain = sorted((k, v) for k, v in d.items() if not isinstance(v, dict))
        subs = sorted(((k, v) for k, v in d.items() if isinstance(v, dict)), key=lambda kv: kv[0])
        if path and (plain or not subs):
            if lines:
                lines.append("")
            lines.append("[" + ".".join(toml_key(k) for k in path) + "]")
        for k, v in plain:
            lines.append("%s = %s" % (toml_key(k), toml_value(v, ".".join(path + [k]))))
        for k, v in subs:
            toml_key(k)
            table(v, path + [k])
    table(doc, [])
    return ("\n".join(lines) + "\n").encode("utf-8")


def plain_file(name, skills_dir):
    """False also for a name that would collide with the manifest or the skills."""
    if not isinstance(name, str) or not name or os.path.isabs(name) or any(x in ("", ".", "..") for x in name.split("/")):
        return False
    return name != "MANIFEST.json" and name != skills_dir and not name.startswith(skills_dir.rstrip("/") + "/")


def mcp_form(mcp, lists):
    rule = mcp.get("permission_rule")
    return {"file": mcp["file"], "format": mcp.get("format", "json"), "root": mcp["root_pointer"], "entry": mcp["entry"],
            "rule": rule if isinstance(rule, str) else None, "name_key": mcp.get("name_key"), "lists": lists}


def tool_lists_of(mcp):
    """{"allow": pointer or None, "deny": pointer or None}; None when the definition gives none, False when they cannot be written."""
    tl = mcp.get("tool_lists")
    if tl is None:
        return None
    if not isinstance(tl, dict) or set(tl) - {"allow", "deny"}:
        return False
    ptrs = {k: tl.get(k) for k in ("allow", "deny")}
    if not any(ptrs.values()) or any(v is not None and not pointer_parts(v) for v in ptrs.values()) or packs_mcp().form_of(mcp) is None:
        return False
    try:
        probe = copy.deepcopy(mcp.get("entry"))
        if not isinstance(probe, dict):
            return False
        for v in ptrs.values():
            if v:
                put(probe, v, [])
    except TypeError:
        return False
    return ptrs


def target_of(inp):
    """A form the definition does not give is None. Raises provider.Unsupported without a project skills directory, ProviderError for a broken definition."""
    P = provider_module()
    rt = inp["provider"]
    home = inp.get("home") or os.path.expanduser("~")
    project = inp.get("project") if isinstance(inp.get("project"), str) else None   # with a project, the definition is the composed one
    if "requested_target" in inp and P.render_runtime(project, inp["requested_target"] or None) != rt:
        raise P.Refused("the inputs name a different render runtime")
    context = P.render_context(project, rt) if project else False
    skills_dir = P.require(rt, "project_skills_dir", WOULD, home=home, project=project, render=context)
    lay = P.layout(rt, home=home, project=project, render=context)
    surfaces = P.surfaces_of(rt)
    d = P.composed(rt, "local" if "local" in surfaces else surfaces[0], project, render=context)
    res = d.get("resources") if isinstance(d.get("resources"), dict) else {}
    user_dir = (res.get("skills") or {}).get("user_dir")
    packs = (d.get("renderers") or {}).get("packs") if isinstance(d.get("renderers"), dict) else None
    packs = packs if isinstance(packs, dict) else {}
    label = packs.get("label") if isinstance(packs.get("label"), str) and packs["label"] else rt
    tg = {"runtime": rt, "label": label, "target": lay["render_target"], "skills_dir": skills_dir,
          "user_dir": user_dir if isinstance(user_dir, str) else None, "mcp": None, "settings": None}
    mcp = res.get("mcp") if isinstance(res.get("mcp"), dict) else {}
    lists = tool_lists_of(mcp)
    if (mcp.get("format", "json") in ("json", "toml") and plain_file(mcp.get("file"), skills_dir) and pointer_parts(mcp.get("root_pointer"))
            and isinstance(mcp.get("entry"), dict) and lists is not False):
        tg["mcp"] = mcp_form(mcp, lists)
        st = packs.get("settings") if isinstance(packs.get("settings"), dict) else {}
        allow = (res.get("settings") or {}).get("allow_pointer") if isinstance(res.get("settings"), dict) else None
        ptrs = {"allow_pointer": allow, "ask_pointer": st.get("ask_pointer"), "deny_pointer": st.get("deny_pointer")}
        if plain_file(st.get("file"), skills_dir) and st["file"] != mcp["file"] and pointer_parts(ptrs["allow_pointer"]) and pointer_parts(ptrs["ask_pointer"]):
            try:   # the pointers must fit in one document
                probe = {}
                for k in POINTER_KEYS:
                    if pointer_parts(ptrs[k]):
                        put(probe, ptrs[k], [])
                put({}, tg["mcp"]["root"], {})
                tg["settings"] = dict(ptrs, file=st["file"])
            except TypeError:
                pass
    return tg


def prepare(inp):
    """Moves the tool packs the runtime has no way to render to skipped."""
    tg = target_of(inp)
    inp["target"] = tg
    if tg["mcp"] is None:
        why = "provider %s has no usable mcp resource in its definition, so it cannot be given MCP servers" % tg["runtime"]
        tools = [p for p in inp["packs"] if p["kind"] == "tool"]
        inp["packs"] = [p for p in inp["packs"] if p["kind"] != "tool"]
        inp["skipped"] = list(inp.get("skipped") or []) + [{"kind": "tool", "name": p["name"], "why": why, "roles": p["roles"]} for p in tools]
    return tg


def roots(inp):
    """(state realpath, live dir, the project's render directory, which holds the staging directories too); refuses what resolves outside the state directory."""
    project = inp["project"]
    if not NAME_RE.match(project) or ".." in project:
        die("not a project name: " + project)
    runtime = inp.get("provider")
    if not isinstance(runtime, str) or not PROV_RE.match(runtime):
        die("not a provider name: %s" % (runtime,))
    state = os.path.realpath(inp["state"])
    top = os.path.join(state, "render")
    base = os.path.join(top, project)
    for d in (top, base):
        if os.path.islink(d) or (os.path.exists(d) and not os.path.realpath(d).startswith(state + os.sep)):
            die("the output root resolves outside the state directory; refusing")
        if os.path.lexists(d) and not os.path.isdir(d):
            die("the output root %s is not a directory; refusing to replace it" % d)
    live = os.path.join(base, runtime)
    if os.path.islink(live):
        die("the output directory is a symbolic link; refusing")
    if os.path.lexists(live) and not os.path.isdir(live):
        die("the output directory %s is not a directory; refusing to replace it" % live)
    if not os.path.realpath(live).startswith(state + os.sep):
        die("the output directory resolves outside the state directory; refusing")
    return state, live, base


def stage_re(runtime):
    p = re.escape(runtime)
    return re.compile(r"^\.%s\.new(\.old|\.[A-Za-z0-9_]{8}(\.old)?)?$" % p)


def sweep(base, runtime):
    """Follows no link. The caller holds the project's lock."""
    rx = stage_re(runtime)
    for n in os.listdir(base):
        if rx.match(n):
            rmpath(os.path.join(base, n))


def rmpath(p):
    try:
        if stat.S_ISDIR(os.lstat(p).st_mode):
            shutil.rmtree(p, ignore_errors=True)
        else:
            os.unlink(p)
    except FileNotFoundError:
        pass


def mkdirs(path, stop):
    """Each 0755 whatever the umask is."""
    todo = []
    while path != stop and not os.path.isdir(path):
        todo.append(path)
        path = os.path.dirname(path)
    for d in reversed(todo):
        os.mkdir(d)
        os.chmod(d, 0o755)


def scan(root):
    """(hashes, modes, findings about group- or world-writable entries), without the manifest."""
    out, modes, perms = {}, {}, []

    def writable(p, rel, what):
        m = os.lstat(p).st_mode
        if m & 0o022:
            perms.append("permissions: %s %s is group- or world-writable (%o)" % (what, rel, stat.S_IMODE(m)))

    writable(root, ".", "render directory")
    for d, dirs, files in os.walk(root):
        for n in dirs:
            p = os.path.join(d, n)
            if os.path.islink(p):
                out[os.path.relpath(p, root)] = "SYMLINK"
            else:
                writable(p, os.path.relpath(p, root), "directory")
        for n in files:
            p = os.path.join(d, n)
            rel = os.path.relpath(p, root)
            if os.path.islink(p):
                out[rel] = "SYMLINK"
                continue
            writable(p, rel, "file")
            if rel == "MANIFEST.json":
                continue
            try:
                with open(p, "rb") as f:
                    out[rel] = sha(f.read())
            except OSError:
                out[rel] = "UNREADABLE"
            modes[rel] = "755" if os.lstat(p).st_mode & 0o111 else "644"
    return out, modes, perms


def lib_hashes(p, tg):
    out = {}
    src = p["path"]
    for d, dirs, files in os.walk(src):
        for n in files:
            f = os.path.join(d, n)
            if os.path.islink(f) or (n == SKIP and d == src):
                continue
            with open(f, "rb") as fh:
                out[os.path.join(tg["skills_dir"], p["name"], os.path.relpath(f, src))] = sha(fh.read())
    return out


# The library can change after packs.sh asked: a plan reads each pack once into a private copy, checks that copy again and renders it alone.
MAX_TOOL_FILE = 4 * 1024 * 1024


def copy_skill(src, dest):
    MS = lib_module("member_skills")
    A = lib_module("attempts")
    try:
        files, dirs = MS.collect(os.path.join(os.path.realpath(os.path.dirname(src)), os.path.basename(src)))
        root = os.path.join(dest, "skills")
        os.makedirs(root, 0o700, exist_ok=True)
        target = os.path.join(root, os.path.basename(src))
        os.mkdir(target, 0o700)
        MS.put_tree(target, files, dirs)
    except (MS.Invalid, A.Refuse, OSError) as e:
        raise ValueError(str(e))
    return target


def copy_tool(src, dest):
    A = lib_module("attempts")
    root = os.path.join(dest, "tools")
    os.makedirs(root, 0o700, exist_ok=True)
    name = os.path.basename(src)
    try:
        fd = A.directory(os.path.realpath(os.path.dirname(src)), private_leaf=False)
        try:
            got = {n: A.read_at(fd, n, MAX_TOOL_FILE) for n in (name, name[:-5] + ".pack.json")}
        finally:
            os.close(fd)
    except (A.Refuse, OSError) as e:
        raise ValueError(str(e))
    for n, data in got.items():
        with open(os.path.join(root, n), "xb") as f:
            f.write(data)
    return os.path.join(root, name)


def private_copies(inp, dest):
    """Refuses a pack whose copy is not the content the inputs' approval names, or fails its review."""
    C = lib_module("packs_check")
    for p in inp["packs"]:
        if not p["exists"]:
            continue
        e = p["kind"] + ":" + p["name"]
        try:
            copy = copy_skill(p["path"], dest) if p["kind"] == "skill" else copy_tool(p["path"], dest)
        except ValueError as ex:
            die("%s: cannot be copied for the render (%s); refusing" % (e, C.esc(str(ex))))
        if not p["approved"] or C.approved_of(copy) != p["approved"] or C.content_hash(copy) != p["approved"]:
            die("%s: library drift, the copy read for the render is not the content approved (%s); review it and seal it again; refusing"
                % (e, C.esc(p["approved"])))
        if p["kind"] == "skill":
            refuse_nested(copy, p["name"])
        if C.review(p["kind"], copy, name=p["name"])[1] != 0:
            die("%s: fails its review (qargi %s check); refusing" % (e, p["kind"]))
        p["path"] = copy


def refuse_nested(path, name, verb="packs apply"):
    """A client would list a SKILL.md below the top folder as a skill no qargi list names."""
    C = lib_module("packs_check")
    found = C.nested_skill_md_at(path)
    if found:
        refusal = lib_module("refusal")
        sys.exit(refusal.refuse("skill-md-nested", [("verb", verb), ("name", name), ("paths", C.nested_skill_text(found))], verb=verb))


def nested_finding(p):
    if p["kind"] != "skill":
        return None
    C = lib_module("packs_check")
    found = C.nested_skill_md_at(p["path"])
    if not found:
        return None
    return ("skill:%s: [skill-md-nested] holds a SKILL.md below its top folder (%s); remove or rename each, then seal it again"
            % (p["name"], ", ".join(C.nested_skill_text(found).split(","))))


def vet(inp, strict):
    bad = []
    for p in inp["packs"]:
        e = p["kind"] + ":" + p["name"]
        if not NAME_RE.match(p["name"]) or ".." in p["name"]:
            bad.append("%s: not a pack name" % e)
        elif not p["exists"]:
            bad.append("%s: linked but not in the library" % e)
        elif (nested := nested_finding(p)):
            bad.append(nested)
        elif not p["review_ok"]:
            bad.append("%s: fails its review (qargi %s check)" % (e, p["kind"]))
        elif not p["approved"]:                      # a tool pack too: without an approval nothing proves what it holds was reviewed
            bad.append("%s: has no content approval [library-unapproved]; review it and seal it before rendering" % e)
        elif p["approved"] != p["sha256"]:
            bad.append("%s: library drift, changed since it was approved (%s -> %s); review it and seal it again"
                       % (e, p["approved"], p["sha256"]))
        elif not isinstance(p.get("compatible_providers"), list) or not p["compatible_providers"]:
            bad.append("%s: declares no compatible_providers (qargi %s seal %s --compatible LIST)" % (e, p["kind"], p["name"]))
    seen = {}
    for p in inp["packs"]:
        seen.setdefault(p["name"], set()).add(p["kind"])
    for n, kinds in sorted(seen.items()):
        if len(kinds) > 1:
            bad.append("%s: a skill and a tool pack have this name (names are globally unique); unlink one" % n)
    return bad


def check_front_matter(name, data):
    """Refuses front matter that would load the skill under another name, or that never ends."""
    lines = data.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        return
    names, closed = [], False
    for ln in lines[1:]:
        if ln.strip() == "---":
            closed = True
            break
        m = re.match(r"^name\s*:\s*(.*?)\s*$", ln)
        if m:
            names.append(m.group(1).strip("'\""))
    if not closed:
        die("skill %s: the front matter of SKILL.md is never closed (no second ---); refusing" % name)
    if len(names) > 1:
        die("skill %s: SKILL.md has %d name: keys in its front matter; refusing" % (name, len(names)))
    if names and names[0] != name:
        die("skill %s: SKILL.md says name: %s, which differs from the pack name; refusing" % (name, names[0]))


def fill(tpl, values):
    """In one pass: a value is never read for placeholders again."""
    if isinstance(tpl, str):
        return re.sub(r"\{(\w+)\}", lambda m: values[m.group(1)] if m.group(1) in values else m.group(0), tpl)
    if isinstance(tpl, list):
        return [fill(x, values) for x in tpl]
    if isinstance(tpl, dict):
        return {k: fill(v, values) for k, v in tpl.items()}
    return tpl


def packs_mcp():
    """python -I does not put this directory on sys.path."""
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import packs_mcp as M
    return M


def tool_parts(p, tg):
    """(server entry, allow rules, ask rules, needs credentials, the rule of every tool). Without a name_key only a plain tool name goes into a rule."""
    mcp = tg["mcp"]
    M = packs_mcp()
    key = mcp.get("name_key")
    t = load(p["path"])
    if not isinstance(t["url"], str):
        raise TypeError("url is not a string")
    allow, ask, rules = [], [], []
    for tool, pol in sorted((t.get("tools") or {}).items()):
        if not isinstance(tool, str) or not (M.tool_key_ok(tool) if key is not None else TOOL_RE.match(tool)):
            die("tool %s: tool name %r is not a %s; a rule with a wildcard or quote would defeat the allowlist; refusing"
                % (p["name"], tool, "tool name (letters, digits, _ . - /, 1-128 characters)" if key is not None else
                   "plain name (letters, digits, _ . -, 1-64 characters), and %s writes a name into a rule as it is" % tg["label"]))
        try:
            rule = fill(mcp["rule"], {"server": M.part(key, p["name"]), "tool": M.part(key, tool)}) if mcp["rule"] else None
        except M.McpError as e:
            die("tool %s: %s; refusing" % (p["name"], e))
        if rule:
            rules.append((rule, tool))
        if rule and pol == "always_allow":
            allow.append(rule)
        elif rule and pol == "always_ask":
            ask.append(rule)
    return fill(mcp["entry"], {"url": t["url"], "name": p["name"]}), allow, ask, bool(t.get("vault_ids")), [(r, p["name"], tool) for r, tool in rules]


def one_rule_each(rules):
    """The runtime writes a.b and a_b of one server the same way: a rule made for one would hold for the other, whatever its policy."""
    seen = {}
    for rule, pack, tool in rules:
        if rule in seen:
            die("tool %s: the tools %s and %s get the same permission rule (%s), so a rule for one would hold for the other; keep one of them in the pack; refusing"
                % (pack, "%s of pack %s" % seen[rule] if seen[rule][1] != pack else seen[rule][0], tool, rule))
        seen[rule] = (tool, pack)


def shared_files(servers, allow, ask, tg):
    """{name: bytes}. Without a settings form there is no permission list: the runtime's own default policy applies to every tool."""
    if not servers:
        return {}
    docs = {}
    mcp = {}
    put(mcp, tg["mcp"]["root"], servers)
    docs[tg["mcp"]["file"]] = mcp
    if tg["settings"]:
        st, doc = tg["settings"], {}
        put(doc, st["allow_pointer"], allow)
        put(doc, st["ask_pointer"], ask)
        if pointer_parts(st["deny_pointer"]):
            put(doc, st["deny_pointer"], [])
        docs[st["file"]] = doc
    return {name: toml_dumps(obj) if name == tg["mcp"]["file"] and tg["mcp"].get("format") == "toml" else (json.dumps(obj, indent=2, sort_keys=True) + "\n").encode()
            for name, obj in docs.items()}


def lib_module(name):
    """python -I does not put this directory on sys.path."""
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    return __import__(name)


def role_read_only(name):
    """A role that cannot be read is held to the read-only class, as lib/agent.sh holds it."""
    try:
        return lib_module("role").role_class(name) != "write"
    except Exception:
        return True


def member_lists(conf, project, roles, read_only, form, path_of=None):
    """{pack: tool names} a member may call for at least one of ROLES. A name of the runtime that stands for two tools gives neither."""
    M = packs_mcp()
    out = {}
    for role in roles:
        table = M.tools_of(conf, project, role, form, path_of)
        for name, found in table.items():
            if M.refusal(conf, project, role, bool(read_only.get(role)), name, form, table) is None:
                out.setdefault(found[0].pack, set()).add(found[0].tool)
    return out


def with_lists(servers, every, allowed, lists):
    """A server with an allow list and no tool on it is left out: a runtime may read an empty list as no filter."""
    kept = {}
    for name, entry in servers.items():
        on = sorted(allowed.get(name, ()))
        if lists.get("allow") and not on:
            continue
        if lists.get("allow"):
            put(entry, lists["allow"], on)
        if lists.get("deny"):
            put(entry, lists["deny"], [t for t in sorted(every.get(name, ())) if t not in on])
        kept[name] = entry
    return kept


def run_config(conf, project, roles, read_only, mcp):
    """{"data", "tools", "servers"}, or None when no pack gives a tool. A run never gets a server without a tool list. The caller keeps the bytes out of what it
    prints. Raises ValueError (TomlError) or packs_mcp.McpError."""
    mcp = mcp if isinstance(mcp, dict) else {}
    lists = tool_lists_of(mcp)
    if not lists or mcp.get("format", "json") not in ("json", "toml") or not pointer_parts(mcp.get("root_pointer")) or not isinstance(mcp.get("entry"), dict):
        raise ValueError("the runtime's resources.mcp gives no file a run can be given (a format, a root pointer, an entry and tool lists)")
    M = packs_mcp()
    form = M.form_of(mcp)
    C = lib_module("packs_check")
    copies, seen = tempfile.mkdtemp(prefix="qargi-packs-copy."), {}

    def path_of(name):          # each pack read once: approval, review, tools and endpoint all come from that copy
        if name not in seen:
            try:
                seen[name] = copy_tool(C.item_path(os.path.join(conf, "packs"), "tool", name), copies)
            except ValueError:
                seen[name] = os.path.join(copies, "unreadable", name + ".json")      # no file: the pack gives no tool
        return seen[name]
    try:
        got = member_lists(conf, project, roles, read_only, form, path_of)
        if not got:
            return None
        return run_file(mcp, lists, form, got, {pack: C.read_tool(path_of(pack)) for pack in got})
    finally:
        rmpath(copies)


def run_file(mcp, lists, form, got, docs):
    M = packs_mcp()
    servers, every = {}, {}
    for pack in sorted(got):
        doc = docs[pack]
        if not isinstance(doc, dict) or not isinstance(doc.get("url"), str) or not isinstance(doc.get("tools"), dict):
            raise M.McpError("the tool pack %s cannot be read as a tool pack" % pack)
        servers[pack] = fill(mcp["entry"], {"url": doc["url"], "name": pack})
        every[pack] = [t for t in doc["tools"] if isinstance(t, str)]
    tg = {"mcp": mcp_form(mcp, lists), "settings": None}
    servers = with_lists(servers, every, got, lists)
    data = shared_files(servers, [], [], tg).get(mcp["file"])
    if data is None:
        return None
    return {"data": data, "tools": sorted(M.native(form, p, t) for p in servers for t in got[p]),
            "servers": {p: sorted(got[p]) for p in sorted(servers)}}


def tool_files(inp, tools):
    """(the shared files, the packs that need credentials, {pack: [the tools listed]} or None). Refuses what the format or the rules cannot hold."""
    tg = inp["target"]
    servers, allow, ask, creds, rules, every = {}, [], [], [], [], {}
    for p in tools:
        try:
            server, a, k, cred, named = tool_parts(p, tg)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            die("tool %s: cannot be read as a tool pack (%s); refusing" % (p["name"], e))
        servers[p["name"]] = server
        allow += a
        ask += k
        rules += named
        every[p["name"]] = [t for _, _, t in named]
        if cred:
            creds.append(p["name"])
    one_rule_each(rules)
    listed = None
    lists = tg["mcp"]["lists"] if tools else None
    if lists:
        form = {"rule": tg["mcp"]["rule"], "name_key": tg["mcp"]["name_key"]}
        M = packs_mcp()
        try:     # the union over the roles gives each pack what its own roles may call
            # Compatibility follows this runtime, not member selection; a missing approval must still withhold every tool.
            tables = {}
            for p in tools:
                for t in M.pack_tools(p["path"], p["name"]):
                    for role in p["roles"]:
                        if role != "lead":
                            tables.setdefault(role, {}).setdefault(M.native(form, t.pack, t.tool), []).append(t)
            got = {}
            for role, table in tables.items():
                for name, found in table.items():
                    if M.refusal(lib_module("paths").conf(), inp["project"], role, role_read_only(role), name, form, table) is None:
                        got.setdefault(found[0].pack, set()).add(found[0].tool)
        except M.McpError as e:
            die("the tools a member may call cannot be worked out: %s; refusing" % e)
        allowed = {p["name"]: got.get(p["name"], set()) for p in tools}
        servers = with_lists(servers, every, allowed, lists)
        listed = {n: sorted(allowed[n]) for n in sorted(allowed)}
    try:
        files = shared_files(servers, sorted(allow), sorted(ask), tg)    # sorted, as the check builds them: the runtime's names do not sort as the packs do
    except TomlError as e:
        die("the MCP file %s cannot be written as TOML: %s; refusing" % (tg["mcp"]["file"], e))
    return files, creds, listed


def render(inp, out):
    tg = inp["target"]
    mkdirs(os.path.join(out, tg["skills_dir"]), os.path.dirname(out))
    packs, tools = [], []
    for p in sorted(inp["packs"], key=lambda x: (x["kind"], x["name"])):
        entry = {"kind": p["kind"], "name": p["name"], "sha256": p["sha256"], "roles": sorted(p["roles"]), "files": {}, "modes": {}}
        if p["kind"] == "skill":
            src, dst = p["path"], os.path.join(out, tg["skills_dir"], p["name"])
            for d, dirs, files in os.walk(src):
                dirs.sort()
                for n in dirs:
                    if os.path.islink(os.path.join(d, n)):
                        die("symbolic link in skill %s; refusing" % p["name"])
                for n in sorted(files):
                    f = os.path.join(d, n)
                    if os.path.islink(f):
                        die("symbolic link in skill %s; refusing" % p["name"])
                    if n == SKIP and d == src:
                        continue
                    rel = os.path.relpath(f, src)
                    target = os.path.join(dst, rel)
                    mkdirs(os.path.dirname(target), out)
                    try:
                        with open(f, "rb") as fh:
                            data = fh.read()
                        mode = 0o755 if os.stat(f).st_mode & 0o111 else 0o644
                    except OSError as e:
                        die("cannot read %s in skill %s: %s; refusing" % (rel, p["name"], e.strerror or e))
                    if rel == "SKILL.md":
                        check_front_matter(p["name"], data)
                    with open(target, "wb") as fh:
                        fh.write(data)
                    os.chmod(target, mode)
                    key = os.path.join(tg["skills_dir"], p["name"], rel)
                    entry["files"][key] = sha(data)
                    entry["modes"][key] = "%o" % mode
        else:
            tools.append(p)
        packs.append(entry)
    files, creds, listed = tool_files(inp, tools)
    shared = {}
    for name, data in files.items():
        mkdirs(os.path.dirname(os.path.join(out, name)), out)
        with open(os.path.join(out, name), "wb") as fh:
            fh.write(data)
        os.chmod(os.path.join(out, name), 0o644)
        shared[name] = sha(data)
    return packs, shared, creds, listed


def shadows(inp, packs):
    tg = inp["target"]
    homes = []
    if tg["user_dir"] and inp.get("home"):
        homes.append((tg["user_dir"], os.path.join(inp["home"], tg["user_dir"][2:]) if tg["user_dir"].startswith("~/") else tg["user_dir"]))
    if inp.get("checkout") and os.path.isabs(inp["checkout"]):
        homes.append(("the project checkout's " + tg["skills_dir"], os.path.join(inp["checkout"], tg["skills_dir"])))
    render = os.path.realpath(os.path.join(render_dir(inp["state"], inp["project"], inp["provider"]), tg["skills_dir"])) if inp.get("state") and inp.get("project") and inp.get("provider") else None
    homes = [(lb, d) for lb, d in homes if render is None or os.path.realpath(d) != render]   # a checkout's skills directory linked to the render is the render, not a competitor
    out = []
    for p in packs:
        if p["kind"] != "skill":
            continue
        for label, d in homes:
            if os.path.lexists(os.path.join(d, p["name"])):
                out.append("skill %s is also in %s, which would override or hide the rendered one" % (p["name"], label))
    return out


def identity(manifest):
    """What is rendered, not when."""
    return {k: v for k, v in manifest.items() if k != "generated"}


def binding(inp):
    """What the plan authorizes, including sealed executable content."""
    P = provider_module()
    rt, project = inp["provider"], inp["project"]
    comp = P.compose(rt, "local", project, render=P.render_context(project, rt))
    body = {"base": P.definition_hash(rt), "definition": comp["definition"],
            "extensions": {x: P.extension_hash(x, rt, "local") for x in comp["extensions"]}}
    return {"runtime": rt, "target": P.layout(rt, project=project, render=P.render_context(project, rt))["render_target"],
            "composition": sha(json.dumps(body, sort_keys=True).encode())}


def manifest_binding_problem(inp, manifest, current=False):
    if manifest["project"] != inp["project"]:
        return "manifest belongs to another project"
    expected = binding(inp)
    keys = ("runtime", "target", "composition")
    if not any(k in manifest for k in keys):
        P = provider_module()
        if inp["provider"] != P.provider_of_project(inp["project"], surface="local"):
            return "manifest has no runtime identity for a secondary target"
        # Default-only metadata is accepted only when its paths are ones this definition renders.
        tg = inp.get("target") if isinstance(inp.get("target"), dict) else target_of(inp)
        prefix = tg["skills_dir"] + "/"
        if any(not r.startswith(prefix + p["name"] + "/") for p in manifest["packs"] if p["kind"] == "skill" for r in p["files"]):
            return "manifest skills layout differs from this runtime"
        shared = {x["file"] for x in (tg.get("mcp"), tg.get("settings")) if x}
        if set(manifest.get("files", {})) - shared:
            return "manifest shared resources differ from this runtime"
        return None
    if any(manifest.get(k) != expected[k] for k in (keys if current else ("runtime", "target"))):
        return "manifest runtime, target or composition differs from the selected render"
    if not isinstance(manifest.get("composition"), str) or not re.fullmatch(r"[a-f0-9]{64}", manifest["composition"]):
        return "manifest composition identity is invalid"
    return None


def owned_manifest(inp, live, current=False):
    """Refuses foreign or unsupported secondary metadata before a render is replaced or linked."""
    old = read_manifest(live)
    if old is None:
        try:
            raw = load(os.path.join(live, "MANIFEST.json"))
        except (OSError, ValueError):
            raw = None
        if isinstance(raw, dict) and any(k in raw and raw[k] != v for k, v in {"project": inp["project"], **binding(inp)}.items() if k != "composition"):
            die("manifest belongs to another project, runtime or target; refusing to overwrite or link it")
        if inp["provider"] != provider_module().provider_of_project(inp["project"], surface="local"):
            die("secondary render has no valid manifest; refusing to overwrite or link it")
        return None                 # the default repair route
    why = manifest_binding_problem(inp, old, current=current)
    if why:
        die(why + "; refusing to overwrite or link the render")
    return old


def valid_manifest(m):
    """None when m has the shape, else what is wrong."""
    if not isinstance(m, dict):
        return "the manifest is not a JSON object"
    if m.get("schema") != 1:
        return "schema is not 1"
    if not isinstance(m.get("project"), str):
        return "project is not a string"
    if not isinstance(m.get("packs"), list):
        return "packs is not a list"
    for i, p in enumerate(m["packs"]):
        if not isinstance(p, dict):
            return "packs[%d] is not an object" % i
        for k in ("kind", "name", "sha256"):
            if not isinstance(p.get(k), str):
                return "packs[%d].%s is not a string" % (i, k)
        if not isinstance(p.get("roles"), list) or not all(isinstance(r, str) for r in p["roles"]):
            return "packs[%d].roles is not a list of strings" % i
        for k in ("files", "modes"):
            v = p.get(k, {})
            if not isinstance(v, dict) or not all(isinstance(a, str) and isinstance(b, str) for a, b in v.items()):
                return "packs[%d].%s is not an object of strings" % (i, k)
        if "files" not in p:
            return "packs[%d].files is missing" % i
    f = m.get("files", {})
    if not isinstance(f, dict) or not all(isinstance(a, str) and isinstance(b, str) for a, b in f.items()):
        return "files is not an object of strings"
    return None


def read_manifest(live):
    """None when there is none or it does not have the right shape."""
    mpath = os.path.join(live, "MANIFEST.json")
    if not os.path.isfile(mpath):
        return None
    try:
        m = load(mpath)
    except (ValueError, OSError):
        return None
    return m if valid_manifest(m) is None else None


def token_of(manifest, old):
    return sha(json.dumps([identity(manifest), identity(old) if old else None], sort_keys=True).encode())[:12]


def cmd_prep(inp):
    state, live, base = roots(inp)
    os.makedirs(base, exist_ok=True)


def write_or_die(path, data):
    """Through a symbolic link at path; a failure stops the plan with path as it was."""
    try:
        write_whole(os.path.realpath(path), data)
    except OSError as e:
        die("cannot write %s: %s; it is unchanged and nothing was staged" % (path, e.strerror or e))


def cmd_plan(inp, tokenfile):
    for p in inp["packs"]:
        if p["kind"] == "skill" and p["exists"] and NAME_RE.match(p["name"]) and ".." not in p["name"]:
            refuse_nested(p["path"], p["name"])
    bad = vet(inp, True)
    if bad:
        die("refusing to render:\n  " + "\n  ".join(bad))
    state, live, base = roots(inp)
    os.makedirs(base, exist_ok=True)
    sweep(base, inp["provider"])
    stage = tempfile.mkdtemp(prefix="." + inp["provider"] + ".new.", dir=base)
    copies = tempfile.mkdtemp(prefix="qargi-packs-copy.")
    done = False
    try:
        os.chmod(stage, 0o755)
        private_copies(inp, copies)
        packs, shared, creds, listed = render(inp, stage)
        old = owned_manifest(inp, live) if os.path.lexists(live) else None
        manifest = {"schema": 1, "project": inp["project"], "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "role_scoping": "advisory", "packs": packs, "files": shared, **binding(inp)}
        if old and identity(old) == identity(manifest):
            manifest["generated"] = old.get("generated", manifest["generated"])
        with open(os.path.join(stage, "MANIFEST.json"), "w") as fh:
            fh.write(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        os.chmod(os.path.join(stage, "MANIFEST.json"), 0o644)
        tok = token_of(manifest, old)
        write_or_die(tokenfile + ".stage", json.dumps({"stage": stage, "token": tok}))
        report(inp, live, manifest, old, creds, listed)
        write_or_die(tokenfile, tok)
        done = True
    finally:
        rmpath(copies)
        if not done:
            rmpath(stage)


def report(inp, live, manifest, old, creds, listed=None):
    packs, shared = manifest["packs"], manifest["files"]
    oldp = {(p["kind"], p["name"]): p for p in (old or {}).get("packs", [])}
    newp = {(p["kind"], p["name"]): p for p in packs}
    tg = inp["target"]
    print("%s target for %s -> %s" % (tg["target"], inp["project"], live))
    print("  runtime: %s; project: %s; target: %s" % (tg["runtime"], inp["project"], tg["target"]))
    print("  resources: skills=%s%s%s" % (tg["skills_dir"], "; mcp=" + tg["mcp"]["file"] if tg["mcp"] else "",
                                            "; settings=" + tg["settings"]["file"] if tg["settings"] else ""))
    print("  role scoping is advisory: %s cannot enforce per-role skills; the set is the union over the project's roles" % tg["label"])
    if not old:
        print("  no earlier render")
    changes = 0
    for k in sorted(newp):
        n = newp[k]
        if k not in oldp:
            tag = "added"
        elif (oldp[k]["sha256"] != n["sha256"] or oldp[k]["roles"] != n["roles"] or oldp[k]["files"] != n["files"]
              or oldp[k].get("modes", {}) != n["modes"]):
            tag = "changed"
        else:
            continue
        changes += 1
        print("  %-8s %s %s  sha256 %s  roles %s" % (tag, k[0], k[1], n["sha256"], ",".join(n["roles"])))
        for rel, h in sorted(n["files"].items()):
            print("             %s  %s" % (h[:12], rel))
    for k in sorted(oldp):
        if k not in newp:
            changes += 1
            print("  removed  %s %s  (was sha256 %s)" % (k[0], k[1], oldp[k]["sha256"]))
    if not changes:
        print("  no change in packs" if old else "  no packs enabled")
    files = [tg["mcp"]["file"]] + ([tg["settings"]["file"]] if tg["settings"] else []) if tg["mcp"] else []
    if old and old.get("files") != shared:
        print("  tool files (%s) differ from the last render" % ", ".join(files))
    for k in sorted(newp):
        if k[0] == "tool":
            rule = fill(tg["mcp"]["rule"], {"server": k[1], "tool": "*"}) if tg["mcp"]["rule"] else k[1]
            print("  tool entry: %s  (see %s)" % (rule, " and ".join(files)))
            if listed is not None:
                print("    " + ("tools a member may call: " + ", ".join(listed[k[1]]) if listed.get(k[1]) else
                              "no tool a member may call for its roles, so the server is left out"))
    if creds:
        print("  needs credentials you configure yourself (vault_ids cannot authenticate locally): " + ", ".join(creds))
    for w in shadows(inp, packs):
        print("  WARNING: " + w)
    for note in skipped_notes(inp):
        print("  " + note)


def skipped_notes(inp):
    return ["skipped %s %s: %s" % (s["kind"], s["name"], s["why"]) for s in sorted(inp.get("skipped") or [], key=lambda x: (x["kind"], x["name"]))]


def cmd_swap(inp, stagefile, token):
    state, live, base = roots(inp)
    try:
        info = load(stagefile)
        stage = info["stage"]
    except (OSError, ValueError, KeyError, TypeError):
        die("nothing staged; run the plan first")
    if (os.path.dirname(stage) != base or not stage_re(inp["provider"]).match(os.path.basename(stage))
            or os.path.islink(stage) or not os.path.isdir(stage)):
        die("nothing staged; run the plan first")
    # Only the tree the user approved goes live: its manifest with the live one must hash to the token, and its files must match that manifest.
    try:
        staged = load(os.path.join(stage, "MANIFEST.json"))
    except (OSError, ValueError):
        die("the staged manifest is unreadable; refusing to install it")
    old = owned_manifest(inp, live) if os.path.lexists(live) else None
    if (valid_manifest(staged) is not None or manifest_binding_problem(inp, staged, current=True)
            or info.get("token") != token or token_of(staged, old) != token):
        die("the staged tree is not the one the approved plan describes (or the live render changed since); nothing was installed")
    have, modes, _ = scan(stage)
    want = dict(staged.get("files", {}))
    wmodes = {}
    for p in staged["packs"]:
        want.update(p["files"])
        wmodes.update(p.get("modes", {}))
    if have != want or any(modes[r] != wmodes.get(r, "644") for r in modes):
        die("the staged files differ from the approved manifest; nothing was installed")
    if not os.path.lexists(live):
        os.rename(stage, live)
        return
    try:  # atomic exchange (Linux renameat2 RENAME_EXCHANGE); the old tree ends up at stage
        libc = ctypes.CDLL(None, use_errno=True)
        ok = libc.renameat2(-100, stage.encode(), -100, live.encode(), 2) == 0
    except (OSError, AttributeError):
        ok = False
    if not ok:
        old = stage + ".old"
        rmpath(old) if os.path.lexists(old) else None
        os.rename(live, old)
        os.rename(stage, live)
        stage = old
    rmpath(stage)


def cmd_check(inp):
    state, live, base = roots(inp)
    findings = []
    mpath = os.path.join(live, "MANIFEST.json")
    if not os.path.lexists(live):
        # no render at all is a state of its own, not a broken render
        if inp.get("packs_none"):
            if inp["packs"]:
                print("FAIL packs.none is true, but %d packs reach a role of %s (%s); unlink them or set packs.none false"
                      % (len(inp["packs"]), inp["project"], ", ".join("%s:%s" % (p["kind"], p["name"]) for p in inp["packs"])))
                sys.exit(1)
            print("ok   %s: packs.none is true, the project uses no project packs (nothing to render)" % inp["project"])
        else:
            print("not applied: %s has no render yet (qargi packs apply --target %s %s)" % (inp["project"], inp["target"]["target"], inp["project"]))
        return
    if not os.path.isfile(mpath):
        print("FAIL manifest missing: %s (run: qargi packs apply --target %s %s)" % (mpath, inp["target"]["target"], inp["project"]))
        sys.exit(1)
    try:
        m = load(mpath)
    except (ValueError, OSError):
        print("FAIL manifest is not valid JSON: " + mpath)
        sys.exit(1)
    err = valid_manifest(m)
    if err:
        print("FAIL manifest has the wrong shape: %s (%s)" % (err, mpath))
        print("qargi: the manifest %s is malformed; re-apply to rewrite it" % mpath, file=sys.stderr)
        sys.exit(1)
    findings += ["library: " + b for b in vet(inp, False)]
    why = manifest_binding_problem(inp, m, current=True)
    if why:
        findings.append("manifest: " + why)
    if m["project"] != inp["project"]:
        findings.append("manifest: project is %r, expected %r" % (m["project"], inp["project"]))
    if m.get("role_scoping") != "advisory":
        findings.append("manifest: role_scoping is %r, expected 'advisory'" % (m.get("role_scoping"),))
    mp = {(p["kind"], p["name"]): p for p in m["packs"]}
    cur = {(p["kind"], p["name"]): p for p in inp["packs"]}
    for k in sorted(cur):
        if k not in mp:
            findings.append("enablement: %s %s is enabled now but not in the render" % k)
        else:
            if sorted(cur[k]["roles"]) != mp[k]["roles"]:
                findings.append("enablement: %s %s roles changed (%s -> %s)" % (k + (",".join(mp[k]["roles"]), ",".join(sorted(cur[k]["roles"])))))
            if cur[k]["exists"] and cur[k]["sha256"] != mp[k]["sha256"]:
                findings.append("library: %s %s changed since it was rendered (%s -> %s)" % (k + (mp[k]["sha256"], cur[k]["sha256"])))
    for k in sorted(mp):
        if k not in cur:
            findings.append("enablement: %s %s is rendered but no longer enabled" % k)
    want = dict(m.get("files", {}))
    wmodes = {}
    for p in m["packs"]:
        want.update(p["files"])
        wmodes.update(p.get("modes", {}))
    have, modes, perms = scan(live)
    for rel in sorted(set(want) | set(have)):
        if rel not in have:
            findings.append("rendered: missing file " + rel)
        elif rel not in want:
            findings.append("rendered: extra file " + rel)
        elif have[rel] != want[rel]:
            findings.append("rendered: file differs from the manifest: " + rel)
        elif modes.get(rel, "644") != wmodes.get(rel, "644"):
            findings.append("rendered: mode of %s is %s, the manifest says %s" % (rel, modes.get(rel), wmodes.get(rel, "644")))
    # the library is the one witness the render cannot edit together with its manifest
    for k, p in sorted(cur.items()):
        if k[0] == "skill" and p["exists"] and p["review_ok"]:
            try:
                for rel, h in sorted(lib_hashes(p, inp["target"]).items()):
                    if rel in have and have[rel] != h:
                        findings.append("rendered: file differs from the library copy: " + rel)
            except OSError as e:
                findings.append("library: cannot read skill %s: %s" % (k[1], e.strerror or e))
    tools = [p for p in inp["packs"] if p["kind"] == "tool"]
    if tools and all(p["exists"] and p["review_ok"] for p in tools):
        try:
            for name, data in tool_files(inp, sorted(tools, key=lambda x: x["name"]))[0].items():
                if name in have and have[name] != sha(data):
                    findings.append("rendered: file differs from the library copy: " + name)
        except (SystemExit, OSError, ValueError, KeyError, TypeError):
            findings.append("library: a tool pack cannot be rendered")
    findings += perms
    findings += ["shadowing: " + s for s in shadows(inp, m["packs"])]
    if findings:
        for f in findings:
            print("FAIL " + f)
        skipped_note(inp)
        link_note(inp, live)
        sys.exit(1)
    print("ok   %s: %d packs, rendered tree matches the manifest, nothing shadowed" % (inp["project"], len(mp)))
    skipped_note(inp)
    link_note(inp, live)


def skipped_note(inp):
    """Never a finding."""
    for note in skipped_notes(inp):
        print("note: " + note)


def link_note(inp, live):
    """Never a finding."""
    co = inp.get("checkout") or ""
    if not co or not os.path.isabs(co) or not os.path.isdir(co):
        return
    provider_module()
    from packs_link import linked
    sk = inp["target"]["skills_dir"]
    if not linked(os.path.join(co, sk), os.path.join(live, sk)):
        secondary = inp["provider"] != provider_module().provider_of_project(inp["project"], surface="local")
        print("note: repo %s is not linked to the render (qargi packs link %s%s)" %
              (sk, inp["project"], " --target " + inp["requested_target"] if secondary and inp.get("requested_target") else ""))


def main():
    if len(sys.argv) in (3, 4) and sys.argv[1] == "label":
        P = provider_module()
        try:
            surfaces = P.surfaces_of(sys.argv[2])
            d = P.composed(sys.argv[2], "local" if "local" in surfaces else surfaces[0], sys.argv[3] if len(sys.argv) == 4 else None)
            lb = ((d.get("renderers") or {}).get("packs") or {}).get("label")
            print(lb if isinstance(lb, str) and lb else sys.argv[2])
        except P.ProviderError:
            print(sys.argv[2])
        return
    if len(sys.argv) < 3:
        die("usage: packs_render.py prep|plan|swap|check INPUTS [TOKENFILE | STAGEFILE TOKEN] | label PROVIDER")
    try:
        inp = load(sys.argv[2])
        verb = sys.argv[1]
        prepare(inp)
        if verb == "prep":
            cmd_prep(inp)
        elif verb == "plan" and len(sys.argv) > 3:
            cmd_plan(inp, sys.argv[3])
        elif verb == "swap" and len(sys.argv) > 4:
            cmd_swap(inp, sys.argv[3], sys.argv[4])
        elif verb == "check":
            cmd_check(inp)
        else:
            die("unknown verb or missing argument: " + verb)
    except provider_module().Unsupported as e:
        print("qargi: %s" % e, file=sys.stderr)
        sys.exit(3)
    except provider_module().ProviderError as e:
        die(str(e))
    except OSError as e:
        die("%s: %s" % (e.filename or "file system error", e.strerror or e))


if __name__ == "__main__":
    main()
