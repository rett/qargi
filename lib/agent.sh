#!/usr/bin/env bash
# Members: the local agents that do the work, named by you. qargi ships one neutral member definition (agents/member.json and
# agents/member.body.md, no word of any runtime); `add` renders it through the renderers.agent data of the project's local runtime (lib/render.py)
# under the name you choose, with the roles it serves (build, write, review, test and yours; a task block carries the role's text).
# The members are recorded in ~/.qargi/config/agents.json, keyed by project ({"schema": 2, "projects": {P: {NAME: record}}}), with the hash of the
# file and of what it was rendered from, and the render itself is kept in the configuration directory, config/agents/P/NAME.EXT: the
# canonical copy, outside every repository, that the runtime's file is written from. `list` and `models` show MISSING when the runtime's
# file is gone, STALE when the copy is gone or the definition, the catalog or the body changed since the render, and DRIFT when the
# runtime's file was edited by hand; each names the fix (qargi agent refresh NAME --project P). A name is unique within its project, so
# two projects can each have a worker.
#
#   agent.sh add NAME [--roles build,write,review,test] [--model M] [--effort E] --project P
#   agent.sh list [--project P]            also stores, per project listed, the time and each member's STALE or DRIFT in STATE/agent-states.json
#                                          (what the lead card's line "members STALE or DRIFT as of TIME" reads; a failed write is ignored, and a caller with DA_NOSETUP set, qargi doctor, writes nothing)
#                                          and on standard error, read only (lib/agent_copies.py), a warning line for a user-level agent file that bears a member's name
#                                          and for a git worktree of a project that has no project agents directory
#   agent.sh rename OLD NEW [--project P]
#   agent.sh refresh NAME [--project P]    re-render a member from the current definition, keeping its name, roles, model and effort;
#                                          writes the copy in config and the runtime's file again (a missing file comes back)
#
# NAME in rename, refresh and remove is looked up in --project, else the project in effect (exit 2 when it lacks NAME), else, with none in effect,
# the one project that has it (two or more: exit 2).
# Every member belongs to a project (there are no user-level members). Its file goes where the runtime's definition links the project's agents
# (resources.agents.link.project): entry-symlinks, dir-symlink or copy: into the project's member render under ~/.qargi (state/render/P/RUNTIME.agents),
# which `qargi project link P --resource agents` links into the checkout; none: straight into the checkout's agents directory, hidden from git
# by its own line of the repository's exclude file (lib/checkout_exclude.py), written before the file and removed with it by rename and remove;
# a path the repository tracks is refused (checkout-tracked-conflict) and nothing is written over it.
# Nothing is ever written to a runtime's user-level directory (for Claude Code ~/.claude/agents); a file there that bears a member's name is only reported (list, doctor).
#   agent.sh models [--project P] [--json]     the bases, the profiles (shipped and the project's), the members and what is wrong with them
#   agent.sh remove NAME [--project P]
#   agent.sh for ROLE [--profile P] [--runtime NAME] [--project P] [--json]     the member of the project, model and effort for ROLE under a profile: dispatch spawns it
#                                                              The profile is resolved in a runtime, chosen in this order: --runtime, the `runtime` of the profile, the project's
#                                                              own; it must be the project's own or one of models.extra_runtimes.local (runtime-not-enabled). Only a project that
#                                                              has extra runtimes sees the runtime named: a fifth word of the line and the key `runtime` of the JSON; agent models
#                                                              then has a RUNTIME column and resolves each profile in its own.
#   agent.sh for ROLE [--profile P] --surface cloud --project P [--opt-in] [--json]     the same for the cloud: the registered instance
#                                                              (<project>-worker or -reviewer), its model id and effort
. "$(dirname "$0")/lib.sh"

root=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)
DEFAULTS=$root/lib/model-defaults.json   # the one table: the bases (one per guard class) and the profiles (a base, a tier and an effort each)

# The provider definitions are read through lib/provider.py (the shipped ones and the library's), never as files. The member
# renderer is that module's neighbour, lib/render.py. This program runs isolated; AGENT_PY holds it, apy runs it.
AGENT_PY=$(cat <<'PYEOF'
# The member renderer, run by lib/agent.sh as: python3 -I -c "$AGENT_PY" LIBDIR VERB ARGS...  (stdlib only, isolated)
#   pdesc PROV SURFACE                                the runtime on a surface, as provider.summary() gives it: tiers, aliases, effort, model_pattern, reserved_names, adapter
#   own PROJECT SURFACE CONF CACHE                    the runtime of the project on the surface; its summary and dispatch mode are kept in the directory CACHE
#   names                                             the providers that have a definition, one per line
#   dmode PROV [PROJECT]                              the local dispatch mode; with PROJECT, also validate its extension composition
#   runtimes PROJECT                                  {primary, extra}: the project's own runtime on the local surface and the extra ones (provider.local_runtimes_of)
#   rtverdict PROJECT NAME                            ok, or why NAME cannot be an extra runtime of the project (provider.runtime_verdict)
#   render PROV NAME ABILITIES CLASS MODEL EFFORT [PROJECT]
#                                                     the member file the runtime of PROV renders: {runtime, path, content, sha256, inputs_hash, notes, agents}
#                                                     With a PROJECT the runtime is the one composed with the extensions the project enabled (its
#                                                     renderer and agents resource, and the extensions in the inputs hash); without, the runtime's own
#   current PROJECT RUNTIME REPO COPIES_DIR           verify the selected member (resolution on stdin) in the active checkout
#   put BASE FILE                                     standard input into FILE, below the directory BASE: every directory between them is
#                                                     opened (or made) without following a link, the bytes go to a temporary name made
#                                                     exclusively in FILE's directory and that is renamed onto FILE (a link at FILE is
#                                                     replaced, never written through)
#   states MEMBERS_FILE ROLE_CLASSES_JSON COPIES_DIR  {"PROJECT/NAME": [MISSING | STALE | DRIFT ...]}: the runtime's file against the render on
#                                                     record, the copy under COPIES_DIR/PROJECT against it, and the record against what the
#                                                     runtime would render today
import contextlib
import hashlib
import io
import json
import os
import re
import sys

LIB = sys.argv[1]
sys.path.insert(0, LIB)
import provider as P  # noqa: E402
import render as R  # noqa: E402

AGENTS = os.path.join(os.path.dirname(LIB), "agents")


class Fail(Exception):
    pass


def render_runtime(prov, project=None):
    """The runtime whose definition renders the members of PROV (lib/provider.py member_runtime). Fail when there is none, or more than one."""
    try:
        return P.member_runtime(prov, project)
    except P.NoMemberRuntime as e:
        raise Fail(str(e))


def guard_command(rt, cls, project=None, abilities=()):
    """The hook command of a member: only the default runtime may omit its name, even if another uses the same protocol. Always name the
    project and the roles of the member (a member file is rendered for one project, so it carries that one). The guard reads from them whether the
    member sandbox holds the member, with no run to fall back on (a call that finds no run is refused), and holds an MCP call, which names no path
    the guard could find the run by, to the tool packs of those roles. A hook command that names no project is an older member file: in a member's
    run the guard refuses every call of it until the member is refreshed."""
    cmd = "qargi __guard"
    try:
        import guard
        plain = rt == guard.DEFAULT_RUNTIME and guard.hook_of(rt) == guard.DEFAULT_HOOK
    except Exception:
        plain = False
    if not plain:
        cmd += " --provider " + rt
    if project and abilities:
        cmd += " --project %s --roles %s" % (project, ",".join(abilities))
    return cmd + (" --class read-only" if cls == "read-only" else "")


def mcp_tools(doc, project, abilities):
    """The MCP tools the member's roles may call, under the runtime's own names (lib/packs_mcp.py member_tools): the tools of the tool packs that
    reach those roles of the project, without the ones a member is never let call. None without a project, for a runtime whose definition gives no
    MCP tool names, and when no tool pack reaches the roles."""
    if not project:
        return []
    import packs_mcp
    import paths
    import role

    def read_only(a):
        try:
            return role.role_class(a) != "write"
        except Exception:                                # a role that cannot be read is held to the read-only class
            return True
    try:
        return packs_mcp.member_tools(paths.conf(), project, abilities, {a: read_only(a) for a in abilities},
                                      packs_mcp.form_of((doc.get("resources") or {}).get("mcp")))
    except (packs_mcp.McpError, OSError, ValueError) as e:   # the links, the answers or a pack cannot be read: no member is rendered from a guess
        raise Fail("the MCP tools of the member cannot be worked out: %s" % e)


def render_member(prov, name, abilities, cls, model, effort, project=None):
    rt = render_runtime(prov, project)
    comp = P.compose(rt, "local", project) if project else None
    doc = comp["definition"] if comp else P.definition(rt, "local")
    spec = doc["renderers"]["agent"]
    if spec.get("engine", "map") != "map":
        raise Fail("the member renderer of %s is a '%s' renderer; only the map engine renders members for now" % (rt, spec.get("engine")))
    res = doc.get("resources") or {}
    ag = res.get("agents")
    if not isinstance(ag, dict) or not ag.get("project_dir"):
        raise Fail("the runtime %s keeps no agent files (its definition has no resources.agents), so it cannot serve members" % rt)
    with open(os.path.join(AGENTS, "member.json"), encoding="utf-8") as f:
        meta = json.load(f)
    with open(os.path.join(AGENTS, meta["body"]), encoding="utf-8") as f:
        body = f.read()
    models = P.models_of(rt, "local")
    tier = next((t for t in P.TIERS if model in (models["tiers"][t].get("alias"), models["tiers"][t]["model"])), None)

    def resolve(kind, value, definition):
        if kind == "effort":
            return models["effort"].get(value)
        if kind == "model":
            return P.model_for(models, value) if value in models["tiers"] else None
        raise R.RenderError("no resolver for %r" % kind)
    tools, mcp = meta["tools"], mcp_tools(doc, project, abilities)
    if mcp:
        # the MCP tools join the tool list under the names the runtime gives them: each is an optional tool whose native name the tool map of the
        # renderer is given here (the spec is part of the inputs hash, so a change of the role's tool packs makes the member STALE)
        tools = dict(tools, optional=list(tools.get("optional") or []) + ["mcp:" + n for n in mcp])
        spec = json.loads(json.dumps(spec))
        for f in spec["fields"]:
            if isinstance(f.get("tool_map"), dict):
                f["tool_map"].update({"mcp:" + n: n for n in mcp})
    inst = {"name": name, "description": meta["description"].replace("{abilities}", ", ".join(abilities)), "abilities": list(abilities),
            "class": cls, "tier": tier, "model": model, "effort": effort or None, "tools": tools,
            "barrier": {"class": cls, "guard_command": guard_command(rt, cls, project, abilities)},
            "body": body.replace("{skills_dir}", (res.get("skills") or {}).get("project_dir") or "skills")}
    try:
        extra = {"runtime": rt, "definition": P.definition_hash(rt)}
        if comp and comp["extensions"]:                  # a changed extension makes the render STALE; a project with none keeps the hash it always had
            extra["extensions"] = {x: P.extension_hash(x, rt, "local") for x in comp["extensions"]}
        out = R.render_map(inst, spec, resolver=resolve, extra=extra)
    except R.RenderError as e:
        raise Fail("the member cannot be rendered for %s: %s" % (rt, e))
    out["runtime"] = rt
    out["agents"] = {"project_dir": ag["project_dir"], "user_dir": ag.get("user_dir"), "link": ag.get("link")}
    return out


def sha256_of(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def current_member(project, runtime, repo, copies, selection):
    """Check the selected registration and the file the session will load."""
    import linker
    import paths
    import project_link

    rec, out = selection["record"], selection["out"]
    if rec.get("provider") != runtime:
        return False
    # Reproduce the installed definition before per-dispatch overrides.
    now = render_member(runtime, out["member"], rec["roles"], out["class"],
                        rec.get("model") or "", rec.get("effort") or "", project)
    path, digest = now["path"], now["sha256"]
    if now["runtime"] != runtime or rec.get("render") != dict(path=path, hash=digest, inputs_hash=now["inputs_hash"]):
        return False
    agents = now["agents"]
    directory = os.path.join(repo, agents["project_dir"])
    if (agents.get("link") or {}).get("project", "none") != "none":
        directory = project_link.members_dir(paths.state(), project, runtime)
    registered = os.path.join(directory, path)
    # Shell concatenation in agents_dir can double a separator after repo.path.
    # Keep every component literal, including .. across a possible link.
    recorded = rec.get("file")
    if (not isinstance(recorded, str) or re.sub(r"/+", "/", recorded) != re.sub(r"/+", "/", registered)
            or os.path.islink(registered)):
        return False
    # Direct installations also need a matching file in a linked worktree.
    active = os.path.join(linker.resolve_checkout(repo), agents["project_dir"], path)
    files = {registered, os.path.join(copies, project, path), active}
    return all(os.path.isfile(f) and sha256_of(f) == digest for f in files)


def states(members_file, rc, copies):
    """MISSING: the runtime's file is not there. DRIFT: it is, but not as rendered (edited by hand). STALE: the copy in config is gone or is
    not the render on record, nothing is on record, or the runtime would render something else today."""
    with open(members_file, encoding="utf-8") as f:
        members = json.load(f)
    out = {}
    for project, name, rec in ((p, n, r) for p, ms in (members.get("projects") or {}).items() for n, r in ms.items()):
        key = project + "/" + name
        st, r, f = [], rec.get("render"), rec.get("file") or ""
        if not os.path.isfile(f):
            out[key] = ["MISSING"]
            continue
        r = r if isinstance(r, dict) else {}
        if r.get("hash") and sha256_of(f) != r["hash"]:
            st.append("DRIFT")
        ab = rec.get("roles") or []
        cls = "read-only" if ab and all(rc.get(a) == "read-only" for a in ab) else "write"
        try:
            if not (r.get("inputs_hash") and r.get("hash") and r.get("path")) or not rec.get("provider"):
                raise Fail("no render is recorded")
            copy = os.path.join(copies, project, r["path"])
            if not os.path.isfile(copy) or sha256_of(copy) != r["hash"]:
                raise Fail("the copy in config is gone or changed")
            now = render_member(rec["provider"], name, ab, cls, rec.get("model") or "", rec.get("effort") or "", project)
            if now["inputs_hash"] != r["inputs_hash"]:
                raise Fail("the inputs changed")
        except (Fail, P.ProviderError):
            st.insert(0, "STALE")
        out[key] = st
    return out


def put(base, path, data):
    import linker
    rel = os.path.relpath(path, base)
    if rel == "." or rel == ".." or rel.startswith("../") or os.path.isabs(rel):
        raise Fail("%s is not below %s; nothing was written" % (path, base))
    parts = rel.split("/")
    try:
        pfd = linker.open_parent(os.path.realpath(base), parts[:-1], create=True)
    except (linker.Refused, OSError) as e:
        raise Fail("cannot write %s: %s; nothing was written" % (path, e))
    tmp, made = ".%s.qargi-tmp.%d" % (parts[-1], os.getpid()), False
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o666, dir_fd=pfd)
        made = True
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view):]
            os.fsync(fd)
        finally:
            os.close(fd)
        os.rename(tmp, parts[-1], src_dir_fd=pfd, dst_dir_fd=pfd)
    except OSError as e:
        if made:
            try:
                os.unlink(tmp, dir_fd=pfd)
            except OSError:
                pass
        raise Fail("cannot write %s: %s" % (path, e.strerror or e))
    finally:
        os.close(pfd)


def own_runtime(project, surface, conf, cache):
    """provider of PROJECT, and in the directory cache what the caller asks of that runtime next: its summary (RUNTIME.SURFACE) and its
    dispatch mode (RUNTIME.mode). What cannot be read is not kept: the caller's own question then says why."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = P.main(["of", project, "--conf", conf, "--surface", surface])
    name = out.getvalue()
    sys.stdout.write(name)
    if rc == 0 and P.NAME_RE.match(name.rstrip("\n")):
        try:
            keep = {surface: json.dumps(P.summary(name.rstrip("\n"), surface)) + "\n"}
            if surface == "local":
                keep["mode"] = ((P.composed(name.rstrip("\n"), "local").get("dispatch") or {}).get("mode") or "") + "\n"
            for what, text in keep.items():
                at = os.path.join(cache, name.rstrip("\n") + "." + what)
                with open(at + ".tmp", "w") as f:
                    f.write(text)
                os.replace(at + ".tmp", at)
        except Exception:                 # the question of its own (pdesc, dmode) reports it
            pass
    return rc


def main(argv):
    verb, a = argv[2], argv[3:]
    try:
        if verb == "pdesc" and len(a) == 2:
            print(json.dumps(P.summary(a[0], a[1])))
        elif verb == "own" and len(a) == 4:
            return own_runtime(*a)
        elif verb == "names" and not a:
            print("\n".join(P.names()))
        elif verb == "runtimes" and len(a) == 1:
            own, extra = P.local_runtimes_of(a[0])
            print(json.dumps({"primary": own, "extra": extra}))
        elif verb == "rtverdict" and len(a) == 2:
            print(P.runtime_verdict(a[0], a[1]))
        elif verb == "dmode" and len(a) in (1, 2):
            print((P.composed(a[0], "local", (a[1] if len(a) == 2 else "") or None).get("dispatch") or {}).get("mode") or "")
        elif verb == "render" and len(a) in (6, 7):
            print(json.dumps(render_member(a[0], a[1], [x for x in a[2].split(",") if x], a[3], a[4], a[5], (a[6] if len(a) == 7 else "") or None)))
        elif verb == "current" and len(a) == 4:
            try:
                return 0 if current_member(*a, json.load(sys.stdin)) else 1
            except (OSError, ValueError):
                return 1
        elif verb == "put" and len(a) == 2:
            put(a[0], a[1], sys.stdin.buffer.read())
        elif verb == "states" and len(a) == 3:
            print(json.dumps(states(a[0], json.loads(a[1]), a[2])))
        else:
            raise Fail("usage: agent.sh internal call %s" % verb)
    except (Fail, P.ProviderError) as e:
        print("qargi: %s" % e, file=sys.stderr)
        return 1
    return 0


sys.exit(main(sys.argv))
PYEOF
)
apy() { python3 -I -c "$AGENT_PY" "$root/lib" "$@"; }
PCACHE=$(mktemp -d); trap 'rm -rf "$PCACHE"' EXIT   # a provider is read once per run, however many subshells ask
pdesc() { # runtime surface -> its summary on that surface: tiers (ids), aliases, effort, model_pattern, reserved_names, adapter (lib/provider.py summary)
  [ -s "$PCACHE/$1.$2" ] || apy pdesc "$1" "$2" > "$PCACHE/$1.$2.tmp" || return 1
  [ -s "$PCACHE/$1.$2" ] || mv "$PCACHE/$1.$2.tmp" "$PCACHE/$1.$2"
  cat "$PCACHE/$1.$2"
}
dmode() { # runtime -> its local dispatch mode, without a project's extensions (kept with the summary, see own_runtime)
  if [ -s "$PCACHE/$1.mode" ]; then cat "$PCACHE/$1.mode"; else apy dmode "$1"; fi
}

verb=${1:-}; shift || true
POS=() ROLES='' MODEL='' EFFORT='' PROJ='' JSON='' PROFILE='' SURFACE='' OPTIN='' RUNTIME=''
while [ $# -gt 0 ]; do
  case $1 in
    --roles) need_val "$1" $#; ROLES=$2; shift 2;;
    --model) need_val "$1" $#; MODEL=$2; shift 2;;
    --effort) need_val "$1" $#; EFFORT=$2; shift 2;;
    --project) need_val "$1" $#; PROJ=$2; shift 2;;
    --profile) need_val "$1" $#; PROFILE=$2; shift 2;;
    --runtime) need_val "$1" $#; RUNTIME=$2; shift 2;;
    --json) JSON=1; shift;;
    --surface) need_val "$1" $#; SURFACE=${2:-}; shift 2;;
    --opt-in) OPTIN=1; shift;;
    -*) usage_die "unknown option $1";;
    *) POS+=("$1"); shift;;
  esac
done
[ -z "$RUNTIME" ] || [ "$verb" = for ] || usage_die "--runtime: only qargi agent for takes it"

valid_name() { # name provider -> dies with the rule (the reserved names are the provider's)
  local n=$1 b lc p=$2
  printf '%s' "$n" | grep -Eq '^[a-z0-9]+(-[a-z0-9]+)*$' && [ "${#n}" -le 40 ] \
    || die "'$n' is not a member name: kebab-case, lower-case letters, digits and single '-' (at most 40)"
  lc=$(printf '%s' "$n" | tr '[:upper:]' '[:lower:]')
  for b in $(pdesc "$p" local | jq -r '.reserved_names[]'); do
    [ "$lc" != "$b" ] || die "'$n' is a built-in agent type of the provider; choose another name"
  done
  if [ "$n" = lead ] || valid_role "$n"; then die "'$n' is a role; name the member after itself, for example forge or scribe"; fi
}

repo_path() { # project -> its local repository (dies when the answers name none)
  local f=$DA_CONF/projects/$1.json rp
  [ -f "$f" ] || die "no stored answers for $1"
  rp=$(jq -r '.repo.path // ""' "$f"); rp=${rp/#\~/$HOME}
  [ -n "$rp" ] && [ -d "$rp" ] || die "--project $1: its answers name no local repository (repo.path)"
  echo "$rp"
}

link_mode() { # rendered-json -> how the runtime's definition links the project's agents (entry-symlinks, dir-symlink, copy or none)
  jq -r '.agents.link.project // "none"' <<<"$1"
}

agents_dir() { # project rendered-json -> the directory the definition goes to: the project's member render when the definition links the project's
  # agents (project link puts them in the checkout), else the checkout's agents directory
  local d
  if [ "$(link_mode "$2")" != none ]; then python3 -I "$root/lib/project_link.py" members-dir "$1" "$(jq -r .runtime <<<"$2")"; return; fi
  d=$(jq -r '.agents.project_dir' <<<"$2"); echo "$(repo_path "$1")/$d"
}

need_project() { # verb project-or-empty: a member belongs to a project, and its definition is written for it (exit 2)
  [ -n "$2" ] || { echo "qargi: $1 writes the definition of a member: give --project NAME (the project it belongs to; its definition goes where the runtime links the project's agents)" >&2; exit 2; }
}

member_project() { # name -> the project whose member NAME is: --project, else the project in effect (which must have NAME), else the one project that has it
  # when none is in effect (a name two or more projects hold, with none named or in effect, is exit 2 and lists them). A project in effect that lacks
  # NAME is never skipped over: the verb would act on another project's member from inside this checkout
  local n=$1 held cur
  if [ -n "$PROJ" ]; then
    jq -e --arg p "$PROJ" --arg n "$n" '.projects[$p][$n] != null' "$MEMBERS_FILE" >/dev/null || die "no member named $n in project $PROJ (qargi agent list)"
    echo "$PROJ"; return 0
  fi
  held=$(jq -r --arg n "$n" '(.projects // {}) | to_entries[] | select(.value[$n] != null) | .key' "$MEMBERS_FILE")
  [ -n "$held" ] || die "no member named $n (qargi agent list)"
  cur=$(infer_project)
  if [ -n "$cur" ]; then
    grep -qx -- "$cur" <<<"$held" && { echo "$cur"; return 0; }
    echo "qargi: no member named $n in project $cur, the project in effect; it is a member of $(tr '\n' ' ' <<<"$held" | sed 's/ $//; s/ /, /g'): give --project NAME" >&2
    exit 2
  fi
  if [ "$(wc -l <<<"$held")" != 1 ]; then
    echo "qargi: $n is a member of more than one project ($(tr '\n' ' ' <<<"$held" | sed 's/ $//; s/ /, /g')): give --project NAME" >&2
    exit 2
  fi
  echo "$held"
}

link_note() { # project rendered-json file: a member in the project's member render is seen by the checkout once project link has linked it
  local co d
  [ "$(link_mode "$2")" != none ] || return 0
  co=$(repo_path "$1" 2>/dev/null) || return 0
  d=$(jq -r '.agents.project_dir' <<<"$2")
  [ "$(readlink -f "$co/$d/$(basename "$3")" 2>/dev/null)" != "$(readlink -f "$3")" ] || return 0
  echo "qargi: note: the checkout $co does not see this file yet: qargi project link $1 --resource agents (run it inside each worktree that should have it)" >&2
}

# UNDO holds what a verb changed before the registry, its last step, three words each; the exit trap takes it back, the last change first. A file set aside
# is a second name of it, so putting it back needs no space on a full disk.
#   new FILE -   |   dir DIR -   |   held FILE ASIDE   |   line PROJECT FILE (in the exclude file)
UNDO=()
put_back() {
  local i k a b
  for ((i = ${#UNDO[@]} - 3; i >= 0; i -= 3)); do
    k=${UNDO[i]} a=${UNDO[i+1]} b=${UNDO[i+2]}
    case $k in
      new) rm -f -- "$a" || echo "qargi: $a is left over: delete it" >&2;;
      dir) rmdir -- "$a" 2>/dev/null || true;;
      held) if [ "$b" -ef "$a" ]; then rm -f -- "$b"; else mv -f -- "$b" "$a"; fi || echo "qargi: $a could not be put back: it is kept as $b" >&2;;
      line) unhide_in_git "$a" "$b" taken-back;;
    esac
  done
  UNDO=()
}
settled() { # the registry has it: what was set aside goes
  local i
  for ((i = 0; i < ${#UNDO[@]}; i += 3)); do
    [ "${UNDO[i]}" != held ] || rm -f -- "${UNDO[i+2]}" || echo "qargi: note: ${UNDO[i+2]} is left over: delete it" >&2
  done
  UNDO=()
}
set_aside() { # file: it stays as it is, and put_back can restore it
  local t; t=$(dirname "$1")/.$(basename "$1").qargi-undo.$$
  ln -P -- "$1" "$t" 2>/dev/null || cp -pP -- "$1" "$t" || { rm -f -- "$t"; fail "$1 could not be set aside; nothing was changed"; }
  UNDO+=(held "$1" "$t")
}
take_away() { # file-or-nothing: gone, until put_back
  [ -n "$1" ] && { [ -e "$1" ] || [ -L "$1" ]; } || return 0
  set_aside "$1"
  rm -f -- "$1" || fail "$1 could not be removed; nothing was changed"
}
trap 'put_back; rm -rf "$PCACHE"' EXIT
will_write() { # file
  local d made=()
  if [ -e "$1" ] || [ -L "$1" ]; then set_aside "$1"; return; fi
  d=$(dirname "$1")
  while [ ! -e "$d" ]; do made=(dir "$d" - ${made[@]+"${made[@]}"}); d=$(dirname "$d"); done
  UNDO+=(${made[@]+"${made[@]}"} new "$1" -)
}

hide_in_git() { # verb project rendered-json: a definition the runtime reads in the checkout (link none) gets its own exact line in the
  # repository's exclude file (lib/checkout_exclude.py), before the file is written: a path the repository tracks is refused there
  # (checkout-tracked-conflict, exit 1) and nothing is written, neither the line nor the file
  local repo rel ex line had=1
  [ "$(link_mode "$3")" = none ] || return 0
  repo=$(repo_path "$2") || exit 1
  rel=$(jq -r '.agents.project_dir + "/" + .path' <<<"$3")
  if ex=$(python3 -I "$root/lib/checkout_exclude.py" file "$repo" 2>/dev/null) && line=$(python3 -I "$root/lib/checkout_exclude.py" line "$rel" 2>/dev/null); then
    grep -qxF -e "$line" -- "$ex" 2>/dev/null || had=''
  fi
  python3 -I "$root/lib/checkout_exclude.py" add --verb "$1" --project "$2" "$repo" "$rel" || exit $?
  [ -n "$had" ] || UNDO+=(line "$2" "$repo/$rel")
}

refuse_if_tracked() { # verb project file: a file in the checkout that the repository tracks is neither removed nor written over
  # (checkout-tracked-conflict, exit 1, before anything changes); a file outside the checkout has nothing to ask
  local repo rel
  [ -n "$3" ] || return 0
  repo=$(repo_path "$2" 2>/dev/null) || return 0
  case $3 in "$repo"/*) rel=${3#"$repo"/};; *) return 0;; esac
  while [ "${rel#/}" != "$rel" ]; do rel=${rel#/}; done
  python3 -I "$root/lib/checkout_exclude.py" check --verb "$1" --project "$2" "$repo" "$rel" || exit $?
}

unhide_in_git() { # project file [taken-back]: once a definition file in the checkout is gone, its line of the exclude file goes too (a file kept,
  # or one outside the checkout, keeps everything as it is); with taken-back also the line of a file that is there, which the verb added. The
  # callers cannot stop any more: a line that cannot be removed is a note
  local repo rel
  [ -n "$2" ] && { [ -n "${3:-}" ] || { [ ! -e "$2" ] && [ ! -L "$2" ]; }; } || return 0
  repo=$(repo_path "$1" 2>/dev/null) || return 0
  case $2 in "$repo"/*) rel=${2#"$repo"/};; *) return 0;; esac
  while [ "${rel#/}" != "$rel" ]; do rel=${rel#/}; done
  python3 -I "$root/lib/checkout_exclude.py" remove "$repo" "$rel" \
    || echo "qargi: note: the line of $rel in the exclude file of $repo stays (see above)" >&2
}

default_row() { # ability -> the table's profile row for it (a role of yours falls back to its class: write -> build, read-only -> review)
  case " $ROLE_BUILTIN " in *" $1 "*) jq -e --arg a "$1" '.profiles | has($a)' "$DEFAULTS" >/dev/null && { echo "$1"; return; };; esac
  case $(role_class "$1" 2>/dev/null) in read-only) echo review;; *) echo build;; esac
}

project_answer() { # project ability field(model|effort) -> the project's valid answer, or nothing
  local f=$DA_CONF/projects/$1.json v
  [ -n "$1" ] && [ -f "$f" ] || return 0
  v=$(jq -r --arg a "$2" --arg k "$3" 'if $a == "lead" then .lead[$k] else .roles[$a][$k] end // empty' "$f" 2>/dev/null) || return 0
  case $3 in
    model) printf '%s' "$v" | grep -Eq '^[a-z0-9][a-z0-9.-]*$' && echo "$v";;
    effort) case $v in low|medium|high|xhigh|max) echo "$v";; esac;;
  esac
  return 0
}

provider_for() { # project-or-empty surface -> the project's runtime on that surface (models.provider; no default, see project_provider); dies when it has no descriptor
  local p; p=$(apy own "$1" "$2" "$DA_CONF" "$PCACHE" </dev/null) || return $?   # exit 2 with the shared message: no project, no such project, no provider for the surface
  [[ $p =~ ^[a-z][a-z0-9-]*$ ]] || { echo "qargi: models.provider '$p' is not a provider name (lower-case letters, digits and '-')" >&2; return 1; }
  local err
  err=$(pdesc "$p" "$2" 2>&1 >/dev/null) || die "models.provider '$p' cannot be loaded (${err#qargi: }); available: $(apy names | paste -sd, - | sed 's/,/, /g')"
  echo "$p"
}

no_effort() { # provider surface -> 0 when the runtime has no effort control on that surface (every effort level is null in its definition)
  pdesc "$1" "$2" | jq -e '[.effort[]] | all(. == null)' >/dev/null
}

tier_model() { # provider tier -> the provider's model id on the local surface (members are local)
  pdesc "$1" local | jq -r --arg t "$2" '.tiers[$t]'
}

adapter_run() { # provider surface verb < request -> the adapter's answer on stdout, its exit status; lib/provider.py finds it (a library pack's only as a sealed private copy)
  pymod provider adapter-run "$@"
}

default_for() { # project ability field provider -> the project's answer for it, else the table's value (a tier is resolved through the project's provider)
  local v; v=$(project_answer "$1" "$2" "$3")
  if [ -z "$v" ]; then
    if [ "$3" = model ]; then v=$(tier_model "$4" "$(jq -r --arg r "$(default_row "$2")" '.profiles[$r].tier' "$DEFAULTS")")
    else v=$(jq -r --arg r "$(default_row "$2")" --arg k "$3" '.profiles[$r][$k]' "$DEFAULTS"); fi
  fi
  echo "$v"
}

member_class() { # roles-csv -> the guard class of a member: read-only when every role is, else write
  local a cls=read-only
  for a in $(printf '%s' "$1" | tr ',' ' '); do [ "$(role_class "$a")" = read-only ] || cls='write'; done
  echo "$cls"
}

render_member() { # name abilities-csv model effort-or-empty provider [project] -> prints {runtime, path, content, sha256, inputs_hash, notes, agents} (the runtime's renderers.agent,
  local e=$4                                       # as composed with the extensions of the member's project, when it has one)
  ! no_effort "$5" local || e=''
  apy render "$5" "$1" "$2" "$(member_class "$2")" "$3" "$e" "${6:-}"
}

member_record() { # rendered-json -> what the member's record keeps of it: the path, the hash of the bytes and the hash of the inputs
  jq -c '{path: .path, hash: .sha256, inputs_hash: .inputs_hash}' <<<"$1"
}

COPIES=$DA_CONF/agents   # the canonical copy of every member's render: agents/PROJECT/PATH, beside agents.json and outside every repository

copy_of() { # project path -> the copy of that member's render in the configuration directory
  echo "$COPIES/$1/$2"
}

put_file() { # rendered-json file project: the render's bytes, replacing whatever was there whole, written below the root it belongs to (the
  # copies in config, the state directory, or the project's checkout) without following a link on the way (apy put); a file below none of
  # them is refused
  local r=$1 f=$2 base='' repo
  case $f in
    "$COPIES"/*) base=$COPIES;;
    "$DA_STATE"/*) base=$DA_STATE;;
    *) repo=$(repo_path "$3" 2>/dev/null) || repo=''
       if [ -n "$repo" ]; then case $f in "$repo"/*) base=$repo;; esac; fi;;
  esac
  [ -n "$base" ] || fail "$f is neither in the checkout of $3 nor in qargi's own directories; nothing was written"
  will_write "$f"
  mkdir -p "$base" || fail "$base could not be made; nothing was changed"
  jq -j .content <<<"$r" | apy put "$base" "$f" || exit 1
}

drop_copy() { # project path-or-empty: the copy of a render goes
  [ -z "$2" ] || take_away "$(copy_of "$1" "$2")"
}
not_stored() { # what was not done: the registry could not be written (json_update said why)
  fail "$1: $MEMBERS_FILE could not be written, so the member's files stay as they were"
}

write_member() { # project rendered-json file: say what the runtime could not express, then write the copy in config and the runtime's file
  local p=$1 r=$2 f=$3
  jq -r '.notes[] | "qargi: note: " + .' <<<"$r" >&2
  put_file "$r" "$f" "$p"                              # the runtime's file first: a refusal there leaves no copy behind
  put_file "$r" "$(copy_of "$p" "$(jq -r .path <<<"$r")")" "$p"
}

store_render() { # the refreshed render of member $n of $mproj in the registry
  json_update "$MEMBERS_FILE" '.projects[$p][$n] += {provider: $v, surface: "local", render: $r}' --arg p "$mproj" --arg n "$n" --arg v "$prov" --argjson r "$(member_record "$r")"
}

same_bytes() { # file sha256 -> 0 when the file exists and is those bytes
  [ -f "$1" ] && [ "$(sha256sum < "$1" | cut -d' ' -f1)" = "$2" ]
}

add() {
  local n=${POS[0]:-} a list='' dir file seq first bc prov r ro ORIG_EFFORT=$EFFORT
  [ -n "$n" ] || usage_die "usage: qargi agent add NAME [--roles build,write,review,test] [--model M] [--effort E] --project P"
  need_project "agent add" "$PROJ"
  # the provider is the project's (models.provider; no default); the member's file goes where the runtime links the project's agents
  prov=$(provider_for "$PROJ" local) || exit $?
  valid_name "$n" "$prov"
  jq -e --arg p "$PROJ" --arg n "$n" '.projects[$p][$n] != null' "$MEMBERS_FILE" >/dev/null && die "a member named $n exists already in project $PROJ (qargi agent list)"
  bc=$(jq -r --arg n "$n" '.bases[$n].class // empty' "$DEFAULTS")   # a base name takes the abilities of its class only
  [ -z "$bc" ] || [ -n "$ROLES" ] || ROLES=$(jq -r --arg n "$n" '.bases[$n].abilities | join(",")' "$DEFAULTS")
  for a in $(printf '%s' "${ROLES:-build,write,review,test}" | tr ',' ' '); do
    [ "$a" != lead ] && valid_role "$a" || usage_die "--roles: a comma-separated list of roles ($DA_ROLES; qargi role list)"
    [ -z "$bc" ] || [ "$(role_class "$a")" = "$bc" ] || die "--roles: $n is a base of the $bc class; $a is $(role_class "$a")"
    case ",$list," in *",$a,"*) ;; *) list=${list:+$list,}$a;; esac
  done
  [ -n "$list" ] || usage_die "--roles: give at least one"
  first=${list%%,*}
  # a member that only reviews is read-only by class: the provider must have a read-only barrier on the local surface, or the project must have accepted that
  ro=1; for a in $(printf '%s' "$list" | tr ',' ' '); do [ "$(role_class "$a")" = read-only ] || ro=''; done
  [ -z "$ro" ] || barrier_guard local "$PROJ"
  [ -n "$MODEL" ] || MODEL=$(default_for "$PROJ" "$first" model "$prov")
  [ -n "$EFFORT" ] || EFFORT=$(default_for "$PROJ" "$first" effort "$prov")
  if no_effort "$prov" local; then   # the provider cannot be told how hard to think: the member records none
    [ -z "$ORIG_EFFORT" ] || echo "qargi: note: effort ignored ($prov has no effort control)" >&2
    EFFORT=''
  fi
  printf '%s' "$MODEL" | grep -Eq '^[a-z0-9][a-z0-9.-]*$' || usage_die "--model: a model alias or id (letters, digits, . -)"
  case $EFFORT in ''|low|medium|high|xhigh|max) ;; *) usage_die "--effort low|medium|high|xhigh|max";; esac
  r=$(render_member "$n" "$list" "$MODEL" "$EFFORT" "$prov" "$PROJ") || exit 1
  dir=$(agents_dir "$PROJ" "$r") || exit 1; file=$dir/$(jq -r .path <<<"$r")
  [ ! -e "$file" ] && [ ! -L "$file" ] || die "$file exists already; choose another name or remove it first"
  hide_in_git "agent add" "$PROJ" "$r"
  write_member "$PROJ" "$r" "$file"
  seq=$(jq '[(.projects // {})[] | .[] | .seq // 0] | max // 0 | . + 1' "$MEMBERS_FILE")
  json_update "$MEMBERS_FILE" '.schema = 2 | .projects[$p][$n] = {roles: ($a | split(",")), file: $f, model: $m, effort: (if $e == "" then null else $e end),
      created: $t, seq: $s, provider: $v, surface: "local", render: $r}' \
    --arg n "$n" --arg a "$list" --arg f "$file" --arg m "$MODEL" --arg e "$EFFORT" --arg p "$PROJ" --arg t "$(now)" --argjson s "$seq" \
    --arg v "$prov" --argjson r "$(member_record "$r")" || not_stored "member $n was not added to project $PROJ"
  settled
  echo "member $n ($list) at $file"
  link_note "$PROJ" "$r" "$file"
}

# The profile resolver, in jq. Inputs ($d the table, $tiers and $aliases the provider's, $pf the project's answers or {}, $rc each role's class):
# `profiles` is the list of every profile, the shipped ones with the project's entries merged over them key by key. It is defensive:
# a malformed entry, key or value is ignored, never an error; what cannot be honoured is marked in `refused`.
PJQ=$(cat <<'EOF'
def okeff: . == "low" or . == "medium" or . == "high" or . == "xhigh" or . == "max";
def okmod: type == "string" and test("^[a-z0-9][a-z0-9.-]*$");
def tier_of($m): ([$aliases | to_entries[] | select(.value == $m) | .key][0]) // ([$tiers | to_entries[] | select(.value == $m) | .key][0]);
def pclean: if type == "object" then
    {} + (if (.base | type) == "string" then {base} else {} end)
       + (if (.tier | type) == "string" and (.tier | test("^[a-z]+$")) then {tier} else {} end)
       + (if (.model | okmod) then {model} else {} end)
       + (if (.effort | okeff) then {effort} else {} end)
       + (if (.purpose | type) == "string" then {purpose} else {} end)
       + (if (.abilities | type) == "array" then {abilities: [.abilities[] | select(type == "string")]} else {} end)
  else null end;
def pprofiles: (($pf.profiles // {}) | if type == "object" then . else {} end)
  | with_entries(select((.key | test("^[a-z][a-z0-9-]{0,30}$")) and .key != "lead") | .value |= pclean)
  | with_entries(select(.value != null));
def role_answers($n): (if $n == "lead" then $pf.lead else (($pf.roles // {}) | .[$n]?) end)
  | if type == "object" then {model: (if (.model | okmod) then .model else null end), effort: (if (.effort | okeff) then .effort else null end)} else {model: null, effort: null} end;
def profiles:
  $d[0].profiles as $sh | pprofiles as $pp | $d[0].bases as $bases
  | [($sh | keys_unsorted[]), (($pp | keys_unsorted) - ($sh | keys_unsorted))[]][] as $n
  | $sh[$n] as $s | $pp[$n] as $p
  | (if $p == null then role_answers($n) else {model: null, effort: null} end) as $lg
  | (($s // {}) + ($p // {})) as $m
  | ($m.base // null) as $base
  | (if $p.model then {k: "m", v: $p.model} elif $p.tier then {k: "t", v: $p.tier} elif $lg.model then {k: "m", v: $lg.model}
     else {k: "t", v: ($m.tier // "balanced")} end) as $sel
  | (if $sel.k == "m" then tier_of($sel.v) as $t | {tier: $t, alias: (if $t then ($aliases[$t] // null) else null end), id: (if $t then ($tiers[$t] // null) else $sel.v end)}
     else {tier: $sel.v, alias: ($aliases[$sel.v] // null), id: ($tiers[$sel.v] // null)} end) as $r
  | (if $base == null then (if $n == "lead" then null else "no base: give base worker or reviewer" end)
     elif $bases[$base] == null then "base \($base) is not a base (\($bases | keys | join(", ")))"
     elif ([($m.abilities // [])[] | select($rc[.] != null and $rc[.] != $bases[$base].class)] | length) > 0
       then "abilities \(($m.abilities // []) | join(",")) do not fit base \($base) (\($bases[$base].class))"
     else null end) as $refused
  | {name: $n, base: $base, class: (if $base != null then ($bases[$base].class? // null) else null end), tier: $r.tier, model: $r.alias, model_id: $r.id,
     effort: (if $noeffort then null else ($p.effort // $lg.effort // $m.effort // "medium") end), opt_in: ($s.opt_in // false), purpose: ($m.purpose // ""),
     abilities: ($m.abilities // null), shipped: ($s != null), project: ($p != null), via_roles: (($lg.model != null or $lg.effort != null)),
     source: (if $p != null or $lg.model != null or $lg.effort != null then "project" else "shipped" end), refused: $refused};
EOF
)

pf_json() { # project-or-empty -> the project's stored answers as one object ({} when there are none or they are unreadable)
  local f=$DA_CONF/projects/$1.json
  if [ -n "$1" ] && [ -f "$f" ]; then jq -c 'if type == "object" then . else {} end' "$f" 2>/dev/null || echo '{}'; else echo '{}'; fi
}

member_states() { # role-classes-json -> {"PROJECT/NAME": [MISSING | STALE | DRIFT]}: the file, the copy in config and the render on record against what the runtime renders today
  apy states "$MEMBERS_FILE" "$1" "$COPIES"
}

states_note() { # STATES-JSON PROJECT-OR-EMPTY: keep what `list` read, for the lead card (STATE/agent-states.json: per project the time and each member's STALE or DRIFT)
  local f=$DA_STATE/agent-states.json upd
  [ -z "${DA_NOSETUP:-}" ] || return 0   # a read-only caller (qargi doctor reads the members through list) creates and changes nothing
  upd=$(jq -c --arg proj "$2" --arg at "$(now)" --argjson st "$1" '
    (if $proj != "" then {($proj): {at: $at, members: {}}} else {} end)   # a project with no member is stored with none
    + ([(.projects // {}) | to_entries[] | select($proj == "" or .key == $proj) | .key as $p
      | {key: $p, value: {at: $at, members: ([.value | keys[] | . as $n | {key: $n, value: [($st[$p + "/" + $n] // [])[] | select(. == "STALE" or . == "DRIFT")]}] | from_entries)}}] | from_entries)' \
    "$MEMBERS_FILE" 2>/dev/null) || return 0
  [ -d "$DA_STATE" ] || return 0
  [ -f "$f" ] || ( umask 077; printf '{}\n' > "$f" ) 2>/dev/null || return 0   # made private (600); json_update keeps the mode of a file that is there
  json_update "$f" '.schema = 1 | .projects = (if $proj == "" then $upd else (.projects // {}) + $upd end)' --arg proj "$2" --argjson upd "$upd" 2>/dev/null || true
}

role_classes() { # -> {role: class} for every role (a role without a readable class is left out)
  local r c
  local -a o=()
  is_base "" || true   # the table of the bases, read here once for the subshells below
  for r in $DA_ROLES; do
    [ "$r" != lead ] || continue
    c=$(role_class "$r" 2>/dev/null) || continue
    o+=("$r" "$c")
  done
  jq -nc '$ARGS.positional | [range(0; length; 2) as $i | {key: .[$i], value: .[$i + 1]}] | from_entries' --args ${o[@]+"${o[@]}"}
}

models() { # the bases, the profiles with the project's own merged in, the escalation and the registered members
  local proj=$PROJ pf prov pd tiers aliases rc out noeff=false st mode xr
  if [ -n "$proj" ]; then [ -f "$DA_CONF/projects/$proj.json" ] || die "no stored answers for $proj"
  else proj=$(infer_project); fi   # no project at all is refused just below, by provider_for: the provider is the project's
  pf=$(pf_json "$proj")
  prov=$(provider_for "$proj" local) || exit $?   # the members are local
  if [ -z "${MODELS_OWN:-}" ]; then   # a project with extra runtimes: each profile is resolved in its own runtime (models_extras asks this function for the project's own)
    if has_extras "$pf"; then
      xr=$(apy runtimes "$proj") || exit 1
      if [ "$(jq '.extra | length' <<<"$xr")" != 0 ]; then models_extras "$proj" "$prov" "$pf" "$xr"; return; fi
    fi
  fi
  pd=$(pdesc "$prov" local) || exit 1
  mode=$(dmode "$prov") || exit 1
  if [ "$mode" = command ]; then models_command "$prov" "$proj"; return; fi
  tiers=$(jq -c .tiers <<<"$pd"); aliases=$(jq -c '.aliases // {}' <<<"$pd")
  rc=$(role_classes)
  ! no_effort "$prov" local || noeff=true
  st=$(member_states "$rc") || exit 1
  out=$(jq -n --slurpfile d "$DEFAULTS" --slurpfile m "$MEMBERS_FILE" --argjson pf "$pf" --argjson tiers "$tiers" --argjson aliases "$aliases" --argjson rc "$rc" --argjson st "$st" --argjson noeffort "$noeff" --arg prov "$prov" --arg proj "$proj" --arg pat "$(jq -r .model_pattern <<<"$pd")" "$PJQ"'
    def mclass: if ((.roles // []) | length) > 0 and all((.roles // [])[]; $rc[.] == "read-only") then "read-only" else "write" end;
    ($d[0].bases) as $bases
    | [($m[0].projects // {}) | to_entries[] | select(.key == $proj) | .key as $p | .value | to_entries[] | .value + {name: .key, project: $p}] as $all
    | {provider: $prov, effort_control: ($noeffort | not), aliases: $aliases,
       bases: ($bases | with_entries(.key as $k | .value += {registered: ($all | any(.name == $k))}
         | .value += {flags: (if .value.registered then [] else ["no \($k): \(.value.abilities | join(",")) profiles cannot dispatch"] end)})),
       profiles: ([profiles | .flags = ([if .refused then "refused: \(.refused)" else empty end,
           if .tier != null and ($aliases[.tier] // null) == null then "tier \(.tier) has no alias" else empty end,
           if .base != null and .tier == null and .model_id != null then "model \(.model_id) has no alias; the definition of the member applies" else empty end]) | {key: .name, value: .}] | from_entries),
       escalate: ($d[0].escalate | with_entries(.value = {tier: .value, model: $tiers[.value]})),
       members: [$all | sort_by(.seq // 0)[] | .name as $k | .project as $mp | mclass as $c | .roles as $ab | ($mp + "/" + $k) as $sk
         | {name: $k, roles: $ab, class: $c, model: (.model // null),
         effort: (.effort // null), project: $mp, state: ($st[$sk] // []),
         pinned: ((.model // "") | test($pat)),
         frontier: (((.model // "") == $tiers.frontier) or ((.model // "") == $aliases.frontier)),
         flags: ([if ($bases | has($k) | not) then "not a base (\($bases | keys | join(", "))): dispatch uses only the bases, so nothing starts this member" else empty end,
           if ([$ab[] | select($rc[.] == "read-only")] | length) > 0 and ([$ab[] | select($rc[.] != "read-only")] | length) > 0 then "write class; never serves review" else empty end,
           if ($st[$sk] // []) | index("MISSING") then "MISSING: the file is not there (qargi agent refresh \($k) --project \($mp) writes it again from the copy in config)" else empty end,
           if ($st[$sk] // []) | index("STALE") then "STALE: the copy in config is gone, or it was rendered from an older definition, catalog or body, or from none on record (qargi agent refresh \($k) --project \($mp))" else empty end,
           if ($st[$sk] // []) | index("DRIFT") then "DRIFT: the file was edited by hand (qargi agent refresh \($k) --project \($mp) replaces it)" else empty end,
           if (((.model // "") == $tiers.frontier) or ((.model // "") == $aliases.frontier)) and $k != "researcher" then "frontier model outside the researcher" else empty end])}]}
    | .warnings = ([(.bases | to_entries[] | .key as $k | .value.flags[] | {kind: "base", name: $k, message: .}),
        (.profiles[] | .name as $k | .flags[] | {kind: "profile", name: $k, message: .}),
        (.members[] | .name as $k | .flags[] | {kind: "member", name: $k, message: .})])')
  if [ -n "$JSON" ]; then printf '%s\n' "$out"; return 0; fi
  echo "bases (one member each, by guard class)"
  jq -r '.bases | to_entries[] | [.key, .value.class, (.value.abilities | join(",")), (if .value.registered then "registered" else "not registered" end), (.value.flags | map("! " + .) | join("; "))] | @tsv' <<<"$out" \
    | while IFS=$'\t' read -r n c a r fl; do printf '  %-10s %-10s %-18s %-15s %s\n' "$n" "$c" "$a" "$r" "$fl"; done
  echo "profiles (provider: $prov; tier -> alias -> model/effort; a role of yours uses its class: write -> build, read-only -> review)"
  [ "$noeff" = false ] || echo "  effort: ignored ($prov has no effort control)"
  jq -r '.profiles[] | [.name, (.base // "-"), ((.tier // "?") + " -> " + (.model // "-") + " -> " + (.model_id // "-") + "/" + (.effort // "default")),
      (.source + (if .via_roles then " (roles)" else "" end)), (if .opt_in then "opt-in" elif .name == "lead" then "never dispatched" else "" end), (.flags | map("! " + .) | join("; "))] | @tsv' <<<"$out" \
    | while IFS=$'\t' read -r n b d s t fl; do printf '  %-11s %-9s %-52s %-10s %s\n' "$n" "$b" "$d" "$s" "${t:+$t }$fl"; done
  jq -r '"  offer \(.escalate.build.tier) (\(.escalate.build.model)) for a hard task: only when asked"' <<<"$out"
  echo "members"
  if [ "$(jq '.members | length' <<<"$out")" = 0 ]; then echo "  none yet (qargi agent add NAME --project P)"; else
    jq -r '.members[] | "  \(.name)\t\(.roles | join(","))\t\(.model // "-")/\(.effort // "default")\t\(.flags | map("! " + .) | join("; "))"' <<<"$out" \
      | while IFS=$'\t' read -r n a me note; do printf '  %-12s %-22s %-28s %s\n' "${n# }" "$a" "$me" "$note"; done
  fi
}

# the dispatch resolver, in jq (with $PJQ): one role, one profile -> the base member, model and effort, or an error with its exit code.
# RESOLVE_HEAD picks the profile and defines `refusal` (null, or the error of a profile that cannot run for this role); the local
# resolver (RESOLVEJQ) and the cloud one (CLOUDJQ) both start from it, so they refuse the same profiles in the same words.
RESOLVE_HEAD='
  [profiles | {key: .name, value: .}] | from_entries as $P
  | $d[0].bases as $bases
  | (if $rclass == "read-only" then "review" else "build" end) as $row
  | (if $prof != "" then $prof elif $P[$role] != null then $role else null end) as $want
  | (if $want != null then $want else $row end) as $pn
  | $P[$pn] as $p
  | def refusal:
      if $p == null then {code: 1, err: "no profile named \($pn) (qargi agent models lists them)"}
      elif $p.base == null then {code: 2, err: "the \($pn) profile has no base and is never dispatched"}
      elif $p.refused != null then {code: 2, err: "the \($pn) profile is refused: \($p.refused)"}
      elif $p.class != $rclass then {code: 2, err: "the \($role) role is \($rclass) but the \($pn) profile has base \($p.base), which is \($p.class); use a profile of a \($rclass) base"}
      else null end;'
RESOLVEJQ="$RESOLVE_HEAD"'
  def mclass: if ((.roles // []) | length) > 0 and all((.roles // [])[]; $rc[.] == "read-only") then "read-only" else "write" end;
  (if $proj == "" then [] else (($m[0].projects // {})[$proj] // {}) | to_entries | sort_by(.value.seq // 0) end) as $E
  | refusal // (
      # Class fallback selects a profile. The registered member must still serve this role.
      ([$E[] | select(.key == $p.base and (.value | any((.roles // [])[]; . == $role and $rc[.] == $rclass) and mclass == $p.class))][0]) as $sel
      | if $sel == null then {code: 1, err: "no member of project \($proj) serves the \($role) role: the \($p.base) base is not registered for it (include \($role) in --roles when registering with qargi agent add \($p.base) --project \($proj))"}
        else {code: 0, record: $sel.value, out: {role: $role, class: $rclass, profile: $pn,
          profile_source: (if $want == null then "class-fallback" elif $p.source == "project" then "project" else "shipped" end),
          base: $p.base, member: $sel.key,
          tier: $p.tier, model: $p.model, model_id: $p.model_id, effort: $p.effort, opt_in: $p.opt_in, purpose: $p.purpose}} end
    )'

# The profile name a role asks for (--profile, else the profile named like the role, else build or review by class), shared by the resolver and by the
# choice of the runtime, which reads the `runtime` the entry of that profile names before the profile is resolved.
REQUESTED='
  def requested:
    if $prof != "" then $prof
    elif ($d[0].profiles | has($role)) or (($pf.profiles | type) == "object" and ($pf.profiles | has($role))) then $role
    elif $rclass == "read-only" then "review" else "build" end;'
# A command runtime starts a process, so the base is logical and no registered member is needed.
# Validate the selected raw entry before RESOLVE_HEAD calls profiles/pclean. In particular, a malformed
# custom-role entry must not disappear and select the class fallback. Other entries remain independent.
# Per-role member answers do not select command profiles; shared role/base/class refusals still apply.
CMDJQ="$REQUESTED"'
  def rawerr($pn):
    if ($pf | has("profiles") | not) or $pf.profiles == null then null
    elif ($pf.profiles | type) != "object" then "profiles is not an object (found \($pf.profiles | tojson))"
    elif ($pf.profiles | has($pn) | not) then null
    else $pf.profiles[$pn] as $r
      | if ($r | type) != "object" then "the entry is not an object (found \($r | tojson))"
        elif ($r | has("base")) and ($r.base | type) != "string" then "base \($r.base | tojson) is not a string"
        elif ($r | has("abilities")) and (($r.abilities | type) != "array" or any($r.abilities[]; type != "string")) then "abilities \($r.abilities | tojson) are not a list of role names"
        elif ($r | has("abilities")) and any($r.abilities[]; $rc[.] == null) then "abilities contain an unknown role (\([$r.abilities[] | select($rc[.] == null)] | join(", ")))"
        elif ($r | has("purpose")) and (($r.purpose | type) != "string" or ($r.purpose | length) > 300) then "purpose is not a string of at most 300 characters"
        elif ($r | has("runtime")) and (($r.runtime | type) != "string" or ($r.runtime | test("^[a-z][a-z0-9-]{0,40}$") | not)) then "runtime \($r.runtime | tojson) is not a runtime name"
        elif ($r | has("options")) and (($r.options | type) != "array" or any($r.options[]; (type != "string") or (test("^[a-z][a-z0-9_]{0,40}$") | not))) then "options \($r.options | tojson) are not a list of option names"
        elif (($r | keys) - ["base", "abilities", "purpose", "model", "tier", "effort", "runtime", "options"] | length) > 0 then "unknown profile keys (\(($r | keys) - ["base", "abilities", "purpose", "model", "tier", "effort", "runtime", "options"] | join(", ")))"
        elif ($r | has("effort")) and ($r.effort | okeff | not) then "effort \($r.effort | tojson) is not a level (low, medium, high, xhigh, max)"
        elif ($r | has("model")) and ($r.model | okmod | not) then "model \($r.model | tojson) is not a model id (letters, digits, . -)"
        elif ($r | has("model")) and tier_of($r.model) == null and ($r.model | test($pat) | not) then "model \($r.model) is not in the catalog of \($prov) and does not match its pattern \($pat)"
        elif ($r | has("tier")) and (($r.tier | type) != "string" or $tiers[$r.tier] == null) then "tier \($r.tier | tojson) is not in the catalog of \($prov)"
        else null end
    end;
  requested as $rawpn
  | rawerr($rawpn) as $err
  | if $err != null then {code: 2, err: "the \($rawpn) profile is refused on \($prov): \($err)", model_refused: ($err | test("^model .* does not match its pattern"))}
    else '"$RESOLVE_HEAD"'
  def lerr: if $p.model_id == null then "the tier of the \($pn) profile (\($p.tier // "none")) is not in the catalog of \($prov)"
      elif $p.effort != null and ($efforts | has($p.effort) | not) then "effort \($p.effort) is not a level of \($prov) (\($efforts | keys | join(", ")))"
      else null end;
  refusal
    // (lerr | if . == null then null else {code: 2, err: "the \($pn) profile cannot run on \($prov): \(.)"} end)
    // {code: 0, out: {role: $role, class: $rclass, profile: $pn, mode: "command", profile_source: (if $want == null then "class-fallback" elif $p.source == "project" then "project" else "shipped" end),
      base: $p.base, member: $p.base, tier: $p.tier, model: (if $use == "alias" and $p.model != "" then $p.model else null end), model_id: $p.model_id, effort: $p.effort, opt_in: $p.opt_in, purpose: $p.purpose}}
    end'

command_query() { # project runtime jq-program [role profile class] -> shared command resolver inputs, without member state
  local proj=$1 prov=$2 query=$3 role=${4:-} prof=${5:-} cls=${6:-} pf pd
  # Validate enabled extensions only after choosing command mode; extensions cannot change dispatch.mode.
  apy dmode "$prov" "$proj" >/dev/null || exit 1
  # Per-role member answers do not apply; effort stays a level, even when its native value is null.
  pf=$(pf_json "$proj")
  pd=$(pdesc "$prov" local) || exit 1
  jq -n --slurpfile d "$DEFAULTS" --argjson pfall "$pf" --argjson pd "$pd" --argjson rc "$(role_classes)" --argjson noeffort false --arg prov "$prov" \
    --arg role "$role" --arg rclass "$cls" --arg prof "$prof" '($pfall | del(.roles, .lead)) as $pf | $pd.tiers as $tiers | ($pd.aliases // {}) as $aliases
      | ($pd.effort // {}) as $efforts | ($pd.model_pattern // "^.+$") as $pat | ($pd.use // "") as $use | '"$PJQ$query" || die "could not resolve the profile"
}

models_command_out() { # runtime project -> the JSON of each profile resolved under its logical base class, using the same CMDJQ as agent for
  command_query "$2" "$1" '
    def answer($role; $rclass; $prof): '"$CMDJQ"';
    [profiles | {key: .name, value: .}] | from_entries as $P
    | (($pf.profiles // {}) | if type == "object" then . else {} end) as $raw
    | (($d[0].profiles | keys_unsorted) + ($raw | keys_unsorted | map(select(test("^[a-z][a-z0-9-]{0,30}$")))))
      | reduce .[] as $n ([]; if index($n) == null then . + [$n] else . end) | . as $names
    | {provider: $prov, mode: "command", effort_control: any($efforts[]; . != null), aliases: $aliases,
       bases: ($d[0].bases | with_entries(.value += {logical: true, registered: false, flags: []})),
       profiles: ([$names[] as $n
         | ($P[$n] // {name: $n, base: null, class: null, tier: null, abilities: null, opt_in: false, purpose: ""}) as $p
         | answer($n; ($p.class // "write"); $n) as $a
         | $p + {mode: "command", shipped: ($d[0].profiles | has($n)), project: ($raw | has($n)), via_roles: false,
             source: (if $raw | has($n) then "project" else "shipped" end)}
         | if $a.code == 0 then . + ($a.out | {base, class, tier, model, model_id, effort, opt_in, purpose})
             + {source: $a.out.profile_source, selected: ($a.out.model // $a.out.model_id), requested_effort: $a.out.effort, refused: null, flags: []}
           else . + {model: null, model_id: null, effort: null, selected: null, requested_effort: null,
             refused: $a.err, flags: ["refused: " + $a.err]}
             | if $n == "lead" and $a.err == "the lead profile has no base and is never dispatched"
               then . + {refused: null, flags: []} else . end end
         | {key: $n, value: .}] | from_entries),
       escalate: ($d[0].escalate | with_entries(.value = {tier: .value, model: $tiers[.value]})), members: []}
    | .warnings = [.profiles[] | .name as $n | .flags[] | {kind: "profile", name: $n, message: .}]'
}

models_command() { # runtime project -> each profile resolved under its logical base class, using the same CMDJQ as agent for
  local prov=$1 proj=$2 out
  out=$(models_command_out "$prov" "$proj") || exit $?
  if [ -n "$JSON" ]; then printf '%s\n' "$out"; return 0; fi
  echo "bases (logical, by guard class; command dispatch needs no member registration)"
  jq -r '.bases | to_entries[] | [.key, .value.class, (.value.abilities | join(","))] | @tsv' <<<"$out" \
    | while IFS=$'\t' read -r n c a; do printf '  %-10s %-10s %s\n' "$n" "$c" "$a"; done
  echo "profiles (provider: $prov, command mode; base, selected model id or alias, requested effort level, source)"
  jq -r '.profiles[] | [.name, (.base // "-"), (.selected // "-"), (.requested_effort // "default"), .source,
      ([if .opt_in then "opt-in" elif .name == "lead" and .refused == null then "never dispatched" else empty end] + (.flags | map("! " + .)) | join("; "))] | @tsv' <<<"$out" \
    | while IFS=$'\t' read -r n b m e s fl; do printf '  %-11s %-9s %-22s %-8s %-8s %s\n' "$n" "$b" "$m" "$e" "$s" "$fl"; done
  jq -r '"  offer \(.escalate.build.tier) (\(.escalate.build.model)) for a hard task: only when asked"' <<<"$out"
}

models_extras() { # project own-runtime answers runtimes-json -> the table of a project with extra runtimes: each profile resolved in its own runtime, and a RUNTIME column
  local proj=$1 own=$2 pf=$3 xr=$4 base rts e v eo exj='{}' out
  base=$( MODELS_OWN=1; JSON=1; models ) || exit $?   # the project's own runtime, as it is without extras
  rts=$(jq -c '(.profiles // {}) | if type == "object" then with_entries(select(.value | type == "object" and (.runtime | type) == "string") | .value |= .runtime) else {} end' <<<"$pf")
  for e in $(jq -r --argjson x "$xr" '[.[] | select(. as $r | $x.extra | index($r))] | unique | .[]' <<<"$rts"); do   # the extra runtimes some profile names
    v=$(apy rtverdict "$proj" "$e" 2>/dev/null) || v=unknown
    if [ "$v" = ok ] && eo=$(models_command_out "$e" "$proj" 2>/dev/null); then exj=$(jq -c --arg e "$e" --argjson o "$eo" '.[$e] = $o' <<<"$exj"); fi
  done
  out=$(jq -c --argjson rts "$rts" --argjson ex "$exj" --argjson xr "$xr" --arg own "$own" --argjson pd "$(pdesc "$own" local)" '
    ((.mode // "") == "command") as $cmd
    | .runtimes = $xr
    | .profiles |= with_entries(.key as $n | ($rts[$n] // $own) as $rt
        | if $rt == $own then .value += {runtime: $rt}
            # As in resolve_for, only the explicit profile model must fit here. A role model may belong to the cloud runtime.
            | if ($cmd | not) and (.value.via_roles | not) and .value.tier == null and .value.model == null
                 and .value.model_id != null and (.value.model_id | test($pd.model_pattern // "^.+$") | not)
              then .value.refused = "the \($n) profile is refused on \($own): model \(.value.model_id) is not in the catalog of \($own) and does not match its pattern"
                | .value.flags = ["refused: " + .value.refused] else . end
          elif $ex[$rt] != null then .value = (($ex[$rt].profiles[$n] // .value) + {runtime: $rt})
          else .value += {runtime: $rt, refused: (if ($xr.extra | index($rt)) then "the runtime \($rt) cannot be used (qargi provider check \($rt))" else "the runtime \($rt) is not enabled for this project (qargi provider enable PROJECT --runtime \($rt))" end),
               selected: null, requested_effort: null, model: null, model_id: null}
               | .value.flags = ["refused: " + .value.refused] end)
    | .warnings = ([.warnings[] | select(.kind != "profile")] + [.profiles | to_entries[] | .key as $n | (.value.flags // [])[] | {kind: "profile", name: $n, message: .}])' <<<"$base")
  if [ -n "$JSON" ]; then printf '%s\n' "$out"; return 0; fi
  echo "runtimes: $own (the project's own)$(jq -r '.runtimes.extra | map(", " + .) | join("")' <<<"$out")"
  echo "bases (one member each, by guard class; logical, with no member to register, for a command runtime)"
  jq -r '.bases | to_entries[] | [.key, .value.class, (.value.abilities | join(",")), (if .value.registered then "registered" elif .value.logical then "logical" else "not registered" end), (.value.flags | map("! " + .) | join("; "))] | @tsv' <<<"$out" \
    | while IFS=$'\t' read -r n c a r fl; do printf '  %-10s %-10s %-18s %-15s %s\n' "$n" "$c" "$a" "$r" "$fl"; done
  echo "profiles (base, runtime, tier -> alias -> model/effort or the selected model and requested effort, source; each resolved in its own runtime)"
  jq -r '.profiles[] | [.name, (.base // "-"), .runtime,
      (if has("selected") then ((.selected // "-") + "/" + (.requested_effort // "default")) else ((.tier // "?") + " -> " + (.model // "-") + " -> " + (.model_id // "-") + "/" + (.effort // "default")) end),
      (.source + (if .via_roles then " (roles)" else "" end)),
      ([if .opt_in then "opt-in" elif .name == "lead" and .refused == null then "never dispatched" else empty end] + (.flags | map("! " + .)) | join("; "))] | @tsv' <<<"$out" \
    | while IFS=$'\t' read -r n b r d s fl; do printf '  %-13s %-9s %-12s %-52s %-10s %s\n' "$n" "$b" "$r" "$d" "$s" "$fl"; done
  jq -r '"  offer \(.escalate.build.tier) (\(.escalate.build.model)) for a hard task: only when asked"' <<<"$out"
  if [ "$(jq -r '.mode // ""' <<<"$out")" != command ]; then   # the project's own runtime works in the session: its members
    echo "members"
    if [ "$(jq '.members | length' <<<"$out")" = 0 ]; then echo "  none yet (qargi agent add NAME --project P)"; else
      jq -r '.members[] | "  \(.name)\t\(.roles | join(","))\t\(.model // "-")/\(.effort // "default")\t\(.flags | map("! " + .) | join("; "))"' <<<"$out" \
        | while IFS=$'\t' read -r n a me note; do printf '  %-12s %-22s %-28s %s\n' "${n# }" "$a" "$me" "$note"; done
    fi
  fi
}

# The runtime a request is resolved in (qargi agent for): --runtime, else the `runtime` the entry of the profile names, else the project's own. It must be the
# project's own or one of its extra runtimes (models.extra_runtimes.local), and an extra one must still be usable as it stands. Sets RT, and HASX: the extra
# runtimes of the project on one line, empty for a project that has none; a word of the runtime is printed on that condition and on no other.
profile_runtime() { # role profile-or-empty project -> the runtime the entry of the requested profile names, as written ("?" when it is not a name); nothing when it names none
  local pf; pf=$(pf_json "$3" | jq -c 'del(.roles, .lead)')
  jq -nr --slurpfile d "$DEFAULTS" --argjson pf "$pf" --arg role "$1" --arg rclass "$(role_class "$1")" --arg prof "$2" "$REQUESTED"'
    requested as $pn | ($pf.profiles | objects | .[$pn]? | objects | .runtime?) // empty
    | if type == "string" and test("^[a-z][a-z0-9-]{0,40}$") then . else "?" end'
}

has_extras() { # answers-json -> 0 when the answers list extra runtimes (the cheap reading: a list that names none needs no look at the runtimes)
  jq -e '(.models.extra_runtimes.local? // []) | type == "array" and any(.[]; type == "string")' <<<"$1" >/dev/null 2>&1
}

pick_runtime() { # role profile-or-empty project own-runtime answers-json
  local role=$1 prof=$2 proj=$3 own=$4 want verdict rts
  HASX=''
  if has_extras "$5"; then
    rts=$(apy runtimes "$proj") || exit 1
    HASX=$(jq -r '.extra | join(" ")' <<<"$rts")
  fi
  RT=$own want=$RUNTIME
  [ -n "$want" ] || want=$(profile_runtime "$role" "$prof" "$proj") || exit $?
  [ "$want" != '?' ] || { echo "qargi: the profile of the $role role names a runtime that is not a runtime name (lower-case letters, digits and '-')" >&2; exit 2; }
  [ -n "$want" ] && [ "$want" != "$own" ] || return 0
  [[ " $HASX " == *" $want "* ]] || refuse runtime-not-enabled name="$want"
  verdict=$(apy rtverdict "$proj" "$want") || exit 1
  [ "$verdict" = ok ] || refuse runtime-unusable name="$want" why="$verdict"
  RT=$want
}

resolve_command() { # role profile-or-empty project runtime -> the logical base, selected model and requested effort
  local role=$1 prof=$2 proj=$3 prov=$4 res code
  res=$(command_query "$proj" "$prov" "$CMDJQ" "$role" "$prof" "$(role_class "$role")") || exit $?
  code=$(jq -r .code <<<"$res")
  if [ "$code" != 0 ]; then
    # a project with extra runtimes names the rule when a profile's own model is not one of the runtime it is resolved in
    if [ -n "${HASX:-}" ] && [ "$(jq -r '.model_refused // false' <<<"$res")" = true ]; then
      refuse runtime-profile-model name="$prov" profile="$(jq -r '.err | capture("^the (?<p>[a-z][a-z0-9-]*) profile").p' <<<"$res")"
    fi
    echo "qargi: $(jq -r .err <<<"$res")" >&2; exit "$code"
  fi
  if [ -n "$JSON" ]; then local_answer "$res"; return; fi
  jq -r --arg rt "${HASX:+ $RT}" '.out | "\(.member) \(.model // .model_id) \(.effort // "default") \(.profile)\($rt)"' <<<"$res"
}

local_answer() { # The same JSON for either mode. Prepare reuses this probe when it asks for a profile.
  jq --arg x "$HASX" --arg rt "$RT" --arg sandbox "$sandbox" \
    '.out | if $sandbox != "" then . + {sandbox: $sandbox} else . end
          | if $x != "" then . + {runtime: $rt} else . end' <<<"$1"
}

request_lookup() {
  # prepared_request hashes a read-only profile lookup during prepare and run.
  # The outer verb checks the box. DA_NOSETUP alone must never exempt a public call.
  [ "${DA_NOSETUP:-}" = 1 ] && [ -n "$JSON" ] && [ "$1" = command ] || return 1
  local -a caller
  mapfile -d '' -t caller < "/proc/$PPID/cmdline" || return 1
  local arg
  for arg in "${caller[@]:1}"; do
    case $arg in
      -B|-I) continue;;
      "$root/lib/prepared_request.py"|"$root/lib/local_run.py") return 0;;
      *) return 1;;
    esac
  done
  return 1
}

resolve_for() { # role profile-or-empty project-or-empty -> prints the answer, or the reason on stderr (exit 1, or 2 for a refusal)
  local role=$1 prof=$2 proj=$3 pf prov pd res code noeff=false mem mm want ov mode own bad repo attached=''
  # shellcheck disable=SC2034  # refuse (lib/lib.sh) names the verb and the project of its contract line from these
  PROJECT=$proj QARGI_VERB="agent for"
  pf=$(pf_json "$proj"); own=$(provider_for "$proj" local) || exit $?
  pick_runtime "$role" "$prof" "$proj" "$own" "$pf"
  prov=$RT
  mode=$(dmode "$prov") || exit 1
  sandbox=''
  if ! request_lookup "$mode"; then
    sandbox=$(pymod rolecard sandbox "$proj" "$prov" "$(role_class "$role")" attached) || refuse member-sandbox-off verb="agent for"
    # A second line says that the sandbox attaches, whatever level the owner's exception leaves the run.
    case $sandbox in *$'\n'attached) attached=1 sandbox=${sandbox%$'\n'attached};; esac
  fi
  if [ "$mode" = command ]; then resolve_command "$role" "$prof" "$proj" "$prov"; return; fi
  ! no_effort "$prov" local || noeff=true
  pd=$(pdesc "$prov" local) || exit 1
  res=$(jq -n --slurpfile d "$DEFAULTS" --slurpfile m "$MEMBERS_FILE" --argjson pf "$pf" --argjson tiers "$(jq -c .tiers <<<"$pd")" \
    --argjson aliases "$(jq -c '.aliases // {}' <<<"$pd")" --argjson rc "$(role_classes)" --argjson noeffort "$noeff" \
    --arg role "$role" --arg rclass "$(role_class "$role")" --arg prof "$prof" --arg proj "$proj" "$PJQ$RESOLVEJQ") || die "could not resolve the profile"
  code=$(jq -r .code <<<"$res")
  if [ "$code" != 0 ]; then echo "qargi: $(jq -r .err <<<"$res")" >&2; exit "$code"; fi
  if [ -n "$HASX" ]; then   # with extra runtimes a profile's own model belongs to the runtime it is resolved in: one that is neither in its catalog nor of its pattern is refused
    bad=$(jq -rn --argjson pf "$pf" --argjson pd "$pd" --arg pn "$(jq -r .out.profile <<<"$res")" '($pf.profiles | objects | .[$pn]? | objects | .model? | strings) as $m
      | select(([$pd.tiers[], ($pd.aliases // {})[]] | index($m)) == null and ($m | test($pd.model_pattern // "^.+$") | not)) | $pn')
    [ -z "$bad" ] || refuse runtime-profile-model name="$prov" profile="$bad"
  fi
  # a provider that cannot set the model per dispatch runs the member's own model and no other
  ov=$(pymod provider effective "$prov" local per_dispatch_model_override ${proj:+--project "$proj"} 2>/dev/null) || ov=no
  if [ "$ov" = no ]; then
    mem=$(jq -r .out.member <<<"$res"); mm=$(jq -r '.record.model // ""' <<<"$res")
    want=$(jq -r '.out.model // .out.model_id // ""' <<<"$res")
    if [ -n "$mm" ] && [ -n "$want" ] && [ "$mm" != "$want" ] && [ "$mm" != "$(jq -r '.out.model_id // ""' <<<"$res")" ]; then
      echo "qargi: the provider $prov cannot set the model per dispatch (per_dispatch_model_override is not supported on local), so member $mem (model $mm) cannot run the $(jq -r .out.profile <<<"$res") profile (model $want). Give the $mem base that model (qargi agent remove $mem --project $proj, then qargi agent add $mem --model $want --project $proj), or choose a profile with the model of the member" >&2
      exit 2
    fi
  fi
  if [ -n "$attached" ]; then
    if ! repo=$(repo_path "$proj") || ! apy current "$proj" "$prov" "$repo" "$COPIES" <<<"$res"; then
      echo "qargi: cannot verify the member file for $prov. Check the current checkout and refresh the selected member (qargi agent refresh $(jq -r .out.member <<<"$res") --project $proj) before dispatch" >&2
      exit 1
    fi
  fi
  if [ -n "$JSON" ]; then local_answer "$res"; return; fi
  jq -r --arg rt "${HASX:+ $prov}" '.out | "\(.member) \(.model // "-") \(.effort // "default") \(.profile)\($rt)"' <<<"$res"
  if [ "$(jq -r '.out.model // ""' <<<"$res")" = "" ]; then
    echo "qargi: warning: model $(jq -r '.out.model_id' <<<"$res") has no alias; the definition of member $(jq -r .out.member <<<"$res") applies. To pass an alias, give the profile a tier that has one in place of the model, such as tier: frontier" >&2
  fi
}

# Keep the declared tier separate from a pinned ID's catalog tier. Only a foreign ID needs the fallback.
CLOUDJQ="$RESOLVE_HEAD"'
  refusal // {code: 0, out: {class: $rclass, profile: $pn, base: $p.base, tier: $p.tier, model_id: $p.model_id,
    fallback_tier: (pprofiles[$pn].tier // $d[0].profiles[$pn].tier), effort: $p.effort, opt_in: $p.opt_in}}'

cloud_inst() { # name -> the registry record when the name is a registered cloud instance, else nothing (inst_get dies on a miss: in a subshell)
  [ -f "$REG" ] || return 0
  (inst_get "$1" 2>/dev/null | jq -ec 'select(.location == "cloud")') 2>/dev/null || true
}

resolve_cloud() { # role profile-or-empty project -> prints INSTANCE MODEL EFFORT PROFILE (or --json), or the reason on stderr (exit 1, or 2 for a refusal)
  local role=$1 prof=$2 proj=$3 pf prov pd res code noeff=false base cls model effort req out rc ovm=no ove=yes
  local inst='' why='' ov tier matches
  [ -n "$proj" ] || usage_die "--surface cloud needs --project (the bases are named <project>-worker and <project>-reviewer)"
  pf=$(pf_json "$proj"); prov=$(provider_for "$proj" cloud) || exit $?
  ! no_effort "$prov" cloud || noeff=true
  pd=$(pdesc "$prov" cloud) || exit 1
  res=$(jq -n --slurpfile d "$DEFAULTS" --argjson pf "$pf" --argjson tiers "$(jq -c .tiers <<<"$pd")" \
    --argjson aliases "$(jq -c '.aliases // {}' <<<"$pd")" --argjson rc "$(role_classes)" --argjson noeffort "$noeff" \
    --arg role "$role" --arg rclass "$(role_class "$role")" --arg prof "$prof" "$PJQ$CLOUDJQ") || die "could not resolve the profile"
  code=$(jq -r .code <<<"$res")
  if [ "$code" != 0 ]; then echo "qargi: $(jq -r .err <<<"$res")" >&2; exit "$code"; fi
  prof=$(jq -r .out.profile <<<"$res"); base=$(jq -r .out.base <<<"$res"); cls=$(jq -r .out.class <<<"$res")
  tier=$(jq -r '.out.tier // empty' <<<"$res"); model=$(jq -r '.out.model_id // empty' <<<"$res")
  if [ -z "$tier" ]; then
    # Use the same regex engine and whole-ID match as project.sh, on the cloud provider alone.
    matches=$(python3 -I -c 'import json, re, sys
print("yes" if re.fullmatch(json.load(sys.stdin)["model_pattern"], sys.argv[1]) else "no")' "$model" <<<"$pd" 2>/dev/null) \
      || fail "could not check the model $model: the definition of $prov has no usable model pattern (qargi provider check $prov)"
    if [ "$matches" = no ]; then
      tier=$(jq -r '.out.fallback_tier // empty' <<<"$res")
      [ -n "$tier" ] || usage_die "the model of the $prof profile does not match the cloud provider and the profile has no tier"
      model=$(jq -r --arg t "$tier" '.tiers[$t] // empty' <<<"$pd")
    fi
  fi
  if [ "$(jq -r .out.opt_in <<<"$res")" = true ] && [ -z "$OPTIN" ]; then
    echo "qargi: the $prof profile is opt-in (it runs the frontier model on a cloud session): pass --opt-in when you or the person who dispatches the task names it" >&2; exit 2
  fi
  # the model id and the effort come from the provider's adapter (the profile's tier, on the cloud surface); a model with no tier is used as it is
  effort=$(jq -r '.out.effort // empty' <<<"$res")
  if [ -n "$tier" ] && [ -n "$model" ]; then
    adapter_run "$prov" cloud resolve --check || exit $?
    req=$(jq -nc --arg t "$tier" --arg e "$effort" --arg p "$prof" '{surface: "cloud", tier: $t, effort: (if $e == "" then null else $e end), profile: $p}')
    out=$(adapter_run "$prov" cloud resolve <<<"$req") && rc=0 || rc=$?
    [ "$rc" = 0 ] || die "the adapter of the provider '$prov' could not resolve the $prof profile on the cloud surface (exit $rc): $(jq -r '.error // empty' <<<"$out" 2>/dev/null)"
    model=$(jq -r .model <<<"$out"); effort=$(jq -r '.effort_native // empty' <<<"$out")
  fi
  [ -n "$model" ] || die "the $prof profile resolves to no model on the $prov provider"
  # the base instance takes the model and the effort of the session as overrides: only when the provider is verified to honour them.
  # There is no fallback to an instance of the role (<project>-build ...): such an instance is addressed by its name (qargi send NAME).
  ov=$(pymod provider effective "$prov" cloud per_dispatch_model_override --project "$proj" 2>/dev/null) || ov=no
  [ "$ov" = yes ] && ovm=yes
  if [ -n "$effort" ]; then
    ov=$(pymod provider effective "$prov" cloud per_dispatch_effort_override --project "$proj" 2>/dev/null) || ov=no
    [ "$ov" = yes ] || ove=no
  fi
  [ "$ovm" = yes ] || why=per_dispatch_model_override
  [ "$ove" = yes ] || why=${why:+$why and }per_dispatch_effort_override
  inst=$proj-$base
  if [ -z "$(cloud_inst "$inst")" ]; then
    echo "qargi: no cloud instance is registered for the $role role of project $proj: expected the base $inst (the $cls base; qargi instances list; qargi instances init --location cloud ...). An instance of one role is addressed by its name (qargi send NAME)" >&2
    exit 1
  fi
  if [ "$ovm" != yes ] || [ "$ove" != yes ]; then
    echo "qargi: the instance $inst is registered, but the provider $prov cannot set the model and effort per dispatch on cloud ($why not verified), so it cannot run the $prof profile. Verify the capability in the provider descriptor; an instance of one role is addressed by its name (qargi send NAME)" >&2
    exit 2
  fi
  if [ -n "$JSON" ]; then
    jq -n --arg i "$inst" --arg b "$base" --arg m "$model" --arg e "$effort" --arg p "$prof" --arg c "$cls" \
      '{instance: $i, base: $b, model: $m, effort: (if $e == "" then null else $e end), profile: $p, class: $c}'
    return 0
  fi
  echo "$inst $model ${effort:-default} $prof"
}

# agents.json is {"schema": 2, "projects": {P: {NAME: record}}} (an empty object reads as no members). Any other shape is refused: it is never
# converted and never rewritten (qargi keeps no reader for another format), the verbs stop (exit 2) and say what to do. So does a record without what the verbs need (a non-empty list of roles
# and the path of its file): it would otherwise be refreshed as a read-only member, hide the others in `list`, or be written to a file called "null".
# The records checked are those of the project the verb is about (--project, else the project in effect; `list` without --project shows every project, so it
# checks every one): one hand-broken record of another project does not stop the work of this one.
scope=$PROJ
[ "$verb" = list ] || [ -n "$scope" ] || scope=$(infer_project 2>/dev/null) || scope=''
members_shape_ok || { members_shape_say; exit 2; }
bad=$(jq -r --arg scope "$scope" '(.projects // {}) | to_entries[] | select($scope == "" or .key == $scope) | .key as $p | .value | to_entries[] | .key as $n | .value
    | (if (.roles | type) != "array" or (.roles | length) == 0 or (.roles | any(type != "string")) then "roles (a non-empty list of role names)"
       elif (.file | type) != "string" or .file == "" then "file (the path of its definition)" else empty end) as $f
    | "member \($n) of project \($p) has no \($f)"' "$MEMBERS_FILE" | head -n 1)
[ -z "$bad" ] || { echo "qargi: agents.json: $bad: move the file aside and add the members again (qargi agent add NAME --project P)" >&2; exit 2; }

case $verb in
  add) add;;
  list)
    st=$(member_states "$(role_classes)") || exit 1
    states_note "$st" "$PROJ"
    rows=$(jq -r --argjson st "$st" --arg proj "$PROJ" '[(.projects // {}) | to_entries[] | select($proj == "" or .key == $proj) | .key as $p | .value | to_entries[] | .value + {name: .key, project: $p}]
        | sort_by(.seq // 0)[] | [.project, .name, (.roles | join(",")), (.model // "-") + "/" + (.effort // "default"),
        (.file + (if ($st[.project + "/" + .name] // []) | length > 0 then " (" + (($st[.project + "/" + .name]) | join(", ")) + ": qargi agent refresh " + .name + " --project " + .project + ")" else "" end))] | @tsv' "$MEMBERS_FILE")
    if [ -n "$rows" ]; then column -t -s "$(printf '\t')" <<<"$rows"
    else echo "no members${PROJ:+ in project $PROJ} yet: qargi agent add NAME [--roles build,write,review,test] --project ${PROJ:-P}"; fi
    # what the table cannot show, on standard error and read only: a user-level agent file that bears a member's name, and a git worktree with no project agents
    python3 -I "$root/lib/agent_copies.py" warn "$MEMBERS_FILE" ${PROJ:+"$PROJ"} >&2 || true;;
  rename)
    old=${POS[0]:-}; new=${POS[1]:-}
    [ -n "$old" ] && [ -n "$new" ] || usage_die "usage: qargi agent rename OLD NEW [--project P]"
    mproj=$(member_project "$old") || exit $?
    rec=$(jq -ce --arg p "$mproj" --arg n "$old" '.projects[$p][$n]' "$MEMBERS_FILE")
    prov=$(provider_for "$mproj" local) || exit $?
    valid_name "$new" "$prov"
    jq -e --arg p "$mproj" --arg n "$new" '.projects[$p][$n] != null' "$MEMBERS_FILE" >/dev/null && die "a member named $new exists already in project $mproj"
    f=$(jq -r .file <<<"$rec"); ab=$(jq -r '.roles | join(",")' <<<"$rec")
    # the file carries the name, so the member is rendered again under the new one, into the directory of the old file
    r=$(render_member "$new" "$ab" "$(jq -r --arg d "$(pdesc "$prov" local | jq -r '.aliases.balanced // .tiers.balanced')" '.model // $d' <<<"$rec")" "$(jq -r '.effort // ""' <<<"$rec")" "$prov" "$mproj") || exit 1
    oldrel=$(jq -r '.render.path // ""' <<<"$rec"); base=$(dirname "$f")
    [ -z "$oldrel" ] || [ "${f%/"$oldrel"}" = "$f" ] || base=${f%/"$oldrel"}
    # a member whose runtime links the project's agents belongs in the member render, wherever the old file was
    [ "$(link_mode "$r")" = none ] || base=$(agents_dir "$mproj" "$r") || exit 1
    nf=$base/$(jq -r .path <<<"$r")
    [ ! -e "$nf" ] || die "$nf exists already"
    refuse_if_tracked "agent rename" "$mproj" "$f"     # the old file goes below: never the repository's own
    hide_in_git "agent rename" "$mproj" "$r"
    write_member "$mproj" "$r" "$nf"
    drop_copy "$mproj" "$oldrel"                   # the old copy is qargi's render, never a hand edit: it goes with the name
    # the old file goes unless it was edited by hand (what is on record is the render's hash, as refresh compares it): an edit is kept and named
    kept=''; want=$(jq -r '.render.hash // ""' <<<"$rec")
    if [ -f "$f" ]; then
      if [ -n "$want" ] && [ "$(sha256sum < "$f" | cut -d' ' -f1)" != "$want" ]; then kept=1; else take_away "$f"; fi
    fi
    json_update "$MEMBERS_FILE" '.projects[$p][$new] = (.projects[$p][$old] | .file = $f | .provider = $v | .surface = "local" | .render = $r) | del(.projects[$p][$old])' \
      --arg p "$mproj" --arg old "$old" --arg new "$new" --arg f "$nf" --arg v "$prov" --argjson r "$(member_record "$r")" || not_stored "member $old was not renamed"
    settled
    unhide_in_git "$mproj" "$f"
    echo "renamed member $old -> $new in project $mproj ($nf)"
    [ -z "$kept" ] || echo "qargi: note: $f was edited by hand, so it was kept (the new member is rendered from the definition); move your edits over and delete it" >&2
    link_note "$mproj" "$r" "$nf";;
  refresh)
    n=${POS[0]:-}; [ -n "$n" ] || usage_die "usage: qargi agent refresh NAME [--project P]"
    mproj=$(member_project "$n") || exit $?
    rec=$(jq -ce --arg p "$mproj" --arg n "$n" '.projects[$p][$n]' "$MEMBERS_FILE")
    f=$(jq -r .file <<<"$rec"); [ -n "$f" ] || die "member $n records no definition file"
    prov=$(provider_for "$mproj" local) || exit $?
    r=$(render_member "$n" "$(jq -r '.roles | join(",")' <<<"$rec")" "$(jq -r --arg d "$(pdesc "$prov" local | jq -r '.aliases.balanced // .tiers.balanced')" '.model // $d' <<<"$rec")" \
      "$(jq -r '.effort // ""' <<<"$rec")" "$prov" "$mproj") || exit 1
    # the file and the copy in config are the render's bytes: written again unless they are already those (a hand-edited file is replaced,
    # and the output says so; a missing file comes back)
    drift=''; want=$(jq -r '.render.hash // ""' <<<"$rec"); c=$(copy_of "$mproj" "$(jq -r .path <<<"$r")"); sha=$(jq -r .sha256 <<<"$r")
    [ -z "$want" ] || [ ! -f "$f" ] || same_bytes "$f" "$want" || drift=1
    oldp=$(jq -r '.render.path // ""' <<<"$rec")
    if same_bytes "$f" "$sha"; then
      if ! same_bytes "$c" "$sha" || ! jq -e --arg v "$prov" --argjson r "$(member_record "$r")" '.provider == $v and .surface == "local" and .render == $r' <<<"$rec" >/dev/null; then
        [ "$oldp" = "$(jq -r .path <<<"$r")" ] || drop_copy "$mproj" "$oldp"   # a copy under another path goes
        same_bytes "$c" "$sha" || put_file "$r" "$c" "$mproj"
        store_render || not_stored "the record of member $n was not brought up to date"
        settled
      fi
      echo "member $n is current ($f)"; exit 0
    fi
    # the file refresh writes is the stored one, whatever the runtime's layout says today: that file is checked, and so is the render's
    # path (hide_in_git), before anything is written or dropped
    refuse_if_tracked "agent refresh" "$mproj" "$f"
    hide_in_git "agent refresh" "$mproj" "$r"
    [ "$oldp" = "$(jq -r .path <<<"$r")" ] || drop_copy "$mproj" "$oldp"   # a copy under another path goes
    write_member "$mproj" "$r" "$f"
    store_render || not_stored "member $n was not refreshed"
    settled
    echo "refreshed member $n ($f); sessions started afterwards use it${drift:+; the edits made to the file by hand are gone}"
    link_note "$mproj" "$r" "$f";;
  models) models;;
  remove)
    n=${POS[0]:-}; [ -n "$n" ] || usage_die "usage: qargi agent remove NAME [--project P]"
    mproj=$(member_project "$n") || exit $?
    rec=$(jq -ce --arg p "$mproj" --arg n "$n" '.projects[$p][$n]' "$MEMBERS_FILE")
    f=$(jq -r .file <<<"$rec"); refuse_if_tracked "agent remove" "$mproj" "$f"; [ ! -f "$f" ] || take_away "$f"
    drop_copy "$mproj" "$(jq -r '.render.path // ""' <<<"$rec")"
    json_update "$MEMBERS_FILE" 'del(.projects[$p][$n]) | if (.projects[$p] | length) == 0 then del(.projects[$p]) else . end' --arg p "$mproj" --arg n "$n" \
      || not_stored "member $n was not removed"
    settled
    rmdir "$COPIES/$mproj" 2>/dev/null || true   # its last copy is gone
    unhide_in_git "$mproj" "$f"
    echo "removed member $n of project $mproj${f:+ ($f)}"
    case $f in *.agents/*) echo "qargi: note: a worktree that linked it still has a dangling link; qargi project link $mproj --resource agents drops it" >&2;; esac;;
  for)
    a=${POS[0]:-}
    [ -n "$a" ] && [ "$a" != lead ] && valid_role "$a" || usage_die "usage: qargi agent for ROLE [--profile P] [--runtime NAME] [--project P] [--json]   (a role of: $DA_ROLES)"
    [ -z "$PROFILE" ] || printf '%s' "$PROFILE" | grep -Eq '^[a-z][a-z0-9-]{0,30}$' || usage_die "--profile: a profile name (lower-case letters, digits and '-', at most 31)"
    [ -z "$RUNTIME" ] || printf '%s' "$RUNTIME" | grep -Eq '^[a-z][a-z0-9-]{0,40}$' || usage_die "--runtime: a runtime name (lower-case letters, digits and '-', at most 41)"
    [ -n "$PROJ" ] || PROJ=$(infer_project)
    case $SURFACE in
      ''|local) resolve_for "$a" "$PROFILE" "$PROJ" || exit $?
        [ -n "$JSON" ] || echo "SANDBOX=$sandbox";;
      cloud) [ -z "$RUNTIME" ] || usage_die "--runtime is for the local surface: a cloud instance runs on its own platform"
        [ -n "$PROJ" ] || PROJ=$(infer_project); resolve_cloud "$a" "$PROFILE" "$PROJ";;
      *) usage_die "--surface: local or cloud";;
    esac;;
  *) usage_die "usage: qargi agent add|list|models|rename|refresh|remove|for ...";;
esac
