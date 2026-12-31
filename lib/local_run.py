#!/usr/bin/env python3
"""qargi local run: start the member of a prepared local run as a command line, from the data of the project's local runtime.

  local_run.py RUN --project P --runtime NAME --class write|read-only [--task FILE] [--model TIER|ID] [--effort LEVEL] [--drift-check]
               [--timeout SECONDS] [--wait SECONDS] [--dry-run] [--again]

lib/local.sh `run` finds the project and its runtime (the one resolver, `provider.py of`) and calls this. Everything the command line is
made of comes from the definition's `dispatch` (schema 2, mode `command`); nothing here is specific to a runtime:

  dispatch.argv        an ARRAY, never a shell string. Elements are strings (placeholders {name}), or {"if": VAR, "then": [...]} (kept when
                       the placeholder VAR has a value) or {"class": "read-only"|"write", "then": [...]} (kept for that class of the run).
                       Element 0 is the command: a plain word looked up on PATH (a vendor CLI), or a path inside the definition's
                       directory. A library pack's executable runs only as a private copy of the sealed pack (provider.exec_copy) and
                       only when its record approves it; a shipped definition's is read from lib/providers/NAME/. A word is resolved by
                       the ladder of lib/runtime_exec.py, for a boxed and an unboxed run, the version query and the sign-in refresh alike:
                       the project's answer models.runtime_exec.local.RUNTIME (the program the owner pinned, with an optional pinned script:
                       qargi provider accept RUNTIME --surface local --executable PATH [--script PATH]) wins and never falls back to PATH,
                       and a file that is not the approved one is the refusal runtime-program-drift; else the lead's PATH, entry by entry,
                       to the first native program (lib/member-sandbox.json "native") whose real path has that name (or the name with an
                       extension, a launcher NAME.js, or with a suffix after a dash, a release binary NAME-x86_64-unknown-linux-musl), or to
                       the native target of a plain launcher (`exec /ABS [WORDS] "$@"`, read and never run, at most two deep). That program
                       runs (COMMAND=, `command` in dispatch.json) with the pinned script and its flags after it (COMMAND_PREFIX=), then
                       argv[1:]; a launcher's WORDS are never carried (LAUNCHER=PATH arguments not carried: COUNT). A wrapper or a shim
                       linked to a program of another name (a version manager's), a script that is not a plain launcher and a launcher
                       loop are passed over with a note; with none left the run is refused (runtime-program-unresolved), naming each entry
                       and why, and a word nothing on PATH names is refused as not on PATH (exit 3). dispatch.json records the launch in
                       its client object (source, prefix, chain, passed, notes). The process sandbox prepends its private qargi directory
                       to the cleaned PATH when the installed command is available.
  dispatch.class_argv  arguments added for the run's class: a list (read-only runs only) or {"read-only": [...], "write": [...]}. They go
                       before the first element that carries the prompt argument, or at the end. For sandbox flags a definition keeps out
                       of argv. The barrier kind `sandbox-args` needs them (or a class element in argv) for a read-only run.
                       A read-only run is held by nothing else here: the kinds `hook` (no agent file carries the hook) and `adapter` (barrier-check is not
                       called) are refused for a read-only run unless these arguments are there, or the project accepted no barrier.
  dispatch.prompt      {via: stdin|file|arg, file: "prompt.md"}: stdin reads the prompt file, file passes its path ({prompt_file}), arg
                       passes the text ({prompt_arg}, at most 120000 bytes). The file is a plain name inside RUN/prompt/, a directory of
                       its own: it can never be a control file of the run (refs.before, class, dispatch.json ...). The prompt is the neutral member body (agents/member.body.md) and
                       the task block, with what qargi recorded about the run (class, paths), and the run's contract for its class before a block whose
                       prepared header does not carry it (compose_prompt); the runtime has no agent files to carry it.
  dispatch.cwd         "{clone}" (default) or a directory inside it.
  dispatch.env_pass    names of environment variables handed on (secrets travel by name, never in argv); GIT_* and QARGI_* are refused,
                       and so is what would hand on the user's own home, search path, code loaders, ssh agent or forge credentials
                       (provider.env_pass_problem).
  dispatch.home        {env, dir, link: [{from, to, private}]}: the member's own home directory RUN/home/DIR, named by the variable env (a runtime that
                       reads its configuration and sign-in from a directory of its own). Each file `from` (~/PATH, under the user's home) is
                       linked into it as `to` when the run starts and the link is removed when it ends: the file is never copied and the
                       link's target is never printed by a run (--dry-run names each link and the real path it points at, HOME_LINKS=NAME<-PATH). A
                       source a member run may not use refuses the run (exit 2, qargi local prepare too), naming the declared path and the login
                       that makes it (VAR=DIR COMMAND login): one that does not exist (a link to a missing file too), that is not a regular
                       file, or whose real path lies inside the directory where the runtime keeps the user's own sessions (the directory of
                       resources.instructions.user_file, resources.skills.exclusion.file or resources.skills.user_dir: ~/.codex for codex; ~/.codex
                       for any runtime, and the directory the lead's environment names in CODEX_HOME or the variable env, unless it is the directory
                       of the source itself), for a member signs in on its own and never touches the user's own sign-in (provider.home_source_problem).
                       The runs that share a plain link's source run one at a time (the lane): an exclusive flock on NAME .qargi-run.lock in the directory of the source's
                       real file is held from before the links are made until they are removed; a run that finds it held says so on standard error,
                       names the holder from the lane record beside the lock (lib/lane.py: .qargi-lane.json, mode 600, written atomically while the lock is held and removed
                       before it is let go: lead, run slug, the runner and the member with their process start tokens, the start time; no path, no value) and, when
                       several runs wait, its place among them (the waiters' small files .qargi-lane-wait.PID.START, removed when the wait ends, a stale one ignored: the order they start in, for only the
                       first waiter polls the lock and a run that finds others waiting queues behind them), and
                       waits, with no bound unless --wait SECONDS gives one (a signal ends the wait): at the bound the run is refused as lane-busy (exit 1) before its
                       attempt is recorded and before anything is made, so a plain run of it starts once the lane is free; --wait 0 does not wait in line. The first try and the end of a bound try the lock a few times (a probe of local list --lanes may hold it for a moment). The record and the
                       waiters' files are advisory: the flock is the authority, and qargi local list --lanes reads it (held or free from /proc/locks, else a probe flock let go at once; the holder only when the lock is held).
                       The lock descriptor goes to the member (pass_fds), so a runner killed with SIGKILL leaves the lane held until the member's process group ends (the
                       record then shows the runner gone and the member alive), and after the flock succeeds the descriptor must still be the file at the path (st_dev and
                       st_ino of fstat against lstat): a lock file removed or replaced while the run waited is closed, noted and opened again, at most six times, then the run is refused
                       (exit 2). A lock file replaced while a run holds it is a new file nobody holds: a run that gets its flock lets it go again and waits (or is refused as lane-busy) when the lane record beside the lock names another holder that is alive. A process of the member that moved to a process group of its own and still holds the descriptor keeps the lane busy after the runner has
                       ended. A directory that cannot be written refuses the run, which is never started without the lock. The wait can be long and the file at the declared path can change in it, so each source is checked again
                       once the lock is held (recheck_source: the same rules, and the same real path as when the run was planned, else exit 2) and
                       the link is made to that checked real path, never to the declared one.
                       A link that carries private ({set: {PATH: TEXT}, expiry: {path, encoding, margin_seconds}}) is a private copy, for a runtime that refreshes
                       the sign-in it is given in place (two runs refreshing one file race on its token): the source is a JSON file, read once from one open
                       descriptor; each TEXT is put at its dotted PATH (a placeholder in place of the refresh token, so the copy cannot refresh and cannot
                       race); the value at expiry.path is read by expiry.encoding (jwt-exp: the exp claim, no signature checked) and a run whose bound (its
                       timeout_s, or --timeout) plus margin_seconds (default 900) is more than that value has left is refused (exit 1, runtime-signin-expiring,
                       naming the declared path, the seconds left, the bound and where it is set, the margin and the login that makes a new sign-in, never a
                       value): before anything is made or recorded, so no attempt is consumed, and again once the locks are held, since a wait has no bound.
                       A source that is not a JSON object, lacks a path or holds no token with an expiry is a refusal (exit 2). The copy is a regular file TO
                       of the run home (mode 600, made exclusively, never a link) that is removed when the run ends, in every way it ends the runner can
                       clean up after (a runner killed with SIGKILL leaves it: home_residue of lib/local.sh names it in local list and verify, local run --again
                       replaces it and local clean removes it with the run). Nothing is written back to the source: what the runtime or the member writes to
                       the copy stays in the run home and goes with it, and a copy that changed is a note (the name, never a value). A source whose every link
                       is private takes no lock, so the runs that share it overlap; a plain link keeps its lock and its behaviour as described above. A
                       private copy still hands the member a live access token in its own home, as the link did: the read barrier does not change, but the
                       refresh token no longer reaches the member. A link may also declare private.refresh ({argv, prompt, timeout_seconds, min_remaining_seconds}): the
                       command that makes the runtime use, and so refresh, the real sign-in (argv[0] is the definition's own command; {model} is its default model, {scratch}
                       the working directory). When a copy's token would not last the run (the bound plus the margin) the runner, before anything is recorded and again once the
                       locks are held, takes the lock beside the source (the one a plain link uses; not twice when this run holds it already; --wait bounds the wait for it as for a plain link's, until the run is recorded: a refresh that is needed only after that waits without a bound), reads
                       the source again (another run may have refreshed it while this one waited: when it lasts now the lock is released and the run goes on), and otherwise
                       runs the command once, read-only in a scratch directory of its own, with the environment a member run gets and the variable of dispatch.home naming the
                       source's directory, the prompt on its standard input and its output discarded and never printed (it can carry tokens); it is stopped when it outlives
                       timeout_seconds or the runner is signalled; it holds the lock descriptor too (pass_fds), so a runner killed with SIGKILL leaves the lane held until it ends, and the lane record names it as the member. The run prints qargi: refreshing the sign-in of RUNTIME (expires in N s), reads the source again and lets the
                       lock go. A command that fails or times out, a file it leaves as it was, or a token that still does not last (the larger of the run's need and min_remaining_seconds) is the
                       refusal runtime-signin-expiring with cause refresh-failed, naming the login as before; never a second try in one run. Not verified against the real runtime: no probe has seen codex exec refresh an expiring token, and a refresh
                       that does not extend the token fails closed as refresh-failed. --dry-run prints HOME_REFRESH= and
                       refreshes nothing; local prepare never does. --dry-run prints HOME_COPIES=NAME<-PATH (the path, never a content); dispatch.json records home.private:
                       [{to, set (the paths), expires_in_seconds (when the run started), refreshed (whether this run refreshed the real sign-in), sha256 (of the copy as written)}].
                       The directory is made and the links are removed without following a link a member may have put in the run
                       directory. What a runtime does to a link during the run (a sign-in refreshed): written through the link, it lands in the
                       source, which qargi cannot prevent (a note says the source changed); the link deleted, the source is untouched (a note); the
                       link replaced by a file of its own (an atomic replace), qargi never writes that file to the source (another run, a session of
                       the runtime or a sign-in of yours may have written the source meanwhile): it is kept as NAME.from-run (mode 600) in the run
                       home, named in the HOME_RESIDUE= line and in home.residue of dispatch.json (the name, never a value), with a note that says
                       whether the source is still what it was when the run started (its sha256 then, kept in memory, never printed or recorded);
                       you reconcile it yourself. qargi local list and verify name it and qargi local clean removes it. A variable env set in the
                       lead's environment to another directory than the links' sources is a note. provider.home_problems states the rules.
  dispatch.run_config  {in: home|run, file, baseline, options}: the configuration file of the run, rendered when the run starts in the format of
                       resources.mcp: the baseline (the definition's own settings, the same for every run) at its root, with the settings of each
                       option the run's profile selects applied over it (options: opt-in changes the project's owner enabled; none for a run
                       whose profile selects none, which gets the baseline alone), and the MCP servers
                       from resources.mcp (lib/packs_render.py run_config) for the run's role, as the lead's registry records it (never a file
                       of the run directory), and the run's class: each server lists the tools a member may call (lib/packs_mcp.py: never an
                       always_ask tool, under the read-only class only a declared read). in home: RUN/home/DIR/FILE, the run home of
                       dispatch.home, which a runtime reads by itself; in run: RUN/config/FILE. {run_config} is its path. Without a baseline it
                       is empty when no tool pack gives the role a tool: then nothing is written and a file of that name left there is removed.
                       It is written without following a link a member may have put in the run directory. --dry-run prints its path, the tool
                       names and the baseline (RUN_CONFIG=, RUN_CONFIG_TOOLS=, RUN_CONFIG_BASELINE=, and RUN_CONFIG_OPTIONS= with the settings of the
                       run's options when it has any, and RUN_CONFIG_INSTRUCTION_BUDGET=KEY=BYTES with the project's budget below), never the servers' addresses.
                       The run prints RUN_OPTIONS= when it has options.
  dispatch.instruction_budget {files, max_bytes, config_key}: how many bytes of the checkout's instruction file the runtime reads (provider.py
                       instruction_budget_problems). The project answer models.instruction_budget.RUNTIME (bytes) is written at the root of the
                       run's configuration file under config_key, and nothing is written for a project that has no such answer; it is bound in the
                       prepared request, so a run is refused (drift) when the answer changed since prepare, and the value written is the one that
                       check held equal with the request, never a later read of the answer. The prepare of the run warns when the
                       clone's file is longer than the budget (lib/local.sh).
  dispatch.hidden_paths {prefixes, shown, note}: the places the runtime's sandbox hides from the member's commands (a sandbox that mounts a /dev
                       of its own hides everything under /dev/shm), and, per class, the run paths it shows anyway (the places it binds in,
                       such as the writable directories of a write class). A run path the member of the class works with (provider.MEMBER_NEEDS:
                       CLONE, CONTRACT and GIT, and for a write run OUT and TMP too) whose path or real path lies under a prefix and that its
                       class does not show refuses the run before anything starts (exit 2), naming the path, the prefix and the fix (another
                       --scratch; a TMP there is made on disk by prepare, so only a run prepared before can have it); local prepare refuses the same run before it makes anything.
  dispatch.timeout_s   the bound (default 1800, at most 86400); --timeout replaces it.
  dispatch.exit        {"0": "ok", "*": "failed"}: the exit status -> outcome ok|failed|refused|transport.
  dispatch.output      {format: text|jsonl, usage: {select, skip, tokens, fields, model}}: with usage (jsonl only), when the run ends every line
                       of OUT/transcript that is a JSON object the rule selects (and does not skip) is a report of the tokens the runtime
                       used; each field of the object at `tokens` is added up over those lines, and the sums go to dispatch.json (usage:
                       events, tokens, model) and to a USAGE= line. Only whole numbers count; a line that is not JSON is passed over. A field
                       that no such line reports is left out of tokens and named in unreported (absent is not zero).
Placeholders (the closed set): member, model, effort_native, prompt_file, prompt_arg, clone, run_dir, out_dir, project, run_config, final_message
(and the short names effort, out, prompt). agent_file and session_id belong to runtimes with agent files and to resume; they are refused here.
A path of the run in the argv ({clone}, {out_dir}, {run_dir}, alone or followed by a path such as {clone}/.git) stays inside its directory and, where it
exists, passes through no link, or the run is refused: a sandbox may be told to let the member write it.
  {final_message}      the file a runtime writes the member's last message to (a flag of its own, such as an output-last-message option): never a
                       file of OUT, but RUN/final.XXXXXXXXXXXX/message.md, in a directory of the run made new for each run (mode 700, a name no
                       earlier run used). When the process has ended the lead opens it without following a link or waiting for a writer and takes
                       it only as a regular file with one name, of text, at most 1 MiB; then it is published as OUT/report.md through a new file
                       renamed over that name (a link, a pipe or a second name there is replaced, never written through). The report of an earlier
                       run (--again) is set aside as OUT/report.md.previous before the member starts: a run that publishes a report replaces it, a run
                       that publishes none leaves it there, where no check takes it for this run's report. A report.md that is not a plain file of
                       its own refuses the run before anything starts. RUN/dispatch.json (report) and the REPORT= and PREVIOUS_REPORT= lines say
                       what became of both.
                       A read-only run with a final message is packaged by the lead, since its member may write nothing, OUT included: when the
                       outcome is ok, the report was published and OUT holds no patch, OUT/manifest.json is written in the minimal report-only format
                       of `qargi review save` (status, base, commits [], the report in artifacts), with what the lead recorded of the run (run: id,
                       role, runtime, class, model and effort as passed, start, seconds, exit, outcome), taken from the lead's registry and from
                       RUN/refs.before as read before the member started, never from the member. The sole gate is the pre-launch secret scan. Review
                       check still reads the verdict in the report. The manifest of an earlier run is set aside as OUT/manifest.json.previous like
                       the report, and the MANIFEST= and PREVIOUS_MANIFEST= lines and dispatch.json (manifest) say what became of both.

The process sandbox wraps the client, including the version and sign-in refresh commands. Its probe precedes the attempt. Only a write
run with the owner's acceptance of a missing sandbox can proceed without it. The helper reports containment before starting the client.
The program it starts must be native, and it and the pinned script must be the files that were resolved (device, inode, size and modification
time, checked before every start, boxed or not); each is bound alone, read-only, when it lies in a place the sandbox hides, never its directory,
and a launcher or a PATH entry passed over is never bound.
The process gets the environment of the run's git wrapper (RUN/git: HOME is RUN/home, no global git configuration, no ssh, no prompts,
the author qargi) and TMPDIR of the run, plus QARGI_MEMBER_RUN (the run directory: the mark that tells the marshal a member is running, wherever the
member changes to), PATH, the env_pass names and the variable of dispatch.home. It runs in its own session without a shell, its standard output goes
into a pipe the runner copies to OUT/transcript, hashing it as it writes (transcript_sha256 in dispatch.json, so a transcript rewritten while the member
ran is told from the stream: TranscriptCopy), its standard error to OUT/transcript.err, and a process group that outlives the bound is stopped (kill_group). A record of what ran is
written to RUN/dispatch.json (argv, class, model, outcome; never an environment value): when the run starts (outcome running, with the process ids of
the runner and its start token, and, once started, of the member), and again when it ends, whatever ended it: the member's exit, the bound, a run home, configuration file or
transcript that cannot be made (refused, with the error), a command that cannot be started (transport), or SIGINT, SIGTERM or SIGHUP to the runner
(interrupted, with the signal: the runner watches the member's group for up to 5 seconds after TERM and up to 30 seconds after KILL if needed, and the run
home's links are removed; the output says the group was stopped only when the kernel reports it absent, and otherwise that it remains busy or unknown). SIGKILL leaves the start
record (and takes the reader of the member's output with it: the member's next write to its standard output ends it, SIGPIPE, and the transcript
stops where the runner stopped, with no transcript_sha256; a client that ignores SIGPIPE and the failed write runs on with its output lost, and the refusal below, the
member process group is busy, still catches it): the next start of the run refuses while that runner or its member still runs (the member is found by QARGI_MEMBER_RUN in its environment),
and otherwise needs --again, which replaces the links left in the run home and removes the stale last-message directories; qargi local clean
removes the run with them, and qargi local list and verify name the links left. A run home a member moved or replaced is searched for the links
qargi made, which are removed where found and named where not. When the member could write the clone's .git (git_watch: the argv names it, or the
run's class has no sandbox arguments of its own), what git in the clone would run (.git/config, hooks/, info/) is read before the member starts and
compared when it ends; a change other than what git branch sets is named (GITDIR=, git_dir in dispatch.json: key and entry names, never a value), not
restored, so the lead knows not to run git in that clone (worktree_changes uses a bounded private metadata copy with a minimal trusted config).
The record also says how long the runner waited for a sign-in lock, the lane or the lock of a refresh (lock_wait_s, seconds with two decimals, 0 when it did not wait;
while it waits, waiting_since holds the UTC time the wait began and is removed when it ends): the run's own seconds do not include that wait, and `started` is when the
runner began. A wait taken first because of --wait is in lock_wait_s too, but cannot show as waiting_since: the run is not recorded until the lane is taken.
qargi local list reads the record and the process of the runner (its start token, else its command line) for its STATE column; it signals nothing.
--dry-run prints the argv and the prompt and writes nothing. The exit status: 0 ok, 1 failed (or a usage error), 2 refused, 3 the runtime cannot be
run this way, 4 transport, 128+N interrupted by signal N.
"""
import base64
import contextlib
from contextlib import ExitStack
import errno
import fcntl
import io
import json
import os
import re
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import time
import tempfile
from importlib import util as import_util

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import attempts as A
import lane as LN
import suite_queue as SQ  # noqa: E402  (try_flock, RETRIES: the same short retry for a probe of `local list --lanes` that the whole-suite queue makes; beside_note)
import prepared_request as PR
import refusal
import refusal as RF
import member_skills as MS
import provider as P  # noqa: E402
import paths  # noqa: E402
import paths_doc
import rolecard
import secret_scan
import reports
import report_scan
import procenv as PE  # noqa: E402
from procenv import clean_path  # noqa: E402
import runtime_exec as RX  # noqa: E402
from lead_usage import pointer  # noqa: E402  (the JSON pointer the transcript usage rule of a definition is read with)


def _lazy(name):
    """The module NAME, loaded at the first use of one of its attributes: most verbs import this file and start no member, and member_sandbox
    with what it imports is a third of the time the import takes."""
    if name in sys.modules:
        return sys.modules[name]
    spec = import_util.find_spec(name)
    spec.loader = import_util.LazyLoader(spec.loader)
    module = sys.modules[name] = import_util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sandbox = _lazy("member_sandbox")

_print = print


def print(*args, **kw):  # noqa: A001  (this module's print: what a definition names is written through P.vis)
    """The print of this module: a command, an argument or a note that comes from a runtime definition is written with its control, escape and
    bidi characters shown (\\x1b), so that --dry-run and the outcome lines cannot move the cursor or hide a line. The prompt is written as it is."""
    _print(*[P.vis(a) if isinstance(a, str) else a for a in args], **kw)


TOOL = os.path.dirname(HERE)
PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
ALIASES = {"effort": "effort_native", "out": "out_dir", "prompt": "prompt_arg"}
CLOSED = ("member", "model", "effort_native", "prompt_file", "prompt_arg", "clone", "run_dir", "out_dir", "agent_file", "session_id", "project", "run_config",
          "final_message")
NOT_HERE = ("agent_file", "session_id")
CLASSES = ("write", "read-only")
OUTCOME_EXIT = {"ok": 0, "failed": 1, "refused": 2, "transport": 4}
DEFAULT_TIMEOUT = 1800
MAX_TIMEOUT = 86400
MAX_ARG = 120000          # one argument may not exceed 131072 bytes on Linux
MAX_TASK = 1 << 20
ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
PROMPT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
PROMPT_DIR = "prompt"     # where the prompt file goes: a directory of the run for it alone, so no name can reach a control file of the run
CONFIG_DIR = "config"     # where a run_config of "in": "run" goes, for the same reason
FINAL_PREFIX = "final."   # RUN/final.XXXXXXXXXXXX/: where the runtime writes the last message ({final_message}), a directory made new for each run
FINAL_NAME = "message.md"
REPORT = "report.md"      # what the last message is published as, in OUT
MANIFEST = "manifest.json"
PREVIOUS = ".previous"    # the report (and the lead's manifest) of an earlier run, set aside under this suffix: no check reads it as a report
MAX_REPORT = reports.MAX_REPORT      # the bound of a published report, as qargi local report and review save have it


class Stop(Exception):
    """A refusal or an error with its exit status."""
    def __init__(self, msg, code=2):
        Exception.__init__(self, msg)
        self.code = code


def fail(msg, code=2):
    raise Stop(msg, code)


class Drift(Stop):
    """The run drifted while it waited for the lock: a refusal (exit 1) that prints as qargi local run prints runtime-drift before it starts (text: that print)."""
    def __init__(self, msg, text):
        Stop.__init__(self, msg, 1)
        self.text = text


class Refused(Stop):
    """A refusal of the catalogue (lib/refusals.json) raised while the run starts: text is what qargi prints for it (the contract line and the human lines)."""
    def __init__(self, msg, text, code=1):
        Stop.__init__(self, msg, code)
        self.text = text


# ---- the data -----------------------------------------------------------------------------------------------------------------------

def names_in(s):
    return [ALIASES.get(n, n) for n in PLACEHOLDER.findall(s)]


def walk_strings(items):
    """Every string of an argv-like list, with the strings of nested then-lists."""
    for it in items:
        if isinstance(it, str):
            yield it
        elif isinstance(it, dict):
            yield from walk_strings(it.get("then") if isinstance(it.get("then"), list) else [])


def check_items(items, where, runtime):
    """The shape of an argv-like list: strings and {if|class, then} objects only; every placeholder in the closed set."""
    if not isinstance(items, list):
        fail("%s of %s must be a list (an argument array, never a shell string)" % (where, runtime))
    for it in items:
        if isinstance(it, str):
            if "\0" in it:
                fail("%s of %s holds a NUL" % (where, runtime))
            for n in names_in(it):
                if n not in CLOSED:
                    fail("%s of %s: unknown placeholder {%s}; the set is %s" % (where, runtime, n, ", ".join(CLOSED)))
                if n in NOT_HERE:
                    fail("%s of %s uses {%s}, which a local run does not provide (it has no agent file and starts no resumed session)" % (where, runtime, n), 3)
        elif isinstance(it, dict):
            keys = set(it)
            if keys == {"if", "then"}:
                if not isinstance(it["if"], str) or ALIASES.get(it["if"], it["if"]) not in CLOSED:
                    fail("%s of %s: {\"if\": %s}: not a placeholder name (%s)" % (where, runtime, json.dumps(it["if"]), ", ".join(CLOSED)))
            elif keys == {"class", "then"}:
                if it["class"] not in CLASSES:
                    fail("%s of %s: {\"class\": %s}: one of %s" % (where, runtime, json.dumps(it["class"]), ", ".join(CLASSES)))
            else:
                fail("%s of %s: an object is {\"if\": NAME, \"then\": [...]} or {\"class\": CLASS, \"then\": [...]}, not %s" % (where, runtime, json.dumps(it, sort_keys=True)))
            check_items(it["then"], where, runtime)
        else:
            fail("%s of %s: an element is a string or an object, not %s" % (where, runtime, json.dumps(it)))


def expand(items, values, cls, where, runtime):
    out = []
    for it in items:
        if isinstance(it, str):
            def sub(m, it=it):
                n = ALIASES.get(m.group(1), m.group(1))
                v = values.get(n)
                if v in (None, ""):
                    fail("%s of %s: %s has no value for this run (put it in an {\"if\": \"%s\", \"then\": [...]} group)" % (where, runtime, m.group(0), m.group(1)))
                return v
            out.append(PLACEHOLDER.sub(sub, it))
        elif "if" in it:
            if values.get(ALIASES.get(it["if"], it["if"])) not in (None, ""):
                out += expand(it["then"], values, cls, where, runtime)
        elif it["class"] == cls:
            out += expand(it["then"], values, cls, where, runtime)
    return out


RUN_PATH = re.compile(r"\{(clone|out_dir|out|run_dir)\}(/[^\s=:,]*)?")


def expanded_names(items, values, cls):
    """The placeholders of an argv-like list that its expansion for this run fills (expand's choice of groups): read from the template, so
    that a value the expanded argv happens to contain (a prompt passed as an argument that names the model) is not taken for one."""
    for it in items:
        if isinstance(it, str):
            yield from names_in(it)
        elif "if" in it:
            if values.get(ALIASES.get(it["if"], it["if"])) not in (None, ""):
                yield from expanded_names(it["then"], values, cls)
        elif it["class"] == cls:
            yield from expanded_names(it["then"], values, cls)


def check_run_paths(items, values, runtime):
    """A path the argv gives the runtime inside the run ({clone}, {out_dir}, {run_dir}, alone or with a path after it, such as {clone}/.git, which a
    sandbox may be told to let the member write): it must stay inside its directory (no '..' out of it) and, where it exists, pass through no link.
    The run directory is a member's to write: a link planted as RUN/clone/.git by an earlier run would point a writable root of the sandbox anywhere."""
    for s in walk_strings(items):
        for m in RUN_PATH.finditer(s):
            base = values.get(ALIASES.get(m.group(1), m.group(1)))
            if not base:
                continue
            path = os.path.normpath(base + (m.group(2) or ""))
            if path != base and not path.startswith(base + os.sep):
                fail("dispatch.argv of %s: %s leaves the directory {%s} names" % (runtime, m.group(0), m.group(1)))
            if os.path.lexists(path) and os.path.realpath(path) != path:
                fail("%s (%s in dispatch.argv of %s) passes through a link; a path the runtime is given in the run must be the run's own, so the run is refused"
                     % (path, m.group(0), runtime))


def class_extra(disp, cls, runtime):
    ca = disp.get("class_argv")
    if ca is None:
        return []
    if isinstance(ca, list):
        return ca if cls == "read-only" else []
    if isinstance(ca, dict):
        for k in ca:
            if k not in CLASSES:
                fail("dispatch.class_argv of %s: the key '%s' is not a class (%s)" % (runtime, k, ", ".join(CLASSES)))
        v = ca.get(cls, [])
        return v if isinstance(v, list) else fail("dispatch.class_argv.%s of %s must be a list" % (cls, runtime))
    return fail("dispatch.class_argv of %s must be a list or an object with a list per class" % runtime)


def has_class_args(disp):
    return P.has_class_args(disp)


def models_values(runtime, model, effort, project=None):
    """(model name, native effort or None, notes): --model is a tier or a model id of the runtime's pattern (default: the balanced tier);
    --effort is a level the runtime maps (dropped with a note when it has no such control)."""
    ms = P.models_of(runtime, "local", project=project)
    notes = []
    if model is None or model == "":
        model = "balanced"
    if model in P.TIERS:
        name = P.model_for(ms, model)
    else:
        if not re.match(ms["pattern"] or "^.+$", model):
            fail("--model %s: neither a tier (%s) nor a model of %s (it must match %s)" % (model, ", ".join(P.TIERS), runtime, ms["pattern"]))
        name = model
    native = None
    if effort:
        if effort not in ms["effort"]:
            fail("--effort %s: one of %s" % (effort, ", ".join(ms["effort"])))
        native = ms["effort"][effort]
        if native is None:
            notes.append("effort %s is dropped: %s has no control for it" % (effort, runtime))
    return name, native, notes


# ---- the prompt -------------------------------------------------------------------------------------------------------------------

def member_body(doc):
    with open(os.path.join(TOOL, "agents", "member.json"), encoding="utf-8") as f:
        meta = json.load(f)
    with open(os.path.join(TOOL, "agents", meta["body"]), encoding="utf-8") as f:
        body = f.read()
    skills = ((doc.get("resources") or {}).get("skills") or {}).get("project_dir") or "skills"
    return body.replace("{skills_dir}", skills).rstrip("\n")


def block_paths(run, tmp):
    """The path lines of the run as taskblock_write (lib/local.sh) writes them into RUN/task.md, before TASK."""
    return ["RUN_DIR: " + run, "CLONE: " + os.path.join(run, "clone"), "OUT: " + os.path.join(run, "out"), "TMP: " + tmp, "GIT: " + os.path.join(run, "git")]


# a line that states a path field of the run, read as a member could read it: after any indentation or Markdown marks (a list marker: a dash, a star, a plus
# or a number with a period or a parenthesis; a quote, a heading's hashes, emphasis or code), with emphasis or code closed after the label (**OUT**:, `OUT`:)
# and a colon or an equals sign after it
PATH_FIELD = re.compile(r"(?:[\s>*_`+#-]|\d{1,9}[.)])*(?:RUN_DIR|CLONE|OUT|TMP|GIT)[*_`]*\s*[:=]")


def header_paths(head):
    """The lines of a block header that state a path field of the run (PATH_FIELD), in their order: a stale `OUT:` in a profile or a role's text is one."""
    return [line for line in head if PATH_FIELD.match(line)]


def block_header(task_text):
    """The lines of a task block before its first line `TASK:`: the part prepare writes (the contract, ROLE, ABILITY, PROFILE, CARD, the base and the paths),
    never the task's text. None for a block with no such line."""
    lines = task_text.split("\n")
    return lines[:lines.index("TASK:")] if "TASK:" in lines else None


def run_contract(run, cls):
    """The contract texts of the run as prepare copied them into RUN/contract: the core, the part of the class and, when the runtime has some, its addenda.
    A run whose core or class part is missing, empty or unreadable is refused: no member starts without its contract."""
    texts = []
    for name, need in (("core.md", True), (cls + ".md", True), ("runtime-addenda.md", False)):
        path = os.path.join(run, "contract", name)
        text = read_run_file(path, MAX_TASK, "the contract text " + name).rstrip("\n")
        if text.strip():
            texts.append(text)
        elif need:
            fail("the contract text %s of the run is missing or empty, so the member would start without its contract; re-prepare the run" % path)
    return texts


def compose_prompt(doc, task_text, cls, run, tmp):
    """The member body, the task block, and what qargi recorded for the run. A block whose prepared header (block_header: before TASK, never the task's text)
    carries the run's contract for its class and states each path in a line of its own as qargi wrote them (the task block of prepare does), with no other
    line for any path field (header_paths: exactly the recorded lines, in their order), is given as it is, and the footer names the class only: the contract
    and the paths are said once. Any other block (one given with --task FILE, written by hand, quoting the paths in its task, or with a second line for a path
    field, such as a stale OUT: in a profile) gets the run's contract for its class before it and the recorded paths after it, so a task text never stands
    for them and a member is never left to choose between two values."""
    contract = run_contract(run, cls)
    head = block_header(task_text)
    text = "\n".join(head) if head is not None else ""
    if head is not None and header_paths(head) == block_paths(run, tmp) and all(t in text for t in contract):
        pre = ""
        rec = "CLASS=%s\nThe paths are the block's RUN_DIR, CLONE, OUT, TMP and GIT lines, before TASK." % cls
    else:
        pre = "\n\n## Contract of this run (class %s)\n\n" % cls + "\n\n".join(contract)
        rec = "\n".join(["CLASS=" + cls, "RUN_DIR=" + run, "CLONE=" + os.path.join(run, "clone"), "OUT=" + os.path.join(run, "out"),
                         "TMP=" + tmp, "GIT=" + os.path.join(run, "git")])
    return (member_body(doc) + pre + "\n\n## Task block\n\n" + task_text.rstrip("\n") +
            "\n\n## Recorded by qargi for this run (these, not the task text, say the class and the paths)\n\n" + rec + "\n")


# ---- the process --------------------------------------------------------------------------------------------------------------------

def child_env(run, tmp, passed, home=None):
    env = {"HOME": os.path.join(run, "home"), "PATH": clean_path(), "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "TZ": "UTC", "TERM": "dumb", "TMPDIR": tmp,
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_SSH_COMMAND": "false", "GIT_TERMINAL_PROMPT": "0",
           "GIT_ASKPASS": "false", "GIT_AUTHOR_NAME": "qargi", "GIT_COMMITTER_NAME": "qargi",
           "GIT_AUTHOR_EMAIL": "qargi@example.invalid", "GIT_COMMITTER_EMAIL": "qargi@example.invalid", "GIT": os.path.join(run, "git"),
           "QARGI_MEMBER_RUN": run}
    for n in passed:
        if n in os.environ:
            env[n] = os.environ[n]
    if home:
        env[home["env"]] = home["path"]
    return env


# ---- the run home (dispatch.home) -----------------------------------------------------------------------------------------------------

def plan_home(disp, run, runtime, doc=None):
    """None, or what the run home of dispatch.home is: {env, dir, path, links: [(to, source)], missing: [to]}. The rules are provider.home_problems;
    a source is taken when it is a regular file whose real path is still under the user's home, outside qargi's directories, the credential
    stores home_link_problem refuses and the directory of the user's own sessions (provider.home_source_problem: a source that does not exist,
    is not a regular file or lies there refuses the run, exit 2, with the way to make one), a link to elsewhere being followed, then checked.
    Nothing is made here."""
    h = disp.get("home")
    if h is None:
        return None
    argv0 = disp["argv"][0] if isinstance(disp.get("argv"), list) and disp["argv"] and isinstance(disp["argv"][0], str) else None
    bad = P.home_problems(h, disp.get("env_pass") if isinstance(disp.get("env_pass"), list) else (), command=argv0)
    if bad:
        fail("%s of %s" % (bad[0], runtime))
    why = P.home_source_problem(doc if doc is not None else {"dispatch": disp}, runtime)
    if why:
        fail(why)
    home = os.path.realpath(os.path.expanduser("~"))
    links, copies, missing, notes = [], [], [], []
    for ln in h.get("link", []):
        src = os.path.join(home, ln["from"][2:])
        if not os.path.lexists(src):
            missing.append(ln["to"])
            continue
        real, why = source_problem(src)
        if why:                                          # the message names the link, never where its source resolves to
            fail("dispatch.home.link of %s: the source of '%s' is refused: %s" % (runtime, ln["to"], why))
        if "private" in ln:
            copies.append((ln["to"], real))              # a private copy: made from this real file when the run starts, never a link
        else:
            links.append((ln["to"], real))               # the link will point at the real file checked here, never at a path that may be a link by then
    # the runtime's own variable set in the lead's environment to another directory: the run home's links come from the sources the definition names,
    # so a sign-in kept in that other directory is not linked (said, never the value)
    mine = os.environ.get(h["env"])
    froms = {os.path.realpath(os.path.dirname(os.path.join(home, ln["from"][2:]))) for ln in h.get("link", [])}
    if mine and froms and os.path.realpath(os.path.expanduser(mine)) not in froms:
        notes.append("%s is set in your environment to another directory than the one the run home's links come from (%s): the run links %s from there, "
                     "and a sign-in kept in the directory %s names is not used" % (h["env"], ", ".join(sorted({os.path.dirname(ln["from"]) for ln in h.get("link", [])})),
                                                                                   ", ".join(ln["from"] for ln in h.get("link", [])), h["env"]))
    return {"env": h["env"], "dir": h["dir"], "path": os.path.join(run, "home", h["dir"]), "links": links, "copies": copies, "missing": missing, "notes": notes, "start": {},
            "private": {ln["to"]: ln["private"] for ln in h.get("link", []) if "private" in ln}, "copied": [], "copy_sum": {}, "copy_len": {}, "expires": {}, "refreshed": {}, "refresh_tried": set(), "locked": set(),
            "residue": [], "declared": [ln["from"] for ln in h.get("link", [])], "from": {ln["to"]: ln["from"] for ln in h.get("link", [])},
            "doc": doc if doc is not None else {"dispatch": disp}, "runtime": runtime, "run": run, "project": None, "wait": None}


def source_problem(src):
    """(real path, None) for a source of a run home's link that may be linked, or (real path, why not): its real path must be
    under the user's home, outside qargi's directories and the credential stores home_link_problem refuses, and a regular file."""
    home = os.path.realpath(os.path.expanduser("~"))
    mine = [os.path.realpath(d) for d in (paths.conf(), paths.state())]
    real = os.path.realpath(src)
    rel = os.path.relpath(real, home)
    if rel == ".." or rel.startswith(".." + os.sep):
        return real, "it resolves outside the home"
    if P.home_link_problem("~/" + rel) or any(real == m or real.startswith(m + os.sep) for m in mine):
        return real, "it resolves into qargi's own directories or a credential store that is never linked"
    if not os.path.isfile(real):
        return real, "it is not a regular file"
    return real, None


MAX_SIGNIN = 1 << 20      # the bound of a source digest_of reads (a larger one is not compared)


def digest_of(path):
    """The sha256 of the file at path (followed, as the runtime reads it through the link), read in memory only and never printed or recorded; None
    when it is not a regular file of at most MAX_SIGNIN bytes."""
    import hashlib
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_SIGNIN:
            return None
        h = hashlib.sha256()
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            h.update(chunk)
        return h.hexdigest()
    finally:
        os.close(fd)


O_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def home_dir_fd(run, home, create):
    """A descriptor of RUN/home/DIR, opened part by part without following a link (a member can write the run directory: a link planted as
    RUN/home or as a part of DIR is refused, never followed). create: make the parts that are missing. None when a part is missing and
    create is off, or a part is not a plain directory (a refusal when create is on)."""
    fd = os.open(run, O_DIR)
    try:
        for part in ["home"] + home["dir"].split("/"):
            if create:
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            try:
                nfd = os.open(part, O_DIR, dir_fd=fd)
            except OSError as e:
                if create:
                    fail("the run home %s cannot be made: %s is not a plain directory of the run (%s)" % (home["path"], part, e.strerror or e))
                return None
            os.close(fd)
            fd = nfd
        return os.dup(fd)
    finally:
        os.close(fd)


LOCK_NAME = ".qargi-run.lock"   # beside the real file of a link's source: one run at a time holds it
LOCK_POLL = 0.25               # seconds between two tries while another run holds it


def lock_files(home):
    """The lock files of the run home: one beside the real file of each link's source (the directory the runtime refreshes the sign-in in), once
    each, in a fixed order so two runs never wait for each other."""
    return sorted({os.path.join(os.path.dirname(os.path.realpath(src)), LOCK_NAME) for _, src in home["links"]})


def lock_name(path, home, runtime):
    """The lock file as the definition declares its directory (~/PATH): a printed notice names no real path."""
    for ln in home.get("declared", []):
        if os.path.realpath(os.path.join(os.path.realpath(os.path.expanduser("~")), os.path.dirname(ln)[2:])) == os.path.dirname(path):
            return os.path.join(os.path.dirname(ln), LOCK_NAME)
    return LOCK_NAME


LOCK_RETRIES = 5               # how many times a lock file that was replaced under the run is opened again before the run is refused


def same_file(fd, path):
    """Is the open descriptor fd still the file at path (st_dev and st_ino of fstat against lstat)? False when the path is gone, is another file, or a link."""
    try:
        a, b = os.fstat(fd), os.lstat(path)
    except OSError:
        return False
    return (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino)


def run_slug(home):
    """The slug of the run the home belongs to, as the lead's registry records it (else the run directory's name): what the lane record and the notes of a waiting
    run call it."""
    run = home.get("run")
    slug = registry_line(run).get("slug") if run else None
    return LN.plain(slug if isinstance(slug, str) and slug else os.path.basename(run or "")) or "unknown"


def lane_busy(home, runtime, shown, d, wait):
    """The refusal lane-busy (the catalogue's text; exit 1): the lock was still held when the wait the run asked for (--wait SECONDS) ended. It names the lock as the
    definition declares it, the wait, the holder from the lane record (lead and run, or unknown) and for how long it has held it."""
    who, age = LN.holder_brief(d)
    plain = ("the lane %s of %s member runs is held by %s (for %d s) and the wait of %d s ended: no member is started, and the run left no record; "
             "start it again when the lane is free (qargi local list --lanes shows who holds it)" % (shown, runtime, who, age, wait))
    buf = io.StringIO()
    try:
        refusal.refuse("lane-busy", [("name", runtime), ("lock", shown), ("wait", str(wait)), ("holder", who), ("age", str(age))],
                       verb="local run", project=home.get("project") or "", out=buf)
    except RF.Defect:
        return Stop(plain, 1)
    return Refused(plain, buf.getvalue())


def foreign_holder(d):
    """Does the lane record beside the lock in directory d name a holder that is alive and is not this process (its runner, or its member when the runner is gone)? The
    flock is the authority, but a lock file that was replaced while a run held it is a new file nobody holds: the record, which the holder keeps beside it until it lets go,
    is the only trace left of that holder."""
    rec = LN.read_record(d)
    if rec is None or LN.holder_state(rec) == "gone":
        return False
    mine = LN.me()
    return not (rec["runner"] and rec["runner"]["pid"] == mine["pid"] and rec["runner"]["start"] == mine["start"])


def take_flock(fd, d, again=0):
    """Try the exclusive flock on the open lock file fd (never waits): True when it is held now, and no other live run is recorded as the holder of the lane in
    directory d; False when another process holds it, or when the file was replaced under a run that still holds the old one (foreign_holder), in which case the flock
    taken here is let go again so that it holds up nobody. `again` more tries are made, SQ.PAUSE seconds apart, when the flock is refused (SQ.try_flock): the
    first try and the end of a --wait bound use SQ.RETRIES of them, for a probe of `qargi local list --lanes` (lib/lane.py probe) can hold the lock at that very moment."""
    try:
        taken = SQ.try_flock(fd, again)
    except SQ.QueueError as e:
        fail("lane: %s" % e)   # QueueError says what could not be done ("cannot take the lock: ..."): said once
    if not taken:
        return False
    if foreign_holder(d):
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    return True


def my_turn(d, waited, queued):
    """May this run try the flock of the lane in directory d? Runs wait in the order they began (the waiters' files of lib/lane.py; one of a process that is gone is
    ignored) and only the first of them polls the flock, so the lock goes to the run that has waited longest and the place a waiter prints is the order they start in.
    waited: this run has found the lane busy; queued: it has made its waiter file (without one it polls whenever it likes). A run that has not waited yet goes ahead
    only when nobody waits."""
    ws = LN.waiters(d)
    if not waited:
        return not ws
    return not queued or not ws or all(w["pid"] != os.getpid() for w in ws) or ws[0]["pid"] == os.getpid()


def lock_one(path, home, runtime, sig, kind="run"):
    """Hold an exclusive flock on the lock file `path` (one of lock_files, or the one beside a private link's source): the descriptor, until it is closed. A run
    that finds it held says so (a note on standard error, with the holder from the lane record and, when several wait, its place in the queue) and waits for it,
    a signal ending the wait (Interrupted); with home["wait"] (--wait SECONDS) the wait is bounded (for the lock of a refresh only until the run is recorded, home["recorded"]: lane-busy says that no attempt was recorded), from the moment this is called and not again after each file that was
    replaced, and its end is the refusal lane-busy, 0 meaning no wait at all.
    The file is made when it is missing (mode 600) and never followed when it is a link; a directory that cannot be written is a refusal (exit 2), never a run
    without the lock. The lock is only the lock when the descriptor is still the file at the path: a file deleted or replaced while this run waited for it (the
    one it waited on is then nobody's) is closed and the path opened again, at most LOCK_RETRIES times, with a note, and then the run is refused. A run that opens
    the path after a holder's file was replaced finds a new, free file: the holder is then seen only by the lane record beside the lock, so a flock that succeeds
    while the record names another live holder (foreign_holder) is let go again and the run waits, or is refused as lane-busy, as for a held lock; the member
    keeps the descriptor too (take_lock). Once held, the lane record (lib/lane.py) names this run beside the lock; the caller removes it (lane_clear) before it lets the lock go."""
    shown = lock_name(path, home, runtime)
    d = os.path.dirname(path)
    wait = None if kind == "refresh" and home.get("recorded") else home.get("wait")   # once the attempt is recorded lane-busy would be untrue: a refresh then waits without a bound
    waited, waiter, t_wait = False, None, None
    end = None if wait is None else time.monotonic() + wait          # once, here: a file replaced under the wait does not start the wait again
    try:
        for _ in range(LOCK_RETRIES + 1):
            try:
                fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
            except OSError as e:
                fail("%s member runs that share the sign-in run one at a time and an unlocked run is never started: the lock file %s cannot be made or opened (%s); "
                     "make its directory writable for you" % (runtime, shown, e.strerror or e))
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    fail("the lock file %s is not a regular file; remove it" % shown)
                # a run that finds others waiting queues behind them. The first try is repeated, also with --wait 0: a probe of `local list --lanes` may hold the lock
                # at that very moment, and is no holder to wait for or to be refused by
                busy = (wait != 0 and not my_turn(d, waited, waiter is not None)) or not take_flock(fd, d, SQ.RETRIES)
                if busy:
                    if wait == 0:
                        raise lane_busy(home, runtime, shown, d, 0)
                    if not waited:
                        waited, t_wait = True, time.monotonic()
                        waiter = LN.add_waiter(d, runtime, run_slug(home))
                        wait_note(home, PE.now())
                        print("qargi: note: another %s member run holds the lock %s (one run at a time per sign-in); waiting for it to end" % (runtime, shown),
                              file=sys.stderr, flush=True)
                        ahead, total = LN.position(d)
                        print("qargi: note: %s%s" % (LN.holder_line(d), "; you are number %d of %d waiting" % (ahead + 1, total) if total > 1 else ""), file=sys.stderr, flush=True)
                    sig.armed = True
                    try:
                        while not (my_turn(d, True, waiter is not None) and take_flock(fd, d)):
                            if end is not None and time.monotonic() >= end:
                                if my_turn(d, True, waiter is not None) and take_flock(fd, d, SQ.RETRIES):     # the last poll may have met a probe of `local list --lanes`
                                    break
                                raise lane_busy(home, runtime, shown, d, wait)
                            time.sleep(LOCK_POLL)
                    finally:
                        sig.armed = False
                    sig.check()
                if same_file(fd, path):
                    if waited:
                        print("qargi: note: the lock %s is free; the run starts" % shown, file=sys.stderr, flush=True)
                    LN.write_record(d, runtime, kind, run_slug(home))
                    return fd
            except BaseException:
                os.close(fd)
                raise
            os.close(fd)                                 # the file at the path is not the one that was locked: it was deleted or replaced meanwhile
            print("qargi: note: the lock file %s was replaced or removed while this run took it; taking the file that is there now" % shown, file=sys.stderr, flush=True)
        fail("the lock file %s was replaced %d times while this run took it; something keeps removing it (the sign-in lock is never started without): "
             "look at the directory, then start the run again" % (shown, LOCK_RETRIES + 1))
    finally:
        LN.remove_waiter(waiter)
        if t_wait is not None:                                       # the seconds this run spent waiting for a lock: not the run's own (run_started)
            home["lock_wait_s"] = home.get("lock_wait_s", 0.0) + (time.monotonic() - t_wait)
            wait_note(home, None)


def wait_note(home, since):
    """Tell the start record of the run (home["on_wait"], set by run_started once the record exists) that the run begins to wait for a lock (since: its UTC time stamp)
    or has stopped waiting (None). Advisory: the flock is the authority, and a record that cannot be written is no reason to stop the run."""
    hook = home.get("on_wait")
    if hook is not None:
        try:
            hook(since)
        except (OSError, Stop):
            pass


def take_lock(home, runtime, sig):
    """Hold an exclusive flock on each lock file of the run home (lock_files) until release_lock: the runs that share a sign-in run one at a time,
    for a runtime refreshes the sign-in it was given, and two runs refreshing one file race on its token. Returns the open files; the paths held are
    home["locked"], so the refresh of a private link (refresh_signin) does not ask for a lock this run holds already."""
    held = []
    try:
        for path in lock_files(home):
            held.append(lock_one(path, home, runtime, sig))
            home.setdefault("locked", set()).add(path)
            home.setdefault("lockfds", {})[path] = held[-1]
    except BaseException:
        lane_clear(home)
        release_lock(held)
        raise
    return held


def lane_clear(home):
    """Remove the lane record this run wrote beside each lock it holds (home["locked"]), while it still holds them; the set (and the descriptors kept for the refresh
    child, home["lockfds"]) is emptied."""
    for path in sorted(home.get("locked") or ()):
        LN.clear_record(os.path.dirname(path))
    home["locked"] = set()
    home["lockfds"] = {}


def release_lock(held):
    """Close the lock descriptors and empty the list (so a list shared by the caller that took them and the run that releases them is closed once): the flock
    goes with the descriptor, once the member that was given it has ended too."""
    while held:
        try:
            os.close(held.pop())
        except OSError:
            pass


def recheck_source(home, to, real):
    """The refusal (exit 2) unless the source of the link `to` is, now, what plan_home checked: it passes the same rules (provider.home_source_problem,
    source_problem) and its real path is still `real`, the path the link is made to point at. A run waits for the lock without a bound, and the file
    at the declared path can be replaced in that time (by a link to the user's own sign-in, say): a check made before the wait says nothing about
    what a link made after it reaches. The message names the declared path, never a real one."""
    why = P.home_source_problem(home["doc"], home["runtime"])
    if why:
        fail(why)
    frm = home["from"][to]
    now, bad = source_problem(os.path.join(os.path.realpath(os.path.expanduser("~")), frm[2:]))
    if bad:
        fail("dispatch.home.link of %s: the source of '%s' is refused: %s" % (home["runtime"], to, bad))
    if now != real:
        fail("the sign-in %s for %s member runs resolves elsewhere than when the run was planned (it changed while the run waited for the lock, or "
             "after the plan); nothing is linked. Start the run again" % (frm, home["runtime"]))


def dig(doc, path):
    """(True, value) of the dotted path in a JSON object, else (False, None): each part must be a key of an object."""
    cur = doc
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return False, None
        cur = cur[part]
    return True, cur


def jwt_exp(value):
    """The exp claim (seconds since the epoch) of a JWT, read from its payload without checking a signature; None when the text is no JWT with a finite
    number there. The token is read in memory only: nothing of it is printed or recorded."""
    parts = value.split(".") if isinstance(value, str) else []
    if len(parts) != 3 or not parts[1]:
        return None
    try:
        exp = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4))).get("exp")
    except (ValueError, AttributeError, TypeError):
        return None
    return exp if isinstance(exp, (int, float)) and not isinstance(exp, bool) and exp == exp and abs(exp) < 1e12 else None


def login_hint(home, to):
    """The command that signs in again for the declared source of the link `to` (VAR=DIR COMMAND login), from the definition's own data."""
    disp = home["doc"].get("dispatch") if isinstance(home["doc"], dict) else None
    argv = disp.get("argv") if isinstance(disp, dict) else None
    cmd = argv[0] if isinstance(argv, list) and argv and isinstance(argv[0], str) else home["runtime"]
    return P.login_command({"env": home["env"]}, home["from"][to], cmd)


def signin_margin(home, to):
    """The seconds a private copy's token must outlast the run's bound by: expiry.margin_seconds of the link's declaration, else provider.PRIVATE_MARGIN."""
    return home["private"][to]["expiry"].get("margin_seconds", P.PRIVATE_MARGIN)


def signin_refusal(home, to, left, plan, cause=None):
    """The refusal runtime-signin-expiring (the catalogue's text; exit 1): the copy's token ends before the run could. It names the declared path, the seconds
    left, the bound used and where it comes from, the margin, whether the bound alone is longer than the time left, and the login that makes a new sign-in;
    never a value. cause refresh-failed: the sign-in was refreshed once, or could not be, and still does not last."""
    frm, bound, margin = home["from"][to], plan["timeout_s"], signin_margin(home, to)
    cause = cause or ("bound-exceeds" if bound > left else "margin")        # refresh-failed: the run's refresh (refresh_signin) did not make the token last
    plain = ("the sign-in %s for %s member runs ends in %d s, less than the run's bound of %d s (set by %s) plus a margin of %d s (%s): no member is started; "
             "sign in again for members with %s, then start the run again" % (frm, home["runtime"], max(left, 0), bound, plan["timeout_from"], margin, cause, login_hint(home, to)))
    buf = io.StringIO()
    try:
        refusal.refuse("runtime-signin-expiring", [("name", home["runtime"]), ("path", frm), ("left", str(max(left, 0))), ("bound", str(bound)),
                                                   ("bound_from", plan["timeout_from"]), ("margin", str(margin)), ("cause", cause), ("login", login_hint(home, to))],
                       verb="local run", project=plan["project"], out=buf)
    except RF.Defect:
        return Stop(plain, 2)
    return Refused(plain, buf.getvalue())


def read_source(home, to, src):
    """The bytes of the source of the private link `to`, read once from one open descriptor (never twice, so a source another program writes in place is at
    worst a half file that does not parse, a refusal, and never a half file in the run home). Checked again first (recheck_source)."""
    recheck_source(home, to, src)
    frm = home["from"][to]
    fd = None
    try:
        fd = os.open(src, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            fail("the sign-in %s for %s member runs is not a regular file; nothing is copied" % (frm, home["runtime"]))
        data = b""
        while len(data) <= MAX_SIGNIN:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            data += chunk
    except OSError as e:
        fail("the sign-in %s for %s member runs cannot be read (%s); nothing is copied" % (frm, home["runtime"], e.strerror or e))
    finally:
        if fd is not None:
            os.close(fd)
    if len(data) > MAX_SIGNIN:
        fail("the sign-in %s for %s member runs is larger than %d bytes; nothing is copied" % (frm, home["runtime"], MAX_SIGNIN))
    return data


def load_copy(home, to, src):
    """(the bytes of the private copy `to`, the seconds its token has left): the source read once (read_source), parsed, the placeholders put in, the expiry
    read from the value the source has at expiry.path (before the placeholders, so the order of `set` cannot hide it). A source that is not a JSON object, lacks
    a path or holds no token with an expiry is a refusal (exit 2) that names the declared path, never a value."""
    frm, spec = home["from"][to], home["private"][to]
    how = "sign in again for members with %s" % login_hint(home, to)
    data = read_source(home, to, src)
    try:
        doc = json.loads(data.decode("utf-8"))
    except ValueError:
        doc = None
    if not isinstance(doc, dict):
        fail("the sign-in %s for %s member runs is not a JSON object, which a private copy needs (a program may be writing it; try again, or if it is damaged, %s); "
             "nothing is copied" % (frm, home["runtime"], how))
    path = spec["expiry"]["path"]
    ok, value = dig(doc, path)                           # the expiry is read from the source as read, before any placeholder is put in
    exp = jwt_exp(value) if ok else None
    for sp, text in spec["set"].items():
        parent, _, key = sp.rpartition(".")
        ok, at = dig(doc, parent) if parent else (True, doc)
        if not ok or not isinstance(at, dict):
            fail("the sign-in %s for %s member runs has no object at %s, where the private copy puts its placeholder; nothing is copied. %s" % (
                frm, home["runtime"], parent, how[0].upper() + how[1:]))
        at[key] = text
    if exp is None:
        fail("the sign-in %s for %s member runs has no token with an expiry at %s (%s); nothing is copied. %s" % (
            frm, home["runtime"], path, spec["expiry"]["encoding"], how[0].upper() + how[1:]))
    return (json.dumps(doc, indent=2) + "\n").encode("utf-8"), int(exp - time.time())


def prepare_copies(home, plan, sig=None):
    """For each private link of the run home ({to: bytes}): the copy and the seconds its token has left (load_copy; kept in home["expires"], never the token),
    which must be at least the run's own bound (plan timeout_s) plus the margin of the declaration, else the refusal runtime-signin-expiring. With sig (the
    runner) and a link that declares private.refresh, a token that would not last is refreshed once (refresh_signin) and read again; a second time in one run
    it is not refreshed again, the refusal has the cause refresh-failed. Nothing is made here."""
    out = {}
    for to, src in home["copies"]:
        data, left = load_copy(home, to, src)
        need = plan["timeout_s"] + signin_margin(home, to)
        if left < need and "refresh" in home["private"][to]:
            if to in home["refresh_tried"]:
                raise signin_refusal(home, to, left, plan, "refresh-failed")
            if sig is not None:
                data, left = refresh_signin(home, to, src, plan, sig, data, left, need)
        if left < need:
            raise signin_refusal(home, to, left, plan)
        home["expires"][to] = left
        out[to] = data
    return out


def refresh_argv(home, plan, spec, exe=None):
    """The argv of the refresh command: the command the run itself starts (exe, the resolved plan exe, and the prefix of its launch record: the pinned
    script; the declared word when no exe is given), the other elements with {model} (the definition's default model) filled in and {scratch} (the
    working directory, set by the caller) left for it to fill."""
    name = models_values(home["runtime"], None, None, plan["project"])[0]
    head = [exe, *plan.get("prefix", [])] if exe else [spec["argv"][0]]
    return head + [a.replace("{model}", name) for a in spec["argv"][1:]]


def refresh_note(home, why):
    print("qargi: note: the refresh of the sign-in of %s failed (%s); the sign-in is as the command left it" % (home["runtime"], why), file=sys.stderr, flush=True)


def refresh_signin(home, to, src, plan, sig, data, left, need):
    """The sign-in of the private link `to` would not last the run: take the lock beside its source (the one a plain link uses, unless this run holds it
    already), read the source again (another run may have refreshed it while this one waited: when it lasts now, the lock is released and the run goes
    on), else run the declared command once (private.refresh), read the source again and release the lock. The refresh child is given the descriptor of the lock
    (pass_fds: the one taken here, or the one this run holds already) and the lane record names it as the member, so a runner killed with SIGKILL leaves the lane
    held until the refresh ends, as it does for the member of a run. The command makes the runtime use, and so refresh, the
    real sign-in: its variable (dispatch.home.env) names the directory of the source, the prompt is its standard input, its output is discarded and never
    printed (it can carry tokens), it runs in a scratch directory of its own with the environment a member run gets, and is stopped when it outlives timeout_seconds
    or the runner is signalled. Returns the new (copy bytes, seconds left); a command that fails or times out, one that leaves a process of its group that cannot be
    stopped (the result is then not read, and the record of the lane stays), a source it leaves unchanged and a token that still
    does not last (the larger of need and min_remaining_seconds) are the refusal runtime-signin-expiring with the cause refresh-failed. Never more than once for a link
    in one run (home["refresh_tried"]). home["refreshed"][to] says whether the command ran and made the token last; nothing else of it is kept or printed."""
    spec = home["private"][to]["refresh"]
    frm = home["from"][to]
    home["refresh_tried"].add(to)
    lock = os.path.join(os.path.dirname(os.path.realpath(src)), LOCK_NAME)
    fd = None if lock in home["locked"] else lock_one(lock, home, home["runtime"], sig, "refresh")
    scratch, named, survivors, reader = None, False, 0, None
    try:
        data2, left2 = load_copy(home, to, src)          # another run may have refreshed it while this one waited
        if left2 >= need:
            return data2, left2
        tmp = (plan.get("env") or {}).get("TMPDIR")
        if tmp and launch_tmp(A.Store(home["run"]), home["run"]) != tmp:   # the scratch lies in TMP: a TMP that is not the directory prepare made (a replaced one, a link) gets nothing written in it
            fail("the TMP of %s is not the one this launch was made for; the sign-in is not refreshed" % home["run"])
        print("qargi: refreshing the sign-in of %s (expires in %d s)" % (home["runtime"], max(left2, 0)), file=sys.stderr, flush=True)
        before = digest_of(src)
        scratch = tempfile.mkdtemp(prefix="qargi-refresh.", dir=tmp if tmp and os.path.isdir(tmp) else None)
        work = os.path.join(scratch, "work")
        for d in (work, os.path.join(scratch, "home"), os.path.join(scratch, "tmp")):
            os.mkdir(d, 0o700)
        env = child_env(scratch, os.path.join(scratch, "tmp"), plan["env_pass"], {"env": home["env"], "path": os.path.dirname(os.path.realpath(src))})
        env.pop("GIT", None)
        argv = [a.replace("{scratch}", work) for a in refresh_argv(home, plan, spec, plan["exe"])]
        with open(os.path.join(scratch, "prompt"), "w", encoding="utf-8") as pf:
            pf.write(spec["prompt"] + "\n")
        why = None
        keep = [x for x in (fd if fd is not None else (home.get("lockfds") or {}).get(lock),) if x is not None]   # the lock this run holds: the refresh keeps it too
        try:
            with open(os.path.join(scratch, "prompt"), "rb") as sin:
                proc, reader = start_runtime(plan, argv, stdin=sin, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                             locks=keep, refresh=(work, env, src))
        except OSError as e:
            proc, why = None, "the command could not be started: %s" % (e.strerror or e)
        if proc is not None:
            LN.set_member(os.path.dirname(lock), proc.pid)           # the lane record names the refresh as the member while it runs
            named = True
            try:
                sig.armed = True
                sig.check()
                proc.wait(timeout=spec["timeout_seconds"])
                code = runtime_exit(proc, reader)
                sig.armed = False
                if group_left(proc.pid):
                    survivors = kill_group(proc)
                if code != 0:
                    why = "the command exited with status %d" % code
            except subprocess.TimeoutExpired:
                sig.armed = False
                survivors = kill_group(proc)
                why = "the command did not end in %d s" % spec["timeout_seconds"]
            except BaseException:
                sig.armed = False
                survivors = kill_group(proc)
                raise
            finally:
                sig.armed = False
            if survivors:
                why = "the command left %s that could not be stopped (the lane stays held until they end)" % ("a process" if survivors == 1 else "processes")
        if survivors:                                    # the result is not read nor accepted while a process of the command runs: it may still be writing the sign-in
            data3, left3 = None, left2
        else:
            data3, left3 = load_copy(home, to, src)
        if why is None and digest_of(src) == before:
            why = "the command left the sign-in file as it was"
        if why is None and left3 < max(need, spec.get("min_remaining_seconds", 0)):
            why = "the token it left ends in %d s, less than the %d s the run needs" % (max(left3, 0), max(need, spec.get("min_remaining_seconds", 0)))
        if why is not None:
            refresh_note(home, why)
            raise signin_refusal(home, to, left3, plan, "refresh-failed")
        home["refreshed"][to] = True
        return data3, left3
    finally:
        if reader is not None:
            os.close(reader)
        if scratch:
            shutil.rmtree(scratch, ignore_errors=True)
        if fd is not None:
            if not survivors:                                        # a process of the command that is left holds the lock: its record stays and names it
                LN.clear_record(os.path.dirname(lock))
            os.close(fd)
        elif named and not survivors:
            LN.set_member(os.path.dirname(lock), None)               # the lock is this run's own and goes on: the refresh is over


def private_record(home):
    """What dispatch.json says of the private copies: [{to, set (the dotted paths, never the texts), expires_in_seconds (when the run started), sha256 (of the
    copy as written), refreshed}]; no value."""
    out = []
    for to, _ in home["copies"]:
        one = {"to": to, "set": sorted(home["private"][to]["set"])}
        if to in home["expires"]:
            one["expires_in_seconds"] = home["expires"][to]
        one["refreshed"] = home["refreshed"].get(to, False)   # whether this run refreshed the real sign-in (private.refresh); never a value
        if to in home["copy_sum"]:
            one["sha256"] = home["copy_sum"][to]         # of the copy as written, so a copy renamed in the run home is found again (local list, verify)
        out.append(one)
    return out


def make_copies(fd, home, data):
    """Write each private copy as a regular file of the run home (the descriptor fd of RUN/home/DIR): mode 600, made exclusively and never through a link
    (a file or link an earlier run left in its place is removed by its name first; a directory is a refusal). The names made go to home["copied"] as they are
    made, so a failure part way is cleaned by clear_home; the sha256 of what was written stays in memory to tell a changed copy at the end."""
    import hashlib
    for to, _ in home["copies"]:
        try:
            st = os.lstat(to, dir_fd=fd)
        except FileNotFoundError:
            st = None
        if st is not None:
            if stat.S_ISDIR(st.st_mode):
                fail("%s is in the run home and is a directory; remove it, or the run is refused" % os.path.join(home["path"], to))
            os.unlink(to, dir_fd=fd)                     # a name only: an earlier run's copy (or a link a member put there) is replaced, never followed
        cfd = os.open(to, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=fd)
        home["copied"].append(to)
        try:
            body = memoryview(data[to])
            while body:
                body = body[os.write(cfd, body):]
            os.fchmod(cfd, 0o600)
        finally:
            os.close(cfd)
        home["copy_sum"][to] = hashlib.sha256(data[to]).hexdigest()
        home["copy_len"][to] = len(data[to])


def make_home(run, home, data=None):
    """Make RUN/home/DIR and its links (and the private copies of data, prepare_copies); the names linked. A link that an earlier run left there is replaced; anything else in its place is a refusal.
    Called with the lock held (take_lock), so each source is checked again here, after any wait, and linked by the real path planned, never by a
    path that may have become a link since the first check."""
    for to, src in home["links"]:
        recheck_source(home, to, src)
    fd = home_dir_fd(run, home, True)
    made = []
    try:
        for to, src in home["links"]:
            try:
                st = os.lstat(to, dir_fd=fd)
            except FileNotFoundError:
                st = None
            if st is not None:
                if not stat.S_ISLNK(st.st_mode):
                    fail("%s is in the run home and is not a link qargi made (a file a runtime wrote there in a run that did not end, or a member's); "
                         "remove it, or the run is refused" % os.path.join(home["path"], to))
                os.unlink(to, dir_fd=fd)
            recheck_source(home, to, src)                # again, the moment before the link is made
            home["start"][to] = (src, digest_of(src))    # what the source was when the run started: in memory only
            os.symlink(src, to, dir_fd=fd)
            made.append(to)
        if home.get("copies"):
            make_copies(fd, home, data or {})
    except BaseException:
        try:
            clear_home(run, home, made)
        except BaseException:
            home["cleanup_failed"] = True  # the start failure stays primary; planned links remain observable
        raise
    finally:
        os.close(fd)
    return made


def sweep_home(run, home, names):
    """The run home is not the directory the run made (moved away, or replaced by a link): the links qargi made (a link whose target is the source of
    one of names) are looked for anywhere under RUN/home, without following a link or entering one, and removed. Notes that say what was found where,
    and what could not be: a link moved out of RUN/home is not seen, so it is never said to be gone."""
    srcs = {src for to, src in home["links"] if to in names}
    found, kept = [], []
    try:
        top = sub_fd(run, "home")
    except OSError:
        return ["the run home %s is gone and so is %s: the link%s qargi made (%s) cannot be looked for; if the member moved %s out of the run "
                "directory, it is still there" % (home["path"], os.path.join(run, "home"), "s" if len(names) > 1 else "", ", ".join(names), "them" if len(names) > 1 else "it")]
    try:
        for dirpath, dirnames, filenames, dfd in os.fwalk(".", dir_fd=top, follow_symlinks=False):
            for n in dirnames + filenames:
                try:
                    if stat.S_ISLNK(os.lstat(n, dir_fd=dfd).st_mode) and os.readlink(n, dir_fd=dfd) in srcs:
                        os.unlink(n, dir_fd=dfd)
                        found.append(os.path.normpath(os.path.join(run, "home", dirpath, n)))
                except OSError:
                    kept.append(os.path.normpath(os.path.join(run, "home", dirpath, n)))
    finally:
        os.close(top)
    what = "gone" if not os.path.lexists(home["path"]) else "a link the member put there, left in place and not followed" if os.path.islink(home["path"]) \
        else "not a plain directory"
    notes = ["the run home %s is not the directory the run made (%s)" % (home["path"], what)]
    if found:
        notes.append("the link%s qargi made %s found under %s and removed: %s" % ("s" if len(found) > 1 else "", "were" if len(found) > 1 else "was",
                                                                                  os.path.join(run, "home"), ", ".join(found)))
    if len(found) < len(names):
        notes.append("%d link%s qargi made (%s) %s not found under %s: if the member moved it out of there it is still there; qargi local clean %s "
                     "removes the run directory" % (len(names) - len(found), "s" if len(names) - len(found) > 1 else "", ", ".join(names),
                                                     "was" if len(names) - len(found) == 1 else "were", os.path.join(run, "home"), run))
    for p in kept:
        notes.append("%s could not be checked or removed" % p)
    return notes


def clear_home(run, home, names):
    """Remove the links of the run home (names), without following a link; notes for what was not as it was left: a source written through its link,
    a file in place of a link (the runtime replaced it: kept as NAME.from-run, keep_replacement), or a run home a member replaced."""
    notes = []
    copies = home.get("copied", [])
    if not names and not copies:
        return notes
    fd = home_dir_fd(run, home, False)
    if fd is None:
        if copies:
            notes.append("the run home %s is gone or not the directory the run made, so the private cop%s %s could not be looked for; %s still in the run "
                         "directory if the member moved it (qargi local clean removes the run directory)" % (home["path"], "ies" if len(copies) > 1 else "y",
                         ", ".join(copies), "they are" if len(copies) > 1 else "it is"))
            home["copied"] = []
        return notes + (sweep_home(run, home, names) if names else [])
    try:
        for to in copies:
            notes += clear_copy(fd, to, home, run)
        home["copied"] = []
        for to in names:
            src = dict(home["links"]).get(to)
            real0, sum0 = home["start"].get(to, (None, None))
            try:
                st = os.lstat(to, dir_fd=fd)
            except FileNotFoundError:
                notes.append("%s was removed from the run home during the run (by the runtime or the member); its source is untouched" % to)
                continue
            if stat.S_ISLNK(st.st_mode):
                target = os.readlink(to, dir_fd=fd)
                os.unlink(to, dir_fd=fd)                 # the name only: what it points to is untouched
                if target != src:
                    notes.append("%s in the run home pointed elsewhere at the end of the run; the link is removed, what it pointed to is untouched" % to)
                elif sum0 is not None and digest_of(src) != sum0:
                    notes.append("the source of %s changed during the run (written through the link, such as a sign-in the runtime refreshed in place, "
                                 "or by another program); it keeps what was written: a write through the link reaches the source, which qargi cannot "
                                 "prevent" % to)
            elif stat.S_ISREG(st.st_mode):
                notes.append(keep_replacement(fd, to, src, real0, sum0, home))
            else:
                notes.append("%s in the run home is not a link or a file any more; it was left in place" % to)
    finally:
        os.close(fd)
    return notes


def moved_copies(run, home, to, remove):
    """The regular files under RUN/home (no link followed or entered) whose sha256 is the one of the private copy `to` as qargi wrote it (home["copy_sum"],
    in memory): the copy a runtime or a member renamed inside the run home. remove: they are removed, a name only. The paths found, never a content."""
    import hashlib
    want, size = home["copy_sum"].get(to), home["copy_len"].get(to)
    if want is None or size is None:
        return []
    found = []
    try:
        top = sub_fd(run, "home")
    except OSError:
        return found
    try:
        for dirpath, dirnames, filenames, dfd in os.fwalk(".", dir_fd=top, follow_symlinks=False):
            for n in filenames:
                try:
                    st = os.lstat(n, dir_fd=dfd)
                    if not stat.S_ISREG(st.st_mode) or st.st_size != size:
                        continue
                    rfd = os.open(n, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=dfd)
                    try:
                        h = hashlib.sha256()
                        while True:
                            chunk = os.read(rfd, 65536)
                            if not chunk:
                                break
                            h.update(chunk)
                    finally:
                        os.close(rfd)
                    if h.hexdigest() == want:
                        if remove:
                            os.unlink(n, dir_fd=dfd)
                        found.append(os.path.normpath(os.path.join(run, "home", dirpath, n)))
                except OSError:
                    continue
    finally:
        os.close(top)
    return found


def clear_copy(fd, to, home, run):
    """Remove the private copy `to` of the run home (a name only, never through a link), with a note when it is not as qargi wrote it: not found at its name
    (removed, or moved: a file under RUN/home with the sha256 of the copy as written is removed too), replaced by a link or another kind of file, or changed
    (its sha256 is not the one written). What a runtime or a member wrote to it stays in the run home until it is removed here, and is never written to the
    source; a note names the copy, never a value."""
    try:
        st = os.lstat(to, dir_fd=fd)
    except FileNotFoundError:
        gone = moved_copies(run, home, to, True)
        return ["the private copy %s was not found at its name in the run home at the end of the run (removed or moved, by the runtime or the member)%s; your "
                "sign-in is untouched" % (to, "; a file with its content, %s, was found and removed" % ", ".join(gone) if gone else "")]
    except OSError as e:
        return ["the private copy %s in the run home could not be checked (%s); it was left in place" % (to, e.strerror or e)]
    if stat.S_ISDIR(st.st_mode):
        return ["the private copy %s in the run home is a directory now; it was left in place" % to]
    changed = False
    if stat.S_ISREG(st.st_mode):
        import hashlib
        try:
            rfd = os.open(to, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=fd)
            try:
                h = hashlib.sha256()
                while True:
                    chunk = os.read(rfd, 65536)
                    if not chunk:
                        break
                    h.update(chunk)
                changed = h.hexdigest() != home["copy_sum"].get(to)
            finally:
                os.close(rfd)
        except OSError:
            changed = True
    else:
        changed = True
    try:
        os.unlink(to, dir_fd=fd)
    except OSError as e:
        return ["the private copy %s in the run home could not be removed (%s); remove it with qargi local clean" % (to, e.strerror or e)]
    return (["the private copy %s was changed during the run (by the runtime or the member); it is removed with the run and never written to your sign-in" % to]
            if changed else [])


KEPT = ".from-run"   # a file a runtime put in place of a run home's link is kept in the run home under this suffix; qargi never writes it to the source


def keep_replacement(fd, to, src, real0, sum0, home):
    """A regular file in place of the link `to` at the end of the run: the runtime (or the member) replaced the link with a file of its own (a sign-in
    written anew by an atomic replace, which does not write through a link). qargi never writes it to the source: another run, a session of the
    runtime or a sign-in of yours may write the source at any moment, and no check qargi makes before a rename keeps such a writer out, so a newer
    sign-in would be lost. The file is kept in the run home as NAME.from-run (mode 600), over one an earlier run left there, and its name goes to
    home["residue"]: you compare it with yours and put it in place yourself. A second name of another file is removed (a name only). The note says
    which, and whether the source is still the file it was when the run started (the same real path and sha256), never a value."""
    here = os.path.join(home["path"], to)
    try:
        rfd = os.open(to, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    except OSError:
        return "%s in the run home could not be read at the end of the run; it was left in place" % to
    try:
        st = os.fstat(rfd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            os.unlink(to, dir_fd=fd)
            return "%s in the run home was replaced during the run by a second name of another file; the name is removed, and the source is untouched" % to
        if src is None or real0 is None or sum0 is None:
            now = "the source was not read when the run started, so whether it changed since is not known"
        else:
            real, bad = source_problem(src)
            now = ("your file is unchanged since the run started" if not bad and real == real0 and digest_of(real) == sum0
                   else "your file changed since the run started (another sign-in, another run, or another program): keep yours")
        try:
            try:
                earlier = bool(os.lstat(to + KEPT, dir_fd=fd))
            except FileNotFoundError:
                earlier = False
            os.fchmod(rfd, 0o600)
            os.rename(to, to + KEPT, src_dir_fd=fd, dst_dir_fd=fd)
        except OSError as e:
            return ("%s in the run home was replaced during the run by a file of its own; qargi does not write it to your file, and it could not be set aside "
                    "as %s (%s), so it was left in place" % (to, here + KEPT, e.strerror or e))
        home["residue"].append(to + KEPT)
        return ("%s in the run home was replaced during the run by a file of its own (a sign-in written anew, or the member's); qargi never writes it to your "
                "file. It is kept as %s (mode 600)%s; %s. Compare it with yours and, to use it, move it over yours yourself; qargi local clean removes it "
                "with the run" % (to, here + KEPT, ", in place of the one an earlier run kept there" if earlier else "", now))
    finally:
        os.close(rfd)


# ---- the configuration file of the run (dispatch.run_config) -------------------------------------------------------------------------

def merge_into(doc, add, where=""):
    """Put every key of add into doc, objects key by key; a key both set to something other than two objects is a refusal (the rules of
    provider.run_config_problems keep the baseline out of the servers' place, so this is the last check, not the first)."""
    for k, v in add.items():
        if k in doc and isinstance(doc[k], dict) and isinstance(v, dict):
            merge_into(doc[k], v, where + "/" + k)
        elif k in doc:
            fail("the baseline of the run's configuration file and its MCP servers both set %s/%s" % (where, k))
        else:
            doc[k] = v


def config_bytes(mcp, baseline, data):
    """The bytes of the run's file: the MCP servers (data, bytes in the format of resources.mcp, or None) with the baseline at the root, written in that
    format (the TOML writer of lib/packs_render.py, or JSON); None when there is neither."""
    if not baseline:
        return data
    import copy
    import packs_render
    fmt = (mcp or {}).get("format", "json")
    doc = copy.deepcopy(baseline)
    if data is not None:
        import tomllib
        merge_into(doc, tomllib.loads(data.decode("utf-8")) if fmt == "toml" else json.loads(data))
    return packs_render.toml_dumps(doc) if fmt == "toml" else (json.dumps(doc, indent=2, sort_keys=True) + "\n").encode()


def apply_set(doc, add):
    """Put the settings of an option into doc: each key of add is one doc already has (provider.run_config_problems keeps an option to the baseline's keys), a value
    that is an object is applied key by key, any other value replaces the one there."""
    for k, v in add.items():
        if isinstance(v, dict) and isinstance(doc.get(k), dict):
            apply_set(doc[k], v)
        else:
            doc[k] = v


def plan_run_config(disp, doc, run, home, project, cls, runtime, chosen=(), declared=None, budget=None):
    """None, or the configuration file of the run: {in, file, path, data (bytes or None: no baseline and no tool for the run, the file is removed),
    tools, servers, role, baseline, format (toml or json), options ({name: the settings it applies}, {} for a run with none), note}. The role is the one the lead's registry
    records for the run; the class is the run's; chosen are the options of the run's profile (prepared_request.run_options), declared what the definition
    declares; budget is the project's instruction-file budget the prepared request binds (prepared_request.current), None without one. The file is the
    baseline with each chosen option's settings applied and the budget; `baseline` stays the definition's own. The rules are provider.run_config_problems.
    Nothing is written here, and the project's answers are not read again."""
    rc = disp.get("run_config")
    if rc is None:
        return None
    bad = P.run_config_problems(disp, doc.get("resources"))
    if bad:
        fail("%s of %s" % (bad[0], runtime))
    where = home["path"] if rc["in"] == "home" else os.path.join(run, CONFIG_DIR)
    mcp = (doc.get("resources") or {}).get("mcp")
    base = rc.get("baseline") or None
    plan = {"in": rc["in"], "file": rc["file"], "path": os.path.join(where, rc["file"]), "data": None, "tools": [], "servers": {}, "role": None,
            "baseline": base, "format": (mcp or {}).get("format", "json"), "options": {n: (declared or {})[n]["set"] for n in chosen}, "instruction_budget": None, "note": None}
    effective = base
    if plan["options"]:
        import copy
        effective = copy.deepcopy(base)
        for add in plan["options"].values():
            apply_set(effective, add)
    # the project's budget for the runtime's instruction file (models.instruction_budget.RUNTIME, bytes) is written at the root of the file under the key the
    # definition names (dispatch.instruction_budget.config_key); the baseline stays the definition's own, and a project with no such answer gets the file it always had.
    # The value is the one the drift check held equal with the prepared request (budget), never a second read of the answer, which may have changed since
    ibytes = budget
    if ibytes is not None:
        spec = disp.get("instruction_budget")
        why = P.instruction_budget_problems(disp)
        if why:
            fail("%s of %s" % (why[0], runtime))
        if not isinstance(spec, dict):
            plan["note"] = "models.instruction_budget.%s is set, but the definition of %s declares no instruction budget (dispatch.instruction_budget): nothing is written for it" % (runtime, runtime)
        else:
            import copy
            effective = copy.deepcopy(effective) if effective else {}
            effective[spec["config_key"]] = ibytes
            plan["instruction_budget"] = {"key": spec["config_key"], "bytes": ibytes}
    import packs_mcp
    import packs_render
    role = registry_line(run).get("ability")
    got = None
    if not isinstance(role, str) or not role:
        plan["note"] = "the lead's registry names no role for this run, so it is given no MCP tool"
    else:
        plan["role"] = role
        try:
            got = packs_render.run_config(paths.conf(), project, [role], {role: cls == "read-only"}, mcp)
        except (packs_mcp.McpError, ValueError, OSError) as e:      # the links, the answers or a pack cannot be read: no run is started from a guess
            fail("the MCP file of the run (dispatch.run_config of %s) cannot be made: %s" % (runtime, e))
        if got:
            plan.update(tools=got["tools"], servers=got["servers"])
    try:
        plan["data"] = config_bytes(mcp, effective, got["data"] if got else None)
    except ValueError as e:                                          # a value the writer does not write, or a file that does not read back
        fail("the configuration file of the run (dispatch.run_config of %s) cannot be made: %s" % (runtime, e))
    return plan


def config_dir_fd(run, plan, home):
    """A descriptor of the directory of the run's configuration file, made when missing, opened part by part without following a link (home_dir_fd for the run
    home; RUN/config otherwise)."""
    if plan["in"] == "home":
        return home_dir_fd(run, home, True)
    fd = os.open(run, O_DIR)
    try:
        try:
            os.mkdir(CONFIG_DIR, 0o700, dir_fd=fd)
        except FileExistsError:
            pass
        try:
            return os.open(CONFIG_DIR, O_DIR, dir_fd=fd)
        except OSError as e:
            fail("%s is not a plain directory of the run; the configuration file of the run goes there and nowhere else (%s)" % (os.path.join(run, CONFIG_DIR), e.strerror or e))
    finally:
        os.close(fd)


def put_run_config(run, plan, home):
    """Write the run's configuration file (mode 600, a new or regular file of its own, never through a link), or, with no baseline and no tool for the
    run, remove a file of that name left there (a link or a regular file; anything else is a refusal), so the runtime reads none."""
    fd = config_dir_fd(run, plan, home)
    try:
        try:
            st = os.lstat(plan["file"], dir_fd=fd)
        except FileNotFoundError:
            st = None
        if st is not None and not (stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode)):
            fail("%s is in the place of the run's configuration file and is not a file; remove it, or the run is refused" % plan["path"])
        if st is not None and (stat.S_ISLNK(st.st_mode) or st.st_nlink != 1 or plan["data"] is None):
            os.unlink(plan["file"], dir_fd=fd)                  # a link or a second name is never written through
        if plan["data"] is None:
            return
        wfd = os.open(plan["file"], os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        os.fchmod(wfd, 0o600)
        with os.fdopen(wfd, "wb") as f:
            f.write(plan["data"])
    finally:
        os.close(fd)


def env_names(disp, runtime):
    ep = disp.get("env_pass", [])
    if not isinstance(ep, list) or not all(isinstance(n, str) and ENV_NAME.match(n) for n in ep):
        fail("dispatch.env_pass of %s must be a list of variable names" % runtime)
    for n in ep:
        if n.startswith(("GIT_", "QARGI_")) or n in ("GIT", "TMPDIR"):
            fail("dispatch.env_pass of %s names %s: the run's git wrapper and temporary directory are not replaced by the runtime" % (runtime, n))
        why = P.env_pass_problem(n)
        if why:
            fail("dispatch.env_pass of %s names %s: it is never handed on (%s)" % (runtime, n, why))
    return ep


FROM = {"path": "on PATH", "launcher": "on PATH through a plain launcher", "answer": "pinned by the owner"}   # exe_from of each source of a launch record


def file_ident(st):
    """What identifies a file between its resolution and its start: device, inode, size and modification time."""
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns]


def exec_refusal(e, project):
    """The Stop for a refusal of the ladder (runtime_exec.RuntimeExecError): runtime-program-unresolved or runtime-program-drift, as the catalogue
    prints them, with the reasons (why each PATH entry was passed over, why a pinned file is not the approved one) as notes after it. A command
    that nothing on PATH names at all is the plain refusal it always was: not on PATH, install it first (exit 3)."""
    f = e.fields
    if e.code == RX.UNRESOLVED:
        if not f["passed"]:
            return Stop("the command '%s' of runtime %s is not on PATH; install it first (it is run by name, as you would run it)" % (f["exe"], f["runtime"]), 3)
        why = ["%s on PATH is passed over (%s)" % p for p in f["passed"]]
        plain = ("the command '%s' of runtime %s has no native program on PATH that a run can start; passed over: %s. A run starts a native program, "
                 "the target of a plain launcher (exec /ABS ... \"$@\") or the program the owner pinned (qargi provider accept %s --surface local "
                 "--executable PATH): a run never starts a wrapper or a script" % (f["exe"], f["runtime"], "; ".join("%s (%s)" % p for p in f["passed"]), f["runtime"]))
        pairs = [("verb", "local run"), ("exe", f["exe"]), ("runtime", f["runtime"]), ("passed", ",".join(p for p, _ in f["passed"]))]
    else:
        why = ["%s: %s" % (f["path"], f["why"])] if f.get("why") else []
        plain = "%s; a run never falls back to PATH while the pin is there" % e.message()
        pairs = [("verb", "local run"), ("path", f["path"]), ("runtime", f["runtime"]), ("have", f["have"]), ("want", f["want"]), ("by", f["by"]), ("at", f["at"])]
    buf = io.StringIO()
    try:
        if e.code == RX.UNRESOLVED:
            rc = refusal.refuse("runtime-program-unresolved", pairs, verb="local run", project=project or "", out=buf)
        else:
            rc = refusal.refuse("runtime-program-drift", pairs, verb="local run", project=project or "", out=buf)
    except RF.Defect:
        return Stop(plain, e.exit)
    return Refused(plain, buf.getvalue() + "".join("qargi: note: %s\n" % w for w in why), rc)


def find_command(runtime, exe, run, keep, project=None):
    """(path, how, notes, launch): where the command of argv[0] is run from. keep collects a directory to remove afterwards (an exec copy).
    A word is resolved by the ladder of lib/runtime_exec.py with the project's answer models.runtime_exec.local.RUNTIME: launch is its record
    {program, sha256, prefix, chain, passed, source, notes}, with files (the program and the pinned script, the only files a sandbox binds) and
    ident (file_ident of each, taken now and compared before every start). A path inside the definition's directory has no launch record (None)."""
    if not isinstance(exe, str) or not exe or PLACEHOLDER.search(exe):
        fail("dispatch.argv[0] of %s must be a plain command: a word looked up on PATH, or a path inside the definition's directory" % runtime)
    if "/" not in exe:
        answer = P.runtime_exec_record(project, runtime) if project else None   # P.Refused for a pin that cannot be read: never read as no pin
        try:
            rec = RX.resolve(exe, answer, runtime=runtime)
        except RX.RuntimeExecError as e:
            raise exec_refusal(e, project)
        except OSError as e:
            fail("the command '%s' of runtime %s cannot be read on PATH (%s)" % (exe, runtime, e.strerror or e), 3)
        found = rec["program"]
        rec["files"] = [found] + ([answer["script"]["path"]] if rec["source"] == "answer" and answer.get("script") else [])
        if any(f.startswith(os.path.realpath(run) + os.sep) for f in rec["files"]):
            fail("the command '%s' resolves into the run directory; refused" % exe)
        try:
            rec["ident"] = {f: file_ident(os.stat(f)) for f in rec["files"]}
        except OSError as e:
            fail("the command '%s' of runtime %s changed while it was resolved (%s)" % (exe, runtime, e.strerror or e), 1)
        notes = ["%s on PATH is passed over (%s); the run starts %s" % (p, why, found) for p, why in rec["passed"]]
        if rec["source"] == "answer":
            notes.append("the run starts %s%s, pinned for %s by %s at %s (models.runtime_exec.local.%s); PATH is not searched"
                         % (found, " with the script %s" % rec["files"][1] if len(rec["files"]) > 1 else "", runtime, answer["by"], answer["at"], runtime))
        return found, FROM[rec["source"]], notes, rec
    n = os.path.normpath(exe)
    if os.path.isabs(exe) or n != exe or n.startswith(".."):
        fail("dispatch.argv[0] '%s' of %s is not a path inside the definition's directory" % (exe, runtime))
    if P.origin(runtime) == "library":
        d, path = P.exec_copy(runtime, exe)              # Drift or Refused unless the pack is sealed and approves exactly this executable
        keep.append(os.path.dirname(d))                  # exec_copy makes TMP/qargi-exec.XXXX/NAME; the whole of it goes
        return path, "sealed copy of pack %s" % runtime, [], None
    path = os.path.join(P.PROVIDERS, runtime, exe)
    if not os.path.isfile(path) or not os.access(path, os.X_OK) or not os.path.realpath(path).startswith(os.path.realpath(os.path.join(P.PROVIDERS, runtime)) + os.sep):
        fail("dispatch.argv[0] '%s' of %s is not an executable inside lib/providers/%s/" % (exe, runtime, runtime), 3)
    return os.path.realpath(path), "shipped with %s" % runtime, [], None


def command_plan(runtime, word, run, keep, project):
    """Keep definition-relative identity private to the plan. Only the
    resolution ladder supplies a launch record for reporting and argv."""
    exe, how, notes, launch = find_command(runtime, word, run, keep, project)
    command = dict(exe=exe, exe_from=how, launch=launch, prefix=launch["prefix"] if launch else [])
    if launch is None:
        try:
            command["exe_ident"] = file_ident(os.stat(exe))
        except OSError as e:
            fail("the command '%s' of runtime %s changed while it was resolved (%s)" % (word, runtime, e.strerror or e), 1)
    return command, notes


def registry_line(run):
    """The lead's registry line ($QARGI_STATE/local-runs.jsonl, written by prepare) for this run directory, the last one wins, or {}. What it says
    of a run is believed over the run's own files: a member can write the run directory (the same rule as `local clean`)."""
    real, found = os.path.realpath(run), {}
    try:
        with open(os.path.join(paths.state(), "local-runs.jsonl"), encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if isinstance(e, dict) and isinstance(e.get("run"), str) and os.path.realpath(e["run"]) == real:
                    found = e
    except OSError:
        pass
    return found


def registry_tmp(run):
    """The run's temporary directory as the lead's registry names it for this run directory, else "". The run's own tmpdir file is never read: it
    could name another run's directory. Only an absolute path is taken."""
    t = registry_line(run).get("tmpdir")
    return (t.rstrip("/") or "") if isinstance(t, str) and os.path.isabs(t) else ""


def launch_tmp(store, run, real=True, *, expected_row=None, command=False):
    """The directory a launch hands the runtime as the run's writable TMP: the one `local prepare` made, else a refusal (Stop, exit 2).

    The registry names the pathname and private work.json (written once by prepare, read as lifecycle state) records the directory itself: its device and inode,
    those of its parent, the path, and the generation token prepare left in it (a file of the directory, mode 600, a random value). A launch takes the pathname
    only when the entry opens, without following a link, as that directory: a directory owned by the lead with mode 0700 (what prepare made it with), the same
    inode in the same parent (on btrfs with a changed device number, when store.work_remounted shows it is the same directory), and holding the same token,
    read from the descriptor it opened. The inode alone is not enough: a filesystem can give the inode of
    a removed directory to a new one of the same owner and mode, and only prepare's directory has the token. A TMP that is missing, was replaced by another
    directory or a link, whose owner or mode differs or whose token is gone, changed or not a plain file of the lead is never given to a runtime as writable
    (TMPDIR of child_env, the writable root of a sandbox). A member that writes the token file can only make its own run refuse.

    build calls it first (its refusal is raised after the check of the hidden places, which names a TMP that is a link into one): a real run holds the lifecycle
    lock there (lib/local.sh takes it for a real run only, so a --dry-run reads the record without it, as it reads the rest of the prepared state); run_started
    calls it again, with the lock, directly before the member is started, after any wait for the lane and the delivery. The member launch
    paths also require the lock and recheck ownership after allocation waits, including refresh and client version queries.

    A real launch (real true) needs the run's lifecycle record, at the first call and at the last: when the lead's registry has no row for the run, or one with
    no lifecycle marker, nothing is given to a runtime. The pathname of the registry (or RUN/tmp) is the answer of a dry run (real false) of a run that has no
    such record, never of a launch."""
    registered = registry_tmp(run)
    if expected_row is None:
        row = store.registry()
    else:
        # This shared registry lock can block. Check both directories and
        # the token only after it returns, with no further registry wait.
        row = store.authority(active=True)
        if command:
            store.require_lock()
            # Beginning an attempt can remove the verification mirror.
            if "verified" in expected_row and "verified" not in row:
                expected_row = expected_row.copy()
                del expected_row["verified"]
        # Sorted JSON preserves field presence and distinguishes true, 1
        # and 1.0 even in nested values that Python considers equal.
        if A.encode(row) != A.encode(expected_row):
            fail("run registry changed during launch")
    if row is None or "lifecycle" not in row:
        if real:
            fail("the lead's registry has no lifecycle record for %s: its TMP cannot be shown to be the directory prepare made, and nothing is given to a runtime; re-prepare" % run)
        return registered or os.path.join(run, "tmp")
    fd = A.directory(store.path)
    try:
        try:
            work = A.decode(A.read_at(fd, "work.json", 32768, 0o600))
        except FileNotFoundError:
            fail("the TMP of %s has no prepared record (work.json): it cannot be shown to be the directory prepare made; preserve the run and re-prepare" % run)
    finally:
        os.close(fd)
    item = work.get("tmp") if type(work) is dict else None
    if type(item) is not dict or type(item.get("path")) is not str:
        store._validate_work(work)                       # a malformed record refuses in its own words
        fail("prepare recorded no TMP for %s: none is given to a runtime; re-prepare" % run)
    path = item["path"]
    if registered != path:
        fail("the TMP the registry names for %s (%s) is not the one prepare made (%s); nothing is given to a runtime" % (run, registered or "none", path))
    try:
        dfd, now = A.Store.open_work(path, private_leaf=False)
    except FileNotFoundError:
        fail("the TMP of the run (%s) is missing: it is not made again at a launch; re-prepare" % path)
    except (A.Refuse, OSError) as e:
        try:
            st = os.lstat(path)
        except OSError:
            st = None
        if st is not None and (stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode)):
            fail("the TMP of the run (%s) is no longer the directory prepare made (%s now); it is not given to a runtime as writable" % (path, "a link" if stat.S_ISLNK(st.st_mode) else "not a directory"))
        fail("the TMP of the run (%s) cannot be shown to be the directory prepare made: %s" % (path, str(e)[:200]))
    try:
        st = os.fstat(dfd)                               # what follows is read from the one descriptor: the directory this launch opened
        if st.st_uid != os.geteuid() or stat.S_IMODE(st.st_mode) != 0o700:
            fail("the TMP of the run (%s) is owned by uid %d with mode %o, not the lead with 700 as prepare made it; it is not given to a runtime as writable"
                 % (path, st.st_uid, stat.S_IMODE(st.st_mode)))
        store._validate_work(work)                       # the record is well formed and names a path prepare could have made (a link was named above)
        fs = item.get("fs")
        own = None if expected_row is None else store._work_identity(run)
        run_fs = work["run"].get("fs")                   # RUN has no token: every part of its fs is compared, and work_remounted says what a difference means
        if now["inode"][0] != item["inode"][0] or fs and fs[:2] != A.fs_identity(dfd)[:2] \
                or own is not None and (own["inode"][0] != work["run"]["inode"][0] or run_fs and run_fs != store._dir_fs(run)):
            try:
                store.work_remounted(work, store.show()["prepared"])
            except A.Refuse as e:
                fail("the TMP of the run (%s) is not given to a runtime as writable; re-prepare: %s" % (path, e))
            if own is not None:
                own = store._work_identity(run)          # show() read the registry again and may have waited: RUN as it is after that
        if own is not None and own != {k: work["run"][k] for k in ("path", "inode", "parent")}:
            fail("prepared RUN ownership changed")
        if now != {k: item[k] for k in ("path", "inode", "parent")}:
            fail("the TMP of the run (%s) was replaced by another directory since prepare (device and inode or parent differ); it is not given to a runtime as writable" % path)
        want = item.get("generation")
        if want is None:
            fail("the record of the TMP of %s has no generation token: it is not given to a runtime; re-prepare" % run)
        try:
            got = A.Store.tmp_generation(dfd)
        except (A.Refuse, OSError) as e:
            why = "missing" if isinstance(e, FileNotFoundError) else str(e)[:120]
            fail("the TMP of the run (%s) has no usable generation token (%s): it is not shown to be the directory prepare made, so it is not given to a runtime as writable; re-prepare"
                 % (path, why))
        if not secrets.compare_digest(got.encode(), want.encode()):
            fail("the TMP of the run (%s) is not the generation prepare made (its token differs, though its inode and parent match); it is not given to a runtime as writable" % path)
    finally:
        os.close(dfd)
    return path


def base_sha(run, base):
    """The commit of BASE that `local prepare` recorded in RUN/refs.before (the line `local refs/heads/BASE SHA`), else "". Read as a file of the run:
    no link followed, no writer waited for, a regular file only (as review save and local report read it)."""
    store = A.Store(run)
    row = store.registry()
    if row is not None and "lifecycle" in row:
        return store.show()["prepared"]["base_sha"]
    want = "local refs/heads/%s " % base
    try:
        fd = os.open(os.path.join(run, "refs.before"), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return ""
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return ""
        with os.fdopen(fd, "rb", closefd=False) as f:
            for raw in f:
                line = raw.decode("utf-8", "replace").rstrip("\n")
                if line.startswith(want):
                    sha = line[len(want):].strip()
                    return sha if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", sha) else ""
    finally:
        os.close(fd)
    return ""


def read_run_file(path, limit, what):
    """The text of a file of the run directory, "" when it is absent. The run directory is a member's to write: the file is opened without following a
    link and without waiting for a writer (a pipe in its place would stop the lead), and must be a regular file, or the run is refused."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return ""
    except OSError as e:
        fail("%s (%s) cannot be read as a file of the run: %s" % (what, path, e.strerror or e))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            fail("%s (%s) is not a regular file; the run is refused" % (what, path))
        with os.fdopen(fd, "rb", closefd=False) as f:
            data = f.read(limit + 1)
    finally:
        os.close(fd)
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        fail("%s (%s) is not text" % (what, path))


DRIFT_EXIT = 6    # --drift-check: the run is not current for its runtime (the first line of standard output says why, the second what)


def drift_check(run, project, runtime, cls):
    """None when the run may start on RUNTIME as prepared, else (why, detail). Only a run of a project with extra runtimes has something to drift from: its registry
    line has model_confirmed (lib.sh reg_extras) and names the runtime it was prepared for, and its prepared request binds it. RUNTIME must still be the project's own or one of its enabled extra runtimes
    (not-enabled), an extra one must still be sealed, local and started by a command (not-usable), and the request must still hold (changed: the runtime's
    definition, catalog, composition, the profile or the policy is not what it was at prepare). A line without that key, or a run without a request, has none."""
    store = A.Store(run)
    row = store.registry()
    if row is None or "lifecycle" not in row or "model_confirmed" not in row:
        return None
    request = store.show()["prepared"].get("request")
    if request is None:
        return None
    try:
        primary, extra = P.local_runtimes_of(project)
    except P.ProviderError as e:
        return "not-enabled", "the runtimes of project %s cannot be read: %s" % (project, e)
    if runtime != primary and runtime not in extra:
        return "not-enabled", "the project enables %s, not %s" % (", ".join([primary] + extra), runtime)
    if runtime != primary:
        try:
            problem = P.runtime_problem(runtime, primary)
        except P.ProviderError as e:
            return "not-usable", str(e)
        if problem != "ok":
            return "not-usable", "%s cannot be used as an extra runtime (%s)" % (runtime, problem)
    try:
        PR.current(request, project, runtime, cls)
    except (PR.Invalid, P.ProviderError) as e:
        return "changed", str(e)[:1000]
    return None


def drift_after_lock(plan, run):
    """The run drift_check passed before it waited for the lock is checked again once it holds it: the wait has no bound, and the owner may have disabled
    the runtime, or it or the profile may have changed, in that time. A drift is the refusal runtime-drift (exit 1, as before the wait), and nothing is started."""
    found = drift_check(run, plan["project"], plan["runtime"], plan["class"])
    if found is None:
        return
    why, detail = found
    detail = " ".join(detail.split())
    try:
        text, _ = RF.render(RF.load(), "runtime-drift", [("name", plan["runtime"]), ("why", why)], verb="local run", project=plan["project"])
    except RF.Defect as e:
        text = "qargi: defect: %s\n" % e
    raise Drift("the run was prepared for the runtime %s, which it can no longer start on (%s): %s" % (plan["runtime"], why, detail), text + "qargi: %s\n" % detail)


def build(run, project, runtime, cls, task_file, model, effort, timeout, keep, dry=False):
    """Everything a run needs, as a dict; Stop for a refusal. Nothing is written. A real run (dry false) needs the run's lifecycle record (launch_tmp)."""
    if not os.path.isfile(os.path.join(run, "refs.before")) or not os.path.isdir(os.path.join(run, "clone")):
        fail("run needs a RUN dir made by qargi local prepare", 1)
    out = os.path.join(run, "out")
    clone = os.path.join(run, "clone")
    # Only private authority may select or bind a prepared command request.
    store = A.Store(run)
    try:
        tmp, tmp_refusal = launch_tmp(store, run, real=not dry), None  # the directory prepare made, shown to be it (identity, owner, mode), else a refusal
    except Stop as e:
        # the refusal waits for the hidden-path check below: a TMP that is a link into a place the sandbox hides is refused for the places it names
        # (the same refusal names CONTRACT and GIT too when they lie there), and any other TMP that is not the one prepare made is refused right after
        tmp, tmp_refusal = registry_tmp(run) or os.path.join(run, "tmp"), e
    row = store.registry()
    request = None
    prepared = None
    if row is not None and "lifecycle" in row:
        prepared = store.show()["prepared"]
        request = prepared.get("request")
    chosen, declared, ibudget = [], {}, None                 # the options of the profile the run was prepared with and its instruction budget, from the prepare that PR.current compares with the request
    if request is not None:
        chosen, declared, ibudget = PR.current(request, project, runtime, cls)
    skills, notice = MS.current(store, prepared, project, runtime) if prepared and request else (None, None)
    if prepared and request is None and project:
        MS.need(not MS.enabled(project), 'enabled request has no snapshot; re-prepare')
    if skills:
        MS.ownership(store, skills['facts']['delivery_root'])
    comp = P.compose(runtime, "local", project)          # the definition the project's extensions complete, not the runtime's alone
    doc = comp["definition"]
    disp = doc.get("dispatch")
    if not isinstance(disp, dict) or not disp.get("mode"):
        fail("the runtime %s has no dispatch data, so it cannot be started by qargi local run" % runtime, 3)
    mode = disp["mode"]
    if mode == "in-session":
        fail("the runtime %s dispatches in the lead's own session (dispatch.mode in-session), so qargi local run does not start it: dispatch the member with the Agent tool "
             "(qargi agent for ROLE --json gives the member, model and effort)" % runtime)
    if mode != "command":
        fail("the runtime %s dispatches by mode '%s'; qargi local run starts mode 'command' only" % (runtime, mode), 3)
    # A single-runtime project can change providers after prepare. Keep
    # requestless command runs usable without reassigning a session.
    if row and "in_session_runtime" in row:
        fail("run prepared for in-session dispatch; re-prepare for command dispatch")
    argv_t = disp.get("argv")
    check_items(argv_t, "dispatch.argv", runtime)
    if not argv_t:
        fail("dispatch.argv of %s must not be empty" % runtime)
    if not isinstance(argv_t[0], str):
        fail("dispatch.argv[0] of %s must be a plain command" % runtime)
    if "class_argv" in disp:
        class_extra(disp, cls, runtime)                  # its shape
        ca = disp["class_argv"]
        check_items(ca if isinstance(ca, list) else [x for v in ca.values() for x in (v if isinstance(v, list) else [])], "dispatch.class_argv", runtime)
    pr = disp.get("prompt") if isinstance(disp.get("prompt"), dict) else {}
    via = pr.get("via", "stdin")
    if via not in ("stdin", "file", "arg"):
        fail("dispatch.prompt.via of %s: one of stdin, file, arg" % runtime)
    pname = pr.get("file", "prompt.md")
    if not isinstance(pname, str) or not PROMPT_NAME.match(pname):
        fail("dispatch.prompt.file of %s must be a plain file name" % runtime)
    ca = disp.get("class_argv")
    ca_all = ca if isinstance(ca, list) else [x for v in (ca or {}).values() if isinstance(v, list) for x in v]
    used = {n for s in walk_strings(argv_t + ca_all) for n in names_in(s)}
    need = {"stdin": None, "file": "prompt_file", "arg": "prompt_arg"}[via]
    if need and need not in used:
        fail("dispatch.prompt.via of %s is '%s' but dispatch.argv has no {%s}" % (runtime, via, need))
    if via != "arg" and "prompt_arg" in used:
        fail("dispatch.argv of %s uses {prompt_arg} but dispatch.prompt.via is '%s'" % (runtime, via))
    to = timeout if timeout is not None else disp.get("timeout_s", DEFAULT_TIMEOUT)
    if type(to) is not int or not 1 <= to <= MAX_TIMEOUT:
        fail("the timeout of %s must be a whole number of seconds from 1 to %d" % (runtime, MAX_TIMEOUT))
    ex = disp.get("exit", {"0": "ok", "*": "failed"})
    if not isinstance(ex, dict) or any(v not in OUTCOME_EXIT for v in ex.values()):
        fail("dispatch.exit of %s maps an exit status to one of %s" % (runtime, ", ".join(OUTCOME_EXIT)))
    passed = env_names(disp, runtime)
    bad = P.output_usage_problems(disp.get("output"), shape=True)
    if bad:
        fail("%s of %s" % (bad[0], runtime))
    home = plan_home(disp, run, runtime, doc)
    if home:
        home["project"] = project                        # the refusals of the lane (lane-busy) are made for it
    rcfg = plan_run_config(disp, doc, run, home, project, cls, runtime, chosen, declared, ibudget)
    options_line = PR.options_text(declared, chosen) if chosen else ""
    if cls == "read-only":
        state, text = P.require_barrier(runtime, "local", project)
        if state not in ("yes", "partial", "accepted"):      # refused, missing (an extra runtime with no barrier of its own) or anything a later state adds: no member starts
            fail(text)
        # the acceptance the project recorded for no barrier is for its own runtime of this surface: it exempts no other runtime (an extra) from the rules below
        own = P.is_primary(runtime, "local", project)
        own_accepted = own and P.accepted(project, "local")
        way_out = ("Dispatch it where that barrier is applied, or, on your own responsibility, record that you accept no barrier for the project:\n  %s"
                   % P.accept_command(runtime, "local", project)) if own else (
                   "Dispatch it where that barrier is applied: the acceptance of no barrier is the project's own runtime's and does not count for %s." % runtime)
        prov = comp["provenance"] or {}
        by = next((x for x in (prov.get("barrier"), prov.get("capabilities.read_only_barrier")) if x not in (None, runtime)), None)
        if by is not None:
            # the barrier is an extension's: nothing in a local run applies it (an extension adds no class_argv), so it is no barrier here
            if state in ("yes", "partial") and not own_accepted:
                fail("the read-only barrier of %s on local is provided by the extension %s (barrier kind %s), and qargi local run applies only the barrier the runtime's own "
                     "dispatch carries (class_argv, or a class group in argv), so it would start this member without it: a read-only run is refused here.\n"
                     "%s" % (runtime, by, (doc.get("barrier") or {}).get("kind"), way_out))
        elif (doc.get("barrier") or {}).get("kind") in ("hook", "adapter") and state in ("yes", "partial") and not own_accepted and not has_class_args(disp):
            # the runtime's own barrier is a hook (it lives in the member file of a runtime that loads agent files; a local run has none) or an adapter's
            # barrier-check (a local run never calls it): nothing in this run applies it, so the capability that reads as held holds nothing here
            kind = doc["barrier"]["kind"]
            fail("the read-only barrier of %s on local is a %s, which a local run does not apply (%s) and its dispatch supplies no read-only arguments "
                 "(class_argv, or a {\"class\": \"read-only\"} group in argv), so it would start this member without a barrier: a read-only run is refused here.\n"
                 "%s" % (runtime, kind, "a local run has no agent file to carry the hook" if kind == "hook" else "a local run never calls the adapter's barrier-check",
                         way_out))
        elif (doc.get("barrier") or {}).get("kind") == "sandbox-args" and not has_class_args(disp):
            fail("the barrier of %s is sandbox-args but its dispatch supplies no read-only arguments (class_argv, or a {\"class\": \"read-only\"} group in argv)" % runtime)
        note = text if state == "partial" else ""
    else:
        note = ""
    bad = P.hidden_paths_problems(disp, shape=True)
    if bad:
        fail("%s of %s" % (bad[0], runtime))
    hidden = P.hidden_run_paths(disp, cls, {"clone": clone, "contract": os.path.join(run, "contract"), "git": os.path.join(run, "git"), "out": out, "tmp": tmp})
    if hidden:
        fail(P.hidden_message(runtime, cls, hidden, disp))
    if tmp_refusal is not None:
        raise tmp_refusal
    if task_file is None:
        task_text = read_run_file(os.path.join(run, "task.md"), MAX_TASK, "the task block")
        if not task_text:
            fail("no task block: write it to %s or give --task FILE" % os.path.join(run, "task.md"), 1)
    else:
        try:
            with open(task_file, encoding="utf-8") as f:
                task_text = f.read(MAX_TASK + 1)
        except (OSError, ValueError) as e:
            fail("no task block: write it to %s or give --task FILE (%s)" % (os.path.join(run, "task.md"), e.__class__.__name__), 1)
    if len(task_text) > MAX_TASK or "\0" in task_text or not task_text.strip():
        fail("the task block must be non-empty text of at most %d bytes" % MAX_TASK, 1)
    prompt = compose_prompt(doc, task_text, cls, run, tmp)
    if via == "arg" and len(prompt.encode("utf-8")) > MAX_ARG:
        fail("the prompt is %d bytes, too long for an argument (%d); use a runtime whose dispatch.prompt.via is stdin or file" % (len(prompt.encode("utf-8")), MAX_ARG))
    if request is None:
        mname, native, notes = models_values(runtime, model, effort, project)
    else:
        mname, native, notes, effort = PR.values(request, model, effort)
    pfile = os.path.join(run, PROMPT_DIR, pname)
    member = request["base"] if request else read_run_file(os.path.join(run, "profile"), 256, "the run's profile").strip()
    member = member or read_run_file(os.path.join(run, "ability"), 256, "the run's ability").strip()
    if not member:
        fail("%s is missing or empty: a run made by qargi local prepare records its ability there" % os.path.join(run, "ability"))
    final = package = None
    if rolecard.final_report(doc, cls):                  # the same class-specific choice as the card prepare gave the member
        stage = FINAL_PREFIX + secrets.token_hex(6)
        final = {"dir": stage, "path": os.path.join(run, stage, FINAL_NAME)}
        if cls == "read-only":                           # what the lead's manifest says of the run, read before the member starts
            reg = registry_line(run)
            base = reg.get("base") if isinstance(reg.get("base"), str) else ""
            package = {"registered": bool(reg), "role": reg.get("ability") if isinstance(reg.get("ability"), str) else "",
                       "slug": reg.get("slug") if isinstance(reg.get("slug"), str) else "", "base": base,
                       "base_sha": base_sha(run, base) if base else "", "effort": effort or None}
    values = {"member": member, "model": mname, "effort_native": native or "", "prompt_file": pfile, "prompt_arg": prompt if via == "arg" else "",
              "clone": clone, "run_dir": run, "out_dir": out, "project": project, "run_config": rcfg["path"] if rcfg and rcfg["data"] is not None else "",
              "final_message": final["path"] if final else ""}
    argv = expand(argv_t, values, cls, "dispatch.argv", runtime)
    extra = expand(class_extra(disp, cls, runtime), values, cls, "dispatch.class_argv", runtime)
    check_run_paths(argv_t + class_extra(disp, cls, runtime), values, runtime)
    if extra:
        at = next((i for i, a in enumerate(argv) if via == "arg" and prompt in a), len(argv))
        argv[at:at] = extra
    cwd = expand([disp.get("cwd", "{clone}")], values, cls, "dispatch.cwd", runtime)[0]
    real = os.path.realpath(cwd)
    if real != os.path.realpath(clone) and not real.startswith(os.path.realpath(clone) + os.sep):
        fail("dispatch.cwd of %s is %s, outside the clone" % (runtime, cwd))
    command, exe_notes = command_plan(runtime, argv[0], run, keep, project)
    watched = git_watch(argv_t, class_extra(disp, cls, runtime), cls, argv, clone)
    passes = set(expanded_names(argv_t + class_extra(disp, cls, runtime), values, cls))   # what the launch fact names (A.launched_fact)
    qualify = disp.get("qualify") if isinstance(disp.get("qualify"), dict) else {}
    return {"runtime": runtime, "class": cls, "project": project, "argv": argv, **command,
            "cwd": cwd, "via": via, "prompt": prompt, "prompt_file": pfile,
            "timeout_s": to, "timeout_from": "timeout-option" if timeout is not None else "definition" if "timeout_s" in disp else "default", "env_pass": passed, "env": child_env(run, tmp, passed, home), "exit": ex, "model": mname, "effort_native": native,
            "home": home, "skills": skills, "member_skills": notice, "prepared": prepared, "notes": exe_notes + notes + ([note] if note else []) + home_notes(home) + ([rcfg["note"]] if rcfg and rcfg["note"] else []),
            "output_format": (disp.get("output") or {}).get("format", "text"), "usage": (disp.get("output") or {}).get("usage"), "run_config": rcfg,
            "options_line": options_line, "final": final, "package": package, "git_watch": watched, "version_argv": disp.get("version_argv"),
            "sandbox": disp.get("sandbox"), "hidden_paths": disp.get("hidden_paths"),
            "effort": effort or None, "model_in_argv": "model" in passes, "effort_in_argv": "effort_native" in passes and bool(native),
            "client_pin": qualify.get("client_version")}


def launch_argv(plan, args):
    """The argv that starts the runtime: the resolved program, the prefix of its launch record (the pinned script and its flags), then args."""
    return [plan["exe"], *plan.get("prefix", []), *args]


def launcher_lines(plan):
    """Report only the count of discarded arguments for each launcher with extra words."""
    chain = (plan.get("launch") or {}).get("chain", [])
    return ["LAUNCHER=%s arguments not carried: %d" % (c["path"], c["discarded_arg_count"])
            for c in chain if c["discarded_arg_count"]]


def home_notes(home):
    return ["the source of the run home's link '%s' does not exist, so it is not linked: the runtime starts without it" % n for n in (home or {}).get("missing", [])] \
        + (home or {}).get("notes", [])


def dry(plan, run):
    exe = plan["exe"] if plan.get("launch") else "<%s>/%s" % (plan["exe_from"], plan["argv"][0])
    print("dry run: nothing is run and nothing is written")
    print("RUNTIME=" + plan["runtime"])
    print("CLASS=" + plan["class"])
    print("MODEL=" + plan["model"])
    print("EFFORT_NATIVE=" + (plan["effort_native"] or ""))
    print("COMMAND=" + exe)
    if plan.get("prefix"):                                 # the pinned script (and its flags) that go between the program and the definition's arguments
        print("COMMAND_PREFIX=" + json.dumps(plan["prefix"], separators=(",", ":")))
    for line in launcher_lines(plan):
        print(line)
    print("ARGV=" + json.dumps(plan["argv"], separators=(",", ":")))
    print("CWD=" + plan["cwd"])
    print("TIMEOUT_S=%d" % plan["timeout_s"])
    print("ENV_PASS=" + ",".join(plan["env_pass"]))
    if plan.get('skills') is not None:
        facts = plan['skills']['facts']
        print('MEMBER_SKILLS_DIR=' + run + '/' + facts['destination'])
        print('MEMBER_SKILLS=' + ','.join(p['name'] + ':' + p['approved'] for p in facts['packs'] if p['included']))
    if plan["home"]:
        print("HOME_ENV=" + plan["home"]["env"])
        print("HOME_DIR=" + plan["home"]["path"])
        if plan["home"]["links"] or not plan["home"]["copies"]:
            print("HOME_LINKS=" + ",".join("%s<-%s" % (to, os.path.realpath(src)) for to, src in plan["home"]["links"]))   # the file each link points at
        if plan["home"]["copies"]:                         # the file each private copy is made from, as the path only: its content is not read
            print("HOME_COPIES=" + ",".join("%s<-%s" % (to, os.path.realpath(src)) for to, src in plan["home"]["copies"]))
            for to, src in plan["home"]["copies"]:         # what a real run would do when the token would not last: nothing is read, locked or run here
                rf = plan["home"]["private"][to].get("refresh")
                if rf:
                    print("HOME_REFRESH=%s: when the sign-in would not last the run (%d s of bound, plus the margin), a real run takes the lock beside the source, reads it again, "
                          "and runs once %s with %s naming the source's directory, read-only in a scratch directory (timeout %d s, the token must then have %d s left besides "
                          "the run's need); a dry run refreshes nothing" % (to, plan["timeout_s"], json.dumps(refresh_argv(plan["home"], plan, rf), separators=(",", ":")),
                                                                         plan["home"]["env"], rf["timeout_seconds"], rf.get("min_remaining_seconds", 0)))
    rc = plan["run_config"]
    if rc:                                                 # the path and the tool names only: the file holds the servers' addresses
        if rc["data"] is None:
            print("RUN_CONFIG=none: no tool pack gives %s a tool; nothing is written and a file %s left there is removed"
                  % ("the role %s of this run" % rc["role"] if rc["role"] else "this run", rc["path"]))
        else:
            print("RUN_CONFIG=" + rc["path"])
        print("RUN_CONFIG_TOOLS=" + ",".join(rc["tools"]))
        if rc["baseline"]:                                 # the definition's own settings, the same for every run of the runtime
            print("RUN_CONFIG_BASELINE=" + json.dumps(rc["baseline"], sort_keys=True, separators=(",", ":")))
        if rc["options"]:                                  # what each option of the run's profile applies over the baseline
            print("RUN_CONFIG_OPTIONS=" + json.dumps(rc["options"], sort_keys=True, separators=(",", ":")))
        if rc["instruction_budget"]:                       # the project's budget for the instruction file, written under the definition's key
            print("RUN_CONFIG_INSTRUCTION_BUDGET=%s=%d" % (rc["instruction_budget"]["key"], rc["instruction_budget"]["bytes"]))
    print("PROMPT_VIA=" + plan["via"])
    print("PROMPT_FILE=" + plan["prompt_file"])
    print("TRANSCRIPT=" + os.path.join(run, "out", "transcript"))
    if client_pin(plan):                                 # nothing is run for it: the version is read when the run starts
        print("CLIENT_QUALIFIED=%s (the version is read when the run starts, where the member starts: in its sandbox when it has one)" % client_pin(plan))
    if plan["final"]:
        print("FINAL_MESSAGE=%s (its directory is made new when the run starts; the file is published as %s)" % (plan["final"]["path"], os.path.join(run, "out", REPORT)))
    for n in plan["notes"]:
        print("NOTE=" + n)
    print("PROMPT:")
    sys.stdout.write(plan["prompt"])
    sys.stdout.flush()


USAGE_SCAN_MAX = 256 * 1024 * 1024    # bytes of a transcript read for the usage; past it the sums are of what was read, and say so


def read_usage(path, rule):
    """{events, tokens: {field: sum}, unreported?, model?, note?} of the transcript at path under the usage rule of dispatch.output, or None when it
    cannot be read as a file of the run (it is opened without following a link or waiting for a writer, as a regular file only). A line counts when
    it is a JSON object whose select pointers all have their values, none of whose skip pointers has its value, and whose tokens pointer is an
    object; each field that is a whole number of at least 0 is added. A field that no counted line reports is left out of tokens and named in
    unreported: absent is not zero. model: the last text at the model pointer, when the rule has one, cut at 81 characters: one more than
    A.stream_text keeps, so that it keeps nothing of a longer name. The member writes the transcript, so a line is read only up to the bound of the
    scan (USAGE_SCAN_MAX), and a line that does not parse, nested too deep included, is passed over."""
    fields = list(rule["fields"])
    sums, events, model, read, note = {}, 0, None, 0, None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        with os.fdopen(fd, "rb", closefd=False) as f:
            while True:
                raw = f.readline(USAGE_SCAN_MAX - read + 1)      # no line, however long and with or without a newline, reads past the bound
                if not raw:
                    break
                read += len(raw)
                if read > USAGE_SCAN_MAX:
                    note = "only the first %d bytes of the transcript were read" % USAGE_SCAN_MAX
                    break
                try:
                    rec = json.loads(raw)
                except (ValueError, RecursionError):              # not JSON, or nested deeper than the parser goes: not a usage line
                    continue
                if not isinstance(rec, dict):
                    continue
                if any(pointer(rec, k) != v for k, v in (rule.get("select") or {}).items()):
                    continue
                if any(pointer(rec, k) is not None and pointer(rec, k) == v for k, v in (rule.get("skip") or {}).items()):
                    continue
                counts = pointer(rec, rule.get("tokens") or "")
                if not isinstance(counts, dict):
                    continue
                events += 1
                for k in fields:
                    n = counts.get(k)
                    if isinstance(n, int) and not isinstance(n, bool) and n >= 0:
                        sums[k] = sums.get(k, 0) + n
                if rule.get("model"):
                    m = pointer(rec, rule["model"])
                    if isinstance(m, str) and m:
                        model = m[:81]     # one more than A.stream_text keeps, so a longer name counts as none, not as its start
    finally:
        os.close(fd)
    got = {"events": events, "tokens": {f: sums[f] for f in fields if f in sums}}
    if events and len(sums) < len(fields):
        got["unreported"] = [f for f in fields if f not in sums]
    if rule.get("model"):
        got["model"] = model
    if note:
        got["note"] = note
    return got


def usage_line(u):
    if u is None:
        return "USAGE=unknown: the transcript could not be read as a file of the run"
    if not u["events"]:
        return "USAGE=none: no line of the transcript is a usage report of the runtime (dispatch.output.usage)"
    return "USAGE=%s (%d event%s%s%s)" % (" ".join("%s=%d" % kv for kv in u["tokens"].items()) or "unreported", u["events"], "" if u["events"] == 1 else "s",
                                         "; not reported, so not counted: " + ",".join(u["unreported"]) if u.get("unreported") else "",
                                         "; " + u["note"] if u.get("note") else "")


INTERRUPT = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


class Interrupted(BaseException):
    """A SIGINT, SIGTERM or SIGHUP to the runner (Signals): the member's process group is stopped and the run ends as interrupted."""
    def __init__(self, signum):
        BaseException.__init__(self, signum)
        self.signum = signum


class Signals:
    """SIGINT, SIGTERM and SIGHUP while a run is under way. The first one is recorded: while the lead waits for the member (armed) it is raised there
    (Interrupted). The runner calls kill_group before clearing the run home. It watches the member's group for up to 5 seconds after TERM
    and, if needed, up to 30 seconds after KILL. A signal before the member starts is acted on at the next check. After the member has ended
    the signal is only noted, so the run's end is never cut short.
    A later one is recorded by nothing. A signal the runner was started with set to be ignored (nohup) stays ignored. SIGKILL cannot be caught:
    then private lifecycle evidence must prove member termination; an unknown spawn refuses recovery."""
    def __init__(self):
        self.sig, self.armed, self.old = None, False, {}

    def install(self):
        for s in INTERRUPT:
            cur = signal.getsignal(s)
            if cur == signal.SIG_IGN:
                continue
            self.old[s] = cur
            signal.signal(s, self.handle)

    def handle(self, signum, frame):
        if self.sig is not None:
            return
        self.sig = signum
        if self.armed:
            self.armed = False
            raise Interrupted(signum)

    def check(self):
        if self.sig is not None:
            raise Interrupted(self.sig)

    def restore(self):
        for s, h in self.old.items():
            signal.signal(s, h if h is not None else signal.SIG_DFL)


def clear_stale_finals(run):
    """Remove what a killed run left of its {final_message} directories (RUN/final.*): the message file, a name only, and the directory. A link in place
    of one is not followed and a directory in place of the file is left."""
    try:
        with os.scandir(run) as it:
            stale = [e.name for e in it if e.name.startswith(FINAL_PREFIX) and e.is_dir(follow_symlinks=False)]
    except OSError:
        return
    for name in stale:
        try:
            sfd = sub_fd(run, name)
        except OSError:
            continue
        try:
            if not stat.S_ISDIR(os.lstat(FINAL_NAME, dir_fd=sfd).st_mode):
                os.unlink(FINAL_NAME, dir_fd=sfd)
        except OSError:
            pass
        finally:
            os.close(sfd)
        try:
            rfd = os.open(run, O_DIR)
            try:
                os.rmdir(name, dir_fd=rfd)
            finally:
                os.close(rfd)
        except OSError:
            pass


def proc_of_run(pid, run, what):
    """Is pid a live process of this run: the runner (its command line names local_run.py and the run) or the member (its environment carries
    QARGI_MEMBER_RUN=run, which the member's runtime and its children inherit)? Read from /proc; False when it cannot be told. A relative path in the
    runner's command line is taken from the runner's working directory (/proc/PID/cwd), never from the checker's."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1:
        return False
    try:
        with open("/proc/%d/%s" % (pid, "cmdline" if what == "runner" else "environ"), "rb") as f:
            items = f.read(1 << 20).split(b"\0")
    except OSError:
        return False
    if what == "runner":
        if not any(i.endswith(b"local_run.py") for i in items):
            return False
        try:
            cwd = os.readlink("/proc/%d/cwd" % pid)
        except OSError:
            cwd = None
        names = [os.fsdecode(i) for i in items if i]
        return any(os.path.realpath(n) == run if os.path.isabs(n) else cwd is not None and os.path.realpath(os.path.join(cwd, n)) == run for n in names)
    return ("QARGI_MEMBER_RUN=" + run).encode() in items


def earlier_start(run, again):
    """Only private dispatch authority decides whether this is a retry."""
    store = A.Store(run)
    store.require_lock()
    store.authority(True)
    A.need(A.applied_record(store) is None, "run has an apply record; runtime retry refused")
    record = store.reconcile()
    if record["attempts"][-1]["dispatch"] is not None and not again:
        fail("%s has been run already; --again opens a new unverified attempt" % run)


KILL_GRACE = 5   # seconds for the member's process group to exit after TERM
KILL_WATCH = 30  # allow time for reaping after KILL on a loaded host


def group_left(pgid):
    """Observed live pids, or [pgid] for an addressable group of unknown membership.

    A member can fork after enumeration and exit before inspection. Only ESRCH
    proves the group gone; even a zombie-only sample remains busy or unknown.
    Other probe errors propagate as unknown, never as an empty group.
    """
    try:
        names = os.listdir("/proc")
    except OSError:
        names = []
    want, left = str(pgid).encode(), []
    for n in names:
        if not n.isdigit():
            continue
        try:
            with open("/proc/%s/stat" % n, "rb") as f:
                st = f.read()
        except (FileNotFoundError, ProcessLookupError):
            continue
        rest = st[st.rfind(b")") + 2:].split()      # after the command name: state, ppid, pgrp, ...
        if len(rest) > 2 and rest[0] not in (b"Z", b"X") and rest[2] == want:
            left.append(int(n))
    if left:
        return left
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return []
    return [pgid]


def kill_group(proc, grace=KILL_GRACE, kill_watch=KILL_WATCH):
    """Send TERM and watch the group for up to grace seconds (default 5).
    If it remains, send KILL and watch for up to kill_watch seconds (default 30).
    Reap the member and keep checking its group because descendants can outlive it.
    Return 0 as soon as the kernel reports the group gone, otherwise an observed
    count or a nonzero sentinel for unknown membership. Processes that moved to
    another group are beyond reach.
    """
    pg = proc.pid
    for sig, watch in ((signal.SIGTERM, grace), (signal.SIGKILL, kill_watch)):
        try:
            os.killpg(pg, sig)
        except ProcessLookupError:
            break
        except PermissionError:
            pass
        end = time.monotonic() + watch
        while True:
            proc.poll()
            try:
                remaining = group_left(pg)
            except OSError:
                remaining = None  # unknown must not stop TERM-to-KILL escalation
            if remaining == []:
                proc.poll()
                return 0
            if time.monotonic() >= end:
                break
            time.sleep(0.05)
    proc.poll()
    return len(group_left(pg))


def stopped_text(left):
    """Say stopped only when the kernel reported the group absent."""
    if not left:
        return "the member's process group was stopped"
    return "the member's process group remains busy or unknown after TERM and KILL"


def open_own(path, what):
    """Open path to write, new or replacing a file of its own, and return the file descriptor. It is refused when the final name is a link (O_NOFOLLOW),
    when it is anything but a regular file (a pipe in its place would stop the lead; a device or a socket is not ours to write) or when it has a second
    name (a hard link to a file elsewhere): the run directory is a member's to write, and a link planted as transcript, transcript.err or dispatch.json
    would make the lead truncate and overwrite the file it points to. The truncation comes after the checks, on the descriptor."""
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    except OSError as e:
        fail("cannot write %s (%s): %s" % (what, path, "it is a link or a pipe, not a plain file of its own" if e.errno in (errno.ELOOP, errno.ENXIO) else (e.strerror or e)))
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        os.close(fd)
        fail("%s (%s) is not a plain file of its own (a pipe, a device or a file with another name); it is written only as a new or a regular file" % (what, path))
    os.set_blocking(fd, True)
    os.ftruncate(fd, 0)
    return fd


def check_own(path, what):
    """Refuse, before anything is run, a path that open_own would refuse (a run that cannot record its end is not started)."""
    if os.path.lexists(path):
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            fail("%s (%s) is not a plain file of its own; remove it, or the run is refused" % (what, path))


def write_private(path, text):
    fd = open_own(path, "the run record")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)


def write_prompt(run, path, text):
    """Write the prompt file in RUN/prompt/ and nowhere else: the directory must be a real directory of the run (not a link out of it),
    the file a new or regular one (not a link, not a pipe), so the prompt can never overwrite what qargi recorded about the run."""
    d = os.path.join(run, PROMPT_DIR)
    if os.path.islink(d) or (os.path.exists(d) and not os.path.isdir(d)):
        fail("%s is not a plain directory of the run; the prompt file goes there and nowhere else" % d)
    os.makedirs(d, mode=0o700, exist_ok=True)
    if os.path.realpath(d) != os.path.join(os.path.realpath(run), PROMPT_DIR) or os.path.dirname(path) != d:
        fail("the prompt file %s is not inside %s" % (path, d))
    if os.path.lexists(path) and (os.path.islink(path) or not os.path.isfile(path)):
        fail("%s is not a plain file; the prompt file replaces only a file of its own" % path)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    except OSError as e:
        fail("cannot write the prompt file %s: %s" % (path, e.strerror or e))
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)


# ---- the member's last message ({final_message}) -------------------------------------------------------------------------------------

def kind_of(mode):
    for test, name in ((stat.S_ISLNK, "a link"), (stat.S_ISDIR, "a directory"), (stat.S_ISFIFO, "a pipe"), (stat.S_ISSOCK, "a socket"),
                       (stat.S_ISCHR, "a device"), (stat.S_ISBLK, "a device")):
        if test(mode):
            return name
    return "not a regular file"


def sub_fd(run, name):
    """A descriptor of the directory RUN/name, opened without following a link."""
    fd = os.open(run, O_DIR)
    try:
        return os.open(name, O_DIR, dir_fd=fd)
    finally:
        os.close(fd)


def set_aside(ofd, name):
    """OUT/name of an earlier run is renamed name.previous (over an older one), so nothing of an earlier run reads as this run's. True when there
    is one now: just set aside, or set aside by an earlier run that published none. check_own has refused, before anything was made, a name there
    that is not a plain file of its own; a rename moves the name only."""
    try:
        os.lstat(name, dir_fd=ofd)
    except FileNotFoundError:
        try:
            os.lstat(name + PREVIOUS, dir_fd=ofd)
            return True
        except FileNotFoundError:
            return False
    try:
        os.rename(name, name + PREVIOUS, src_dir_fd=ofd, dst_dir_fd=ofd)
    except OSError as e:
        fail("%s of an earlier run cannot be set aside as %s: %s; remove it, or the run is refused" % (name, name + PREVIOUS, e.strerror or e))
    return True


def make_final(run, final):
    """Make the directory of {final_message}, RUN/final.XXXXXXXXXXXX, new (mode 700): one of that name that exists refuses the run."""
    fd = os.open(run, O_DIR)
    try:
        os.mkdir(final["dir"], 0o700, dir_fd=fd)
    except OSError as e:
        fail("the directory of the member's last message %s cannot be made: %s" % (os.path.join(run, final["dir"]), e.strerror or e))
    finally:
        os.close(fd)


def take_final(run, final):
    """After the process: (state, data, why, kept). state is "ok" (data: the bytes to publish), "none" (no file), "empty" or "refused". The file is
    opened in the directory the run made (a link in its place is not followed), without following a link and without waiting for a writer, and taken
    only as a regular file with one name, of UTF-8 text without NUL, at most MAX_REPORT bytes. A name that is not taken is removed when it is a name
    only (a link, a pipe, a socket, a second name of a file elsewhere); a file of its own that is too large or not text is kept for the lead to read
    (kept: its path); a directory is left. The directory goes when it is empty."""
    try:
        sfd = sub_fd(run, final["dir"])
    except OSError as e:
        return "refused", None, "its directory %s is not the one the run made (%s)" % (os.path.join(run, final["dir"]), e.strerror or e), None
    state, data, why, keep = "refused", None, None, False
    try:
        try:
            fd = os.open(FINAL_NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=sfd)
        except FileNotFoundError:
            fd, state, why = None, "none", "the runtime wrote no last message to %s" % final["path"]
        except OSError as e:
            fd = None
            why = "%s is %s" % (final["path"], "a link" if e.errno == errno.ELOOP else "a socket" if e.errno == errno.ENXIO else "not readable (%s)" % (e.strerror or e))
        if fd is not None:
            try:
                st = os.fstat(fd)
                if not stat.S_ISREG(st.st_mode):
                    why = "%s is %s, not a file" % (final["path"], kind_of(st.st_mode))
                elif st.st_nlink != 1:
                    why = "%s has another name (a hard link to a file elsewhere)" % final["path"]
                else:
                    raw, keep = b"", True
                    while len(raw) <= MAX_REPORT:
                        chunk = os.read(fd, MAX_REPORT + 1 - len(raw))
                        if not chunk:
                            break
                        raw += chunk
                    try:
                        text = raw.decode("utf-8")
                    except UnicodeDecodeError:
                        text = None
                    if len(raw) + int(not raw.endswith(b"\n")) > MAX_REPORT:
                        why = "%s is over %d bytes" % (final["path"], MAX_REPORT)
                    elif text is None or "\0" in text:
                        why = "%s is not text" % final["path"]
                    elif not text.strip():
                        state, why, keep = "empty", "the runtime's last message in %s is empty" % final["path"], False
                    else:
                        state, data, keep = "ok", (raw if raw.endswith(b"\n") else raw + b"\n"), False
            finally:
                os.close(fd)
        try:
            st = os.lstat(FINAL_NAME, dir_fd=sfd)
            if not keep and not stat.S_ISDIR(st.st_mode):
                os.unlink(FINAL_NAME, dir_fd=sfd)            # a name only: what a link or a second name points to is untouched
        except OSError:
            pass
    finally:
        os.close(sfd)
    try:
        rfd = os.open(run, O_DIR)
        try:
            os.rmdir(final["dir"], dir_fd=rfd)
        finally:
            os.close(rfd)
    except OSError:
        pass
    return state, data, why, (final["path"] if keep else None)


def publish(ofd, name, data):
    """Write data as OUT/name: a new file (mode 644) renamed over the name, so a link, a pipe or a second name there is replaced, never written
    through or waited on. None, or why it was not published (the new file is removed then)."""
    tmp = ".%s.%s" % (name, secrets.token_hex(6))
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=ofd)
    except OSError as e:
        return e.strerror or str(e)
    try:
        with os.fdopen(fd, "wb") as f:
            os.fchmod(f.fileno(), 0o644)
            f.write(data)
        os.rename(tmp, name, src_dir_fd=ofd, dst_dir_fd=ofd)
    except OSError as e:
        try:
            os.unlink(tmp, dir_fd=ofd)
        except OSError:
            pass
        return e.strerror or str(e)
    return None


def drop_previous(ofd, name):
    """Remove name.previous now that this run published name (a link or a file: the name only; a directory is left)."""
    try:
        if not stat.S_ISDIR(os.lstat(name + PREVIOUS, dir_fd=ofd).st_mode):
            os.unlink(name + PREVIOUS, dir_fd=ofd)
    except OSError:
        pass


def finish_report(run, out, final, previous):
    """Take the member's last message from its private file and publish it as OUT/report.md; (the record of what became of it and of the report of
    an earlier run (previous: one was set aside), for dispatch.json and the output; the bytes published, or None)."""
    state, data, why, kept = take_final(run, final)
    rec = {"final_message": final["path"], "report": None, "bytes": None, "state": state, "why": why, "kept": kept}
    if state == "ok":
        ofd = sub_fd(run, "out")
        try:
            bad = publish(ofd, REPORT, data)
            if bad is None:
                drop_previous(ofd, REPORT)
        finally:
            os.close(ofd)
        if bad is None:
            rec.update(state="published", report=os.path.join(out, REPORT), bytes=len(data))
        else:
            rec.update(state="refused", why="it could not be published as %s: %s" % (os.path.join(out, REPORT), bad))
    published = rec["state"] == "published"
    rec["previous"] = "none" if not previous else "replaced" if published else "kept"
    return rec, (data if published else None)


def report_lines(rec, out):
    lines = []
    if rec["state"] == "published":
        lines.append("REPORT=%s (%d bytes: the member's last message)" % (rec["report"], rec["bytes"]))
    else:
        lines.append("REPORT=none: %s%s" % (rec["why"], "; the file is kept for you to read" if rec["kept"] else ""))
    if rec["previous"] == "replaced":
        lines.append("PREVIOUS_REPORT=replaced: the report of the earlier run is replaced by this run's")
    elif rec["previous"] == "kept":
        lines.append("PREVIOUS_REPORT=kept as %s: this run published no report, so the earlier one is not taken for this run's" % os.path.join(out, REPORT + PREVIOUS))
    return lines


def out_has_patches(out, *, strict=False):
    """Does OUT hold a patch or a bundle (*.patch or run.bundle in OUT or a directory directly in it, as local verify looks)? No link is followed."""
    def names(d):
        try:
            with os.scandir(d) as it:
                return [(e.name, e.path, e.is_dir(follow_symlinks=False)) for e in it]
        except OSError:
            if strict:
                raise
            return []
    for name, path, isdir in names(out):
        if name.endswith(".patch") or name == "run.bundle":
            return True
        if isdir and any(n.endswith(".patch") or n == "run.bundle" for n, _, _ in names(path)):
            return True
    return False


WORKTREE_TIMEOUT = 60
INSPECTION_GIT = shutil.which("git", path=clean_path())
if INSPECTION_GIT:
    INSPECTION_GIT = os.path.realpath(INSPECTION_GIT)
INSPECTION_BYTES_MAX = 512 << 20
INSPECTION_ENTRIES_MAX = 100000


class InspectionError(ValueError):
    """A fixed diagnostic, never source configuration or subprocess stderr."""


def inspection_unknown(reasons, why):
    if reasons is not None:
        reasons.append(why)
    return None


def inspection_env():
    return {"PATH": PE.DEFAULT_PATH, "HOME": "/nonexistent", "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_ATTR_NOSYSTEM": "1", "GIT_OPTIONAL_LOCKS": "0",
            "GIT_TERMINAL_PROMPT": "0", "GIT_ALLOW_PROTOCOL": "", "GIT_NO_LAZY_FETCH": "1",
            "GIT_SSH_COMMAND": "false", "GIT_ASKPASS": "false", "GIT_NO_REPLACE_OBJECTS": "1"}


class InspectionBudget:
    """One traversal budget for the clone and all populated submodules."""
    def __init__(self):
        self.deadline = time.monotonic() + WORKTREE_TIMEOUT
        self.entries = INSPECTION_ENTRIES_MAX
        self.inspected_modules = set()
        self.empty_gitlinks = set()
        self.remaining = INSPECTION_BYTES_MAX

    def tick(self):
        self.entries -= 1
        if self.entries < 0:
            raise InspectionError("metadata traversal/read-step limit exceeded")
        if time.monotonic() > self.deadline:
            raise InspectionError("metadata copy time limit exceeded")


def inspection_copy(gfd, dest, budget):
    """Copy bounded regular metadata through directory fds, never a source link.

    Return whether the private configuration enables case folding.
    The copy can mix moments of a concurrent writer. It is not an immutable view
    of the source; importantly Git never opens the source metadata or its config.
    """
    tick = budget.tick
    def copy(srcfd, name, target, depth=0):
        tick()
        if os.path.relpath(target, dest) in ("objects/info/alternates", "objects/info/http-alternates"):
            raise InspectionError("unsupported metadata layout or indirection")
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=srcfd)
        try:
            st = os.fstat(fd)
            if stat.S_ISDIR(st.st_mode):
                if depth > 64:
                    raise InspectionError("metadata directory depth limit exceeded")
                os.mkdir(target)
                with os.scandir(fd) as it:
                    for entry in it:
                        copy(fd, entry.name, os.path.join(target, entry.name), depth + 1)
            elif stat.S_ISREG(st.st_mode):
                if st.st_size > budget.remaining:
                    raise InspectionError("metadata byte limit exceeded (512 MiB in 0.2.13)")
                if target == os.path.join(dest, "config") and st.st_size > GIT_CONFIG_MAX:
                    raise InspectionError("Git config byte limit exceeded (1 MiB)")
                with open(target, "xb") as out:
                    remaining = st.st_size
                    while remaining:
                        tick()
                        data = os.read(fd, min(1 << 20, remaining))
                        if not data:
                            raise InspectionError("metadata changed during copying")
                        out.write(data)
                        remaining -= len(data)
                    if os.read(fd, 1):
                        raise InspectionError("metadata changed during copying")
                budget.remaining -= st.st_size
                after = os.fstat(fd)
                if (st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                    raise InspectionError("metadata changed during copying")
                # Git compares index entry times with the index file's timestamp
                # to detect same-length writes within a filesystem clock tick.
                # A fresh copy timestamp can incorrectly make a racy entry clean.
                if target == os.path.join(dest, "index"):
                    os.utime(target, ns=(st.st_atime_ns, st.st_mtime_ns))
            else:
                raise InspectionError("metadata contains a special file")
        finally:
            os.close(fd)
    # Unsupported layouts and indirections are rejected even though not copied.
    with os.scandir(gfd) as it:
        for entry in it:
            tick()
            if entry.name in ("commondir", "config.worktree", "reftable", "shallow") or entry.name.startswith("sharedindex."):
                raise InspectionError("unsupported metadata layout or indirection")
    for parent, forbidden in (("info", ("grafts",)), ("objects/info", ("alternates", "http-alternates"))):
        fd = os.dup(gfd)
        try:
            for part in parent.split("/"):
                newfd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                os.close(fd)
                fd = newfd
            with os.scandir(fd) as it:
                for entry in it:
                    tick()
                    if entry.name in forbidden:
                        raise InspectionError("unsupported metadata layout or indirection")
        except FileNotFoundError:
            pass
        finally:
            os.close(fd)
    for name in ("HEAD", "config", "index", "packed-refs", "objects", "refs"):
        try:
            mode = os.stat(name, dir_fd=gfd, follow_symlinks=False).st_mode
        except FileNotFoundError:
            if name in ("HEAD", "config", "objects", "refs"):
                raise
            continue
        if not (stat.S_ISDIR(mode) if name in ("objects", "refs") else stat.S_ISREG(mode)):
            raise InspectionError("metadata is not a regular file or plain directory")
        if name == "config" and os.stat(name, dir_fd=gfd, follow_symlinks=False).st_size > GIT_CONFIG_MAX:
            raise InspectionError("Git config byte limit exceeded (1 MiB)")
        copy(gfd, name, os.path.join(dest, name))
    with open(os.path.join(dest, "config"), "rb") as f:
        entries = config_entries(f.read(GIT_CONFIG_MAX + 1))
    if entries is None or any(k.startswith(("include.", "includeif.")) or
                              (k.startswith("extensions.") and k != "extensions.objectformat") for k in entries):
        raise InspectionError("unsupported or unreadable Git configuration")
    if entries.get("core.repositoryformatversion", ["0"]) not in (["0"], ["1"]):
        raise InspectionError("unsupported repository format")
    fmt = entries.get("extensions.objectformat", ["sha1"])
    if len(fmt) != 1 or fmt[0] not in ("sha1", "sha256"):
        raise InspectionError("unsupported object format")
    boolean = ("true", "false", "yes", "no", "on", "off", "0", "1", "")
    safe = ""
    ignore_case = False
    for key, allowed in (("filemode", boolean), ("ignorecase", boolean), ("symlinks", boolean),
                         ("autocrlf", boolean + ("input",)), ("eol", ("lf", "crlf", "native"))):
        values = entries.get("core." + key)
        if values:
            value = "true" if values[-1] is None and key != "eol" else values[-1]
            value = value.lower() if isinstance(value, str) else value
            if value not in allowed:
                raise InspectionError("unsupported core configuration value")
            if key == "ignorecase":
                ignore_case = value in ("true", "yes", "on", "1")
            safe += " %s = %s\n" % (key, value or "false")
    with open(os.path.join(dest, "config"), "w") as f:
        f.write("[core]\n repositoryformatversion = " + ("1" if fmt[0] == "sha256" else "0") +
                "\n bare = false\n fsmonitor = false\n hooksPath = /dev/null\n untrackedCache = false\n" + safe)
        if fmt[0] == "sha256":
            f.write("[extensions]\n objectFormat = sha256\n")
    return ignore_case


def run_inspection_git(gd, clone, args, data=None, *, accepted=(0,)):
    env = dict(inspection_env(), GIT_DIR=gd, GIT_WORK_TREE=clone)
    result = subprocess.run([INSPECTION_GIT] + args, cwd=gd, env=env,
                            stdin=subprocess.DEVNULL if data is None else None, input=data,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=WORKTREE_TIMEOUT, check=False)
    # Even a successful status can warn about unreadable paths and omit them.
    if result.returncode not in accepted or result.stderr:
        raise InspectionError("Git inspection failed (invalid or unsupported repository data)")
    return result


def inspection_git(gd, clone, args, data=None):
    return run_inspection_git(gd, clone, args, data).stdout


def inspect_clone(clone, operation, reasons):
    """Inspect through a private metadata copy and trusted config, or unknown.

    Trusted run ancestors may be links; clone and .git must be plain directories.
    No process outside the original process group is contained by this inspection.
    """
    clone = os.path.abspath(clone)
    clone = os.path.join(os.path.realpath(os.path.dirname(clone)), os.path.basename(clone))
    try:
        if not INSPECTION_GIT or os.path.commonpath((INSPECTION_GIT, os.path.dirname(clone))) == os.path.dirname(clone):
            return inspection_unknown(reasons, "trusted inspection Git is unavailable")
        private = os.path.realpath(paths.state())
        if any(os.path.commonpath((private, p)) == p for p in (clone, os.path.join(os.path.dirname(clone), "out"))):
            return inspection_unknown(reasons, "inspection state directory is inside member output or clone")
        os.makedirs(private, mode=0o700, exist_ok=True)
        with contextlib.ExitStack() as stack:
            cfd = os.open(clone, O_DIR)
            stack.callback(os.close, cfd)
            gfd = os.open(".git", O_DIR, dir_fd=cfd)
            stack.callback(os.close, gfd)
            budget = InspectionBudget()
            with tempfile.TemporaryDirectory(prefix="inspect.", dir=private) as gd:
                ignore_case = inspection_copy(gfd, gd, budget)
                return operation(gd, clone, cfd, gfd, budget, ignore_case)
    except InspectionError as e:
        return inspection_unknown(reasons, str(e))
    except subprocess.TimeoutExpired:
        return inspection_unknown(reasons, "Git inspection time limit exceeded")
    except (OSError, ValueError, subprocess.SubprocessError):
        return inspection_unknown(reasons, "inspection metadata or trusted storage could not be read or copied")


def commit_count(gd, wt, *revisions):
    count = inspection_git(gd, wt, ["rev-list", "--count", *revisions, "--not", "--remotes=origin"])
    if not count.strip().isdigit():
        raise InspectionError("Git inspection returned an invalid commit count")
    return int(count.strip())


def clone_commits(clone, branches=False, reasons=None):
    revisions = ["--branches", "HEAD"] if branches else ["HEAD"]
    return inspect_clone(clone, lambda gd, wt, *_: commit_count(gd, wt, *revisions), reasons)


def verification_commits(clone, reasons=None):
    """Observe the source tip and count in the same isolated repository."""
    def observe(gd, wt, *_):
        head = inspection_git(gd, wt, ["rev-parse", "--verify", "HEAD^{commit}"]).strip().decode("ascii")
        return commit_count(gd, wt, "--branches", "HEAD"), head
    return inspect_clone(clone, observe, reasons)


def publish_diagnostics(root, check):
    """Stage the complete comparison before any same-directory rename."""
    names = ("refs.after", "refs.accepted", "refs.diff")
    fd = os.open(root, O_DIR)
    staged = {}
    try:
        for name in names:
            try:
                st = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                raise InspectionError("preserve linked diagnostic or special file " + name)
        for name in names:
            tmp = "." + name + "." + secrets.token_hex(12)
            target = os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600, dir_fd=fd)
            staged[name] = tmp
            with os.fdopen(target, "wb") as dest, open(os.path.join(check, name), "rb") as src:
                shutil.copyfileobj(src, dest)
                dest.flush()
                os.fsync(target)
        for name in names:
            os.replace(staged[name], name, src_dir_fd=fd, dst_dir_fd=fd)
            del staged[name]
        os.fsync(fd)
    finally:
        try:
            for tmp in staged.values():
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(tmp, dir_fd=fd)
        finally:
            os.close(fd)


def patch_series(root, *, strict=False, fingerprints=None):
    """The same byte order and digest inputs as review apply."""
    os.close(A.directory(root + "/out", private_leaf=False))
    try:
        fd = A.directory(root + "/out/patches", private_leaf=False)
    except FileNotFoundError:
        return None
    try:
        remaining = INSPECTION_BYTES_MAX
        series, data = [], b""
        for name in sorted(os.listdir(fd), key=os.fsencode):
            if name.endswith(".patch"):
                data = A.read_at(fd, name, remaining)
                remaining -= len(data)
                series.append(A.digest(data))
                if fingerprints is not None:
                    fingerprints.append(A.digest(os.fsencode(name) + b"\0" + series[-1].encode()))
            elif strict:
                raise InspectionError("unexpected content in patch directory")
        return series, data[:71]  # Only the final mail's From line supplies a candidate tip.
    finally:
        os.close(fd)


def source_head(saved):
    fd = A.directory(saved)
    try:
        try:
            observed = A.read_at(fd, "source-head", 64, 0o600).decode("ascii")
        except FileNotFoundError:
            return None
    finally:
        os.close(fd)
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", observed):
        raise InspectionError("invalid saved source tip")
    return observed


def check_series(series, base, applied):
    digest = A.digest("".join(h + "\n" for h in series).encode("ascii"))
    if (applied.get("series") != digest or applied.get("base") != base
            or applied.get("npatch", len(series)) != len(series)):
        raise InspectionError("saved series does not match the completed apply")


def collected_source(gd, saved, base, applied):
    """Prove the original linear series, without equating its tip to git am's."""
    observed = source_head(saved)
    patches = patch_series(saved)
    if patches is None:
        if applied and "series" not in applied and "npatch" not in applied:
            return observed
        return None
    series, data = patches
    if not series:
        return None
    if applied:
        check_series(series, base, applied)
    # The mail header is only a candidate, including for a legacy generation
    # without an observed tip. Reproduce every patch in the private copy.
    match = re.match(rb"From ([0-9a-f]{40}|[0-9a-f]{64}) ", data)
    if not match or not base:
        return None
    tip = match[1].decode("ascii")
    if observed and observed != tip:
        return None
    span = base + ".." + tip
    parents = inspection_git(gd, gd, ["rev-list", "--reverse", "--parents",
                                      "--max-count=" + str(len(series) + 1), span]).splitlines()
    if len(parents) != len(series):
        return None
    previous = base.encode("ascii")
    for line in parents:
        commit, _, parent = line.partition(b" ")
        if parent != previous:
            return None
        previous = commit
    with tempfile.TemporaryDirectory(dir=gd) as tmp:
        inspection_git(gd, gd, ["format-patch", "-q", "--binary", "--ignore-submodules=none", "--numbered-files", "-o", tmp, span])
        for n, expected in enumerate(series, 1):
            if file_sha256(os.path.join(tmp, str(n))) != expected:
                return None
    return tip


def interrupted_checkout(listing, prefix, ref):
    """Include detached and missing registrations, even without a branch."""
    A.need(listing.endswith(b"\0\0"), "incomplete worktree listing")
    matches = []
    for record in listing[:-2].split(b"\0\0"):
        path, *fields = record.split(b"\0")
        A.need(path.startswith(b"worktree "), "invalid worktree listing")
        path = os.fsdecode(path[9:])
        if b"branch " + os.fsencode(ref) in fields:
            matches.append(path)
        else:
            A.need(not path.startswith(prefix), "interrupted checkout no longer holds its branch")
    A.need(len(matches) <= 1, "ambiguous interrupted worktrees")
    if matches:
        A.need(re.fullmatch(re.escape(prefix) + "[a-zA-Z0-9]{6}", matches[0]),
               "unproved worktree ownership")
        return matches[0]
    return ""


def resume_product(store, status, branch):
    """Bind recovery to the private apply and the same saved collection."""
    store.require_lock()
    row = store.registry()
    A.need(row and row.get("class") == "write" and not row.get("closed") and not row.get("cleaned"),
           "recovery requires an open write run")
    applied = A.applied_record(store)
    A.need(applied and applied["status"] == status and applied.get("branch") == branch
           and type(applied.get("schema")) is int and applied["schema"] == 1,
           "conflicting private apply record")
    if "lifecycle" in row:
        A.need(status == "built", "Git-child liveness is unknown")
        saved = store.saved_copy()
        base = store.show()["prepared"]["base_sha"]
    else:
        store.clean_history()
        saved = store.root + "/runs/" + store.id
        base = report_scan.legacy_base(saved, row["base"])
        if status == "started" and os.path.lexists(store.run):
            A.need(report_scan.legacy_base(store.run, row["base"]) == base,
                   "base changed during interrupted apply")
    patches = patch_series(saved, strict=True)
    A.need(patches and patches[0], "missing verified patches")
    check_series(patches[0], base, applied)
    if status == "built":
        A.need(type(applied.get("npatch")) is int, "missing private patch count")
    for root in (saved, store.run):
        if root == store.run and not os.path.lexists(root):
            continue
        if root != saved:
            A.need(patch_series(root, strict=True) == patches, "patches changed during interrupted apply")
        if os.path.lexists(root + "/applied"):
            A.need(status == "built", "conflicting applied marker")
            check_apply_marker(root, applied)
    return base


def check_apply_marker(root, applied):
    marker = reports.read(root + "/applied", 4096).decode()
    match = re.fullmatch(r"(\S+)[ \t]+(\S+)(?:[ \t]+\S+)?\n", marker)
    if not match or match.groups() != (applied["branch"], applied["tip"]) or "\0" in marker:
        raise InspectionError("applied marker disagrees with the private apply")


def check_apply_mirrors(applied, *roots):
    for root in roots:
        if root and os.path.lexists(root + "/applied"):
            A.need(applied and applied["status"] in ("built", "done"),
                   "applied marker without private authority")
            check_apply_marker(root, applied)


def legacy_apply(run, saved, branch, applied, patches):
    """Check a completed apply independently of clone availability."""
    if applied["status"] != "done":
        raise InspectionError("unfinished legacy apply; preserve the branch and record, then inspect before retrying review apply")
    if type(applied.get("schema", 1)) is not int or applied.get("schema", 1) != 1:
        raise InspectionError("unsupported legacy apply record")
    series = any(key in applied for key in ("base", "series", "npatch"))
    for root in (run, saved):
        if root is None:
            continue
        # Source-head-only live recovery did not require a saved mirror.
        if root == saved and run and not series and not os.path.lexists(saved + "/applied"):
            continue
        check_apply_marker(root, applied)
    if not series:
        if not run or patches is not None or not source_head(saved):
            raise InspectionError("missing private evidence for the legacy series")
        return None
    base = applied.get("base")
    if (not isinstance(branch, str) or not branch or not isinstance(base, str)
            or base != report_scan.legacy_base(saved, branch)
            or type(applied.get("npatch")) is not int or applied["npatch"] < 1
            or not patches):
        raise InspectionError("invalid or conflicting legacy apply base or series")
    check_series(patches[0], base, applied)
    return base


def legacy_product(store, action, staged=None):
    """Decide whether a legacy write product is already bound, under fd 7."""
    store.require_lock()
    row = store.registry()
    A.need(row and "lifecycle" not in row and row.get("class") == "write", "not a legacy write run")
    applied = A.applied_record(store)
    saved = store.root + "/runs/" + store.id
    live = store.run if os.path.lexists(store.run) else None
    marked = any(os.path.lexists(root + "/applied") for root in (saved, live) if root)
    store.legacy_check()
    if action in ("verify", "observe"):
        A.need(action == "observe" or not row.get("closed"), "closed legacy run cannot replace its verified product")
        if not applied and not marked:
            if os.path.lexists(saved):
                store.clean_history()
                previous = patch_series(saved, strict=True)
                if action == "verify" and previous and previous[0]:
                    for root in (live, staged):
                        if root:
                            A.need(patch_series(root, strict=True) == previous,
                                   "preserve the previous verified collection before replacement")
            if staged:
                A.need(not os.path.lexists(staged + "/applied"), "apply marker appeared during save")
            return None
    if action == "close":
        A.need(live and not row.get("closed"), "manual close needs an open live run")
        A.need(not applied and not marked, "legacy run has apply evidence; finish review apply before cleanup")
    A.need(not marked or applied, "legacy applied marker has no private apply record")
    A.need(not (row.get("closed") and applied), "conflicting manual close and private apply")
    if not applied and not row.get("closed") and action == "clean" and not live:
        raise A.Refuse("saved work was never applied: qargi review apply --from-saved " + store.id)
    # clean_history rejects a save whose captured registry row was
    # already closed. The private pre-close generation remains frozen.
    _, _, _, saved = store.clean_history()
    patches = patch_series(saved, strict=True)
    if applied:
        legacy_apply(live, saved, row.get("base"), applied, patches)
    if live:
        A.need(patch_series(live, strict=True) == patches, "live patches differ from the verified legacy series")
    if action == "clean" and not applied and not row.get("closed"):
        A.need(not patches or not patches[0], "legacy patches were never applied")
    return applied


def apply_proof(applied):
    if applied is None:
        return None
    return dict(branch=applied["branch"], tip=applied["tip"], status=applied["status"],
                digest=A.digest(A.encode(applied)))


def resumed_product(store, pending, live):
    """Check every surviving mail against the private intent, even after recursive removal began."""
    row = store.authority()
    A.need(row.get("class") == "write", "not a lifecycle write run")
    deleting = pending["phase"] == "deleting"
    proof = pending.get("product")
    applied = A.applied_record(store)
    A.need(not applied or applied["status"] == "done", "unfinished apply; preserve the run")
    A.need(not (row.get("closed") and applied), "conflicting manual close and private apply")
    if applied:
        A.need(type(applied.get("schema", 1)) is int and applied.get("schema", 1) == 1,
               "unsupported private apply record")
    if proof:
        A.need(bool(row.get("closed")) == proof["closed"] and
               (not applied or apply_proof(applied) == proof["apply"]), "cleanup apply evidence changed")
        applied = proof["apply"]
    if not deleting:
        # Before private deletion the original state and marker must still
        # validate. Ownership alone cannot establish a verified generation.
        _, _, _, saved = store.clean_history(product=True)
        A.need(saved or not (applied or row.get("closed")), "missing verified cleanup generation")
        check_apply_mirrors(applied, saved, live)
        if proof["source"]:
            A.need(source_head(saved) == proof["source"], "saved source changed during cleanup")

    seen = {}
    for label, out in store.output_generations(pending, live):
        root = os.path.dirname(out)
        check_apply_mirrors(applied, root)
        if deleting and proof and label == "saved":
            fd = A.directory(root)
            try:
                try:
                    marker = A.read_at(fd, "attempt", 96, 0o600)
                except FileNotFoundError:
                    pass  # Any part of a generation may have been removed.
                else:
                    A.need(A.digest(marker) == proof["marker"], "cleanup attempt marker changed")
                if proof["source"]:
                    A.need(source_head(root) in (None, proof["source"]), "saved source changed during cleanup")
            finally:
                os.close(fd)
        entries = seen[label] = []
        series = patch_series(root, strict=True, fingerprints=entries)
        if not entries:
            continue
        if proof:
            A.need(set(entries) <= set(proof["mail"].get(label, [])),
                   "new or changed patches in " + label + "; preserve the run")
        else:
            # A deleting intent without per-file proof can still establish a
            # complete series from the private apply. Never infer a subset.
            A.need(applied and type(applied.get("npatch")) is int and type(applied.get("base")) is str
                   and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", applied["base"]),
                   "missing private cleanup patch evidence; preserve the run")
            check_series(series[0], applied["base"], applied)
    if not deleting:
        for label, expected in proof["mail"].items():
            if label == "live" and (not live or pending["work"]["run"]["phase"] == "staged"):
                continue
            A.need(seen.get(label, []) == expected, "missing cleanup patches in " + label)
    return applied


def lifecycle_product(store, live, *, removing=True, product=None):
    """Check the generation independently of any reachable clone commits."""
    pending = store.clean_pending()
    if pending and ("product" in pending or pending["phase"] == "deleting"):
        return resumed_product(store, pending, live)
    row, _, base, saved = store.clean_history()
    A.need("lifecycle" in row and row.get("class") == "write", "not a lifecycle write run")
    applied = A.applied_record(store)
    closed = row.get("closed")
    A.need(not (closed and applied), "conflicting manual close and private apply")
    A.need(not applied or applied["status"] == "done", "unfinished apply; preserve the run")
    check_apply_mirrors(applied, live, saved)

    def collect(label, root):
        # Record only the mail read by the checks below. Never learn a new
        # baseline from an interrupted removal or from a second read of OUT.
        fingerprints = product["mail"].setdefault(label, []) if product is not None else None
        mail = patch_series(root, strict=True, fingerprints=fingerprints)
        # Pending intents here predate the inventory. A manual close and
        # matching mirrors say nothing about the bytes at cleanup start.
        A.need(not (pending and closed and mail and mail[0]),
               "missing private cleanup patch evidence for manual close in " + label + "; preserve the run")
        return mail

    if product is not None:
        product.update(apply=apply_proof(applied), closed=bool(closed), mail={}, source=None)
    series = collect("saved", saved) if saved else None
    # Before an intent, even an interrupted save can hold unique patches.
    # A discard resumed without the flag has no verified exclusion.
    for label, out in store.output_generations(pending, live):
        if label == "live" or (label == "saved" and saved):
            continue
        # This includes every aN.saved.K, even after another apply.
        root = os.path.dirname(out)
        check_apply_mirrors(applied, root)
        if removing:
            other = collect(label, root)
            A.need(not other or not other[0] or other == series,
                   "unverified patches remain in " + label + "; preserve the run")
    current = None
    if live and os.path.lexists(live + "/out"):
        current = collect("live", live)
    if not applied and not closed:
        A.need(not any(p and p[0] for p in (series, current)),
               "collected patches were never applied; use qargi review apply " +
               (store.run if live else "--from-saved " + store.id))
        return None
    A.need(saved, "no verified generation for the apply or manual close; preserve the run")
    if live and not (pending and pending["work"]["run"]["phase"] == "staged" and not current):
        A.need(current == series, "live patches differ from the verified generation; preserve both")
    if applied:
        A.need(type(applied.get("schema", 1)) is int and applied.get("schema", 1) == 1,
               "unsupported private apply record")
        if any(k in applied for k in ("base", "series", "npatch")):
            A.need(series and series[0] and type(applied.get("npatch")) is int,
                   "missing verified patches or apply count; preserve the run")
            check_series(series[0], base, applied)
        else:
            source = source_head(saved)
            A.need(series is None and source, "missing verified source for private apply")
            if product is not None:
                product["source"] = source
    return applied


def cleanup_commits(clone, store, reasons=None):
    """Count all work beyond trusted starting refs and all uncovered work."""
    def counts(gd, wt, *_):
        row, refs, base, saved = store.clean_history()
        # Only origin tips also present in the lead's snapshot are exclusions.
        # Moving a tracking ref in the clone cannot hide new work.
        roots = set()
        for line in refs.splitlines():
            fields = line.split()
            if len(fields) != 3:
                continue
            side, ref, oid = fields
            if row.get("url"):
                ref, oid = oid, ref
                if side != b"remote":
                    continue
            elif side != b"local":
                continue
            if ref.startswith(b"refs/heads/") and re.fullmatch(rb"[0-9a-f]{40}|[0-9a-f]{64}", oid):
                if "lifecycle" not in row and ref == b"refs/heads/" + os.fsencode(row.get("base", "")):
                    # Resolve this root separately. A later fast-forward
                    # must not sneak back in through a moved tracking ref.
                    base = oid.decode("ascii")
                else:
                    roots.add(oid)
        origin = inspection_git(gd, wt, ["for-each-ref", "--format=%(objectname)", "refs/remotes/origin"])
        roots.intersection_update(origin.splitlines())
        source = None
        write = saved is not None and row.get("class") == "write"
        legacy = "lifecycle" not in row
        applied = None
        if write and legacy:
            applied = A.applied_record(store)
            if applied:
                original = legacy_apply(store.run, saved, row.get("base"), applied, patch_series(saved, strict=True))
                base = original or base
                source = collected_source(gd, saved, base, applied)
                if not source:
                    raise InspectionError("cannot reproduce the original legacy series")
            elif row.get("closed"):
                # refs.before is copied from the member even on a repeat
                # save. Only the private verification snapshot can vouch
                # for this exclusion, including for an empty collection.
                if not base:
                    raise InspectionError("missing verified manual close base")
        if base:
            roots.add(base.encode("ascii"))
        exclusions = b"".join(b"^" + oid + b"\n" for oid in roots)

        def count(extra=()):
            raw = inspection_git(gd, wt, ["rev-list", "--count", "--branches", "HEAD", *extra, "--stdin"], exclusions)
            if not raw.strip().isdigit():
                raise InspectionError("invalid cleanup commit count")
            return int(raw)

        total = count()
        if total and write:
            if not legacy:
                applied = A.applied_record(store)
                if applied and applied["status"] == "done":
                    source = collected_source(gd, saved, base, applied)
            if not applied and row.get("closed"):
                source = collected_source(gd, saved, base, None)
        return total, count(["^" + source]) if source else total
    try:
        return inspect_clone(clone, counts, reasons)
    except A.Refuse:
        return inspection_unknown(reasons, "cleanup history could not be authenticated")


def inspect_index(gd, clone):
    """Expose hidden tracked edits in this private copy, including odd pathnames."""
    def entries():
        assume, skip, links = [], [], {}
        for entry in inspection_git(gd, clone, ["ls-files", "-v", "--stage", "-z"]).split(b"\0"):
            if not entry:
                continue
            header, _, name = entry.partition(b"\t")
            tag, mode, oid, stage = header.split()
            if len(tag) != 1 or not name:
                raise InspectionError("invalid index entry")
            if tag.islower():
                assume.append(name)
            if tag.upper() == b"S":
                skip.append(name)
            if mode == b"160000":
                if stage != b"0":
                    raise InspectionError("unmerged submodule")
                links[name] = oid
        return assume, skip, links

    assume, skip, links = entries()
    if not assume and not skip:
        return links
    index = os.path.join(gd, "index")
    before = os.stat(index)
    for option, names in (("--no-assume-unchanged", assume), ("--no-skip-worktree", skip)):
        if names:
            inspection_git(gd, clone, ["update-index", option, "-z", "--stdin"], b"\0".join(names) + b"\0")
    # Retain racy timestamp detection for every other entry as well.
    os.utime(index, ns=(before.st_atime_ns, before.st_mtime_ns))
    assume, skip, after = entries()
    if assume or skip or after != links:
        raise InspectionError("index flags can conceal tracked changes")
    return links


def worktree_changes(clone, reasons=None, *, cleanup=None):
    """None (it cannot be told), or (tracked, untracked): the paths of the clone with uncommitted changes to tracked files (staged or not, deleted
    included) and untracked files Git does not ignore. Only the private metadata
    copy and its minimal configuration reach Git; no member filter is defined."""
    def inspect(*args):
        return inspect_worktree(*args, cleanup=cleanup)

    changes = inspect_clone(clone, inspect, reasons)
    if changes is None:
        return None
    return tuple([path.decode("utf-8", "replace") for path in group] for group in changes)


@contextlib.contextmanager
def inspection_directory(parent, parts, budget):
    """Open a Git-supplied relative path beneath an anchored directory."""
    fd = os.dup(parent)
    try:
        for part in parts:
            budget.tick()
            if part in (b"", b".", b"..", b".git"):
                raise InspectionError("invalid submodule path")
            child = os.open(part, O_DIR, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


@contextlib.contextmanager
def module_metadata(wt, root_git, depth, budget):
    """Accept a plain .git or the relative gitfile produced by submodule update.

    Never ask Git to discover the directory. Consume the exact ascent back
    to the clone lexically, then open only below its anchored .git/modules.
    """
    st = os.stat(".git", dir_fd=wt, follow_symlinks=False)
    if stat.S_ISDIR(st.st_mode):
        fd = os.open(".git", O_DIR, dir_fd=wt)
        try:
            yield fd
        finally:
            os.close(fd)
        return
    if not stat.S_ISREG(st.st_mode) or st.st_size > min(4096, budget.remaining):
        raise InspectionError("unsupported submodule gitfile")
    fd = os.open(".git", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=wt)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise InspectionError("unsupported submodule gitfile")
        data = os.read(fd, 4097)
    finally:
        os.close(fd)
    budget.remaining -= len(data)
    prefix = b"gitdir: " + b"../" * depth + b".git/"
    if len(data) != st.st_size or not data.startswith(prefix + b"modules/") or data.count(b"\n") != 1 or not data.endswith(b"\n"):
        raise InspectionError("unsupported submodule gitfile")
    with inspection_directory(root_git, data[len(prefix):-1].split(b"/"), budget) as fd:
        yield fd


def case_sensitive_others(gd, clone):
    """Keep literal untracked names visible under either set of ignore rules."""
    def others(*options):
        data = inspection_git(gd, clone, ["-c", "core.ignoreCase=false", "ls-files",
                                          "--others", "-z", *options])
        if not data:
            return []
        paths = data.split(b"\0")
        if paths.pop() or any(not path or path.startswith(b"/") or b".." in path.split(b"/") for path in paths):
            raise InspectionError("invalid untracked inventory")
        return paths

    # Preserve the ordinary case-sensitive view. For names it excludes,
    # apply configured ignore rules without folding names against the index.
    visible = others("--exclude-standard")
    known = set(visible)
    candidates = [path for path in others() if path not in known]
    if candidates:
        # One source/line/pattern/path record per input, even for no match
        # (exit 1). A leading ! identifies a negation, e.g. !keep.log.
        # Prefix paths so a leading colon cannot introduce pathspec magic.
        query = b"".join(b"./" + path + b"\0" for path in candidates)
        result = run_inspection_git(gd, clone, ["check-ignore", "--no-index", "--stdin", "-z",
                                                "--verbose", "--non-matching"], query, accepted=(0, 1))
        fields = result.stdout.split(b"\0")
        if fields.pop() or len(fields) != 4 * len(candidates):
            raise InspectionError("incomplete ignore inventory")
        for i, path in enumerate(candidates):
            source, line, pattern, name = fields[4 * i:4 * i + 4]
            if name != b"./" + path:
                raise InspectionError("unexpected path in ignore inventory")
            if (source or line or pattern) and not (source and line.isdigit() and pattern):
                raise InspectionError("invalid ignore record")
            if not pattern or pattern.startswith(b"!"):
                visible.append(path)
            elif result.returncode:
                raise InspectionError("inconsistent ignore result")
    return visible


def inspect_retained_modules(parent, gd, budget, depth=0):
    """Inventory modules by descriptor, independent of checkout paths and names."""
    try:
        modules = os.open("modules", O_DIR, dir_fd=parent)
    except FileNotFoundError:
        return

    def visit(fd, level):
        if level > 64:
            raise InspectionError("retained submodule depth limit exceeded")
        with os.scandir(fd) as it:
            for entry in it:
                budget.tick()
                child = os.open(entry.name, O_DIR, dir_fd=fd)
                try:
                    st = os.fstat(child)
                    if (st.st_dev, st.st_ino) not in budget.inspected_modules:
                        try:
                            os.stat("HEAD", dir_fd=child, follow_symlinks=False)
                        except FileNotFoundError:
                            visit(child, level + 1)  # slash in a custom name
                            continue
                        with tempfile.TemporaryDirectory(dir=os.path.dirname(gd)) as private:
                            inspection_copy(child, private, budget)
                            head = inspection_git(private, private, ["rev-parse", "--verify", "HEAD^{commit}"]).strip()
                            if head not in budget.empty_gitlinks:
                                raise InspectionError("unmatched retained submodule history")
                            inspect_module_branches(private, private)
                            inspect_index(private, private)
                            if inspection_git(private, private, ["diff-index", "--cached", "--name-only", "-z",
                                                                 "--ignore-submodules=none", "HEAD", "--"]):
                                raise InspectionError("staged changes in retained submodule")
                    inspect_retained_modules(child, gd, budget, level + 1)
                finally:
                    os.close(child)
    try:
        visit(modules, depth)
    finally:
        os.close(modules)


def inspect_module_branches(gd, wt):
    # Only the gitlink authenticates history. Even origin refs here
    # belong to the member's checkout.
    if inspection_git(gd, wt, ["rev-list", "--count", "--branches", "--not", "HEAD"]).strip() != b"0":
        raise InspectionError("uncovered submodule branch history")


def prepared_links(gd, wt, base):
    # A patch transfers a gitlink, never the corresponding object database.
    # Bind the exact path at each level, descending only through proven commits.
    if not base:
        return {}
    result = {}
    for entry in inspection_git(gd, wt, ["ls-tree", "-rz", base]).split(b"\0"):
        if entry:
            header, name = entry.split(b"\t", 1)
            mode, kind, oid = header.split()
            if mode == b"160000" and kind == b"commit":
                result[name] = oid
    return result


def inspect_worktree(gd, clone, cfd, root_git, budget, ignore_case, depth=0, *, cleanup=None, base=None):
    links = inspect_index(gd, clone)
    # Parent status ignores even staged gitlink changes. Compare the index
    # alone to HEAD, including removed gitlinks, without visiting checkouts.
    cached = inspection_git(gd, clone, ["diff-index", "--cached", "--name-only", "-z", "--no-renames",
                                        "--ignore-submodules=none", "HEAD", "--"])
    tracked = [path for path in cached.split(b"\0") if path]
    untracked = []
    covered = links
    if links and cleanup is not None:
        if not depth:
            try:
                _, _, base, _ = cleanup.clean_history()
            except A.Refuse as exc:
                raise InspectionError("cannot authenticate prepared gitlinks") from exc
        covered = prepared_links(gd, clone, base)
    for name, oid in links.items():
        parts = name.split(b"/")
        level = depth + len(parts)
        if level > 64:
            raise InspectionError("submodule directory depth limit exceeded")
        with inspection_directory(cfd, parts, budget) as wt:
            with os.scandir(wt) as it:
                if next(it, None) is None:
                    if covered.get(name) == oid:
                        budget.empty_gitlinks.add(oid)
                    continue  # retained repositories checked after all checkouts
            sub = os.path.join(clone, os.fsdecode(name))
            with module_metadata(wt, root_git, level, budget) as src, \
                    tempfile.TemporaryDirectory(prefix="inspect.", dir=os.path.dirname(gd)) as private:
                sub_ignore_case = inspection_copy(src, private, budget)
                if inspection_git(private, sub, ["rev-parse", "--verify", "HEAD"]).strip() != oid:
                    tracked.append(name)
                elif covered.get(name) != oid:
                    raise InspectionError("submodule history not covered by the prepared gitlink")
                else:
                    inspect_module_branches(private, sub)
                st = os.fstat(src)
                budget.inspected_modules.add((st.st_dev, st.st_ino))
                changes, new = inspect_worktree(private, sub, wt, root_git, budget, sub_ignore_case, level,
                                                 cleanup=cleanup, base=oid.decode("ascii"))
                if stat.S_ISDIR(os.stat(".git", dir_fd=wt, follow_symlinks=False).st_mode):
                    inspect_retained_modules(src, gd, budget, level)
                tracked.extend(name + b"/" + path for path in changes)
                untracked.extend(name + b"/" + path for path in new)
    status = inspection_git(gd, clone, ["status", "--porcelain=v1", "-z", "--no-renames", "--ignore-submodules=all", "--untracked-files=all"])
    for ent in status.split(b"\0"):
        if not ent:
            continue
        if len(ent) <= 3 or ent[2:3] != b" ":
            raise InspectionError("invalid status entry")
        if ent[:2] == b"??":
            untracked.append(ent[3:])
        else:
            tracked.append(ent[3:])
    if not depth:
        inspect_retained_modules(root_git, gd, budget)
    if ignore_case:
        untracked.extend(case_sensitive_others(gd, clone))
    return list(dict.fromkeys(tracked)), list(dict.fromkeys(untracked))


def worktree_line(work, run):
    clone = os.path.join(run, "clone")
    if work["refused"]:
        return ("WORKTREE=uncommitted: %s holds %d changed tracked file(s)%s and OUT holds no patches: the member did not commit and collect, so the run is a "
                "refusal, not a finished task (read its report and send it back; to keep the change, copy the changed files out of the clone: never run git "
                "in a write member's clone, whose .git it could set to run a program as you)"
                % (clone, work["tracked"], " and %d untracked file(s)" % work["untracked"] if work["untracked"] else ""))
    return ("WORKTREE=untracked: %s holds %d untracked file(s) no commit has and OUT holds no patches: new files never added are reported, not a "
            "refusal (the refusal covers changes to tracked files). Ordinary cleanup preserves the run while these files remain. "
            "If they are the task's work, send the run back to commit and collect them" % (clone, work["untracked"]))


# ---- what git in the clone would run (the clone's .git) --------------------------------------------------------------------------------

GIT_WATCHED = ("hooks", "info")   # beside config: the directories of a clone's .git whose files git runs (hooks) or reads as rules (info/attributes)
GIT_CONFIG_SAFE = re.compile(r"branch\..+\.(remote|merge|rebase|description)\Z", re.S)   # what git branch and git checkout -b set: no program
GIT_ENTRIES_MAX = 4096
GIT_CONFIG_MAX = 1 << 20
GIT_NAMED_MAX = 20


def git_watch(argv_t, extra_t, cls, argv, clone):
    """Why the clone's .git of this run is compared before and after (git_state), or None: "granted" when the run's argv names the clone's .git or a
    path in it (a sandbox told to let the member write it, as the write class of codex does), "unsandboxed" when the definition gives the run's class
    no arguments of its own (no class_argv and no {"class": CLASS} group), so nothing of the runtime holds the member's writes. A class with sandbox
    arguments that do not name the .git is not compared: its sandbox is what keeps the .git as it was."""
    gd = os.path.join(clone, ".git")
    if any(a == gd or a.startswith(gd + os.sep) or a.endswith("=" + gd) or ("=" + gd + os.sep) in a for a in argv):
        return "granted"
    def has_group(items):
        return any(isinstance(it, dict) and ((it.get("class") == cls and it.get("then")) or ("if" in it and has_group(it.get("then") or [])))
                   for it in items)
    return None if extra_t or has_group(argv_t) else "unsandboxed"


def _git_sig(path):
    st = os.lstat(path)
    fmt = stat.S_IFMT(st.st_mode)
    if stat.S_ISLNK(st.st_mode):
        return (fmt, os.readlink(path))
    if stat.S_ISDIR(st.st_mode):
        return (fmt, stat.S_IMODE(st.st_mode), st.st_ino)
    return (fmt, stat.S_IMODE(st.st_mode), st.st_size, st.st_ino, st.st_mtime_ns, st.st_ctime_ns)


def git_state(clone):
    """What git in the clone reads that can make it run a program, read by the lead without following a link and without running git there: the bytes
    of .git/config (None when there is none, a text when it is not a regular file or too big), and each entry under .git/hooks and .git/info by its type,
    mode, size, inode and times (a change of a file's content changes its ctime, which no one sets by hand). None when it cannot be read at all."""
    gd = os.path.join(clone, ".git")
    try:
        fd = os.open(os.path.join(gd, "config"), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        config = None
    except OSError as e:
        config = "not a file it can read (%s)" % (e.strerror or e)
    else:
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                config = "not a regular file"
            else:
                with os.fdopen(fd, "rb", closefd=False) as f:
                    config = f.read(GIT_CONFIG_MAX + 1)
                if len(config) > GIT_CONFIG_MAX:
                    config = "larger than %d bytes" % GIT_CONFIG_MAX
        finally:
            os.close(fd)
    tree = {}
    try:
        for name in ("commondir", "config.worktree", "objects/info/alternates", "objects/info/http-alternates"):
            p = os.path.join(gd, name)
            if os.path.lexists(p):
                tree[name] = _git_sig(p)
        for top in GIT_WATCHED:
            p = os.path.join(gd, top)
            if not os.path.lexists(p):
                continue
            tree[top] = _git_sig(p)
            if not stat.S_ISDIR(tree[top][0]):
                continue
            for root, dirs, files in os.walk(p):         # a link is an entry, never followed
                for n in sorted(dirs + files):
                    if len(tree) >= GIT_ENTRIES_MAX:
                        tree["..."] = "more than %d entries" % GIT_ENTRIES_MAX
                        return {"config": config, "tree": tree}
                    q = os.path.join(root, n)
                    try:
                        tree[os.path.relpath(q, gd)] = _git_sig(q)
                    except OSError:
                        tree[os.path.relpath(q, gd)] = "unreadable"
    except OSError:
        return None
    return {"config": config, "tree": tree}


def config_entries(data):
    """{key: [values]} of a git configuration file's bytes, read by git from a private copy (no include followed, no system, global or repository
    configuration, nothing run), or None when git cannot read it."""
    if not INSPECTION_GIT:
        return None
    d = None
    try:
        private = os.path.realpath(paths.state())
        os.makedirs(private, mode=0o700, exist_ok=True)
        d = tempfile.mkdtemp(prefix="gitcfg.", dir=private)
        p = os.path.join(d, "config")
        with open(p, "wb") as f:
            f.write(data)
        env = inspection_env()
        r = subprocess.run([INSPECTION_GIT, "config", "--file", p, "--no-includes", "--list", "-z"], cwd=d, env=env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=WORKTREE_TIMEOUT, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        if d:
            shutil.rmtree(d, ignore_errors=True)
    if r.returncode != 0:
        return None
    out = {}
    for ent in r.stdout.split(b"\0"):
        if ent:
            k, sep, v = ent.decode("utf-8", "replace").partition("\n")
            out.setdefault(k, []).append(v if sep else None)
    return out


def git_changes(before, after):
    """What changed between two git_states, as short texts naming a configuration key or an entry (never a value); [] when nothing did that could
    make git run something. A key git branch or git checkout -b sets (GIT_CONFIG_SAFE) is no change."""
    if before is None or after is None:
        return ["the clone's .git could not be read"]
    out = []
    a, b = before["config"], after["config"]
    if a != b:
        if isinstance(a, bytes) and isinstance(b, bytes):
            ea, eb = config_entries(a), config_entries(b)
            if ea is None or eb is None:
                out.append("config (git cannot read it)")
            else:
                keys = sorted(k for k in set(ea) | set(eb) if ea.get(k) != eb.get(k) and not GIT_CONFIG_SAFE.match(k))
                out += ["config %s" % k for k in keys]
        else:
            out.append("config (%s)" % (b if isinstance(b, str) else "removed" if b is None else "added" if a is None else "replaced"))
    ta, tb = before["tree"], after["tree"]
    for name in sorted(set(ta) | set(tb)):
        if ta.get(name) != tb.get(name):
            out.append("%s (%s)" % (name, "added" if name not in ta else "removed" if name not in tb else "changed"))
    if len(out) > GIT_NAMED_MAX:
        out = out[:GIT_NAMED_MAX] + ["and %d more" % (len(out) - GIT_NAMED_MAX)]
    return out


def gitdir_line(changed, run):
    return ("GITDIR=changed: the member changed what git reads in %s: %s. Never run git in this clone: a hook, core.fsmonitor, an alias or a filter "
            "driver set there runs as you. Take the work from the patches in OUT, copy files out, or make a clean copy first with git clone --no-local "
            "(as git(1) advises under SECURITY); qargi restores nothing" % (os.path.join(run, "clone", ".git"), "; ".join(changed)))


def report_blocked(text):
    return reports.status(text) == "BLOCKED"


def package(run, out, plan, report, text, outcome, code, started, seconds, previous):
    """The lead's OUT/manifest.json for a read-only run whose report is the runtime's last message: the minimal report-only format of `review save`,
    with what the lead recorded of the run. It is written only for a run the lead's registry names, whose outcome is ok, whose report was published
    and whose OUT holds no patch; it claims no test and no verdict (review check reads the verdict in the report). The record for dispatch.json."""
    pk = plan["package"]
    rec = {"manifest": None, "state": "none", "why": None}
    if not pk["registered"]:
        rec["why"] = "the lead's registry names no run %s, so nothing vouches for what a manifest would say" % run
    elif out_has_patches(out):
        rec["why"] = "OUT holds patches: a read-only run's product is a report, never patches (qargi local verify refuses the run)"
    elif outcome != "ok":
        rec["why"] = "the run's outcome is %s" % outcome
    elif report["state"] != "published":
        rec["why"] = "no report was published"
    else:
        project = " --project " + plan["project"] if plan["project"] else ""
        gate = {"name": "secret-scan", "command": "qargi secret-scan%s --range %s..HEAD" % (project, pk["base_sha"]),
                "result": "pass", "exit_code": 0, "verdict_line": pk["secret_scan"]}
        man = reports.manifest(text.decode("utf-8"), pk["base"], pk["base_sha"], pk["role"], pk["slug"], REPORT,
                               "the report is the member's last message, packaged by the lead (qargi local run)")
        man["gates"] = [gate]
        man["run"] = {"id": os.path.basename(run), "role": pk["role"], "runtime": plan["runtime"], "class": plan["class"], "model": plan["model"],
                       "effort": pk["effort"], "effort_native": plan["effort_native"], "started": PE.now(started), "seconds": seconds, "exit": code,
                       "outcome": outcome, "packaged_by": "qargi local run"}
        ofd = sub_fd(run, "out")
        try:
            bad = publish(ofd, MANIFEST, (json.dumps(man, indent=2) + "\n").encode("utf-8"))
            if bad is None:
                drop_previous(ofd, MANIFEST)
        finally:
            os.close(ofd)
        if bad is None:
            pk["report_scan"] = report_scan.publication(man, text.decode(), pk["secret_scan"])
            rec.update(state="written", manifest=os.path.join(out, MANIFEST), status=man["status"])
        else:
            rec["why"] = "it could not be written as %s: %s" % (os.path.join(out, MANIFEST), bad)
    rec["previous"] = "none" if not previous else "replaced" if rec["state"] == "written" else "kept"
    return rec


def manifest_lines(rec, out):
    lines = []
    if rec["state"] == "written":
        lines.append("MANIFEST=%s (written by the lead: status %s, commits [], the report in artifacts; no test and no verdict)" % (rec["manifest"], rec["status"]))
    else:
        lines.append("MANIFEST=none: %s" % rec["why"])
    if rec["previous"] == "replaced":
        lines.append("PREVIOUS_MANIFEST=replaced: the manifest of the earlier run is replaced by this run's")
    elif rec["previous"] == "kept":
        lines.append("PREVIOUS_MANIFEST=kept as %s: this run wrote none, so the earlier one is not taken for this run's" % os.path.join(out, MANIFEST + PREVIOUS))
    return lines


def sandbox_off(reason):
    entry = RF.load()["codes"]["member-sandbox-off"]
    fail("refused [member-sandbox-off] %s (%s)" % (entry["message"].format(verb="local run"), reason), entry["exit"])


def launch_problem(plan):
    """Why the files the run resolved are not the ones it would start now, or "": the program is no longer a regular file that is its own real path, or
    a file of the launch record (the program, the pinned script) is not the one resolved (file_ident: device, inode, size, modification time)."""
    exe = plan["exe"]
    if not os.path.isfile(exe) or os.path.realpath(exe) != exe:
        return "the resolved runtime program changed"
    identities = dict((plan.get("launch") or {}).get("ident") or {})
    if "exe_ident" in plan:
        identities.setdefault(exe, plan["exe_ident"])
    for path, ident in identities.items():
        try:
            same = os.path.realpath(path, strict=True) == path and file_ident(os.stat(path)) == ident
        except OSError:
            same = False
        if not same:
            return "the resolved runtime program changed: %s is not the file that was resolved (path, device, inode, size or modification time)" % path
    return ""


def check_launch_files(plan):
    why = launch_problem(plan)
    if why:
        sandbox_off(why)


def process_view(plan, row):
    """Use only the resolved program, and the script the owner pinned with it: each is bound alone, read-only, when it lies in a place the
    sandbox hides, never its directory (the executable option of view() would expose the entire directory). A launcher the ladder followed and
    a PATH entry it passed over are never bound. The program must be native (lib/member-sandbox.json "native") and every file of the launch
    record the one that was resolved (launch_problem)."""
    # The process cannot follow an absolute link into the masked host home.
    # Refuse even a mixed plan before the first copy, refresh or lane lock.
    if (plan.get("home") or {}).get("links"):
        sandbox_off("plain dispatch.home links cannot reach the masked home in the process sandbox. Use a supported private copy")
    box = sandbox.view(row, "process", plan["sandbox"], env_pass=plan["env_pass"], home=plan["home"])
    if box.qargi and plan.get("hidden_paths"):
        # The private link is created inside the box. Never resolve its
        # host namesake. The entry point locates lib/ relative to bin/.
        lookup = sandbox.COMMAND_DIR + "/qargi"
        prefix = next((p for p in plan["hidden_paths"]["prefixes"] if paths_doc.below(lookup, p)), None)
        if prefix:
            sandbox_off("%s hides the private qargi command %s under %s (dispatch.hidden_paths). "
                        "Choose a runtime that exposes this path" % (plan["runtime"], lookup, prefix))
        root = os.path.dirname(os.path.dirname(box.qargi))
        for kind, path in (("executable", box.qargi), ("library", os.path.join(root, "lib"))):
            prefix = P.hidden_prefix_of(plan, path)
            if prefix:
                sandbox_off("%s hides the installed qargi %s %s under %s (dispatch.hidden_paths). "
                            "Reinstall qargi outside the hidden paths or choose another runtime"
                            % (plan["runtime"], kind, path, prefix))
    exe = plan["exe"]
    files = (plan.get("launch") or {}).get("files") or [exe]
    box.check_logins([exe, *files])
    check_launch_files(plan)
    try:
        native = RX.is_native(exe, RX.native_magic())
    except OSError:
        native = False
    if not native:
        sandbox_off("cannot resolve a script or wrapper's exec chain safely. Put the real runtime binary first on PATH, or pin the program with "
                    "qargi provider accept %s --surface local --executable PATH" % plan["runtime"])
    hidden = sandbox.gate.hidden_areas(box)
    for f in files:
        if any(sandbox.gate.inside(f, d) for d in hidden):
            roots = sandbox._roots(row["run"])
            protected = box.no_bind + [row["tmpdir"], "/proc"]
            for h in (roots["HOME"], roots["PASSWD_HOME"]):
                protected.extend(os.path.join(h, p) for p in sandbox.POLICY["private"])
            sandbox.check_binds([f], protected, box.home)
            box.binds[f] = "ro"
    box.check_tmps()
    return box


def reservation_view(plan, row):
    """Validate the actual allocation even when there will be no outer mounts."""
    if plan["sandbox"] is None:
        return sandbox.view(row, "per_call")
    return sandbox.view(row, "process", plan["sandbox"], env_pass=plan.get("env_pass", ()), home=plan.get("home"))


def check_launch_tmp(plan, row):
    """A lane or allocation wait can outlast the directory checked by build."""
    try:
        store = A.Store(row["run"])
        path = launch_tmp(store, row["run"], expected_row=row, command=True)
    except (Stop, A.Refuse, OSError, ValueError) as e:
        sandbox_off("cannot verify prepared RUN and TMP ownership under the lifecycle lock: %s" % " ".join(str(e).split())[:300])
    if path != plan["env"]["TMPDIR"] or path != row["tmpdir"]:
        sandbox_off("prepared TMP changed before launch")


def check_writer_launch(plan):
    """Rebuild after any lane wait, then hand off to locks held through dispatch."""
    row = plan.get("weak_row")
    if row is None:
        sandbox_off("missing accepted run registration")
    try:
        box = reservation_view(plan, row)
        # Only these two roots are reserved for the unboxed writer.
        box.binds = {box.run: "ro", box.tmp: "rw"}
        box.hold_directories(plan["bind_locks"])
        check_launch_tmp(plan, row)
        if (row["class"] not in P.SANDBOX_EXCEPTION_CLASSES
                or not P.sandbox_acceptance(plan["project"], plan["runtime"])):
            sandbox_off("the sandbox exception is no longer authorized")
        check_launch_files(plan)
    except (A.Refuse, *sandbox.ERRORS):
        sandbox_off("cannot validate member reservations at launch")


def prepare_sandbox(plan, run):
    """Probe before a refresh or an attempt. A refused bind never selects the weak path."""
    row = A.Store(run).authority(active=True)
    if "in_session_runtime" in row:
        sandbox_off("run prepared for in-session dispatch")
    if (row.get("run"), row.get("project"), row.get("class"), row.get("tmpdir")) != (
            run, plan["project"], plan["class"], plan["env"]["TMPDIR"]):
        sandbox_off("the run does not match the registry")
    modes = plan["sandbox"]
    try:
        ok, why = (sandbox.probe("process", modes, require_policy=True) if modes is not None
                   else (False, "no dispatch.sandbox"))
        if ok:
            process_view(plan, row)
        else:
            reservation_view(plan, row)
    except OSError:
        sandbox_off("cannot read member sandbox policy or reservations")
    except sandbox.ERRORS as e:
        sandbox_off(e)
    if not ok:
        accepted = P.sandbox_acceptance(plan["project"], plan["runtime"]) if row["class"] in P.SANDBOX_EXCEPTION_CLASSES else None
        if not accepted:
            sandbox_off(why)
        plan["weak_row"] = row
        print("SANDBOX=weak (accepted by %(by)s at %(at)s)" % accepted, flush=True)
        return None
    print("SANDBOX=strong", flush=True)
    return row


def start_runtime(plan, argv, *, stdin, stdout, stderr, locks=(), refresh=None, final=None):
    """Keep the actual bwrap child as the session leader for the lane, attempt and timeout.

    Like member_sandbox._launch, pass the command only in the helper spec. The
    helper checks containment and reports it before starting the runtime.
    """
    cwd, env, source = refresh or (plan["cwd"], plan["env"], None)
    options = dict(stdin=stdin, stdout=stdout, stderr=stderr, start_new_session=True, close_fds=True)
    row = plan["box_row"]
    if row is None:
        why = launch_problem(plan)
        if why:
            fail("%s; start the run again" % why, 1)
        # Every member plan carries sandbox, including a runtime with no
        # declaration (None). A standalone refresh has no member plan.
        if not refresh or "sandbox" in plan:
            check_writer_launch(plan)
        return subprocess.Popen(argv, cwd=cwd, env=env, pass_fds=tuple(locks), **options), None
    try:
        box = process_view(plan, row)
        if refresh:
            # The refresh alone needs the locked sign-in. Give it just that file
            # and its fresh scratch directory, with no access to member output.
            box.binds = {p: mode for p, mode in box.binds.items() if mode == "ro" and
                         p != row["run"] and not sandbox.gate.inside(p, row["run"])}
            box.binds[os.path.dirname(cwd)] = "rw"
            box.binds[source] = "rw"
            box.env = env
        elif final:
            box.binds[os.path.dirname(final["path"])] = "rw"
        box.hold_directories(plan["bind_locks"], refresh_source=source)
        box.clone = cwd
        expect = sandbox._expect(box)
        spec = dict(expect=expect, cwd=cwd, env=box.env, argv=argv)
        with ExitStack() as files:
            def descriptor(data):
                f = files.enter_context(os.fdopen(os.memfd_create("member"), "w+b"))
                f.write(data.encode())
                f.seek(0)
                return f.fileno()

            spec_fd = descriptor(json.dumps(spec))
            data = [descriptor(value) for value in box.data.values()]
            reader, writer = os.pipe()
            files.callback(os.close, writer)
            try:
                args = sandbox.argv(box, writer, spec_fd, data, expect=expect, refresh_source=source)
                check_launch_tmp(plan, row)
                check_launch_files(plan)
                proc = subprocess.Popen(args, env={"QARGI_MEMBER_RUN": row["run"]},
                                        pass_fds=(*locks, writer, spec_fd, *data), **options)
            except BaseException:
                os.close(reader)
                raise
            return proc, reader
    except sandbox.ERRORS as e:
        sandbox_off(e)


def runtime_exit(proc, reader):
    if reader is None:
        return proc.returncode
    try:
        os.set_blocking(reader, False)
        report = os.read(reader, sandbox.gate.REPORT_MAX + 1)
    except OSError:
        sandbox_off("cannot read the containment report")
    contained, why, done, problem = sandbox.gate.parse(report.decode("ascii", "replace").splitlines())
    if proc.returncode or not contained or problem or len(report) > sandbox.gate.REPORT_MAX:
        sandbox_off(why or problem or "no successful containment report")
    return done["exit"]


def run_it(plan, run, pending):
    sig = Signals()
    sig.install()
    try:
        return run_owned(plan, run, pending, sig)
    except Interrupted as e:
        return 128 + e.signum
    finally:
        sig.restore()


def check_signin_early(plan, sig):
    """A private copy whose token would end inside the run's bound refuses the run here, before anything is made or recorded: no attempt is consumed (no
    dispatch.json, so no --again is needed once the sign-in is made again). The runner checks again once it holds the locks of its plain links, for
    the wait has no bound; the copy is made from that second read."""
    home = plan.get("home")
    if home and home.get("copies"):
        prepare_copies(home, plan, sig)
        home["expires"].clear()


def run_owned(plan, run, pending, sig):
    # The early sign-in check can itself launch a sandboxed refresh.
    with ExitStack() as locks:
        plan["bind_locks"] = locks
        return run_with_bind_locks(plan, run, pending, sig)


def run_with_bind_locks(plan, run, pending, sig):
    plan["box_row"] = prepare_sandbox(plan, run)
    check_signin_early(plan, sig)
    home, pre = plan.get("home"), None
    if home and home.get("wait") is not None:            # --wait: the lane is taken, or refused as lane-busy, before the attempt is recorded and before anything is made
        pre = take_lock(home, plan["runtime"], sig)
    try:
        if plan["box_row"] is None:
            check_writer_launch(plan)
        return run_owned_lane(plan, run, pending, sig, pre)
    finally:
        if pre is not None:                              # run_started lets them go when it was reached (and then the list is empty)
            lane_clear(home)
            release_lock(pre)


def run_owned_lane(plan, run, pending, sig, pre):
    out = os.path.join(run, "out")
    if os.path.islink(out) or (os.path.exists(out) and not os.path.isdir(out)):
        fail("%s is not a plain directory of the run; the transcript goes there and nowhere else" % out)
    os.makedirs(out, exist_ok=True)
    if os.path.realpath(out) != os.path.join(os.path.realpath(run), "out"):
        fail("%s is not inside the run" % out)
    dispatch = os.path.join(run, "dispatch.json")
    check_own(dispatch, "the dispatch record")
    fin, pk = plan["final"], plan["package"]
    if fin:                                              # a report.md the lead would not set aside refuses the run before anything is made
        check_own(os.path.join(out, REPORT), "the report of an earlier run")
    if pk:                                               # and so does a manifest.json of a read-only run, whose manifest is the lead's
        check_own(os.path.join(out, MANIFEST), "the manifest of an earlier run")
    for name in ("transcript", "transcript.err"):
        check_own(os.path.join(out, name), "the transcript")
    if pk:                                              # no attempt or output replacement on scan failure, including --again
        verdict = review_scan(run, plan["project"], pk["base_sha"])
        if not report_scan.PASS.fullmatch(verdict):
            print(verdict, file=sys.stderr)
            return 1
        pk["secret_scan"] = verdict
        print("SECRET_SCAN=" + verdict, flush=True)
        original = plan["prompt"]
        plan["prompt"] = original + "SECRET_SCAN=" + verdict + "\n"
        if plan["via"] == "arg":
            if len(plan["prompt"].encode("utf-8")) > MAX_ARG:
                fail("the prompt with the secret scan verdict is too long for an argument; use a runtime whose dispatch.prompt.via is stdin or file")
            plan["argv"] = [arg.replace(original, plan["prompt"]) for arg in plan["argv"]]
    store = A.Store(run)
    launched = A.launched_fact(plan["runtime"], plan["model"] if plan["model_in_argv"] else None, plan["effort"] if plan["effort_in_argv"] else None,
                               bool(plan["usage"]), asks_version=bool(plan.get("version_argv")), pin=plan["client_pin"],
                               usage_model=isinstance(plan["usage"], dict) and bool(plan["usage"].get("model")))
    record = store.begin(pending["pending"], pending["refs"].encode(),
                         report_scan_required=bool(pk) if plan["class"] == "read-only" else None, launched=launched)
    if pk:
        pk["attempt"] = record["current"]
    dispatch_state = {"spawned": False, "recorded": False, "interrupted": False}
    result = None
    try:
        sig.check()
        # Authority commits first; these files are only display mirrors.
        subprocess.run(["bash", "-c", '. "$1/lib.sh"; reg_del "$2" verified',
                        "qargi", HERE, run], check=True, pass_fds=(7,), close_fds=True)
        try:
            os.unlink(os.path.join(run, "verified"))
        except FileNotFoundError:
            pass
        sig.check()
        result = run_started(plan, run, store, dispatch_state, sig, pre)
        return result
    finally:
        if not dispatch_state["spawned"]:
            store.end("not-started")
        elif dispatch_state["recorded"]:
            outcome = "cancelled" if dispatch_state["interrupted"] else "ok" if result == 0 else "failed"
            # the attempt facts run_started gathered (its seconds and the usage it read, the version line of the client): bounded by end, never a refusal
            facts = dict(dispatch_state.get("facts") or {}, client_version=dispatch_state.get("client_version"))
            store.end(outcome, (pk or {}).get("report_scan") if outcome == "ok" else None, facts)
        # If Popen succeeded but member() did not commit, do not invent identity.
        # The foundation deliberately refuses recovery of that unknown window.


CLIENT_VERSION_TIMEOUT = 20      # seconds the client may take to print its version; past it the version is recorded as unknown
CLIENT_VERSION_MAX = 200         # characters of the version line kept in dispatch.json


def skills_record(plan, run):
    """What dispatch.json says of the managed member skills a run received (names and approval hashes, the sha256 of the delivered snapshot manifest and the
    directory they went to; never a content), or None when none were delivered: a run without delivery has no skills key."""
    if plan.get("skills") is None:
        return None
    facts = plan["skills"]["facts"]
    return {"destination": os.path.join(run, facts["destination"]), "manifest_sha256": plan["prepared"]["skills"]["sha256"],
            "skills": [{"name": p["name"], "approved": p["approved"]} for p in facts["packs"] if p["included"]]}


def client_record(plan):
    """What dispatch.json says of the runtime's client: {executable, sha256, version, argv} once the runtime's own command (plan["exe"], the resolution the
    run starts) has been asked its version with dispatch.version_argv; for a command resolved by the ladder (plan["launch"]) also source (path, launcher
    or answer), prefix (the pinned script and its flags), chain ([{path, sha256, discarded_arg_count}] of the plain launchers followed)
    and notes, with or without a version_argv. None when there is neither. sha256 is that of the executable file (its real path), taken before the
    client is started for the request (null when the file cannot be read). A failure of any kind records version null and the reason (reason): asking
    is best effort, but a sandbox policy refusal stops dispatch. Run once, in the member's environment and directory, with no standard input and a
    bound, with the launch record's prefix."""
    va = plan.get("version_argv")
    launch = plan.get("launch")
    if not va and not launch:
        return None
    rec = {"executable": plan["exe"], "sha256": file_sha256(os.path.realpath(plan["exe"]))}
    if launch:
        rec.update(source=launch["source"], prefix=list(launch["prefix"]), chain=[dict(c) for c in launch["chain"]],
                   passed=[list(p) for p in launch["passed"]], notes=list(launch["notes"]))
    if not va:
        return rec
    argv = launch_argv(plan, list(va))
    rec.update(argv=list(va), version=None)
    # Policy failures must never become best-effort version diagnostics.
    if plan.get("box_row"):
        check_launch_tmp(plan, plan["box_row"])
    else:
        why = launch_problem(plan)
        if why:
            rec["reason"] = "could not start: %s" % why
            return rec
        check_writer_launch(plan)
    try:
        if plan.get("box_row"):
            proc, reader = start_runtime(plan, argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            try:
                try:
                    output, _ = proc.communicate(timeout=CLIENT_VERSION_TIMEOUT)
                except BaseException:
                    kill_group(proc)
                    raise
                code = runtime_exit(proc, reader)
                line = next((s.strip() for s in output.decode("utf-8", "replace").splitlines() if s.strip()), "")
            finally:
                os.close(reader)
        else:
            code, line = PE.query_version(argv[0], argv[1:], CLIENT_VERSION_TIMEOUT, cwd=plan["cwd"], env=plan["env"])
    except subprocess.TimeoutExpired:
        rec["reason"] = "no version after %d seconds" % CLIENT_VERSION_TIMEOUT
        return rec
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        rec["reason"] = "could not start: %s" % (getattr(e, "strerror", None) or e)
        return rec
    if code != 0:
        rec["reason"] = "exited with status %d" % code
        return rec
    line = "".join(c for c in line if c.isprintable())[:CLIENT_VERSION_MAX]
    if line:
        rec["version"] = line
    else:
        rec["reason"] = "printed no version on its standard output"
    return rec


def client_pin(plan):
    """The pin the attempt's launch fact records (A.launched_fact): dispatch.qualify.client_version of a runtime that is asked its version
    (dispatch.version_argv), in the pin's form, else None."""
    pin = plan.get("client_pin")
    return pin if plan.get("version_argv") and isinstance(pin, str) and A.FACT_PIN.fullmatch(pin) else None


def client_note(plan, client):
    """The note on standard error, before the member starts, when the client's version line names another version than the pin
    (provider.version_matches on the line as the launch fact keeps it, A.stream_text), else None. Shown only: the run goes on."""
    pin, line = client_pin(plan), A.stream_text((client or {}).get("version"))
    if pin is None or P.version_matches(pin, line) is not False:
        return None
    return ("qargi: note: the client of %s prints %s, not the qualified %s (dispatch.qualify.client_version): the run goes on, and the attempt's "
            "launch fact records both (the outcome receipt keeps them after qargi local clean)" % (plan["runtime"], line, pin))


def model_line(plan, rec, started):
    """The MODEL_REPORTED= line of the run's end: the model the transcript names (the last text at the usage rule's model pointer, kept as qargi
    keeps text from a member's stream, A.stream_text: printable ASCII of 1 to 80 characters), else none with the reason, beside the model the run
    asked for. Shown only: no judgment is made, and an alias is not called a difference from an id."""
    asked = "; requested %s" % (plan["model"] or "none")
    rule = plan["usage"]
    if not isinstance(rule, dict) or not rule.get("model"):
        return "MODEL_REPORTED=none (dispatch.output.usage names no model pointer%s)" % asked
    if not started:
        return "MODEL_REPORTED=none (the member was not started%s)" % asked
    usage = rec.get("usage")
    if usage is None:
        return "MODEL_REPORTED=none (the transcript could not be read as a file of the run%s)" % asked
    model = usage.get("model")
    if model is None:
        return "MODEL_REPORTED=none (no usage line of the transcript names a model%s)" % asked
    kept = A.stream_text(model)
    if kept is None:
        return "MODEL_REPORTED=none (the model the transcript names is not 1 to 80 printable ASCII characters%s)" % asked
    return "MODEL_REPORTED=%s (the transcript names it%s)" % (kept, asked)


def client_line(plan, client):
    """The CLIENT= line of the run's end, for a runtime with a pin only (else None): the version line as the launch fact keeps it (A.stream_text)
    and the pin, with the comparison of provider.version_matches."""
    pin = client_pin(plan)
    if pin is None:
        return None
    if client is None:
        return "CLIENT=unknown (not asked: the run ended before the client was; qualified %s)" % pin
    if client.get("version") is None:
        return "CLIENT=unknown (%s; qualified %s)" % (client.get("reason") or "no version", pin)
    line = A.stream_text(client["version"])
    if line is None:
        return "CLIENT=unknown (the version line is not kept: it is not 1 to 80 printable ASCII characters; qualified %s)" % pin
    m = P.version_matches(pin, line)
    return "CLIENT=%s (qualified %s%s)" % (line, pin, "" if m else ": differs" if m is False else ": the line is not NAME VERSION")


CATALOG_FEATURES = ("omit_skill_descriptions", "compress_skill_paths")   # the client features that change what the skills catalog shows


def argv_overrides(argv):
    """The configuration overrides an argv sets, in order: (key, value text) of each -c KEY=VALUE, -cKEY=VALUE, --config KEY=VALUE and --config=KEY=VALUE,
    and (features.NAME, "true" or "false") of each --enable NAME and --disable NAME (the client's own short forms of -c features.NAME=true|false)."""
    out, i, args = [], 0, [a for a in argv if isinstance(a, str)]
    while i < len(args):
        a, val = args[i], None
        if a in ("-c", "--config", "--enable", "--disable"):
            if i + 1 < len(args):
                val = args[i + 1]
                i += 1
        elif a.startswith("--config=") or a.startswith("--enable=") or a.startswith("--disable="):
            a, val = a.split("=", 1)
        elif a.startswith("-c") and not a.startswith("--") and len(a) > 2:
            a, val = "-c", a[2:]
        i += 1
        if val is None:
            continue
        if a in ("--enable", "--disable"):
            out.append(("features." + val.strip(), "true" if a == "--enable" else "false"))
        elif "=" in val:
            k, v = val.split("=", 1)
            out.append((k.strip(), v.strip()))
    return out


def catalog_settings(rc, argv=()):
    """{feature: value} of dispatch.json's catalog_settings for CATALOG_FEATURES: what the run sets, never asked of the client. First the run configuration
    qargi writes (rc, plan["run_config"]) under its features table, read back from the file's own bytes; then the overrides of the run's argv (argv_overrides:
    -c features.NAME=VALUE, a -c features={...} table, --enable or --disable NAME), which the client applies over the file, the last one winning. A value is
    recorded as it parses (an override's value as a TOML value). "unset" for a feature neither sets (and for a run with no file); "unparsed" when the file
    does not parse, or an override names the feature with a key or a value that does not parse, and nothing later sets it. Two edges are "unparsed" too,
    because it is not known what the client makes of them: a features table given as -c features={...} that leaves out a feature the file or an earlier
    override set (the client may replace the table or merge into it), and a feature a profile sets (profiles.NAME.features in the file or in a -c key), or
    a profile the run selects (-p, --profile, -c profile=NAME, a profile key of the file): no definition qargi ships uses profiles, and a profile's
    settings are not read, so they never show as "unset". These last never give way to a later top-level setting, which a profile may override."""
    import tomllib
    out = {k: "unset" for k in CATALOG_FEATURES}
    profiled = set()                                         # features a profile may set: recorded unparsed at the end, whatever else sets them
    if rc and rc.get("data") is not None:
        try:
            doc = tomllib.loads(rc["data"].decode("utf-8")) if rc.get("format") == "toml" else json.loads(rc["data"])
        except ValueError:
            doc = None
        if not isinstance(doc, dict):                    # a file that does not parse (or a JSON one that is not an object): what it sets is not known
            out = {k: "unparsed" for k in CATALOG_FEATURES}
        else:
            if isinstance(doc.get("features"), dict):
                for k in CATALOG_FEATURES:
                    if k in doc["features"]:
                        out[k] = doc["features"][k]
            profs = doc.get("profiles")
            if "profile" in doc and profs:                  # a profile the file selects: what it sets is not read
                profiled.update(CATALOG_FEATURES)
            if isinstance(profs, dict):
                profiled.update(k for k in CATALOG_FEATURES if any(isinstance(p, dict) and isinstance(p.get("features"), dict) and k in p["features"]
                                                                    for p in profs.values()))
    args = [a for a in argv if isinstance(a, str)]
    if any(a in ("-p", "--profile") or a.startswith("--profile=") or (a.startswith("-p") and not a.startswith("--") and len(a) > 2) for a in args):
        profiled.update(CATALOG_FEATURES)                    # a profile the argv selects
    for key, text in argv_overrides(argv):
        named = [k for k in CATALOG_FEATURES if k in key or k in text]
        try:
            if not re.fullmatch(r"[A-Za-z0-9_.\- \"']+", key):
                raise ValueError(key)
            path = tomllib.loads("%s = 0" % key)         # the key as the client reads it: dotted, a part quoted or bare
        except ValueError:
            out.update((k, "unparsed") for k in named)
            continue
        if list(path) == ["profile"]:                    # -c profile=NAME: the profile's settings are not read
            profiled.update(CATALOG_FEATURES)
            continue
        if list(path) == ["profiles"]:                   # -c profiles.NAME.features.F=V, or a whole profiles table naming a feature
            profiled.update(named)
            continue
        if list(path) != ["features"]:                   # a key outside the features table
            continue
        try:
            value = tomllib.loads("%s = %s" % (key, text))["features"]
        except (ValueError, KeyError):
            value = None
        sub = path["features"]
        if isinstance(sub, dict):                        # features.NAME = VALUE
            name = next(iter(sub))
            if name in CATALOG_FEATURES and not isinstance(sub[name], dict):
                out[name] = value[name] if isinstance(value, dict) and name in value else "unparsed"
        elif isinstance(value, dict):                    # features = {NAME = VALUE, ...}: what it names shows; what it leaves out and was set before is not known
            for k in CATALOG_FEATURES:                   # (the client may replace the table or merge into it), and what was never set stays unset either way
                out[k] = value[k] if k in value else (out[k] if out[k] == "unset" else "unparsed")
        else:
            out.update((k, "unparsed") for k in named)
    out.update((k, "unparsed") for k in profiled)
    return out


def file_sha256(path):
    """The sha256 of the regular file at path (a link is not followed), or None when it is not one: the file as the run left it."""
    import hashlib
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        h = hashlib.sha256()
        while True:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                break
            h.update(chunk)
        return h.hexdigest()
    finally:
        os.close(fd)


TRANSCRIPT_DRAIN_S = 5    # seconds the copy of the member's output goes on once the member's group has ended, for what a process outside the group still writes


class TranscriptCopy:
    """The member's standard output, copied by the runner into OUT/transcript and hashed as it is written: the member writes into a pipe, never into
    the file, so the sha256 dispatch.json records (transcript_sha256) is of the bytes the runner wrote, and a member that rewrites OUT/transcript while
    it runs (a write-class sandbox may write OUT) leaves a file that differs from it, which qargi local verify names. A thread reads the pipe, so the
    member never blocks on it; it ends at the end of the stream, or, once finish is called (the member's group has ended), when the pipe has been quiet
    for a moment or after TRANSCRIPT_DRAIN_S seconds, whichever is first (a process that left the group may hold the pipe open). A write to the file that
    fails is recorded (error) and what follows is read and dropped: the hash covers the bytes the file was given."""

    def __init__(self, fd):
        import hashlib
        import threading
        self.out = os.dup(fd)                            # the copy's own descriptor: the file may be closed by the caller before the copy ends
        self.h = hashlib.sha256()
        self.error = None
        self.r = None
        self.thread = None
        self.stop = threading.Event()
        self.deadline = None
        self.threading = threading

    def pipe(self):
        """The write end of a new pipe, for the member's standard output (the caller closes it once the member has it)."""
        self.r, w = os.pipe()
        return w

    def start(self):
        self.thread = self.threading.Thread(target=self._run, name="transcript", daemon=True)
        self.thread.start()

    def _put(self, chunk):
        view = memoryview(chunk)
        while view and self.error is None:
            try:
                n = os.write(self.out, view)
            except InterruptedError:
                continue
            except OSError as e:
                self.error = "the transcript could not be written: %s" % (e.strerror or e)
                return
            self.h.update(view[:n])
            view = view[n:]

    def _run(self):
        import select
        try:
            p = select.poll()
            p.register(self.r, select.POLLIN | select.POLLHUP | select.POLLERR)
            while True:
                stopping = self.stop.is_set()
                if stopping and time.monotonic() >= self.deadline:
                    return
                if not p.poll(100 if stopping else 250):
                    if stopping:                         # the member's group has ended and nothing more is waiting
                        return
                    continue
                chunk = os.read(self.r, 1 << 16)
                if not chunk:
                    return
                self._put(chunk)
        except BaseException as e:                       # noqa: BLE001  (the copy records why it ended; the run goes on)
            if self.error is None:
                self.error = "the transcript copy stopped: %s" % (getattr(e, "strerror", None) or e or type(e).__name__)

    def finish(self):
        """End the copy (after the member's group has ended) and close its descriptors. Returns the sha256 of what was written, or None when the copy did
        not end within its bound (error says so; its descriptors are then left to the process's end)."""
        if self.thread is not None:
            self.deadline = time.monotonic() + TRANSCRIPT_DRAIN_S
            self.stop.set()
            self.thread.join(TRANSCRIPT_DRAIN_S + 5)
            if self.thread.is_alive():
                self.error = self.error or "the transcript copy did not end within %d seconds" % (TRANSCRIPT_DRAIN_S + 5)
                return None
        for fd in (self.r, self.out):
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
        self.r = self.out = None
        return self.h.hexdigest()


def hash_check(run):
    """(status, messages) of the hashes dispatch.json binds the run's transcript and report with (transcript_sha256, report_sha256), recomputed from
    RUN/out/transcript and RUN/out/report.md: status 1 with a message naming each file that no longer matches (changed after the run, or gone; the
    transcript's hash is of the member's output as the runner wrote it, so a transcript changed while the member ran is named too), else 0.
    A run with no dispatch.json is not one of qargi local run (0, nothing said); one whose record holds neither hash (made before they were recorded, or one
    that did not run to its end) gets a note, and is not failed for that alone."""
    path = os.path.join(run, "dispatch.json")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return 0, []
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return 0, []
        data = os.read(fd, 8 << 20)
    finally:
        os.close(fd)
    try:
        rec = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):                # not JSON, or nested deeper than the parser goes: a record that does not read, as none
        return 0, []
    if not isinstance(rec, dict):
        return 0, []
    keys = [(k, f) for k, f in (("transcript_sha256", "transcript"), ("report_sha256", REPORT)) if k in rec]
    if not keys:
        return 0, ["note: dispatch.json records no transcript or report hash (a run made before they were recorded, or one that did not run to its end): "
                   "the transcript and the report are not checked against the run"]
    bad = []
    for key, name in keys:
        want, have = rec[key], file_sha256(os.path.join(run, "out", name))
        if not isinstance(want, str) or not re.fullmatch(r"[0-9a-f]{64}", want):
            bad.append("%s: dispatch.json holds no valid %s" % (os.path.join(run, "out", name), key))
        elif have is None:
            bad.append("%s is missing or is not a plain file, but the run recorded it (%s %s): it changed after the run" % (os.path.join(run, "out", name), key, want))
        elif have != want:
            bad.append("%s changed after the run%s: its sha256 is %s, the run recorded %s (%s in dispatch.json)"
                       % (os.path.join(run, "out", name), " (or while the member ran: the runner hashed the member's output as it wrote it)" if key == "transcript_sha256" else "",
                          have, want, key))
    return (1 if bad else 0), bad


def review_scan(run, project, base):
    """The range verdict for a member whose card forbids even temporary writes. Use the prepared base, never a value from the prompt."""
    if not base:
        return "secret-scan fail: no prepared base commit, nothing was scanned"
    try:
        result = secret_scan.scan(os.path.join(run, "clone"), project=project, range=base + "..HEAD")
        if result.status == "usage":
            return "secret-scan fail: " + result.line()
        return result.line()
    except Exception as e:
        # Preserve a failed check even if the scanner itself breaks. Exception text can contain unredacted input.
        return "secret-scan fail: the scan could not finish (%s)" % type(e).__name__


def run_started(plan, run, store, dispatch_state, sig, pre=None):
    out = os.path.join(run, "out")
    dispatch = os.path.join(run, "dispatch.json")
    fin, pk = plan["final"], plan["package"]
    write_prompt(run, plan["prompt_file"], plan["prompt"])
    clear_stale_finals(run)
    argv = launch_argv(plan, plan["argv"][1:])
    home = plan["home"]
    if home:
        home["recorded"] = True                          # the attempt is begun: a wait for the lock of a refresh that is needed only now has no bound (lock_one)
    head = {"runtime": plan["runtime"], "class": plan["class"], "argv": plan["argv"], "command_from": plan["exe_from"], "cwd": plan["cwd"],
            "command": plan["exe"] if plan.get("launch") else None,
            "model": plan["model"], "effort_native": plan["effort_native"], "prompt_via": plan["via"], "timeout_s": plan["timeout_s"],
            "catalog_settings": catalog_settings(plan["run_config"], plan["argv"])}      # what the run's configuration sets of the client features that change what the skills catalog shows
    started = time.time()
    # the start record: an earlier run's outcome never stays, and a runner killed with SIGKILL leaves "running" with its process and the member's, and
    # the links the run home will hold (qargi local list and verify name the ones left)
    # lock_wait_s: the seconds the runner waited for the lane or for the lock of a refresh (home["lock_wait_s"], added up by lock_one; what a wait taken before the record,
    # --wait, already cost is in it), waiting_since: the UTC time the runner began to wait while it still waits (removed when it stops). runner_start is the start token
    # of the runner's process, as the lane record names it (lib/lane.py token), so that qargi local list can tell a runner that lives from a pid that was reused.
    waited0 = home.get("lock_wait_s", 0.0) if home else 0.0
    begun = dict(head, started=PE.now(started), outcome="running", runner=os.getpid(), runner_start=LN.token(os.getpid()) or "", member=None, lock_wait_s=round(waited0, 2))
    if pk:
        begun["secret_scan"] = pk["secret_scan"]
        begun["report_attempt"] = pk["attempt"]
    if plan.get("member_skills"):
        begun["member_skills"] = plan["member_skills"]
    checkout = (plan.get("prepared") or {}).get("checkout_skills")
    if checkout:                                         # beside skills: the names the clone commits under .agents/skills at the base (prepare's CHECKOUT_SKILLS=), which a client loads on its own
        begun["checkout_skills"] = list(checkout)

    def own_seconds():
        """The seconds of the run itself: since the runner began, less what it waited for a lock after that (a wait before the record, --wait, is not in them)."""
        return round(max(time.time() - started - ((home.get("lock_wait_s", 0.0) - waited0) if home else 0.0), 0.0), 1)

    def on_wait(since):
        if since is None:
            begun.pop("waiting_since", None)
        else:
            begun["waiting_since"] = since
        begun["lock_wait_s"] = round(home.get("lock_wait_s", 0.0), 2)
        write_private(dispatch, json.dumps(begun, indent=2, sort_keys=True) + "\n")

    if home:
        home["on_wait"] = on_wait
        begun["home"] = {"env": home["env"], "dir": home["dir"], "links": [to for to, _ in home["links"]]}
        if home.get("copies"):                               # the copies a killed runner leaves are found by these names (local list, verify, clean): paths of the copy only, no value
            begun["home"]["private"] = private_record(home)
    write_private(dispatch, json.dumps(begun, indent=2, sort_keys=True) + "\n")
    made, home_left, staged, locks = [], [], False, pre if pre is not None else []   # pre: the lane was taken before the attempt began (--wait)
    git0 = git_state(os.path.join(run, "clone")) if plan["git_watch"] else None   # before the member starts: what git in the clone would run
    proc = code = error = outcome = left = drifted = reader = None
    timed_out, stop_code = False, 2
    opened = False                                       # the transcript of this run was made (an earlier run's file is not this run's)
    copy = None                                          # the member's output, written into the transcript and hashed by the runner (TranscriptCopy)
    unexpected = None
    previous = prev_manifest = False
    try:
        try:
            if home:
                if pre is None:
                    locks = take_lock(home, plan["runtime"], sig)   # the runs that share a sign-in run one at a time: held until the links are gone
                drift_after_lock(plan, run)              # the wait for the lock has no bound: what was checked before it is checked again
                data = prepare_copies(home, plan, sig) if home.get("copies") else {}   # a token that would end inside the run's bound is refused here
                made = make_home(run, home, data)        # the links and copies exist for the length of the run only
                data.clear()
                if home.get("copies"):                   # with the seconds each had left at the start and the sha256 of each copy as written, on disk before the member starts
                    begun["home"]["private"] = private_record(home)
                    write_private(dispatch, json.dumps(begun, indent=2, sort_keys=True) + "\n")
            if plan.get('skills') is not None:
                MS.current(store, plan['prepared'], plan['prepared']['request']['project'], plan['runtime'])
                MS.deliver(store, plan['prepared'])
                begun["skills"] = skills_record(plan, run)
            client = client_record(plan)
            if client is not None:
                begun["client"] = client
                dispatch_state["client_version"] = client.get("version")   # for the launch fact, which end fills (A.stream_text bounds it)
                note = client_note(plan, client)
                if note:
                    print(note, file=sys.stderr, flush=True)
            if "skills" in begun or client is not None:
                write_private(dispatch, json.dumps(begun, indent=2, sort_keys=True) + "\n")
            sig.check()
            if plan["run_config"]:
                put_run_config(run, plan["run_config"], home)
            sin = open(plan["prompt_file"], "rb") if plan["via"] == "stdin" else subprocess.DEVNULL
            try:
                with os.fdopen(open_own(os.path.join(out, "transcript"), "the transcript"), "wb") as so, \
                        os.fdopen(open_own(os.path.join(out, "transcript.err"), "the error transcript"), "wb") as se:
                    opened = True
                    copy = TranscriptCopy(so.fileno())
                    if fin:                              # the last moment before the member starts: nothing of an earlier run is left as this run's
                        ofd = sub_fd(run, "out")
                        try:
                            previous = set_aside(ofd, REPORT)
                            prev_manifest = set_aside(ofd, MANIFEST) if pk else False
                        finally:
                            os.close(ofd)
                        make_final(run, fin)
                        staged = True
                    sig.check()
                    if plan.get('skills') is not None:
                        MS.launch_ready(store, plan['prepared'])
                    store.require_lock()
                    if launch_tmp(store, run) != plan["env"]["TMPDIR"]:   # the last moment, after any wait for the lane and the delivery: TMP is still the directory prepare made (a real launch needs its record), or the run is refused
                        fail("the TMP of %s is not the one this launch was made for; nothing is given to a runtime" % run)
                    try:
                        pw = copy.pipe()                 # the member writes into a pipe the runner copies into the transcript, never into the file itself
                        try:
                            proc, reader = start_runtime(plan, argv, stdin=sin, stdout=pw, stderr=se, locks=locks, final=fin)
                        finally:
                            os.close(pw)
                    except OSError as e:
                        outcome, error = "transport", "could not start %s: %s" % (plan["argv"][0], e.strerror or e)
                    if proc is not None:
                        copy.start()
                        dispatch_state["spawned"] = True
                        for lp in (home.get("locked") or ()) if home else ():     # the lane record names the member too
                            LN.set_member(os.path.dirname(lp), proc.pid)
                        store.member(proc.pid)
                        dispatch_state["recorded"] = True
                        begun["member"] = proc.pid
                        write_private(dispatch, json.dumps(begun, indent=2, sort_keys=True) + "\n")
                        try:
                            sig.armed = True             # from here a signal stops the member where the lead waits for it
                            sig.check()
                            proc.wait(timeout=plan["timeout_s"])
                            code = runtime_exit(proc, reader)
                            sig.armed = False
                            if group_left(proc.pid):
                                left = kill_group(proc)
                        except subprocess.TimeoutExpired:
                            sig.armed = False
                            timed_out = True
                            left = kill_group(proc)
                            code = proc.returncode
                        finally:
                            sig.armed = False
            finally:
                if sin is not subprocess.DEVNULL:
                    sin.close()
        except Interrupted:
            sig.armed = False
            outcome = "interrupted"
            dispatch_state["interrupted"] = True
            if proc is not None:
                left = kill_group(proc)
                code = proc.returncode
        except (MS.Invalid, A.Refuse, MS.M.McpError, P.ProviderError) as e:
            outcome, error, stop_code = 'refused', str(e)[:1000], 2
            if proc is not None:
                left = kill_group(proc)
                code = proc.returncode
        except Stop as e:                                # the run home, the configuration file, the transcripts or the report could not be made as the run needs
            outcome, error, stop_code = "refused", str(e), e.code
            drifted = getattr(e, "text", None)
            if proc is not None:                         # the start record could not be rewritten once the member had started: it is stopped, never
                left = kill_group(proc)                  # left running after the runner has gone
                code = proc.returncode
    except BaseException as e:
        # Anything after Popen must stop the original group before links go.
        # Keep the original exception even if stopping or unlinking also fails.
        unexpected = e
        sig.armed = False
        if proc is not None:
            try:
                left = kill_group(proc)
            except BaseException:
                try:
                    left = len(group_left(proc.pid))
                except BaseException:
                    left = None    # unknown is neither zero nor a fabricated count
            code = proc.returncode
    finally:
        sig.armed = False
        if reader is not None:
            os.close(reader)
        transcript_sha = None
        if copy is not None:                             # after the member's group was stopped: what is left in the pipe is written, then the copy ends
            try:
                transcript_sha = copy.finish()
            except BaseException as e:
                copy.error = copy.error or "the transcript copy failed: %s" % (e or type(e).__name__)
                unexpected = unexpected or e
        if plan.get('skills') is not None:
            try:
                MS.clear(store, plan['skills']['facts']['delivery_root'], dispatch_state)
            except (MS.Invalid, A.Refuse, OSError) as e:
                outcome, error, stop_code = 'refused', str(e)[:1000], 2
            except BaseException as e:
                unexpected = unexpected or e
        try:
            home_left = clear_home(run, home, made) if home else []
        except BaseException as e:
            home_left = ["run home cleanup failed; links and refreshed files may remain (inspect the run home)"]
            if unexpected is None:
                unexpected = e
        if home and home.get("cleanup_failed"):
            home_left.append("cleanup during run home setup failed; inspect the planned link names for residue")
        if home:
            lane_clear(home)                             # the record goes while the lock is still held
        release_lock(locks)                              # after the links are gone: the next run finds the sign-in as this one left it
    if unexpected is not None:
        try:
            rec = dict(begun, outcome="refused", exit=code, seconds=own_seconds(), timed_out=timed_out,
                       error="unexpected runner error", transcript=os.path.join(out, "transcript"))
            if proc is not None:
                rec["group_left"] = left
            if home:
                rec["home"].update(left=home_left, not_linked=home["missing"], residue=home["residue"])
                if home.get("copies"):
                    rec["home"]["private"] = private_record(home)
            write_private(dispatch, json.dumps(rec, indent=2, sort_keys=True) + "\n")
        except BaseException:
            pass
        raise unexpected.with_traceback(unexpected.__traceback__)
    if outcome is None:
        outcome = "failed" if timed_out else plan["exit"].get(str(code), plan["exit"].get("*", "failed"))
        if left and outcome == "ok":
            outcome = "failed"
    seconds = own_seconds()
    gitdir = None
    if plan["git_watch"] and proc is not None:
        gitdir = {"watched": plan["git_watch"], "changed": git_changes(git0, git_state(os.path.join(run, "clone")))}
    work = None
    if plan["class"] == "write" and outcome == "ok" and not out_has_patches(out):
        reasons = []
        ch = worktree_changes(os.path.join(run, "clone"), reasons)
        if ch is None:
            outcome, error = "refused", "the clone's worktree state is unknown; inspection failed: " + "; ".join(reasons)
        elif ch[0] or ch[1]:
            work = {"tracked": len(ch[0]), "untracked": len(ch[1]), "patches": False, "refused": bool(ch[0])}
            if ch[0]:                                    # a change to a tracked file left uncommitted with nothing collected is a refusal, never a
                outcome = "refused"                      # finished task; new files never added (untracked) are only reported
    if staged:
        report, text = finish_report(run, out, fin, previous)
    elif fin:                                            # the member was never started: nothing of it to publish, an earlier report stays set aside
        report, text = {"final_message": fin["path"], "report": None, "bytes": None, "state": "none", "kept": None, "previous": "kept" if previous else "none",
                        "why": "the member was not started"}, None
    else:
        report, text = None, None
    manifest = package(run, out, plan, report, text, outcome, code, started, seconds, prev_manifest) if pk else None
    rec = dict(begun, seconds=seconds, exit=code, timed_out=timed_out, outcome=outcome, transcript=os.path.join(out, "transcript"))
    if home:
        rec["lock_wait_s"] = round(home.get("lock_wait_s", 0.0), 2)
    if outcome == "interrupted":
        rec["signal"] = signal.Signals(sig.sig).name
    if left is not None:                                 # observed count, or a nonzero sentinel for unknown membership
        rec["group_left"] = left
    if error:
        rec["error"] = error
    if home:
        names = [to for to, _ in home["links"]] if home.get("cleanup_failed") else made
        rec["home"] = {"env": home["env"], "dir": home["dir"], "links": names, "not_linked": home["missing"], "left": home_left,
                       "residue": home["residue"]}     # names in the run home, never a value
        if home.get("copies"):
            rec["home"]["private"] = private_record(home)
    if plan["usage"] and proc is not None:
        rec["usage"] = read_usage(rec["transcript"], plan["usage"])
    # what binds the run's record to its transcript and report: qargi local verify recomputes both, so a file changed after the run is named. The
    # transcript's is of the stream as the runner wrote it (TranscriptCopy), so a member that rewrote OUT/transcript while it ran is named too.
    th = transcript_sha if opened else None
    if th:
        rec["transcript_sha256"] = th
    if copy is not None and copy.error:
        rec["transcript_error"] = copy.error
    forged = bool(th) and file_sha256(rec["transcript"]) != th
    # the attempt's facts for the lifecycle record, which end bounds (A.Store.end): the seconds above, and the usage as read, unless the
    # transcript is not what the runner wrote
    dispatch_state["facts"] = dict({"seconds": seconds, "forged": forged}, **({"usage": rec["usage"]} if "usage" in rec else {}))
    rh = file_sha256(os.path.join(out, REPORT))
    if rh:
        rec["report_sha256"] = rh
    rc = plan["run_config"]
    if rc:                                                 # names only, never the file
        rec["run_config"] = {"file": rc["path"] if rc["data"] is not None else None, "role": rc["role"], "tools": rc["tools"]}
        if rc["baseline"]:
            rec["run_config"]["baseline"] = rc["baseline"]
        if rc["options"]:                                  # the names of the options applied over the baseline, only for a run that has some
            rec["run_config"]["options"] = list(rc["options"])
        if rc["instruction_budget"]:                       # the key and the bytes the project's answer wrote
            rec["run_config"]["instruction_budget"] = dict(rc["instruction_budget"])
    if report:
        rec["report"] = report
    if manifest:
        rec["manifest"] = manifest
    if work:
        rec["worktree"] = work
    if gitdir:
        rec["git_dir"] = gitdir
    write_private(dispatch, json.dumps(rec, indent=2, sort_keys=True) + "\n")
    if drifted:
        sys.stderr.write(drifted)
    elif error:
        print("qargi: %s" % error, file=sys.stderr)
    print("RUNTIME=" + plan["runtime"])
    if plan["options_line"]:
        print("RUN_OPTIONS=" + plan["options_line"])
    print("OUTCOME=" + outcome + (" (timed out after %ds%s)" % (plan["timeout_s"], "; " + stopped_text(left) if left else "") if timed_out else "")
          + (" (%s: %s)" % (rec["signal"], stopped_text(left) if proc is not None else "the member was not started")
             if outcome == "interrupted" else "")
          + (" (the runtime ended ok, but the clone holds uncommitted changes and OUT holds no patches)" if work and work["refused"] else ""))
    print("EXIT=%s" % ("" if code is None else code))
    print("TRANSCRIPT=" + rec["transcript"])
    cl = client_line(plan, rec.get("client"))
    if cl:
        print(cl)
    print(model_line(plan, rec, proc is not None))
    if work:
        print(worktree_line(work, run))
    if gitdir and gitdir["changed"]:
        print(gitdir_line(gitdir["changed"], run))
    if report:
        for line in report_lines(report, out):
            print(line)
    if manifest:
        for line in manifest_lines(manifest, out):
            print(line)
    if "usage" in rec:
        print(usage_line(rec["usage"]))
    for n in (home["residue"] if home else []):
        print("HOME_RESIDUE=%s (the runtime replaced the link with a file of its own; qargi did not write it to your file: compare it with yours and "
              "reconcile it yourself)" % os.path.join(home["path"], n))
    if copy is not None and copy.error:
        print("qargi: note: %s; transcript_sha256 covers what was written" % copy.error if th else "qargi: note: %s; no transcript_sha256 is recorded" % copy.error,
              file=sys.stderr)
    if forged:
        print("qargi: note: %s is not what the runner wrote from the member's output (transcript_sha256 in %s): it was changed while the member ran, "
              "and qargi local verify fails on it" % (rec["transcript"], dispatch), file=sys.stderr)
    for n in home_left:
        print("qargi: note: " + n, file=sys.stderr)
    if left:
        print("qargi: note: %d process%s observed or unknown in the member's process group %d after TERM and KILL: look at it with ps -g %d"
              % (left, "" if left == 1 else "es", proc.pid, proc.pid), file=sys.stderr)
    if sig.sig is not None and outcome != "interrupted":
        print("qargi: note: %s arrived after the member had ended; the run was finished first" % signal.Signals(sig.sig).name, file=sys.stderr)
    print("next: read the transcript and OUT, then qargi local verify " + run)
    if outcome == "interrupted":
        return 128 + sig.sig
    if error and outcome == "refused":
        return stop_code
    return OUTCOME_EXIT[outcome]


def parse(argv):
    if len(argv) < 1 or argv[0].startswith("--"):
        fail("usage: local_run.py RUN --project P --runtime NAME --class write|read-only [--task FILE] [--model M] [--effort E] [--timeout S] [--dry-run] [--again]", 1)
    o = {"run": argv[0], "task": None, "model": None, "effort": None, "timeout": None, "dry": False, "again": False, "project": None, "runtime": None, "class": None, "drift": False,
         "wait": None}
    i = 1
    flags = {"--project": "project", "--runtime": "runtime", "--class": "class", "--task": "task", "--model": "model", "--effort": "effort", "--timeout": "timeout", "--wait": "wait"}
    while i < len(argv):
        a = argv[i]
        if a == "--dry-run":
            o["dry"], i = True, i + 1
        elif a == "--again":
            o["again"], i = True, i + 1
        elif a == "--drift-check":
            o["drift"], i = True, i + 1
        elif a in flags and i + 1 < len(argv):
            o[flags[a]], i = argv[i + 1], i + 2
        else:
            fail("unknown option or missing value: %s" % a, 1)
    if o["timeout"] is not None:
        if not re.fullmatch(r"[0-9]{1,9}", o["timeout"]):         # ASCII digits only: str.isdigit takes others (a superscript) that int() refuses with a traceback
            fail("--timeout: a whole number of seconds (at most 9 digits)", 1)
        o["timeout"] = int(o["timeout"])
    if o["wait"] is not None:
        if not re.fullmatch(r"[0-9]{1,9}", o["wait"]):
            fail("--wait: a whole number of seconds (0 fails at once when the lane is busy)", 1)
        o["wait"] = int(o["wait"])
    if not (o["project"] and o["runtime"] and o["class"] in CLASSES):
        fail("--project, --runtime and --class are needed (qargi local run supplies them)", 1)
    return o


def main(argv):
    keep = []
    try:
        o = parse(argv)
        run = os.path.realpath(o["run"])
        if o["drift"]:
            found = drift_check(run, o["project"], o["runtime"], o["class"])
            if found:
                print(found[0])
                print(" ".join(found[1].split()))
                return DRIFT_EXIT
            return 0
        if not o["dry"]:
            earlier_start(run, o["again"])
        plan = build(run, o["project"], o["runtime"], o["class"], o["task"], o["model"], o["effort"], o["timeout"], keep, dry=o["dry"])
        if plan.get("member_skills"):
            print("MEMBER_SKILLS=" + plan["member_skills"])
        if plan["home"]:
            plan["home"]["wait"] = o["wait"]             # --wait SECONDS: how long a run waits for the lane (None: no bound)
        for n in plan["notes"]:
            if not o["dry"]:
                print("qargi: note: " + n, file=sys.stderr)
        if not o["dry"]:
            for line in launcher_lines(plan):
                print(line, flush=True)
        if o["dry"]:
            dry(plan, run)
            return 0
        with os.fdopen(8, "rb") as stream:
            pending = A.decode(stream.read(2 * A.MAX_REFS + A.MAX_RECORD + 1))
        beside = SQ.beside_note(paths.state())           # a whole-suite run on this host is said once and changes nothing: the run neither waits for it nor is refused
        if beside:
            print("qargi: note: " + beside, file=sys.stderr, flush=True)
        return run_it(plan, run, pending)
    except (A.Refuse, OSError) as e:
        print("qargi: lifecycle: %s" % str(e)[:1000], file=sys.stderr)
        return 2
    except (PR.Invalid, MS.Invalid, MS.M.McpError) as e:
        print("qargi: %s" % str(e)[:1000], file=sys.stderr)
        return 2
    except Stop as e:
        if getattr(e, "text", None):
            sys.stderr.write(e.text)                     # a refusal of the catalogue prints as the catalogue says
        else:
            print("qargi: %s" % e, file=sys.stderr)
        return e.code
    except P.Unsupported as e:
        print("qargi: %s" % e, file=sys.stderr)
        return 3
    except (P.NoProvider, P.Refused) as e:
        print("qargi: %s" % e, file=sys.stderr)
        return 2
    except P.ProviderError as e:
        print("qargi: %s" % str(e)[:1000], file=sys.stderr)
        return 1
    finally:
        for d in keep:
            if os.path.basename(d).startswith("qargi-exec."):
                shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
