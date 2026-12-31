#!/usr/bin/env python3
"""The MCP tools of a role: which tools of its packs it gets, what a runtime calls each, and whether a member may call one.

The one answer for lib/packs_render.py, lib/agent.sh and lib/guard.py. A pack counts only as it was approved. A member never calls an always_ask tool, and
a read-only one only a declared read: always_allow, not write-like, and readOnlyHint true in the approved tool listing."""
import collections
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
NAME_KEYS = {"nonword-underscore": (re.compile(r"[^A-Za-z0-9_-]"), "_")}       # name_key of resources.mcp: (the characters the runtime does not keep, what it writes for each)
PLACEHOLDER = re.compile(r"\{(server|tool)\}")
PACK_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,40}\Z")
SCOPES = ("user", "user-role", "project", "project-role")

Tool = collections.namedtuple("Tool", "pack tool policy read why_not_read unusable")   # unusable: why the pack gives no tool, or None


class McpError(Exception):
    """The links, the answers or a pack cannot be read: the tools of the role are not known."""


def _check():
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import packs_check
    return packs_check


def tool_key_ok(key):
    """The rule of the review, lib/packs_check.py TOOL_KEY."""
    return isinstance(key, str) and _check().TOOL_KEY.match(key) is not None


def form_of(mcp):
    """None when the definition gives no rule with {server} and {tool}. An unknown name_key is kept, since the shape is still the rule's; part() raises for it."""
    if not isinstance(mcp, dict):
        return None
    rule = mcp.get("permission_rule")
    if not isinstance(rule, str) or sorted(set(PLACEHOLDER.findall(rule))) != ["server", "tool"]:
        return None
    return {"rule": rule, "name_key": mcp.get("name_key")}


def part(name_key, text):
    if name_key is None:
        return text
    if not isinstance(name_key, str) or name_key not in NAME_KEYS:
        raise McpError("the runtime's definition writes MCP tool names by a rule this version does not know (resources.mcp.name_key %s)" % json.dumps(name_key))
    rx, to = NAME_KEYS[name_key]
    return rx.sub(to, text)


def native(form, server, tool):
    values = {"server": part(form["name_key"], server), "tool": part(form["name_key"], tool)}
    return PLACEHOLDER.sub(lambda m: values[m.group(1)], form["rule"])


def is_name(form, name):
    if not form or not isinstance(name, str):
        return False
    rx = "".join("(?:.+)" if i % 2 else re.escape(x) for i, x in enumerate(re.split(r"(\{server\}|\{tool\})", form["rule"])))
    return re.fullmatch(rx, name, re.S) is not None


def is_claimed(form, name):
    """Also a name that only starts as the rule does (mcp__kb under mcp__{server}__{tool}): no pack gives such a name, so the guard refuses it, never passes it."""
    if is_name(form, name):
        return True
    if not form or not isinstance(name, str):
        return False
    prefix = PLACEHOLDER.split(form["rule"], 1)[0]
    return bool(prefix) and name.startswith(prefix)


def _load(path, what):
    try:
        with open(path, "rb") as f:
            return json.loads(f.read().decode("utf-8"))
    except (OSError, ValueError, RecursionError) as e:
        raise McpError("%s cannot be read (%s)" % (what, getattr(e, "strerror", None) or type(e).__name__))


def reaches(link, project, role):
    s = link.get('scope')
    return (s == 'user' or s == 'user-role' and link.get('role') == role
            or s == 'project' and link.get('project') == project
            or s == 'project-role' and link.get('project') == project and link.get('role') == role)


def effective(conf, project, role):
    """As `effective` of lib/packs.sh lists them: keep the two alike."""
    links_file = os.path.join(conf, "packs", "links.json")
    if not os.path.exists(links_file):
        return []
    links = _load(links_file, "the links of the pack library")
    links = links.get("links") if isinstance(links, dict) else None
    if not isinstance(links, list) or not all(isinstance(x, dict) for x in links):
        raise McpError("the links of the pack library are not a list of links")
    off = []
    answers = os.path.join(conf, "projects", project + ".json")
    if os.path.isfile(answers):
        doc = _load(answers, "the answers of project %s" % project)
        roles = doc.get("roles") if isinstance(doc, dict) else None
        r = roles.get(role) if isinstance(roles, dict) else None
        off = r.get("packs_off") if isinstance(r, dict) else None
        if off is None or off is False:
            off = []
        if not isinstance(off, list):
            raise McpError("roles.%s.packs_off of project %s is not a list" % (role, project))
    got = set()
    for x in links:
        if reaches(x, project, role):
            if isinstance(x.get("pack"), str):
                got.add(x["pack"])
    return sorted(e for e in got if e not in off)


def tools_of(conf, project, role, form, path_of=None):
    """{the runtime's name: [Tool, ...]}; a name with more than one is ambiguous and is refused. A pack that is missing, changed or fails review has `unusable` set.
    PATH_OF(name) is the file a pack's facts are read from (a private copy); default the library's."""
    C = _check()
    packs = os.path.join(conf, "packs")
    table = {}
    for e, kind, name, skip in C.usable(effective(conf, project, role), project, "local", packs, conf):
        if kind != "tool" or skip is not None or not PACK_NAME.match(name):
            continue                                   # not attached: the project's local runtime cannot use the pack
        p = path_of(name) if path_of else C.item_path(packs, "tool", name)
        for tool in pack_tools(p, name):
            table.setdefault(native(form, name, tool.tool), []).append(tool)
    return table


def pack_tools(path, name):
    """Selection and role membership stay with the caller."""
    C = _check()
    unusable = None
    if not os.path.isfile(path) or os.path.islink(path):
        return []
    want = C.approved_of(path)
    if not want or want != C.content_hash(path):
        unusable = "changed since it was approved (qargi tool seal %s)" % name
    elif C.review("tool", path)[1] != 0:
        unusable = "fails its review (qargi tool show %s)" % name
    doc = C.read_tool(path)
    tools = doc.get("tools") if isinstance(doc, dict) else None
    if not isinstance(tools, dict):
        return []
    hints = C.tool_list_of(path)
    if hints is C.BAD:                             # failed review: nothing in it is a declared read
        hints = {"tools": {}}
    out = []
    for key, policy in tools.items():
        if not C.TOOL_KEY.match(key):
            continue
        why = None
        if policy != "always_allow":
            why = "its policy is %s, and only an always_allow tool is a declared read" % (policy if isinstance(policy, str) else "not a policy")
        elif C.write_like(key):
            why = "its name is write-like"
        elif hints is None:                        # a read-like name never stands in for the listing: only the server says what reads
            why = "no tool listing of the server was approved with the pack, so nothing says it reads (qargi tool seal %s --tool-list FILE)" % name
        elif hints["tools"].get(key) != "read-only":
            why = "the server's tool listing the pack was approved with does not mark it read-only (readOnlyHint)"
        out.append(Tool(name, key, policy, why is None, why, unusable))
    return out


PLAIN_NAME = re.compile(r"[A-Za-z0-9_./:@-]+\Z")


def shown(name):
    """The name comes with the call: a newline or an escape in it must stay on the line of the refusal."""
    return name if isinstance(name, str) and PLAIN_NAME.match(name) else json.dumps(name, ensure_ascii=True)


def refusal(conf, project, role, read_only, name, form, table=None):
    """Why a member may not call the tool NAME (the runtime's name), or None when it may."""
    try:
        found = (tools_of(conf, project, role, form) if table is None else table).get(name, [])
    except McpError as e:
        return "%s, so the tools of the role %s of %s are not known" % (e, role, project)
    if not found:
        return ("%s is not a tool of a tool pack linked to the role %s of %s (qargi tool effective %s %s lists the packs); a member calls only the MCP "
                "tools its role was given" % (shown(name), role, project, project, role))
    if len(found) > 1:
        return ("%s stands for more than one tool of the role %s of %s (%s): the runtime writes their names the same way, so the call cannot be judged"
                % (shown(name), role, project, ", ".join("%s of pack %s" % (t.tool, t.pack) for t in found)))
    t = found[0]
    if t.unusable:
        return "the tool pack %s %s, so its tools are not available to a member" % (t.pack, t.unusable)
    if t.policy == "always_ask":
        return ("the tool %s of pack %s is always_ask: it waits for a person's answer, and a member runs unattended" % (t.tool, t.pack))
    if read_only and not t.read:
        return ("under the read-only class only a declared read of a tool pack is called, and the tool %s of pack %s is not one: %s"
                % (t.tool, t.pack, t.why_not_read))
    return None


def member_tools(conf, project, roles, read_only, form):
    """The names a member may call for at least one of ROLES. read_only: {role: True when it is of the read-only class}."""
    names = set()
    if not form:
        return []
    for role in roles:
        table = tools_of(conf, project, role, form)
        names.update(n for n in table if refusal(conf, project, role, bool(read_only.get(role)), n, form, table) is None)
    return sorted(names)
