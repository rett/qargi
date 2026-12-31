#!/usr/bin/env python3
"""qargi provider: the model-provider definitions, shipped (lib/providers/) or in the pack library (QARGI_CONF/packs/providers/NAME/); a name in both places is refused.
A library and a command. Exit status: 0; 1 a failure; 2 no provider, or one that cannot be used as it stands; 3 the provider does not support what the verb needs;
4 (require-barrier) an extra runtime without a barrier of its own.
What is claimed and not verified counts as no. A library pack is used only while it is sealed, and its code runs only from exec_copy().
The plans, tokens and approvals of accept, enable and disable are in lib/provider.sh, the library verbs in lib/conformance/library.py.
Functions take root= and library= for tests: a test that names a root sees a library only when it names one too."""
import copy
import hashlib
import json
import os
import re
import shlex
import stat
import sys
import unicodedata
from datetime import datetime

HERE = os.path.dirname(os.path.realpath(__file__))


def _review():
    """None when this file is run without its neighbours."""
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    try:
        from conformance import review
    except ImportError:
        return None
    return review


def vis(text):
    """Tab and newline stay. Without conformance/ every character that is not printable is written out."""
    r = _review()
    if r:
        return r.vis(text)
    return "".join(c if c.isprintable() or c in "\t\n" else "\\x%02x" % ord(c) if ord(c) < 256 else "\\u%04x" % ord(c) for c in str(text))


_print = print


def print(*args, **kw):
    """A definition comes from files a person may not have written: a control or bidi character in it must not hide or reorder a line."""
    _print(*[vis(a) if isinstance(a, str) else a for a in args], **kw)


TOOL = os.path.dirname(HERE)
PROVIDERS = os.path.join(HERE, "providers")
NAME_RE = re.compile(r"^[a-z][a-z0-9-]*$")
SURFACES = ("local", "cloud")
LIBRARY_VERBS = ("new", "import", "seal", "remove", "enable", "disable", "attest")
TIERS = ("fast", "balanced", "deep", "frontier")


class ProviderError(Exception):
    pass


class NoProvider(ProviderError):
    """Exit status 2. There is no default provider."""


class NoMemberRuntime(ProviderError):
    pass


class Unsupported(ProviderError):
    """A null layout field, or a capability that is not verified: exit status 3."""


class Refused(ProviderError):
    """A definition that cannot be used as it stands: exit status 2."""


class Clash(Refused):
    """The same name is defined twice, as a shipped file and in the pack library."""


class Conflict(Refused):
    """Two packs add the same thing to one runtime, or one adds what it already has: refused, never resolved."""


class Drift(Refused):
    """A library pack that is not sealed, or whose files changed since: not used until it is sealed again."""


class Ambiguous(Refused):
    """A family name that matches more than one runtime on a surface."""


class NoRuntime(Refused):
    pass


class NotServed(Refused):
    """provider_of turns it into NoProvider for a single name."""


NON_PROVIDERS = ("schema-2", "adapter-schema")   # JSON files in lib/providers/ that are not providers


def _conf():
    try:
        sys.path.insert(0, HERE)
        import paths
        return paths.conf()
    except ImportError:                           # a copy of this file without its neighbours (the tests): the same rule by hand
        return os.environ.get("QARGI_CONF") or os.path.join(os.path.expanduser("~"), ".qargi", "config")


def _state_dir():
    try:
        sys.path.insert(0, HERE)
        import paths
        return paths.state()
    except ImportError:
        return os.environ.get("QARGI_STATE") or os.path.join(os.path.expanduser("~"), ".qargi", "state")


def library_dir():
    return os.path.join(_conf(), "packs", "providers")


def _sources(root, library):
    """A test that names its own root sees a library only when it names one too."""
    if root is None:
        return PROVIDERS, (library_dir() if library is None else library)
    return root, library or None


def first_task_dir():
    """The stand-in runtime of `qargi try`, only in a data directory which that verb made: its record names the directory's real path, so a copy elsewhere counts for nothing."""
    home = os.path.realpath(os.path.dirname(_conf()))
    try:
        with open(os.path.join(home, "first-task.json"), encoding="utf-8") as f:
            made = json.load(f)
    except (OSError, ValueError):
        return None
    return os.path.join(HERE, "first-task") if isinstance(made, dict) and made.get("home") == home else None


def _json_names(d):
    try:
        return sorted(f[:-5] for f in os.listdir(d) if f.endswith(".json") and NAME_RE.match(f[:-5]))
    except OSError:
        return []


def _read(e):
    if "raw" not in e and "error" not in e:
        try:
            with open(e["file"]) as f:
                d = json.load(f)
            if isinstance(d, dict):
                e["raw"] = d
            else:
                e["error"] = "%s '%s' is not a JSON object" % (e["kind"] or "provider", e["name"])
        except (OSError, ValueError) as ex:
            e["error"] = "%s '%s' is not readable JSON: %s" % (e["kind"] or "provider", e["name"], ex)
    if "error" in e:
        raise ProviderError(e["error"])
    return e["raw"]


def _kind(e):
    if e["kind"] is None:                         # a library file says what it is
        try:
            k = _read(e).get("kind", "provider")
            e["kind"] = k if isinstance(k, str) else "provider"
        except ProviderError:
            e["kind"] = "provider"                # unreadable: listed, and refused when it is used
    return e["kind"]


def _scan(root, library):
    prepared = first_task_dir() if root is None else None
    root, library = _sources(root, library)
    found = {}
    for d in (root, prepared):
        for n in _json_names(d) if d else ():
            if n not in NON_PROVIDERS:
                found.setdefault(n, []).append({"name": n, "kind": "provider", "origin": "shipped", "file": os.path.join(d, n + ".json"),
                                                "dir": os.path.join(d, n)})
    for n in _json_names(os.path.join(root, "catalogs")):
        found.setdefault(n, []).append({"name": n, "kind": "catalog", "origin": "shipped",
                                        "file": os.path.join(root, "catalogs", n + ".json"), "dir": os.path.join(root, "catalogs")})
    try:
        dirs = sorted(os.listdir(library)) if library else []
    except OSError:
        dirs = []
    for n in dirs:
        f = os.path.join(library, n, "definition.json")
        if NAME_RE.match(n) and os.path.isfile(f):
            found.setdefault(n, []).append({"name": n, "kind": None, "origin": "library", "file": f, "dir": os.path.join(library, n)})
    return found


RECORD = ".pack.json"


def tree_hash(root):
    """Every file but the record, by path, with its executable bit and content (a link by its target)."""
    rows = []
    for dp, dns, fns in os.walk(root, followlinks=False):
        for n in sorted(dns + fns):
            p = os.path.join(dp, n)
            rel = os.path.relpath(p, root)
            if rel == RECORD:
                continue
            if os.path.islink(p):
                rows.append("L %s %s" % (rel, os.readlink(p)))
            elif os.path.isfile(p):
                with open(p, "rb") as f:
                    rows.append("F %s %s %s" % (rel, "x" if os.stat(p).st_mode & 0o111 else "-", hashlib.sha256(f.read()).hexdigest()))
    return hashlib.sha256("\n".join(sorted(rows)).encode("utf-8")).hexdigest()


def pack_record(directory):
    try:
        with open(os.path.join(directory, RECORD)) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def seal_state(e):
    """(state, why): shipped, sealed, unsealed, drift, or unrecorded (put there by hand, read or approved by nobody). Only shipped and sealed are used."""
    if e["origin"] != "library":
        return "shipped", ""
    rec = pack_record(os.path.dirname(e["file"]))
    if rec is None:
        if os.path.lexists(os.path.join(os.path.dirname(e["file"]), RECORD)):
            return "drift", "has a record that cannot be read"
        return "unrecorded", "has no record (put there by hand)"
    if rec.get("sealed") is False or not isinstance(rec.get("sha256"), str):
        return "unsealed", "is not sealed"
    if rec["sha256"] != tree_hash(os.path.dirname(e["file"])):
        return "drift", "changed since it was sealed"
    return "sealed", ""


ENV_DENIED = {
    "HOME": "the run's own home is set by qargi, never the real one", "USER": "the login identity is not handed on", "LOGNAME": "the login identity is not handed on",
    "SHELL": "the login shell is not handed on", "PWD": "the working directory is set by qargi", "OLDPWD": "the working directory is set by qargi",
    "TMPDIR": "the run's temporary directory is set by qargi", "TMP": "the run's temporary directory is set by qargi", "TEMP": "the run's temporary directory is set by qargi",
    "PATH": "the search path is qargi's (absolute entries of the caller's PATH); a pack does not replace it", "IFS": "it changes how a shell splits words",
    "CDPATH": "it changes where a shell goes", "ENV": "a shell startup file", "BASH_ENV": "a shell startup file", "SHELLOPTS": "it changes how a shell behaves",
    "BASHOPTS": "it changes how a shell behaves", "PROMPT_COMMAND": "a command a shell runs by itself", "PS4": "a shell prompt that runs commands",
    "NODE_OPTIONS": "it loads code into node", "NODE_PATH": "it changes where node loads code from", "JAVA_TOOL_OPTIONS": "it loads code into java",
    "_JAVA_OPTIONS": "it loads code into java", "CLASSPATH": "it changes where java loads code from", "GCONV_PATH": "it changes where libc loads code from",
    "LOCPATH": "it changes where libc loads code from", "NLSPATH": "it changes where libc loads code from",
    "EDITOR": "a program other tools run by themselves", "VISUAL": "a program other tools run by themselves", "PAGER": "a program other tools run by themselves",
    "MANPAGER": "a program other tools run by themselves", "BROWSER": "a program other tools run by themselves", "GIT": "qargi's git wrapper of the run",
    "GNUPGHOME": "the user's keys", "NETRC": "the user's stored logins", "KRB5CCNAME": "the user's Kerberos credentials",
    "JDK_JAVA_OPTIONS": "it loads code into java", "FPATH": "it changes where a shell loads functions from", "ZDOTDIR": "a shell startup directory",
    "KSH_ENV": "a shell startup file", "LUA_INIT": "it runs code in lua", "LUA_PATH": "it changes where lua loads code from",
    "LUA_CPATH": "it changes where lua loads code from", "LESSOPEN": "a program less runs by itself", "GLIBC_TUNABLES": "it changes how libc loads and allocates",
    "GOFLAGS": "it changes what go builds and runs", "GOENV": "it changes where go reads its settings from", "INPUTRC": "a readline startup file",
    "TERMINFO": "it changes where terminal definitions are loaded from", "SUDO_ASKPASS": "a program sudo runs by itself",
}
ENV_DENIED_PREFIX = (
    ("GIT_", "the run's git wrapper and its settings are qargi's"), ("QARGI_", "qargi's own settings are not handed on"),
    ("LD_", "it changes what the dynamic loader loads"), ("DYLD_", "it changes what the dynamic loader loads"),
    ("PYTHON", "it changes what python loads"), ("PERL", "it changes what perl loads"), ("RUBY", "it changes what ruby loads"),
    ("BASH_FUNC_", "an exported shell function"), ("XDG_", "the run's own configuration, data and state directories are qargi's"),
    ("SSH_", "the ssh agent and its keys are the user's, and a member never pushes"), ("GPG_", "the user's signing agent"),
    ("GH_", "a forge credential: a member never pushes or calls the forge"), ("GITHUB_", "a forge credential: a member never pushes or calls the forge"),
    ("GITLAB_", "a forge credential: a member never pushes or calls the forge"), ("BITBUCKET_", "a forge credential: a member never pushes or calls the forge"),
    ("NPM_CONFIG_", "it changes what npm runs and where it reads and sends"), ("npm_config_", "it changes what npm runs and where it reads and sends"),
)


def env_pass_problem(name):
    """Refused is what would hand the member the user's home, search path, code loaders, shell startup, ssh agent or forge credentials, or replace what qargi sets.
A name that merely looks like a credential is allowed: the review shows it."""
    if name in ENV_DENIED:
        return ENV_DENIED[name]
    for prefix, why in ENV_DENIED_PREFIX:
        if name.startswith(prefix):
            return why
    return None


HOME_KEYS = ("env", "dir", "link", "skills_dir")
HOME_ENV_SET = ("LANG", "LC_ALL", "TZ", "TERM")          # set by qargi local run for every member, beside what env_pass_problem refuses
HOME_LINK_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,127}$")
HOME_LINKS_MAX = 8
PRIVATE_KEYS = ("set", "expiry")                        # a private link is a copy, not a link
PRIVATE_OPTIONAL = ("refresh",)                         # the command that makes the runtime refresh the real sign-in
REFRESH_KEYS = ("argv", "prompt", "min_remaining_seconds", "timeout_seconds")
REFRESH_REQUIRED = ("argv", "prompt", "timeout_seconds")
REFRESH_PLACEHOLDERS = ("model", "scratch")
REFRESH_TEXT = re.compile(r"^[ -~]{1,200}$")
REFRESH_ARGV_MAX = 40
REFRESH_TIMEOUT_MAX = 600
PRIVATE_ENCODINGS = ("jwt-exp",)                        # the exp claim of a JWT, read without a signature check
PRIVATE_PATH = re.compile(r"^[A-Za-z0-9_-]{1,64}(\.[A-Za-z0-9_-]{1,64}){0,5}$")
PRIVATE_TEXT = re.compile(r"^[ -~]{1,64}$")
PRIVATE_MAX = 8
PRIVATE_MARGIN = 900                                    # the seconds a copy's token must outlast a run's bound by, when the definition names none
PRIVATE_MARGIN_MAX = 86400
HOME_LINK_DENIED = (                                    # under the user's home: never linked into a run, whatever the runtime says
    (".qargi", "qargi's own configuration, state and credentials"), (".ssh", "the user's ssh keys"), (".gnupg", "the user's keys"),
    (".netrc", "the user's stored logins"), (".git-credentials", "the user's stored git logins"), (".gitconfig", "the user's git configuration"),
    (".config/git", "the user's git configuration"), (".config/gh", "a forge credential"), (".config/hub", "a forge credential"),
    (".config/glab-cli", "a forge credential"), (".aws", "a cloud credential"), (".azure", "a cloud credential"), (".config/gcloud", "a cloud credential"),
    (".kube", "a cluster credential"), (".docker", "a registry credential"), (".password-store", "the user's passwords"),
    (".local/share/keyrings", "the user's keyring"), (".pki", "the user's certificates and keys"),
    # a member's write through the link lands in the source: a startup file or a program directory would let it run at the next login or command
    (".bashrc", "a startup file of the user's shell"), (".bash_profile", "a startup file of the user's shell"),
    (".bash_login", "a startup file of the user's shell"), (".bash_logout", "a startup file of the user's shell"),
    (".profile", "a startup file of the user's shell"), (".zshenv", "a startup file of the user's shell"),
    (".zprofile", "a startup file of the user's shell"), (".zshrc", "a startup file of the user's shell"),
    (".zlogin", "a startup file of the user's shell"), (".config/fish", "a startup file of the user's shell"),
    (".config/autostart", "what the user's desktop starts"), (".config/systemd", "what the user's service manager starts"),
    (".config/environment.d", "the environment of the user's services"), (".local/bin", "the user's own programs, on the search path"),
)


def home_link_problem(src):
    """The reason, or None."""
    if not isinstance(src, str) or not src.startswith("~/") or not _plain_relative(src[2:]):
        return "%s is not a plain path under the home (~/PATH, no .., no empty or . part)" % _show(src)
    rel = src[2:]
    for p, why in HOME_LINK_DENIED:
        if rel == p or rel.startswith(p + "/"):
            return "%s is never linked into a run: %s" % (_show(src), why)
    return None


def refresh_problems(rf, where, command=None):
    """The refresh runs once, under the source's lock. Element 0 of argv is the runtime's own command, so that the approval of the executable covers it.
min_remaining_seconds: the larger of it and the run's own need counts, not their sum."""
    if not isinstance(rf, dict):
        return ["%s: %s is not an object {argv, prompt, timeout_seconds}" % (where, _show(rf))]
    bad = ["%s.%s: additional property is not allowed" % (where, k) for k in rf if k not in REFRESH_KEYS]
    bad += ["%s: missing required property '%s'" % (where, k) for k in REFRESH_REQUIRED if k not in rf]
    av = rf.get("argv")
    if "argv" in rf:
        if not isinstance(av, list) or not 1 <= len(av) <= REFRESH_ARGV_MAX or not all(isinstance(a, str) and REFRESH_TEXT.match(a) for a in av):
            bad.append("%s.argv: %s is not a list of one to %d printable one-line texts" % (where, _show(av), REFRESH_ARGV_MAX))
        else:
            if command is not None and av[0] != command:
                bad.append("%s.argv: the command %s is not the runtime's own command %s (dispatch.argv[0]): the approval of an executable covers that one" % (where, _show(av[0]), _show(command)))
            for a in av:
                for m in re.findall(r"\{([^{}]*)\}", a):
                    if m not in REFRESH_PLACEHOLDERS:
                        bad.append("%s.argv: {%s} is not a placeholder here (%s)" % (where, m, ", ".join("{%s}" % n for n in REFRESH_PLACEHOLDERS)))
    if "prompt" in rf and (not isinstance(rf["prompt"], str) or not REFRESH_TEXT.match(rf["prompt"])):
        bad.append("%s.prompt: %s is not 1 to 200 printable characters on one line" % (where, _show(rf["prompt"])))
    t = rf.get("timeout_seconds")
    if "timeout_seconds" in rf and (type(t) is not int or not 1 <= t <= REFRESH_TIMEOUT_MAX):
        bad.append("%s.timeout_seconds: %s is not a whole number of seconds from 1 to %d" % (where, _show(t), REFRESH_TIMEOUT_MAX))
    m = rf.get("min_remaining_seconds", 0)
    if type(m) is not int or not 0 <= m <= PRIVATE_MARGIN_MAX:
        bad.append("%s.min_remaining_seconds: %s is not a whole number of seconds from 0 to %d" % (where, _show(m), PRIVATE_MARGIN_MAX))
    return bad


def private_problems(ln, at, command=None):
    """A private link is a copy of the source with `set` applied, never written back. Both keys are required: a copy that cannot refresh must say how long it lasts."""
    pv = ln.get("private")
    where = "%s.private" % at
    if not isinstance(pv, dict):
        return ["%s: %s is not an object {set, expiry}" % (where, _show(pv))]
    bad = ["%s.%s: additional property is not allowed" % (where, k) for k in pv if k not in PRIVATE_KEYS + PRIVATE_OPTIONAL]
    bad += ["%s: missing required property '%s'" % (where, k) for k in PRIVATE_KEYS if k not in pv]
    st = pv.get("set")
    if "set" in pv:
        if not isinstance(st, dict) or not st or len(st) > PRIVATE_MAX:
            bad.append("%s.set: %s is not an object of one to %d {PATH: TEXT}" % (where, _show(st), PRIVATE_MAX))
        else:
            for k, v in st.items():
                if not isinstance(k, str) or not PRIVATE_PATH.match(k):
                    bad.append("%s.set: %s is not a dotted path of keys (letters, digits, _ and -, at most 6 parts)" % (where, _show(k)))
                if not isinstance(v, str) or not PRIVATE_TEXT.match(v):
                    bad.append("%s.set[%s]: the text is not 1 to 64 printable characters on one line" % (where, _show(k)))
    ex = pv.get("expiry")
    if "expiry" in pv:
        if not isinstance(ex, dict):
            bad.append("%s.expiry: %s is not an object {path, encoding}" % (where, _show(ex)))
        else:
            bad += ["%s.expiry.%s: additional property is not allowed" % (where, k) for k in ex if k not in ("path", "encoding", "margin_seconds")]
            bad += ["%s.expiry: missing required property '%s'" % (where, k) for k in ("path", "encoding") if k not in ex]
            if "path" in ex and (not isinstance(ex["path"], str) or not PRIVATE_PATH.match(ex["path"])):
                bad.append("%s.expiry.path: %s is not a dotted path of keys" % (where, _show(ex["path"])))
            m = ex.get("margin_seconds", PRIVATE_MARGIN)
            if type(m) is not int or not 0 <= m <= PRIVATE_MARGIN_MAX:
                bad.append("%s.expiry.margin_seconds: %s is not a whole number of seconds from 0 to %d" % (where, _show(m), PRIVATE_MARGIN_MAX))
            if "encoding" in ex and ex["encoding"] not in PRIVATE_ENCODINGS:
                bad.append("%s.expiry.encoding: %s is not one of %s" % (where, _show(ex["encoding"]), ", ".join(PRIVATE_ENCODINGS)))
    if isinstance(st, dict) and isinstance(ex, dict) and isinstance(ex.get("path"), str):
        for k in st:                                     # a placeholder at the expiry path, or at a part of it, would replace the token the expiry is read from
            if isinstance(k, str) and (ex["path"] == k or ex["path"].startswith(k + ".")):
                bad.append("%s.set[%s]: the placeholder would replace the token at expiry.path %s (a set path is neither the expiry path nor a part of it)" % (where, _show(k), _show(ex["path"])))
    if "refresh" in pv:
        bad += refresh_problems(pv["refresh"], where + ".refresh", command)
    frm = ln.get("from")
    if isinstance(frm, str) and not frm.endswith(".json"):
        bad.append("%s: the source %s of a private copy is a JSON file (its name ends in .json)" % (where, _show(frm)))
    return bad


def home_problems(home, env_pass=(), shape=True, command=None):
    """shape: also the types and keys, for qargi local run, which reads a definition without the schema."""
    if home is None:
        return []
    if not isinstance(home, dict):
        return ["dispatch.home: %s is not an object {env, dir, link}" % _show(home)] if shape else []
    bad = []
    if shape:
        bad += ["dispatch.home.%s: additional property is not allowed" % k for k in home if k not in HOME_KEYS]
        bad += ["dispatch.home: missing required property '%s'" % k for k in ("env", "dir") if k not in home]
    env = home.get("env")
    if isinstance(env, str):
        why = env_pass_problem(env) or ("qargi local run sets it for every member" if env in HOME_ENV_SET else None)
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", env):
            bad.append("dispatch.home.env: %s is not a variable name" % _show(env))
        elif why:
            bad.append("dispatch.home.env: %s is never set for a runtime: %s" % (env, why))
        elif env in (env_pass or ()):
            bad.append("dispatch.home.env: %s is also in dispatch.env_pass; the run home replaces the caller's value, so name it once" % env)
    elif shape and "env" in home:
        bad.append("dispatch.home.env: %s is not of type string" % _show(env))
    d = home.get("dir")
    if isinstance(d, str):
        if not _plain_relative(d):
            bad.append("dispatch.home.dir: %s is not a directory inside the run home (a relative path, no .., no ~, no empty or . part)" % _show(d))
    elif shape and "dir" in home:
        bad.append("dispatch.home.dir: %s is not of type string" % _show(d))
    links = home.get("link", [])
    if not isinstance(links, list):
        return bad + (["dispatch.home.link: %s is not a list of {from, to}" % _show(links)] if shape else [])
    if len(links) > HOME_LINKS_MAX:
        bad.append("dispatch.home.link: %d links are more than the %d a run home may hold" % (len(links), HOME_LINKS_MAX))
    seen = set()
    for i, ln in enumerate(links):
        if not isinstance(ln, dict):
            bad += ["dispatch.home.link[%d]: %s is not an object {from, to}" % (i, _show(ln))] if shape else []
            continue
        if shape:
            bad += ["dispatch.home.link[%d].%s: additional property is not allowed" % (i, k) for k in ln if k not in ("from", "to", "private")]
            bad += ["dispatch.home.link[%d]: missing required property '%s'" % (i, k) for k in ("from", "to") if k not in ln]
        if "from" in ln:
            why = home_link_problem(ln["from"])
            if why:
                bad.append("dispatch.home.link[%d].from: %s" % (i, why))
        if "private" in ln:
            bad += private_problems(ln, "dispatch.home.link[%d]" % i, command)
        to = ln.get("to")
        if "to" in ln and (not isinstance(to, str) or not HOME_LINK_NAME.match(to) or to in (".", "..")):
            bad.append("dispatch.home.link[%d].to: %s is not a plain file name (letters, digits, . _ and -, no /)" % (i, _show(to)))
        elif isinstance(to, str):
            if to in seen:
                bad.append("dispatch.home.link[%d].to: %s is linked twice" % (i, _show(to)))
            seen.add(to)
    if 'skills_dir' in home:
        skills = home['skills_dir']
        if not isinstance(skills, str) or not _plain_relative(skills):
            bad.append('dispatch.home.skills_dir: a relative directory inside the private home is required')
        elif skills.split('/')[0] in seen | {x + '.from-run' for x in seen}:
            bad.append('dispatch.home.skills_dir: overlaps a credential destination or its .from-run residue')
    return bad


def user_dirs(doc, members=()):
    """{label: real path} where a member run may never link, write through or lock a sign-in: the places of the user's own sessions.
members: the directories the link sources name. A CODEX_HOME that is one of them by name is exempt, for a lead that signs in as a member there;
one that only resolves to the same place is not."""
    res = (doc or {}).get("resources") if isinstance((doc or {}).get("resources"), dict) else {}
    sk = res.get("skills") if isinstance(res.get("skills"), dict) else {}
    ins = res.get("instructions") if isinstance(res.get("instructions"), dict) else {}
    ex = sk.get("exclusion") if isinstance(sk.get("exclusion"), dict) else {}
    home = os.path.realpath(os.path.expanduser("~"))
    found = {"~/.codex": os.path.realpath(os.path.join(home, ".codex"))}
    for v in (ins.get("user_file"), ex.get("file"), sk.get("user_dir")):
        if isinstance(v, str) and v.startswith("~/") and _plain_relative(v[2:]) and "/" in v[2:]:
            d = os.path.dirname(v)
            found[d] = os.path.realpath(os.path.join(home, d[2:]))
    disp = (doc or {}).get("dispatch") if isinstance((doc or {}).get("dispatch"), dict) else {}
    h = disp.get("home") if isinstance(disp.get("home"), dict) else {}
    for var in sorted({"CODEX_HOME", h.get("env") if isinstance(h.get("env"), str) else "CODEX_HOME"}):
        val = os.environ.get(var)
        if val:
            if os.path.abspath(os.path.expanduser(val)) not in members:
                found["$" + var] = os.path.realpath(os.path.expanduser(val))
    return found


def _source_real(frm):
    return os.path.realpath(os.path.join(os.path.realpath(os.path.expanduser("~")), frm[2:]))


def home_source_forbidden(doc, runtime):
    """The refusal, or None, of the first link whose source resolves into the user's own sign-in. The file need not exist: check and seal ask it of any definition."""
    disp = doc.get("dispatch") if isinstance(doc, dict) else None
    h = disp.get("home") if isinstance(disp, dict) else None
    if not isinstance(h, dict) or not isinstance(h.get("link"), list):
        return None
    argv = disp.get("argv")
    cmd = argv[0] if isinstance(argv, list) and argv and isinstance(argv[0], str) else runtime
    for ln in h["link"]:
        frm = ln.get("from") if isinstance(ln, dict) else None
        if home_link_problem(frm):
            continue                                     # home_problems says why this path is refused
        real = _source_real(frm)
        decl = os.path.dirname(frm[2:])
        members = {os.path.abspath(os.path.join(h0, decl)) for h0 in (os.path.expanduser("~"), os.path.realpath(os.path.expanduser("~")))}   # the directory the definition names, with no link of it followed
        for d, dreal in sorted(user_dirs(doc, members).items()):
            if real == dreal or real.startswith(dreal + os.sep):
                where = ("the directory your environment's %s names" % " or ".join(sorted({"CODEX_HOME", str(h.get("env"))}))) if d.startswith("$") else d
                return ("the sign-in %s for %s member runs resolves inside %s, the directory of your own sign-in, which a member run never links, "
                        "writes through or locks.\n%s" % (frm, runtime, where, _login_how(h, frm, cmd)))
    return None


def login_command(h, frm, cmd):
    return "%s=%s %s login" % (h.get("env"), os.path.dirname(frm), cmd)


def _login_how(h, frm, cmd):
    return ("A member run signs in on its own and never uses your own sign-in. Sign in once for members, with its own directory (make it first):\n  mkdir -p %s && chmod 700 %s && %s"
            % (os.path.dirname(frm), os.path.dirname(frm), login_command(h, frm, cmd)))


def home_source_problem(doc, runtime):
    """The refusal, or None: a member signs in on its own, so a source in the user's own sign-in, a missing one and one that is no regular file are refused.
The message has the declared paths (~/PATH), never a real one."""
    why = home_source_forbidden(doc, runtime)
    if why:
        return why
    disp = doc.get("dispatch") if isinstance(doc, dict) else None
    h = disp.get("home") if isinstance(disp, dict) else None
    if not isinstance(h, dict) or not isinstance(h.get("link"), list):
        return None
    argv = disp.get("argv")
    cmd = argv[0] if isinstance(argv, list) and argv and isinstance(argv[0], str) else runtime
    home = os.path.realpath(os.path.expanduser("~"))
    for ln in h["link"]:
        frm = ln.get("from") if isinstance(ln, dict) else None
        if home_link_problem(frm):
            continue
        src = os.path.join(home, frm[2:])
        real = os.path.realpath(src)
        how = _login_how(h, frm, cmd)
        if not os.path.lexists(src) or not os.path.exists(real):
            return "the sign-in %s for %s member runs does not exist (a link to a missing file is the same).\n%s" % (frm, runtime, how)
        if not os.path.isfile(real):
            return "the sign-in %s for %s member runs is not a regular file.\n%s" % (frm, runtime, how)
    return None


def pack_env(home, tmp):
    """Of the caller's only the absolute entries of PATH. The same shape as the environment of a renderer (render.py) and a member (local_run.py)."""
    path = os.pathsep.join(p for p in os.environ.get("PATH", "").split(os.pathsep) if p.startswith("/")) or "/usr/local/bin:/usr/bin:/bin"
    return {"PATH": path, "HOME": home, "TMPDIR": tmp, "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "TZ": "UTC", "TERM": "dumb"}


def exec_copy(name, rel, root=None, library=None, tmp=None):
    """(directory, path): the private copy of a sealed pack and the executable rel in it. The hashes are checked before the copy and again on it, so what runs is what was
approved. The caller removes it with discard_exec_copy(directory): what must go is the PARENT of directory."""
    import shutil
    import tempfile
    e = entry_any(name, root, library)
    if e is None or e["origin"] != "library":
        raise Refused("'%s' is not a library pack; only a library pack's executables are checked this way (a shipped one is part of the tool)" % name)
    src = os.path.dirname(e["file"])
    state, why = seal_state(e)
    rec = pack_record(src) or {}
    if state != "sealed":
        raise Drift("pack '%s' %s; its executables are not run" % (name, why or state))
    want = (rec.get("executables") or {}).get(rel)
    n = os.path.normpath(rel) if isinstance(rel, str) else ""
    if not want or n != rel or rel.startswith(("/", "..")):
        raise Refused("'%s' is not an executable approved for the pack '%s'" % (rel, name))
    d = tempfile.mkdtemp(prefix="qargi-exec.", dir=tmp)
    try:
        dst = os.path.join(d, name)
        shutil.copytree(src, dst, symlinks=True)
        got = tree_hash(dst)
        with open(os.path.join(dst, rel), "rb") as f:
            gotx = hashlib.sha256(f.read()).hexdigest()
        if got != rec["sha256"] or gotx != want:
            raise Drift("pack '%s' changed while it was being copied; its executables are not run" % name)
    except BaseException:
        shutil.rmtree(d, ignore_errors=True)
        raise
    return dst, os.path.join(dst, rel)


def discard_exec_copy(directory):
    """Refuses a directory whose parent is not a qargi-exec.* one, so that a wrong argument cannot delete anything above it."""
    import shutil
    parent = os.path.dirname(os.path.abspath(directory))
    if not os.path.basename(parent).startswith("qargi-exec."):
        raise ProviderError("%s is not a copy made by exec_copy; not removed" % directory)
    shutil.rmtree(parent, ignore_errors=True)


def names(root=None, library=None):
    """A name defined in both places is listed once; using it is refused."""
    return sorted(n for n, es in _scan(root, library).items() if any(_kind(e) == "provider" for e in es))


def _pick(name, kind, root, library):
    """Clash for a name defined both shipped and in the library, whatever its kinds."""
    es = _scan(root, library).get(name, [])
    if len({e["origin"] for e in es}) > 1:
        raise Clash("'%s' is defined twice (shipped and library); qargi provider remove %s, or rename it" % (name, name))
    es = [e for e in es if _kind(e) == kind]
    if es and es[0]["origin"] == "library":
        state, why = seal_state(es[0])
        if state == "unrecorded":
            raise Drift("%s '%s' %s and was never reviewed, so it is not used; read it and seal it (qargi provider seal %s), or qargi provider import it from its source"
                        % (kind, name, why, name))
        if state != "sealed":
            raise Drift("%s '%s' %s; qargi provider check %s, then qargi provider seal %s" % (kind, name, why, name, name))
    return es[0] if es else None


def entry_any(name, root=None, library=None):
    """The seal is not checked: this is for the verbs that manage packs. Clash for a name defined twice."""
    if not isinstance(name, str) or not NAME_RE.match(name) or name in NON_PROVIDERS:
        return None
    es = _scan(root, library).get(name, [])
    if len({e["origin"] for e in es}) > 1:
        raise Clash("'%s' is defined twice (shipped and library); qargi provider remove %s, or rename it" % (name, name))
    if es:
        _kind(es[0])
    return es[0] if es else None


def _entry(name, root=None, library=None):
    if not isinstance(name, str) or not NAME_RE.match(name) or name in NON_PROVIDERS:
        raise ProviderError("unknown provider '%s'" % name)
    e = _pick(name, "provider", root, library)
    if e is None:
        raise ProviderError("unknown provider '%s'; available: %s" % (name, ", ".join(names(root, library)) or "none"))
    return e


def origin(name, root=None, library=None):
    return _entry(name, root, library)["origin"]


def _docs(e):
    """surface -> definition"""
    raw = _read(e)
    if not (type(raw.get("schema")) is int and raw["schema"] == 2):
        raise ProviderError("'%s' is not a definition of schema 2 (its schema is %s); see lib/providers/schema-2.json" % (e["name"], _show(raw.get("schema"))))
    if raw.get("kind") != "provider":
        raise ProviderError("'%s' is a %s, not a provider" % (e["name"], raw.get("kind")))
    if e["origin"] == "library" and raw.get("provider") != e["name"]:
        raise ProviderError("library definition '%s' declares provider '%s'; the directory and the name must agree" % (e["name"], raw.get("provider")))
    if raw.get("surface") not in SURFACES:
        raise ProviderError("provider '%s' has no valid surface (one of %s)" % (e["name"], ", ".join(SURFACES)))
    return {raw["surface"]: raw}


def surfaces_of(name, root=None, library=None):
    return list(_docs(_entry(name, root, library)))


def definition(name, surface=None, root=None, library=None, *, probe_ok=False):
    """A copy. probe_ok: the member sandbox was probed, so the copy reports the effective reads."""
    docs = _docs(_entry(name, root, library))
    if surface is None:
        if len(docs) != 1:
            raise ProviderError("provider %s serves %s; name the surface" % (name, ", ".join(docs) or "no surface"))
        surface = next(iter(docs))
    if surface not in docs:
        raise ProviderError("the provider %s does not list the surface %s" % (name, surface))
    doc = copy.deepcopy(docs[surface])
    if _strong_sandbox(doc, probe_ok):
        doc["dispatch"]["reads"] = {"confined": True}
    return doc


def composed(name, surface=None, project=None, root=None, library=None, conf=None, render=False, operation=None):
    """With a project, the runtime composed with the extensions it enabled (compose()): what a consumer of a project must act on."""
    base = definition(name, surface, root, library)
    if not project:
        return base
    return compose(name, base["surface"], project, root=root, library=library, conf=conf, render=render, operation=operation)["definition"]


def definitions_unsealed(name, root=None, library=None):
    """WITHOUT a look at the seal, for a reader that must see what a definition names (the guard's protected directories). Never use it to run or trust anything."""
    e = entry_any(name, root, library)
    if e is None or _kind(e) != "provider":
        raise ProviderError("unknown provider '%s'" % name)
    return copy.deepcopy(_docs(e))


def every_definition(root=None, library=None):
    """[(name, file, twice, reader)], also of a name that is defined twice. The reader does not look at the seal: never run or trust what it gives."""
    return [(name, e["file"], e["origin"] == "library" and any(o["origin"] == "shipped" for o in es), lambda e=e: copy.deepcopy(_docs(e)))
            for name, es in sorted(_scan(root, library).items()) for e in es if _kind(e) == "provider"]


def catalog(family, root=None, library=None):
    """Clash when it is defined in both places."""
    e = _pick(family, "catalog", root, library) if isinstance(family, str) and NAME_RE.match(family) else None
    if e is None:
        raise ProviderError("no catalog '%s'" % family)
    raw = _read(e)
    if not (type(raw.get("schema")) is int and raw["schema"] == 2 and raw.get("kind") == "catalog"):
        raise ProviderError("catalog '%s' is not a catalog (schema 2, kind catalog)" % family)
    return raw


def models_of(name, surface=None, root=None, library=None, project=None, conf=None):
    """A tier not given takes '*'; a level the runtime does not have is None."""
    return _resolve_models(composed(name, surface, project, root, library, conf), root, library)


def _resolve_models(doc, root=None, library=None):
    m = doc.get("models") if isinstance(doc.get("models"), dict) else {}
    if "catalog" in m:
        cat = catalog(m["catalog"], root, library)
        pattern, tiers, effort, use = cat.get("pattern"), cat.get("tiers"), cat.get("effort"), m.get("use")
    else:
        pattern, tiers, effort, use = m.get("pattern"), m.get("tiers"), m.get("effort"), None
    tiers = tiers if isinstance(tiers, dict) else {}
    out = {}
    for t in TIERS:
        row = tiers.get(t) if isinstance(tiers.get(t), dict) else tiers.get("*")
        if not isinstance(row, dict):
            raise ProviderError("provider %s: tier '%s' resolves to no model" % (doc.get("provider"), t))
        out[t] = copy.deepcopy(row)
    effort = effort if isinstance(effort, dict) else {}
    return {"pattern": pattern, "tiers": out, "effort": {k: effort.get(k) for k in EFFORTS}, "use": use, "catalog": m.get("catalog")}


def model_for(models, tier):
    """The alias when the runtime uses aliases and the tier has one, else the id."""
    row = models["tiers"][tier]
    return row["alias"] if models.get("use") == "alias" and row.get("alias") else row["model"]


def summary(name, surface=None, root=None, library=None):
    """The adapter is relative to the tool root, and None for a library pack's: that one runs only as a sealed copy."""
    doc = definition(name, surface, root, library)
    m = _resolve_models(doc, root, library)
    ad = doc.get("adapter")
    return {"provider": doc["provider"], "surface": doc["surface"], "surfaces": surfaces_of(name, root, library),
            "model_pattern": m["pattern"], "use": m["use"], "tier_detail": m["tiers"],
            "tiers": {t: m["tiers"][t]["model"] for t in TIERS}, "aliases": {t: m["tiers"][t].get("alias") for t in TIERS},
            "effort": m["effort"], "reserved_names": list(_dict(doc.get("agents")).get("reserved_names") or []),
            "adapter": "lib/providers/%s/%s" % (doc["provider"], ad) if isinstance(ad, str) and _entry(name, root, library)["origin"] == "shipped" else None}


def _dict(v):
    return v if isinstance(v, dict) else {}


def _is_date(v):
    if not isinstance(v, str) or not re.match(r"^\d{4}-\d{2}-\d{2}$", v):
        return False
    try:
        datetime.strptime(v, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def _type_ok(v, t):
    if t == "null":
        return v is None
    if t == "string":
        return isinstance(v, str)
    if t == "object":
        return isinstance(v, dict)
    if t == "array":
        return isinstance(v, list)
    if t == "integer":
        return isinstance(v, int) and not isinstance(v, bool)
    if t == "boolean":
        return isinstance(v, bool)
    return False


def _show(v):
    return repr(v) if isinstance(v, str) else json.dumps(v)


def _check(v, s, root, path, out):
    """The subset: type, enum, const, pattern, format date, required, properties, minProperties, additionalProperties false, items, minItems, minLength, uniqueItems, local $ref."""
    if "$ref" in s:
        node = root
        for part in s["$ref"].lstrip("#/").split("/"):
            node = node[part]
        merged = dict(node)
        merged.update({k: x for k, x in s.items() if k != "$ref"})
        return _check(v, merged, root, path, out)
    if "type" in s:
        ts = s["type"] if isinstance(s["type"], list) else [s["type"]]
        if not any(_type_ok(v, t) for t in ts):
            out.append((path, "%s is not of type %s" % (_show(v), ", ".join(ts))))
            return
    if "const" in s and not (type(v) is type(s["const"]) and v == s["const"]):
        what = "the supported version" if path == "schema" else "the required value"
        out.append((path, "%s is not %s %s" % (_show(v), what, _show(s["const"]))))
        return
    if "enum" in s and not any(type(v) is type(e) and v == e for e in s["enum"]):
        out.append((path, "%s is not one of %s" % (_show(v), ", ".join(str(e) for e in s["enum"]))))
        return
    if s.get("format") == "date" and v is not None and not _is_date(v):
        out.append((path, "%s is not a date (YYYY-MM-DD)" % _show(v)))
    if "pattern" in s and isinstance(v, str) and not re.search(s["pattern"], v):
        out.append((path, "%s does not match %s" % (_show(v), s["pattern"])))
    if "minLength" in s and isinstance(v, str) and len(v) < s["minLength"]:
        out.append((path, "is shorter than %d character%s" % (s["minLength"], "" if s["minLength"] == 1 else "s")))
    if isinstance(v, dict):
        props = s.get("properties", {})
        if len(v) < s.get("minProperties", 0):
            out.append((path, "needs at least %d propert%s" % (s["minProperties"], "y" if s["minProperties"] == 1 else "ies")))
        for k in s.get("required", []):
            if k not in v:
                if path == "tiers":
                    out.append((path, "missing tier '%s'" % k))
                else:
                    out.append((path, "missing required property '%s'" % k))
        for k, x in v.items():
            sub = (path + "." if path else "") + k
            if k in props:
                _check(x, props[k], root, sub, out)
            elif s.get("additionalProperties") is False:
                out.append((sub, "unknown capability" if path == "capabilities" else "additional property is not allowed"))
    if isinstance(v, list):
        if len(v) < s.get("minItems", 0):
            out.append((path, "needs at least %d item%s" % (s["minItems"], "" if s["minItems"] == 1 else "s")))
        if s.get("uniqueItems") and len(set(json.dumps(x, sort_keys=True) for x in v)) != len(v):
            out.append((path, "has a duplicate item"))
        if "items" in s:
            for i, x in enumerate(v):
                _check(x, s["items"], root, "%s[%d]" % (path, i), out)


def _msg(path, text):
    return (path + ": " if path else "") + text


def _control_problems(d):
    """Judged on the parsed document: a JSON escape hides one from a scan of the file. It is the only finding returned, as other messages would carry the text they complain about."""
    r = _review()
    if r:
        return [("fail", m) for m in r.strings_problems(d)]
    out = []

    def walk(x, path):                           # without conformance/: the same rule by str.isprintable (a little stricter)
        if isinstance(x, dict):
            for k, v in x.items():
                here = "%s.%s" % (path, k) if path else str(k)
                if isinstance(k, str) and not k.isprintable():
                    out.append(("fail", "%s: the key has a control or bidi character, which can change what a reader sees; a definition holds plain one-line text" % vis(here)))
                walk(v, here)
        elif isinstance(x, list):
            for i, v in enumerate(x):
                walk(v, "%s[%d]" % (path, i))
        elif isinstance(x, str) and not x.isprintable():
            out.append(("fail", "%s: the value has a control or bidi character, which can change what a reader sees; a definition holds plain one-line text" % vis(path or "the document")))
    walk(d, "")
    return out[:10]


KINDS = ("provider", "catalog")
EFFORTS = ("low", "medium", "high", "xhigh", "max")


def schema2():
    with open(os.path.join(PROVIDERS, "schema-2.json")) as f:
        return json.load(f)


def capabilities2():
    return tuple(schema2()["$defs"]["provider"]["properties"]["capabilities"]["properties"])


def _inside(v):
    return isinstance(v, str) and bool(v) and not v.startswith(("/", "~")) and ".." not in v.split("/")


def _in_home(v):
    return isinstance(v, str) and v.startswith("~/") and ".." not in v.split("/")


def _tier_problems(pattern, tiers, prefix, pat_path):
    bad, rx = [], None
    if isinstance(pattern, str):
        try:
            rx = re.compile(pattern)
        except re.error as e:
            bad.append("%s: not a regular expression (%s)" % (pat_path, e))
    if not isinstance(tiers, dict):
        return bad
    for slot, row in tiers.items():
        if rx and isinstance(row, dict) and isinstance(row.get("model"), str) and not rx.search(row["model"]):
            bad.append("%s%s.model: '%s' does not match pattern %s" % (prefix, slot, row["model"], pattern))
    for t in TIERS:
        if t not in tiers and "*" not in tiers:
            bad.append("%s: tier '%s' resolves to no model (give it or '*')" % (prefix.rstrip("."), t))
    return bad


def _models_problems(m):
    if not isinstance(m, dict):
        return []
    has_ref = "catalog" in m
    inline = [k for k in ("pattern", "tiers", "effort") if k in m]
    if has_ref and inline:
        return ["models: a catalog reference and inline models are two forms; give one"]
    if has_ref:
        return [] if "use" in m else ["models: a catalog reference needs use (alias or id)"]
    if "use" in m:
        return ["models: use belongs to a catalog reference"]
    if not ("pattern" in m or "tiers" in m):
        return ["models: needs a catalog reference or inline models (pattern and tiers)"]
    bad = [] if "tiers" in m else ["models: inline models need tiers"]
    bad += [] if "pattern" in m else ["models: inline models need pattern"]
    return bad or _tier_problems(m["pattern"], m["tiers"], "models.tiers.", "models.pattern")


def _path_problem(label, v, user_ok, inside_ok=True):
    """The reason, or None: a checkout path is relative with no .., a user path starts with ~/."""
    if not isinstance(v, str):
        return None
    if _in_home(v) and user_ok:
        return None
    if _inside(v) and inside_ok:
        return None
    if user_ok and not inside_ok:
        return "%s: '%s' does not start with ~/" % (label, v)
    return "%s: '%s' is not a path inside the checkout (relative, no ..)" % (label, v)


EXCLUSION_NEEDS = {"settings-key": ("files", "pointer", "shape", "off"), "config-list": ("file", "format", "pointer", "match", "off"),
                   "deny-list": ("file", "format", "pointer")}


def _exclusion_problems(label, ex, settings_scopes):
    if not isinstance(ex, dict) or ex.get("form") not in EXCLUSION_NEEDS:
        return []
    need = EXCLUSION_NEEDS[ex["form"]]
    if any(k not in ex for k in need):
        return ["%s: form %s needs %s" % (label, ex["form"], ", ".join(need[:-1]) + " and " + need[-1])]
    bad = []
    if ex["form"] != "settings-key":
        p = _path_problem(label + ".file", ex.get("file"), True)
        bad += [p] if p else []
    for sc in ex.get("files") or []:
        if sc not in settings_scopes:
            bad.append("%s.files: scope '%s' is not among resources.settings.files" % (label, sc))
    return bad


def _plain_relative(v):
    """As normpath writes it."""
    return isinstance(v, str) and bool(v) and not v.startswith(("/", "~")) and os.path.normpath(v) == v and v != "." and ".." not in v.split("/")


def _checkout_problems(places, surface):
    if not isinstance(places, list):
        return []
    bad, seen = [], set()
    for i, p in enumerate(places):
        if not isinstance(p, dict):
            continue                                       # the schema reports the type
        lab, path = "resources.checkout[%d]" % i, p.get("path")
        if isinstance(path, str) and path and not _plain_relative(path):
            bad.append("%s.path: '%s' is not a path inside the checkout (relative, no .., no ~, no . or empty part)" % (lab, path))
        if isinstance(surface, str) and isinstance(p.get("surface"), str) and p["surface"] != surface:
            bad.append("%s.surface: '%s' is not the definition's surface '%s'" % (lab, p["surface"], surface))
        if isinstance(path, str) and isinstance(p.get("type"), str):
            if (path, p["type"]) in seen:
                bad.append("%s: '%s' is listed twice as %s" % (lab, path, p["type"]))
            seen.add((path, p["type"]))
    return bad


def _resource_problems(res, extension=False, surface=None):
    if not isinstance(res, dict):
        return []
    bad = _checkout_problems(res.get("checkout"), surface)

    def add(p):
        if p:
            bad.append(p)
    st = res.get("settings") if isinstance(res.get("settings"), dict) else {}
    scopes = {f.get("scope") for f in st.get("files") or [] if isinstance(f, dict)}
    for kind in ("skills", "agents"):
        r = res.get(kind)
        if not isinstance(r, dict):
            continue
        add(_path_problem("resources.%s.project_dir" % kind, r.get("project_dir"), False))
        add(_path_problem("resources.%s.user_dir" % kind, r.get("user_dir"), True, inside_ok=False))
        bad += _exclusion_problems("resources.%s.exclusion" % kind, r.get("exclusion"), scopes)
    ins = res.get("instructions")
    if isinstance(ins, dict):
        for i, n in enumerate(ins.get("project_file") or []):
            if not isinstance(n, str) or not n or "/" in n or n in (".", ".."):
                bad.append("resources.instructions.project_file[%d]: '%s' is not a plain file name" % (i, n))
        add(_path_problem("resources.instructions.user_file", ins.get("user_file"), True, inside_ok=False))
    mcp = res.get("mcp")
    if isinstance(mcp, dict):
        add(_path_problem("resources.mcp.file", mcp.get("file"), True))
        bad += _mcp_problems(mcp)
    for i, f in enumerate(st.get("files") or []):
        if isinstance(f, dict) and isinstance(f.get("path"), str):
            lab = "resources.settings.files[%d].path" % i
            if f.get("scope") == "user":
                if not _in_home(f["path"]):
                    bad.append("%s: the user file '%s' does not start with ~/" % (lab, f["path"]))
            else:
                add(_path_problem(lab, f["path"], False))
    ca = res.get("contract_addenda")
    if extension and ca is not None:
        bad.append("resources.contract_addenda: an extension cannot add contract addenda (only a runtime's own definition has them)")
    for i, n in enumerate(ca if isinstance(ca, list) and not extension else ()):
        if isinstance(n, str) and not _plain_relative(n):
            bad.append("resources.contract_addenda[%d]: '%s' is not a file inside the definition's directory (a relative path, no .., no ~, no empty part)" % (i, n))
    tr = res.get("transcripts")
    if isinstance(tr, dict):
        if isinstance(tr.get("user_dir"), str):
            add(_path_problem("resources.transcripts.user_dir", tr["user_dir"], True, inside_ok=False))
            if "{checkout_key}" in tr["user_dir"] and tr.get("checkout_key") is None:
                bad.append("resources.transcripts.user_dir: uses {checkout_key} but checkout_key is null")
        w = tr.get("window")
        if w is not None and (not isinstance(w, int) or isinstance(w, bool) or w < 1000):
            bad.append("resources.transcripts.window: %s is not a number of tokens (at least 1000)" % _show(w))
        ws = tr.get("windows")
        if isinstance(ws, list):
            if len(ws) > WINDOWS_MAX:
                bad.append("resources.transcripts.windows: %d entries are more than the %d a definition may hold" % (len(ws), WINDOWS_MAX))
            for i, e in enumerate(ws):
                if not isinstance(e, dict):
                    continue                                   # the schema reports the type
                m, n = e.get("model"), e.get("tokens")
                if isinstance(m, str) and (len(m) > 80 or _addendum_has_bad_character(m)):
                    bad.append("resources.transcripts.windows[%d].model: %s is not a pattern (plain text of at most 80 characters)" % (i, _show(m)))
                if n is not None and (not isinstance(n, int) or isinstance(n, bool) or n < 1000):
                    bad.append("resources.transcripts.windows[%d].tokens: %s is not a number of tokens (at least 1000)" % (i, _show(n)))
        bad += _usage_problems("resources.transcripts.usage", tr.get("usage"))
    mem = res.get("memory")
    if isinstance(mem, dict) and isinstance(mem.get("user_dir"), str):
        add(_path_problem("resources.memory.user_dir", mem["user_dir"], True, inside_ok=False))
        if "{checkout_key}" in mem["user_dir"] and mem.get("checkout_key") is None:
            bad.append("resources.memory.user_dir: uses {checkout_key} but checkout_key is null")
    return bad


def _json_pointer(v):
    """None when v is not one."""
    if not isinstance(v, str) or not v.startswith("/") or v == "/":
        return None
    parts = [x.replace("~1", "/").replace("~0", "~") for x in v[1:].split("/")]
    return None if "" in parts else parts


def _toml_problem(v, where):
    """The reason, or None."""
    if isinstance(v, dict):
        for k, x in v.items():
            p = _toml_problem(x, "%s.%s" % (where, k))
            if p:
                return p
        return None
    if isinstance(v, (str, bool, int)) or (isinstance(v, list) and all(isinstance(x, str) for x in v)):
        return None
    return "%s: %s cannot be written as TOML by the renderer (an object, a text, a whole number, a boolean or a list of texts)" % (where, _show(v))


def _mcp_problems(mcp):
    """The tool lists of an entry need a runtime whose tool names qargi can write: the member policy judges a tool by that name."""
    bad = []
    rp = mcp.get("root_pointer")
    if rp is not None and _json_pointer(rp) is None:
        bad.append("resources.mcp.root_pointer: %s is not a JSON pointer into nested objects (/a/b)" % _show(rp))
    if mcp.get("format") == "toml" and isinstance(mcp.get("entry"), dict):
        p = _toml_problem(mcp["entry"], "resources.mcp.entry")
        if p:
            bad.append(p)
    tl = mcp.get("tool_lists")
    if not isinstance(tl, dict):
        return bad
    ptrs = [(k, tl.get(k)) for k in ("allow", "deny") if tl.get(k) is not None]
    if not ptrs:
        bad.append("resources.mcp.tool_lists: names neither an allow nor a deny list")
    for k, v in ptrs:
        parts = _json_pointer(v)
        if parts is None:
            bad.append("resources.mcp.tool_lists.%s: %s is not a JSON pointer into the entry (/a/b)" % (k, _show(v)))
            continue
        node = mcp.get("entry") if isinstance(mcp.get("entry"), dict) else {}
        for i, part in enumerate(parts):
            if not isinstance(node, dict) or part not in node:
                break
            if i == len(parts) - 1 or not isinstance(node[part], dict):
                bad.append("resources.mcp.tool_lists.%s: %s runs onto or through a value the entry template sets" % (k, v))
                break
            node = node[part]
    if len(ptrs) == 2 and ptrs[0][1] == ptrs[1][1]:
        bad.append("resources.mcp.tool_lists: allow and deny are the same place (%s)" % ptrs[0][1])
    rule = mcp.get("permission_rule")
    if not isinstance(rule, str) or sorted(set(re.findall(r"\{(server|tool)\}", rule))) != ["server", "tool"]:
        bad.append("resources.mcp.tool_lists: needs a permission_rule with {server} and {tool}, the name by which the member policy judges a tool")
    return bad


RUN_CONFIG_PLACES = ("home", "run")


def _baseline_problems(base, root):
    """Nothing at or below the root pointer of the MCP servers: only the tool packs fill that."""
    if base is None:
        return []
    if not isinstance(base, dict) or not base:
        return ["dispatch.run_config.baseline: %s is not a non-empty object of settings" % _show(base)]
    bad = []

    def keys(d, where):
        for k, v in d.items():
            if not isinstance(k, str) or not k.strip():
                bad.append("dispatch.run_config.baseline: %s holds an empty key" % where)
            elif isinstance(v, dict):
                if not v:
                    bad.append("dispatch.run_config.baseline: %s.%s is an empty object, which sets nothing" % (where, k))
                keys(v, "%s.%s" % (where, k))
    keys(base, "baseline")
    p = _toml_problem(base, "dispatch.run_config.baseline")
    if p:
        bad.append(p)
    parts = _json_pointer(root) or []
    node = base
    for i, k in enumerate(parts):
        if not isinstance(node, dict) or k not in node:
            break
        node = node[k]
        if i == len(parts) - 1 or not isinstance(node, dict):
            bad.append("dispatch.run_config.baseline: it sets /%s, where the MCP servers of the run go (resources.mcp.root_pointer %s): only the tool packs "
                       "of the run's role put servers there" % ("/".join(parts[:i + 1]), root))
            break
    return bad


OPTION_NAME = re.compile(r"[a-z][a-z0-9_]{0,40}\Z")
OPTION_PHRASE = re.compile(r"[a-z0-9]+( [a-z0-9]+)*\Z")
OPTION_KEYS = ("set", "classes", "outside_sandbox", "spends", "writes", "phrase", "verified_on", "source", "note")
OPTION_REQUIRED = ("set", "classes", "outside_sandbox", "spends", "writes", "phrase")
OPTION_SPENDS = ("no", "yes", "unknown")
OPTION_CLASSES = ("read-only", "write")   # write is always among an option's classes, read-only only for one the owner may give a read-only run
OPTION_OFF_TEXT = "disabled"       # a text setting of the baseline that an option may turn on, to another word (a mode such as live)
OPTION_ON_TEXT = re.compile(r"[a-z][a-z0-9_-]{0,40}\Z")


def _option_set_problems(where, node, base, trail, root_parts):
    """An option only turns on what the baseline holds as false or as the text disabled; nothing else."""
    bad = []
    for k, v in node.items():
        here = trail + [k]
        shown = "/".join(here)
        if not isinstance(k, str) or not k.strip():
            bad.append("%s: holds an empty key" % where)
            continue
        if root_parts and here[:len(root_parts)] == root_parts[:len(here)]:
            bad.append("%s: %s is where the MCP servers of the run go (resources.mcp.root_pointer): an option never sets a server" % (where, shown))
            continue
        if not isinstance(base, dict) or k not in base:
            bad.append("%s: %s is not a key of the baseline: an option only changes a setting the baseline already holds" % (where, shown))
            continue
        if isinstance(v, dict):
            if not v:
                bad.append("%s: %s is an empty object, which sets nothing" % (where, shown))
            elif not isinstance(base[k], dict):
                bad.append("%s: %s is an object where the baseline holds %s" % (where, shown, _show(base[k])))
            else:
                bad += _option_set_problems(where, v, base[k], here, root_parts)
        elif base[k] == OPTION_OFF_TEXT and isinstance(base[k], str):
            if not (isinstance(v, str) and OPTION_ON_TEXT.match(v) and v != OPTION_OFF_TEXT):
                bad.append("%s: %s is %s where the baseline holds %s: an option turns a setting the baseline holds as %s on with another word (lower-case letters, digits, _ and -)"
                           % (where, shown, _show(v), _show(base[k]), OPTION_OFF_TEXT))
        elif base[k] is not False or v is not True:
            bad.append("%s: %s is %s where the baseline holds %s: an option only turns on a setting the baseline holds false (or %s)" % (where, shown, _show(v), _show(base[k]), OPTION_OFF_TEXT))
    return bad


def _option_problems(opts, base, root):
    if opts is None:
        return []
    if not isinstance(opts, dict) or not opts:
        return ["dispatch.run_config.options: %s is not a non-empty object of options" % _show(opts)]
    if not isinstance(base, dict) or not base:
        return ["dispatch.run_config.options: an option changes the baseline, which the definition does not have"]
    root_parts = _json_pointer(root) or []
    bad = []
    for name, o in opts.items():
        w = "dispatch.run_config.options.%s" % name
        if not isinstance(name, str) or not OPTION_NAME.match(name):
            bad.append("dispatch.run_config.options: %s is not an option name (lower-case letters, digits and _, starting with a letter)" % _show(name))
            continue
        if not isinstance(o, dict):
            bad.append("%s: %s is not an object" % (w, _show(o)))
            continue
        bad += ["%s.%s: additional property is not allowed (%s)" % (w, k, ", ".join(OPTION_KEYS)) for k in o if k not in OPTION_KEYS]
        bad += ["%s: missing required property '%s'" % (w, k) for k in OPTION_REQUIRED if k not in o]
        if "set" in o:
            if not isinstance(o["set"], dict) or not o["set"]:
                bad.append("%s.set: %s is not a non-empty object of settings" % (w, _show(o["set"])))
            else:
                bad += _option_set_problems(w + ".set", o["set"], base, [], root_parts)
        if "classes" in o:
            c = o["classes"]
            if not (isinstance(c, list) and c and len(set(map(str, c))) == len(c) and all(x in OPTION_CLASSES for x in c) and "write" in c):
                bad.append("%s.classes: %s is not a list of distinct classes drawn from %s that holds write: an option is for write runs, and for read-only runs "
                           "too only when it names read-only" % (w, _show(c), ", ".join(OPTION_CLASSES)))
        if "outside_sandbox" in o and type(o["outside_sandbox"]) is not bool:
            bad.append("%s.outside_sandbox: %s is not true or false" % (w, _show(o["outside_sandbox"])))
        if "spends" in o and o["spends"] not in OPTION_SPENDS:
            bad.append("%s.spends: %s is not one of %s" % (w, _show(o["spends"]), ", ".join(OPTION_SPENDS)))
        for k in ("writes", "source", "note"):
            if k in o and not (isinstance(o[k], str) and o[k].strip()):
                bad.append("%s.%s: %s is not a non-empty text" % (w, k, _show(o[k])))
        if "phrase" in o and not (isinstance(o["phrase"], str) and len(o["phrase"]) <= 200 and OPTION_PHRASE.match(o["phrase"])):
            bad.append("%s.phrase: %s is not words in lower case (letters and digits, one space between them, at most 200 characters): the owner's approval must contain it as words" % (w, _show(o["phrase"])))
        vo = o.get("verified_on")
        if vo is not None and not _is_date(vo):
            bad.append("%s.verified_on: %s is not a date (YYYY-MM-DD) or null" % (w, _show(vo)))
        elif vo is not None and not (isinstance(o.get("source"), str) and o["source"].strip()):
            bad.append("%s.source: a verified option says from what it was verified" % w)
    return bad


def run_config_problems(disp, resources, shape=True):
    """shape: also the types the schema states, for a caller that has not validated the definition."""
    rc = disp.get("run_config") if isinstance(disp, dict) else None
    if rc is None:
        return []
    if not isinstance(rc, dict):
        return ["dispatch.run_config: %s is not an object {in, file, baseline}" % _show(rc)] if shape else []
    bad = []
    if shape:
        bad += ["dispatch.run_config.%s: additional property is not allowed" % k for k in rc if k not in ("in", "file", "baseline", "options")]
        if rc.get("in") not in RUN_CONFIG_PLACES:
            bad.append("dispatch.run_config.in: %s is not one of home, run" % _show(rc.get("in")))
        if not isinstance(rc.get("file"), str) or not HOME_LINK_NAME.match(rc["file"]):
            bad.append("dispatch.run_config.file: %s is not a plain file name (letters, digits, . _ and -, no /)" % _show(rc.get("file")))
    if disp.get("mode") != "command":
        bad.append("dispatch.run_config: only a runtime that qargi local run starts (dispatch.mode command) gets a file per run")
    home = disp.get("home")
    if rc.get("in") == "home":
        if not isinstance(home, dict):
            bad.append("dispatch.run_config.in: home needs dispatch.home, the run home the file goes in")
        elif any(isinstance(ln, dict) and ln.get("to") == rc.get("file") for ln in home.get("link") or [] if isinstance(home.get("link"), list)):
            bad.append("dispatch.run_config.file: %s is also a link of the run home" % _show(rc.get("file")))
        if isinstance(home, dict) and isinstance(home.get('skills_dir'), str) and home['skills_dir'].split('/')[0] == rc.get('file'):
            bad.append('dispatch.home.skills_dir: overlaps in-home run_config.file')
    mcp = resources.get("mcp") if isinstance(resources, dict) else None
    tl = mcp.get("tool_lists") if isinstance(mcp, dict) else None
    if not isinstance(tl, dict) or not (tl.get("allow") or tl.get("deny")):
        bad.append("dispatch.run_config: needs resources.mcp with tool_lists: the list in each server entry is what holds the MCP tools of a run")
    bad += _baseline_problems(rc.get("baseline"), mcp.get("root_pointer") if isinstance(mcp, dict) else None)
    bad += _option_problems(rc.get("options"), rc.get("baseline"), mcp.get("root_pointer") if isinstance(mcp, dict) else None)
    return bad


def _usage_problems(label, us):
    us = us if isinstance(us, dict) else {}
    bad = []
    for k in ("select", "skip"):
        for ptr, want in (us.get(k) or {}).items() if isinstance(us.get(k), dict) else ():
            if not isinstance(ptr, str) or not ptr.startswith("/") or isinstance(want, (dict, list)):
                bad.append("%s.%s: '%s' is not a JSON pointer to a text, number or boolean" % (label, k, ptr))
    for k in ("tokens", "model"):
        if k in us and not (isinstance(us[k], str) and us[k].startswith("/")):
            bad.append("%s.%s: %s is not a JSON pointer" % (label, k, _show(us[k])))
    return bad


USAGE_KEYS = ("select", "skip", "tokens", "fields", "model")


def output_usage_problems(out, shape=False):
    """shape: also the types the schema states, for qargi local run, which reads a definition without the schema."""
    if not isinstance(out, dict) or not isinstance(out.get("usage"), dict):
        return ["dispatch.output.usage: %s is not an object" % _show(out["usage"])] if shape and isinstance(out, dict) and out.get("usage") is not None else []
    us = out["usage"]
    bad = []
    if shape:
        bad += ["dispatch.output.usage.%s: additional property is not allowed" % k for k in us if k not in USAGE_KEYS]
        f = us.get("fields")
        if "fields" in us and not (isinstance(f, list) and f and all(isinstance(x, str) for x in f)):
            bad.append("dispatch.output.usage.fields: %s is not a non-empty list of names" % _show(f))
        for k in ("select", "skip"):
            if k in us and not isinstance(us[k], dict):
                bad.append("dispatch.output.usage.%s: %s is not an object" % (k, _show(us[k])))
    bad += _usage_problems("dispatch.output.usage", us)
    if out.get("format") != "jsonl":
        bad.append("dispatch.output.usage: the usage is read from JSON lines, so dispatch.output.format must be jsonl, not %s" % _show(out.get("format")))
    bad += ["dispatch.output.usage: missing required property '%s' (the counts to add up)" % k for k in ("tokens", "fields") if k not in us]
    return bad


# Which lines of a transcript record the commands a member ran: the runtime's own account, never an independent trace.
COMMANDS_KEYS = ("select", "command", "output", "exit", "status", "wrapper", "messages", "note")
COMMANDS_REQUIRED = ("select", "command", "output", "exit", "status")
WRAPPER_KEYS = ("split", "shells", "flags")
MESSAGES_KEYS = ("select", "text")
WRAPPER_SHELL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}\Z")
WRAPPER_FLAG = re.compile(r"-[A-Za-z]{1,8}\Z")
VERSION_ARGV_TEXT = re.compile(r"[ -~]{1,200}\Z")
# what a claim cell was qualified with; descriptions_shown is the derived value of lib/run_evidence.py
QUALIFY_KEYS = ("client_version",)
QUALIFIED_KEYS = ("client_version", "executable_sha256", "descriptions_shown", "paths_compressed", "digest_record")
QUALIFIED_VERSION = re.compile(r"[0-9][0-9A-Za-z.+-]{0,63}\Z")
QUALIFIED_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
DESCRIPTIONS_SHOWN = ("no", "yes", "unknown")


def _scalar(v):
    return isinstance(v, (str, bool, int, float))


def _pointer_map_problems(where, m, one=False, shape=False):
    """one: exactly one pair (status)."""
    if not isinstance(m, dict):
        return []                                         # the type is the schema's (and shape's) to report
    bad = ["%s: '%s' is not a JSON pointer to a text, number or boolean" % (where, p) for p, v in m.items() if _json_pointer(p) is None or not _scalar(v)]
    if not m:
        bad += ["%s: names no pointer" % where] if shape else []
    elif one and len(m) != 1:
        bad.append("%s: names %d pointers; exactly one says that a command ran to its end" % (where, len(m)))
    return bad


def output_commands_problems(out, shape=False):
    """shape: also the keys and types the schema states."""
    if not isinstance(out, dict) or out.get("commands") is None:
        return []
    rule = out["commands"]
    where = "dispatch.output.commands"
    if not isinstance(rule, dict):
        return ["%s: %s is not an object {select, command, output, exit, status}" % (where, _show(rule))] if shape else []
    bad = []
    if shape:
        bad += ["%s.%s: additional property is not allowed" % (where, k) for k in rule if k not in COMMANDS_KEYS]
        bad += ["%s: missing required property '%s'" % (where, k) for k in COMMANDS_REQUIRED if k not in rule]
        for k in ("select", "status"):
            if k in rule and not isinstance(rule[k], dict):
                bad.append("%s.%s: %s is not an object" % (where, k, _show(rule[k])))
        if "note" in rule and not (isinstance(rule["note"], str) and rule["note"].strip()):
            bad.append("%s.note: %s is not a text" % (where, _show(rule["note"])))
    m = rule.get("messages")
    if m is not None:
        if not isinstance(m, dict):
            bad += ["%s.messages: %s is not an object {select, text}" % (where, _show(m))] if shape else []
        else:
            if shape:
                bad += ["%s.messages.%s: additional property is not allowed" % (where, k) for k in m if k not in MESSAGES_KEYS]
                bad += ["%s.messages: missing required property '%s'" % (where, k) for k in MESSAGES_KEYS if k not in m]
                if "select" in m and not isinstance(m["select"], dict):
                    bad.append("%s.messages.select: %s is not an object" % (where, _show(m["select"])))
            bad += _pointer_map_problems(where + ".messages.select", m.get("select"), shape=shape)
            if "text" in m and _json_pointer(m["text"]) is None:
                bad.append("%s.messages.text: %s is not a JSON pointer" % (where, _show(m["text"])))
    bad += _pointer_map_problems(where + ".select", rule.get("select"), shape=shape)
    bad += _pointer_map_problems(where + ".status", rule.get("status"), one=True, shape=shape)
    for k in ("command", "output", "exit"):
        if k in rule and _json_pointer(rule[k]) is None:
            bad.append("%s.%s: %s is not a JSON pointer" % (where, k, _show(rule[k])))
    w = rule.get("wrapper")
    if w is not None:
        if not isinstance(w, dict):
            bad += ["%s.wrapper: %s is not an object {split, shells, flags}" % (where, _show(w))] if shape else []
        elif shape:
            bad += ["%s.wrapper.%s: additional property is not allowed" % (where, k) for k in w if k not in WRAPPER_KEYS]
            bad += ["%s.wrapper: missing required property '%s'" % (where, k) for k in WRAPPER_KEYS if k not in w]
            if "split" in w and w["split"] != "posix":
                bad.append("%s.wrapper.split: %s is not a way of splitting qargi knows (posix)" % (where, _show(w["split"])))
            for k, pat, what in (("shells", WRAPPER_SHELL, "a shell's program name (no /)"), ("flags", WRAPPER_FLAG, "an option such as -c or -lc")):
                if k not in w:
                    continue
                v = w[k]
                if not isinstance(v, list) or not v or not all(isinstance(x, str) and pat.match(x) for x in v):
                    bad.append("%s.wrapper.%s: %s is not a non-empty list, each %s" % (where, k, _show(v), what))
                elif len(set(v)) != len(v):
                    bad.append("%s.wrapper.%s: a name is listed twice" % (where, k))
    if out.get("format") != "jsonl":
        bad.append("%s: the commands are read from JSON lines, so dispatch.output.format must be jsonl, not %s" % (where, _show(out.get("format"))))
    return bad


def _at(rec, ptr):
    """(True, value) or (False, None)"""
    parts = _json_pointer(ptr)
    if parts is None:
        return False, None
    node = rec
    for part in parts:
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            return False, None
    return True, node


def _holds(rec, ptr, want):
    """Of the same JSON kind: 1 is not true, 1.0 is not 1."""
    has, got = _at(rec, ptr)
    return has and type(got) is type(want) and got == want


def unwrap_command(rule, text):
    """Only a text that splits into exactly [SHELL, FLAG, COMMAND] of the rule's wrapper is unwrapped; any other is the command as it stands."""
    w = rule.get("wrapper") if isinstance(rule, dict) else None
    if not isinstance(text, str) or not isinstance(w, dict) or w.get("split") != "posix":
        return text
    try:
        words = shlex.split(text, comments=False, posix=True)
    except ValueError:
        return text
    shells, flags = w.get("shells") or (), w.get("flags") or ()
    if len(words) == 3 and os.path.basename(words[0]) in shells and words[1] in flags:
        return words[2]
    return text


def command_events(rule, lines):
    """[{line (from 1), raw, command, output, exit, completed}]. A value that is not where the rule points, or not of its kind, is None. Nothing is judged here."""
    if not isinstance(rule, dict):
        return []
    sel = rule.get("select") if isinstance(rule.get("select"), dict) else {}
    st = rule.get("status") if isinstance(rule.get("status"), dict) and len(rule["status"]) == 1 else None
    if not sel:
        return []
    found = []
    for n, line in enumerate(lines, 1):
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if not isinstance(rec, dict) or not all(_holds(rec, p, v) for p, v in sel.items()):
            continue
        raw = _at(rec, rule.get("command"))[1]
        raw = raw if isinstance(raw, str) else None
        output = _at(rec, rule.get("output"))[1]
        code = _at(rec, rule.get("exit"))[1]
        done = bool(st) and all(_holds(rec, p, v) for p, v in st.items())
        found.append({"line": n, "raw": raw, "command": unwrap_command(rule, raw) if raw is not None else None,
                      "output": output if isinstance(output, str) else None,
                      "exit": code if type(code) is int else None, "completed": done})
    return found


def message_events(rule, lines):
    """[{line (from 1), text}]; text is None when it is no text where the rule points. A rule without a selector reads none."""
    m = rule.get("messages") if isinstance(rule, dict) else None
    sel = m.get("select") if isinstance(m, dict) and isinstance(m.get("select"), dict) else {}
    if not sel:
        return []
    found = []
    for n, line in enumerate(lines, 1):
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if not isinstance(rec, dict) or not all(_holds(rec, p, v) for p, v in sel.items()):
            continue
        text = _at(rec, m.get("text"))[1]
        found.append({"line": n, "text": text if isinstance(text, str) else None})
    return found


def version_argv_problems(disp):
    """Arguments to the runtime's own command only, so that the approval of that executable covers the version question."""
    va = disp.get("version_argv") if isinstance(disp, dict) else None
    if va is None:
        return []
    where = "dispatch.version_argv"
    if not isinstance(va, list) or not va or not all(isinstance(a, str) and VERSION_ARGV_TEXT.match(a) for a in va):
        return ["%s: %s is not a non-empty list of printable one-line texts" % (where, _show(va))]
    bad = ["%s: %s holds a placeholder; the version is asked outside a run, so none is filled in" % (where, _show(a)) for a in va if re.search(r"\{[^{}]*\}", a)]
    argv = disp.get("argv")
    cmd = argv[0] if isinstance(argv, list) and argv and isinstance(argv[0], str) else None
    if cmd is None:
        bad.append("%s: the runtime has no command of its own (dispatch.argv[0]) to give these arguments to" % where)
    elif os.path.basename(va[0]) == os.path.basename(cmd):
        bad.append("%s: starts with the runtime's command %s; it holds only the arguments, which are given to dispatch.argv[0]" % (where, _show(va[0])))
    if disp.get("mode") != "command":
        bad.append("%s: only a runtime that qargi local run starts (dispatch.mode command) has a client whose version is asked" % where)
    return bad


def qualified_problems(cells, prefix="capabilities", shape=False):
    """Only on a cell with a verified_on date: a claim no check dated was qualified with nothing."""
    bad = []
    for c, cell in cells.items() if isinstance(cells, dict) else ():
        q = cell.get("qualified_with") if isinstance(cell, dict) else None
        if q is None:
            continue
        where = "%s.%s.qualified_with" % (prefix, c)
        if shape and not isinstance(q, dict):
            bad.append("%s: %s is not an object {%s}" % (where, _show(q), ", ".join(QUALIFIED_KEYS)))
            continue
        if shape:
            bad += ["%s.%s: additional property is not allowed" % (where, k) for k in q if k not in QUALIFIED_KEYS]
            bad += ["%s: missing required property '%s'" % (where, k) for k in QUALIFIED_KEYS if k not in q]
            if "client_version" in q and not (isinstance(q["client_version"], str) and QUALIFIED_VERSION.match(q["client_version"])):
                bad.append("%s.client_version: %s is not a version (a digit, then letters, digits, . + and -)" % (where, _show(q["client_version"])))
            for k in ("executable_sha256", "digest_record"):
                if k in q and not (isinstance(q[k], str) and QUALIFIED_SHA256.match(q[k])):
                    bad.append("%s.%s: %s is not a sha256 (64 lower-case hex digits)" % (where, k, _show(q[k])))
            if "descriptions_shown" in q and q["descriptions_shown"] not in DESCRIPTIONS_SHOWN:
                bad.append("%s.descriptions_shown: %s is not one of %s" % (where, _show(q["descriptions_shown"]), ", ".join(DESCRIPTIONS_SHOWN)))
            if "paths_compressed" in q and type(q["paths_compressed"]) is not bool:
                bad.append("%s.paths_compressed: %s is not a boolean" % (where, _show(q["paths_compressed"])))
        if not cell.get("verified_on"):
            bad.append("%s: needs verified_on: a claim no check dated was qualified with nothing" % where)
    return bad


def qualify_problems(disp, cells, shape=False):
    """The pin needs version_argv, whose output it is compared with; a cell with qualified_with needs a pin."""
    disp = disp if isinstance(disp, dict) else {}
    qa = disp.get("qualify")
    where = "dispatch.qualify"
    qualified = sorted(c for c, cell in cells.items() if isinstance(cell, dict) and cell.get("qualified_with") is not None) if isinstance(cells, dict) else []
    bad = []
    if qa is None:
        if qualified:
            bad.append("%s.client_version: missing; capabilities.%s.qualified_with needs the pin its qualification ran with" % (where, qualified[0]))
        return bad
    if not isinstance(qa, dict):
        return ["%s: %s is not an object {client_version}" % (where, _show(qa))] if shape or qualified else []
    if shape:
        bad += ["%s.%s: additional property is not allowed" % (where, k) for k in qa if k not in QUALIFY_KEYS]
    pin = qa.get("client_version")
    if pin is None:
        if shape or qualified:
            bad.append("%s.client_version: missing%s" % (where, "; capabilities.%s.qualified_with needs the pin its qualification ran with" % qualified[0] if qualified else ""))
    elif not (isinstance(pin, str) and QUALIFIED_VERSION.match(pin)):
        bad.append("%s.client_version: %s is not a version (a digit, then letters, digits, . + and -)" % (where, _show(pin)))
    elif "skills" in qualified:
        version = _dict(cells["skills"]["qualified_with"]).get("client_version")
        if isinstance(version, str) and version != pin:
            bad.append("%s.client_version: must match capabilities.skills.qualified_with.client_version (%s)" % (where, _show(version)))
    if disp.get("version_argv") is None:
        bad.append("%s: the pin is compared with what the client prints when asked its version, and the runtime declares no dispatch.version_argv" % where)
    return bad


# A runtime reads an instruction file only up to this budget: the tail of a longer one never reaches the member, and the runtime does not say so.
# Raising it (models.instruction_budget.RUNTIME) is the project's decision, so nothing raises it by itself.
INSTRUCTION_BUDGET_KEYS = ("files", "max_bytes", "config_key", "note")
INSTRUCTION_BUDGET_MAX = 262144          # the largest value of the answer (bytes)
INSTRUCTION_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}\Z")


def instruction_budget_problems(disp, shape=True):
    """shape: also the keys and types the schema states."""
    ib = disp.get("instruction_budget") if isinstance(disp, dict) else None
    if ib is None:
        return []
    if not isinstance(ib, dict):
        return ["dispatch.instruction_budget: %s is not an object {files, max_bytes, config_key}" % _show(ib)] if shape else []
    bad = []
    files, mb, key = ib.get("files"), ib.get("max_bytes"), ib.get("config_key")
    if shape:
        bad += ["dispatch.instruction_budget.%s: additional property is not allowed" % k for k in ib if k not in INSTRUCTION_BUDGET_KEYS]
        for k in ("files", "max_bytes", "config_key"):
            if k not in ib:
                bad.append("dispatch.instruction_budget: missing required property '%s'" % k)
        if "note" in ib and not (isinstance(ib["note"], str) and ib["note"].strip()):
            bad.append("dispatch.instruction_budget.note: %s is not a text" % _show(ib["note"]))
    if "files" in ib:
        if not isinstance(files, list) or not files:
            bad.append("dispatch.instruction_budget.files: %s is not a non-empty list of file names" % _show(files))
        else:
            for f in files:
                if not isinstance(f, str) or not HOME_LINK_NAME.match(f):
                    bad.append("dispatch.instruction_budget.files: %s is not a plain file name (letters, digits, . _ and -, no /)" % _show(f))
            if len({f for f in files if isinstance(f, str)}) != len(files):
                bad.append("dispatch.instruction_budget.files: a file name is listed twice")
    if "max_bytes" in ib and not (type(mb) is int and 1 <= mb <= INSTRUCTION_BUDGET_MAX):
        bad.append("dispatch.instruction_budget.max_bytes: %s is not a whole number of bytes from 1 to %d" % (_show(mb), INSTRUCTION_BUDGET_MAX))
    if "config_key" in ib and not (isinstance(key, str) and INSTRUCTION_KEY.match(key)):
        bad.append("dispatch.instruction_budget.config_key: %s is not a configuration key (letters, digits and _, starting with a letter or _)" % _show(key))
    if disp.get("mode") != "command":
        bad.append("dispatch.instruction_budget: only a runtime that qargi local run starts (dispatch.mode command) has a run's configuration file to set it in")
    rc = disp.get("run_config")
    if not isinstance(rc, dict) or not rc.get("file"):
        bad.append("dispatch.instruction_budget: needs dispatch.run_config, the file of the run that config_key is written to")
    elif isinstance(key, str) and isinstance(rc.get("baseline"), dict) and key in rc["baseline"]:
        bad.append("dispatch.instruction_budget.config_key: %s is already set by dispatch.run_config.baseline; the project answer sets it, so the baseline must not" % _show(key))
    return bad


def instruction_budget_of(answers):
    """A value out of range is left out: the validation of the answers refuses it."""
    models = answers.get("models") if isinstance(answers, dict) else None
    ib = models.get("instruction_budget") if isinstance(models, dict) else None
    return {k: v for k, v in ib.items() if isinstance(k, str) and type(v) is int and 1 <= v <= INSTRUCTION_BUDGET_MAX} if isinstance(ib, dict) else {}


def instruction_file(spec, root):
    """(name, size) of the first that is a regular file (a runtime reads only that one), or None. A link is not followed."""
    for name in spec["files"]:
        try:
            st = os.lstat(os.path.join(root, name))
        except OSError:
            continue
        if stat.S_ISREG(st.st_mode):
            return name, st.st_size
    return None


def instruction_warning(runtime, spec, root, answer=None):
    """answer: the project's budget in bytes, which counts before the definition's."""
    found = instruction_file(spec, root)
    budget = answer if answer is not None else spec["max_bytes"]
    if found is None or found[1] <= budget:
        return None
    name, size = found
    source = "set by models.instruction_budget.%s" % runtime if answer is not None else "the default of %s" % runtime
    return ("%s is %d bytes and the instruction budget of a member of %s is %d bytes (%s): the last %d bytes of it never reach the member "
            "(raising the budget is the project's decision: qargi project set PROJECT models.instruction_budget.%s BYTES, at most %d)"
            % (name, size, runtime, budget, source, size - budget, runtime, INSTRUCTION_BUDGET_MAX))


def cmd_instruction_check(args):
    """instruction-check NAME SURFACE CLONE [--project P]: the warning line, or nothing; exit 0 either way."""
    project = None
    if len(args) == 5 and args[3] == "--project":
        project, args = args[4], args[:3]
    if len(args) != 3 or args[1] not in SURFACES:
        print("usage: qargi provider instruction-check NAME local|cloud CLONE [--project P]", file=sys.stderr)
        return 2
    name, surface, clone = args
    disp = compose(name, surface, project)["definition"].get("dispatch")
    spec = disp.get("instruction_budget") if isinstance(disp, dict) else None
    if not isinstance(spec, dict) or instruction_budget_problems(disp):
        return 0
    line = instruction_warning(name, spec, clone, instruction_budget_of(project_answers(project) or {}).get(name))
    if line:
        print(line)
    return 0


# The run paths of a task block that a member works with, by class. The task file is not among them: it reaches the member in its prompt.
RUN_PATHS = {"clone": "CLONE", "contract": "CONTRACT", "git": "GIT", "out": "OUT", "tmp": "TMP"}
MEMBER_NEEDS = {"read-only": ("clone", "contract", "git"), "write": ("clone", "contract", "git", "out", "tmp")}
HIDDEN_KEYS = ("prefixes", "shown", "note")


def hidden_paths_problems(disp, shape=True):
    """shape: also the keys and types the schema states."""
    hp = disp.get("hidden_paths") if isinstance(disp, dict) else None
    if hp is None:
        return []
    if not isinstance(hp, dict):
        return ["dispatch.hidden_paths: %s is not an object {prefixes, shown, note}" % _show(hp)] if shape else []
    bad = []
    pre, shown = hp.get("prefixes"), hp.get("shown")
    if shape:
        bad += ["dispatch.hidden_paths.%s: additional property is not allowed" % k for k in hp if k not in HIDDEN_KEYS]
        if not isinstance(hp.get("note"), str) or not hp["note"].strip():
            bad.append("dispatch.hidden_paths.note: %s is not a text saying why the sandbox hides them" % _show(hp.get("note")))
        if not isinstance(pre, list) or not pre:
            bad.append("dispatch.hidden_paths.prefixes: %s is not a non-empty list of paths" % _show(pre))
        if shown is not None and not isinstance(shown, dict):
            bad.append("dispatch.hidden_paths.shown: %s is not an object of class to run paths" % _show(shown))
    for p in pre if isinstance(pre, list) else ():
        if not isinstance(p, str) or not p.startswith("/") or os.path.normpath(p) != p or p == "/":
            bad.append("dispatch.hidden_paths.prefixes: %s is not an absolute, normalised path other than /" % _show(p))
    for cls, names in shown.items() if isinstance(shown, dict) else ():
        if cls not in MEMBER_NEEDS:
            bad.append("dispatch.hidden_paths.shown: the key %s is not a class (read-only, write)" % _show(cls))
        elif not isinstance(names, list) or any(n not in RUN_PATHS for n in names):
            bad.append("dispatch.hidden_paths.shown.%s: %s is not a list of run paths (%s)" % (cls, _show(names), ", ".join(RUN_PATHS)))
    if disp.get("mode") != "command":
        bad.append("dispatch.hidden_paths: only a runtime that qargi local run starts (dispatch.mode command) has a sandbox qargi places a run for")
    return bad


def hidden_run_paths(disp, cls, paths):
    """[(name, path, real path, prefix)]: judged by the path as given and by its real path; a path need not exist yet."""
    hp = disp.get("hidden_paths") if isinstance(disp, dict) else None
    if not isinstance(hp, dict) or not isinstance(hp.get("prefixes"), list):
        return []
    pre = [p for p in hp["prefixes"] if isinstance(p, str) and p.startswith("/") and p != "/"]
    shown = hp.get("shown") if isinstance(hp.get("shown"), dict) else {}
    shown = shown.get(cls) if isinstance(shown.get(cls), list) else []
    out = []
    for name in MEMBER_NEEDS.get(cls, ()):
        if name in shown or not paths.get(name):
            continue
        given, real = os.path.abspath(paths[name]), os.path.realpath(paths[name])
        hit = next((x for f in (given, real) for x in pre if f == x or f.startswith(x + "/")), None)
        if hit:
            out.append((name, paths[name], real, hit))
    return out


def hidden_prefix_of(disp, path):
    """As given or by its real path; whatever the class shows of the run's own paths."""
    hp = disp.get("hidden_paths") if isinstance(disp, dict) else None
    if not isinstance(hp, dict) or not isinstance(hp.get("prefixes"), list):
        return None
    pre = [p for p in hp["prefixes"] if isinstance(p, str) and p.startswith("/") and p != "/"]
    given, real = os.path.abspath(path), os.path.realpath(path)
    return next((x for f in (given, real) for x in pre if f == x or f.startswith(x + "/")), None)


def hidden_message(runtime, cls, hits, disp):
    lines = ["the member of this %s run of %s would not see what it works with: its runtime's sandbox hides %s from the member's commands (dispatch.hidden_paths: %s)"
             % (cls, runtime, ", ".join(sorted({h[3] for h in hits})), (disp.get("hidden_paths") or {}).get("note") or "no note")]
    for name, path, real, prefix in hits:
        lines.append("  %s %s%s lies under %s" % (RUN_PATHS[name], path, "" if real == os.path.abspath(path) else " (its real path %s)" % real, prefix))
    fix = []
    if any(h[0] != "tmp" for h in hits):
        fix.append("prepare the run again with --scratch on another filesystem, for example a directory under your home such as ~/.cache/qargi-runs")
    if any(h[0] == "tmp" for h in hits):
        fix.append("prepare the run again: its TMP is then made on disk in the run, wherever QARGI_RUN_TMP points")
    return "\n".join(lines) + "\nNothing was started: " + "; and ".join(fix) + "."


NOTE_TOPIC_RE = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
NOTE_MAX, NOTES_MAX = 2000, 16


def _notes_problems(notes):
    if not isinstance(notes, dict):
        return []                                  # the schema reports the type
    bad = []
    if len(notes) > NOTES_MAX:
        bad.append("notes: %d topics are more than the %d a definition may hold" % (len(notes), NOTES_MAX))
    for topic, text in notes.items():
        if not NOTE_TOPIC_RE.match(topic):
            bad.append("notes: the topic name %s is not a name (lower case letters, digits and -, starting with a letter, at most 32 characters)" % _show(topic))
        elif not isinstance(text, str):
            bad.append("notes.%s: %s is not of type string" % (topic, _show(text)))
        elif not text:
            bad.append("notes.%s: the text is empty" % topic)
        elif len(text) > NOTE_MAX:
            bad.append("notes.%s: the text is longer than %d characters" % (topic, NOTE_MAX))
        elif _addendum_has_bad_character(text):
            bad.append("notes.%s: the text is not plain text (no control, format, private-use or unassigned characters)" % topic)
    return bad


def _lead_notes_problems(marks, notes):
    if not isinstance(marks, list):
        return []
    have = notes if isinstance(notes, dict) else {}
    return ["lead_notes: %s is not a topic of notes (%s)" % (_show(t), ", ".join(sorted(have)) or "the definition has none")
            for t in marks if isinstance(t, str) and t not in have]


def lead_topics(doc):
    """ProviderError when lead_notes is not a list of topics: a mark that cannot be read is never taken for "about the members"."""
    marks = doc.get("lead_notes")
    if marks is None:
        return set()
    if not isinstance(marks, list) or not all(isinstance(t, str) for t in marks):
        raise ProviderError("provider %s is invalid: lead_notes: %s is not a list of topic names" % (doc.get("provider"), _show(marks)))
    bad = _lead_notes_problems(marks, doc.get("notes"))
    if bad:
        raise ProviderError("provider %s is invalid: %s" % (doc.get("provider"), bad[0]))
    return set(marks)


LEAD_CAP_MIN, LEAD_CAP_MAX = 2000, 100000
LEAD_INPUT_MAX_BYTES = (1024, 1048576)
LEAD_HOOK_TIMEOUT = (1, 600)


def _lead_session_problems(ls, res):
    """A value of the wrong type is the schema's to report: the rule that reads it is then not applied."""
    if not isinstance(ls, dict):
        return []

    def part(v):
        return {} if v is None else v if isinstance(v, dict) else None
    res = part(res)
    bad = []
    sh = None if res is None else part(res.get("shell"))
    st = None if res is None else part(res.get("settings"))
    sf = None if st is None else st.get("files")
    fe = None if sh is None else sh.get("file_env")
    scopes = None if st is None else [f.get("scope") for f in sf if isinstance(f, dict)] if isinstance(sf, list) else [] if "files" not in st else None
    files = None if sh is None else [v for v in fe if isinstance(v, str)] if isinstance(fe, list) else [] if "file_env" not in sh else None
    hook = ls.get("start_hook")
    if isinstance(hook, dict):
        w = "lead_session.start_hook"
        env = hook.get("env_file")
        if isinstance(env, str) and files is not None and env not in files:
            bad.append("%s.env_file: %s is not one of resources.shell.file_env (%s)" % (w, _show(env), ", ".join(files) or "the definition has none"))
        if isinstance(hook.get("settings"), list) and scopes is not None:
            bad += ["%s.settings: %s is not a scope of resources.settings.files (%s)" % (w, _show(x), ", ".join(str(c) for c in scopes) or "the definition has none")
                    for x in hook["settings"] if isinstance(x, str) and x not in scopes]
        ptrs = [("pointer", hook.get("pointer")), ("disable_pointer", hook.get("disable_pointer"))]
        for blk in ("input", "output"):
            b = hook.get(blk)
            ptrs += [(blk + "." + k, v) for k, v in sorted(b.items()) if k.endswith("_pointer")] if isinstance(b, dict) else []
        bad += ["%s.%s: %s is not a JSON pointer into nested objects (/a/b)" % (w, k, _show(v)) for k, v in ptrs
                if isinstance(v, str) and _json_pointer(v) is None]
        inp = hook.get("input")
        mb = inp.get("max_bytes") if isinstance(inp, dict) else None
        if isinstance(mb, int) and not isinstance(mb, bool) and not LEAD_INPUT_MAX_BYTES[0] <= mb <= LEAD_INPUT_MAX_BYTES[1]:
            bad.append("%s.input.max_bytes: %d is not a whole number from %d to %d" % ((w, mb) + LEAD_INPUT_MAX_BYTES))
        entry = hook.get("entry")
        if isinstance(entry, dict):
            items = entry.get("hooks")
            cmds = [x.get("command") if isinstance(x, dict) else None for x in items] if isinstance(items, list) else []
            if not cmds or not all(isinstance(c, str) for c in cmds):
                bad.append("%s.entry: it needs a hooks list whose items each have a command (a text)" % w)
            else:
                bad += ["%s.entry: the command %s does not hold {qargi} and `hook session-start`" % (w, _show(c))
                        for c in cmds if "{qargi}" not in c or "hook session-start" not in c]
    events = ls.get("run_events")
    seen = set()
    for i, ev in enumerate(events if isinstance(events, list) else ()):
        if not isinstance(ev, dict):
            continue
        w = "lead_session.run_events[%d]" % i
        verb = ev.get("verb")
        if isinstance(verb, str):
            if verb in seen:
                bad.append("%s.verb: %s is listed twice" % (w, _show(verb)))
            seen.add(verb)
        t = ev.get("timeout")
        if isinstance(t, int) and not isinstance(t, bool) and not LEAD_HOOK_TIMEOUT[0] <= t <= LEAD_HOOK_TIMEOUT[1]:
            bad.append("%s.timeout: %d is not a whole number of seconds from %d to %d" % ((w, t) + LEAD_HOOK_TIMEOUT))
    cap = ls.get("context_cap_chars")
    if isinstance(cap, int) and not isinstance(cap, bool) and not LEAD_CAP_MIN <= cap <= LEAD_CAP_MAX:
        bad.append("lead_session.context_cap_chars: %d is not a whole number from %d to %d, or null" % (cap, LEAD_CAP_MIN, LEAD_CAP_MAX))
    return bad


EXTENSION_KEYS = ("schema", "kind", "extension", "description", "extends", "surface", "provides", "requires", "adds")
EXTENSION_ADDS = ("capabilities", "resources", "renderers", "dispatch", "barrier", "adapter_verbs")
RESOURCES = ("skills", "agents", "instructions", "mcp", "settings", "memory", "transcripts")


def validate_extension(d, name=None):
    """A message worded by a rule below replaces the schema's own for the same field."""
    out = _control_problems(d)
    if out:
        return out
    for k in d:
        if k not in EXTENSION_KEYS:
            out.append(("fail", "%s: additional property is not allowed" % k))
    if d.get("schema") != 2 or type(d.get("schema")) is not int:
        out.append(("fail", "schema: %s is not the supported version 2" % _show(d.get("schema"))))
    nm = d.get("extension")
    if not isinstance(nm, str) or not NAME_RE.match(nm) or len(nm) > 40:
        out.append(("fail", "extension: %s is not a name (lower case letters, digits and -, starting with a letter, at most 40 characters)" % _show(nm)))
    elif name is not None and nm != name:
        out.append(("fail", "extension '%s' differs from the file name '%s'" % (nm, name)))
    ex = d.get("extends")
    if not isinstance(ex, str) or not NAME_RE.match(ex):
        out.append(("fail", "extends: %s is not a runtime or family name" % _show(ex)))
    caps = capabilities2()
    pv = d.get("provides")
    if not isinstance(pv, list) or not all(isinstance(c, str) for c in pv):
        out.append(("fail", "provides: a list of capability names"))
    else:
        out += [("fail", "provides: unknown capability '%s'" % c) for c in pv if c not in caps]
    adds = d.get("adds")
    if not isinstance(adds, dict):
        out.append(("fail", "adds: an object"))
    else:
        cells = adds.get("capabilities") if isinstance(adds.get("capabilities"), dict) else {}
        if isinstance(pv, list) and sorted(set(pv)) != sorted(cells):
            out.append(("fail", "provides must equal the capability names of adds.capabilities (%s)" % (", ".join(sorted(cells)) or "none")))
        for c, cl in cells.items():
            if not isinstance(cl, dict) or cl.get("value") not in ("yes", "partial", "no"):
                out.append(("fail", "adds.capabilities.%s: a cell with value yes, partial or no" % c))
        out += [("fail", m) for m in qualified_problems(cells, "adds.capabilities")]
        verbs = adds.get("adapter_verbs")
        if verbs is not None and not (isinstance(verbs, dict) and all(isinstance(v, str) and _inside(v) for v in verbs.values())):
            out.append(("fail", "adds.adapter_verbs: {VERB: a path inside the pack}"))
        if isinstance(adds.get("resources"), dict):
            out += [("fail", "adds." + m) for m in _resource_problems(adds["resources"], extension=True, surface=d.get("surface"))]
        if "notes" in adds:
            out.append(("fail", "adds.notes: an extension cannot add notes (only a runtime's own definition has them)"))
    rq = d.get("requires")
    if rq is not None and not isinstance(rq, dict):
        out.append(("fail", "requires: an object"))
    elif isinstance(rq, dict) and isinstance(rq.get("capabilities"), list):
        out += [("fail", "requires.capabilities: unknown capability '%s'" % c) for c in rq["capabilities"] if isinstance(c, str) and c not in caps]
    have = [m for _, m in out]
    sch = schema2()
    raw = []
    _check(d, {"$ref": sch["kinds"]["extension"]}, sch, "", raw)
    for path, text in raw:
        if not any(m.startswith(path) for m in have if path):
            out.append(("fail", _msg(path, text)))
    return out


def validate2(d, name=None):
    """[("fail"|"warn", message)]: warn for a claimed capability that is not verified and for a missing spawn note. name: the file or directory name the document must carry."""
    if not isinstance(d, dict):
        return [("fail", "the document is not a JSON object")]
    ctl = _control_problems(d)
    if ctl:
        return ctl
    if d.get("kind") == "extension":
        return validate_extension(d, name)
    sch = schema2()
    raw = []
    _check(d, {"type": "object", "required": ["schema", "kind"], "properties": {"schema": {"const": 2}, "kind": {"enum": list(KINDS) + ["extension"]}}},
           sch, "", raw)
    kind = d.get("kind")
    if kind not in KINDS:
        return [("fail", _msg(p, m)) for p, m in raw]
    raw = []
    _check(d, {"$ref": sch["kinds"][kind]}, sch, "", raw)
    out = [("fail", _msg(p, m)) for p, m in raw]
    key = "provider" if kind == "provider" else "family"
    if name is not None and isinstance(d.get(key), str) and d[key] != name:
        out.append(("fail", "%s '%s' differs from the file name '%s'" % (key, d[key], name)))
    if kind == "catalog":
        out += [("fail", m) for m in _tier_problems(d.get("pattern"), d.get("tiers"), "tiers.", "pattern")]
        return out
    out += [("fail", m) for m in _models_problems(d.get("models"))]
    out += [("fail", m) for m in _resource_problems(d.get("resources"), surface=d.get("surface"))]
    out += [("fail", m) for m in _notes_problems(d.get("notes"))]
    out += [("fail", m) for m in _lead_notes_problems(d.get("lead_notes"), d.get("notes"))]
    out += [("fail", m) for m in _lead_session_problems(d.get("lead_session"), d.get("resources"))]
    disp = d.get("dispatch")
    if isinstance(disp, dict) and isinstance(disp.get("env_pass"), list):
        out += [("fail", "dispatch.env_pass: %s is never handed on: %s" % (n, env_pass_problem(n))) for n in disp["env_pass"] if isinstance(n, str) and env_pass_problem(n)]
    if isinstance(disp, dict) and disp.get("home") is not None:
        cmd0 = disp["argv"][0] if isinstance(disp.get("argv"), list) and disp["argv"] and isinstance(disp["argv"][0], str) else None
        out += [("fail", m) for m in home_problems(disp["home"], disp.get("env_pass") if isinstance(disp.get("env_pass"), list) else (), shape=False, command=cmd0)]
        if not home_problems(disp["home"], disp.get("env_pass") if isinstance(disp.get("env_pass"), list) else (), shape=False):
            why = home_source_forbidden(d, d.get("provider") if isinstance(d.get("provider"), str) else name or "the runtime")
            if why:
                out.append(("fail", "dispatch.home.link: " + why.split("\n")[0]))
        if disp.get("mode") != "command":
            out.append(("fail", "dispatch.home: only a runtime that qargi local run starts (dispatch.mode command) has a run home"))
    if isinstance(disp, dict):
        if "sandbox" in disp and disp.get("mode") != "command":
            out.append(("fail", "dispatch.sandbox: only a command runtime (dispatch.mode command) can declare a process sandbox"))
        out += [("fail", m) for m in output_usage_problems(disp.get("output"))]
        out += [("fail", m) for m in output_commands_problems(disp.get("output"))]
        out += [("fail", m) for m in version_argv_problems(disp)]
        out += [("fail", m) for m in qualify_problems(disp, d.get("capabilities"))]
        out += [("fail", m) for m in run_config_problems(disp, d.get("resources"), shape=False)]
        out += [("fail", m) for m in hidden_paths_problems(disp, shape=False)]
        out += [("fail", m) for m in instruction_budget_problems(disp, shape=False)]
        out += [("fail", m) for m in _reads_problems(disp)]
    notes = d.get("notes")
    if d.get("surface") == "local" and isinstance(disp, dict) and disp.get("mode") == "in-session" and not (isinstance(notes, dict) and "spawn" in notes):
        out.append(("warn", "notes.spawn: a local runtime that works in the session has no way to tell a lead how to start a member without a 'spawn' note (qargi provider notes spawn)"))
    ad = d.get("adapter")
    if isinstance(ad, str) and (not ad or os.path.isabs(ad) or ad.startswith("~") or ".." in ad.split("/")):
        out.append(("fail", "adapter: '%s' is not a path inside the definition's directory" % ad))
    out += [("fail", m) for m in qualified_problems(d.get("capabilities"))]
    if not isinstance(disp, dict):
        out += [("fail", m) for m in qualify_problems(disp, d.get("capabilities"))]
    for c, c_cell in (d.get("capabilities") or {}).items() if isinstance(d.get("capabilities"), dict) else ():
        if isinstance(c_cell, dict) and c_cell.get("value") in ("yes", "partial") and not c_cell.get("verified_on"):
            out.append(("warn", "capabilities.%s.verified_on: not verified (counts as not supported until verified)" % c))
    return out


def has_class_args(disp):
    """Arguments for another class, an empty list and an empty group hold nothing: they do not count."""
    def has(items, ro):
        for i in items if isinstance(items, list) else ():
            if isinstance(i, str):
                if ro:
                    return True
            elif isinstance(i, dict):
                if "class" in i:
                    if i["class"] == "read-only" and has(i.get("then"), True):         # a group of another class is never expanded for a read-only run
                        return True
                elif has(i.get("then"), ro):
                    return True
        return False
    disp = disp if isinstance(disp, dict) else {}
    ca = disp.get("class_argv")
    return has(ca.get("read-only") if isinstance(ca, dict) else ca, True) or has(disp.get("argv"), False)


def barrier_claim_problem(doc, by=None):
    """The reason, or None: a claimed barrier with no hook, sandbox, adapter or class arguments behind it is a fail-open. by: the extension that gives the claim."""
    cell = _dict(_dict(doc.get("capabilities")).get("read_only_barrier")) if isinstance(doc, dict) else {}
    if cell.get("value") not in ("yes", "partial"):
        return None
    bar = doc.get("barrier")
    kind = bar.get("kind") if isinstance(bar, dict) else None
    if kind not in (None, "none") or has_class_args(doc.get("dispatch")):
        return None
    return ("capabilities.read_only_barrier: %s claims %s on %s, but barrier.kind is none and the dispatch has no read-only arguments (class_argv, or a "
            "{\"class\": \"read-only\"} group in argv), so nothing holds a read-only member and it would be treated as held; set barrier.kind (hook, "
            "sandbox-args or adapter, with what that kind needs), or declare the capability not supported (value no)"
            % (by or doc.get("provider") or "the definition", cell["value"], doc.get("surface") or "its surface"))


VERIFIERS = ("conformance", "attest")


def definition_hash(name, root=None, library=None):
    """Changes with the document, its catalog and, for a sealed library pack, any file, so that a record made earlier no longer matches. Extensions are not in it."""
    e = _entry(name, root, library)
    raw = _read(e)
    body = {"definition": raw}
    sealed = _sealed_hash(e)
    if sealed:
        body["pack"] = sealed
    if isinstance(raw.get("models"), dict) and "catalog" in raw["models"]:
        body["catalog"] = catalog(raw["models"]["catalog"], root, library)
        ce = _pick(raw["models"]["catalog"], "catalog", root, library)
        if ce is not None and _sealed_hash(ce):
            body["catalog_pack"] = _sealed_hash(ce)
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()


def _sealed_hash(e):
    """None for a shipped entry: there the document alone counts."""
    if e["origin"] != "library":
        return None
    rec = pack_record(os.path.dirname(e["file"])) or {}
    return rec["sha256"] if rec.get("sealed") is not False and isinstance(rec.get("sha256"), str) else None


def verification(name, state=None):
    """{capability: {hash, by, at, note}}, {} when it cannot be read."""
    try:
        with open(os.path.join(state or _state_dir(), "providers", name, "verified.json")) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def record_verification(name, records, state=None):
    """Only `provider check` and `provider attest` call this. Atomic, mode 0600; an empty map removes the file."""
    d = os.path.join(state or _state_dir(), "providers", name)
    f = os.path.join(d, "verified.json")
    if not records:
        try:
            os.unlink(f)
        except OSError:
            pass
        return f
    os.makedirs(d, mode=0o700, exist_ok=True)
    tmp = "%s.tmp.%d" % (f, os.getpid())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(records, fh, indent=2, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, f)
    return f


def _backed(e, cell, capability, root, library, state, base=None, surface=None):
    """Shipped: by verified_on. Library: by a record with the hash of the definition as it is now, which for an extension chains to its runtime (base, surface)."""
    if e["origin"] == "shipped":
        return bool(cell.get("verified_on"))
    rec = verification(e["name"], state).get(capability)
    if not isinstance(rec, dict) or rec.get("by") not in VERIFIERS or not isinstance(rec.get("hash"), str):
        return False
    try:
        return rec["hash"] == (extension_hash(e["name"], base, surface, root, library) if base else definition_hash(e["name"], root, library))
    except ProviderError:
        return False


def cap(name, surface, capability, root=None, library=None, state=None, project=None, conf=None, render=False):
    """yes, partial, no or unverified. With a project, a capability an extension provides is backed by the verification of THAT extension."""
    if surface not in SURFACES:
        raise ProviderError("unknown surface '%s'; one of %s" % (surface, ", ".join(SURFACES)))
    if capability not in capabilities2():
        raise ProviderError("unknown capability '%s'" % capability)
    e = _entry(name, root, library)
    doc = _docs(e).get(surface)
    if doc is None:
        return "no"
    pack = name
    if project:
        comp = compose(name, surface, project, root=root, library=library, conf=conf, render=render)
        doc, pack = comp["definition"], comp["provenance"].get("capabilities." + capability, name)
    cell = _dict(doc.get("capabilities")).get(capability)
    if not isinstance(cell, dict) or cell.get("value") not in ("yes", "partial", "no"):
        return "no"
    if cell["value"] != "no":
        by = e if pack == name else _pick(pack, "extension", root, library)
        if not _backed(by, cell, capability, root, library, state, None if pack == name else name, surface):
            return "unverified"
        if capability == "read_only_barrier" and barrier_claim_problem(doc):
            return "no"                  # claimed, even attested, with nothing behind it: fail closed
    return cell["value"]


def effective(name, surface, capability, root=None, library=None, state=None, project=None, conf=None, render=False):
    """yes, partial or no: what enforcement may rely on (unverified is no)."""
    v = cap(name, surface, capability, root, library, state, project, conf, render=render)
    return "no" if v == "unverified" else v


def project_extensions(project, conf=None):
    models = (project_answers(project, conf) or {}).get("models")
    ex = models.get("extensions") if isinstance(models, dict) else None
    return sorted({x for x in ex if isinstance(x, str) and x}) if isinstance(ex, list) else []


def _extension(name, root, library):
    """Drift when it is unsealed or changed since; Refused when there is none."""
    e = _pick(name, "extension", root, library) if isinstance(name, str) and NAME_RE.match(name) and name not in NON_PROVIDERS else None
    if e is None:
        raise Refused("extension '%s' is enabled, but there is no such extension pack (qargi provider list); qargi provider disable PROJECT %s" % (name, name))
    raw = _read(e)
    bad = [m for lvl, m in validate_extension(raw, name) if lvl == "fail"]
    if bad:
        raise Refused("extension '%s' breaks its schema (%s); qargi provider check %s" % (name, bad[0], name))
    return e, raw


def extension_hash(ext, base, surface, root=None, library=None):
    """Chained to the runtime's hash and the surface: any change to either makes the extension's records stale."""
    e = _pick(ext, "extension", root, library)
    if e is None:
        raise ProviderError("no extension '%s'" % ext)
    body = {"extension": _read(e), "base": definition_hash(base, root, library), "base_name": base, "surface": surface}
    sealed = _sealed_hash(e)
    if sealed:
        body["pack"] = sealed
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()


def extension_backing(ext, capability, cell, base, surface, state=None):
    x = _pick(ext, "extension", None, None)
    if x is not None and x["origin"] == "shipped":
        return "verified %s" % cell["verified_on"] if cell.get("verified_on") else "not verified, counts as no"
    rec = verification(ext, state).get(capability)
    if not isinstance(rec, dict):
        return "no record, counts as no"
    return "verified by %s" % rec["by"] if x is not None and _backed(x, cell, capability, None, None, state, base, surface) else "record is stale, counts as no"


def _contract_verbs():
    try:
        with open(os.path.join(PROVIDERS, "adapter-schema.json")) as f:
            return tuple(json.load(f)["verbs"])
    except (OSError, ValueError, KeyError):
        return ("resolve", "dispatch-local", "barrier-check", "provision", "start-session", "status", "collect", "stop", "cost")


def _base_provenance(doc, name):
    """{path: pack} of what an extension may not take. A cell that says no is not a claim: an extension may provide it."""
    prov = {}
    for c, cl in _dict(doc.get("capabilities")).items():
        if isinstance(cl, dict) and cl.get("value") in ("yes", "partial"):
            prov["capabilities." + c] = name
    for r, v in _dict(doc.get("resources")).items():
        if v is not None:
            prov["resources." + r] = name
    for r in _dict(doc.get("renderers")):
        prov["renderers." + r] = name
    disp = doc.get("dispatch") if isinstance(doc.get("dispatch"), dict) else {}
    for v in _dict(disp.get("variants")):
        prov["dispatch.variants." + v] = name
    bar = doc.get("barrier")
    if isinstance(bar, dict) and bar.get("kind") not in (None, "none"):
        prov["barrier"] = name
    if isinstance(doc.get("adapter"), str) and doc["adapter"]:
        verbs = doc.get("adapter_verbs")
        for v in (verbs if isinstance(verbs, list) else _contract_verbs()):
            prov["adapter_verbs." + str(v)] = name
    return prov


def _version_tuple(v):
    return tuple(int(x) for x in v.split("."))


def _qargi_version():
    try:
        with open(os.path.join(TOOL, "VERSION")) as f:
            return f.read().split()[0]
    except (OSError, IndexError):
        return None


def _applies(doc, name, surface, base, root=None, library=None):
    """(True, "") or (False, why)"""
    ex = doc["extends"]
    if ex != name and ex != base.get("family"):
        return False, "extends %s, not %s" % (ex, name)
    s = doc.get("surface")
    if s is None:
        if ex != name:
            return False, "extends the family %s and names no surface, so it applies to no runtime; add \"surface\"" % ex
        served = surfaces_of(name, root, library)
        if len(served) != 1:
            return False, "extends %s, which serves %s, and names no surface; add \"surface\"" % (name, " and ".join(served))
        s = served[0]
    if s != surface:
        return False, "extends %s on %s, not %s" % (ex, s, surface)
    return True, ""


def _unmet(doc, name, surface, base, root, library, state, operation=None):
    """Owned unlink retains structural requirements and skips capability verification."""
    rq = doc.get("requires") if isinstance(doc.get("requires"), dict) else {}
    for r in rq.get("resources") or []:
        if _dict(base.get("resources")).get(r) is None:
            return "needs the %s resource, which %s does not have" % (r, name)
    if operation != "unlink":
        for c in rq.get("capabilities") or []:
            if effective(name, surface, c, root, library, state) == "no":
                return "needs %s, which %s does not have verified" % (c, name)
    q = rq.get("qargi")
    if isinstance(q, str):
        have = _qargi_version()
        try:
            if have is None or _version_tuple(have) < _version_tuple(q[2:]):
                return "needs qargi %s (this is %s)" % (q, have or "of unknown version")
        except ValueError:
            return "needs qargi %s (this is %s)" % (q, have or "of unknown version")
    return None


def _claim(prov, path, pack, name):
    if path in prov:
        if prov[path] == name:
            raise Conflict("extension %s adds %s, which the runtime %s already has; an extension never overrides (qargi provider disable PROJECT %s)" % (pack, path, name, pack))
        raise Conflict("extensions %s and %s both add %s; neither overrides the other (qargi provider disable PROJECT one of them)" % (prov[path], pack, path))
    prov[path] = pack


def _merge(out, x, doc, prov, name):
    """Conflict leaves out half-built: the caller drops it."""
    d, adds = out["definition"], doc["adds"]
    for c, cl in sorted(_dict(adds.get("capabilities")).items()):
        _claim(prov, "capabilities." + c, x, name)
        d.setdefault("capabilities", {})
        d["capabilities"] = dict(_dict(d["capabilities"]), **{c: copy.deepcopy(cl)})
    for r, v in sorted(_dict(adds.get("resources")).items()):
        _claim(prov, "resources." + r, x, name)
        d["resources"] = dict(_dict(d.get("resources")), **{r: copy.deepcopy(v)})
    for r, v in sorted(_dict(adds.get("renderers")).items()):
        _claim(prov, "renderers." + r, x, name)
        d["renderers"] = dict(_dict(d.get("renderers")), **{r: copy.deepcopy(v)})
    variants = _dict(_dict(adds.get("dispatch")).get("variants"))
    if variants and not isinstance(d.get("dispatch"), dict):
        raise Refused("extension %s adds dispatch variants, but the runtime %s has no dispatch" % (x, name))
    for v, val in sorted(variants.items()):
        _claim(prov, "dispatch.variants." + v, x, name)
        d["dispatch"] = dict(d["dispatch"], variants=dict(_dict(d["dispatch"].get("variants")), **{v: copy.deepcopy(val)}))
    if isinstance(adds.get("barrier"), dict):
        _claim(prov, "barrier", x, name)
        d["barrier"] = copy.deepcopy(adds["barrier"])
    for v, path in sorted(_dict(adds.get("adapter_verbs")).items()):
        _claim(prov, "adapter_verbs." + v, x, name)
        out["definition"].setdefault("extension_verbs", {})[v] = {"pack": x, "path": path}


def compose(name, surface, project=None, extensions=None, root=None, library=None, conf=None, render=False, operation=None):
    """{definition (a copy), provenance {path: pack}, extensions, ignored [{extension, why}]}. An extension for another runtime or surface, or with unmet requires, is ignored (Refused with render);
a key that another extension or the runtime already has is Conflict; a missing extension is Refused, an unsealed or changed one Drift. extensions=[...] composes exactly these, without a project."""
    # only local rendering composes the project's extensions onto a runtime that is not the project's own
    if render and project and extensions is None:
        extensions = project_extensions(project, conf)
    base = definition(name, surface, root, library)
    out = {"definition": copy.deepcopy(base), "provenance": _base_provenance(base, name), "extensions": [], "ignored": [], "runtime": name, "surface": surface}
    if extensions is None:
        extensions = project_extensions(project, conf) if project else []
        bound = None
        if extensions:
            try:
                bound = resolve_project(project_answers(project, conf) or {}, surface, project, root, library)[0]
            except ProviderError:
                bound = None
        if bound != name:
            out["ignored"] = [{"extension": x, "why": "project %s does not run %s on %s" % (project, name, surface)} for x in extensions]
            extensions = []
    prov = out["provenance"]
    for x in sorted(set(extensions)):
        e, doc = _extension(x, root, library)
        ok, why = _applies(doc, name, surface, base, root, library)
        if ok:
            why = _unmet(doc, name, surface, base, root, library, None, operation)
            ok = why is None
        if not ok:
            out["ignored"].append({"extension": x, "why": why})
            continue
        _merge(out, x, doc, prov, name)
        out["extensions"].append(x)
    if render and out["ignored"]:
        raise Refused("project %s extensions do not apply to render runtime %s: %s" %
                      (project, name, "; ".join(x["extension"] + ": " + x["why"] for x in out["ignored"])))
    return out


def extension_base(ext, project=None, root=None, library=None, conf=None):
    """(runtime, surface). Refused, saying why, when it applies to none."""
    e, doc = _extension(ext, root, library)
    ex, s = doc["extends"], doc.get("surface")
    if project:
        answers = project_answers(project, conf) or {}
        why = []
        for sf in ([s] if s else SURFACES):
            try:
                rt = resolve_project(answers, sf, project, root, library)[0]
                base = definition(rt, sf, root, library)
            except ProviderError:
                continue
            ok, w = _applies(doc, rt, sf, base, root, library)
            if ok:
                return rt, sf
            why.append("%s runs %s on %s: %s" % (project, rt, sf, w))
        raise Refused("extension '%s' applies to nothing in project %s%s" % (ext, project, " (" + "; ".join(why) + ")" if why else ""))
    try:
        base = definition(ex, s, root, library)
    except ProviderError as err:
        raise Refused("extension '%s' extends %s, which is not a runtime of one surface (%s); pass --project NAME to say which runtime to check it on" % (ext, ex, err))
    sf = s or base["surface"]
    ok, w = _applies(doc, ex, sf, base, root, library)
    if not ok:
        raise Refused("extension '%s' %s" % (ext, w))
    return ex, sf


LAYOUT_FIELDS = ("project_skills_dir", "user_skills_dir", "project_agents_dir", "user_agents_dir", "settings_files", "exclusion",
                 "memory_dir", "checkout_key", "render_target", "session_launch", "transcripts")
FACILITY = {"project_skills_dir": "project skills directory", "user_skills_dir": "user skills directory",
            "project_agents_dir": "project agents directory", "user_agents_dir": "user agents directory",
            "settings_files": "settings files", "exclusion": "way to switch a skill off in a settings file",
            "memory_dir": "memory directory", "checkout_key": "checkout key rule", "render_target": "packs render target",
            "session_launch": "session launch command", "transcripts": "session transcripts location"}
_HOME_FIELDS = ("user_skills_dir", "user_agents_dir", "memory_dir")


def _home(path, home):
    if isinstance(path, str) and (path == "~" or path.startswith("~/")):
        return home.rstrip("/") + path[1:]
    return path


def _layout_from(doc):
    """Home is not expanded. An exclusion that is not a settings key with one pointer segment is None here."""
    res = _dict(doc.get("resources"))
    sk, ag, st, mem, tr = (_dict(res.get(k)) for k in ("skills", "agents", "settings", "memory", "transcripts"))
    ses = _dict(doc.get("session"))
    ex = _dict(sk.get("exclusion"))
    exclusion = None
    if ex.get("form") == "settings-key" and isinstance(ex.get("pointer"), str) and ex["pointer"].count("/") == 1 and isinstance(ex.get("off"), str):
        exclusion = {"file_key": ex["pointer"][1:], "off_value": ex["off"]}
    files = [{"scope": f["scope"], "path": f["path"]} for f in st.get("files") or [] if isinstance(f, dict) and "scope" in f and "path" in f]
    return {"project_skills_dir": sk.get("project_dir"), "user_skills_dir": sk.get("user_dir"),
            "project_agents_dir": ag.get("project_dir"), "user_agents_dir": ag.get("user_dir"),
            "settings_files": files or None, "exclusion": exclusion, "memory_dir": mem.get("user_dir"), "checkout_key": mem.get("checkout_key"),
            "render_target": ses.get("render_target"), "session_launch": ses.get("launch"),
            "transcripts": dict(tr) if isinstance(tr.get("user_dir"), str) else None}


def layout(name, root=None, home=None, library=None, project=None, conf=None, render=False, operation=None):
    """Every field of LAYOUT_FIELDS, None where there is none. ~ is expanded with home; project paths stay relative to the checkout."""
    e = _entry(name, root, library)
    docs = _docs(e)
    bad = [m for lvl, m in validate2(_read(e), name) if lvl == "fail" and m.startswith("resources")]
    if bad:
        raise ProviderError("provider '%s' has a bad layout: %s" % (name, bad[0]))
    doc = docs.get("local") or next(iter(docs.values()), {})
    if project and doc:
        doc = compose(name, doc["surface"], project, root=root, library=library, conf=conf, render=render, operation=operation)["definition"]
    out = _layout_from(doc)
    home = home or os.path.expanduser("~")
    for k in _HOME_FIELDS:
        out[k] = _home(out[k], home)
    if out["settings_files"] is not None:
        out["settings_files"] = [{"scope": f["scope"], "path": _home(f["path"], home)} for f in out["settings_files"]]
    if out["exclusion"] is not None:
        out["exclusion"] = dict(out["exclusion"])
    if out["transcripts"] is not None:
        out["transcripts"]["user_dir"] = _home(out["transcripts"]["user_dir"], home)
    return out


def require(name, field, would, root=None, home=None, library=None, project=None, conf=None, render=False, operation=None):
    """Unsupported when it is null; would: what the verb would have done with it."""
    if field not in LAYOUT_FIELDS:
        raise ProviderError("unknown layout field '%s'" % field)
    v = layout(name, root, home, library, project, conf, render=render, operation=operation)[field]
    if v is None or v == []:
        raise Unsupported("provider %s has no %s: %s" % (name, FACILITY[field], would))
    return v


def require_skills(name, would, root=None, library=None, project=None, conf=None, render=False):
    """Unsupported unless skills is yes or partial, verified, on the local surface."""
    if effective(name, "local", "skills", root, library, project=project, conf=conf, render=render) == "no":
        raise Unsupported("provider %s has no skills support on the local surface: %s" % (name, would))


def _provider_answer(answers):
    models = answers.get("models") if isinstance(answers, dict) else None
    p = models.get("provider") if isinstance(models, dict) else None
    if isinstance(p, str) and p.strip():
        return p.strip()
    return p if isinstance(p, dict) else None


def _no_provider(project, surface=None):
    project = project or "PROJECT"
    if surface is None:
        return NoProvider("project %s has no provider: set one with qargi project set %s models.provider NAME" % (project, project))
    return NoProvider("project %s has no %s provider: set one with qargi project set %s models.provider.%s NAME" % (project, surface, project, surface))


def project_provider(answers, project, surface=None, root=None, library=None):
    """Without a surface an object is Refused unless both surfaces name the same: the verb must say which one it means."""
    if surface is not None:
        return provider_of(answers, surface, project, root, library)
    p = _provider_answer(answers)
    if isinstance(p, str):
        return p
    if isinstance(p, dict):
        values = {v.strip() for v in p.values() if isinstance(v, str) and v.strip()}
        if len(values) == 1 and all(isinstance(p.get(s), str) and p[s].strip() for s in SURFACES):
            return values.pop()
        raise Refused("project %s names a runtime per surface (models.provider is %s); this verb has to ask for one surface: "
                      "qargi provider of %s --surface local|cloud" % (project or "PROJECT", json.dumps(p, sort_keys=True), project or "PROJECT"))
    raise _no_provider(project)


def resolve_project(answers, surface, project=None, root=None, library=None):
    """(runtime, notice): the notice, or None, says that a single name was resolved through its family."""
    if surface not in SURFACES:
        raise ProviderError("unknown surface '%s'; one of %s" % (surface, ", ".join(SURFACES)))
    p = _provider_answer(answers)
    if p is None:
        raise _no_provider(project)
    if isinstance(p, dict):
        for k in p:
            if k not in SURFACES:
                raise Refused("models.provider: unknown surface '%s'; one of %s" % (k, ", ".join(SURFACES)))
        name = p.get(surface)
        if not isinstance(name, str) or not name.strip():
            raise _no_provider(project, surface)
        return _resolve(name.strip(), surface, root, library)[0], None
    try:
        runtime, by_family = _resolve(p, surface, root, library)
    except NotServed as e:
        raise NoProvider("project %s has no %s provider: its provider '%s' does not serve that surface; set one with qargi project set %s "
                         "models.provider.%s NAME" % (project or "PROJECT", surface, p, project or "PROJECT", surface)) from e
    notice = None
    if by_family:
        notice = ("models.provider is the single name '%s'; on the %s surface it resolves to %s through the family. Name a runtime for each "
                  "surface: qargi project set %s models.provider.%s %s" % (p, surface, runtime, project or "PROJECT", surface, runtime))
    return runtime, notice


def provider_of(answers, surface=None, project=None, root=None, library=None):
    if isinstance(answers, str):
        return provider_of_project(answers, surface)
    if surface is None:
        raise ProviderError("provider_of needs a surface (one of %s)" % ", ".join(SURFACES))
    return resolve_project(answers, surface, project, root, library)[0]


def provider_of_project(project, conf=None, surface=None, root=None, library=None):
    """No such project is said as such: `qargi project set`, the fix for a missing provider, would fail for it."""
    return project_provider(_stored_answers(project, conf), project, surface, root, library)


def _stored_answers(project, conf=None):
    if not project:
        raise NoProvider("no project given, so no provider: a provider belongs to a project; pass --project NAME (or run from a project checkout)")
    if not NAME_RE.match(project) or not os.path.lexists(os.path.join(conf or _conf(), "projects", project + ".json")):
        raise NoProvider("no such project '%s'" % project)
    answers = project_answers(project, conf)
    if answers is None:
        raise NoProvider("cannot read the stored answers of project '%s' (qargi project show %s)" % (project, project))
    return answers


def _runtime_docs(e):
    try:
        return _docs(e)
    except ProviderError:
        return {}


def resolve_runtime(name, surface, root=None, library=None):
    """A runtime of that name that serves the surface, else a family with exactly one runtime there, else Refused. Nothing here picks a default."""
    return _resolve(name, surface, root, library)[0]


def member_runtime(prov, project=None):
    """Itself when it carries renderers.agent, else the one local runtime of its family that does. A conflict or a changed extension is raised, not hidden."""
    def has(n):
        try:
            definition(n, "local")                      # a runtime that does not load is no candidate
        except ProviderError:
            return False
        return bool(((composed(n, "local", project).get("renderers") or {}).get("agent")))
    if has(prov):
        return prov
    found = [n for n in names() if n != prov and has(n) and definition(n, "local").get("family") == prov]
    if len(found) > 1:
        raise NoMemberRuntime("the family '%s' has more than one local runtime with a member renderer (%s); name one of them" % (prov, ", ".join(found)))
    if not found:
        raise NoMemberRuntime("the provider '%s' has no member renderer (its definition names no renderers.agent), so it cannot serve members" % prov)
    return found[0]


def render_runtime(project, target=None, root=None, library=None, conf=None, qualify=True):
    """The member runtime wins for its own target; a secondary one must match exactly one entry, and only that one is checked here for its skills and its layout."""
    answers = _stored_answers(project, conf)
    default = provider_of(answers, "local", project, root, library)
    runtime = default
    if target and _dict(definition(default, "local", root, library).get("session")).get("render_target") != target:
        candidates = []
        for name, entries in _scan(root, library).items():
            for entry in entries:
                doc = _runtime_docs(entry).get("local") if _kind(entry) == "provider" else None
                if doc and _dict(doc.get("session")).get("render_target") == target:
                    candidates.append(name)
        if len(candidates) != 1:
            raise Refused("render target '%s' needs exactly one local runtime (found: %s)" % (target, ", ".join(sorted(candidates)) or "none"))
        runtime = candidates[0]
    doc = definition(runtime, "local", root, library)
    if not qualify:
        return runtime              # revocation needs unambiguous sealed identity, not eligibility to load new skills
    bad = [m for level, m in validate2(doc, runtime) if level == "fail"]
    if bad:
        raise Refused("provider %s is invalid: %s" % (runtime, bad[0]))
    render = runtime != default
    compose(runtime, "local", project, root=root, library=library, conf=conf, render=render)
    if runtime == default:
        return runtime              # consumers refuse by capability and layout themselves
    would = "render or audit the project's packs for a local session"
    require_skills(runtime, would, root, library, project=project, conf=conf, render=render)
    require(runtime, "project_skills_dir", would, root, library=library, project=project, conf=conf, render=render)
    selected = require(runtime, "render_target", would, root, library=library, project=project, conf=conf, render=render)
    if target and selected != target:
        raise Refused("render target changed while selecting %s" % target)
    return runtime


def render_context(project, runtime):
    return runtime != provider_of_project(project, surface="local")


def skills_cleanup_runtime(project, target=None, root=None, library=None, conf=None):
    """For owned removal: no skills verification, but never a path inferred from a render, nor an unsealed definition."""
    runtime = render_runtime(project, target, root, library, conf, qualify=False)
    doc = definition(runtime, "local", root, library)
    bad = [m for level, m in validate2(doc, runtime) if level == "fail"]
    if bad:
        raise Refused("provider %s is invalid: %s" % (runtime, bad[0]))
    default = provider_of(_stored_answers(project, conf), "local", project, root, library)
    context = runtime != default
    compose(runtime, "local", project, root=root, library=library, conf=conf, render=context, operation="unlink")
    would = "remove the checkout's owned skills link or restore its backup"
    require(runtime, "project_skills_dir", would, root, library=library, project=project, conf=conf, render=context, operation="unlink")
    if target or context:
        selected = require(runtime, "render_target", would, root, library=library, project=project, conf=conf, render=context, operation="unlink")
        if target and selected != target:
            raise Refused("render target changed while selecting %s" % target)
    return runtime


def _resolve(name, surface, root, library):
    """(runtime, True when the name was a family)"""
    if surface not in SURFACES:
        raise ProviderError("unknown surface '%s'; one of %s" % (surface, ", ".join(SURFACES)))
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise Refused("'%s' is not a provider or family name" % name)
    own = _pick(name, "provider", root, library)
    served = list(_runtime_docs(own)) if own else []
    if own and surface in served:
        return name, False
    found = _scan(root, library)
    candidates, runtimes, families = [], set(), set()
    for n, es in sorted(found.items()):
        provs = [e for e in es if _kind(e) == "provider"]
        docs = [d for e in provs for d in [_runtime_docs(e).get(surface)] if d is not None]
        if not docs:
            continue
        if len({e["origin"] for e in es}) > 1:                         # defined twice: it matters only if it could be this family
            if any(d.get("family") == name for d in docs):
                raise Clash("'%s' is defined twice (shipped and library); qargi provider remove %s, or rename it" % (n, n))
            continue
        runtimes.add(n)
        families.add(docs[0].get("family"))
        if docs[0].get("family") == name:
            candidates.append(n)
    if len(candidates) == 1:
        return candidates[0], True
    if len(candidates) > 1:
        raise Ambiguous("the family '%s' has more than one runtime on the %s surface (%s); name one of them" % (name, surface, ", ".join(candidates)))
    if own:
        raise NotServed("the provider %s does not serve the %s surface (it serves %s)" % (name, surface, ", ".join(served) or "none"))
    available = sorted(runtimes | {f for f in families if f})
    raise NoRuntime("no runtime or family '%s' for the %s surface; available: %s" % (name, surface, ", ".join(available) or "none"))


def skills_dirs(name=None, root=None, library=None):
    """For a hint about a repository whose project names no provider yet."""
    out = []
    for n in ([name] if name else names(root, library)):
        try:
            require_skills(n, "list the skills directory", root, library)
            d = layout(n, root, library=library)["project_skills_dir"]
        except ProviderError:
            continue
        if d and d not in out:
            out.append(d)
    return out


def checkout_key(rule, path):
    if rule == "nonalnum-dash":
        return re.sub(r"[^A-Za-z0-9]", "-", os.path.abspath(path))
    if rule == "sha256-16":
        return hashlib.sha256(os.path.abspath(path).encode("utf-8")).hexdigest()[:16]
    if rule == "none":
        return ""
    raise ProviderError("unknown checkout key rule '%s'" % rule)


def memory_dir(name, checkout, root=None, home=None, library=None, project=None, conf=None):
    """Unsupported when there is none."""
    tpl = require(name, "memory_dir", "locate the provider's own memory notes for a checkout", root, home, library, project, conf)
    if "{checkout_key}" in tpl:
        tpl = tpl.replace("{checkout_key}", checkout_key(require(name, "checkout_key", "name the provider's memory directory of a checkout", root, home, library, project, conf), checkout))
    return tpl


TRANSCRIPT_WINDOW = 200000   # assumed when the definition names none
WINDOWS_MAX = 64


def transcripts(name, checkout, root=None, home=None, library=None, project=None, conf=None):
    """{dir, ext, usage, window, windows}, or Unsupported. window is only assumed; windows is [(model pattern, window)]."""
    tr = require(name, "transcripts", "find the transcripts of the runtime's sessions", root, home, library, project, conf)
    d = tr["user_dir"]
    if "{checkout_key}" in d:
        d = d.replace("{checkout_key}", checkout_key(tr.get("checkout_key") or "nonalnum-dash", checkout))
    return {"dir": d, "ext": tr.get("ext") or ".jsonl", "usage": dict(tr.get("usage") or {}), "window": tr.get("window") or TRANSCRIPT_WINDOW,
            "windows": [(e["model"], e["tokens"]) for e in (tr.get("windows") or ()) if isinstance(e, dict) and isinstance(e.get("model"), str) and isinstance(e.get("tokens"), int)]}


def _glob(pat, text):
    """* is any run of characters, case ignored. Two pointers, so the time is bounded by the product of the lengths whatever the pattern."""
    pat, text = pat.lower(), text.lower()
    p = t = 0
    star = mark = -1
    while t < len(text):
        if p < len(pat) and pat[p] == "*":
            star, mark, p = p, t, p + 1
        elif p < len(pat) and pat[p] == text[t]:
            p, t = p + 1, t + 1
        elif star >= 0:
            mark += 1
            p, t = star + 1, mark
        else:
            return False
    return pat[p:].strip("*") == ""


def transcript_window(tr, model):
    """(tokens, source): source "assumed" is only a guess."""
    for pat, tokens in tr.get("windows") or ():
        if model and _glob(pat, model):
            return tokens, "model"
    return tr["window"], "assumed"


def launch_line(name, render, root=None, library=None, project=None, conf=None):
    """A [...] group of the template stays only when the file named by its last word exists. Unsupported when there is none."""
    tpl = require(name, "session_launch", "print the command that starts a session on the render", root, library=library, project=project, conf=conf).replace("{render}", render)

    def group(m):
        words = m.group(1).split()
        return m.group(1) if words and os.path.isfile(words[-1]) else ""
    return re.sub(r"\[([^\]]*)\]", group, tpl)


def _guarded_matchers(groups):
    """Do not run a provider's regex or infer coverage from a substring of it."""
    covered = set()
    if not isinstance(groups, list):
        return covered
    for group in groups:
        if not isinstance(group, dict) or set(group) != {"matcher", "hooks"} or not isinstance(group["hooks"], list):
            continue
        matcher = group["matcher"]
        if not isinstance(matcher, str) or not all(re.fullmatch(r"[A-Za-z0-9_-]+(?:\.\*)?", s) for s in matcher.split("|")):
            continue
        for cmd in group["hooks"]:
            if not isinstance(cmd, dict) or set(cmd) - {"type", "command", "onFailure", "timeout"}:
                continue
            if (cmd.get("type") == "command" and cmd.get("command") == "{barrier.guard_command}"
                    and cmd.get("onFailure") == "block"
                    and ("timeout" not in cmd or type(cmd["timeout"]) is int and cmd["timeout"] > 0)):
                covered.update(matcher.split("|"))
    return covered


def _per_call_guard(doc):
    """The protocol the guard reads and the map fields agent.sh uses, for both member classes."""
    import guard
    import packs_mcp
    import render

    barrier = _dict(doc.get("barrier"))
    hook = barrier.get("hook")
    if guard.DEFAULT_MCP is None or barrier.get("kind") != "hook" or guard.hook_problem(hook):
        return False
    agents = _dict(_dict(doc.get("resources")).get("agents"))
    if not isinstance(agents.get("project_dir"), str) or not agents["project_dir"].strip():
        return False
    spec = _dict(doc.get("renderers")).get("agent")
    try:
        mcp = guard.provider_mcp(hook, doc)
        render._check_spec(spec)
    except (guard.HookError, packs_mcp.McpError, render.RenderError):
        return False

    # a text template can discard mapped fields: require a direct, mandatory attachment
    hooks = [f for f in spec["fields"] if f["to"] == "hooks"]
    tools = [f for f in spec["fields"] if f["to"] == "tools"]
    if spec["format"] == "text" or len(hooks) != 1 or len(tools) != 1:
        return False
    field, tool_field = hooks[0], tools[0]
    # mirrors render._map_fields: degrade alone cannot require a missing field. A nonempty literal with PreToolUse never uses its default
    mandatory = field.get("refuse_if_missing") or set(render.CLASSES).issubset(field.get("guarantee_for", []))
    if not mandatory:
        return False
    if ("value" not in field or field.get("transform")
            or set(field) - {"to", "value", "default", "transform", "refuse_if_missing", "guarantee_for", "degrade"}):
        return False
    covered = _guarded_matchers(_dict(field["value"]).get("PreToolUse"))
    declared = hook["tool_names"]
    if any(name not in covered or not re.fullmatch(r"[A-Za-z0-9_-]+", name)
           for names in declared.values() for name in names):
        return False
    if mcp is not None:
        # the whole namespace claimed by packs_mcp.is_claimed, with the tools a role adds after the map was defined
        prefix = packs_mcp.PLACEHOLDER.split(mcp["permission_rule"], 1)[0]
        if not prefix or prefix + ".*" not in covered:
            return False

    # the guard must judge each native alias as the operation the neutral member requests. A join without an argument uses the same ", "
    transforms = render._transform_list(tool_field.get("transform", []), "field tools")
    if "when" in tool_field or "resolve" in tool_field or transforms not in ([], [("join", None)], [("join", ", ")]):
        return False
    mapping = tool_field.get("tool_map", {})
    # an empty list contributes no native names, like an omitted optional tool
    if not all(mapping.get(key) for key in ("shell", "read", "edit", "write")):
        return False
    kinds = {"shell": "shell", "monitor": "shell", "read": "read", "edit": "write", "write": "write",
             "search_text": "search", "search_files": "search"}
    for key, kind in kinds.items():
        if key not in mapping:
            continue
        names = mapping[key]
        if isinstance(names, str):
            names = [names]
        if not set(names) <= set(declared.get(kind, ())):
            return False
    return True


def _strong_sandbox(doc, probe_ok):
    """A probe alone cannot attach a sandbox. Checks definitions loaded without validate2 too."""
    if probe_ok is not True or _dict(doc).get("surface") != "local":
        return False
    disp = _dict(doc.get("dispatch"))
    if disp.get("mode") == "in-session":
        return "sandbox" not in disp and _per_call_guard(doc)
    if disp.get("mode") != "command" or "sandbox" not in disp:
        return False
    schema = schema2()
    errors = []
    _check(disp["sandbox"], {"$ref": "#/$defs/provider/properties/dispatch/properties/sandbox"}, schema, "dispatch.sandbox", errors)
    return not errors


SANDBOX_EXCEPTION_CLASSES = ("write",)


def sandbox_acceptance(project, runtime, conf=None):
    """None for missing or invalid answers."""
    import gated_answers
    try:
        return gated_answers.sandbox_acceptances(project_answers(project, conf)).get(runtime)
    except gated_answers.Refused:
        return None


def sandbox_level(project, runtime, probe_ok, conf=None, root=None, library=None, *, cls="write"):
    """strong, weak or none; the caller supplies the probe result for this host and shape. Only a write run may use the owner's exception.
The guard reads that exception at every call of an in-session writer, so a passing probe does not make such a run strong; a command launch uses it only after a failed probe."""
    try:
        name = resolve_runtime(runtime, "local", root, library)
        doc = definition(name, "local", root, library)
        in_session = _dict(doc.get("dispatch")).get("mode") == "in-session"
        if project and probe_ok is True and in_session:
            # composed here and not in definition(), which compose itself calls
            resources = _dict(doc.get("resources"))
            if ("agent" not in _dict(doc.get("renderers")) or resources.get("agents") is None
                    or resources.get("mcp") is None):
                comp = compose(name, "local", project, root=root, library=library, conf=conf)
                # __guard reads the runtime's own protocol and MCP names
                if any(comp["provenance"].get(key, name) != name for key in ("barrier", "resources.mcp")):
                    probe_ok = False
                doc = comp["definition"]
    except ProviderError:
        return "none"
    strong = _strong_sandbox(doc, probe_ok)
    if strong and not in_session:
        return "strong"
    if cls in SANDBOX_EXCEPTION_CLASSES and sandbox_acceptance(project, name, conf):
        return "weak"
    return "strong" if strong else "none"


def cmd_sandbox_info(args):
    if len(args) != 2:
        raise Unsupported("usage: provider.py sandbox-info PROJECT NAME")
    project, name = args
    runtime = _enabled_runtime(project, resolve_runtime(name, "local"))
    print(json.dumps({"runtime": runtime, "classes": SANDBOX_EXCEPTION_CLASSES, "phrase": "members are not sandboxed",
                      "record": sandbox_acceptance(project, runtime)}))
    return 0


# The program the owner pinned for a runtime: a launch takes it and never falls back to PATH (lib/runtime_exec.py). Only the gated accept stores or removes it.

NATIVE_DEFAULT = {"linux": ["7f454c46"]}        # the leading bytes of a native program (ELF), as hex, when lib/member-sandbox.json has no "native"


def native_magic(path=None):
    """[] for a platform neither names: nothing is native there, so nothing is accepted."""
    plat = "linux" if sys.platform.startswith("linux") else sys.platform
    table = NATIVE_DEFAULT
    try:
        with open(path or os.path.join(HERE, "member-sandbox.json")) as f:
            doc = json.load(f)
        if isinstance(doc, dict) and isinstance(doc.get("native"), dict):
            table = doc["native"]
    except (OSError, ValueError):
        pass
    got = table.get(plat)
    return [m.lower() for m in got if isinstance(m, str) and re.fullmatch(r"(?:[0-9A-Fa-f]{2}){1,16}", m)] if isinstance(got, list) else []


def runtime_exec_record(project, runtime, conf=None):
    """None when there is no pin. One that is not valid is Refused, never read as no pin: that would send the launch to PATH."""
    import gated_answers
    try:
        return gated_answers.runtime_exec_answers(project_answers(project, conf)).get(runtime)
    except gated_answers.Refused as e:
        raise Refused("the program pinned for %s in project %s cannot be read: %s" % (runtime, project, e))


def _file_facts(path, what, program):
    """{path, sha256, uid, mode}; Refused unless the path is absolute, its own real path and a regular file, and a program executable and native."""
    import gated_answers
    if not gated_answers.normal_path(path):
        raise Refused("%s %s: an absolute, normal path (no //, . or .. segment, no trailing slash)" % (what, _show(path)))
    real = os.path.realpath(path)
    if real != path:
        raise Refused("%s %s is not its own real path: it resolves to %s; give that path" % (what, path, real))
    try:
        st = os.lstat(path)
    except OSError as e:
        raise Refused("%s %s: %s" % (what, path, e.strerror or e))
    if not stat.S_ISREG(st.st_mode):
        raise Refused("%s %s is not a regular file" % (what, path))
    if program and not (st.st_mode & 0o111 and os.access(path, os.X_OK)):
        raise Refused("%s %s is not executable" % (what, path))
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            head = f.read(16)
            h.update(head)
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
    except OSError as e:
        raise Refused("%s %s cannot be read: %s" % (what, path, e.strerror or e))
    if program:
        magic = native_magic()
        if not any(head.hex().startswith(m) for m in magic):
            raise Refused("%s %s is not a native program of this platform (%s): a script or a launcher is not pinned as the program; pin its interpreter "
                          "with --executable and the script with --script" % (what, path, ", ".join(magic) or "none is known for %s" % sys.platform))
    return {"path": path, "sha256": h.hexdigest(), "uid": st.st_uid, "mode": "%04o" % stat.S_IMODE(st.st_mode)}


def exec_info(project, name, executable=None, script=None, flags=(), clear=False, conf=None, root=None, library=None):
    """{runtime, path, nothing, lines, labels, new}: the token is made of lines; new is null for --clear; nothing is a message when the stored record already says it."""
    import gated_answers
    import pwd
    runtime = _enabled_runtime(project, resolve_runtime(name, "local", root, library), None, conf, root, library)
    path = "models.runtime_exec.local." + runtime
    rec = runtime_exec_record(project, runtime, conf)
    out = {"runtime": runtime, "path": path, "nothing": None, "lines": [], "labels": "", "new": None}
    shown = lambda r: json.dumps(r, sort_keys=True, separators=(", ", ": "))
    if clear:
        if executable or script or flags:
            raise Refused("--clear takes no --executable, --script or --flag")
        if rec is None:
            out["nothing"] = "nothing to do: project %s has no program pinned for %s (%s)" % (project, runtime, path)
            return out
        out["lines"] = ["clear: the program members of %s are started with, pinned for project %s (local surface)" % (runtime, project),
                        "remove from the answers of project %s: %s = %s" % (project, path, shown(rec)),
                        "effect: a member of %s is started with the program found on PATH again; the audit log gets a line" % runtime]
        out["labels"] = "runtime:name record:name effect:name"
        return out
    if not executable:
        raise Refused("--executable PATH names the program to pin (or --clear removes the pin)")
    if flags and not script:
        raise Refused("--flag is an option of the interpreter for the script: it needs --script PATH")
    if flags:
        why = gated_answers.flags_problem(list(flags), "--flag")
        if why:
            raise Refused(why)
    prog = _file_facts(executable, "--executable", True)
    new = {"program": prog["path"], "sha256": prog["sha256"]}
    lines = ["accept: the program members of %s are started with, pinned for project %s (local surface; while it is set the launch never takes PATH)"
             % (runtime, project),
             "program: %s" % prog["path"],
             "  sha256 %s  owner uid %d  mode %s" % (prog["sha256"], prog["uid"], prog["mode"])]
    labels = ["runtime:name", "program:path", "program-file:name"]
    if script:
        sc = _file_facts(script, "--script", False)
        new["script"] = {"path": sc["path"], "sha256": sc["sha256"]}
        lines += ["script: %s" % sc["path"], "  sha256 %s  owner uid %d  mode %s" % (sc["sha256"], sc["uid"], sc["mode"])]
        labels += ["script:path", "script-file:name"]
        if flags:
            new["script"]["flags"] = list(flags)
            lines.append("flags before the script: %s" % " ".join(flags))
            labels.append("flags:name")
    if rec is not None:
        if {k: v for k, v in rec.items() if k not in ("by", "at")} == new:
            out["nothing"] = "nothing to do: project %s pinned this program for %s already (by %s at %s)" % (project, runtime, rec["by"], rec["at"])
            return out
        lines.append("replaces: %s" % shown(rec))
        labels.append("replaces:name")
    try:
        by = pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        by = str(os.getuid())
    lines += ["record in the answers of project %s: %s = %s" % (project, path, shown(dict(new, by=by, at="<now>"))),
              "effect: a member of %s is started with exactly this program%s; a change of %s is refused when a run starts "
              "(runtime-program-drift), never resolved from PATH; the audit log gets a line"
              % (runtime, " and script" if script else "", "either file" if script else "the file")]
    labels += ["record:name", "effect:name"]
    out.update(lines=lines, labels=" ".join(labels), new=new)
    return out


def cmd_exec_info(args):
    """exec-info PROJECT NAME [--executable PATH] [--script PATH] [--flag F]... [--clear]: JSON, for provider.sh."""
    if len(args) < 2:
        raise Unsupported("usage: provider.py exec-info PROJECT NAME --executable PATH [--script PATH [--flag -X]...] | --clear")
    project, name, rest = args[0], args[1], args[2:]
    kw = {"executable": None, "script": None, "flags": [], "clear": False}
    i = 0
    while i < len(rest):
        a = rest[i]
        if a == "--clear":
            kw["clear"], i = True, i + 1
        elif a in ("--executable", "--script", "--flag") and i + 1 < len(rest):
            if a == "--flag":
                kw["flags"].append(rest[i + 1])
            else:
                kw[a[2:]] = rest[i + 1]
            i += 2
        else:
            raise Unsupported("usage: provider.py exec-info PROJECT NAME --executable PATH [--script PATH [--flag -X]...] | --clear")
    sys.stdout.write(json.dumps(exec_info(project, name, **kw)) + "\n")
    return 0


READS_KEYS = ("confined", "exposes", "note")
READS_PHRASE = "reads are not confined"      # the words an approval of such a runtime must carry (letter case and runs of blanks ignored)


def _reads_problems(disp):
    """Absent: the runtime does not confine reads."""
    reads = disp.get("reads") if isinstance(disp, dict) else None
    if reads is None:
        return []
    if not isinstance(reads, dict):
        return ["dispatch.reads: %s is not an object {confined, exposes, note}" % _show(reads)]
    bad = ["dispatch.reads.%s: unknown key (confined, exposes, note)" % k for k in reads if k not in READS_KEYS]
    if not isinstance(reads.get("confined"), bool):
        bad.append("dispatch.reads.confined: true or false is required")
    ex = reads.get("exposes", [])
    if not isinstance(ex, list) or len(ex) > 8 or not all(isinstance(x, str) and x.strip() for x in ex):
        bad.append("dispatch.reads.exposes: a list of at most 8 paths (~/PATH or absolute), each a non-empty text")
    note = reads.get("note")
    if note is not None and not (isinstance(note, str) and note.strip() and len(note) <= 300):
        bad.append("dispatch.reads.note: a non-empty text of at most 300 characters")
    return bad


def reads_claim(doc, *, probe_ok=False):
    """Only a strong member sandbox can override an absent or unconfined native claim."""
    disp = doc.get("dispatch") if isinstance(doc, dict) else None
    r = disp.get("reads") if isinstance(disp, dict) else None
    if _strong_sandbox(doc, probe_ok):
        return {"confined": True, "exposes": [], "note": None, "declared": isinstance(r, dict) and not _reads_problems(disp)}
    if isinstance(r, dict) and not _reads_problems(disp):
        return {"confined": r["confined"], "exposes": list(r.get("exposes") or []), "note": r.get("note"), "declared": True}
    return {"confined": False, "exposes": [], "note": None, "declared": False}


def reads_warning(name, doc, *, probe_ok=False):
    """None when the runtime confines reads or is no command runtime."""
    disp = doc.get("dispatch") if isinstance(doc, dict) else None
    if not isinstance(disp, dict) or disp.get("mode") != "command":
        return None
    c = reads_claim(doc, probe_ok=probe_ok)
    if c["confined"]:
        return None
    if c["exposes"]:
        what = "the real %s%s and whatever else this account can read" % (" and ".join(c["exposes"]), " (%s)" % c["note"] if c["note"] else "")
    else:
        what = "whatever this account can read"
    return "members on %s can read %s: %s" % (name, what, READS_PHRASE)


def reads_warning_of(name, root=None, library=None, *, probe_ok=False):
    """None too for a runtime that cannot be used as it stands: the warning says nothing it cannot know."""
    try:
        runtime = resolve_runtime(name.strip(), "local", root, library)
        return reads_warning(runtime, definition(runtime, "local", root, library), probe_ok=probe_ok)
    except (ProviderError, AttributeError):
        return None



def cmd_reads_warning(args):
    if len(args) != 1:
        print("usage: provider.py reads-warning NAME", file=sys.stderr)
        return 2
    line = reads_warning_of(args[0])
    if line:
        print(line)
    return 0


# the owner's acknowledgement, once per project and runtime, that a runtime does not confine reads: only the gated flows write it

def reads_ack_record(project, runtime, conf=None):
    """{by, at}; a record that is not exactly that (a hand edit) is no acknowledgement."""
    models = (project_answers(project, conf) or {}).get("models")
    ra = models.get("reads_ack") if isinstance(models, dict) else None
    loc = ra.get("local") if isinstance(ra, dict) else None
    rec = loc.get(runtime) if isinstance(loc, dict) and isinstance(runtime, str) else None
    if isinstance(rec, dict) and set(rec) == {"by", "at"} and all(isinstance(v, str) and v.strip() for v in rec.values()):
        return rec
    return None


def reads_ack_state(project, runtime, conf=None, root=None, library=None, *, probe_ok=False):
    """not-needed, acknowledged, missing or unknown (the runtime cannot be resolved: nothing is assumed in its favour)."""
    try:
        r = resolve_runtime(str(runtime).strip(), "local", root, library)
        warn = reads_warning(r, definition(r, "local", root, library), probe_ok=probe_ok)
    except (ProviderError, AttributeError):
        return "unknown"
    if warn is None:
        return "not-needed"
    return "acknowledged" if reads_ack_record(project, r, conf) else "missing"


def reads_acknowledged(project, runtime, conf=None, root=None, library=None, *, probe_ok=False):
    """False when it is missing or the runtime is unknown."""
    return reads_ack_state(project, runtime, conf, root, library, probe_ok=probe_ok) in ("not-needed", "acknowledged")


def reads_ack_command(runtime, project=None):
    return 'qargi provider accept %s --surface local --reads --project %s --asked "<your words>"' % (runtime, project or "PROJECT")


def reads_ack_info(project, name, conf=None, root=None, library=None, *, probe_ok=False):
    """{runtime, refusal, nothing, statement, phrase}: refusal is a message (exit 2), phrase the words the approval must carry."""
    out = {"runtime": None, "refusal": None, "nothing": None, "statement": None, "phrase": READS_PHRASE}
    try:
        runtime = resolve_runtime(name.strip(), "local", root, library)
    except ProviderError as e:
        out["refusal"] = str(e)
        return out
    out["runtime"] = runtime
    try:
        primary, extra = local_runtimes_of(project, conf, root, library)
    except ProviderError as e:
        out["refusal"] = "project %s names no local runtime (%s)" % (project, e)
        return out
    if runtime not in [primary] + extra:
        out["refusal"] = "%s is not a runtime of project %s (its own is %s%s): enable it first (qargi provider enable %s --runtime %s)" % (
            runtime, project, primary, "".join(", extra " + x for x in extra), project, runtime)
        return out
    out["statement"] = reads_warning(runtime, definition(runtime, "local", root, library), probe_ok=probe_ok)
    if out["statement"] is None:
        out["nothing"] = "nothing to acknowledge: %s confines reads, or works in the session, on the local surface" % runtime
        return out
    rec = reads_ack_record(project, runtime, conf)
    if rec:
        out["nothing"] = "nothing to do: project %s acknowledged the read exposure of %s already (by %s at %s)" % (project, runtime, rec["by"], rec["at"])
    return out


def cmd_reads_info(args):
    if len(args) != 2:
        raise Unsupported("usage: provider.py reads-info PROJECT NAME")
    sys.stdout.write(json.dumps(reads_ack_info(args[0], args[1])) + "\n")
    return 0


def cmd_reads_ack(args):
    """reads-ack PROJECT RUNTIME: the word of reads_ack_state(); exit 0 for not-needed and acknowledged, 1 otherwise."""
    if len(args) != 2:
        raise Unsupported("usage: provider.py reads-ack PROJECT RUNTIME")
    state = reads_ack_state(args[0], args[1])
    print(state)
    return 0 if state in ("not-needed", "acknowledged") else 1


def extra_runtimes_of(answers):
    models = answers.get("models") if isinstance(answers, dict) else None
    ex = models.get("extra_runtimes") if isinstance(models, dict) else None
    lst = ex.get("local") if isinstance(ex, dict) else None
    return [x for x in lst if isinstance(x, str)] if isinstance(lst, list) else []


def run_options_of(answers):
    """{runtime: [option names]}; a runtime with no names left is not in it."""
    models = answers.get("models") if isinstance(answers, dict) else None
    ro = models.get("run_options") if isinstance(models, dict) else None
    loc = ro.get("local") if isinstance(ro, dict) else None
    out = {}
    for rt, lst in (loc.items() if isinstance(loc, dict) else ()):
        names = [x for x in lst if isinstance(x, str)] if isinstance(lst, list) else []
        if isinstance(rt, str) and names:
            out[rt] = names
    return out


def run_option_digests_of(answers):
    """The digest of each option's declaration (option_digest) as the owner approved it."""
    models = answers.get("models") if isinstance(answers, dict) else None
    ro = models.get("run_options") if isinstance(models, dict) else None
    dec = ro.get("declared") if isinstance(ro, dict) else None
    out = {}
    for rt, rec in (dec.items() if isinstance(dec, dict) else ()):
        if isinstance(rt, str) and isinstance(rec, dict):
            out[rt] = {k: v for k, v in rec.items() if isinstance(k, str) and isinstance(v, str)}
    return out


def option_digest(option):
    """What the plan of an enable binds: the sha256 of the canonical JSON."""
    return hashlib.sha256(json.dumps(option, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()


def option_binding_problem(answers, runtime, option, declared):
    """The reason, or None. An option with no recorded digest was not approved as declared: it is disabled and enabled again."""
    now = declared.get(option)
    if now is None:
        return None            # an option the definition no longer declares is its own finding
    was = run_option_digests_of(answers).get(runtime, {}).get(option)
    again = ("take the option out of each profile that selects it (qargi project set PROJECT profiles.PROFILE.options with the list without it: a disable is refused while one does), "
             "then qargi provider disable PROJECT --runtime %s --option %s, then qargi provider enable PROJECT --runtime %s --option %s, then select it in the profile again"
             % (runtime, option, runtime, option))
    if was is None:
        return "the option %s of the runtime %s has no recorded approval of its declaration (models.run_options.declared): approve it again (%s)" % (option, runtime, again)
    if was != option_digest(now):
        return "the definition of the runtime %s changed the option %s since the owner approved it (its declaration digest moved): read what it is now and approve it again (%s)" % (runtime, option, again)
    return None


def declared_options(doc):
    disp = doc.get("dispatch") if isinstance(doc, dict) else None
    rc = disp.get("run_config") if isinstance(disp, dict) else None
    opts = rc.get("options") if isinstance(rc, dict) else None
    return dict(opts) if isinstance(opts, dict) else {}


def profile_options_of(answers, profile):
    profiles = answers.get("profiles") if isinstance(answers, dict) else None
    entry = profiles.get(profile) if isinstance(profiles, dict) else None
    lst = entry.get("options") if isinstance(entry, dict) else None
    return [x for x in lst if isinstance(x, str)] if isinstance(lst, list) else []


def option_words(option):
    parts = []
    if option.get("outside_sandbox"):
        parts.append("hosted, outside the sandbox")
    if option.get("spends") in ("yes", "unknown"):
        parts.append("may spend")
    return ", ".join(parts)


def runtimes_from(answers, project=None, root=None, library=None):
    """(primary, [extra]), the primary never among the extras."""
    primary = resolve_project(answers, "local", project, root, library)[0]
    extra = []
    for n in extra_runtimes_of(answers):
        if n != primary and n not in extra:
            extra.append(n)
    return primary, extra


def local_runtimes_of(project, conf=None, root=None, library=None):
    """(primary, [extra]) of a stored project: the one function that answers which runtimes its members may run on. NoProvider when it names none."""
    return runtimes_from(_stored_answers(project, conf), project, root, library)


def has_extras(project, conf=None, root=None, library=None):
    try:
        return bool(local_runtimes_of(project, conf, root, library)[1])
    except ProviderError:
        return False


def is_extra(runtime, project, conf=None, root=None, library=None):
    if not project or not isinstance(runtime, str):
        return False
    try:
        primary, extra = local_runtimes_of(project, conf, root, library)
    except ProviderError:
        return False
    return runtime in extra and runtime != primary


def is_primary(provider, surface, project, conf=None, root=None, library=None, unknown=False):
    """UNKNOWN when there is no such project or it names no runtime for the surface."""
    answers = project_answers(project, conf)
    if answers is None:
        return unknown
    try:
        own = resolve_project(answers, surface, project, root, library)[0]
    except ProviderError:
        return unknown
    try:
        return provider == own or _resolve(provider, surface, root, library)[0] == own
    except ProviderError:
        return False


def project_answers(project, conf=None):
    """None when there are none, or they cannot be read."""
    if not project or not NAME_RE.match(project):
        return None
    try:
        with open(os.path.join(conf or _conf(), "projects", project + ".json")) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def accepted(project, surface, conf=None):
    """A record that is not exactly {by, at, reason} (a hand edit) is no acceptance."""
    models = (project_answers(project, conf) or {}).get("models")
    rec = ((models or {}).get("accept_no_barrier") or {}).get(surface) if isinstance(models, dict) and isinstance(models.get("accept_no_barrier"), dict) else None
    if isinstance(rec, dict) and set(rec) == {"by", "at", "reason"} and all(isinstance(v, str) and v.strip() for v in rec.values()):
        return rec
    return None


def accept_command(provider, surface, project=None):
    return 'qargi provider accept %s --surface %s --no-barrier --project %s --asked "<your words>"' % (provider, surface, project or "PROJECT")


def require_barrier(provider, surface, project=None, root=None, conf=None, library=None):
    """(state, text): yes, partial, accepted, refused (text names the command) or missing. The barrier belongs to the runtime the role runs on, never to the project:
the acceptance was given for the project's own runtime, so it never counts for an extra one (missing) or any other (refused, or missing when an acceptance is recorded)."""
    v = effective(provider, surface, "read_only_barrier", root, library, project=project, conf=conf)
    if v == "yes":
        return "yes", ""
    entry = _entry(provider, root, library)
    doc = _docs(entry).get(surface)
    comp = None
    if doc is not None and project:
        comp = compose(provider, surface, project, root=root, library=library, conf=conf)
        doc = comp["definition"]
    cell = _dict(_dict(doc and doc.get("capabilities")).get("read_only_barrier"))
    if v == "partial":
        return "partial", "%s has only a partial read-only barrier on %s: %s" % (provider, surface, cell.get("note") or "see qargi provider show %s" % provider)
    by = (comp["provenance"] if comp else {}).get("capabilities.read_only_barrier")
    claim = barrier_claim_problem(doc, by=by if by != provider else None) if doc is not None else None
    why = claim or ("not supported" if cell.get("value") == "no" or doc is None else "not verified, so it counts as not supported")
    if surface == "local" and is_extra(provider, project, conf, root, library):
        return "missing", ("the runtime %s has no read-only barrier on %s (%s). A read-only role needs the barrier of its own runtime: the acceptance "
                           "of the project's own runtime does not count for an extra runtime" % (provider, surface, why))
    if accepted(project, surface, conf):
        if not is_primary(provider, surface, project, conf, root, library, unknown=True):   # a project that names no runtime for the surface has none to tell it from
            return "missing", ("the runtime %s has no read-only barrier on %s (%s), and it is not the project's own runtime: the acceptance "
                               "models.accept_no_barrier.%s was given for the project's own runtime and does not count for another" % (provider, surface, why, surface))
        return "accepted", ""
    return "refused", ("the provider %s has no read-only barrier on %s (%s), so a read-only role is refused there.\n"
                       "To run it anyway, on your own responsibility, record that you accept this for the project:\n  %s"
                       % (provider, surface, why, accept_command(provider, surface, project)))


MISSING_BARRIER = 4        # an extra runtime with no read-only barrier; 2 is a project's own runtime without one


def cmd_runtimes(args):
    primary, extra = local_runtimes_of(args[0])
    print("primary " + primary)
    for n in extra:
        print("extra " + n)
    return 0


def cmd_require_barrier(provider, surface, project):
    if surface not in SURFACES:
        raise ProviderError("unknown surface '%s'; one of %s" % (surface, ", ".join(SURFACES)))
    state, text = require_barrier(provider, surface, project)
    if state == "refused":
        print("qargi: " + text, file=sys.stderr)
        return 2
    if state == "missing":                         # lib.sh barrier_guard raises runtime-barrier-missing on this status
        print("qargi: " + text, file=sys.stderr)
        return MISSING_BARRIER
    if state == "partial":
        print("qargi: note: " + text, file=sys.stderr)
    return 0


def cmd_effective(provider, surface, capability, project=None):
    if surface not in SURFACES:
        raise ProviderError("unknown surface '%s'; one of %s" % (surface, ", ".join(SURFACES)))
    if surface not in surfaces_of(provider):
        raise ProviderError("the provider %s does not list the surface %s" % (provider, surface))
    print(effective(provider, surface, capability, project=project))
    return 0


EXTRA_WHY = ("not-sealed", "not-local", "not-command", "is-primary")   # why a runtime cannot be an extra one (the field `why` of runtime-unusable)


def runtime_verdict(project, name, conf=None, root=None, library=None):
    """"ok", or is-primary, not-sealed, not-local or not-command. ProviderError when there is no such runtime."""
    return runtime_problem(name, local_runtimes_of(project, conf, root, library)[0], root, library)


def runtime_problem(name, primary, root=None, library=None):
    """As runtime_verdict(), for a known primary runtime (or None)."""
    if not isinstance(name, str) or not NAME_RE.match(name) or name in NON_PROVIDERS:
        raise ProviderError("no runtime named %s (qargi provider list)" % _show(name))
    e = entry_any(name, root, library)
    if e is None or (_kind(e) != "provider"):
        raise ProviderError("no runtime '%s' (qargi provider list)" % name)
    if name == primary:
        return "is-primary"
    state, _ = seal_state(e)
    if state not in ("shipped", "sealed"):
        return "not-sealed"
    docs = _docs(e)
    if "local" not in docs:
        return "not-local"
    disp = docs["local"].get("dispatch")
    if not isinstance(disp, dict) or disp.get("mode") != "command":
        return "not-command"
    return "ok"


def role_tool_packs(project, conf=None):
    """None for a role whose links cannot be read."""
    import packs_mcp
    conf = conf or _conf()
    roles = (project_answers(project, conf) or {}).get("roles")
    links = []
    try:
        with open(os.path.join(conf, "packs", "links.json")) as f:
            doc = json.load(f)
        links = doc.get("links") if isinstance(doc, dict) and isinstance(doc.get("links"), list) else []
    except (OSError, ValueError):
        links = []
    out = {}
    for role in sorted(roles) if isinstance(roles, dict) else []:
        try:
            eff = packs_mcp.effective(conf, project, role)
        except packs_mcp.McpError:
            out[role] = None
            continue
        row = []
        for entry in eff:
            if not entry.startswith("tool:"):
                continue
            scopes = sorted({x.get("scope") for x in links if isinstance(x, dict) and x.get("pack") == entry and packs_mcp.reaches(x, project, role)} - {None})
            row.append((entry[5:], scopes))
        out[role] = row
    return out


def _first_line(text):
    return text.split("\n")[0]


def _link_lines(doc, runtime):
    """([lines], refusal or None): the verdict a local prepare would give. No content of a source is read."""
    disp = doc.get("dispatch") if isinstance(doc.get("dispatch"), dict) else {}
    home = disp.get("home") if isinstance(disp.get("home"), dict) else None
    links = home.get("link") if home and isinstance(home.get("link"), list) else []
    if not links:
        return ["links: none"], None
    lines = []
    shape = home_problems(home, disp.get("env_pass") if isinstance(disp.get("env_pass"), list) else (), shape=False)
    for ln in links:
        frm = ln.get("from") if isinstance(ln, dict) else None
        to = ln.get("to") if isinstance(ln, dict) else None
        if home_link_problem(frm):
            lines.append("link: %s -> %s: refused: %s" % (_show(frm), _show(to), home_link_problem(frm)))
            continue
        real = _source_real(frm)
        exists = os.path.lexists(os.path.join(os.path.realpath(os.path.expanduser("~")), frm[2:]))
        state = "missing" if not exists or not os.path.exists(real) else "present" if os.path.isfile(real) else "not a regular file"
        one = copy.deepcopy(doc)
        one["dispatch"]["home"]["link"] = [ln]
        forbidden = home_source_forbidden(one, runtime)
        lines.append("%s: %s -> %s (real path %s): %s, %s" % ("copy" if isinstance(ln, dict) and "private" in ln else "link", frm, to, real, state,
                     "not inside ~/.codex" if forbidden is None else "refused: " + _first_line(forbidden)))
    why = ("dispatch.home: " + shape[0]) if shape else home_source_problem(doc, runtime)
    if why is None:
        plain = [ln for ln in links if isinstance(ln, dict) and "private" not in ln]
        if not plain:
            lines.append("every source is a private copy that cannot refresh the real sign-in, so the runs of %s overlap; a run that would outlive the copy's token is refused before it starts" % runtime)
        else:
            lines.append("runs that share a link source run one at a time, so a build and a review on %s queue" % runtime)
    return lines, why


def runtime_plan(project, name, verb, conf=None, root=None, library=None):
    """{verdict, lines, refusal, nothing, new, needs_phrase, phrase}: the token is made over lines; refusal is a message (exit 2, no token); new is the answer as it would become."""
    conf = conf or _conf()
    answers = _stored_answers(project, conf)
    cur = extra_runtimes_of(answers)
    out = {"verdict": "ok", "lines": [], "refusal": None, "nothing": None, "new": None, "needs_phrase": False, "phrase": READS_PHRASE}
    if verb == "disable":
        if name not in cur:
            out["nothing"] = "nothing to do: %s is not enabled for %s" % (name, project)
            return out
        out["new"] = [x for x in cur if x != name]
        users = sorted(p for p, pf in (answers.get("profiles") or {}).items() if isinstance(pf, dict) and pf.get("runtime") == name) if isinstance(answers.get("profiles"), dict) else []
        out["lines"] = ["disable runtime %s for project %s (models.extra_runtimes.local)" % (name, project),
                        "runs prepared for it are refused when they start (the project no longer runs on it); finished runs are verified, reviewed, applied and cleaned as before",
                        "effect: models.extra_runtimes.local of project %s becomes %s" % (project, json.dumps(out["new"]))]
        if users:
            out["refusal"] = "profile%s %s of project %s name%s the runtime %s: unset profiles.NAME.runtime first (qargi project unset %s profiles.%s.runtime)" % (
                "s" if len(users) > 1 else "", ", ".join(users), project, "" if len(users) > 1 else "s", name, project, users[0])
        elif run_options_of(answers).get(name):       # an option is the owner's approval for this runtime, and a runtime that is not enabled has none
            out["refusal"] = "project %s has run options enabled for the runtime %s (%s): disable them first (qargi provider disable %s --runtime %s --option %s)" % (
                project, name, ", ".join(run_options_of(answers)[name]), project, name, run_options_of(answers)[name][0])
        return out
    if name in cur:
        out["nothing"] = "nothing to do: %s is enabled for %s already" % (name, project)
        if reads_ack_state(project, name, conf, root, library) == "missing":
            out["nothing"] += "; its read exposure is not acknowledged yet: " + reads_ack_command(name, project)
        return out
    out["verdict"] = runtime_verdict(project, name, conf, root, library)
    if out["verdict"] != "ok":
        return out
    e = entry_any(name, root, library)
    doc = composed(name, "local", project, root, library, conf)
    out["new"] = cur + [name]
    disp = doc.get("dispatch") if isinstance(doc.get("dispatch"), dict) else {}
    seal = seal_state(e)[0]
    lines = ["enable runtime %s for project %s (models.extra_runtimes.local)" % (name, project),
             "runtime: %s (%s%s), mode command, serves the local surface" % (name, e["origin"], ", sealed" if seal == "sealed" else "")]
    argv = disp.get("argv")
    exe = argv[0] if isinstance(argv, list) and argv and isinstance(argv[0], str) else None
    if exe:
        import shutil
        found = shutil.which(exe)
        lines.append("executable: %s -> %s" % (exe, found) if found else "executable: %s (not found on PATH now)" % exe)
    link_lines, out["refusal"] = _link_lines(doc, name)
    lines += link_lines
    v = effective(name, "local", "read_only_barrier", root, library, project=project, conf=conf)
    cell = _dict(_dict(doc.get("capabilities")).get("read_only_barrier"))
    lines.append("read-only barrier: %s%s%s" % (v, " (verified %s)" % cell["verified_on"] if cell.get("verified_on") else "", ": %s" % cell["note"] if cell.get("note") else ""))
    if v == "no":
        lines.append("read-only roles (review) on %s are refused: it has no read-only barrier, and the acceptance of the project's own runtime does not count for it" % name)
    else:
        lines.append("read-only roles (review) on %s run under the %s barrier: no `provider accept` is asked and none counts" % (name, "partial" if v == "partial" else "read-only"))
        lines.append("a read-only member on %s reads and reports and runs nothing that writes (no build, no test that writes a cache, no patch applied): "
                     "put the diff and the test output on disk first" % name)
    unverified = [c for c in ("per_dispatch_model_override", "per_dispatch_effort_override") if cap(name, "local", c, root, library, project=project, conf=conf) != "yes"]
    lines.append("model and effort of a run on %s are requested, not confirmed: %s" % (name, "the override claims are unverified (%s)" % ", ".join(unverified)
                 if unverified else "an override that is verified still does not report the model that answered"))
    warn = reads_warning(name, doc)
    if warn:
        out["needs_phrase"] = True
        lines.append("reads: " + warn)
        lines.append("the owner's approval words must contain: \"%s\"" % READS_PHRASE)
        lines.append("applied, it also records the owner's acknowledgement of this exposure: models.reads_ack.local.%s of project %s = {by, at}" % (name, project))
    else:
        lines.append("reads: confined, as the definition of %s claims (qargi has not verified it)" % name)
    packs = role_tool_packs(project, conf)
    for role, row in packs.items():
        lines.append("tool packs of role %s: %s" % (role, "none" if row == [] else "unreadable (qargi tool effective %s %s)" % (project, role) if row is None
                                                      else ", ".join("%s (%s)" % (p, "/".join(s) or "?") for p, s in row)))
    lines.append("the MCP servers of tool packs run outside the sandbox; the list is read now, and a pack linked later is not approved again")
    hp = disp.get("hidden_paths") if isinstance(disp.get("hidden_paths"), dict) else None
    if hp:
        lines.append("hidden paths: %s (%s)" % (", ".join(hp.get("prefixes") or []), hp.get("note", "")))
    lines.append("not available to a member on %s: a qargi guard hook (the barrier of its definition holds it), managed member skills, pack renders" % name)
    lines.append("effect: models.extra_runtimes.local of project %s becomes %s" % (project, json.dumps(out["new"])))
    out["lines"] = lines
    return out


def _option_effective_runtime(profile_entry, own):
    rt = profile_entry.get("runtime") if isinstance(profile_entry, dict) else None
    return rt if isinstance(rt, str) and rt else own


def option_plan(project, name, option, verb, conf=None, root=None, library=None):
    """As runtime_plan, with not_enabled (NAME is no runtime of the project: the shell refuses) and digests, that of each enabled option's declaration, which the approval binds."""
    conf = conf or _conf()
    answers = _stored_answers(project, conf)
    out = {"not_enabled": False, "lines": [], "refusal": None, "nothing": None, "new": None, "digests": None, "needs_phrase": False, "phrase": None}
    primary, extra = runtimes_from(answers, project, root, library)
    if name not in [primary] + extra:
        out["not_enabled"] = True
        return out
    cur = run_options_of(answers).get(name, [])
    held = run_option_digests_of(answers).get(name, {})
    doc = composed(name, "local", project, root, library, conf)
    declared = declared_options(doc)
    if verb == "disable":
        if option not in cur:
            out["nothing"] = "nothing to do: the option %s of %s is not enabled for %s" % (option, name, project)
            return out
        out["new"] = [x for x in cur if x != option]
        out["digests"] = {k: v for k, v in held.items() if k in out["new"]}
        profiles = answers.get("profiles") if isinstance(answers.get("profiles"), dict) else {}
        users = sorted(p for p, pf in profiles.items() if isinstance(pf, dict) and option in profile_options_of(answers, p) and _option_effective_runtime(pf, primary) == name)
        out["lines"] = ["disable run option %s of runtime %s for project %s (models.run_options.local.%s)" % (option, name, project, name),
                        "runs prepared with it are refused when they start (runtime-drift: prepare again); finished runs are verified, reviewed, applied and cleaned as before",
                        "effect: models.run_options.local.%s of project %s becomes %s" % (name, project, json.dumps(out["new"]))]
        if users:
            out["refusal"] = "profile%s %s of project %s select%s the option %s: take it out of profiles.NAME.options first (qargi project set %s profiles.%s.options '[]')" % (
                "s" if len(users) > 1 else "", ", ".join(users), project, "" if len(users) > 1 else "s", option, project, users[0])
        return out
    if option in cur:
        out["nothing"] = "nothing to do: the option %s of %s is enabled for %s already" % (option, name, project)
        return out
    if option not in declared:
        out["refusal"] = "the definition of %s declares %s (dispatch.run_config.options: %s); an option that is not declared does not exist (qargi provider show %s)" % (
            name, "no option named %s" % option, ", ".join(sorted(declared)) or "none", name)
        return out
    bad = run_config_problems(_dict(doc.get("dispatch")), _dict(doc.get("resources")))     # a definition that provider check refuses has no plan: its option may lack a key or a phrase
    if bad:
        out["refusal"] = "the definition of %s is not valid, so no plan is made for its option %s: %s (qargi provider check %s)" % (name, option, bad[0], name)
        return out
    o = declared[option]
    out["new"] = cur + [option]
    digest = option_digest(o)
    out["digests"] = dict({k: v for k, v in held.items() if k in cur}, **{option: digest})
    out["needs_phrase"], out["phrase"] = True, o["phrase"]
    fmt = (_dict(_dict(doc.get("resources")).get("mcp")).get("format")) or "json"
    try:
        import packs_render
        added = packs_render.toml_dumps(o["set"]).decode("utf-8").rstrip("\n") if fmt == "toml" else json.dumps(o["set"], indent=2, sort_keys=True)
    except Exception as e:          # a value the file's writer does not write
        added = "(not shown: %s)" % e
    rc = _dict(_dict(doc.get("dispatch")).get("run_config"))
    where = "%s of the run home" % rc.get("file") if rc.get("in") == "home" else "RUN/config/%s" % rc.get("file")
    lines = ["enable run option %s of runtime %s for project %s (models.run_options.local.%s)" % (option, name, project, name),
             "runtime: %s, enabled for the project (%s)" % (name, "its own" if name == primary else "an extra runtime"),
             "it adds to the run's %s, over the baseline of the definition (the settings it flips, in that file's format):" % where]
    lines += ["    " + ln for ln in added.splitlines()]
    if "read-only" in o["classes"]:
        lines.append("for read-only and write runs: %s; a read-only run whose profile selects it gets it too, outside its read-only barrier, and its prepare "
                     "writes an audit line (local:read-only-option) and puts the phrase in the run's task block" % ", ".join(o["classes"]))
    else:
        lines.append("for write runs only: %s; a read-only run never gets it" % ", ".join(o["classes"]))
    if o["outside_sandbox"]:
        lines.append("outside the sandbox: the tool this opens runs outside the sandbox of %s, so what the sandbox denies a member's shell (the network among it) does not hold it" % name)
    lines.append("spend: %s" % {"yes": "it spends on the members' sign-in", "unknown": "it may spend on the members' sign-in", "no": "it does not spend"}[o["spends"]]
                 + ("; qargi does not measure that (cost_report is tokens only)" if o["spends"] != "no" else ""))
    lines.append("writes: %s" % o["writes"])
    if o.get("note"):
        lines.append("note: %s" % o["note"])
    warn = reads_warning(name, doc)
    if warn:
        lines.append("reads: " + warn)
    if o.get("verified_on"):
        lines.append("verified: %s (%s)" % (o["verified_on"], o.get("source") or "no source"))
    else:
        lines.append("verified: no (verified_on is null): %s" % (o.get("source") or "no source"))
    profiles = answers.get("profiles") if isinstance(answers.get("profiles"), dict) else {}
    try:
        with open(os.path.join(HERE, "model-defaults.json"), encoding="utf-8") as f:
            md = json.load(f)
    except (OSError, ValueError):
        md = {"bases": {}, "profiles": {}}
    cand = sorted(p for p, pf in profiles.items() if isinstance(pf, dict) and _option_effective_runtime(pf, primary) == name
                  and md["bases"].get(pf.get("base") or (md["profiles"].get(p) or {}).get("base"), {}).get("class") in o["classes"])
    lines.append("profiles that could select it now: %s; a profile of base %s selects it with profiles.NAME.options (qargi project set %s profiles.NAME.options '[\"%s\"]'), "
                 "and only a run of that profile gets it" % (", ".join(cand) if cand else "none yet", "worker or reviewer" if "read-only" in o["classes"] else "worker", project, option))
    lines.append("the owner's approval words must contain: \"%s\"" % o["phrase"])
    lines.append("the approval binds this declaration (digest %s, kept at models.run_options.declared.%s.%s): a definition that changes the option afterwards is refused when a run is prepared, until it is approved again"
                 % (digest[:16], name, option))
    lines.append("effect: models.run_options.local.%s of project %s becomes %s" % (name, project, json.dumps(out["new"])))
    out["lines"] = lines
    return out


def cmd_option_info(args):
    if len(args) != 4 or args[3] not in ("enable", "disable") or not OPTION_NAME.match(args[2]):
        raise Unsupported("usage: provider.py option-info PROJECT NAME OPTION enable|disable")
    sys.stdout.write(json.dumps(option_plan(args[0], args[1], args[2], args[3])) + "\n")
    return 0


def cmd_runtime_info(args):
    if len(args) != 3 or args[2] not in ("enable", "disable"):
        raise Unsupported("usage: provider.py runtime-info PROJECT NAME enable|disable")
    sys.stdout.write(json.dumps(runtime_plan(args[0], args[1], args[2])) + "\n")
    return 0


def _count(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def _state(findings):
    f = sum(1 for lvl, _ in findings if lvl == "fail")
    w = sum(1 for lvl, _ in findings if lvl == "warn")
    return _count(f, "failure") if f else (_count(w, "warning") if w else "clean")


def findings_of(name, root=None, library=None):
    """(entry, document, findings), with what it points at (its catalog) and why it cannot be read at all."""
    e = _entry(name, root, library)
    raw = _read(e)
    findings = validate2(raw, name)
    if raw.get("kind") == "provider" and barrier_claim_problem(raw):
        findings.append(("fail", barrier_claim_problem(raw)))
    if raw.get("kind") == "provider" and isinstance(raw.get("models"), dict) and "catalog" in raw["models"]:
        try:
            catalog(raw["models"]["catalog"], root, library)
        except Clash:
            raise
        except ProviderError as ex:
            findings.append(("fail", "models.catalog: %s" % ex))
    try:
        _docs(e)
    except ProviderError as ex:
        findings.append(("fail", str(ex)))
    if raw.get("kind") == "provider":
        findings += [("fail", m) for m in addenda_problems(raw, e["dir"])]
    return e, raw, findings


def _library_module():
    """None when this file is run without its neighbours."""
    sys.path.insert(0, HERE)
    sys.modules.setdefault("provider", sys.modules[__name__])      # the module the library imports is this one, also when this file is the script
    try:
        from conformance import library
    except ImportError:
        return None
    return library


def cmd_list():
    for n in names():
        try:
            e, raw, findings = findings_of(n)
        except ProviderError as ex:
            print("%-12s %-12s %s" % (n, "-", "1 failure (%s)" % ex))
            continue
        surfaces = [raw["surface"]] if raw.get("surface") in SURFACES else []
        sealed = seal_state(e)[0]
        note = "  (library%s)" % (", unsealed" if sealed == "unsealed" else ", changed since sealed" if sealed == "drift" else ", not sealed: no record" if sealed == "unrecorded" else "") if e["origin"] == "library" else ""
        print("%-12s %-12s %s%s" % (n, ",".join(surfaces) or "-", _state(findings), note))
    lib = _library_module()
    if lib:
        lib.list_other_kinds()
    return 0


def _backing(name, surface, c, cell):
    if cell.get("value") == "no":
        return "-"
    if origin(name) == "shipped":
        return "verified %s" % cell["verified_on"] if cell.get("verified_on") else "not verified, counts as no"
    rec = verification(name).get(c)
    if cap(name, surface, c) == "unverified":
        return "no record, counts as no" if not isinstance(rec, dict) else "record is stale, counts as no"
    return "verified by %s" % rec["by"]


def _backing_comp(name, surface, c, cell, comp, project):
    """An extension's capability by the record of THAT extension."""
    pack = comp["provenance"].get("capabilities." + c, name)
    if pack == name:
        return _backing(name, surface, c, cell)
    if cell.get("value") == "no":
        return "-"
    return extension_backing(pack, c, cell, name, surface)


def _print_extensions(comp, project):
    print("extensions of project %s" % project)
    for x in comp["extensions"]:
        prov = sorted(k for k, v in comp["provenance"].items() if v == x)
        print("  %-14s applied (adds %s)" % (x, ", ".join(prov) or "nothing"))
    for i in comp["ignored"]:
        print("  %-14s ignored: %s" % (i["extension"], i["why"]))
    if not comp["extensions"] and not comp["ignored"]:
        print("  none enabled")


# The client's version against the pin is shown, never enforced: a run goes on whatever it says. The gate of a proof run is its own (lib/run_evidence.py).
CLIENT_PROBE_SECS = 5       # seconds


def client_pin(doc):
    """None without a pin, or with a version command that could not ask it."""
    disp = _dict(_dict(doc).get("dispatch"))
    pin = _dict(disp.get("qualify")).get("client_version")
    if disp.get("version_argv") is None or version_argv_problems(disp) or not isinstance(pin, str) or not QUALIFIED_VERSION.match(pin):
        return None
    return pin


def version_matches(pin, line):
    """True, False (another version), or None when the line is not NAME VERSION or there is no pin."""
    if not isinstance(pin, str) or not isinstance(line, str):
        return None
    words = line.split()
    if len(words) < 2 or not QUALIFIED_VERSION.match(words[1]):
        return None
    return words[1] == pin


def kept_line(line):
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import attempts
    return attempts.stream_text(line)


def client_launch(name, exe, project=None):
    """(record, state, why): record {program, prefix}, or None with state not-found or unresolved. With a project, the program its runs start, resolved as local run does.
A pin that cannot be read, or whose files are not the approved ones, is unresolved, never a PATH fallback."""
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import codex_version
    import runtime_exec as RX
    if not isinstance(exe, str) or not exe:
        return None, "unresolved", "dispatch.argv[0] is not a command"
    if project is None:
        rec = codex_version.launch(exe)
        return (rec, None, None) if rec else (None, "not-found", "%s is not on PATH" % exe)
    if "/" in exe:
        base = os.path.realpath(os.path.join(PROVIDERS, name))
        path = os.path.realpath(os.path.join(base, exe))
        if not path.startswith(base + os.sep) or not os.path.isfile(path) or not os.access(path, os.X_OK):
            return None, "unresolved", "dispatch.argv[0] '%s' is not an executable inside lib/providers/%s/" % (exe, name)
        return {"program": path, "prefix": []}, None, None
    try:
        rec = RX.resolve(exe, runtime_exec_record(project, name), runtime=name)
    except Refused as e:
        return None, "unresolved", str(e)
    except RX.RuntimeExecError as e:
        if e.code == RX.UNRESOLVED and not e.fields.get("passed"):
            return None, "not-found", "%s is not on PATH" % exe
        return None, "unresolved", "%s; a run of project %s refuses to start it" % (e.message(), project)
    except OSError as e:
        return None, "unresolved", "%s cannot be read on PATH (%s)" % (exe, e.strerror or e.__class__.__name__)
    return rec, None, None


def client_qualification(name, surface="local", root=None, library=None, project=None):
    """None without a pin. state: same, differs, form-unknown, not-found, unresolved, no-answer or not-asked. Only a shipped runtime is asked: the command of a library one
runs only at dispatch."""
    e = _entry(name, root, library)
    doc = definition(name, surface, root, library)
    pin = client_pin(doc)
    if pin is None:
        return None
    q = {"runtime": name, "origin": e["origin"], "pin": pin, "line": None, "version": None, "path": None, "prefix": [], "matches": None,
         "state": "not-asked", "why": None}
    if e["origin"] != "shipped":
        return q
    import subprocess
    import codex_version
    disp = doc["dispatch"]
    rec, state, why = client_launch(name, disp["argv"][0], project)
    if rec is None:
        return dict(q, state=state, why=why)
    q["path"], q["prefix"] = rec["program"], list(rec["prefix"])
    try:
        code, line = codex_version.query(rec["program"], [*rec["prefix"], *disp["version_argv"]], timeout=CLIENT_PROBE_SECS)
    except subprocess.TimeoutExpired:
        return dict(q, state="no-answer", why="no version after %d seconds" % CLIENT_PROBE_SECS)
    except (OSError, subprocess.SubprocessError, UnicodeError) as x:
        return dict(q, state="no-answer", why="could not start: %s" % (getattr(x, "strerror", None) or x.__class__.__name__))
    if code != 0:
        return dict(q, state="no-answer", why="exited with status %d" % code)
    q["line"] = kept_line(line)
    q["matches"] = version_matches(pin, q["line"])
    if q["matches"] is None:
        return dict(q, state="form-unknown")
    return dict(q, version=q["line"].split()[1], state="same" if q["matches"] else "differs")


def client_row(q):
    """(status, detail, fix): ok, warn (differs) or unknown."""
    pin, where = q["pin"], "dispatch.qualify.client_version"
    who = " ".join(vis(w) for w in [q["path"], *q.get("prefix", [])]) if q["path"] else None
    if q["state"] == "same":
        return "ok", "%s: %s is the qualified version (%s)" % (q["runtime"], q["line"], where), []
    if q["state"] == "differs":
        return ("warn", "%s: %s prints %s; qualified is %s (%s); a run goes on and records both" % (q["runtime"], who, q["line"], pin, where),
                ["fix: run the qualified client %s, or qualify this version and change %s" % (pin, where)])
    if q["state"] == "form-unknown":
        return "unknown", "%s: %s; qualified is %s" % (q["runtime"], "the version line '%s' is not NAME VERSION" % q["line"] if q["line"]
                                                      else "%s prints no version line of 1 to 80 printable ASCII characters" % who, pin), []
    if q["state"] in ("not-found", "unresolved"):
        return "unknown", "%s: %s; qualified is %s" % (q["runtime"], vis(q["why"]), pin), []
    if q["state"] == "no-answer":
        return "unknown", "%s: %s did not print its version (%s); qualified is %s" % (q["runtime"], who, q["why"], pin), []
    return ("unknown", "%s (%s): not asked; a %s runtime's command runs only at dispatch, where the run records its version; qualified is %s"
            % (q["runtime"], q["origin"], q["origin"], pin), [])


def _show2(name, e, doc, project=None):
    s = doc["surface"]
    comp = compose(name, s, project) if project else None
    if comp:
        doc = comp["definition"]
    m = _resolve_models(doc)
    print("%s  (%s, %s%s)" % (name, s, e["origin"], "; family %s" % doc["family"] if doc.get("family") else ""))
    if doc.get("description"):
        print(doc["description"])
    if m["catalog"]:
        print("models: catalog %s (%s), passes the %s" % (m["catalog"], catalog(m["catalog"])["version"], m["use"]))
    elif len({json.dumps(r, sort_keys=True) for r in m["tiers"].values()}) == 1:
        print("models: single model %s for every tier" % m["tiers"]["fast"]["model"])
    print("model pattern: %s" % m["pattern"])
    print("tiers")
    for t in TIERS:
        r = m["tiers"][t]
        print("  %-9s %-22s alias %-8s %s" % (t, r["model"], r["alias"] or "-", "verified %s" % r["verified_on"] if r.get("verified_on") else "verified: no"))
    print("effort")
    if all(v is None for v in m["effort"].values()):
        print("  no control")
    else:
        for k, v in m["effort"].items():
            print("  %-7s %s" % (k, v if v is not None else "- (no control)"))
    print("capabilities" + (" (composed for project %s; [pack] provided it)" % project if comp and (comp["extensions"] or comp["ignored"]) else ""))
    for c in capabilities2():
        cl = _dict(doc.get("capabilities")).get(c)
        if isinstance(cl, dict) and comp and (comp["extensions"] or comp["ignored"]):
            print("  %-34s %-8s %-30s %-12s %s" % (c, cl.get("value"), _backing_comp(name, s, c, cl, comp, project), "[%s]" % comp["provenance"].get("capabilities." + c, name), cl.get("note", "")))
        elif isinstance(cl, dict):
            print("  %-34s %-8s %-30s %s" % (c, cl.get("value"), _backing(name, s, c, cl), cl.get("note", "")))
    if comp and (comp["extensions"] or comp["ignored"]):
        _print_extensions(comp, project)
    if e["origin"] == "shipped" and client_pin(doc) is not None:   # only a differing version is printed
        q = client_qualification(name, s, project=project)
        if q and q["state"] == "differs":
            status, detail, fix = client_row(q)
            print("%s  client-version: %s" % (status, detail))
            for f in fix:
                print("    " + f)
    return 0


def cmd_show(name, as_json, project=None):
    e, d, findings = findings_of(name)
    if any(lvl == "fail" for lvl, _ in findings):
        print("qargi: provider '%s' breaks the schema (qargi provider check %s)" % (name, name), file=sys.stderr)
        return 1
    if as_json and project:
        print(json.dumps(dict(compose(name, d["surface"], project), project=project), indent=2))
        return 0
    if as_json:
        print(json.dumps(d, indent=2))
        return 0
    return _show2(name, e, next(iter(_docs(e).values())), project)


def adapter_problem(d, directory):
    """The reason, or None."""
    ad = d.get("adapter")
    if not isinstance(ad, str) or os.path.isabs(ad) or ".." in ad.split("/"):
        return None                               # no adapter, or a path validate2() already refused
    path = os.path.join(directory, ad)
    if not os.path.isfile(path):
        return "adapter: %s does not exist" % ad
    if not os.access(path, os.X_OK):
        return "adapter: %s is not executable" % ad
    return None


ADDENDUM_MAX = 16384
# no contract text may hold these (tab and newline aside): controls, format characters (tags, zero-width, bidi), private-use, surrogate, unassigned, separators
_ADDENDUM_BAD_CATEGORIES = frozenset(("Cc", "Cf", "Co", "Cs", "Cn", "Zl", "Zp"))


def _addendum_has_bad_character(text):
    return any(unicodedata.category(ch) in _ADDENDUM_BAD_CATEGORIES for ch in text if ch not in "\t\n")


def _read_addendum(directory, rel):
    """ProviderError unless it is a file that stays inside the directory (a link out of it is refused), UTF-8 text without such characters, at most ADDENDUM_MAX bytes."""
    path = os.path.join(directory, rel)
    if not os.path.lexists(path):
        raise ProviderError("contract_addenda: %s does not exist" % rel)
    real, base = os.path.realpath(path), os.path.realpath(directory)
    if not real.startswith(base + os.sep):
        raise ProviderError("contract_addenda: %s leaves the definition's directory" % rel)
    if not os.path.isfile(real):
        raise ProviderError("contract_addenda: %s is not a file" % rel)
    try:
        with open(real, "rb") as f:
            raw = f.read(ADDENDUM_MAX + 1)
    except OSError as ex:
        raise ProviderError("contract_addenda: %s cannot be read (%s)" % (rel, ex.strerror)) from ex
    if len(raw) > ADDENDUM_MAX:
        raise ProviderError("contract_addenda: %s is longer than %d bytes" % (rel, ADDENDUM_MAX))
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = None
    if text is None or _addendum_has_bad_character(text):
        raise ProviderError("contract_addenda: %s is not text (UTF-8 with no control, format, private-use or unassigned characters)" % rel)
    return text


def _addenda_names(doc):
    res = doc.get("resources") if isinstance(doc.get("resources"), dict) else {}
    names = res.get("contract_addenda")
    if names is None:
        return []
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names) or len(set(names)) != len(names):
        raise ProviderError("resources.contract_addenda: an array of distinct file names")
    for i, n in enumerate(names):
        if not _plain_relative(n):
            raise ProviderError("resources.contract_addenda[%d]: '%s' is not a file inside the definition's directory" % (i, n))
    return names


def addenda_problems(doc, directory):
    """The same refusals as contract_addenda(), as messages."""
    try:
        names = _addenda_names(doc)
    except ProviderError:
        return []                                  # the shape is validate2()'s to report
    bad = []
    for n in names:
        try:
            _read_addendum(directory, n)
        except ProviderError as ex:
            bad.append(str(ex))
    return bad


def contract_addenda(name, surface, root=None, library=None):
    """In the order the definition lists them. ProviderError for one that cannot be used; Drift for a library pack that is not what was sealed, also when it changed during the read."""
    e = _entry(name, root, library)
    doc = _docs(e).get(surface)
    if doc is None:
        raise ProviderError("the provider %s does not list the surface %s" % (name, surface))
    texts = [_read_addendum(e["dir"], n) for n in _addenda_names(doc)]
    if texts and e["origin"] == "library":
        state, why = seal_state(e)
        if state != "sealed":
            raise Drift("pack '%s' %s while it was read; its contract addenda are not used" % (name, why or state))
    return texts


def cmd_addenda(args):
    if len(args) != 2 or args[1] not in SURFACES:
        print("usage: qargi provider addenda NAME local|cloud", file=sys.stderr)
        return 2
    sys.stdout.write("".join(contract_addenda(args[0], args[1])))
    return 0


def cmd_hidden_paths(args):
    """hidden-paths NAME SURFACE CLASS RUN TMP [TMP2] [--project P]: exit 2 with the refusal when the sandbox would hide a path the member works with, or a sign-in cannot be used;
else 0, silent; but where `hides` answers for TMP with a prefix, that is printed and TMP2 is asked for. local prepare asks before it makes anything, so the paths need not exist yet."""
    project = other = None
    if len(args) in (7, 8) and args[-2] == "--project":
        project, args = args[-1], args[:-2]
    if len(args) == 6:
        other, args = args[5], args[:5]
    if len(args) != 5 or args[1] not in SURFACES or args[2] not in MEMBER_NEEDS:
        print("usage: qargi provider hidden-paths NAME local|cloud read-only|write RUN TMP [TMP2] [--project P]", file=sys.stderr)
        return 2
    name, surface, cls, run, tmp = args
    doc = compose(name, surface, project)["definition"]
    disp = doc.get("dispatch")
    hit = hidden_prefix_of(disp, tmp) if other else None
    if hit is not None:
        print(hit)
        tmp = other
    hits = hidden_run_paths(disp, cls, {"clone": os.path.join(run, "clone"), "contract": os.path.join(run, "contract"), "git": os.path.join(run, "git"),
                                        "out": os.path.join(run, "out"), "tmp": tmp})
    if hits:
        print("qargi: " + hidden_message(name, cls, hits, disp), file=sys.stderr)
        return 2
    why = home_source_problem(doc, name) if surface == "local" and not home_problems((disp or {}).get("home") if isinstance(disp, dict) else None) else None
    if why:                                              # refused here too, before anything is made
        print("qargi: " + why, file=sys.stderr)
        return 2
    return 0


def cmd_hides(args):
    """hides NAME SURFACE PATH [--project P]: the prefix that hides PATH from a member's commands, or nothing; exit 0 either way, so another exit is an error."""
    project = None
    if len(args) == 5 and args[3] == "--project":
        project, args = args[4], args[:3]
    if len(args) != 3 or args[1] not in SURFACES:
        print("usage: qargi provider hides NAME local|cloud PATH [--project P]", file=sys.stderr)
        return 2
    name, surface, path = args
    hit = hidden_prefix_of(compose(name, surface, project)["definition"].get("dispatch"), path)
    if hit is not None:
        print(hit)
    return 0


def adapter_exec(name, surface, verb, root=None, library=None):
    """(path, cleanup): a library pack's adapter is a private copy that discard_exec_copy(cleanup) removes; None for a shipped one. Unsupported without the adapter or the VERB."""
    e = _entry(name, root, library)
    doc = _docs(e).get(surface)
    if doc is None:
        raise ProviderError("the provider %s does not list the surface %s" % (name, surface))
    ad = doc.get("adapter")
    if not isinstance(ad, str) or not ad:
        raise Unsupported("provider %s has no adapter on the %s surface: it cannot %s" % (name, surface, verb))
    verbs = doc.get("adapter_verbs")
    if isinstance(verbs, list) and verb not in verbs:
        raise Unsupported("the adapter of provider %s does not serve %s" % (name, verb))
    if os.path.isabs(ad) or os.path.normpath(ad) != ad or ad.startswith(".."):
        raise ProviderError("the adapter of provider %s, '%s', is not a path inside the definition's directory" % (name, ad))
    if e["origin"] == "library":
        directory, path = exec_copy(name, ad, root, library)
        return path, directory
    path = os.path.join(e["dir"], ad)
    if not os.path.isfile(path) or not os.access(path, os.X_OK) or not os.path.realpath(path).startswith(os.path.realpath(e["dir"]) + os.sep):
        raise Unsupported("the adapter of provider %s, %s, is missing or not an executable inside the tool" % (name, ad))
    return path, None


def adapter_env(name, surface, home, root=None, library=None):
    """pack_env() plus the names of dispatch.env_pass that env_pass_problem allows."""
    env = pack_env(home, home)
    doc = _docs(_entry(name, root, library)).get(surface) or {}
    disp = doc.get("dispatch") if isinstance(doc.get("dispatch"), dict) else {}
    for n in disp.get("env_pass") if isinstance(disp.get("env_pass"), list) else []:
        if isinstance(n, str) and n in os.environ and env_pass_problem(n) is None and n not in env:
            env[n] = os.environ[n]
    return env


def run_adapter(name, surface, verb, data, root=None, library=None, env=None):
    """(exit status, stdout, stderr). Never the caller's environment; `env` replaces adapter_env(). The errors of adapter_exec() are raised."""
    import shutil
    import subprocess
    import tempfile
    path, cleanup = adapter_exec(name, surface, verb, root, library)
    home = tempfile.mkdtemp(prefix="qargi-adapter.")
    try:
        r = subprocess.run([path, verb], input=data, capture_output=True, text=True,
                           env=env if env is not None else adapter_env(name, surface, home, root, library))
        return r.returncode, r.stdout, r.stderr
    finally:
        shutil.rmtree(home, ignore_errors=True)
        if cleanup:
            discard_exec_copy(cleanup)


def cmd_adapter(args):
    """adapter-run NAME SURFACE VERB [--check]: the exit status is the adapter's; --check runs nothing and exits 3 with the reason when it could not run (2 for a pack that is not sealed)."""
    check = "--check" in args
    pos = [a for a in args if a != "--check"]
    if len(pos) != 3 or pos[1] not in SURFACES:
        print("usage: qargi provider adapter-run NAME local|cloud VERB [--check]", file=sys.stderr)
        return 2
    name, surface, verb = pos
    if check:
        path, cleanup = adapter_exec(name, surface, verb)
        if cleanup:
            discard_exec_copy(cleanup)
        return 0
    data = sys.stdin.read()
    rc, out, err = run_adapter(name, surface, verb, data)
    sys.stdout.write(out)
    sys.stderr.write(err)
    return rc


def cmd_model(args):
    if len(args) != 3 or args[1] not in SURFACES or args[2] not in TIERS:
        print("usage: qargi provider model NAME local|cloud %s" % "|".join(TIERS), file=sys.stderr)
        return 2
    print(models_of(args[0], args[1])["tiers"][args[2]]["model"])
    return 0


def _project_in_effect():
    """The rule of lib/help.py."""
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    try:
        import help as H
        return H.infer_project()
    except Exception:
        return None


def _enabled_runtime(project, runtime, why=None, conf=None, root=None, library=None):
    """The project's own runtime or an extra one; Refused otherwise. why: what asked for it, when that is not on the command line."""
    if not isinstance(runtime, str) or not NAME_RE.match(runtime) or runtime in NON_PROVIDERS:
        raise Refused("%s is not a runtime name%s" % (_show(runtime), "; " + why if why else ""))
    primary, extra = local_runtimes_of(project, conf, root, library)
    if runtime != primary and runtime not in extra:
        raise Refused("the runtime %s is not enabled for project %s: its runtimes are %s (qargi provider enable %s --runtime %s)%s"
                      % (runtime, project, ", ".join([primary] + extra), project, runtime, "; " + why if why else ""))
    return runtime


def _notes_doc(project, conf=None, root=None, library=None, surface="local", runtime=None):
    """(runtime, definition), composed; with a runtime, that enabled one of the local surface."""
    answers = _stored_answers(project, conf)
    if runtime is not None:
        if surface != "local":
            raise Refused("a runtime is named for the %s surface: the runtimes a project enables serve the local surface" % surface)
        _enabled_runtime(project, runtime, None, conf, root, library)
    else:
        runtime, _ = resolve_project(answers, surface, project, root, library)
    return runtime, composed(runtime, surface, project, root, library, conf)


def notes_of(project, conf=None, root=None, library=None, surface="local", runtime=None):
    """(runtime, {topic: text}). NoProvider when the project names none, Refused for a runtime it has not enabled."""
    runtime, doc = _notes_doc(project, conf, root, library, surface, runtime)
    notes = doc.get("notes")
    return runtime, notes if isinstance(notes, dict) else {}


def member_notes_of(project, conf=None, root=None, library=None, surface="local", runtime=None):
    """(runtime, {topic: text} about its members, [topics about a lead session on it], in_session): only a lead on that runtime can start its members when in_session."""
    runtime, doc = _notes_doc(project, conf, root, library, surface, runtime)
    notes = doc.get("notes") if isinstance(doc.get("notes"), dict) else {}
    marked = lead_topics(doc)
    disp = doc.get("dispatch")
    return runtime, {t: x for t, x in notes.items() if t not in marked}, sorted(marked), isinstance(disp, dict) and disp.get("mode") == "in-session"


def _local_runtimes(root=None, library=None):
    """Those that can be used as they stand: what a lead runtime can be."""
    out = []
    for n in names(root, library):
        try:
            e = _pick(n, "provider", root, library)
            if e is not None and "local" in _docs(e):
                out.append(n)
        except ProviderError:
            pass
    return out


def lead_notes_of(name, root=None, library=None):
    """The notes about the lead's own session. NAME is a runtime, never a family; anything else is Unsupported (exit 3), and no other runtime answers in its place."""
    def others():
        return "; the local runtimes: %s" % (", ".join(_local_runtimes(root, library)) or "none")
    if not isinstance(name, str) or not NAME_RE.match(name) or name in NON_PROVIDERS:
        raise Unsupported("unsupported lead runtime %s: it is not a runtime name%s" % (_show(name), others()))
    try:
        e = _pick(name, "provider", root, library)
        docs = _docs(e) if e is not None else None
    except ProviderError as ex:
        raise Unsupported("unsupported lead runtime '%s': it cannot be used as it stands: %s" % (name, ex)) from ex
    if docs is None:
        raise Unsupported("unsupported lead runtime '%s': no runtime has that name (a family name does not name a lead runtime)%s" % (name, others()))
    if "local" not in docs:
        raise Unsupported("unsupported lead runtime '%s': it serves the %s surface only, and a lead's session is a local one%s" % (name, ", ".join(docs), others()))
    doc = docs["local"]
    try:
        marked = lead_topics(doc)
    except ProviderError as ex:
        raise Unsupported("unsupported lead runtime '%s': it cannot be used as it stands: %s" % (name, ex)) from ex
    notes = doc.get("notes") if isinstance(doc.get("notes"), dict) else {}
    return name, {t: notes[t] for t in marked}


def lead_session_of(name, root=None, library=None):
    return lead_session_in(next(iter(_docs(_entry(name, root, library)).values())))


def lead_session_in(doc):
    """{} when there is none. ProviderError when it is invalid: a value that cannot be read is never taken for "no start hook"."""
    if "lead_session" not in doc:
        return {}
    ls = doc["lead_session"]
    raw = []
    sch = schema2()
    _check(ls, {"$ref": "#/$defs/lead_session"}, sch, "lead_session", raw)
    bad = [_msg(p, m) for p, m in raw] or _lead_session_problems(ls, doc.get("resources"))
    if bad:
        raise ProviderError("provider %s is invalid: %s" % (doc.get("provider"), bad[0]))
    return copy.deepcopy(ls)


LEAD_RUNTIME_ENV = "QARGI_LEAD_RUNTIME"
# in an in-session runtime these two name a tool of the lead's own session: no answer for a lead on another runtime
START_NOTES = ("spawn", "member-out")


def _run_runtime(run, project=None):
    """(project, runtime or None) from the lead's registry alone, never from the run directory, which a member can write. Refused when the registry names no such run."""
    reg = os.path.join(_state_dir(), "local-runs.jsonl")
    want, row = os.path.realpath(run), None
    try:
        with open(reg) as f:
            for raw in f:
                try:
                    r = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(r, dict) and isinstance(r.get("run"), str) and os.path.realpath(r["run"]) == want:
                    row = r                           # the last line of a run is the one that holds, as lib.sh reg_load has it
    except OSError:
        pass
    if row is None:
        raise Refused("the lead's registry (%s) names no run %s: only a run made by qargi local prepare on this machine has a runtime to read" % (reg, run))
    recorded = row.get("project") if isinstance(row.get("project"), str) else ""
    if project and recorded and project != recorded:
        raise Refused("the run %s was made for project %s, not %s" % (run, recorded, project))
    runtime = row.get("runtime")
    if "runtime" in row and (not isinstance(runtime, str) or not NAME_RE.match(runtime)):
        raise Refused("the lead's registry records %s as the runtime of the run %s, which is not a runtime name" % (_show(runtime), run))
    return project or recorded or _project_in_effect(), runtime


def _notes_for_lead(topic, project, surface, lead, source, runtime=None):
    """The lead runtime alone answers the topics about the lead's session, the project's runtime the others. A topic about a lead session on the project's runtime, and START_NOTES
of an in-session one, are Unsupported (exit 3): they would send this lead to a tool of a session it is not in.
source: what named the lead runtime; a refusal about that runtime ends with it, since a name from the environment is not on the command line."""
    project = project or _project_in_effect()
    _stored_answers(project)                       # no project, or no such project: exit 2
    by = "; the lead runtime is named by %s" % source if source else "; the lead runtime is the project's own, %s, as none was named" % lead
    try:
        lname, lnotes = lead_notes_of(lead)
    except Unsupported as e:
        raise Unsupported(str(e) + by) from e
    if topic is not None and topic in lnotes:
        print(lnotes[topic])
        return 0
    try:
        runtime, mnotes, mlead, in_session = member_notes_of(project, surface=surface, runtime=runtime)
    except (NoProvider, Refused, Unsupported):
        raise
    except ProviderError as e:                     # a runtime that cannot be read as it stands is a refusal (exit 2)
        raise Refused(str(e)) from e
    cannot_start = [t for t in START_NOTES if t in mnotes] if in_session and runtime != lname else []
    if topic in cannot_start:
        raise Unsupported("unsupported: members of this project cannot be started from this lead: the project's runtime %s starts a member inside "
                          "a lead session on %s (dispatch.mode in-session) and the lead runtime is %s; its '%s' note is for a lead on %s and is not "
                          "printed%s" % (runtime, runtime, lname, topic, runtime, by))
    mnotes = {t: x for t, x in mnotes.items() if t not in cannot_start}
    has_lead = "its topics: " + ", ".join(sorted(lnotes)) if lnotes else "it has none"
    has_member = "its topics: " + ", ".join(sorted(mnotes)) if mnotes else "it has none"
    if topic is None:
        if not lnotes and not mnotes:
            print("qargi: the lead runtime %s has no notes about the lead's session and the runtime %s has none about its members%s"
                  % (lname, runtime, " that a lead on another runtime can use (it starts a member inside a lead session on %s)" % runtime if cannot_start else ""),
                  file=sys.stderr)
            return 1
        print("\n".join(sorted(set(lnotes) | set(mnotes))))
        return 0
    if topic in mnotes:
        print(mnotes[topic])
        return 0
    if topic in mlead:
        raise Unsupported("unsupported: the lead runtime %s has no note '%s' about the lead's session (%s); the '%s' note of the project's runtime %s "
                          "is about a lead session on %s and is not used in its place%s" % (lname, topic, has_lead, topic, runtime, runtime, by))
    print("qargi: the runtime %s has no notes topic '%s' about its members (%s) and the lead runtime %s has none about the lead's session (%s)"
          % (runtime, topic, has_member, lname, has_lead), file=sys.stderr)
    return 1


def cmd_notes(args):
    """notes [TOPIC] [--project P] [--surface local|cloud] [--lead-runtime NAME] [--runtime NAME | --run RUN]: exit 1 when there is no such topic, 2 when the runtime cannot be
used, 3 when the lead runtime cannot answer. The notes about the lead's session never come from --runtime or --run."""
    topics, project, surface, lead, i = [], None, "local", None, 0
    rt = run = None
    cloud = False
    while i < len(args):
        if args[i] == "--project" and i + 1 < len(args) and project is None:
            project, i = args[i + 1], i + 2
        elif args[i] == "--surface" and i + 1 < len(args) and args[i + 1] in SURFACES:
            surface, i = args[i + 1], i + 2
            cloud = surface != "local"
        elif args[i] == "--lead-runtime" and i + 1 < len(args) and lead is None:
            lead, i = args[i + 1], i + 2
        elif args[i] == "--runtime" and i + 1 < len(args) and rt is None:
            rt, i = args[i + 1], i + 2
        elif args[i] == "--run" and i + 1 < len(args) and run is None:
            run, i = args[i + 1], i + 2
        elif args[i].startswith("--"):
            topics = [None, None]
            break
        else:
            topics.append(args[i])
            i += 1
    if len(topics) > 1 or (rt is not None and run is not None):
        print("usage: qargi provider notes [TOPIC] [--project P] [--surface local|cloud] [--lead-runtime NAME] [--runtime NAME | --run RUN]", file=sys.stderr)
        return 2
    runtime = None
    if rt is not None or run is not None:
        if cloud:
            raise Refused("--%s names a runtime of the local surface: the runtimes a project enables serve no other" % ("runtime" if rt is not None else "run"))
        if run is not None:
            project, rt = _run_runtime(run, project)
        else:
            project = project or _project_in_effect()
        if rt is not None:
            _enabled_runtime(project, rt, "the registry records it for the run %s" % run if run is not None else None)
            runtime = rt if rt != local_runtimes_of(project)[0] else None
    source = "--lead-runtime"
    if lead is None:
        lead, source = os.environ.get(LEAD_RUNTIME_ENV) or None, LEAD_RUNTIME_ENV
    if lead is None and runtime is not None:        # the lead is on the project's own runtime, whose notes about its session are the lead's
        lead, source = local_runtimes_of(project)[0], None
    if lead is not None:
        return _notes_for_lead(topics[0] if topics else None, project, surface, lead, source, runtime)
    try:
        runtime, notes = notes_of(project or _project_in_effect(), surface=surface)
    except (NoProvider, Refused, Unsupported):
        raise
    except ProviderError as e:                 # a refusal (exit 2), not "no such topic" (exit 1)
        raise Refused(str(e)) from e
    if not topics:
        if not notes:
            print("qargi: the runtime %s has no notes" % runtime, file=sys.stderr)
            return 1
        print("\n".join(sorted(notes)))
        return 0
    if topics[0] not in notes:
        print("qargi: the runtime %s has no notes topic '%s'%s" % (runtime, topics[0], "; its topics: " + ", ".join(sorted(notes)) if notes else " (it has no notes)"),
              file=sys.stderr)
        return 1
    print(notes[topics[0]])
    return 0


def cmd_check(name):
    e, d, findings = findings_of(name)
    bad = adapter_problem(d, e["dir"])
    if bad:
        findings.append(("fail", bad))
    fails = [m for lvl, m in findings if lvl == "fail"]
    warns = [m for lvl, m in findings if lvl == "warn"]
    print("%s: %s, %s" % (name, _count(len(fails), "failure"), _count(len(warns), "warning")))
    for m in fails:
        print("fail: %s" % m)
    for m in warns:
        print("warn: %s" % m)
    if fails:
        return 1
    print("adapter: %s" % ("%s (exists, executable)" % d["adapter"] if d.get("adapter") else "none (what needs one is refused)"))
    rows, cannot = [], []
    for s in surfaces_of(name):
        for c in capabilities2():
            v = cap(name, s, c)
            if v in ("no", "unverified"):
                rows.append("  %s: %-32s %s" % (s, c, "unverified (counts as no)" if v == "unverified" else "no"))
        if effective(name, s, "read_only_barrier") == "no":
            cannot.append("the review role cannot be served on %s" % s)
    lay = layout(name)
    rows += ["  layout: %-32s no (the verb that needs it is refused with exit 3)" % f for f in LAYOUT_FIELDS if lay[f] is None]
    print("degrades:" if rows else "nothing degrades")
    for r in rows:
        print(r)
    for line in cannot:
        print(line)
    return 0


def cmd_layout(name, field, would, home, project=None, render=False):
    lay = layout(name, home=home, project=project, render=render)
    if field is None:
        print(json.dumps(lay, indent=2))
        return 0
    if field not in LAYOUT_FIELDS:
        print("qargi: unknown layout field '%s'; one of %s" % (field, ", ".join(LAYOUT_FIELDS)), file=sys.stderr)
        return 2
    v = require(name, field, would or "the verb needs it", home=home, project=project, render=render)
    print(v if isinstance(v, str) else json.dumps(v))
    return 0


def cmd_of(args, if_set=False):
    """of PROJECT [--conf DIR] [--surface S], exit 2 without a provider. of-if-set prints nothing and succeeds when none is set or it does not serve the surface; one that is set and cannot be resolved is still exit 2."""
    opts, pos, i = {}, [], 0
    while i < len(args):
        if args[i] in ('--conf', "--surface") and i + 1 < len(args):
            opts[args[i]], i = args[i + 1], i + 2
        else:
            pos.append(args[i])
            i += 1
    if len(pos) != 1 or "--surface" in opts and opts["--surface"] not in SURFACES or any(a.startswith("--") for a in pos):
        print("usage: qargi provider of PROJECT [--conf DIR] [--surface local|cloud] | of-if-set PROJECT --conf DIR --surface local|cloud", file=sys.stderr)
        return 2
    project, conf, surface = pos[0], opts.get('--conf'), opts.get("--surface")
    if surface is None:
        if if_set:
            print("usage: qargi provider of-if-set PROJECT --surface local|cloud (it needs a surface)", file=sys.stderr)
            return 2
        print(provider_of_project(project, conf))
        return 0
    if if_set:
        if not project or not NAME_RE.match(project) or not os.path.lexists(os.path.join(conf or _conf(), "projects", project + ".json")):
            return 0
        answers = _stored_answers(project, conf)
        p = _provider_answer(answers)
        if p is None or (isinstance(p, dict) and not (isinstance(p.get(surface), str) and p[surface].strip())):
            return 0
        try:
            runtime, notice = resolve_project(answers, surface, project)
        except NoProvider:
            return 0
    else:
        runtime, notice = resolve_project(_stored_answers(project, conf), surface, project)
    if notice:
        print("qargi: note: " + notice, file=sys.stderr)
    print(runtime)
    return 0


def main(argv):
    usage = ("usage: qargi provider list | show NAME [--project P] [--json] | effective RUNTIME SURFACE CAP [--project P] | check NAME|DIR [--project P] | new NAME [--kind K] [--from F] | import SOURCE [--name N] | seal NAME | remove NAME "
             "| enable|disable PROJECT EXT | attest NAME CAP --asked W ... | accept NAME --surface S --no-barrier|--reads|--no-sandbox [--project P] --asked WORDS "
             "[--approved WORDS] [--plan TOKEN] | accept NAME --surface local --executable PATH [--script PATH [--flag -X]...]|--clear [--project P] [--approved WORDS] [--plan TOKEN] | layout NAME [FIELD] [--project P] | require-skills NAME [--project P] | launch NAME RENDER [--project P] | adapter-run NAME SURFACE VERB [--check] | addenda NAME SURFACE | hides NAME SURFACE PATH [--project P] | notes [TOPIC] [--project P] | model NAME SURFACE TIER | of PROJECT [--surface S] | of-if-set PROJECT --surface S | runtimes PROJECT | reads-warning NAME | reads-ack PROJECT RUNTIME | enable|disable PROJECT --runtime NAME [--option OPT]")
    if not argv:
        print(usage, file=sys.stderr)
        return 2
    verb, rest = argv[0], argv[1:]
    if verb == "accept":                          # plan, token, audit line and the write to the answers are shell (lib.sh)
        sh = os.path.join(HERE, "provider.sh")
        sys.stdout.flush()
        os.execv(sh, [sh, "accept"] + rest)
    if verb in ("enable", "disable") and ("--runtime" in rest or "--option" in rest):     # the same shell gate
        sh = os.path.join(HERE, "provider.sh")
        sys.stdout.flush()
        os.execv(sh, [sh, verb] + rest)
    try:
        if verb == "list" and not rest:
            return cmd_list()
        pos = [a for a in rest if a != "--json"]
        project = None
        if "--project" in pos and pos.index("--project") == len(pos) - 2:
            project, pos = pos[-1], pos[:-2]
        if verb == "show" and len(pos) == 1 and len(rest) - len(pos) - (2 if project else 0) <= 1:
            lib = _library_module()
            rc = lib.show_pack(pos[0], "--json" in rest, project) if lib else None   # a library catalog or extension; a provider is shown below
            return rc if rc is not None else cmd_show(pos[0], "--json" in rest, project)
        if verb in LIBRARY_VERBS or verb == "check":
            lib = _library_module()
            if lib is None and verb != "check":
                print("qargi: provider %s needs lib/conformance/, which is not beside this file" % verb, file=sys.stderr)
                return 1
            rc = lib.run(verb, rest) if lib else None
            if rc is not None:
                return rc
            if verb == "check" and len(rest) == 1 and not rest[0].startswith("--"):
                return cmd_check(rest[0])                              # a shipped definition, or no such name
        if verb == "effective" and len(rest) == 3:
            return cmd_effective(rest[0], rest[1], rest[2])
        if verb == "effective" and len(rest) == 5 and rest[3] == "--project":
            return cmd_effective(rest[0], rest[1], rest[2], rest[4])
        if verb == "require-barrier" and len(rest) in (2, 4) and (len(rest) == 2 or rest[2] == "--project"):
            return cmd_require_barrier(rest[0], rest[1], rest[3] if len(rest) == 4 else None)
        if verb == "skills-dirs" and len(rest) <= 1:
            for d in skills_dirs(rest[0] if rest else None):
                print(d)
            return 0
        if verb == "adapter-run":
            return cmd_adapter(rest)
        if verb == "addenda":
            return cmd_addenda(rest)
        if verb == "hidden-paths":
            return cmd_hidden_paths(rest)
        if verb == "hides":
            return cmd_hides(rest)
        if verb == "instruction-check":
            return cmd_instruction_check(rest)
        if verb == "notes":
            return cmd_notes(rest)
        if verb == "option-info":
            return cmd_option_info(rest)
        if verb == "runtime-info":
            return cmd_runtime_info(rest)
        if verb == "reads-warning":
            return cmd_reads_warning(rest)
        if verb == "reads-info":
            return cmd_reads_info(rest)
        if verb == "sandbox-info":
            return cmd_sandbox_info(rest)
        if verb == "exec-info":
            return cmd_exec_info(rest)
        if verb == "reads-ack":
            return cmd_reads_ack(rest)
        if verb == "runtimes" and len(rest) == 1:
            return cmd_runtimes(rest)
        if verb == "model":
            return cmd_model(rest)
        if verb == "of":
            return cmd_of(rest)
        if verb == "of-if-set":
            return cmd_of(rest, if_set=True)
        if verb == "render-runtime" and len(rest) in (1, 2):
            print(render_runtime(rest[0], rest[1] if len(rest) == 2 and rest[1] else None))
            return 0
        if verb == "skills-cleanup-runtime" and len(rest) in (1, 2):
            print(skills_cleanup_runtime(rest[0], rest[1] if len(rest) == 2 and rest[1] else None))
            return 0
        if verb in ("layout", "require-skills", "launch"):
            opts, pos, i = {}, [], 0
            while i < len(rest):
                if rest[i] == '--render-context':
                    opts[rest[i]], i = True, i + 1
                elif rest[i] in ('--would', '--home', '--project') and i + 1 < len(rest):
                    opts[rest[i]], i = rest[i + 1], i + 2
                else:
                    pos.append(rest[i])
                    i += 1
            if verb == "layout" and len(pos) in (1, 2):
                render = bool(opts.get('--render-context')) and render_context(opts.get('--project'), pos[0])
                return cmd_layout(pos[0], pos[1] if len(pos) == 2 else None, opts.get('--would'), opts.get('--home'), opts.get('--project'), render=render)
            if verb == "require-skills" and len(pos) == 1:
                render = bool(opts.get('--render-context')) and render_context(opts.get('--project'), pos[0])
                require_skills(pos[0], opts.get('--would') or "the verb needs it", project=opts.get('--project'), render=render)
                return 0
            if verb == "launch" and len(pos) == 2:
                print(launch_line(pos[0], pos[1], project=opts.get('--project')))
                return 0
    except Unsupported as e:
        print("qargi: %s" % e, file=sys.stderr)
        return 3
    except (NoProvider, Refused) as e:
        print("qargi: %s" % e, file=sys.stderr)
        return 2
    except ProviderError as e:
        print("qargi: %s" % e, file=sys.stderr)
        return 1
    print(usage, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
