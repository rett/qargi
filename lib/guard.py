#!/usr/bin/env python3
"""qargi __guard: a PreToolUse hook for the calls of local members. It reads the hook's JSON on stdin and refuses (exit 2, reason on stderr) what
would publish, reach out, change a skill or the lead's records, or leave the member's run. `qargi help guard` and
docs/members-and-providers/README.md say what is refused; the tables below are the exact lists. A best-effort barrier beside the credential-free
git wrapper, the member sandbox and `qargi local verify`, not proof.

Layers: the hook protocol (HOOK PROTOCOL below) is data, from the shipped default or the barrier.hook of `--provider NAME`. It turns the input
into a neutral Call and a refusal into the runtime's answer. The decisions (judge and what it calls) see only the Call.

Failure: closed. An unexpected exception, input that is empty or no JSON, checks past BUDGET and anything over a bound are refused, since a hook
that times out or crashes lets the call through. Outside this file: a hook that cannot start is no refusal for a runtime that does not enforce
`onFailure: "block"`, and the hooks of a project's agent file run only once the workspace is trusted.

How a Bash line is read. The plain split cuts it at every ; && || | & and newline, inside quotes and heredocs too, so a refused verb is found
wherever a command could start. The line is also cut as the shell cuts it (shell_cut), so each command is judged once with the words bash gives
it. A refusal in any reading stands, and a construct the scan does not model is refused (shell_scan). Two readings take text out first:
mask_data, when every command is echo, cat, tee, grep, egrep, fgrep or git commit|log|status|diff|show|add; and for a lead verb alone mask_text,
when every command is echo, cat, tee, grep, egrep, fgrep, head, tail, wc, true, false, cd, pushd, popd or printf without -v.

Known limits: a script written earlier and run, code that opens a file itself, a program or verb whose name a variable or a substitution builds,
and a path whose directory the line does not show are not seen, unless a check below says otherwise. Scripts are known by the name the command
gives, so a link of another name to one is not followed. The clone's own install.sh is the member's file: in a clone of qargi it is a whole
installer and is not refused. The state's records are trusted only as far as its directory is: the member runs as the same OS user.

The families of refusal that carry a code are in GUARD_NEXT; any other refusal is one line, `qargi guard: ...`."""
import collections, fnmatch, functools, itertools, json, os, re, shlex, stat, sys, time, types

SEPARATOR = re.compile(r"(&&|\|\||;|\||\n|(?<![<>&])&(?![>&]))")  # no \s* around them: a long run of blanks made that quadratic
NOCLOBBER_SEPARATOR = re.compile(r"(&&|\|\||;|(?<!>)\||\n|(?<![<>&])&(?![>&]))")
SUBST = re.compile(r"\$\(|`|[<>]\(")  # command and process substitution start a command of their own
HANDOFF_SUBST = re.compile(r"(?:marshal(?:\.sh)?[\"']*\s+[\"']*handoff|marshal_handoff\.py)[\"']*")  # the substitution may produce --write, and splitting it off hides that
PROJECT_SET_SUBST = re.compile(r"project(?:\.sh)?[\"']*\s+[\"']*set[\"']*\s")  # the substitution may produce a models path
AUDIT_SUBST = re.compile(r"packs_audit\.py[\"']*")  # the substitution may produce `store`
UNREADABLE = "$`{}*?[]"  # a variable, a substitution, a brace or a glob builds the word
EXECUTED_ANSWERS = ("release", "test_command", "gates", "env", "upstream", "site", "backlog", "ci", "methodology_accepted", "verify", "render", "push_request", "task_check")  # the answers the lead later runs, fetches from, builds from or decides with
PROFILE_RUNTIME_PATH = re.compile(r"profiles|profiles\.[^.]+|profiles\.[^.]+\.runtime(?:\..*)?")  # a whole profile, or all of them, holds it too
ROLE_TOOLS_PATH = re.compile(r"roles|roles\.[^.]+|roles\.[^.]+\.tools(?:\..*)?")  # a whole role, or all of them, holds it too
PUSH_ANSWER_PATH = re.compile(r"lead|lead\.push(?:\..*)?|branches|branches\.push_features|branches\.push_develop|branches\.develop_deploys")  # the push answers (lib/gated_answers.py PUSH_ANSWERS) and the objects that hold them
TRAILER_BRANCH_PATH = re.compile(r"repo|repo\.long_lived(?:\..*)?")  # the branches whose commits no finish reads for an attribution line; repo.url and repo.path stay open
IDENTITY_ANSWERS = ("git", "review")  # the author review apply gives the commits
PROJECT_VERBS = ("set", "unset", "init", "link", "unlink", "remove")  # the project verbs a member may not run
XARGS_VALUE_OPTS = {"-I", "-J", "-a", "-d", "-E", "-L", "-n", "-P", "-s", "--arg-file", "--delimiter", "--max-args", "--max-procs", "--max-chars", "--process-slot-var"}   # take the next word
WRAP = {"sudo", "env", "command", "builtin", "exec", "nohup", "time", "timeout", "setsid", "xargs", "nice", "parallel", "sem", "stdbuf", "ionice", "chrt", "taskset",
        "flock", "chroot", "unbuffer", "runuser", "systemd-run", "busybox", "watch", "doas", "pkexec", "fakeroot", "setpriv", "unshare", "nsenter", "prlimit",
        "numactl", "cgexec", "strace", "ltrace", "valgrind", "xvfb-run", "dbus-run-session", "torsocks", "proxychains", "proxychains4", "catchsegv", "nocache",
        "chronic", "firejail"}
KEY_WHOLE = WRAP - {"sudo", "env", "command", "builtin", "exec", "nohup", "time", "timeout", "setsid", "xargs", "nice", "parallel"}  # wrappers whose words the key check also reads as their own arguments: an option of theirs can name a file
WRAP_POSITIONAL = {"timeout", "flock", "chroot", "chrt", "taskset"}  # a word before the program that is no option: a duration, a lock file, a root, a priority, a mask
# The options of the wrappers, per wrapper: those that take a value (the next word or stuck to them), those that take none, and those whose value is
# only ever stuck to them. An option in none of them is one the guard cannot read: the command is judged both ways (wrapper_readings).
WRAP_OPTS = {
    "sudo": ({"-u", "--user", "-g", "--group", "-C", "--close-from", "-D", "--chdir", "-p", "--prompt", "-R", "--chroot", "-r", "--role", "-t", "--type",
              "-T", "--command-timeout", "-U", "--other-user"},
             {"-A", "--askpass", "-B", "--bell", "-b", "--background", "-E", "-e", "--edit", "-H", "--set-home", "-i", "--login", "-K", "--remove-timestamp",
              "-k", "--reset-timestamp", "-l", "--list", "-N", "--no-update", "-n", "--non-interactive", "-P", "--preserve-groups", "-S", "--stdin", "-s",
              "--shell", "-V", "--version", "-v", "--validate", "--help"},
             {"--preserve-env"}),  # -h is --help alone and --host with a value: not readable
    "env": ({"-u", "--unset", "-C", "--chdir", "-S", "--split-string"},
            {"-", "-i", "--ignore-environment", "-0", "--null", "-v", "--debug", "--list-signal-handling", "--help", "--version"},
            {"--block-signal", "--default-signal", "--ignore-signal"}),
    "timeout": ({"-s", "--signal", "-k", "--kill-after"}, {"-f", "--foreground", "-p", "--preserve-status", "-v", "--verbose", "--help", "--version"}, set()),
    "nice": ({"-n", "--adjustment"}, {"--help", "--version"}, set()),
    "exec": ({"-a"}, {"-c", "-l"}, set()),
    "command": (set(), {"-p", "-v", "-V"}, set()),
    "builtin": (set(), set(), set()),
    "nohup": (set(), {"--help", "--version"}, set()),
    "time": ({"-f", "--format", "-o", "--output"}, {"-p", "--portability", "-a", "--append", "-v", "--verbose", "-q", "--quiet", "--help", "-V", "--version"}, set()),
    "setsid": (set(), {"-c", "--ctty", "-f", "--fork", "-w", "--wait", "-h", "--help", "-V", "--version"}, set()),
    "xargs": (XARGS_VALUE_OPTS, {"-0", "--null", "-o", "--open-tty", "-p", "--interactive", "-r", "--no-run-if-empty", "-t", "--verbose", "-x", "--exit",
                                 "--show-limits", "--help", "--version"},
              {"-e", "--eof", "-i", "--replace", "-l", "--max-lines"}),
    "parallel": ({"-j", "--jobs", "-P", "--max-procs", "-a", "--arg-file", "-I", "--colsep", "-C", "-d", "--delimiter", "-E", "-n", "--max-args", "-N",
                  "-L", "-S", "--sshlogin", "--sshloginfile", "--slf", "--env", "--joblog", "--results", "--res", "--tmpdir", "--workdir",
                  "--wd", "--timeout", "--tagstring", "--tag-string", "--halt", "--retries", "--delay", "--memfree", "--load", "--nice", "--basefile", "--bf",
                  "--return", "--transferfile", "--tf", "--block", "--block-size", "--recstart", "--recend", "--header"},
                 {"-k", "--keep-order", "-q", "--quote", "-v", "--verbose", "--dry-run", "--dryrun", "--tag", "--pipe", "--pipepart", "--line-buffer", "--lb",
                  "-u", "--ungroup", "--group", "-0", "--null", "-X", "--xargs", "-m", "--eta", "--progress", "--bar", "-r", "--no-run-if-empty",
                  "--will-cite", "--plain", "--shuf", "--files", "--no-notice", "--help", "--version"},
                 set()),
    "stdbuf": ({"-i", "--input", "-o", "--output", "-e", "--error"}, {"--help", "--version"}, set()),
    "ionice": ({"-c", "--class", "-n", "--classdata", "-p", "--pid", "-P", "--pgid", "-u", "--uid"}, {"-t", "--ignore", "-h", "--help", "-V", "--version"}, set()),
    "chrt": ({"-T", "--sched-runtime", "-P", "--sched-period", "-D", "--sched-deadline"},
             {"-a", "--all-tasks", "-b", "--batch", "-d", "--deadline", "-e", "--ext", "-f", "--fifo", "-i", "--idle", "-m", "--max", "-o", "--other", "-r", "--rr",
              "-R", "--reset-on-fork", "-v", "--verbose", "-p", "--pid", "-h", "--help", "-V", "--version"}, set()),
    "taskset": (set(), {"-a", "--all-tasks", "-c", "--cpu-list", "-p", "--pid", "-h", "--help", "-V", "--version"}, set()),
    "flock": ({"-w", "--timeout", "--wait", "-E", "--conflict-exit-code"},
              {"-s", "--shared", "-x", "-e", "--exclusive", "-u", "--unlock", "-n", "--nb", "--nonblock", "-o", "--close", "-F", "--no-fork", "--verbose",
               "-c", "--command", "-h", "--help", "-V", "--version"}, set()),  # the string of -c is read as the program word, and handed_strings reads it
    "chroot": ({"--userspec", "--groups"}, {"--skip-chdir", "--help", "--version"}, set()),
    "unbuffer": (set(), {"-p"}, set()),
    "runuser": ({"-u", "--user", "-g", "--group", "-G", "--supp-group", "-s", "--shell", "-w", "--whitelist-environment"},
                {"-", "-l", "--login", "-m", "-p", "--preserve-environment", "-P", "--pty", "-c", "--command", "--session-command", "-f", "--fast", "-h", "--help",
                 "-V", "--version"}, set()),
    "systemd-run": ({"-u", "--unit", "-p", "--property", "-E", "--setenv", "-M", "--machine", "-H", "--host", "--description", "--slice", "--uid", "--gid", "--nice",
                     "--working-directory", "-D", "--on-active", "--on-boot", "--on-startup", "--on-unit-active", "--on-unit-inactive", "--on-calendar",
                     "--timer-property", "--path-property", "--socket-property", "--service-type"},
                    {"--user", "--system", "--scope", "-t", "--pty", "-P", "--pipe", "-q", "--quiet", "-G", "--collect", "--wait", "--no-block", "-r",
                     "--remain-after-exit", "-S", "--shell", "--same-dir", "--no-ask-password", "--help", "--version"}, set()),
    "busybox": (set(), set(), set()),
    "watch": ({"-n", "--interval", "-q", "--equexit"},
              {"-b", "--beep", "-c", "--color", "-C", "--no-color", "-e", "--errexit", "-g", "--chgexit", "-t", "--no-title", "-w", "--no-wrap", "-x", "--exec",
               "-p", "--precise", "-r", "--no-rerun", "-h", "--help", "-v", "--version"}, {"-d", "--differences"}),
    "doas": ({"-u", "-C"}, {"-n", "-s", "-L"}, set()),
    "pkexec": ({"--user"}, {"--disable-internal-agent", "--keep-cwd", "--help", "--version"}, set()),
    "fakeroot": ({"-l", "--lib", "--faked", "-s", "-i"}, {"-u", "--unknown-is-real", "-h", "-v", "--version"}, set()),
    "setpriv": (set(), set(), set()),
    "unshare": (set(), set(), set()),
    "nsenter": (set(), set(), set()),
    "prlimit": (set(), set(), set()),
    "numactl": (set(), set(), set()),
    "cgexec": ({"-g"}, {"--sticky"}, set()),
    "strace": ({"-e", "-o", "--output", "-p", "--attach", "-P", "--trace-path", "-s", "--string-limit", "-S", "--summary-sort-by", "-u", "--user", "-a", "-b", "-E", "--env",
                "-I", "-X", "-O"},
               {"-f", "-ff", "-c", "-C", "-d", "-D", "-q", "-qq", "-r", "-t", "-tt", "-ttt", "-T", "-v", "-V", "-w", "-x", "-xx", "-y", "-yy", "-z", "-Z", "-k", "-n",
                "-i", "-h", "--help"}, set()),
    "ltrace": ({"-e", "-o", "--output", "-p", "-s", "-u", "-a", "--align", "-n", "--indent", "-A", "-D", "--debug", "-F", "--config", "-l", "--library", "-w", "--where",
                "-x"},
               {"-b", "--no-signals", "-c", "-C", "--demangle", "-f", "-h", "--help", "-i", "-L", "-r", "-S", "-t", "-tt", "-ttt", "-T", "-V", "--version"}, set()),
    "valgrind": (set(), set(), set()),
    "xvfb-run": ({"-n", "--server-num", "-e", "--error-file", "-f", "--auth-file", "-p", "--xauth-protocol", "-s", "--server-args", "-w", "--wait"},
                 {"-a", "--auto-servernum", "-h", "--help", "-l", "--listen-tcp"}, set()),
    "dbus-run-session": ({"--config-file", "--dbus-daemon"}, {"--help", "--version"}, set()),
    "torsocks": ({"-u", "--user", "-p", "--pass", "-a", "--address", "-P", "--port"}, {"-i", "--isolate", "-d", "--debug", "-q", "--quiet", "-6", "--shell",
                                                                                     "--version", "-h", "--help"}, set()),
    "proxychains": ({"-f"}, {"-q"}, set()),
    "proxychains4": ({"-f"}, {"-q"}, set()),
    "catchsegv": (set(), set(), set()),
    "nocache": (set(), set(), set()),
    "chronic": (set(), {"-e", "-v"}, set()),
    "firejail": (set(), set(), set()),
}
WRAP_OPTS["sem"] = WRAP_OPTS["parallel"]
ENV_SPLIT = re.compile(r"^(?:-[iv0]*S(.*)|(--s[a-z-]*)(=.*)?)$", re.S)  # env -S STRING and its abbreviations: STRING is read as more words of env
NICE_NUMBER = re.compile(r"^-\d+$")  # the old spelling of nice -n 5
WRITERS = {"rm", "rmdir", "touch", "mkdir", "chmod", "chown", "truncate", "tee", "patch", "unlink", "shred",
           "ex", "vi", "vim", "nvim", "ed", "rename", "sqlite3", "setfacl", "mkfifo"}  # the editors and the like write the files they are given
COPIERS = {"cp", "mv", "ln", "install", "rsync", "ditto"}  # the last argument is the destination
TARS = {"tar", "gtar", "bsdtar"}
INPLACE = {"sed", "perl"}  # with -i
GIT_WRITES = {"add", "commit", "apply", "am", "checkout", "switch", "reset", "rm", "mv", "stash", "merge", "rebase",
              "cherry-pick", "revert", "restore", "clean", "tag", "branch", "pull", "fetch", "init", "clone", "worktree",
              "notes", "update-ref", "config", "submodule", "update-index", "gc", "prune", "repack", "pack-refs", "replace", "filter-branch", "commit-tree",
              "write-tree", "mktag", "mktree", "fast-import", "read-tree", "checkout-index", "sparse-checkout", "maintenance", "mergetool",
              "update-server-info", "index-pack"}  # rerere, pack-objects, commit-graph and multi-pack-index write by their arguments: git_mutates
FD_NAME = r"\{[A-Za-z_][A-Za-z0-9_]*(?:\[.*?\])?\}"  # {fd} or {arr[i]} before a redirection operator: bash opens a descriptor and stores its number there; the subscript may hold brackets and a blank
REDIR = re.compile(r"^(?:\d*|&|" + FD_NAME + r")(?:>>|>\||<>|>)(.*)$")  # the target stuck to it or in the next word
GIT_OUTPUT_DIRS = {"format-patch", "archive"}  # whose -o names where they write
GIT_NEW_TREE = {"clone": ("-o", "--origin", "-b", "--branch", "-u", "--upload-pack", "--depth", "--template", "--reference", "--reference-if-able", "--separate-git-dir", "-c", "--config",
                         "-j", "--jobs", "--shallow-since", "--shallow-exclude", "--filter", "--server-option", "--bundle-uri", "--revision", "--ref-format", "--object-format"),
                "init": ("-b", "--initial-branch", "--template", "--separate-git-dir", "--object-format", "--ref-format")}  # git clone and git init: the options that take a value
GIT_NEW_TREE_FLAGS = {"clone": {"-l", "--local", "-s", "--shared", "-q", "--quiet", "-v", "--verbose", "--progress", "-n", "--no-checkout", "--bare", "--mirror", "--tags", "--single-branch",
                                "--recursive", "--recurse-submodules", "--shallow-submodules", "--remote-submodules", "--dissociate", "--sparse", "--also-filter-submodules",
                                "--checkout", "--hardlinks", "--reject-shallow", "-4", "-6", "--ipv4", "--ipv6", "-h", "--help"},
                      "init": {"-q", "--quiet", "--bare", "--shared", "-h", "--help"}}  # and those that take none; --no-NAME takes none, whatever NAME is

SKILL_VERBS = {"new", "import", "seal", "remove", "unlink", "link", "enable", "disable", "accept", "unaccept"}
SCRIPTS = ("qargi", "packs.sh", "discover.py", "cloud.py", "upgrade.sh", "marshal.sh", "feature.sh", "provider.py", "provider.sh",
           "memory.sh", "tierwrite.sh", "tierplan.py", "memplan.py", "packs_link.py", "project_link.py", "gated_answers.py", "project.sh", "packs_audit.py", "marshal_handoff.py", "linker.py", "render.py", "local_run.py", "local.sh", "release.sh", "release_sign.py",
           "agent.sh", "team.sh", "env.py", "env_apply.py", "branch.sh", "changelog.sh", "changelog_numbers.py", "upstream.sh", "backlog.sh", "backlog.py", "campaign.py", "ref.sh", "jsonplan.py",
           "install.sh", "install_record.py", "history.py", "history_write.py", "signoff.py", "suite.sh", "suite_queue.py", "suite_serve.sh", "suite_remote.py", "review.sh", "transfer.py",
           "capability.py", "research.py", "research_fetch.py", "packs_origin.py", "packs_txn.py", "packs_run_draft.py", "checkout_exclude.py", "refusal.py",
           "medium.py", "generator.py", "push_request.sh", "push_request.py", "finish_request.py", "task_check.py")
# The command and the scripts behind the refused verbs.
OWN_ONLY = ("linker.py", "render.py", "env.py", "install.sh", "install_record.py", "history.py", "history_write.py", "signoff.py", "suite.sh", "suite_queue.py", "suite_serve.sh", "suite_remote.py", "medium.py", "generator.py")  # names a project may use too: only the file of the tool is the script (own_script)
SCRIPTS, OWN_ONLY = SCRIPTS + ("artifact.py",), OWN_ONLY + ("artifact.py",)
SCRIPTS = SCRIPTS + ("render_verbs.py", "render_adapter.py")
SCRIPTS = SCRIPTS + ("owned_approval.py",)
# attempts.py changes the runs' lifecycle records (its reading commands stay open: ATTEMPTS_READ), and lib.sh, sourced, gives a shell the functions that
# do
SCRIPTS, OWN_ONLY = SCRIPTS + ("attempts.py", "lib.sh"), OWN_ONLY + ("attempts.py", "lib.sh")
# run_owner.py changes which agent works in which run, and guard.py ties the two for whatever input it is given
SCRIPTS, OWN_ONLY = SCRIPTS + ("run_owner.py", "guard.py"), OWN_ONLY + ("run_owner.py", "guard.py")
# only `approved set` and `approved forget` are refused
SCRIPTS, OWN_ONLY = SCRIPTS + ("suite_env.py",), OWN_ONLY + ("suite_env.py",)
# Refused by name whether the file exists yet or not, here and below.
SCRIPTS, OWN_ONLY = SCRIPTS + ("gate.py", "gate_merge.py"), OWN_ONLY + ("gate.py", "gate_merge.py")
# grant.py verify only reads files; the ledger and the conditions are refused in any use
SCRIPTS, OWN_ONLY = SCRIPTS + ("grant.sh", "grant.py", "grant_ledger.py", "grant_cond.py"), OWN_ONLY + ("grant.sh", "grant.py", "grant_ledger.py", "grant_cond.py")
SCRIPTS = SCRIPTS + ("lead.sh", "lead_state.py")
SCRIPTS, OWN_ONLY = SCRIPTS + ("prefs.py",), OWN_ONLY + ("prefs.py",)
SCRIPTS = SCRIPTS + ("cred.sh",)
ROOT_SCRIPTS = ("install.sh",)  # at the top of the tool, not in its lib directory
# `python3 -m NAME` runs the same file when NAME.py is found in the tool's lib (module_calls). Known limit: a script is recognized by the NAME the
# command gives, so a link of another name is not.
MEMORY_VERBS = ("init", "move", "split", "merge", "copy")                          # qargi memory verbs that change a memory tier
MEMORY_READ = ("tiers", "check", "get", "lint")
PROVIDER_READ = ("", "list", "show", "effective", "require-barrier", "skills-dirs", "of", "layout", "require-skills", "launch", "addenda", "notes", "model", "runtimes", "reads-warning", "reads-ack", "reads-info")  # Reading verbs are listed, here and in the *_READ and *_OPEN tuples below: a verb added later is refused until it is named.
BUILT_VERB_AREAS = {"skill", "tool", "packs", "discover", "project", "local", "cloud", "memory", "review", "capability", "medium", "generator"}  # areas with refused verbs: a verb the shell builds in them is refused
ORIGIN_VERBS = ("update", "set-origin")  # they change a library pack from its origin
GENERATOR_READ = ("", "list", "show", "lint")
MEDIUM_READ = ("", "list", "show", "check", "lint")
CAPABILITY_READ = ("", "list", "show")  # the others record or decide a need
ARTIFACT_READ = ("", "check")  # lib/artifact.py reads no store in a member's run
GATE_READ = ("", "check")
BUILT_VERB_AREAS = BUILT_VERB_AREAS | {"artifact", "grant", "lead", "credential"}
GRANT_READ = ("", "list", "show", "verify")
GRANT_FLAG = "--grant"  # uses a grant in place of the owner's words: refused in any verb, also abbreviated or with a value
ONLINE ="--online"  # lets a verb reach outside hosts: refused in any verb, also abbreviated or with a value
ONLINE_OPEN = {("discover", "search"), ("discover", "show"), ("packs", "outdated")}  # the open verbs that take --online: an unreadable word, or xargs, could bring it
ARCHIVE = "--archive-unmanaged"  # with it packs check plans and moves a checkout's unmanaged files
ENV_LEAD = ("plan", "apply")  # they run a project's commands
MANAGED_VERBS = {("agent", "add"), ("agent", "rename"), ("project", "attach"), ("project", "adopt")}  # under --managed the registry and a project's repository say whose the call is
LEAD_VERBS = {("local", "clean"), ("local", "close"), ("local", "prepare"), ("local", "reassign"), ("local", "verify"), ("agent", "remove"), ("project", "new"), ("project", "remove"), ("review", "apply"), ("review", "done"), ("review", "merge"), ("review", "save"), ("review", "widen"), ("team", "run")}  # `local clean --discard` removes another run with no token
ATTEMPTS_READ = ("check-tmp", "lock-match", "lock-check", "base-sha", "applied", "current", "clean-legacy-report", "clean-product", "product-matches", "verify-product",
                 "clean-check", "clean-check-discard", "clean-pending", "clean-outputs", "legacy-check", "saved-copy", "compare-input", "show", "gate")  # lib/attempts.py READ_COMMANDS
MEMORY_NOTE = "propose it in your report"
MARSHAL_READ = ("status", "check", "handoff")  # with --write handoff makes a file and is refused (skill_verb)
MARSHAL_SIGNING = {"key": "manages the marshal's signing key", "signers": "manages the marshal's allowed signers",
                   "resign": "signs a marshal record with the lead's key"}  # the verbs of the signed records, each with its own reason
MEMBER_MARK = "QARGI_MEMBER_RUN"  # marks a member's environment (marshal_refs.in_member_run): setting or unsetting it is refused
FEATURE_OPEN = ("", "list", "status", "merge", "sync")  # Status, merge and sync still renew the lead's own lease; what keeps a member from that is the member mark and its run directory, not this list.
BACKLOG_OPEN = ("", "list")  # done moves an item out of the backlog file
UPSTREAM_OPEN = ("", "review")  # status fetches into the lead's repository and sync moves a branch
LEAD_BUILTINS = {"export", "declare", "typeset", "readonly", "local", "unset", "env", "read", "printf", "set", "let"}
MARSHAL_NOTE = "the lead changes the marshal; report it in your task output"
KEY_NOTE = "the signing key is the lead's alone; report it in your task output"
KEY_PREFIX = "marshal_"  # the lead's signing key, and everything named like it
KEY_PREFIXES = (KEY_PREFIX, "grantee_")  # and the key of a grant; a member reads neither
KEY_METADATA = {"ls", "stat", "test", "[", "[["}  # these only look at a file's existence and size
KEY_RECURSIVE = {"cp", "rsync", "tar", "grep", "egrep", "fgrep", "rg", "ag", "find", "zip", "7z", "7za", "7zr"}  # a directory named to these is read whole
KEY_LINKERS = {"ln", "mv"}  # a link or a move makes the key reachable by a name the guard has not seen
LINK_FLAGS = re.compile(r"^-[A-Za-z]*[sl][A-Za-z]*$")  # cp -s, -l, -rs: a link instead of a copy
SHELLS = {"sh", "bash", "dash", "zsh", "ksh"}
SHELL_C = re.compile(r"^-[A-Za-z]*c[A-Za-z]*$")
DESTRUCTIVE = {"rm", "rmdir", "shred", "unlink", "mv", "rename"}  # these also remove a directory that holds a protected one
COPY_OVER = {"cp", "install", "rsync", "ditto"}  # over a directory above a protected location a copy can replace that location (copy_places)
EXTRACTORS = {"tar", "unzip", "curl", "wget"}  # write where an option says: any argument that names a protected path
FIND_ACTIONS = {"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprintf", "-fls"}
MAX_COMMAND = 262144  # a longer one cannot be checked in the time the hook has
MAX_NESTED = 40  # the texts of nested substitutions hold each other: the cost grows with the square of the depth
GLOB_DIRS = 4000  # directories looked into, in all, to expand a glob (glob_walk)
GLOB_LINKS = 4000  # links followed, in all, on that walk
GLOB_ENTRIES = 100000  # entries read, in all, on that walk
NAME_MAX = 255  # a longer glob pattern matches no name
HOLD_DIRS = 20000  # directories looked into, in all, by holds_resource
HARDLINK_WALK = 100000  # entries of a source tree read, in all, by copied_over
BUDGET = 5.0  # seconds, counted from file screening or the start of judge(), read in loops (tick): a hook killed at its timeout does not block
MAX_BRACE = 256  # more is refused, not cut: the words past the cut would be unchecked
MAX_BRACE_WORK = 20000  # in all, for one call
_DEADLINE = [None]
_CLOCK = [time.monotonic]  # a test injects a clock it advances itself


class TooSlow(Exception):
    """The checks of one call took longer than BUDGET: the call is refused, as a hook that is killed would let it through."""


class TooManyBraces(TooSlow):
    """A brace expression that stands for more than MAX_BRACE words, or braces that together stand for more than MAX_BRACE_WORK: the call is
    refused."""


class TooManyItems(TooSlow):
    """parallel or xargs -I would build more command lines than MAX_PARALLEL or MAX_XARGS: refused, since the ones past a cut would run unread."""


class TooManyValues(TooSlow):
    """A value built from other variables passes MAX_VALUE_LEN, or a word has more than MAX_BRACE readings."""


class XargsUnjoined(TooSlow):
    """The pieces of an xargs command cut at quoted separators could not be read whole (xargs_joined)."""


class TooNested(TooSlow):
    """Substitutions nested more than MAX_NESTED deep: the texts inside them, each holding the next, cost more than the time a hook has."""


class TooBroad(TooSlow):
    """Expanding a glob would pass GLOB_DIRS, GLOB_LINKS or GLOB_ENTRIES; the text says which."""


class TooDeep(TooSlow):
    """holds_resource would pass HOLD_DIRS, or met a directory it cannot read."""
    def __init__(self, text, unreadable=False):
        super().__init__(text)
        self.unreadable = unreadable


def member_kept_answer(path):
    """Why a member may not set the answer at the dotted PATH, or None."""
    if path == "models.reads_ack" or path.startswith("models.reads_ack."):
        return "qargi project set of %s writes the owner's acknowledgement of a runtime's read exposure (models.reads_ack) and is not available to an agent: a member may never write it, and it has no plan token here (qargi provider accept --reads and qargi provider enable --runtime have)" % path
    if path == "models.runtime_exec" or path.startswith("models.runtime_exec."):
        return "qargi project set of %s changes the program the owner pinned for a runtime's members (models.runtime_exec) and is not available to an agent: a member may never write it, and it has no plan token here (qargi provider accept NAME --surface local --executable PATH and --clear have)" % path
    if path == "models" or path.startswith("models."):
        return "qargi project set of %s changes which runtime the project uses or what counts as its barrier and is not available to an agent (qargi provider enable and qargi provider accept have a plan token)" % path
    if path in EXECUTED_ANSWERS or path.startswith(tuple(a + "." for a in EXECUTED_ANSWERS)):
        return "qargi project set of %s changes a command or an environment the lead later runs, the remote it fetches from or the site it builds (the release answers, test_command, gates, env, upstream, verify.environment, the site answers qargi release site builds from, the render answers: the owner key the render gate trusts and the broker command it runs), where the push requests and their answers go (push_request), the sandbox of the task checks (task_check) or the file that qargi backlog done rewrites (backlog.file) and is not available to an agent: propose the value in your report" % path
    if path == "runs" or path.startswith("runs."):
        return "qargi project set of %s declares which refs verify and clean accept as created by a runtime (runs.owned_refs), a way round the ref check of a run, and is not available to an agent: propose the pattern in your report" % path
    if path == "packs" or path.startswith("packs."):
        return "qargi project set of %s opts the project out of the packs render check (packs.none) and is not available to an agent: propose the value in your report" % path
    if path in IDENTITY_ANSWERS or path.startswith(tuple(a + "." for a in IDENTITY_ANSWERS)):
        return "qargi project set of %s changes whose name the commits qargi review apply puts on a member's work (git.author, review.keep_author), or the scrub command and trailer policy qargi review check runs on a returned series (review.scrub, review.trailer_policy: the command is the lead's, run with its rights; weakening the policy takes a plan token and the owner's words), and is not available to an agent: propose the value in your report" % path
    if PROFILE_RUNTIME_PATH.fullmatch(path):
        return "qargi project set of %s changes which runtime the members of a profile run on (profiles.<name>.runtime: another barrier, another sign-in, another executable) and is not available to an agent: propose the answer in your report" % path
    if ROLE_TOOLS_PATH.fullmatch(path):
        return "qargi project set of %s changes the tools the lead later installs and checks out (roles.<role>.tools: go install, a downloaded binary, a submodule) and is not available to an agent: propose the entry in your report" % path
    if PUSH_ANSWER_PATH.fullmatch(path):
        return "qargi project set of %s changes what is pushed to origin without the owner being asked (lead.push, branches.push_features, branches.push_develop, branches.develop_deploys: a widening takes a plan token and the owner's words) and is not available to an agent: propose the value in your report" % path
    if MANAGED[0] and re.fullmatch(r"repo\.path|worktrees(?:\..*)?", path):
        return "qargi project set of %s changes which sessions are the project's, which a managed hook tells its members by, and is not available to an agent: propose the value in your report" % path
    if TRAILER_BRANCH_PATH.fullmatch(path):
        return "qargi project set of %s changes the long-lived branches, whose commits no finish reads for an attribution line (repo.long_lived: adding one weakens review.trailer_policy, which takes a plan token and the owner's words), and is not available to an agent: propose the value in your report" % path
    return None


def tick():
    if _DEADLINE[0] is not None and _CLOCK[0]() > _DEADLINE[0]:
        raise TooSlow()


SUBST_START = re.compile(r"\$\(|`")


def word_then_subst(word, text):
    """True when, after the first occurrence of word, a command substitution follows in the command."""
    for chunk in re.split(r"[;&|\n]", text):
        m = word.search(chunk)
        if m and SUBST_START.search(chunk, m.end()):
            return True
    return False


GIT_PLACE_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR")  # which repository, tree, index or object store a git command changes
PLACES_EXPORTED = [True]  # off for a read-only member, whose every GIT_ assignment is refused with a reason of its own (ro-env-restricted)
GIT_PLACE_ASSIGN = tuple(n + "=" for n in GIT_PLACE_ENV if n != "GIT_WORK_TREE")  # GIT_WORK_TREE has its own list: trees
GIT_VALUE_OPTS = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env")  # git's global options that take the next word
GIT_PUSHERS = {"push", "send-pack", "http-push", "send-email", "imap-send", "cvsexportcommit", "daemon", "instaweb"}  # send-email and imap-send mail the patches out, cvsexportcommit commits to a CVS checkout, daemon and instaweb serve the repository
GIT_PUSH_PROGRAMS = {"git-push", "git-send-pack", "git-http-push", "git-receive-pack", "git-send-email", "git-imap-send", "git-cvsexportcommit", "git-daemon", "git-instaweb"}  # the programs behind them, run by their own name
# The configuration keys that make git run a program, read another configuration file, or give a command or a remote another name; git reads them
# whatever their case.
GIT_RUNS_CODE = re.compile(r"^(?:alias\..*|include(?:if\..*)?\.path|core\.(?:pager|editor|fsmonitor|hookspath|sshcommand|askpass|gitproxy|alternaterefscommand|worktree)|"
                           r"diff\.external|pager\..*|sequence\.editor|credential\..*|gpg\..*|filter\..*|diff\..*\.(?:command|textconv)|merge\..*\.driver|"
                           r"(?:diff|merge)tool\..*\.cmd|submodule\..*\.update|uploadpack\..*|receivepack\..*|url\..*\.(?:insteadof|pushinsteadof)|"
                           r"remote\..*\.(?:receivepack|uploadpack|vcs|url|pushurl)|protocol\.(?:ext\.)?allow)$", re.I)
GIT_ENV_RUNS_CODE = re.compile(r"^(?:GIT_CONFIG_(?:COUNT|KEY_\d+|VALUE_\d+|PARAMETERS|GLOBAL|SYSTEM)|GIT_EXEC_PATH|GIT_SSH(?:_COMMAND)?|GIT_PROXY_COMMAND|GIT_ASKPASS|GIT_EXTERNAL_DIFF|"
                               r"GIT_PAGER|GIT_EDITOR|GIT_SEQUENCE_EDITOR)$")
GIT_RUNS_ARGS = ("submodule", "bisect")  # with a verb that runs the command after it
# options whose value is a command git runs through the shell
GIT_COMMAND_OPTIONS = {"fetch": ("", ("--upload-pack",)), "pull": ("", ("--upload-pack",)), "clone": ("u", ("--upload-pack",)),
                       "ls-remote": ("u", ("--upload-pack",)), "archive": ("", ("--exec",)), "grep": ("O", ("--open-files-in-pager",))}
GIT_GREP_VALUES = "ABCefm"  # grep's short options that take a value
POSITIONAL = re.compile(r"\$(?:[@*0-9]|\{[@*0-9]+\})")  # what sh -c STRING NAME ARGS... is handed after the string
REMOTE_CHANGES = ("add", "set-url", "remove", "rm", "rename", "set-branches", "set-head")
def remote_operand(w):
    """True for host:path, user@host:path, [::1]:path and rsync://. Not a regular expression: an optional user@ made one quadratic on a long run of
    at signs."""
    head, colon, _ = w.partition(":")
    return w.startswith("rsync://") or bool(colon and head and "/" not in head and not head.isspace() and not re.search(r"\s", head))


def git_global(rest, redirs=False):
    """([(option, value)], k): git's global options and the index in rest of the subcommand (len(rest) when there is none); value is None for an
    option with none. redirs: skip a redirection where an option or the subcommand goes."""
    opts, k = [], 0
    while k < len(rest) and (rest[k].startswith("-") or (redirs and is_redirection(rest[k]))):
        t = rest[k]
        if not t.startswith("-"):
            k += 2 if BARE_REDIR.match(t) else 1
            continue
        if t in GIT_VALUE_OPTS and k + 1 < len(rest):
            opts.append((t, rest[k + 1]))
            k += 2
        else:
            name, eq, val = t.partition("=")
            opts.append((name, val if eq else None))
            k += 1
    return opts, k


BRACE_WORD = re.compile(r"\{[^{}]*(?:,|\.\.)[^{}]*\}")  # {push,x} and {a..c}; {} and {x} stay one word


def brace_words(words):
    """The words past the assignments that bash may expand by a brace expression. They carry no quotes, so a quoted brace counts too (fail closed)."""
    return [w for w in words if BRACE_WORD.search(w) and not assignment(w)]


def builds_word(w):
    """True when a variable or a substitution takes part in the word, so the guard cannot read what it stands for."""
    return "$" in w or "`" in w


def online_word(w):
    """Also with a value (--online=1) or abbreviated (down to --o)."""
    return w == ONLINE or w.startswith(ONLINE + "=") or (len(w) > 2 and w.startswith("--") and ONLINE.startswith(w))


def grant_word(w):
    """Also with a value or abbreviated down to --gr (--graph is another option)."""
    base = w.split("=", 1)[0]
    return base == GRANT_FLAG or (len(base) > 3 and base.startswith("--gr") and GRANT_FLAG.startswith(base))


def archive_word(w):
    """Also with a value, abbreviated down to --a, or any longer --archive... spelling."""
    base = w.split("=", 1)[0]
    return base.startswith("--archive") or (len(base) > 2 and base.startswith("--") and ARCHIVE.startswith(base))


def git_refusal(pre, rest, braces=True):
    """The reason a git command line publishes, reaches out under another name or runs a program a member names, or None. pre: the words before
    git; rest: those after. Only the subcommand counts: `git commit -m push` is no push."""
    for words, redirs in ((without_redirections(rest), False), (rest, True)):
        why = git_words_refusal(pre, words, redirs, braces)
        if why:
            return why
    return None


def git_words_refusal(pre, rest, redirs, braces=True):
    """git_refusal on one reading of the words after git (redirs: see git_global)."""
    opts, k = git_global(rest, redirs)
    sub, args = (rest[k], rest[k + 1:]) if k < len(rest) else ("", [])
    if sub in GIT_PUSHERS:
        return "git %s is not available to an agent" % sub
    if sub == "svn" and "dcommit" in args:
        return "git svn dcommit is not available to an agent"
    if sub == "p4" and "submit" in args:
        return "git p4 submit is not available to an agent"
    nonopt = [t for t in args if not t.startswith("-")]
    if sub == "remote" and nonopt[:1] and nonopt[0] in REMOTE_CHANGES:
        return "changing a git remote is not available to an agent"
    if any(os.path.basename(t) == "xargs" for t in pre):
        why = git_xargs_refusal(pre, rest[:k], sub, args)
        if why:
            return why
    braced = brace_words(rest[:k + 1]) if braces else []
    if braced:
        return ("a git subcommand or global option that a brace expression builds (%s) stands for several words, which could make push the subcommand, and is "
                "not available to an agent; write the words out" % braced[0])
    if builds_word(sub):
        return "a git subcommand that a variable or a substitution builds (%s) could be a push or any other verb and is not available to an agent" % sub
    if sub == "config":
        why = config_refusal(args, any(os.path.basename(t) == "xargs" for t in pre))
        if why:
            return why
    why = git_command_option(sub, args)
    if why:
        return why
    if sub == "clone":
        key = next((k for k in clone_config_keys(args) if GIT_RUNS_CODE.match(k) or builds_word(k)), None)
        if key is not None:
            return ("git clone setting %s sets a git configuration that runs a program or gives a git command another name (an alias can be a push), used by "
                    "the clone itself, and is not available to an agent" % key)
    for name, val in opts:
        key = (val or "").partition("=")[0]
        if (name in ("-c", "--config-env") and GIT_RUNS_CODE.match(key)) or (name == "--exec-path" and val):
            return ("git %s %s sets a git configuration that runs a program or gives a git command another name (an alias can be a push) and is not available to an agent"
                    % (name, val))
    for t in pre:
        m = ASSIGNMENT.match(t)
        if m and GIT_ENV_RUNS_CODE.match(m.group(1)):
            return "git with %s set reads a configuration that runs a program or gives a git command another name (an alias can be a push) and is not available to an agent" % m.group(1)
    return None


def git_command_option(sub, args):
    """The reason the words of git SUB set an option whose value is a command git runs through the shell, written out, in a cluster or abbreviated,
    or None."""
    shorts, longs = GIT_COMMAND_OPTIONS.get(sub, ("", ()))
    for k, t in enumerate(args):
        if t == "--":
            break
        hit = None
        if t.startswith("--") and len(t) > 2:
            name, eq, _ = t.partition("=")
            long = next((o for o in longs + ("--receive-pack",) if name == o or (len(name) > 4 and o.startswith(name))), None)
            if long and (eq or sub != "grep"):
                hit = t
        elif t.startswith("-") and len(t) > 1 and shorts:
            for j, c in enumerate(t[1:], 1):
                if c in shorts and (t[j + 1:] or sub != "grep"):
                    hit = t
                    break
                if sub == "grep" and c in GIT_GREP_VALUES:
                    break
        if hit:
            return ("git %s %s runs a command it names through the shell (the program on the other side of a fetch, of git archive --remote, or the pager "
                    "git grep opens the files in), which could be git push, and is not available to an agent; leave the option out" % (sub, hit))
    return None


def clone_config_keys(args):
    """The keys git clone sets with -c or --config, which it uses for the fetch."""
    keys, k = [], 0
    while k < len(args) and args[k] != "--":
        t, val = args[k], None
        if t.startswith("--") and len(t) > 3:
            name, eq, v = t.partition("=")
            if "--config".startswith(name):
                val = v if eq else (args[k + 1] if k + 1 < len(args) else "")
                k += 0 if eq else 1
        elif t.startswith("-") and not t.startswith("--"):
            for j, c in enumerate(t[1:], 1):
                if c in "objuc":
                    if c == "c":
                        val = t[j + 1:] or (args[k + 1] if k + 1 < len(args) else "")
                    k += 0 if t[j + 1:] else 1
                    break
        if val is not None:
            keys.append(val.partition("=")[0])
        k += 1
    return keys


def git_xargs_refusal(pre, global_words, sub, args):
    """The reason git run through xargs may take its subcommand, or a verb that publishes, from xargs's input, or None."""
    rep = xargs_replace_of(pre + ["git"], len(pre))
    if not sub or rep == "" or (rep and any(rep in w for w in global_words + [sub])):
        return ("git through xargs with no subcommand written out, or with a replacement string (-I, -J, -i, --replace) that may stand in the subcommand or in "
                "git's options before it, takes its subcommand from the input, which could be push, and is not available to an agent; write the subcommand out "
                "on the line, with no replacement string in it or before it")
    nonopt = [t for t in args if not t.startswith("-")]
    if sub == "remote" and (not nonopt or (rep and rep in nonopt[0])):
        return ("git remote through xargs with no verb written out, or with a replacement string in it, takes its verb from the input, which could be add or "
                "set-url (changing a remote), and is not available to an agent; write the verb out on the line (show and get-url only read)")
    if (sub in GIT_STRING_OPTIONS or sub in GIT_RUNS_ARGS) and (rep is None or rep == "" or any(rep in a for a in args)):
        # xargs appends its input after the words, or puts it where the replacement string is
        return ("git %s through xargs with the input appended, or with a replacement string in its words, takes from the input an option or a verb that runs a "
                "command (rebase --exec, difftool --extcmd, filter-branch --*-filter, submodule foreach, bisect run), which could be git push, and is not "
                "available to an agent; write the command out on the line" % sub)
    head = args[:args.index("--")] if "--" in args else args  # xargs's input put after a -- is no option
    if sub in GIT_COMMAND_OPTIONS and (rep is None and "--" not in args or rep == "" or rep and any(rep in a for a in head)):
        return ("git %s through xargs with the input appended (and no -- before it), or with a replacement string in its options, takes from the input an "
                "option that runs a command (--upload-pack, -u, --exec, -O), which could be git push, and is not available to an agent; put -- before the "
                "input, or write the words out" % sub)
    if sub in ("svn", "p4") and (not nonopt or (rep and any(rep in a for a in args))):
        return ("git %s through xargs with no verb written out, or with a replacement string in its words, takes its verb from the input, which could be %s, "
                "and is not available to an agent; write the verb out on the line" % (sub, "dcommit" if sub == "svn" else "submit"))
    return None


CONFIG_VALUE_OPTS = {"--file", "-f", "--blob", "--type", "-t", "--default", "--comment", "--value", "--url"}  # git config options that take the next word
CONFIG_VERBS = {"set", "get", "list", "unset", "rename-section", "remove-section", "edit"}  # git 2.46; a key always has a dot
CONFIG_ANY = {"--edit", "-e", "--rename-section", "edit", "rename-section"}  # can make any key


def config_written(args):
    """The keys `git config ARGS` writes: [] for a read, an unset or a section removed, None when it can make any key."""
    names, opts, skip = [], [], False
    for a in args:
        if skip:
            skip = False
        elif a in CONFIG_VALUE_OPTS:
            skip = True
        elif a.startswith("-"):
            opts.append(a.split("=", 1)[0])
        else:
            names.append(a)
    if names[:1] and names[0] in CONFIG_VERBS:
        verb, names = names[0], names[1:]
        return None if verb in CONFIG_ANY else names[:1] if verb == "set" else []
    if any(o in CONFIG_ANY for o in opts):
        return None
    if any(o in CONFIG_READS or o in ("--unset", "--unset-all", "--remove-section") for o in opts):
        return []
    return names[:1] if len(names) > 1 or any(o in ("--add", "--replace-all") for o in opts) else []


def config_refusal(args, via_xargs):
    """The reason `git config ARGS` writes a key in GIT_RUNS_CODE, one a variable or xargs brings, or any key, or None."""
    keys = config_written(args)
    if keys is None:
        return ("git config --edit and a renamed section can write any key, one that runs a program or gives a git command another name (an alias can be a push) "
                "among them, and are not available to an agent")
    if via_xargs and not any(a.split("=", 1)[0] in CONFIG_READS for a in args):
        return "git config through xargs writes a key the guard cannot read, which could run a program or give a git command another name, and is not available to an agent"
    for key in keys:
        if builds_word(key) or GIT_RUNS_CODE.match(key):
            return ("git config %s sets a git configuration that runs a program, reads another configuration file or gives a git command or a remote another name "
                    "(an alias can be a push) and is not available to an agent" % key)
    return None


def program_blocked(toks, i, depth, braces=True):
    """The reason the program toks[i] publishes or reaches out, or None. braces False: a fragment of the plain cut, which the shell never runs, so
    a brace in it is no expansion."""
    prog = os.path.basename(toks[i])
    rest = toks[i + 1:]
    if depth and POSITIONAL.search(toks[i]):  # sh -c '"$@"' _ git push: the words handed after the string are the command
        return ("a program word that a shell's positional parameters build (%s) in a command line handed to a shell runs the words handed after the string, "
                "which could be git push or a lead's verb, and is not available to an agent; write the command out in the string" % toks[i])
    braced = brace_words(toks[:i + 1]) if braces else []
    if braced:  # the program and its words are the expansion's
        return ("a program word, or a word in front of it, that a brace expression builds (%s) stands for several words, which could be git push, ssh, gh or a "
                "lead's verb, and is not available to an agent; write the words out" % braced[0])
    if prog in ("gh", "ssh", "scp", "sftp"):
        return "%s is not available to an agent" % prog
    if prog in GIT_PUSH_PROGRAMS or prog in ("svn", "git-svn") and "dcommit" in rest or prog in ("git-p4", "git-p4.py") and "submit" in rest:
        return "%s is not available to an agent" % prog
    if prog == "rsync" and any(remote_operand(t) for t in rest if not t.startswith("-")):
        return "rsync to or from another host is not available to an agent"
    if prog == "git":
        why = git_refusal(toks[:i], rest, braces)
        if why:
            return why
    if prog in ASSIGN_BUILTINS and PLACES_EXPORTED[0]:  # every later git command of the shell would change that repository, and the guard reads one at a time
        for name in env_names(toks, i):
            if name in GIT_PLACE_ENV:
                return ("%s exported or declared (%s) names the repository or the tree of every later git command, which the guard reads for each command alone, and is not available to an agent: "
                        "give the place to the command (-C, --git-dir, --work-tree)" % (name, prog))
    inner = shell_string(prog, rest, raw=True) if depth < 3 else None
    for text in as_programs(inner) if inner is not None else ():
        why = blocked(text, depth + 1, braces)
        if why:
            return why
    return None


def blocked(command, depth=0, braces=True):
    """The reason the command line publishes or reaches out (program_blocked of every command of every cut, and of what each hands a shell), or
    None."""
    seen, frags = set(), fragments(command)
    for seg in segments(command):
        tick()
        if seg in seen:
            continue
        seen.add(seg)
        toks, i = parsed(seg)
        whole = braces and seg not in frags
        why = (program_blocked(toks, i, depth, whole) if i < len(toks) else None) or xargs_program_refusal(toks, i)
        if why:
            return why
        for text, readable, _ in handed_strings(seg) + program_strings(command, seg) if depth < 3 else ():  # what an option, a wrapper or a variable hands a shell, and what a program text runs
            for t in with_assigned(text, line_assignments(command)) if readable else ():
                for p in as_programs(t):
                    why = blocked(p, depth + 1, whole)
                    if why:
                        return why
        readings = wrapper_readings(seg) if depth < 3 else []
        if len(readings) > MAX_READINGS:  # a reading past the bound could hold the push
            return ("a command whose wrapper options can be read in more than %d ways (options the guard cannot read, values that read as redirections) "
                    "could run git push, ssh or gh in a reading the guard does not follow and is not available to an agent; write the command with fewer "
                    "of them or in parts" % MAX_READINGS)
        for alt in readings:  # a wrapper's option the guard cannot read may take the next word
            why = blocked(alt, depth + 1, whole)  # also when this one has no program (timeout -s '<' 5 git push)
            if why:
                return why
    for _, ps in passes(command):
        for n, p in enumerate(ps):
            toks, i = parsed(p.text)
            joined = xargs_joined(ps, n, toks, i)
            if joined is not None:  # xargs cut from its replacement or program by a quoted separator: the command read whole as well
                why = blocked(joined, depth)  # the separators inside the quote are gone from the joined text, so the reading ends
                if why:
                    return why
            if depth >= 3:  # a shell fed its program on its standard input or in a file the line writes
                continue
            if i < len(toks) and (os.path.basename(toks[i]) in SHELLS or os.path.basename(toks[i]) in SOURCES):
                for text in program_fed(ps, n, ".")[0] + xargs_replaced(ps, n):
                    for p in as_programs(text):
                        why = blocked(p, depth + 1)
                        if why:
                            return why
    return None


ANSI_ESCAPES = {"a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v", "\\": "\\", "'": "'", '"': '"', "?": "?"}
ANSI_CODE = re.compile(r"x([0-9A-Fa-f]{1,2})|([0-7]{1,3})|u([0-9A-Fa-f]{1,4})|U([0-9A-Fa-f]{1,8})|c(.)", re.S)


def ansi_c(text):
    """text with every $'...' written as the plain single-quoted string it stands for, and $"..." as "...": git $'push' is git push to every check."""
    if "$'" not in text and '$"' not in text:
        return text
    out, quote, k, n = [], "", 0, len(text)
    while k < n:
        c = text[k]
        if quote == "'":
            quote = "" if c == "'" else quote
        elif c == "\\" and k + 1 < n:
            out.append(text[k:k + 2])
            k += 2
            continue
        elif c == "'" and quote == "":
            quote = "'"
        elif c == '"':
            quote = "" if quote else '"'
        elif c == "$" and quote == "" and text[k + 1:k + 2] == '"':
            k += 1
            continue
        elif c == "$" and quote == "" and text[k + 1:k + 2] == "'":
            buf, k = [], k + 2
            while k < n and text[k] != "'":
                k = escape_at(text, k, buf)
            out.append("'" + "".join(buf).replace("'", "'\\''") + "'")
            k += 1
            continue
        out.append(c)
        k += 1
    return "".join(out)


def escape_at(text, k, buf):
    """Appends what text[k] stands for in an ANSI-C string to buf; returns the index after it."""
    n = len(text)
    if text[k] != "\\" or k + 1 >= n:
        buf.append(text[k])
        return k + 1
    m = ANSI_CODE.match(text, k + 1)
    if text[k + 1] in ANSI_ESCAPES:
        buf.append(ANSI_ESCAPES[text[k + 1]])
        return k + 2
    if m and m.group(5) is not None:
        buf.append(chr(ord(m.group(5)) & 31))
        return m.end()
    if m:
        code = int(m.group(1) or m.group(3) or m.group(4) or m.group(2), 16 if m.group(2) is None else 8)
        buf.append(chr(code) if 0 < code < 0x110000 else "")
        return m.end()
    buf.append(text[k:k + 2])
    return k + 2


def escapes_decoded(text):
    """As echo -e, printf and %b decode them."""
    if "\\" not in text:
        return text
    buf, k = [], 0
    while k < len(text):
        k = escape_at(text, k, buf)
    return "".join(buf)


@functools.cache
def split_words(seg):
    """shlex.split, once per text; raises ValueError for an unbalanced quote."""
    return tuple(shlex.split(ansi_c(seg)))


QUOTED_LEAD = re.compile(r"\[[\\'\"$`]|\\[!^]|['\"][!^]")  # a [ whose next character is escaped, quoted or expanded, or an escaped or quoted ^ or !
_QUOTED_LEAD = [False]  # a text of this call holds one: a bracket's leading ^ or ! may be a literal (glob_readings)


def note_quoted_lead(seg):
    r"""The words carry no backslash or quote, so `[\\^a]`, the set of ^ and a for bash, reaches the guard as `[^a]`, its negation. Marks the call,
    and glob_readings then reads such a bracket both ways."""
    if not _QUOTED_LEAD[0] and ("\\" in seg or "'" in seg or '"' in seg or "$" in seg or "`" in seg) and QUOTED_LEAD.search(ansi_c(seg) if "$'" in seg else seg):
        _QUOTED_LEAD[0] = True


def tokens(seg):
    try:
        toks = list(split_words(seg))
    except ValueError:  # an unbalanced quote: the words with the quotes taken off
        toks = re.sub(r"[\\'\"]", "", ansi_c(seg)).split()
    return toks


KEYWORDS = {"if", "then", "elif", "else", "while", "until", "do", "!", "{", "(", "coproc"}  # a command follows them
LEADING_REDIR = re.compile(r"^(?:\d*|&|" + FD_NAME + r")(?:<<<|<<-?|<>|>>|>\||>&?|<&?|&>>?)")
BARE_REDIR = re.compile(r"^(?:\d*|&|" + FD_NAME + r")(?:<<<|<<-?|<>|>>|>\||>&?|<&?|&>>?)$")  # the operator alone: its target is the next word


def wrapper_option(w, t):
    """How many next words the option t of the wrapper w takes (0 or 1), None when the guard does not know the option."""
    values, flags, glued = WRAP_OPTS[w]
    if "<" in t or ">" in t:  # the shell takes the redirection off, a quote would keep it (wrapper_readings)
        return None
    if t == "--" or t in flags or (w == "nice" and NICE_NUMBER.match(t)):
        return 0
    if t.startswith("--"):
        name, eq, _ = t.partition("=")
        if name in values:
            return 0 if eq else 1
        return 0 if name in glued else None
    for j, c in enumerate(t[1:], 1):  # a letter that takes a value ends the cluster
        o = "-" + c
        if o in values:
            return 0 if t[j + 1:] else 1
        if o in glued:
            return 0
        if o not in flags:
            return None
    return 0


def split_string(text):
    r"""The words env -S makes of its string: \\_ is a blank, \\c outside quotes ends it."""
    k, quote = 0, ""
    while k < len(text):
        c = text[k]
        if c == "\\" and not quote and text[k + 1:k + 2] == "c":
            text = text[:k]
            break
        if c == "\\" and (quote != "'" or text[k + 1:k + 2] in ("\\", "'")):
            k += 1  # in single quotes only \\ and \' are escapes
        elif c in "'\"" and quote in ("", c):
            quote = "" if quote else c
        k += 1
    text = text.replace("\\_", " ")
    try:
        return shlex.split(text)
    except ValueError:
        return re.sub(r"[\\'\"]", "", text).split()


def assignment(t):
    """True when the word t sets a variable and is not a program or an option: an = before any slash."""
    return "=" in t.split("/")[0] and not t.startswith("-")


def skip_wrappers(toks):
    """(the index of the program, the indices of the wrapper options the guard cannot read, the indices of the options whose value may be a word
    that reads as a redirection), past assignments, wrappers and their options."""
    i, w, unread, valued, duration, opts = 0, None, [], [], False, True
    while i < len(toks):
        t = toks[i]
        if w and opts and t.startswith("-") and len(t) > 1:
            m = ENV_SPLIT.match(t) if w == "env" else None
            if m and m.group(2) and not "--split-string".startswith(m.group(2)):
                m = None  # no long option of env but --split-string starts with --s
            if m:
                text = (m.group(1) or None) if m.group(2) is None else (m.group(3)[1:] if m.group(3) else None)
                keep, end = [], i + 1
                if text and LEADING_REDIR.match(text):  # the redirection glued to -S is a word of its own, the string is the next
                    keep, text = [text], None
                if text is None:
                    j = past_redirections(toks, i + 1)
                    keep, text, end = keep + toks[i + 1:j], (toks[j] if j < len(toks) else ""), j + 1
                toks[i:end] = keep + split_string(text)
                i += len(keep)
                continue
            n = wrapper_option(w, t)
            if n is None:
                unread.append(i)
            elif n and i + 1 < len(toks) and is_redirection(toks[i + 1]):
                valued.append(i)  # a quoted value that reads as a redirection: the other reading is judged too
            if t == "--" and w == "timeout" and not duration:
                opts = False  # timeout -- 5s PROGRAM: the duration still comes first
            elif t == "--":
                w = None  # the end of the wrapper's options
            i = past_redirections(toks, i + 1) + 1 if n else i + 1
        elif LEADING_REDIR.match(t):
            i += 2 if BARE_REDIR.match(t) else 1
        elif w in WRAP_POSITIONAL and not duration and (w != "chrt" or t.isdigit()):  # chrt's priority is optional and a number
            duration, i = True, i + 1                            # timeout DURATION PROGRAM: the duration is no program (5, 5s, 0.5m); flock FILE, chroot DIR, chrt PRIO, taskset MASK
        elif assignment(t) or os.path.basename(t) in WRAP or t.isdigit() or (t.startswith("-") and i) or t in KEYWORDS:
            if os.path.basename(t) in WRAP and not assignment(t):  # X=/usr/bin/timeout is a variable, not the wrapper
                w, duration, opts = os.path.basename(t), False, True
            i += 1
        else:
            break
    return i, unread, valued


GLUED_SHELL = re.compile(r"^([^<>]+)([<>].*)$", re.S)  # a program word with a redirection glued to it


def parsed(seg):
    """(the words of a segment without what the grammar puts around a command, the index of its program), once per text. The list is shared: not to
    be changed."""
    toks, i, _, _ = _parsed(seg)
    return toks, i


def _parsed(seg):
    """Notes the text (note_quoted_lead) on every call, cached or not."""
    note_quoted_lead(seg)
    return _parsed_text(seg)


@functools.cache
def _parsed_text(seg):
    """parsed() with the two lists of indices of skip_wrappers."""
    toks = list(_cmd_tokens(seg))
    i, unread, valued = skip_wrappers(toks)
    m = GLUED_SHELL.match(toks[i]) if i < len(toks) else None
    if m and (os.path.basename(m.group(1)) in SHELLS or m.group(1) in SOURCES):
        toks[i:i + 1] = [m.group(1), m.group(2)]  # bash<<<TEXT, sh<FILE: the shell reads the glued redirection as a word of its own
    return toks, i, tuple(unread), tuple(valued)


MAX_READINGS = 8  # a segment with more is refused (bash_skill_refusal)


def wrapper_readings(seg):
    """The other commands a segment may run when a wrapper's option the guard cannot read takes the next word as its value."""
    toks, _, unread, valued = _parsed(seg)
    out = []
    if unread:
        u = unread[0]
        m = GLUED_SHELL.match(toks[u])
        if m:
            out.append(rejoin(toks[:u] + [m.group(1), m.group(2)] + toks[u + 1:]))
        else:
            v = past_redirections(toks, u + 1)
            out.append(rejoin(toks[:u] + toks[u + 1:v] + toks[v + 1:]))
    for u in valued:
        k = u + 1
        while k < len(toks) and is_redirection(toks[k]) and len(out) <= MAX_READINGS:
            reading = rejoin(toks[:u] + toks[u + 1:k] + toks[k + 1:])
            if reading not in out:
                out.append(reading)
            k += 2 if BARE_REDIR.match(toks[k]) else 1
    return out[:MAX_READINGS + 1]


def rejoin(words):
    """Words joined into a text that the plain split cuts into the same words again."""
    out = []
    for w in words:
        if not w or re.search(r"[\s'\"\\;|&]", w) or w.startswith("#"):
            w = '"' + w.replace("\\", "\\\\").replace('"', '\\"') + '"'
        out.append(w)
    return " ".join(out)


FD_REDIR_WORD = re.compile("^" + FD_NAME + r"[<>]")


@functools.cache
def _cmd_tokens(seg):
    """The words of a segment without the ( ) of a group, the keywords a command follows and a case pattern."""
    toks = tokens(seg)
    if toks[:1] == ["function"]:                             # function NAME { ...
        toks = toks[2:]
    elif toks[:1] and toks[0].endswith("()"):                # NAME() { ...
        toks = toks[1:]
    if toks:
        toks[0] = toks[0].lstrip("(")
        if not FD_REDIR_WORD.match(toks[0]) and not BRACE_WORD.match(toks[0]):  # {fd}>f is a redirection and {git,push} a brace expression: a { opens a group only as a word of its own
            toks[0] = toks[0].lstrip("{")
        if not toks[0]:
            toks.pop(0)
        j = 0  # the ( of a subshell after such keywords: ! (CMD), then (CMD)
        while j < len(toks) - 1 and (toks[j] in KEYWORDS or toks[j] == "time" or toks[j] == "-p" and j and toks[j - 1] == "time"):
            j += 1
        if j < len(toks) and toks[j].startswith("("):
            toks[j] = toks[j].lstrip("(")
            if not toks[j]:
                toks.pop(j)
    if toks[:1] == ["case"]:                                # case WORD in PATTERN) command
        k = next((k for k, t in enumerate(toks) if k > 1 and t.endswith(")") and "(" not in t), None)
        toks = toks[k + 1:] if k is not None else toks
    elif len(toks) > 1 and toks[0].endswith(")") and "(" not in toks[0]:
        toks.pop(0)
    if toks and toks[-1].endswith(")") and "(" not in toks[-1]:
        toks[-1] = toks[-1].rstrip(")")
        if not toks[-1]:
            toks.pop()
    return tuple(toks)


def unescape_backticks(text):
    """The shell reads a backslash before a backtick, a backslash or a dollar sign there as the plain character."""
    return re.sub(r"\\([`\\$])", r"\1", text)


def substitutions(text, depth=0):
    """The texts inside every substitution of a command line, nested ones too. Quotes are not read: a ) in a quoted string ends a text early, which
    only adds pieces."""
    out, stack, backtick, i, n, opened = [], [], None, 0, len(text), 0
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == "`":
            if backtick is None:
                backtick = i + 1
            else:
                out.append(unescape_backticks(text[backtick:i]))
                backtick = None
        elif backtick is None and c == "(":
            stack.append(i + 1 if text[i - 1:i] in ("$", "<", ">") else None)
            if stack[-1] is not None:
                opened += 1
                if opened > MAX_NESTED:
                    raise TooNested()
        elif backtick is None and c == ")" and stack:
            start = stack.pop()
            if start is not None:
                opened -= 1
                out.append(text[start:i])
        i += 1
    out += [text[start:] for start in stack if start is not None]
    if backtick is not None:
        out.append(unescape_backticks(text[backtick:]))
    if depth < 8:  # a pair of backticks inside a pair is found once it is unescaped
        out += [t for o in list(out) if "`" in o for t in substitutions(o, depth + 1)]
    return out


Piece = collections.namedtuple("Piece", "text top chained piped frag", defaults=(False,))  # top: a plain cd here changes the directory of what follows; chained: it follows an &&; piped: its standard input is the output of the piece before; frag: a fragment of a word, no command of the shell
SEQUENCE = ("", ";")  # separators after which a command runs whatever came before; a newline strips to ""
KEYWORDS_OPEN, KEYWORDS_CLOSE = ("if", "while", "until", "for", "select", "case"), ("fi", "done", "esac")


def subst_cut(text):
    """text with the start of every substitution replaced by `;`, and the position in it of each replaced character: 1 for the start of a command
    of its own, -1 for the backtick that closes a pair."""
    out, marks, last, length, in_backtick = [], [], 0, 0, False
    for m in SUBST.finditer(text):
        out.append(text[last:m.start()])
        length += len(out[-1])
        if m.group() == "`":
            in_backtick = not in_backtick
        marks.append((length, 1 if m.group() != "`" or in_backtick else -1))
        out.append(";")
        length += 1
        last = m.end()
    out.append(text[last:])
    return "".join(out), marks


def quote_after(text, quote):
    """The quote open at the end of text, given the one open at its start."""
    k = 0
    while k < len(text):
        c = text[k]
        if quote == "'":
            quote = "" if c == "'" else quote
        elif c == "\\":
            k += 1
        elif c == "'" and quote == "":
            quote = "'"
        elif c == '"':
            quote = "" if quote else '"'
        k += 1
    return quote


SHELL_CUT_HINT = re.compile(r"['\"\\`#]|\$[({\[]|[<>@!+*?]\(|<<")  # what makes the cut of shell_cut differ from the plain one
WORD_BREAK = " \t\n;&|()<>"  # the characters after which a # starts a comment
SCAN_WORD = re.compile(r"(?:[^\s;&|()<>'\"\\`$@!+*?]|[@!+*?](?!\())+")  # a plain run of word characters, up to an extended glob
EXTGLOB_OPEN = re.compile(r"[@!+*?]\(")                           # an extended glob pattern opens: @( !( +( *( ?(
RESERVED_LEADS = {"if", "then", "elif", "else", "while", "until", "do", "!", "{", "time"}  # a command may follow these words when they stand in command position
UNREAD_LEADS = {"case": "a case statement", "coproc": "a coproc", "function": "a function definition",
                "select": "a select loop"}  # a compound command whose parts the plain cut cannot place, refused in command position
GLUED_RESERVED = {"then", "do", "else", "elif", "fi", "done", "esac", "}", "if", "while", "until", "for", "select", "case", "function", "time", "coproc",
                  "in", "!", "{", "[["}  # every reserved word but ]], refused right after what closes a compound command
GLUE = re.compile(r"[ \t]*")  # what may stand between a closing ) and such a word
KEYWORD_OPEN = re.compile(r"(?:if|then|else|elif|fi|do|done|case|esac|while|until|for|select|function|time|coproc)[({]")  # a reserved word glued to ( or {
TIME_OPTION = re.compile(r"[ \t]+[\\'\"$]*-")  # time followed by an option or --, quoted or not
EMPTY_PARENS = re.compile(r"\([ \t\n]*\)")  # the () of a function definition: an empty subshell is a syntax error
FOR_READ = re.compile(r"[ \t]+(?:\(\(|[A-Za-z_][A-Za-z0-9_]*[ \t]*(?:[;\n]|[ \t\n]*in(?=[ \t\n;]|$)))")  # the for loops the cut reads: for ((, for NAME in, for NAME; and for NAME with a newline
INTERPRETER_NAME = re.compile(r"(?:python|perl|ruby|php|lua|luajit|node|nodejs|deno|bun|tclsh|wish|Rscript|julia|fish|pwsh|guile|osascript)[0-9.]*")
INTERPRETER_CODE = {"python": "c", "perl": "eE", "ruby": "e", "php": "r", "lua": "e", "luajit": "e", "node": "ep", "nodejs": "ep", "fish": "c", "Rscript": "e",
                    "julia": "e", "pwsh": "c", "guile": "c", "osascript": "e", "tclsh": "", "wish": "", "deno": "", "bun": "e"}  # the letters whose value is the program
INTERPRETER_LONG_CODE = {"--eval", "--print", "--command", "--expression"}        # long options whose value is the program (node --eval, pwsh --command)


def heredoc_word(text, k):
    """(the delimiter with its quotes and backslashes taken off, the index past the word)."""
    buf, n = [], len(text)
    while k < n and text[k] not in WORD_BREAK:
        c = text[k]
        if c in "'\"":
            end = text.find(c, k + 1)
            end = n if end < 0 else end
            buf.append(text[k + 1:end])
            k = end + 1
        elif c == "\\":
            buf.append(text[k + 1:k + 2])
            k += 2
        else:
            buf.append(c)
            k += 1
    return "".join(buf), k


def shell_cut(text):
    """The line cut as the shell cuts it: (parts, texts). parts as SEPARATOR.split gives them, texts the inside of each substitution."""
    return shell_scan(text)[:2]


NAME_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_")


def array_open(text, k):
    """True when the ( at text[k] opens the list of an array assignment (NAME= or NAME+=); any other () is a function definition."""
    end = k - 1
    if end < 0 or text[end] != "=":
        return False
    if end and text[end - 1] == "+":
        end -= 1
    start = end
    while start and text[start - 1] in NAME_CHARS:
        start -= 1
    return start < end and not text[start].isdigit() and (not start or text[start - 1] in WORD_BREAK)


def shell_unread(text):
    """The shell construct of text that shell_scan does not model, in a few words, or None: the line is refused for it, wherever it stands."""
    return shell_scan(text)[2]


@functools.lru_cache(maxsize=256)
def shell_scan(text, depth=0, subst=False):
    """(parts, texts, why) of a command line read as bash reads it; why is the first construct the scan does not model, or None. It does not model
    every construct of bash: whatever is listed as unread makes the line refused, and nothing beyond that list is claimed. The member sandbox is
    the boundary."""
    if depth > MAX_NESTED:
        raise TooNested()
    n, texts, whys, level = len(text), [], [], [0]  # level: how many substitutions of this text are open; only the outermost text is kept

    def fail(why):
        if not whys:
            whys.append(why)

    def tock(k):
        if not k % 4096:
            tick()

    def single(k):  # k past an opening ': the index past its closing one, and so for the functions below
        end = text.find("'", k)
        if end < 0:
            fail("a quote left open")
            return n
        return end + 1

    def ansi(k):  # a backslash escapes the next character
        while k < n and text[k] != "'":
            k += 2 if text[k] == "\\" else 1
        if k >= n:
            fail("a quote left open")
            return n
        return k + 1

    def dquoted(k, stop=None):  # with stop, a heredoc body up to stop
        limit = n if stop is None else stop
        while k < limit:
            tock(k)
            c = text[k]
            if c == "\\":
                k += 2
            elif c == '"' and stop is None:
                return k + 1
            elif c == "`":
                k = backticks(k + 1)
            elif c == "$":
                k = dollar(k, True)
            else:
                k += 1
        if stop is None:
            fail("a quote left open")
        return k

    def backticks(k):  # the text between is scanned on its own
        j = k
        while j < n and text[j] != "`":
            j += 2 if text[j] == "\\" else 1
        if j >= n:
            fail("a backtick substitution left open")
            return n
        inner = unescape_backticks(text[k:j])
        if not level[0]:
            texts.append(inner)
        why = shell_scan(inner, depth + 1, True)[2]
        if why:
            fail(why)
        return j + 1

    def arithmetic(k, close):  # k past $(( (( or $[
        start, paren = k, 0
        while k < n:
            tock(k)
            c = text[k]
            if c == "\\":
                k += 2
                continue
            if c == "'":
                k = single(k + 1)
                continue
            if c == '"':
                k = dquoted(k + 1)
                continue
            if c == "`":
                k = backticks(k + 1)
                continue
            if c == "$" and text[k + 1:k + 2] in ("(", "{", "["):
                k = dollar(k, False)
                continue
            if close == "]":
                if c == "[":
                    paren += 1
                elif c == "]":
                    if not paren:
                        break
                    paren -= 1
            elif c == "(":
                paren += 1
            elif c == ")":
                if not paren:
                    if text[k + 1:k + 2] != ")":
                        fail("an arithmetic expansion the guard cannot read")
                    break
                paren -= 1
            k += 1
        else:
            fail("an arithmetic expansion left open")
            return n
        body = text[start:k]
        if "<<" in body or ">>" in body:
            fail("arithmetic with << or >> in it")
        return k + len(close)

    def parameter(k, quoted):
        brace = 0
        while k < n:
            tock(k)
            c = text[k]
            if c == "\\":
                k += 2
            elif c in "'\"":
                if quoted:
                    fail("a quote inside ${...} in a double-quoted string")
                k = single(k + 1) if c == "'" else dquoted(k + 1)
            elif c == "`":
                k = backticks(k + 1)
            elif c == "$":
                k = dollar(k, quoted)
            elif c == "{":
                brace, k = brace + 1, k + 1
            elif c == "}":
                if not brace:
                    return k + 1
                brace, k = brace - 1, k + 1
            else:
                k += 1
        fail("a ${...} left open")
        return n

    def dollar(k, quoted):  # the index past what the $ starts
        nxt = text[k + 1:k + 2]
        if text.startswith("$((", k):
            return arithmetic(k + 3, "))")
        if nxt == "(":
            return substitution(k + 2)
        if nxt == "{":
            return parameter(k + 2, quoted)
        if nxt == "[":
            return arithmetic(k + 2, "]")
        if nxt == "'" and not quoted:
            return ansi(k + 2)
        if nxt == '"' and not quoted:
            return dquoted(k + 2)
        return k + 1

    def substitution(k):  # its text is scanned as commands
        outer = not level[0]
        level[0] += 1
        end = commands(k, True)[0]
        level[0] -= 1
        if outer and text[end - 1:end] == ")" and not (end == n and whys):
            texts.append(text[k:end - 1])  # one left open is refused, and not read again
        return end

    def bodies(k, pending, inside, plain):  # k at the start of the line after a heredoc's line: the index past the bodies
        for word, tabs, quoted, at in pending:
            start, stop = k, None
            while k < n:
                tock(k)
                end = text.find("\n", k)
                end = n if end < 0 else end
                line = text[k:end]
                bare = line.lstrip("\t") if tabs else line
                if bare == word:
                    stop, k = k, min(end + 1, n)
                    break
                if inside and bare.startswith(word) and bare[len(word):].lstrip(" \t").startswith(")"):
                    stop, k = k, k + len(line) - len(bare) + len(word)  # $(cat <<E ... E): bash ends the body with the substitution
                    break
                k = end + 1 if end < n else n
            if stop is None:
                stop = k = n
            if SHELL_CUT_HINT.search(text, start, stop):
                plain[at] = False  # a body the plain cut would read otherwise than a shell
            if not quoted:
                dquoted(start, stop)  # the delimiter is not quoted: the body's substitutions run
        return k

    def commands(k, inside):  # (the index past the commands from k, their parts); inside: up to the ) that closes the substitution
        parts, docs, pending = [], {}, []  # docs: the pieces with a heredoc or here-string, and whether all of their texts are plain
        start, paren, at_word, lead = k, 0, True, True  # at_word: a word starts here; lead: a command may start here
        closer = (None, "")  # the index past the last ), }, ]] or (( )) that may close a compound command, and which
        sub = inside or subst
        while k < n:
            tock(k)
            c = text[k]
            if c == ")" and inside and not paren:
                parts.append(text[start:k])
                heredoc_program(parts, docs)
                return k + 1, parts
            if c in " \t":
                at_word, k = True, k + 1
                continue
            if c == "\\":
                if text[k + 1:k + 2] == "\n":
                    fail("a line continuation")  # bash joins the lines: a word may run on across it
                if text[k + 1:k + 2] in ("<", ">") and text[k + 2:k + 3] in ("|", "&"):
                    fail("an escaped %s right before %s" % (text[k + 1], text[k + 2]))
                at_word = at_word and text[k + 1:k + 2] == "\n"
                k += 2
                continue
            if c == "#" and at_word:
                if sub:
                    fail("a # comment inside a command substitution")
                end = text.find("\n", k)
                k = n if end < 0 else end
                continue
            if c == "'":
                at_word, lead, k = False, False, single(k + 1)
                continue
            if c == '"':
                at_word, lead, k = False, False, dquoted(k + 1)
                continue
            if c == "`":
                at_word, lead, k = False, False, backticks(k + 1)
                continue
            if c == "$":
                at_word, lead, k = False, False, dollar(k, False)
                continue
            if c in "<>" and text[k + 1:k + 2] == "(":
                at_word, lead, k = False, False, substitution(k + 2)
                continue
            if c == "!" and at_word and lead and text[k + 1:k + 2] in ("(", "{", "["):
                fail("a ! glued to a grouping")                  # !(CMD) runs CMD in a subshell where extglob is off: no pattern
            if EXTGLOB_OPEN.match(text, k):
                if EMPTY_PARENS.match(text, k + 1):
                    fail("a function definition")  # a function's name may end in @ + ! * ?, and an empty pattern is none
                end = extglob(k + 2)
                if end is not None:  # @(a|b): one part of the word, its | no separator
                    at_word, lead, k = False, False, end
                    continue
            if c == "(" and at_word and text[k + 1:k + 2] == "(":
                at_word, lead, k = False, False, arithmetic(k + 2, "))")
                closer = (k, "))")
                continue
            if c == "(":
                if EMPTY_PARENS.match(text, k) and not array_open(text, k):
                    fail("a function definition")  # only NAME=() and NAME+=() are an empty array
                paren, at_word, lead, k = paren + 1, True, True, k + 1
                continue
            if c == ")":
                paren, at_word, k = max(0, paren - 1), True, k + 1
                closer = (k, ")")
                continue
            if text.startswith("<<<", k):
                j = k + 3
                while j < n and text[j] in " \t":
                    j += 1
                value = heredoc_word(text, j)[0]
                at = len(parts) // 2
                docs[at] = docs.get(at, True) and not SHELL_CUT_HINT.search(value)
                at_word, k = True, k + 3
                continue
            if text.startswith("<<", k):
                j = k + 2 + (text[k + 2:k + 3] == "-")
                while j < n and text[j] in " \t":
                    j += 1
                word, end = heredoc_word(text, j)
                if word:
                    at = len(parts) // 2
                    pending.append((word, text[k + 2:k + 3] == "-", not re.search(r"['\"\\]", text[j:end]), at))
                    docs[at] = docs.get(at, True)
                at_word, k = False, max(end, k + 2)
                continue
            sep = ""
            if text.startswith(("&&", "||"), k):
                sep = text[k:k + 2]
            elif c in ";\n" or (c == "|" and text[k - 1:k] != ">") or (c == "&" and text[k - 1:k] not in ("<", ">") and text[k + 1:k + 2] not in (">", "&")):
                sep = c
            if sep:
                parts += [text[start:k], sep]
                k += len(sep)
                if sep == "\n" and pending:  # each body runs up to its delimiter line
                    k = bodies(k, pending, inside, docs)
                    pending = []
                start, at_word, lead = k, True, True
                continue
            if c in "<>&|;":
                at_word, k = True, k + 1
                continue
            m = SCAN_WORD.match(text, k)
            word = m.group(0) if m and at_word else ""
            if at_word and KEYWORD_OPEN.match(text, k):
                fail("a reserved word glued to ( or {")
            if word in UNREAD_LEADS and lead:
                fail("%s in command position" % UNREAD_LEADS[word])
            if word == "time" and lead and TIME_OPTION.match(text, m.end()):
                fail("time with an option")
            if word == "for" and lead and not FOR_READ.match(text, m.end()):
                fail("a for loop without in")
            glued = m.group(0) if m else ""  # after (( )) a word glued to its )) is one bash reads
            if glued in GLUED_RESERVED and closer[0] is not None and GLUE.fullmatch(text, closer[0], k):
                fail("a %s right after a closing %s with no separator" % (glued, closer[1]))
            if word in ("}", "]]") or word in ("fi", "done", "esac") and lead:
                closer = (m.end(), word)
            if at_word:
                lead = lead and (word in RESERVED_LEADS or assignment(word))  # a reserved word opens command position only where it stands in one
            at_word = False
            k = m.end() if m else k + 1
        parts.append(text[start:])
        if inside:
            fail("a command substitution left open")
        heredoc_program(parts, docs)
        return n, parts

    def extglob(k):  # the index past its ), or None when there is none on the line
        paren, j = 0, k
        while j < n and text[j] != "\n":
            c = text[j]
            if c == "\\":
                if text[j + 1:j + 2] == "\n":
                    fail("a line continuation")
                j += 2
                continue
            if c in "'\"":
                j = single(j + 1) if c == "'" else dquoted(j + 1)
                continue
            if c == "(":
                paren += 1
            elif c == ")":
                if not paren:
                    return j + 1
                paren -= 1
            j += 1
        return None

    def heredoc_program(parts, docs):  # a heredoc or here-string that a shell or an interpreter of the piece's pipeline reads as its program
        pieces_, seps = parts[0::2], parts[1::2]
        for j in sorted(docs):
            m = j
            while m < len(pieces_):
                what = program_from_input(pieces_[m])
                if what and (not docs[j] or what not in SHELLS and what not in SOURCES):
                    fail("a heredoc or here-string that %s reads as its program" % what if what not in SHELLS and what not in SOURCES else
                         "a heredoc or here-string with a quote, a backslash, a comment or a substitution in it that %s reads as its program" % what)
                    return
                if m < len(seps) and (seps[m] == "|" or seps[m] == "&" and not pieces_[m].strip() and m and seps[m - 1] == "|"):
                    m += 1
                else:
                    break

    _, parts = commands(0, False)
    return tuple(parts), tuple(texts), (whys[0] if whys else None)


def program_from_input(piece):
    """The program of a command that reads its program from its standard input, or from the words xargs brings, or None."""
    toks, i = parsed(piece)
    if i >= len(toks):
        return None
    prog, rest, pre = os.path.basename(toks[i]), toks[i + 1:], toks[:i]
    if prog in SHELLS or prog in SOURCES:
        src = shell_source(prog, rest, pre)
        return prog if src == "stdin" or isinstance(src, tuple) and src[0] == "either" and src[2] else None
    if not INTERPRETER_NAME.fullmatch(prog):
        return None
    how, _ = interpreter_program(prog, without_redirections(rest))
    via_xargs = any(os.path.basename(t) == "xargs" for t in pre)
    return prog if how in ("stdin", "none") or (how == "open" and via_xargs) else None


def interpreter_program(prog, words):
    """Where an interpreter takes its program from: ("code", TEXT), ("open", None) for a program option with no value written after it, ("stdin",
    None), ("script", FILE), or ("none", None): then it is the standard input, or the words xargs appends."""
    lang = re.match(r"[A-Za-z]+", prog).group(0)
    code, takes = INTERPRETER_CODE.get(lang, ""), PROGRAM_OPTS.get(lang, ("", ""))[0]
    k = 0
    while k < len(words):
        t = words[k]
        if t == "-":
            return "stdin", None
        if t == "--":
            return ("script", words[k + 1]) if k + 1 < len(words) else ("stdin", None)
        if t.startswith("--"):
            name, eq, val = t.partition("=")
            if name in INTERPRETER_LONG_CODE:
                return ("code", val) if eq else ("code", words[k + 1]) if k + 1 < len(words) else ("open", None)
            k += 1
            continue
        if t.startswith("-") and len(t) > 1:
            for j, c in enumerate(t[1:], 1):
                if c in code:
                    return ("code", t[j + 1:]) if t[j + 1:] else ("code", words[k + 1]) if k + 1 < len(words) else ("open", None)
                if c in takes:
                    if not t[j + 1:]:
                        k += 1
                    break
            k += 1
            continue
        return "script", t  # the script file: the input is its data
    return "none", None


def pieces(text, whole=False, top=True, cut=False):
    """The pieces of the line (the plain split, whatever the quotes), each with whether a cd in it certainly changes the directory of what follows
    (top). By default the substitutions are cut out; whole leaves them in; cut takes the shell's cut (shell_cut) instead."""
    body, marks = (text, []) if whole or cut else subst_cut(text)
    parts = shell_cut(text)[0] if cut else (NOCLOBBER_SEPARATOR if ">|" in text else SEPARATOR).split(body)
    ends, pos = [], 0  # where each part ends, to find the separator a substitution's `;` is in
    for part in parts:
        pos += len(part)
        ends.append(pos)
    counted, j = {}, 1  # separator index -> [substitutions it starts, backticks it ends]
    for at, kind in marks:
        while ends[j] <= at:
            j += 2
        counted.setdefault(j, [0, 0])[0 if kind > 0 else 1] += 1
    out, depth, quote, heredoc, comment, piped = [], 0, "", False, False, False
    held = ("", False)  # what piece_end says of the piece before
    for k in range(0, len(parts), 2):
        tick()
        piece = parts[k]
        before, after = (parts[k - 1] if k else ""), (parts[k + 1] if k + 1 < len(parts) else "")
        piped = piped or before.strip() == "|"  # `a |& b` and `a |<newline> b` leave an empty piece between the | and the command
        opens, closes = counted.get(k - 1, (0, 0))
        ahead = counted.get(k + 1, (0, 0))[0]  # a substitution starts behind this piece: its command goes on after it
        if "\n" in before:
            comment = False
        depth = max(0, depth + opens - closes)
        top_level = (top and depth == 0 and not quote and not heredoc and not comment and before.strip() in SEQUENCE + ("&&",) and after.strip() not in ("|", "&")
                     and not ahead and not opens and not closes)
        ends = piece_end(piece, held[0])
        if piece.strip():
            out.append(Piece(piece.strip(), top_level, before.strip() == "&&", piped, bool(held[0] or held[1] or ends[0] or ends[1])))
            piped = False
        held = ends
        words = piece.split()
        first = words[0] if words else ""
        depth = max(0, depth + piece.count("(") - piece.count(")") + (first in KEYWORDS_OPEN) - (first in KEYWORDS_CLOSE) + words.count("{") - words.count("}"))
        comment = comment or (not quote and bool(re.search(r"(?:^|\s)#", piece)))
        heredoc = heredoc or bool(re.search(r"<<(?!<)", piece))
        quote = quote_after(piece, quote)
    return tuple(out)


FIND_EXEC = re.compile(r"-(?:exec|execdir|ok|okdir)\s")


@functools.lru_cache(maxsize=64)
def fragments(command):
    """The texts that every cut of the command has only as fragments of a word, which the shell never runs. A check that expands words as the shell
    would (brace_words) skips them."""
    frag, whole = set(), set()
    for _, ps in passes(command):
        for p in ps:
            (frag if p.frag else whole).add(p.text)
    return frozenset(frag - whole)


def find_commands(text):
    """What follows each -exec, -execdir, -ok and -okdir, up to the next one."""
    return [c.strip() for c in re.split(r"(?:^|\s)-(?:exec|execdir|ok|okdir)(?=\s)", text)[1:] if c.strip()]


@functools.lru_cache(maxsize=64)
def passes(command):
    """The cuts of a Bash command line, once per command: [(kind, pieces)], "main" for a cut of the whole line (it starts in the directory of the
    call), "inner" for the text of a substitution cut on its own."""
    out = []
    for form in ((command.replace("\\\n", ""), command) if "\\\n" in command else (command,)):
        tick()
        out.append(("main", pieces(form)))
        if FIND_EXEC.search(form):  # the command after -exec is a command of its own
            extra = [c for p in out[-1][1] for c in find_commands(p.text)]
            if extra:
                out.append(("inner", pieces("\n".join(extra), top=False)))
        if SUBST.search(form):  # and with its substitutions whole: a word a substitution builds stays in the command it belongs to
            out.append(("main", pieces(form, whole=True)))
        if HELD_START.search(form):  # and with each substitution one word: `X=$(echo a) rm ...` runs rm, not `a)`
            for held in dict.fromkeys((subst_held(form), subst_held(form, True))):
                if held != form:
                    out.append(("main", pieces(held, whole=True)))
        for inner in substitutions(form):
            out.append(("inner", pieces(inner, top=False)))
        if SHELL_CUT_HINT.search(form):  # only these make that cut differ from the plain one
            out += [p for p in dict.fromkeys(shell_passes(form, "main", 0)) if p not in out]
    return tuple(out)


def shell_passes(text, kind, depth):
    """[(kind, pieces)] of text cut as the shell cuts it, with the command after each find -exec and the text of each substitution."""
    if depth > MAX_NESTED:
        raise TooNested()
    tick()
    ps = pieces(text, top=kind == "main", cut=True)
    out = [(kind, ps)]
    if FIND_EXEC.search(text):
        extra = [c for p in ps for c in find_commands(p.text)]
        if extra:
            out.append(("inner", pieces("\n".join(extra), top=False, cut=True)))
    for inner in shell_cut(text)[1]:
        out += shell_passes(inner, "inner", depth + 1)
    return out


SUBST_WORD = "`"  # what subst_held puts for a substitution: a lone backtick, which nothing gives a value, so a word it is in is one the guard cannot read


HELD_START = re.compile(r"\$[({\[]|`|[<>]\(|=\(|\w\[")  # a text subst_held may change
SUBSCRIPT_START = re.compile(r"(?:^|[\s;&|(`])[A-Za-z_]\w*\Z")  # the name before the [ of a subscript assigned in a word (NAME[..]=)
ARRAY_START = re.compile(r"(?:^|[\s;&|(`])[A-Za-z_]\w*\+?=\Z")  # the text before the ( of an array assigned in a word
HELD_WORD = re.compile(r"[\s;&|()<>'\"`]")  # what makes a ${..}, $[..] or array word more than one word for the plain split
WORD_CHAR = re.compile(r"\w")


def name_before(pattern, text, i, end):
    """pattern.search of the name that ends at the bracket i, looked for in the 256 characters before it, so that the cost stays bounded."""
    tick()
    lo, s = max(0, i - 256), end
    while s > lo and WORD_CHAR.match(text, s - 1):
        s -= 1
    return pattern.search(text, max(lo, s - 1), i)


def subst_close(text, j, quoted, pair="()", known=None, depth=0):
    """The index of the ) that closes the substitution whose ( is at j, or len(text). pair: the brackets counted. quoted: a bracket in a quoted
    string is text. known: what earlier calls on the same text found."""
    if depth > MAX_NESTED:
        raise TooNested()
    n, opened, count = len(text), [], 0
    if known is not None and j in known:
        return known[j]
    while j < n:
        count += 1
        if not count & 255:
            tick()
        c = text[j]
        if c == "\\":
            j += 2
            continue
        if quoted and c == "'":
            k = text.find("'", j + 1)
            j = n if k < 0 else k + 1
            continue
        if quoted and c == '"':
            j += 1
            while j < n and text[j] != '"':
                count += 1
                if not count & 255:
                    tick()
                if text[j] == "\\":
                    j += 1
                elif text[j] == "$" and text[j + 1:j + 2] == "(":
                    j = subst_close(text, j + 1, True, depth=depth + 1)
                j += 1
            j += 1
            continue
        if c == pair[0] and known is not None and j in known:
            if known[j] >= n:  # never closed: no bracket before it is either
                break
            j = known[j] + 1
            continue
        if c == pair[0]:
            opened.append(j)
        elif c == pair[1] and opened:
            k = opened.pop()
            if known is not None:
                known[k] = j
        if not opened:
            return j
        j += 1
    if known is not None:
        known.update(dict.fromkeys(opened, n))
    return n


def subst_held(text, quoted=False):
    """text with each outermost substitution replaced by SUBST_WORD, one word: the other cuts split one with a blank in it, which hides the program
    after it."""
    out, i, n, closers = [], 0, len(text), {}  # what the scans of the subscripts found (subst_close known)
    while i < n:
        c = text[i]
        if c == "\\":
            out.append(text[i:i + 2])
            i += 2
            continue
        if c == "`":
            j = i + 1
            while j < n and text[j] != "`":
                j += 2 if text[j] == "\\" else 1
            if j >= n:
                out.append(text[i:])
                break
            out.append(SUBST_WORD)
            i = j + 1
            tick()
            continue
        if c in "$<>" and text[i + 1:i + 2] == "(":
            j = subst_close(text, i + 1, quoted)
            if j >= n:
                out.append(text[i:])
                break
            out.append(SUBST_WORD)
            i = j + 1
            tick()
            continue
        if c == "[" and name_before(SUBSCRIPT_START, text, i, i):  # bash reads the subscript with its blanks as one assignment word
            j = subst_close(text, i, quoted, "[]", closers)
            tick()
            if j < n and (text[j + 1:j + 2] == "=" or text[j + 1:j + 3] == "+=") and HELD_WORD.search(text, i, j + 1):
                out.append(SUBST_WORD)
                i = j + 1
                continue
        array = c == "(" and name_before(ARRAY_START, text, i, i - (text[i - 1:i] == "=") - (text[i - 2:i] == "+="))
        if array or (c == "$" and text[i + 1:i + 2] in ("{", "[")):
            k = i if array else i + 1
            j = subst_close(text, k, quoted, "()" if array else text[k] + ("}" if text[k] == "{" else "]"))
            if j >= n:
                out.append(text[i:])
                break
            out.append(SUBST_WORD if HELD_WORD.search(text, i, j + 1) else text[i:j + 1])
            i = j + 1
            tick()
            continue
        out.append(c)
        i += 1
    return "".join(out)


@functools.lru_cache(maxsize=64)
def segments(command):
    """The commands of a Bash command line as texts, in the order of passes()."""
    return tuple(p.text for _, ps in passes(command) for p in ps)


INERT = {"echo", "cat", "tee", "grep", "egrep", "fgrep"}  # they do nothing with their text but print, write or search it (not printf: -v assigns)
INERT_GIT = {"commit", "log", "status", "diff", "show", "add"}  # git subcommands of the same kind
MASK_BAIL = re.compile(r"[\\`\0\r\x0b\x0c]|\$[\[\x27\"({]|[<>]\(")  # not read as data: a backslash, a substitution, $'..', $"..", ${..}, $[..], a control character
MASK_BAIL_STRICT = re.compile(r"[`\0\r\x0b\x0c]|\$[\[\x27\"({]|[<>]\(")  # the same without the backslash, which strict reading judges by where it stands
ESCAPED_IN_QUOTES = re.compile(r"\\[\\\"$`\n]")  # in a double-quoted string a backslash escapes only these (and the closing quote)
FILTERS = {"head", "tail", "wc", "true", "false"}  # they only cut, count or answer: beside inert commands they do not make quoted text a command
HELD = "\x02"  # stands in mask_data for a commit message that a quoted heredoc holds
MESSAGE_OPEN = re.compile(r"\"\$\([ \t\n]*cat[ \t]+<<(-?)[ \t]*(?:'([A-Za-z_][A-Za-z0-9_]*)'|\"([A-Za-z_][A-Za-z0-9_]*)\"|\\([A-Za-z_][A-Za-z0-9_]*))[ \t]*\n")
MESSAGE_CLOSE = re.compile(r"[ \t\n]*\)\"")  # \s would take a no-break space, which is part of a word
MASK_TOKEN = re.compile(r"""'|"|<<<|<<-?|[;|&\n()]|[ \t]+|#|[^'"<;|&\n()# \t]+|.""", re.S)
HEREDOC_WORD = re.compile(r"""[ \t]*(?:'([^'\n]*)'|"([^"\n]*)"|([^\s;&|<>()'"]+))(?=[ \t\n;&|)<>]|$)""")
MASK_SEPARATORS = re.compile(r"[;|&\n]")
REDIRECT_END = re.compile(r"[<>][|&]?$")  # a redirection whose file is the next word
HARMLESS = {"chmod", "mkdir", "ls", "touch", "mv", "cp", "rm", "rmdir", "ln", "pwd", "cd", "true", "false", ":", "test", "[", "wc", "head", "tail", "stat", "date", "sleep",
            "basename", "dirname", "realpath", "readlink", "mktemp", "du", "file", "diff", "cmp"}  # commands that run no file and no program they are given
EXPANDED_LINE = re.compile(r"\$[({\[]|`|\\")  # what the outer shell expands in the body of a heredoc whose delimiter is not quoted
BODY_CUT = re.compile(r"\$\(|[;&|()`\n]")
BODY_WORDS = re.compile(r"[\s,{}]+")  # a brace word ({qargi,x}) is read as its alternatives
ANSI_QUOTED = re.compile(r"\$['\"]")  # words the plain split reads as the string they stand for (ansi_c)
PROSE_WORD = re.compile(r"^[A-Za-z]+[,.:;!?]?$")
BODY_NAMES = frozenset(SCRIPTS) | {"project"}  # a line of a body that starts with one of these is a lead-only verb the receiver could run later
BODY_MARKS = ("QARGI_LEAD", "QARGI_INSTANCE", "QARGI_NESTED", MEMBER_MARK) + KEY_PREFIXES  # and so is one that sets one of the lead's variables or names the signing key
BODY_LEADS = WRAP | SHELLS | {"eval", "source", ".", "if", "then", "do", "else", "elif", "while", "until", "!", "python", "python3", "perl", "ruby", "node", "make", "doas", "coproc"}  # words that put a command after them


def inert_command(words):
    """See mask_data."""
    return bool(words) and (words[0] in INERT or (words[0] == "git" and len(words) > 1 and words[1] in INERT_GIT))  # a quoted word carries \x01: it is no name here


def runs_something(words):
    """True for any command but those of HARMLESS: it could run the file a heredoc wrote in the same line, or change what a later command name
    stands for."""
    return bool(words) and words[0] not in HARMLESS


def starts_lead_verb(line):
    """True when a line of a heredoc body starts a command that the guard refuses, or sets a variable it protects."""
    if ANSI_QUOTED.search(line):
        return True
    text = re.sub(r"[\\'\"]", "", line)
    if any(m in text for m in BODY_MARKS):
        return True
    for seg in BODY_CUT.split(text):
        led, prev = False, ""
        for w in BODY_WORDS.split(seg):
            if os.path.basename(w) in BODY_NAMES and (not prev or led or not PROSE_WORD.match(prev)):
                return True
            led = led or w in BODY_LEADS or "<" in w or ">" in w
            prev = w
    return False


def readable_lines(body, quoted):
    """The lines of a heredoc body that the plain split must still read: a lead-only verb and, with an unquoted delimiter, an expansion or a
    backslash."""
    lines = body.replace("\\\n", "").split("\n")[:-1]
    tick()
    return "".join(ln + "\n" for ln in lines if (not quoted and EXPANDED_LINE.search(ln)) or starts_lead_verb(ln))


def mask_data(command):
    """The command with its data made harmless to the plain split, or the command itself. When every command of the line is inert (INERT,
    INERT_GIT, FILTERS), the separators inside quoted strings are blanked and heredoc bodies cut out. In any other line only the bodies that a
    plain writer receives and does not pipe on are cut, and only while every other command is one of HARMLESS: any other could run the file just
    written. A substitution, a comment, an open quote or a body never closed keeps the plain split."""
    held = held_messages(command)
    if held:  # read the line with a stand-in for each held message
        out = mask_scan(held, True, True)
        if out is not None:
            return out.replace(HELD, '"-"')
    out = mask_scan(command, True)
    return out if out != command or "<<" not in command else mask_scan(command, False)


def held_messages(command):
    """The command with each `"$(cat <<'DELIM' ... DELIM)"` replaced by HELD, or None when it has none: the delimiter is quoted, so the body is
    literal."""
    if HELD in command or "<<" not in command:
        return None
    out, pos, found = [], 0, False
    while True:
        tick()
        m = MESSAGE_OPEN.search(command, pos)
        if not m:
            break
        delim, s = next(g for g in m.groups()[1:] if g is not None), m.end()
        while True:  # the first line that is the delimiter ends the body (<<- strips the tabs in front of it)
            nl = command.find("\n", s)
            line = command[s:len(command) if nl < 0 else nl]
            if (line.lstrip("\t") if m.group(1) else line) == delim:
                break
            if nl < 0:
                return None
            s = nl + 1
        close = MESSAGE_CLOSE.match(command, s + len(line) + 1 if nl >= 0 else len(command))
        if nl < 0 or not close:
            return None
        out += [command[pos:m.start()], HELD]
        pos, found = close.end(), True
    return "".join(out) + command[pos:] if found else None


COMMIT_FLAGS = frozenset({"--all", "--signoff", "--no-verify", "--no-edit", "--amend", "--edit", "--quiet", "--verbose", "--allow-empty", "--allow-empty-message",
                          "--no-status", "--include", "--only", "--reset-author"})  # the long options of git commit that take no argument
COMMIT_SHORT = "asnevqio"  # the short ones, alone or in a cluster that may end in m


def message_words(ws, at):
    """True when the words at the indices at are each the argument of a message option of git commit. A word before them that the shell could
    expand, or an option whose arity is not known, makes it False."""
    if any(re.search(r"[$`*?\[{}~<>\x03]", w) for w in ws[2:max(at)]):
        return False  # the words git gets are not these
    taken, k = set(), 2
    while k < len(ws) and ws[k] != "--":
        w = ws[k]
        if re.fullmatch(r"-[%s]*m|--message" % COMMIT_SHORT, w):
            if k + 1 >= len(ws):
                return False
            if HELD in ws[k + 1]:
                taken.add(k + 1)
            k += 2
        elif "\x01" in w or (w.startswith("-") and not (w in COMMIT_FLAGS or re.fullmatch(r"-[%s]+" % COMMIT_SHORT, w))):
            return False  # an unknown option, or a word that was quoted: "-a" is an option and '--' ends them
        else:
            k += 1
    return taken == set(at) and all(ws[j] == HELD for j in at)


TEXT_BAIL = re.compile(r"[\0\r\x0b\x0c]")  # a control character, read nowhere as text
TEXT_EXPANDS = re.compile(r"`|\$[\[({]")  # what the shell expands in an unquoted word, a double-quoted string or an unquoted heredoc body
TEXT_CUT = re.compile(r"[;|&\n`()]")  # what the plain split cuts a line at, blanked in a quoted string that is data
TEXT_PLACES = ("cd", "pushd", "popd")                        # they change the directory and run nothing


def printf_data(ws):
    """True for printf with a format that is no option and no expansion: printf -v NAME assigns, and a subscript in NAME runs a substitution."""
    if not ws or ws[0] != "printf":
        return False
    args, k = [], 1
    while k < len(ws):
        w = ws[k]
        if BARE_REDIR.match(w):
            k += 2
            continue
        if not LEADING_REDIR.match(w):
            args.append(w)
        k += 1
    if not args or re.search(r"[$\x03<>*?\[\]{}~]", args[0]) or args[0].replace("\x01", "").startswith("-") or args[0] == "":  # a quoted part is \x01: what is left is unquoted
        return False
    return not any(a.replace("\x01", "").startswith("-v") or a.startswith("\x01-") for a in args)


def text_command(ws):
    """True when the command runs nothing of the text it is given and writes nowhere but where its words say (mask_text). Never git, which runs
    hooks, nor an interpreter."""
    return bool(ws) and (ws[0] in INERT or ws[0] in FILTERS or ws[0] in TEXT_PLACES or printf_data(ws))


def mask_text(command):
    """The second reading of a line refused for a lead verb, for that verb only: the text no shell runs is made harmless when text_command allows
    every command of the line. Else the command itself."""
    return mask_scan(command, True, text=True)


def mask_scan(command, strict, held=False, text=False):
    """mask_data's reading of the command, strict (every command is inert: quotes and every body are data) or not (only the bodies an inert command
    receives are cut). held: the command has HELD in it. Any fail returns what the caller gave."""
    fail = None if held else command
    if strict and "<<" in command and "\\" in command:
        return fail  # bash takes the delimiter of <<\D as D, the scan below as \D: where the body ends would differ
    if text:
        if TEXT_BAIL.search(command) or not QUOTED.search(command):
            return command
    elif strict and (MASK_BAIL_STRICT.search(command) or not (held or QUOTED.search(command))):
        return fail if MASK_BAIL_STRICT.search(command) else command
    n, pos, count = len(command), 0, 0
    words, cur, spans, pending, docs = [], [], [], [], []  # docs: the heredocs of the command being read, pending: those of the line, waiting for its newline
    redir = False  # the word being read holds a < or >
    quotes = []  # (start, end) of the quoted strings that hold a separator
    stood = 0  # the stand-ins found as the message of a git commit

    def runs(ws):
        nonlocal stood
        if text:
            return bool(ws) and not text_command(ws)
        if any(HELD in w for w in ws):
            at = [k for k, w in enumerate(ws) if HELD in w]
            if ws[:2] != ["git", "commit"] or not message_words(ws, at):
                return True
            stood += len(at)
        return bool(ws) and not inert_command(ws) and not (strict and ws[0] in FILTERS) and (strict or runs_something(ws))

    def end_word():
        nonlocal redir
        if cur:
            words.append("".join(cur))
            cur.clear()
        redir = False

    while pos < n:
        count += 1
        if not count & 255:
            tick()
        t = MASK_TOKEN.match(command, pos).group()
        end = pos + len(t)
        if t in ("'", '"'):
            j = command.find(t, end)
            if j < 0:
                return fail
            if strict and t == '"' and ESCAPED_IN_QUOTES.search(command, end, j + 1):
                return fail  # it may escape the quote that was taken for the string's end
            if text and ((t == '"' and TEXT_EXPANDS.search(command, end, j)) or command[pos - 1:pos] == "$"):
                return fail  # the shell runs it, or it spells other text
            target = redir or (not cur and bool(words) and bool(REDIRECT_END.search(words[-1])))  # a file a redirection names
            if (TEXT_CUT if text else MASK_SEPARATORS).search(command, end, j):
                if words and words[0] == "tee":
                    return fail  # the plain split reads it, and separator_path_refusal the name
                if strict and not target:
                    quotes.append((end, j))
            cur.append(("\x01\x03" if t == '"' and re.search(r"[$`]", command[end:j]) else "\x01") + ("-" if text and command[end:end + 1] == "-" else ""))  # \x03: a double-quoted string that the shell expands; - after \x01: one that starts with -
            end = j + 1
        elif t == "<<<":
            end_word()
            words.append(t)
        elif t in ("<<", "<<-"):
            end_word()
            if held:
                words.append(t)  # message_words must see it
            m = HEREDOC_WORD.match(command, end)
            if not m or (m.group(3) or "").startswith("#"):
                return fail  # no delimiter, or one bash reads as a comment (`cat <<#E`)
            docs.append((next(g for g in m.groups() if g is not None), t == "<<-", m.group(3) is None))
            end = m.end()
        elif t == "(" or t == ")":
            return fail
        elif t == "#":
            if not cur:
                return fail
            cur.append(t)
        elif t == "&" and (command[pos - 1:pos] in ("<", ">") or command[end:end + 1] == ">"):
            cur.append(t)  # a redirection, not a separator
        elif t == "|" and command[pos - 1:pos] == ">":
            cur.append(t)
        elif t in (";", "|", "&", "\n"):
            end_word()
            inert = inert_command(words)
            if runs(words):
                return fail
            pending += [d + (inert and t != "|",) for d in docs]  # the receiver only prints or writes, and does not pipe the body on
            docs, words = [], []
            if t == "\n" and pending:
                s = end
                for delim, tabs, quoted, receiver in pending:
                    body = s
                    while True:
                        nl = command.find("\n", s)
                        line = command[s:n if nl < 0 else nl]
                        if (line.lstrip("\t") if tabs else line) == delim:
                            break
                        if nl < 0:
                            return fail
                        s = nl + 1
                        count += 1
                        if not count & 255:
                            tick()
                    if text and not quoted and EXPANDED_LINE.search(command, body, s):
                        return fail  # a body the shell expands: a substitution in it runs
                    spans.append((body, s, quoted, receiver))
                    s = n if nl < 0 else nl + 1
                pending = []
                end = s
        elif t[0] in " \t":  # a run of blanks is one token
            end_word()
        else:
            if strict and "\\" in t:
                return fail  # outside a quoted string it escapes the next character, a quote or a separator too
            if text and TEXT_EXPANDS.search(t):
                return fail
            cur.append(t)
            redir = redir or "<" in t or ">" in t
        pos = end
    end_word()
    if pending or docs or runs(words) or stood != command.count(HELD):
        return fail
    if strict:
        cuts = sorted([(a, b, None) for a, b in quotes] + [(a, b, "") for a, b, _, _ in spans], key=lambda c: c[:2])
    else:
        cuts = [(a, b, readable_lines(command[a:b], quoted)) for a, b, quoted, receiver in spans if receiver]
    if not cuts:
        return command
    out, last = [], 0
    for a, b, keep in cuts:
        out.append(command[last:a])
        out.append((TEXT_CUT if text else MASK_SEPARATORS).sub(" ", command[a:b]) if keep is None else keep)
        last = b
    out.append(command[last:])
    text = "".join(out)
    return command if not strict and MASK_BAIL.search(text) else text


UNKNOWN_DIR = "\0unknown"  # stands for a directory the guard cannot name (`cd "$d"`)
MAX_DIRS = 24  # a cd that may or may not happen doubles them
CD_FLAGS = ("-P", "-L", "-e", "-@", "--")
PLAIN_CD = re.compile(r"\s*(?:cd|pushd|popd)(?:\s|$)")


class TooManyDirs(TooSlow):
    """More than MAX_DIRS directories the next command may run in."""


class Assigned(dict):
    """The plain assignments of one command line: name -> the values the line gives it, in any order. Hashed by identity, as an argument of the
    cached checks. loops: names only a `for` sets. names: every name the line assigns, also one whose value it cannot read. sourced: the line
    sources a file, so every name is unknown. reads: every value in plain words, for the read of the signing key. unknown: names of a joined
    line that keep the values of one line and are unknown all the same."""
    __hash__ = object.__hash__
    loops = frozenset()
    names = frozenset()
    sourced = False
    reads = types.MappingProxyType({})
    unknown = frozenset()


def unknown_name(m, assigned):
    """True when the line gives the name of m, a match of VARIABLE, a value that the guard cannot read."""
    if assigned is None:
        return False
    name = m.group(1) or m.group(2)
    return getattr(assigned, "sourced", False) or (name in getattr(assigned, "names", ()) and name not in assigned) or name in getattr(assigned, "unknown", ())


ASSIGN_WORD = re.compile(r"([A-Za-z_]\w*)(\+?)=(.*)\Z", re.S)
VARIABLE = re.compile(r"\$(?:\{(\w+)[^{}]*\}|(\w+))")
ASSIGN_BUILTINS = ("export", "declare", "typeset", "local", "readonly")
NAME_WORD = re.compile(r"[A-Za-z_]\w*\Z")


def set_unread(toks, i):
    """The names the command at toks[i] sets from its input or by name: read, mapfile, readarray, getopts, select, a for with no `in`, printf -v,
    declare -n."""
    prog = os.path.basename(toks[i]) if i < len(toks) else ""
    args = list(toks[i + 1:])
    names = [t for t in args if NAME_WORD.match(t)]
    if prog == "read":
        return names or ["REPLY"]
    if prog in ("mapfile", "readarray"):
        return names + ["MAPFILE"]
    if prog == "getopts":
        return names + ["OPTARG", "OPTIND"]
    if prog == "select":
        return names[:1]
    if prog == "for":
        return args[:1] if args and NAME_WORD.match(args[0]) and (len(args) < 2 or args[1] != "in") else []
    if prog == "printf":
        return [args[k + 1] if t == "-v" else t[2:] for k, t in enumerate(args) if (t == "-v" and k + 1 < len(args)) or (t.startswith("-v") and len(t) > 2)]
    if prog in ASSIGN_BUILTINS and any(t.startswith("-") and "n" in t[1:] for t in args):
        return [m.group(1) for m in map(ASSIGN_WORD.match, args) if m] + names
    return []
MAX_VALUES = 32  # a name with more is unknown from then on
MAX_VALUE_LEN = 16384  # a chain of assignments that each build on the last then costs time in proportion to the line's length


def with_assigned(word, assigned, skip=()):
    """The words that word stands for with each value the line gives its variables; [word] when it names none. Names the line does not assign stay
    as written."""
    if not assigned or "$" not in word:
        return [word]
    out, pos = [""], 0
    for m in VARIABLE.finditer(word):
        vals = assigned.get(m.group(1) or m.group(2))
        if not vals or (m.group(1) or m.group(2)) in skip:
            continue
        out = [o + word[pos:m.start()] + (os.path.expanduser(v) if v.startswith("~") else v) for o in out for v in vals]
        pos = m.end()
        if len(out) > MAX_BRACE:
            raise TooManyValues()
    return [o + word[pos:] for o in out]


@functools.lru_cache(maxsize=64)
def line_assignments(command):
    """The variables a command line sets in plain words, as an Assigned."""
    table, looped, plain, opaque = Assigned(), set(), set(), set()
    reads, crowded = {}, set()  # Assigned.reads, and the names given more than MAX_VALUES values there

    def values(tab, name, plus, value):
        vals = with_assigned(value, tab)
        cur = tab.get(name, ())
        if plus and cur:
            vals = [c + v for c in cur for v in vals]  # the earlier values stay beside the appended ones
        if "$" in value and any(len(v) > MAX_VALUE_LEN for v in vals):  # a literal text is any length; a value built from others grows with each step of a chain
            raise TooManyValues()
        return tuple(dict.fromkeys(cur + tuple(vals)))

    def add(name, plus, value, loop=False):
        (looped if loop else plain).add(name)
        substituted = value.startswith("(") or "$(" in value or "`" in value or "<(" in value or ">(" in value
        if not substituted and name not in crowded:  # for the read of the key: every value in plain words, whatever makes the name unknown for a write
            got = values(reads, name, plus, value)
            if len(got) > MAX_VALUES:
                crowded.add(name)
                reads.pop(name, None)
            else:
                reads[name] = got
        if name in opaque:
            return  # a name that is unresolved stays so
        if substituted:
            opaque.add(name)  # the cut without its substitutions reads `d=$(cmd)` as `d=`: a value the guard cannot know, not an empty one
            table.pop(name, None)
            return
        merged = values(table, name, plus, value)
        if len(merged) > MAX_VALUES:
            opaque.add(name)
            table.pop(name, None)
            return
        table[name] = merged

    for _kind, ps in passes(command):
        for piece in ps:
            tick()
            toks, i = parsed(piece.text)
            prog = os.path.basename(toks[i]) if i < len(toks) else ""
            for t in list(toks[:i]) + (toks[i + 1:] if prog in ASSIGN_BUILTINS else []):
                m = ASSIGN_WORD.match(t)
                if m:
                    add(m.group(1), bool(m.group(2)), m.group(3))
            if prog == "for" and len(toks) > i + 2 and toks[i + 2] == "in" and re.fullmatch(r"[A-Za-z_]\w*", toks[i + 1]):
                for t in toks[i + 3:]:
                    add(toks[i + 1], False, t, True)
            if prog in SOURCES:
                table.sourced = True  # . FILE may set any name
            for name in set_unread(toks, i):
                plain.add(name)
                opaque.add(name)
                table.pop(name, None)  # unknown for a write and a cd; its values stay in reads for the key
    for name in opaque:  # a name any assignment gives an unreadable value stays unresolved
        table.pop(name, None)
    table.loops = frozenset(looped - plain)
    table.names = frozenset(looped | plain)
    table.reads = types.MappingProxyType(reads)
    return table


def join_assignments(outer, inner):
    """The assignments of an outer line and of the text it hands to a shell. A name either makes unknown is unknown in both."""
    if not outer and not getattr(outer, "names", None) and not getattr(outer, "sourced", False):
        return inner
    if not inner and not getattr(inner, "names", None) and not getattr(inner, "sourced", False):
        return outer
    both, many, reads, crowded, unknown = Assigned(), set(), {}, set(), set()
    for t in (outer, inner):
        for k, v in t.items():
            both[k] = tuple(dict.fromkeys(both.get(k, ()) + v))
            if len(both[k]) > MAX_VALUES:
                many.add(k)  # more values than the cap: the name is unknown
        unknown |= {k for k in getattr(t, "names", ()) if k not in t} | getattr(t, "unknown", frozenset())  # unknown on either line, whatever the other gives it
        for k, v in getattr(t, "reads", {}).items():
            reads[k] = tuple(dict.fromkeys(reads.get(k, ()) + v))
            if len(reads[k]) > MAX_VALUES:
                crowded.add(k)
    for k in many:
        both.pop(k, None)
    for k in crowded:
        del reads[k]
    both.names = getattr(outer, "names", frozenset()) | getattr(inner, "names", frozenset())
    both.sourced = getattr(outer, "sourced", False) or getattr(inner, "sourced", False)
    both.reads = types.MappingProxyType(reads)
    both.unknown = frozenset(k for k in unknown if k in both)
    return both


def moved(dirs, args, certain, visited, cdpath=False, assigned=None):
    """The directories the shell may be in after `cd ARGS` from any of dirs. Unless the cd is certain, the old ones stay among them."""
    ops = [t for t in args if t not in CD_FLAGS]
    if ops == ["-"]:
        return list(dict.fromkeys(dirs + visited))
    target = ops[0] if ops else "~"
    targets = with_assigned(target, assigned, assigned.loops if assigned else ())
    unknown = (any(UNKNOWN.search(expand_path(t)) for t in targets) or cdpath or targets != [target]  # a value the line gave is a guess: read, printf -v, declare -n or word splitting can change it
               or any(operated(m) for m in VARIABLE.finditer(target))  # not the value of X, whatever the environment gives it
               or any(unknown_name(m, assigned) for m in VARIABLE.finditer(target)))  # a value the line gives it that the guard cannot read, not the environment's
    certain = certain and len(ops) <= 1 and not target.startswith("-") and not unknown and len(targets) == 1
    new = [UNKNOWN_DIR] if unknown else []  # relative writes are refused there (unknown_dir_refusal)
    for d in dirs:
        tick()
        for target in targets:
            if d == UNKNOWN_DIR:
                r = resolve("/", target) if target.startswith(("/", "~")) else None
                new += [r] if r and certain else [d] + ([r] if r else [])
                continue
            r = resolve(d, target)
            new += [r] if certain and os.path.isdir(r) else [d, r]
    new = list(dict.fromkeys(new))
    if len(new) > MAX_DIRS:
        raise TooManyDirs()
    return new


def env_chdir(toks, i):
    """The directory env -C or --chdir names among the words before the program, else None."""
    env = False
    for k in range(min(i, len(toks))):
        t = toks[k]
        if os.path.basename(t) == "env":
            env = True
        elif env and t in ("-C", "--chdir") and k + 1 < len(toks):
            return toks[k + 1]
        elif env and t.startswith("--chdir="):
            return t.split("=", 1)[1]
    return None


def walk(command, here, assigned=None):
    """Every piece of every cut with the directories the shell may be in when it runs it: (n, ps, text, dirs); ps: the pieces of the cut, n the
    place of this one. Only a plain `cd` at the top level changes them for what follows."""
    start = list(dict.fromkeys([here] if isinstance(here, str) else here))
    visited = list(start)
    assigned = line_assignments(command) if assigned is None else assigned
    cdpath = "CDPATH" in command or bool(os.environ.get("CDPATH"))  # a CDPATH can send any cd to another directory than the one it names
    for kind, ps in passes(command):
        dirs = list(start) if kind == "main" else list(visited)
        if len(dirs) > MAX_DIRS:
            raise TooManyDirs()
        stack, ran = [], False  # the piece before was a cd that is certain
        for n, piece in enumerate(ps):
            tick()
            toks, i = parsed(piece.text)
            chdir = env_chdir(toks, i)
            yield n, ps, piece.text, (moved(dirs, [chdir], False, visited, cdpath, assigned) if chdir else dirs)  # env -C DIR PROGRAM runs PROGRAM in DIR, once
            prog = os.path.basename(toks[i]) if i < len(toks) else ""
            if prog not in ("cd", "pushd", "popd"):
                ran = False
                continue
            certain, rest = piece.top and bool(PLAIN_CD.match(piece.text)) and (ran or not piece.chained), toks[i + 1:]  # after &&, only when everything before it in the chain is such a cd
            ran = certain
            if prog == "cd":
                dirs = moved(dirs, rest, certain, visited, cdpath, assigned)
            elif prog == "pushd":
                named = [t for t in rest if not t.startswith(("-", "+"))]
                if named and "-n" not in rest:
                    stack.append(dirs)
                    dirs = moved(dirs, named[:1], certain, visited, cdpath, assigned)
                elif not named:
                    dirs = list(dict.fromkeys(dirs + visited))
            elif stack and "-n" not in rest:
                popped = stack.pop()
                dirs = popped if certain else list(dict.fromkeys(dirs + popped))
            visited += [d for d in dirs if d not in visited]


@functools.cache  # the files do not change while one command is judged; so for every such cache below
def run_like(p):
    """True when the directory p holds the record of a run: ability and refs.before, or clone and out beside any other file of it (so a run whose
    two files were moved away is still one)."""
    if os.path.lexists(os.path.join(p, "ability")) and os.path.lexists(os.path.join(p, "refs.before")):
        return True
    return os.path.isdir(os.path.join(p, "clone")) and os.path.isdir(os.path.join(p, "out")) and any(os.path.lexists(os.path.join(p, m)) for m in RUN_CONTROL)


@functools.cache
def in_a_clone(p):
    """A clone may hold a docs/ability of its own: that is no run."""
    q = os.path.dirname(p)
    while q != os.path.dirname(q):
        if os.path.basename(q) == "clone" and run_like(os.path.dirname(q)):
            return True
        q = os.path.dirname(q)
    return False


def is_run(p):
    """True when the directory p is a run directory: it holds the record (run_like) and does not lie inside the clone of another run."""
    return run_like(p) and not in_a_clone(p)


@functools.cache
def run_dir(path):
    """The nearest directory at or above path that `qargi local prepare` made."""
    p = os.path.realpath(path) if path else ""
    while p and p != os.path.dirname(p):
        if is_run(p):
            return p
        p = os.path.dirname(p)
    return None


def read_class(argv):
    """"" (none) or "read-only"; anything else is an error the caller refuses."""
    if "--class" not in argv:
        return ""
    k = argv.index("--class")
    return argv[k + 1] if k + 1 < len(argv) else None


def read_provider(argv):
    """None when it names none, "" when the name is missing."""
    if "--provider" not in argv:
        return None
    k = argv.index("--provider")
    return argv[k + 1] if k + 1 < len(argv) else ""


CLASS = ""
CLASSES = ("", "read-only")


def is_review(run):
    """True when the hook's class or the run directory says read-only. Under the class of the hook the run is not asked: moving its files away does
    not switch the class off."""
    return CLASS == "read-only" or bool(run) and (ability_of(run) == "review" or run_class(run) == "read-only")


GUARD_NEXT = {  # the families of refusal lib/refusals.json names (class guard): the code and the step the member takes instead
    "ro-write-outside": "write the report in OUT; to test patches make a copy in TMP and work there",
    "ro-second-tree": "clone into TMP with git -C TMP clone CLONE x, then work in TMP/x",
    "ro-env-restricted": "pass the path as an argument instead of assigning the variable",
    "member-push": "return patches in OUT; the lead takes them in",
    "member-lead-verb": "report what you need in your task output; the lead, or the owner for a skill, runs the verb",
    "member-run-record": "write your outputs in OUT and report; the lead's registry records the run",
    "member-box-envelope": "write the command between the BOX: line of your CARD and a last line QARGI_BOX",
    "member-box-run": "name your own run in the envelope, as the RUN of your task block gives it, and work in its clone, OUT and TMP",
    "member-box-path": "name a path in the clone, OUT or TMP of your run, or read it with a shell command in the envelope",
    "member-run-owner": "work in your own run only, the RUN of your task block, or stop and report it: when you were sent into a second run, the lead starts a new agent for that one (a reassign does not help); when another agent holds your run, the lead frees it with qargi local reassign RUN",
    "member-run-owner-record": "report it in your task output; the lead looks at the file the text names, and starts a new agent for the run after qargi local reassign RUN",
    "member-agent-id": "report it in your task output; the administrator corrects the managed hook or the runtime's definition, a client too old to name the agent in the hook's input is updated, and a member is started as an agent of a session, not as the session itself",
    "member-managed": "report it in your task output; the lead dispatches a member that qargi agent list names, from a session started in the repository of its project",
    "member-managed-shared": "report it in your task output; the lead starts the session in a worktree that qargi makes for the project (qargi feature start NAME --project P --worktree), or gives each project a checkout of its own (qargi project set P repo.path DIR)",
    "member-managed-record": "report it in your task output; the lead repairs the record the text names (a role: qargi role check; a member: qargi agent add NAME --project P --roles R)",
    "member-managed-hook": "report it in your task output; the administrator corrects the managed hook or the runtime's definition (qargi doctor, row managed-hooks)",
    "member-managed-variable": "write the value out, or set the variable in the same command, on a path that surely runs, before its first use (after a read from a file, which may fail, write || exit); put a test or a print of it in a call of its own; text that only holds a $NAME goes to a file with your file tool",
    "member-hook-stale": "report it in your task output; the lead refreshes the member (qargi agent refresh NAME --project P)",
}


class Coded(str):
    """A refusal that belongs to a family of GUARD_NEXT: the sentence as it always was, and its code."""
    code = None


def coded(reason, code):
    """A refusal that carries advice of its own (MarshalReason) keeps its kind."""
    out = type(reason)(reason) if isinstance(reason, MarshalReason) else Coded(reason)
    out.code = code
    return out


def framed(why, text):
    """`[CODE] ` before the sentence and a `next:` line after it; a refusal without a code as it is."""
    code = getattr(why, "code", None)
    return text if code is None else "[%s] %s\n  next: %s" % (code, text, GUARD_NEXT[code])


def with_code(code, text):
    """A whole refusal of the family code, framed as framed() frames one."""
    return framed(coded(text, code), text)


NO_RUN = ("under the read-only class nothing is written or changed here: no run directory (the place of OUT and of the clone) is found from this directory, "
          "so no write can be shown to be the report; run from the clone")


RUN_CONTROL = ("ability", "class", "profile", "refs.before", "refs.after", "refs.diff", "refs.accepted", "verified", "started", "tmpdir", "applied", "repo.path", "repo.url", "cred.path", "git", "dispatch.json", "task.md", "refs.before.new")
RECORD_STAGING = tuple(s for n in RUN_CONTROL for s in ("." + n + ".pub.", n + ".tmp."))  # the starts of the names file_rewrite (lib/lib.sh) stages a record file under before renaming it over the file


def record_name(name):
    """True for a file of a run's record or a name the lead stages one under: what a member writes there, the lead publishes as the record."""
    return name in RUN_CONTROL or name.startswith(RECORD_STAGING)


MKTEMP_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789")  # the characters mktemp puts for the X of a template
MKTEMP_LEAST = 3                                                    # the fewest X a template of mktemp has


def glob_staged(pattern, starts, lead=False):
    """The first of starts such that the glob pattern matches a name made of it and at least MKTEMP_LEAST characters of mktemp, else None."""
    seen = {}
    for reading, bash in glob_readings(pattern, lead):
        tick()
        toks = []  # "*", a character (a piece of text), or the compiled expression of one character
        for kind, value in glob_parts(reading, bash):
            if kind == "text":
                toks += value
            elif kind == "*":
                toks.append(None)
            else:
                toks.append(re.compile(value, re.S))
        takes = [False] * (len(toks) + 1)  # takes[s]: the pieces from s on match such a name
        alnum, ones, star = True, 0, False
        for s in range(len(toks) - 1, -1, -1):
            t = toks[s]
            if t is None:
                star = True
            elif isinstance(t, str):
                alnum = alnum and t in MKTEMP_CHARS
            else:
                if t.pattern not in seen:
                    seen[t.pattern] = any(t.fullmatch(ch) for ch in MKTEMP_CHARS)
                alnum = alnum and seen[t.pattern]
            ones += t is not None
            takes[s] = alnum and (star or ones >= MKTEMP_LEAST)

        def closed(states):
            out = set(states)
            for s in states:
                while s < len(toks) and toks[s] is None:
                    s += 1
                    out.add(s)
            return out

        def step(s, ch):
            t = toks[s]
            return t == ch if isinstance(t, str) else t.fullmatch(ch) is not None
        for start in starts:
            states = closed({0})
            for ch in start:
                states = closed({s for s in states if s < len(toks) and toks[s] is None} | {s + 1 for s in states if s < len(toks) and toks[s] is not None and step(s, ch)})
                if not states:
                    break
            if any(s < len(toks) and takes[s] for s in states):
                return start
    return None


def staged_hit(base):
    """The staged record name that the word base, a glob or a name, could be, else None."""
    return _staged_hit(base, _QUOTED_LEAD[0])


@functools.lru_cache(maxsize=1024)
def _staged_hit(base, lead):
    if not has_glob(base):
        return next((st + "*" for st in RECORD_STAGING if base.startswith(st)), None)
    st = glob_staged(base, RECORD_STAGING, lead)
    return st and st + "*"


def control_refusal(full):
    """The reason a write to a run directory's own record (RUN_CONTROL, or a staged name of it) is refused, or None."""
    if record_name(os.path.basename(full)) and run_dir(os.path.dirname(full)) == os.path.dirname(full):
        return coded("%s is the run's own record (the coordinator wrote it); a member does not change it" % full, "member-run-record")
    return None


def run_dir_refusal(full):
    """The reason a write to the real path full is a write to the run directory itself, or None. A copy, an extraction or a move over the directory
    names no file: the files are made under the names they have."""
    run = run_dir(full if os.path.isdir(full) else os.path.dirname(full))
    if run and full == run:
        return coded("%s is the run directory: a copy, an extraction, a link or a move into it can make any file of the run's record; name the files in out/ or the clone" % full, "member-run-record")
    return None


def registry_records():
    """In registry order, latest last."""
    for st in sorted(state_dirs()):
        try:
            with open(os.path.join(st, REGISTRY), encoding="utf-8", errors="replace") as f:
                for n, line in enumerate(f):
                    if not n % 256:
                        tick()
                    try:
                        e = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(e, dict) and isinstance(e.get("run"), str):
                        yield e
        except OSError:
            pass


_FILE_RUNS = [None]  # one validated snapshot through the file call's sandbox and ordinary rules


def registry_rows():
    if _FILE_RUNS[0] is not None:
        yield from _FILE_RUNS[0].items()
        return
    for row in registry_records():
        yield os.path.realpath(row["run"]), row


def registered_tmp(row):
    tmp = row.get("tmpdir")
    return os.path.realpath(tmp) if isinstance(tmp, str) and os.path.isabs(tmp) else None


def registered_tmps():
    for run, row in registry_rows():
        if _FILE_RUNS[0] is not None and "cleaned" in row:
            continue
        if tmp := registered_tmp(row):
            yield run, tmp


@functools.cache
def run_tmps(run):
    """The TMP of a run: the one the lead's registry names (the run's own tmpdir file is not read: a member can write it), and run/tmp."""
    real = os.path.realpath(run)
    return (os.path.join(real, "tmp"),) + tuple(t for r, t in registered_tmps() if r == real)


@functools.cache
def tmp_run(full):
    """The run whose TMP the real path full lies in, by the lead's registry, or None. TMP lies away from the run directory, so a call made in no
    run is matched to its run by the path it writes."""
    mark = os.environ.get(MEMBER_MARK)
    mine = os.path.realpath(mark) if mark else None
    for r, t in registered_tmps():
        if inside(full, t) and is_run(r) and (mine is None or r == mine):
            return r
    return None


def member_space(full, run):
    """True when the real path full is in OUT or TMP of the run: all that a member of the read-only class writes."""
    return inside(full, os.path.join(os.path.realpath(run), "out")) or any(inside(full, t) for t in run_tmps(run))


def run_refusal(full, here):
    """The reason a command that removes or moves the path full takes the run directory away, with the record in it, or None."""
    run = run_dir(here)
    if run and inside(run, full):
        return coded("%s is the run directory (or holds it): its record and its clone are not for a member to remove or move" % full, "member-run-record")
    return None


class Unreadable(Exception):
    """A file the guard decides on exists and cannot be read: the call is refused, not judged as if the file said nothing."""


def run_file(run, name):
    """Empty when there is none (an old run counts as a write run); Unreadable when the file is there and cannot be read, which must not pass for
    'not read-only'."""
    path = os.path.join(run, name)
    try:
        with open(path) as f:
            return f.read().strip()
    except (FileNotFoundError, NotADirectoryError):
        return ""
    except OSError as e:
        raise Unreadable("the %s file of the run %s cannot be read (%s), so the guard cannot tell whether the run is read-only; refusing the call until the run directory is fixed"
                         % (name, run, e.strerror or type(e).__name__)) from e


@functools.cache
def run_class(run):
    return run_file(run, "class")


@functools.cache
def ability_of(run):
    return run_file(run, "ability")


def inside(path, base):
    return path == base or path.startswith(base.rstrip(os.sep) + os.sep)


_OUT = [None]  # the run's out directory, for a command that uses $OUT and nothing in it could set it
SETTERS = re.compile(r"\b(?:eval|declare|typeset|readonly|export|local|read|mapfile|readarray|getopts|let|source|env|set|printf\s+-v)\b|\$\{!|(?:^|[\s;&|(])\.\s|"
                     r"\b(?:sh|bash|zsh|dash|ksh)\b")  # what can set a variable by a name the text does not show


def out_dir(call):
    """The out directory of the run when the command writes through $OUT, the hook's environment has no OUT and nothing in the command could give
    it a value, else None."""
    c = call.command or ""
    if call.kind != "shell" or "OUT" in os.environ or "OUT" not in c:
        return None
    if re.search(r"(?<![A-Za-z0-9_])OUT(?![A-Za-z0-9_])", re.sub(r"\$\{OUT\}|\$OUT(?![A-Za-z0-9_])", "", c)) or SETTERS.search(c):
        return None
    run = run_dir(call.cwd)
    return os.path.join(run, "out") if run else None


# A value that comes from the host (the home directory, a variable) is a name, not a pattern: key_named puts these private characters for its pattern
# characters, and globform or unmask puts them back.
MASKED = "\ue000\ue001\ue002"
MASK = str.maketrans("*?[", MASKED)
UNMASK = str.maketrans(MASKED, "*?[")
GLOBFORM = {ord(m): "[" + c + "]" for m, c in zip(MASKED, "*?[")}
ESCAPED = {ord(c): "[" + c + "]" for c in "*?["}


def unmask(s):
    """s with the characters that stood for the pattern characters of a value put back as they were."""
    return s.translate(UNMASK) if s and any(m in s for m in MASKED) else s


def globform(s):
    """s as a pattern in which the pattern characters of a value only stand for themselves."""
    return s.translate(GLOBFORM) if s and any(m in s for m in MASKED) else s


def as_written(s):
    return s


def private_views(word):
    """How a caller reads the private characters back, as pairs of (a path, a pattern): as the pattern characters they stood for and, when the word
    or a value holds one of them itself, also as written."""
    views = ((unmask, globform),)
    return views + ((as_written, as_written),) if any(m in expand_path(word) for m in MASKED) else views


def expand_path(p, literal=False):
    """p with ~ and the environment's variables expanded; ${NAME<anything>} as the value of NAME, whatever the operator says. Not PWD and OLDPWD,
    which the shell sets. literal: the pattern characters of a value are masked (MASKED)."""
    def value(m):
        name, rest = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), "")
        if name in ("PWD", "OLDPWD"):
            return m.group(0)
        got = os.environ.get(name)
        if got is None and name == "OUT" and not rest and _OUT[0]:
            got = _OUT[0]
        return m.group(0) if got is None else (got.translate(form) if form else got)
    form = (ESCAPED if any(m in expand_path(p) for m in MASKED) else MASK) if literal else None
    q = os.path.expanduser(p)
    if form and q != p and p.startswith("~"):  # the home directory is a value too
        lead = p.split("/", 1)[0]
        q = os.path.expanduser(lead).translate(form) + p[len(lead):]
    return re.sub(r"\$(?:\{(\w+)([^{}]*)\}|(\w+))", value, q)


@functools.cache
def real_dir(d):
    """os.path.realpath(d), but a path of plain names is walked one name at a time and taken as written from the first name that is not there: a
    long path would cost a stat for each."""
    if not d.startswith("/") or "//" in d or "/./" in d or "/../" in d or d.endswith(("/", "/.", "/..")):  # an empty, . or .. component
        return os.path.realpath(d)
    got, pos = "", 0
    while pos < len(d):
        tick()
        end = d.find("/", pos + 1)
        end = len(d) if end < 0 else end
        full = got + d[pos:end]
        try:
            link = stat.S_ISLNK(os.lstat(full).st_mode)
        except OSError:
            return got + d[pos:]
        got, pos = (os.path.realpath(full) if link else full).rstrip("/"), end
    return got or "/"


@functools.cache
def resolve(here, p):
    """The real path of p as seen from the directory here; the directory part is resolved once for all the names in it."""
    q = expand_path(p)
    head, _, base = q.rpartition("/")
    if base not in ("", ".", ".."):
        full = os.path.join(real_dir(os.path.join(here, head) if head else here if not q.startswith("/") else "/"), base)
        if not os.path.islink(full):
            return full
    return os.path.realpath(os.path.join(here, q))


def operands(words, stdin_names=False):
    """No option, and no redirection with the file it names. stdin_names: run by xargs, whose operands come from its standard input, so only output
    redirections are left out."""
    if stdin_names:
        return [t for t in words if not t.startswith("-") and not REDIR.match(t)]
    out, k = [], 0
    while k < len(words):
        t = words[k]
        if BARE_REDIR.match(t):  # its target is the next word
            k += 2
            continue
        if not t.startswith("-") and not LEADING_REDIR.match(t) and not REDIR.match(t):
            out.append(t)
        k += 1
    return out


def redirect_dest(toks, k):
    """The word the redirection at toks[k] writes to, None when it writes no file; "" when a substitution or a separator cut the target off."""
    m = REDIR.match(toks[k])
    if not m:
        return None
    dest = m.group(1)
    if dest.startswith("&"):  # >&2 and >&- duplicate or close a descriptor; >&FILE is &>FILE
        dest = dest[1:] or (toks[k + 1] if k + 1 < len(toks) else "")
        return None if re.fullmatch(r"\d+-?|-", dest) else dest
    return dest or (toks[k + 1] if k + 1 < len(toks) else "")


def attached_dest(t):
    """The target of a redirection written inside a word, else None."""
    if ">" not in t or REDIR.match(t):
        return None
    dest = t.rsplit(">", 1)[1].lstrip("|")
    return dest if dest and not dest.startswith("&") and not re.search(r"\s", dest) else None  # a word with blanks after the > is text (a -> b)


def option_value(rest, k, names):
    """The value of the option at rest[k] when it is one of names, else None."""
    t = rest[k]
    for name in names:
        if name.startswith("--"):
            if t.startswith(name + "="):
                return t.split("=", 1)[1]
            if t == name and k + 1 < len(rest):
                return rest[k + 1]
        elif t == name and k + 1 < len(rest):
            return rest[k + 1]
        elif len(name) == 2 and t.startswith(name) and not t.startswith("--") and len(t) > 2:
            return t[2:]
    return None


def script_values_off(rest):
    """rest without the script words of a sed or perl, which are no files whatever characters they hold."""
    out, skip = [], False
    for t in rest:
        if skip:
            skip = False
            continue
        skip = t in ("--expression", "--file") or bool(re.match(r"^-[A-Za-z]*[ef]$", t))
        out.append(t)
    return out


ASKS_ONLY = {"split": {"--help", "--version"}, "csplit": {"--help", "--version"}, "patch": {"--help", "--version", "-v"},
             "unzip": {"-h", "-hh", "--help", "--version"}}  # the words with which a writer only prints its help or its version


def asks_only(prog, rest, pre):
    """True for a writer of ASKS_ONLY given only such words. Never behind xargs, which adds words of its input."""
    words = plain_words(rest)
    return prog in ASKS_ONLY and bool(words) and all(t in ASKS_ONLY[prog] for t in words) and not any(os.path.basename(t) == "xargs" for t in pre)


def patch_tries(rest):
    """Surely as an option: not as the value of the one before, nor past a word whose value is open."""
    before = ""
    for t in rest:
        if t == "--dry-run" and (not before.startswith("-") or re.fullmatch(r"-p\d+", before)):
            return True
        if t == "--" or re.search(r"[$`*?\[{]", t):
            return False
        before = t
    return False


PATCH_DIR = tuple("--directory"[:n] for n in range(4, 12))  # GNU programs take any beginning of a long option that no other one has


def write_targets(toks, i):
    """(what, destination) of everything a segment writes. A destination of "" is a redirection with no target left. Sources that a command removes
    (mv, rm) are targets too."""
    targets, gitdir = [], None
    for k, t in enumerate(toks):
        if not k % 64:
            tick()
        dest = redirect_dest(toks, k)
        if dest is None:
            dest = attached_dest(t)
        if dest is not None and dest != "/dev/null":
            targets.append(("a redirection", dest))
    targets += wrapper_writes(toks, i)
    if i < len(toks):
        prog, rest = os.path.basename(toks[i]), toks[i + 1:]
        args = operands(rest, any(os.path.basename(t) == "xargs" for t in toks[:i]))
        if asks_only(prog, rest, toks[:i]):
            pass
        elif prog in WRITERS:
            targets += [(prog, a) for a in args]
            if prog == "patch":
                targets += [(prog, v) for k in range(0 if patch_tries(rest) else len(rest)) for v in (cluster_value(rest, k, "d"), option_value(rest, k, PATCH_DIR)) if v]
            if prog == "patch" and not any(cluster_value(rest, k, "d") is not None for k in range(len(rest))):
                targets.append((prog, "."))  # the files the patch names, below where the shell is
        elif prog in COPIERS and args:
            targets.append((prog, args[-1]))
            if prog == "mv":
                targets += [(prog, a) for a in args[:-1]]  # the sources are removed
            if prog == "rsync" and any(t.startswith("--remove-source") for t in rest):
                targets += [(prog, a) for a in args[:-1]]
            for k in range(len(rest)) if prog != "rsync" else ():  # rsync -t keeps times
                v = option_value(rest, k, ("--target-directory", "-t"))
                v = cluster_value(rest, k, "t") if v is None else v
                if v is not None:
                    targets.append((prog, v))
        elif prog in ("awk", "gawk", "mawk") and any(t in ("inplace", "-iinplace", "--include=inplace") for t in rest):  # gawk -i inplace edits its files
            targets += [("awk -i inplace", a) for a in (args if any(t in ("-f", "--file") for t in rest) else args[1:])]
        elif prog in INPLACE and any(re.match(r"^-[A-Za-z]*i", t) or t == "--in-place" or t.startswith("--in-place=") for t in rest):
            scripted = any(t in ("-e", "-f", "--expression", "--file") or re.match(r"^-[A-Za-z]*[ef]$", t) or t.startswith(("--expression=", "--file="))
                           or re.match(r"^-[A-Za-z]*[ef]\S", t) for t in rest)  # a script given by an option: every operand is a file. A loose match gives more files, never fewer.
            files = operands(script_values_off(rest), any(os.path.basename(t) == "xargs" for t in toks[:i]))  # the script is no file
            targets += [(prog + " -i", a) for a in (files if scripted else args[1:])]
        elif prog in TARS and tar_extracts(rest):
            targets += [("tar", d) for d in tar_dirs(rest)] or [("tar", ".")]  # else below where the shell is
        elif prog == "unzip" and not set("".join(t[1:] for t in rest if re.fullmatch(r"-[A-Za-z]+", t))) & set("lptZvcz"):
            dirs = [v for v in (cluster_value(rest, k, "d") for k in range(len(rest))) if v is not None]
            targets += [("unzip", d) for d in dirs] or [("unzip", ".")]               # unzip -d DIR, else where the shell is (-l, -p, -t ... only look)
        elif prog in ("curl", "wget"):
            targets += download_targets(prog, rest)
        elif prog == "dd":
            targets += [(prog, t[3:]) for t in rest if t.startswith("of=")]
        elif prog in SPLITTERS:
            targets += split_targets(prog, rest)
        elif prog == "script":
            targets += script_targets(rest)
        elif prog == "sort":
            targets += [("sort -o", v) for v in (option_value(rest, k, ("--output", "-o")) for k in range(len(rest))) if v is not None]
        elif prog == "uniq" and len(args) > 1:
            targets.append((prog, args[1]))
        elif prog == "git":
            for rest, redirs in ((without_redirections(rest), False), (rest, True)):  # both readings, as git_refusal: a quoted '>x' is a word
                opts, k = git_global(rest, redirs)
                gitdir = next((v for n, v in reversed(opts) if n == "-C" and v), None)
                chdir = git_chdir(opts)  # each -C against the one before it
                trees = [v for n, v in opts if n == "--work-tree" and v] + [t.split("=", 1)[1] for t in toks[:i] if t.startswith("GIT_WORK_TREE=")]
                gitdirs = [v for n, v in opts if n == "--git-dir" and v] + [t.split("=", 1)[1] for t in toks[:i] if t.startswith(GIT_PLACE_ASSIGN)]  # the repository git changes, a relative one against the -C options
                sub = rest[k] if k < len(rest) else ""
                if sub in GIT_WRITES and not (sub == "tag" and lists_tags(rest[k + 1:])):
                    new_dir, separate, sure, words = git_new_tree(sub, rest[k + 1:]) if sub in GIT_NEW_TREE else (None, [], True, [])
                    known = sure  # the operands were read: new_dir is DIR, or there is none
                    if sub == "init" and gitdirs:  # git init uses that directory as the repository (git clone ignores it), and the place git runs is judged too
                        sure = False
                        targets += [("git init", g) for d in (chdir, git_under(chdir, new_dir) if new_dir is not None else chdir) for g in (git_under(d, v) for v in gitdirs)]  # from the -C options, and from DIR
                    if sub == "init":
                        targets += [("git init", git_under(chdir, g)) for g in words]  # an option the guard does not know may take the next word: DIR may be any of the operands
                        for n, (name, _) in enumerate(opts):
                            if name == "--bare":  # git sets GIT_DIR to the directory it is in when it reads --bare, and init with no DIR writes the repository there
                                if new_dir is None or not known:  # no DIR, or an unknown option may have taken it
                                    sure = False
                                    targets.append(("git init", git_chdir(opts[:n]) or "."))
                    if new_dir is None or not sure:  # the tree is made where git runs, or the operands are not known
                        targets.append(("git " + sub, gitdir or "."))
                        if chdir != gitdir:
                            targets.append(("git " + sub, chdir))
                    if new_dir is not None:  # a relative DIR is against the -C options, not the shell's directory
                        targets.append(("git " + sub, git_under(chdir, new_dir)))
                    targets += [("git " + sub, git_under(chdir, d)) for d in separate]
                    targets += [("git " + sub, tree) for tree in trees]  # they name where the tree is changed, as -C does
                    if sub not in ("init", "clone"):  # --git-dir names the repository every other write changes
                        targets += [("git " + sub, git_under(chdir, g)) for g in gitdirs]
                if sub not in GIT_WRITES and git_mutates(sub, rest[k + 1:]):
                    targets.append(("git " + sub, gitdir or "."))
                    targets += [("git " + sub, tree) for tree in trees]
                    targets += [("git " + sub, git_under(chdir, g)) for g in gitdirs]
                if sub == "config":
                    targets += git_config_targets(rest[k + 1:])
                    if config_written(rest[k + 1:]) != []:  # GIT_CONFIG=FILE in front of it names the file, as --file does
                        targets += [("git config --file", t.split("=", 1)[1]) for t in toks[:i] if t.startswith("GIT_CONFIG=")]
                places = [t for t in rest[k + 1:] if not t.startswith("-")]
                if sub == "worktree" and places[1:][:1]:  # git worktree add DIR; clone and init are judged above
                    targets.append(("git worktree", places[1]))
                for n in range(k + 1, len(rest)):                             # git log|diff|show --output=FILE, format-patch -o DIR, archive -o FILE, apply --directory=DIR
                    v = option_value(rest, n, ("--output", "--output-directory") + (("-o",) if sub in GIT_OUTPUT_DIRS else ()) + (("--directory",) if sub == "apply" else ()))
                    if v is not None:
                        targets.append(("git " + sub + " --output", v))
                if sub == "bundle" and rest[k + 1:k + 2] == ["create"] and len(rest) > k + 2:
                    targets.append(("git bundle create", rest[k + 2]))
    return targets


SPLITTERS = {  # (short options that take a value, long ones that do, long ones whose value is optional, other long ones, other short ones)
    "split": ("abClnt", ("--suffix-length", "--additional-suffix", "--bytes", "--line-bytes", "--lines", "--number", "--separator", "--filter"),
              ("--numeric-suffixes", "--hex-suffixes"), ("--elide-empty-files", "--unbuffered", "--verbose", "--help", "--version"), "dxeu"),
    "csplit": ("bfn", ("--suffix-format", "--prefix", "--digits"), (),
               ("--keep-files", "--quiet", "--silent", "--elide-empty-files", "--suppress-matched", "--help", "--version"), "ksqz"),
}
PRINTF_CONVERSION = re.compile(r"%%|%[-+ #0'\d.]*[A-Za-z]")  # a conversion stands for the number of the file (%% for a plain %)


def split_targets(prog, rest):
    """(prog, the glob of the files it writes) for split and csplit: a suffix can complete a protected name, so the files are judged as PREFIX*."""
    short_v, long_v, long_opt, long_flags, short_flags = SPLITTERS[prog]
    longs = long_v + long_opt + long_flags
    words, ops, prefix, fmt, known, k, filtered = without_redirections(rest), [], None, None, True, 0, False
    while k < len(words):
        t = words[k]
        k += 1
        if t == "--":
            ops += words[k:]
            break
        if t.startswith("--"):
            name, eq, value = t.partition("=")
            hits = [o for o in longs if o.startswith(name)]
            full = name if name in longs else hits[0] if len(hits) == 1 else None
            if full is None:
                known = False
                continue
            if full in long_v and not eq:
                value = words[k] if k < len(words) else ""
                k += 1
            if full == "--prefix":
                prefix = value
            elif full == "--suffix-format":
                fmt = value
            elif full == "--filter":
                filtered = True  # each piece goes to the command's standard input: split writes no file (handed_strings judges the command)
            continue
        if t.startswith("-") and t != "-":
            for j in range(1, len(t)):
                ch = t[j]
                if ch in short_v:
                    value = t[j + 1:]
                    if not value:
                        value = words[k] if k < len(words) else ""
                        k += 1
                    if prog == "csplit" and ch == "f":
                        prefix = value
                    elif prog == "csplit" and ch == "b":
                        fmt = value
                    break
                if ch not in short_flags and not (prog == "split" and ch.isdigit()):  # the old spelling of -l 100
                    known = False
                    break
            continue
        ops.append(t)
    if prog == "split" and filtered and known:
        return []
    if prog == "split":
        prefixes, suffix = ops[1:] or ["x"], "*"
    else:
        prefixes, suffix = [prefix if prefix is not None else "xx"], PRINTF_CONVERSION.sub(lambda m: "%" if m.group(0) == "%%" else "*", fmt) + "*" if fmt else "*"
    if not known:
        prefixes += ops + (["x"] if prog == "split" else [])
    return [(prog, p + suffix) for p in dict.fromkeys(prefixes)]


WRAPPER_OUTPUTS = {"strace": ("-o", "--output"), "ltrace": ("-o", "--output"), "valgrind": ("--log-file", "--xml-file"), "time": ("-o", "--output"),
                   "xvfb-run": ("-e", "--error-file", "-f", "--auth-file"), "fakeroot": ("-s",)}  # the options of a wrapper that name a file it writes


def wrapper_writes(toks, i):
    """Also flock's lock file, which it makes. A wrapper's own words end at the program."""
    out = []
    for k in range(min(i, len(toks))):
        w = os.path.basename(toks[k])
        if assignment(toks[k]):
            continue
        own = toks[k + 1:i]
        if w in WRAPPER_OUTPUTS:
            out += [(w + " " + toks[k + 1 + n].split("=")[0], v) for n in range(len(own)) for v in [option_value(own, n, WRAPPER_OUTPUTS[w])] if v is not None]
        elif w == "flock":
            n = 0
            while n < len(own) and own[n].startswith("-") and own[n] != "-":
                n += 2 if own[n] in ("-w", "--timeout", "--wait", "-E", "--conflict-exit-code") else 1
            if n < len(own) and not own[n].isdigit():
                out.append(("flock", own[n]))
    return out


def script_targets(rest):
    """(what, file) of the files script writes: its logs, and `typescript` where the shell is when no output or input log is named."""
    out, ops, k, logged, info = [], [], 0, False, False
    while k < len(rest):
        t = rest[k]
        k += 1
        if t == "--":
            ops += rest[k:]
            break
        if t.startswith("--"):
            name, eq, value = t.partition("=")
            full = next((o for o in ("--command", "--echo", "--log-in", "--log-out", "--log-io", "--log-timing", "--logging-format") if o.startswith(name) and len(name) > 2), None)
            if full and not eq:
                value = rest[k] if k < len(rest) else ""
                k += 1
            if full in ("--log-in", "--log-out", "--log-io", "--log-timing"):
                out.append(("script " + full, value))
                logged = logged or full != "--log-timing"
            elif name.startswith("--timing") and eq:
                out.append(("script --timing", value))
            elif not full and len(name) > 2 and ("--help".startswith(name) or "--version".startswith(name)):
                info = True
            continue
        if t.startswith("-") and len(t) > 1:
            for j, c in enumerate(t[1:], 1):
                if c in "Vh":
                    info = True
                if c in "cEIOBTm":
                    value = t[j + 1:] or (rest[k] if k < len(rest) else "")
                    if not t[j + 1:]:
                        k += 1
                    if c in "IOBT":
                        out.append(("script -" + c, value))
                        logged = logged or c != "T"
                    break
                if c == "t":
                    if t[j + 1:].startswith("="):
                        out.append(("script -t", t[j + 2:]))
                    break
            continue
        ops.append(t)
    return out + [("script", o) for o in (ops[:1] or ([] if logged or info else ["typescript"]))]


def git_chdir(opts):
    """As one path text: each -C against the one before, the first against the shell's directory, an absolute one starts over. None when there is
    none."""
    path = None
    for name, value in opts:
        if name == "-C" and value:
            path = git_under(path, value)
    return path


def git_under(chdir, path):
    """path as the one text that names it from the directory the shell is in, for a git command that the -C options (git_chdir) moved: a relative path is against them."""
    return path if chdir is None or expand_path(path).startswith("/") else chdir.rstrip("/") + "/" + path


def git_new_tree(sub, args):
    """(dir, separate, sure, operands) of `git clone|init ARGS`: dir the directory of the tree or None, separate those of --separate-git-dir, sure
    False when an option the guard does not know may have taken a word; operands: then every operand of init, each a possible dir."""
    values, flags = GIT_NEW_TREE[sub], GIT_NEW_TREE_FLAGS[sub]
    places, separate, sure, k = [], [], True, 0
    while k < len(args):
        a = args[k]
        k += 1
        if BARE_REDIR.match(a):  # it is no operand, nor is its file
            k += 1
        elif LEADING_REDIR.match(a) or REDIR.match(a):
            continue
        elif a == "--":
            places += [t for t in args[k:] if not (LEADING_REDIR.match(t) or REDIR.match(t))]
            break
        elif not a.startswith("-") or a == "-":
            places.append(a)
        elif a.startswith("--"):
            name, eq, value = a.partition("=")
            if name not in values and name not in flags and len(name) > 2:
                known = {n for n in (*values, *flags) if n.startswith(name)}
                if len(known) == 1:
                    name = known.pop()  # git takes any prefix of a long option when it is the only one
            if name in values:
                if not eq:
                    value = args[k] if k < len(args) else None
                    k += 1
                if name == "--separate-git-dir" and value:
                    separate.append(value)
            elif name not in flags and not name.startswith("--no-"):
                sure = False
        else:
            for n, letter in enumerate(a[1:], 1):  # the first letter that takes a value ends the cluster
                if "-" + letter in values:
                    if not a[n + 1:]:
                        k += 1
                    break
                if "-" + letter not in flags:
                    sure = False
    dir_ = places[-1] if places and (sub == "init" or len(places) > 1) else None
    return dir_, separate, sure, (places if sub == "init" and not sure else [])


def git_mutates(sub, args):
    """True when `git SUB ARGS` changes the repository though SUB is not one of GIT_WRITES: subcommands that read or write by their arguments."""
    first = next((a for a in args if not a.startswith("-")), "")
    if sub == "bisect":
        return first not in ("log", "visualize", "view", "replay")
    if sub == "symbolic-ref":
        return len([a for a in args if not a.startswith("-")]) > 1 or any(a in ("-d", "--delete") for a in args)
    if sub == "reflog":
        return first in ("expire", "delete") or any(a.startswith("--expire") for a in args)
    if sub == "hash-object":
        return any(a == "--write" or (re.fullmatch(r"-[A-Za-z]+", a) is not None and "w" in a) for a in args)
    if sub == "unpack-objects":
        return True
    if sub == "rerere":
        return first not in ("status", "diff", "remaining")  # rerere with no word records the resolutions
    if sub == "commit-graph":
        return first != "verify"
    if sub == "multi-pack-index":
        return first != "verify"
    if sub == "pack-objects":
        return "--stdout" not in args  # without it a pack file is written
    if sub == "lfs":
        return first not in ("ls-files", "status", "env", "version", "locks", "logs", "help")
    return False


GIT_PATHSPEC_SUBS = {"rm": (), "clean": ("-e", "--exclude"), "checkout": ("-b", "-B", "--orphan", "--conflict", "--pathspec-from-file"),
                     "restore": ("-s", "--source", "--conflict", "--pathspec-from-file"), "mv": ()}  # the subcommands that remove or overwrite the files their pathspecs match, with their options that take the next word
PATHSPEC = "(pathspec)"  # ends the name of a write that takes away everything the pathspec matches, as rm -r does
PATHSPEC_MAGIC = re.compile(r"^:(?:\(([^)]*)\)|([/!^]*):?)")  # :(top,glob)path, :/path, :!path: the magic before the path


def takes_whole(what):
    """True when the write `what` takes away a directory it names with everything in it."""
    return what.split()[0] in DESTRUCTIVE or what.endswith(PATHSPEC)


def git_top(path):
    """The nearest directory at or above path's real path with a .git in it, else path."""
    d = os.path.realpath(path)
    while True:
        if os.path.lexists(os.path.join(d, ".git")):
            return d
        if d == os.path.dirname(d):
            return path
        d = os.path.dirname(d)


GIT_CLEAN_LETTERS = set("dfinqxX")  # -e, which takes a value, apart
GIT_CLEAN_LONG = ("--dry-run", "--exclude", "--force", "--interactive", "--quiet")  # git takes any prefix that names one alone


def git_clean_dry_run(args):
    """True when -n or --dry-run stands before -- and no later --no-dry-run takes it back: a name after -- is a pathspec."""
    dry, n = False, 0
    while n < len(args):
        a = args[n]
        n += 1
        if a == "--":
            break
        if not a.startswith("-") or a == "-":
            continue
        if a.startswith("--"):
            name, eq, _ = a.partition("=")
            neg = name.startswith("--no-")
            base = "--" + name[5:] if neg else name
            known = [o for o in GIT_CLEAN_LONG if o.startswith(base)] if len(base) > 2 else []
            if len(known) != 1 and base not in GIT_CLEAN_LONG:
                return False
            opt = base if base in GIT_CLEAN_LONG else known[0]
            if opt == "--interactive" and not neg:
                return False
            if opt == "--dry-run":
                dry = not neg
            elif opt == "--exclude" and not eq and not neg:
                n += 1
            continue
        for k, letter in enumerate(a[1:], 1):
            if letter == "e":
                n += 0 if a[k + 1:] else 1  # the rest of the word, or the next word, is the pattern
                break
            if letter not in GIT_CLEAN_LETTERS or letter == "i":
                return False
            dry = dry or letter == "n"
    return dry


PATHSPEC_MAGIC_READ = {"top", "glob", "icase", "literal", "exclude"}  # any other magic keeps the pathspec judged as the glob of its literal head
PATHSPEC_UNREAD = re.compile(r"[$`{}()-]")  # what git_pathspec_reaches does not read
PATHSPEC_ESCAPE = re.compile(r"\\(.)", re.S)  # git's wildmatch: the character is literal


def wild_bytes(s):
    """s with one character for each byte: git's wildmatch reads a byte at a time, so ? matches one byte of é. None when s cannot be read so."""
    try:
        return s.encode("utf-8", "surrogateescape").decode("latin-1")
    except UnicodeEncodeError:
        return None


def ascii_cases(c):
    """Only an ASCII letter has two cases for git; any other byte is as it is."""
    return {c, c.lower(), c.upper()} if c.isascii() and c.isalpha() else {c}


def pathspec_tokens(pattern, glob, literal):
    """The pattern of a pathspec below its literal head as a list of tokens, as git's wildmatch reads it, or None for a form not read here."""
    toks, k = [], 0
    while k < len(pattern):
        c = pattern[k]
        if not literal and c == "\\" and k + 1 < len(pattern):
            toks.append(("lit", pattern[k + 1]))
            k += 2
        elif literal or c not in "*?[":
            toks.append(("lit", c))
            k += 1
        elif c == "?":
            toks.append(("one",))
            k += 1
        elif c == "*":
            j = k
            while j < len(pattern) and pattern[j] == "*":
                j += 1
            start = k == 0 or pattern[k - 1] == "/" or (glob and all(t[0] == "lit" for t in toks))
            if j - k > 1 and start and (j == len(pattern) or pattern[j] == "/"):
                toks.append(("any",) if j == len(pattern) else ("dirs",))
                j += 0 if j == len(pattern) else 1
            elif j - k > 1 and start and pattern.startswith("\\/", j):
                toks.append(("any",))  # git crosses directories with it, then matches the / itself
            else:
                toks.append(("star",))
            k = j
        else:
            j = k + 1
            negated = j < len(pattern) and pattern[j] in "!^"
            j += 1 if negated else 0
            items, first = [], True
            while j < len(pattern) and (first or pattern[j] != "]"):
                first = False
                if pattern.startswith("[:", j):
                    end = pattern.find("]", j + 2)  # git ends [: at the first ], a name when :] ends it, else the [ is a member
                    if end < 0:
                        return None
                    if end > j + 2 and pattern[end - 1] == ":":
                        items.append(None)  # a named class: read as any character
                        j = end + 1
                    else:
                        items.append(("[", "["))
                        j += 1
                    continue
                low, j = pattern[j], j + 1  # one character, or the one a backslash makes literal
                if low == "\\":
                    if j >= len(pattern):
                        return None
                    low, j = pattern[j], j + 1
                high = low
                if j + 1 < len(pattern) and pattern[j] == "-" and pattern[j + 1] != "]":
                    high, j = pattern[j + 1], j + 2  # a range from that member to the next one, escaped or not
                    if high == "\\":
                        if j >= len(pattern):
                            return None
                        high, j = pattern[j], j + 1
                    if high < low:
                        return None  # a descending range: git still matches its first member
                items.append((low, high))
            if j >= len(pattern):
                return None
            toks.append(("class", negated, items))
            k = j + 1
    return toks


def pathspec_step(toks, states, c, glob, icase):
    """The states of the matcher after the character c. With icase a token matches c in any of its cases, so a negated class matches c when it
    leaves out any of them."""
    out = set()
    for s in states:
        if s == len(toks):
            continue
        t = toks[s]
        kind = t[0]
        if kind == "lit":
            hit = t[1] == c or (icase and t[1] in ascii_cases(c))
        elif kind == "one":
            hit = not (glob and c == "/")
        elif kind == "class":
            ins = [any(item is None or item[0] <= x <= item[1] for item in t[2]) for x in (ascii_cases(c) if icase else {c})]
            hit = (not all(ins) if t[1] else any(ins)) or any(item is None for item in t[2])
        elif kind == "star":
            hit = False
            if not (glob and c == "/"):
                out.add(s)
        else:  # any character stays; a / may end dirs
            hit = kind == "dirs" and c == "/"
            out.add(s)
        if hit:
            out.add(s + 1)
    return pathspec_close(toks, out)


def pathspec_close(toks, states):
    """states with every state after a token that can match no text added."""
    out, todo = set(states), list(states)
    while todo:
        s = todo.pop()
        if s < len(toks) and toks[s][0] in ("star", "any", "dirs") and s + 1 not in out:
            out.add(s + 1)
            todo.append(s + 1)
    return out


def pathspec_takes(toks, rel, glob, icase, below, prefix=False):
    """True when the pattern takes the path rel below D: it matches rel or a directory above it, which git takes whole, or, with below, something
    under rel."""
    states = pathspec_close(toks, {0})
    rel = wild_bytes(rel)
    if rel is None:
        return True
    text = rel if prefix else rel + "/"
    for n, c in enumerate(text):
        if c == "/" and len(toks) in states:
            return True
        states = pathspec_step(toks, states, c, glob, icase)
        if not states:
            return False
        if c == "/" and (n < len(rel) or below) and len(toks) in states:
            return True
    return bool(states) if prefix else below


def git_pathspec_reaches(pattern, head, glob, icase, literal=False):
    """The protected location a pathspec pattern can take below head, None when it can take none, False when pathspec_tokens does not read it. A
    wrong None lets a removal through."""
    pattern = wild_bytes(pattern)
    toks = None if pattern is None else pathspec_tokens(pattern, glob, literal)
    if toks is None:
        return False
    readings = [toks] if literal else [toks, pathspec_tokens(pattern, glob, True)]

    def takes(rel, below, prefix=False):
        return any(pathspec_takes(t, rel, glob, icase, below, prefix) for t in readings)
    within = protected(head)
    if within:
        return within if os.path.isabs(within) else head  # a project's own directory is named by its components: give the caller a path
    roots = protected_roots()
    for r in roots:
        tick()
        if inside(r, head) and takes(os.path.relpath(r, head), not os.path.isfile(r)):
            return r
    for st in state_dirs():  # the files beside the ref journal and the registry named like them (journal_sibling)
        tick()
        if inside(st, head):
            for name in STATE_RECORDS:
                rel = os.path.normpath(os.path.join(os.path.relpath(st, head), name))
                if takes(rel, False, prefix=True):
                    return os.path.join(st, name)
    for got, real in glob_walk(os.path.join(re.sub(r"([*?\[])", r"[\1]", head), "*"), keep=could_take):
        tick()
        root = protected(real, True)
        if not root:
            continue
        name = os.path.basename(got)
        if real != os.path.join(head, name) or protected(real):
            cands = [(name, real)]
        else:
            cands = [(name + "/" + os.path.relpath(r, real), r) for r in roots if inside(r, real) and r != real]
            parts = real.split(os.sep)
            cands += [(name + "/" + "/".join(comps[m:]), os.path.join(real, *comps[m:])) for comps in resource_dirs()[0] for m in range(1, len(comps))
                      if tuple(parts[-m:]) == comps[:m] and os.path.isdir(os.path.join(real, *comps[m:]))]
            cands = cands or [(name, real)]
        for rel, path in cands:
            if takes(rel, not os.path.isfile(path)):
                return root if os.path.isabs(root) else path  # the caller resolves a word against the shell's directory
    return None


def git_pathspec_targets(toks, i, here):
    """[(what, word)]: what each pathspec of git rm, clean, checkout, restore and mv can reach, judged as a command that takes away what it names
    (takes_whole)."""
    if i >= len(toks) or os.path.basename(toks[i]) != "git":
        return []
    rest = without_redirections(toks[i + 1:])
    opts, k = git_global(rest)
    sub = rest[k] if k < len(rest) else ""
    if sub not in GIT_PATHSPEC_SUBS or (sub == "clean" and git_clean_dry_run(rest[k + 1:])):
        return []
    chdir = git_chdir(opts)
    trees = [v for n, v in opts if n == "--work-tree" and v] + [t.split("=", 1)[1] for t in toks[:i] if t.startswith("GIT_WORK_TREE=")]
    bases = list(dict.fromkeys([chdir] + [git_under(chdir, t) for t in trees] + trees))
    icase = any(n == "--icase-pathspecs" for n, _ in opts) or any(t.startswith("GIT_ICASE_PATHSPECS=") and t != "GIT_ICASE_PATHSPECS=0" for t in toks[:i])
    specs, args, n = [], rest[k + 1:], 0
    while n < len(args):
        a = args[n]
        n += 1
        if a == "--":
            specs += args[n:]
            break
        if a.startswith("-") and a != "-":
            if a in GIT_PATHSPEC_SUBS[sub]:
                n += 1                                        # the value of -b NAME, --source TREE, -e PATTERN
            continue
        specs.append(a)
    parsed = []
    for spec in specs:
        m = PATHSPEC_MAGIC.match(spec)
        magic = ([w.strip() for w in m.group(1).split(",") if w.strip()] if m.group(1) is not None else [{"/": "top", "!": "exclude", "^": "exclude"}[c] for c in m.group(2)]) if m else []
        parsed.append((magic, spec[m.end():] if m else spec))
    if all("exclude" in magic for magic, _ in parsed) and (parsed or sub == "clean"):
        parsed.append(([], "."))  # excluding pathspecs alone, and git clean with none, take the directory git runs in
    what, out = "git %s %s" % (sub, PATHSPEC), []
    for magic, body in parsed:
        tick()
        if "exclude" in magic:
            continue
        ci, lit, known = icase or "icase" in magic, "literal" in magic, set(magic) <= PATHSPEC_MAGIC_READ
        places = bases + ([git_top(resolve(here, chdir or "."))] if "top" in magic else [])
        plain = not (ci or has_glob(body) or ("\\" in body and not lit))  # judged as its path, and below as one read with its case ignored
        if plain:
            out += [(what, git_under(b, body) if body else (b or ".")) for b in dict.fromkeys(places)]
            if body.lower() == body.upper():
                continue
        # Matched with its case ignored whatever the line says: GIT_ICASE_PATHSPECS and core.ignorecase may come from where the guard does not read. The
        # other GIT_*_PATHSPECS only make git match less.
        comps = body.split("/")
        n = next(j for j, c in enumerate(comps + ["*"]) if has_glob(c) or "\\" in c or c.lower() != c.upper() or c == "*")
        head, tail = "/".join(comps[:n]) or ("/" if body.startswith("/") else ""), "/".join(comps[n:])
        names = [c if lit else PATHSPEC_ESCAPE.sub(r"\1", c) for c in comps]  # each component as the name it spells
        readable = known and not PATHSPEC_UNREAD.search(body) and not any(c in (".", "..") or (not c and j < len(comps) - 1) for j, c in enumerate(names[n:], n))
        for b in dict.fromkeys(places):
            glob_word = git_under(b, "/".join(comps[:n] + ["*"]))  # every path below the head, a name with a dot first too
            head_word = git_under(b, head) if head else (b or ".")
            if not readable:
                out.append((what, glob_word))  # a form not read here
                continue
            if not tail or UNKNOWN.search(head_word) or PATHSPEC_UNREAD.search(head_word) or "\\" in head_word:
                out += [] if plain else [(what, glob_word)]
                continue
            root = git_pathspec_reaches(tail, resolve(here, head_word), "glob" in magic, True, lit)
            if root is False:
                out += [] if plain else [(what, glob_word)]
            elif root:
                out += ([] if plain else [(what, glob_word)]) + [(what, root)]
    return out


CONFIG_READS = {"--get", "--get-all", "--get-regexp", "--get-urlmatch", "--get-color", "--get-colorbool", "--list", "-l", "--show-origin", "--show-scope", "--name-only"}  # git config options that only read


def git_config_targets(args):
    """What `git config ARGS` writes outside the repository: the lead's configuration for --global and --system, and the file --file names."""
    if any(a in CONFIG_READS for a in args):
        return []
    names, skip = [], False
    for a in args:
        if skip:
            skip = False
        elif a in ("--file", "-f", "--blob", "-t", "--type", "--default"):
            skip = True
        elif not a.startswith("-"):
            names.append(a)
    files = [v for v in (option_value(args, n, ("--file", "-f")) for n in range(len(args))) if v is not None]
    scope = next((a for a in args if a in ("--global", "--system")), None)
    if len(names) < 2 and not any(a in ("--add", "--unset", "--unset-all", "--replace-all", "--edit", "-e", "--rename-section", "--remove-section") for a in args):
        return []  # a key alone is a read
    return ([("git config " + scope, "~/.gitconfig")] if scope else []) + [("git config --file", f) for f in files]


def cluster_value(rest, k, letter):
    """The value of the short option LETTER in a cluster: the rest of the cluster, else the next word. None when rest[k] is no such cluster."""
    m = re.match(r"^-[A-Za-z0-9]*?" + re.escape(letter) + r"(.*)$", rest[k])
    if not m:
        return None
    return m.group(1) or (rest[k + 1] if k + 1 < len(rest) else None)


def tar_extracts(rest):
    modes = [t.lstrip("-") for k, t in enumerate(rest) if re.match(r"^-?[A-Za-z]+$", t) and (k == 0 or t.startswith("-"))]
    return any("x" in m for m in modes) or any(t.split("=")[0] in ("--extract", "--get") for t in rest if t.startswith("--"))


def tar_dirs(rest):
    """A cluster that holds C leaves it open which word is the directory, so every word after it counts."""
    out = []
    for k, t in enumerate(rest):
        if t == "--directory" and k + 1 < len(rest):
            out.append(rest[k + 1])
        elif t.startswith("--directory="):
            out.append(t.split("=", 1)[1])
        elif re.fullmatch(r"-[A-Za-z]+", t) and "C" in t and t != "-C":
            out += [w for w in rest[k + 1:] if not w.startswith("-")]
        elif t == "-C" and k + 1 < len(rest):
            out.append(rest[k + 1])
        elif t.startswith("-C") and len(t) > 2 and not t.startswith("--"):
            out.append(t[2:])
    return out


def download_targets(prog, rest):
    """Without an option that names one: a file where the shell is, but for curl and wget -O -, which print."""
    out, names, stdout = [], False, False
    for k, t in enumerate(rest):
        if prog == "curl":
            v = option_value(rest, k, ("--output", "--output-dir", "-o")) or cluster_value(rest, k, "o")
            names = names or t in ("-O", "--remote-name", "--remote-name-all") or bool(re.fullmatch(r"-[A-Za-z]*O[A-Za-z]*", t))
        else:
            v = option_value(rest, k, ("--output-document", "--directory-prefix", "-O", "-P")) or cluster_value(rest, k, "O") or cluster_value(rest, k, "P")
            stdout = stdout or v == "-"
            names = True
        if v and v != "-":
            out.append((prog, v))
    return out if out or stdout and not names else [(prog, ".")] if names else out


TAG_FLAGS = {"list", "ignore-case", "omit-empty", "no-omit-empty", "color", "no-color", "column", "no-column", "no-sort", "no-format"}  # change nothing
TAG_FILTERS = {"sort", "format", "points-at", "contains", "no-contains", "merged", "no-merged"}  # list options that take a value
TAG_CHANGES = {"annotate", "no-annotate", "sign", "no-sign", "local-user", "force", "no-force", "delete", "no-delete", "verify", "no-verify", "message", "file", "edit",
               "no-edit", "cleanup", "create-reflog", "no-create-reflog", "trailer", "no-trailer"}  # make, replace, delete or check a tag, or take a value for one


def tag_option(name):
    """An exact name or a unique abbreviation among those git knows, or None."""
    known = TAG_FLAGS | TAG_FILTERS | TAG_CHANGES
    if name in known:
        return name
    found = [k for k in known if k.startswith(name)]
    return found[0] if len(found) == 1 and name else None


def lists_tags(args):
    """True when `git tag ARGS` only lists tags, its arguments read as git reads them."""
    listing, names, k = False, 0, 0
    while k < len(args):
        a = args[k]
        if a == "--":
            names += len(args) - k - 1
            break
        if a.startswith("--"):
            name, eq, _ = a[2:].partition("=")
            opt = tag_option(name)
            if opt is None or opt in TAG_CHANGES or (eq and opt not in ("color", "column", "sort", "format", "points-at", "contains", "no-contains", "merged", "no-merged")):
                return False
            listing = listing or opt == "list"
            if opt in TAG_FILTERS and not eq:
                k += 1
        elif a.startswith("-") and a != "-":
            for n, ch in enumerate(a[1:]):
                if ch == "l":
                    listing = True
                elif ch == "i":
                    continue
                elif ch == "n":  # -n[NUM]: the number is stuck to it
                    if not a[n + 2:].isdigit() and a[n + 2:]:
                        return False
                    break
                else:
                    return False
        else:
            names += 1
        k += 1
    return listing or names == 0


class MarshalReason(str):
    """A refusal about the marshal: decide() ends it with the marshal's advice instead of the skills'."""
    code = None  # the family of GUARD_NEXT it belongs to, if any


class OwnReason(MarshalReason):
    """A refusal that carries its own advice, printed as it is."""


class TextReason(MarshalReason):
    """OwnReason with the advice about text added when the command holds a quote or a heredoc."""


DEVICE = re.compile(r"^/dev/(?:null|zero|full|tty|stdin|stdout|stderr|fd/\d+)$")  # a device a redirection may name; /dev/shm and the rest are directories
UNKNOWN = re.compile(r"[$`*?\[]")  # a variable, a substitution or a glob stands where the guard would read a name
OVERWRITES = {"a redirection", "tee", "cp", "install", "ln", "rsync", "dd", "sort -o", "uniq", "mv", "truncate", "sed -i", "perl -i", "git bundle create", "split", "csplit"}  # they make or replace the file they name
TOUCHERS = WRITERS | COPIERS | {"dd"}  # every operand is a file they change or take away
GIT_PLACE = re.compile(r"(?:^|/)(?:\.gitconfig|\.config/git(?:/.*)?|\.git/config|\.git/hooks(?:/.*)?|\.git/modules(?:/.*)?|\.git/worktrees(?:/.*)?|config\.worktree|"
                       r"info/attributes)$")  # what git reads its configuration and its hooks from
RESTRICTED_ENV = {"PATH", "ENV", "BASH_ENV", "IFS", "HOME", "SHELL", "SHELLOPTS", "CDPATH", "GLOBIGNORE", "PAGER", "EDITOR", "VISUAL", "MANPAGER", "LESSOPEN", "TMPDIR",
                  "SSH_ASKPASS", "XDG_CONFIG_HOME", "PROMPT_COMMAND", "RIPGREP_CONFIG_PATH", "NODE_OPTIONS", "RUBYOPT", "PERL5OPT", "PYTHONSTARTUP", "PYTHONPATH", "PYTHONHOME",
                  "EXINIT", "VIMINIT", "GREP_OPTIONS", "BROWSER", "PERL5LIB", "RUBYLIB", "NODE_PATH"}
RESTRICTED_ENV_PREFIX = ("GIT_", "LD_", "BASH_", "RIPGREP_")  # what a read-only tool reads its programs and options from
RESTRICTED_MSG = ("under the read-only class %s may not be assigned (inline, env, export, declare ...): the tools it runs read their programs and options from it, "
                  "so a read-only member runs with the %s it was given. A build, vet or test command with the environment it was given is not refused; leave the assignment out. "
                  "Never assign TMPDIR: command dispatch sets it to the run's TMP; in-session, check the inherited TMPDIR before a test that writes")
ASSIGNMENT = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)(?:\[[^=]*\])?\+?=")
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def restricted_name(name):
    return name in RESTRICTED_ENV or name.startswith(RESTRICTED_ENV_PREFIX)


def env_names(toks, i):
    """The names of the variables a segment sets: VAR=x in front of the program, export|declare|typeset|readonly|local|env NAME=x, printf -v NAME,
    read NAME."""
    names = [m.group(1) for m in (ASSIGNMENT.match(t) for t in toks[:i + 1]) if m]
    if i < len(toks):
        prog, rest = os.path.basename(toks[i]), toks[i + 1:]
        if prog in ("export", "declare", "typeset", "readonly", "local", "env"):
            names += [m.group(1) for m in (ASSIGNMENT.match(t) for t in rest) if m]
            if prog != "env":
                names += [t for t in rest if NAME.fullmatch(t)]
        elif prog == "printf":
            names += [rest[k + 1] if t == "-v" and k + 1 < len(rest) else t[2:] for k, t in enumerate(rest) if t == "-v" or t.startswith("-v") and len(t) > 2]
        elif prog in ("read", "mapfile", "readarray", "getopts", "let"):
            names += [t for t in rest if NAME.fullmatch(t)]
    return [re.sub(r"\[.*", "", n) for n in names]


def glob_reaches(pattern, destructive):
    """The protected location a glob pattern (an absolute path, the links of its literal head followed) can name or take in, else None."""
    pp = [c for c in pattern.split("/") if c]
    for root in protected_roots():
        rp = [c for c in root.split("/") if c]
        n = min(len(pp), len(rp))
        tick()
        if all(glob_match(rp[k], pp[k]) for k in range(n)) and (len(pp) >= len(rp) or destructive):
            return root
    if not any(has_glob(c) for c in pp):
        return None
    for got, real in glob_walk("/" + "/".join(pp), keep=could_take if destructive else could_protect, missing=True):
        tick()
        root = protected(real, destructive)
        if root:
            return root
    return None


def could_protect(real, linked=False):
    """keep of glob_walk for the write checks: which plain entries of the real directory real protected() can name (True for all, a set of names,
    None for none)."""
    if any(inside(real, r) or inside(r, real) for r in protected_roots()) or real in state_dirs():
        return True
    if in_clone(os.path.join(real, "x")):
        return None
    names = {c for comps in resource_dirs()[0] for c in comps}
    return True if any(p in names for p in real.split(os.sep)) else names


class Entries:
    """The names in names, and each entry whose path the predicate holds for, asked only when the glob matches it."""
    def __init__(self, real, test, names=frozenset()):
        self.real, self.test, self.names = real, test, names

    def __contains__(self, n):
        return n in self.names or bool(self.test(os.path.join(self.real, n)))


def could_take(real, linked=False):
    """keep of glob_walk for a command that takes a directory away whole or copies over it: could_protect's, and each plain directory that holds a
    project's skills or agents directory at any depth."""
    keep = could_protect(real, linked)
    return keep if keep is True or keep is None else Entries(real, holds_resource, keep)


def glob_pattern(word, here, view=(unmask, globform)):
    """The absolute pattern of a word that has a glob: the links of its literal head followed, the values in it as names (MASKED)."""
    name, pattern = view
    head = word[:UNKNOWN.search(word).start()].rpartition("/")[0]
    real = glob_head(word, here, name)[1]
    return os.path.join(re.sub(r"([*?\[])", r"[\1]", real), pattern(word[len(head):].lstrip("/")))


def glob_head(word, here, name=unmask):
    """(the literal head of a word that has a glob, its real path). An absolute word is read from / whatever its head: the head of `/t?p/x` is
    empty, and is the root."""
    lit = name(word[:UNKNOWN.search(word).start()].rpartition("/")[0])
    return lit, os.path.realpath(lit or "/") if word.startswith("/") else os.path.realpath(os.path.join(here, lit) if lit else here)


def unreadable_target(what, dest, here, whole=True):
    """The reason a file that a command writes or takes away cannot be read from its name and could be a record of the run, or None."""
    if DEVICE.match(dest):
        return None
    for cand in (r for b in brace_expand(dest) for r in extglob_readings(b)):
        c = expand_path(cand)
        if not UNKNOWN.search(c):
            continue
        head, _, base = c.rpartition("/")
        if ("$" in base or "`" in base) and what in OVERWRITES:
            return OwnReason("%s writes to a file whose name a variable or a substitution builds (%s), which the guard cannot read; write the path out" % (what, dest))
        if "${" in head:
            return OwnReason("%s writes to %s through a ${...} expansion whose value the guard cannot read (the variable is not in its environment, or it is trimmed or defaulted); "
                             "write the path out" % (what, dest))
        if UNKNOWN.search(head):
            wild = not re.sub(r"[*?\[\]]", "", base)
            hit = [] if wild or "$" in base or "`" in base else [n for n in RUN_CONTROL if glob_match(n, base)] + [s for s in [staged_hit(base)] if s]
        elif UNKNOWN.search(base):
            hit = [n for n in RUN_CONTROL if glob_match(n, base) and os.path.lexists(os.path.join(here, head or ".", n))]
            d = os.path.realpath("/" if c.startswith("/") and not head else os.path.join(here, head or "."))
            if not hit and "$" not in base and "`" not in base and run_dir(d) == d:  # a staged record file lives for a moment: its name, there or not
                hit = [s for s in [staged_hit(base)] if s]
        else:
            hit = []
        if hit:
            return coded(OwnReason("%s on %s could name %s, a record of the run (the coordinator wrote it), through a glob, a variable or a substitution the guard cannot read; "
                                   "write the path out" % (what, dest, hit[0])), "member-run-record")
        why = glob_record(cand, here, whole, what.split()[0] in DESTRUCTIVE)
        if why:
            return why
    return None


def glob_record(word, here, whole, destructive=False):
    """The refusal of a glob word one of whose matches is a record of a run, the run directory or one that holds it, else None."""
    run = run_dir(here)

    def keep(d, linked):
        return True if linked or is_run(d) or (run and inside(run, d)) else Entries(d, is_run)
    views = private_views(word)
    for c in dict.fromkeys((expand_path(word, True), expand_path(word, False))):  # each reading of the word (see expand_path)
        if UNKNOWN.search(c) and "$" not in c and "`" not in c:
            for view in views:
                for got, real in glob_walk(glob_pattern(c, here, view), keep=keep, missing=True):
                    tick()
                    why = control_refusal(real) or (run_dir_refusal(real) if whole else None) or (run_refusal(real, here) if destructive else None)
                    if why:
                        return why
    return None


def glob_root(what, dest, here):
    """The reason a glob in the file a command writes or takes away can name a protected location, or None."""
    if DEVICE.match(dest):
        return None
    for cand in (r for b in brace_expand(dest) for r in extglob_readings(b)):
        views = private_views(cand)
        for c in dict.fromkeys((expand_path(cand, True), expand_path(cand, False))):  # each reading of the word
            if UNKNOWN.search(c) and "$" not in c and "`" not in c:
                for view in views:
                    root = glob_reaches(glob_pattern(c, here, view), takes_whole(what))
                    if root:
                        return OwnReason("%s on %s could take in %s, a protected location (skills, the pack library, credentials), through a glob; write the path out" % (what, dest, root))
    return None


def operated(m):
    """True for anything but a bare $NAME or ${NAME}: its value is not the variable's."""
    return m.group(0).startswith("${") and m.group(0) != "${%s}" % m.group(1)


def unresolved_at(word):
    """The index of the first expansion in word that the guard cannot resolve, else None."""
    for m in re.finditer(r"[$`]", word):
        v = VARIABLE.match(word, m.start()) if m.group(0) == "$" else None
        if v is None or operated(v) or expand_path(v.group(0)) == v.group(0):
            return m.start()
    return None


def whole_reach(word, here):
    """The protected location that a word with no unresolved expansion names or holds, read as a removal of it, else None."""
    if not UNKNOWN.search(expand_path(word)):
        return protected(resolve(here, word), True)
    for c in dict.fromkeys((expand_path(word, True), expand_path(word, False))):
        if UNKNOWN.search(c):
            for view in private_views(word):
                root = glob_reaches(glob_pattern(c, here, view), True)
                if root:
                    return root
    return None


EXPANSION_CHAR = re.compile(r"[$`]")


def tail_meets(word, at):
    """The protected location that the literal text after an unresolved expansion at the start of word can name, or None: the expansion may stand
    for any directory."""
    v = VARIABLE.match(word, at) if word[at] == "$" else None
    texts, pos = [], v.end() if v else at + 1
    m = EXPANSION_CHAR.search(word, pos)
    while m:  # the literal texts between the later expansions, each after a directory the guard cannot name
        texts.append(word[pos:m.start()])
        e = VARIABLE.match(word, m.start()) if m.group(0) == "$" else None
        pos = e.end() if e else m.start() + 1
        m = EXPANSION_CHAR.search(word, pos)
    texts.append(word[pos:])
    places = [(r, tuple(c for c in r.split("/") if c)) for r in protected_roots()] + [("/".join(c), c) for c in resource_dirs()[0]]

    def matches_root(seq, reach):
        if not seq or all(p in (".", "..") for p, _ in seq):
            return None
        for name, where in places:
            tick()
            for k in range(len(where)):
                if reach and k + len(seq) < len(where):
                    continue  # the text ends at a directory above the location
                if all(where[k + j].endswith(p) if partial else glob_match(where[k + j], p) for j, (p, partial) in enumerate(seq[:len(where) - k])):
                    return name
        return None

    readings = [texts]
    if len(texts) > 1:  # a quoted $ or backtick is a plain character
        readings.append([word[v.end() if v else at + 1:]])
    for reading in readings:
        for n, text in enumerate(reading):
            parts = text.split("/")
            if n < len(reading) - 1:
                parts = parts[:-1]  # the name an expansion goes on (`.cl$Y`) is no whole name
            seq = [(parts[0], True)] if parts and parts[0] else []
            for p in parts[1:]:
                if p == "..":
                    matched = matches_root(seq, reach=True)
                    if matched:
                        return matched
                    seq = []  # the directory above one the guard cannot name is one it cannot name either
                elif p and p != ".":
                    seq.append((p, False))
            matched = matches_root(seq, reach=False)
            if matched:
                return matched
    return None


def unresolved_root(what, dest, here, assigned=None, whole=False, unpacks=False):
    """The reason the target of a write or a removal can name a protected location through an expansion the guard cannot resolve, else None. whole:
    the command takes away, or links to, everything below it."""
    if DEVICE.match(dest) or ("$" not in dest and "`" not in dest):
        return None
    held = getattr(assigned, "unknown", frozenset())
    marks = [VARIABLE.sub(lambda m: "`" if operated(m) or unknown_name(m, assigned) else m.group(0), dest)]
    if any((m.group(1) or m.group(2)) in held for m in VARIABLE.finditer(dest)):
        marks.append(VARIABLE.sub(lambda m: "`" if operated(m) or (unknown_name(m, assigned) and (m.group(1) or m.group(2)) not in held) else m.group(0), dest))
    for word in (w for marked in dict.fromkeys(marks) for w in with_assigned(marked, assigned)):
        tick()
        at = unresolved_at(word)
        if at is None:
            if word != dest:  # the word as written was judged with the environment's
                if whole or takes_whole(what):
                    root = whole_reach(word, here)
                else:
                    why = glob_root(what, word, here)
                    if why:
                        return why
                    root = protected(resolve(here, word)) or (unpacked_over(what, resolve(here, word)) if unpacks else None)
                if root:
                    return OwnReason("%s on %s would change %s, a protected location (skills, the pack library, credentials), with a value the line gives a variable; "
                                     "write the path out" % (what, dest, root))
            continue
        head = word[:at]
        if not head:  # the value may be a name in the directory the shell is in, or absolute
            meets = tail_meets(word, at)
            root = (whole_reach(".", here) if here != UNKNOWN_DIR else None) or meets
            head = "the directory the shell is in" if root and here != UNKNOWN_DIR and not meets else ""
        elif head.endswith("/"):
            root = whole_reach(head.rstrip("/") or "/", here)
        else:
            root = whole_reach(head + "*", here)
        if root:
            return OwnReason("%s on %s could take in %s, a protected location (skills, the pack library, credentials), through a variable or a substitution the guard "
                             "cannot resolve, read as %s and everything below it; write the path out" % (what, dest, root, head or "any directory"))
        lit = word[:at]  # the directory the value starts in
        if here == UNKNOWN_DIR and not expand_path(lit).startswith("/"):
            continue
        start = resolve(here, (lit.rstrip("/") or "/") if lit.endswith("/") else os.path.dirname(lit) or ".") if lit else here
        climbed = climb_reach(start)
        if climbed:
            return OwnReason("%s on %s could reach %s, a protected location (skills, the pack library, credentials), through a variable or a substitution the guard cannot "
                             "resolve: its value may climb with .. from %s to %s, which holds it; write the path out" % (what, dest, climbed[1], start, climbed[0]))
    return None


def climb_reach(start):
    """(a directory, the protected location it holds) for the first of start and the directories above it, else None: an unresolved value may hold
    `..`."""
    home = os.path.realpath(os.path.expanduser("~"))
    d = start
    while not inside(home, d):
        tick()
        for r in protected_roots():
            if inside(r, d):
                return d, r
        for comps in resource_dirs()[0]:
            found = os.path.join(d, *comps)
            if os.path.isdir(found) and not in_clone(found):
                return d, found
        up = os.path.dirname(d)
        if up == d:
            break
        d = up
    return None


def glob_words(word, here, keep=None):
    """The words the shell makes of a glob word, written as the shell writes them; [] for a word with no glob, or one an expansion builds."""
    out = []
    for c, views in ((c, private_views(w)) for w in extglob_readings(word) for c in dict.fromkeys((expand_path(w, True), expand_path(w, False)))):  # each reading of the word
        if UNKNOWN.search(c) and "$" not in c and "`" not in c:
            for view in views:
                lit, real = glob_head(c, here, view[0])
                before = lit + "/" if lit else "/" if c.startswith("/") else ""
                for got, _ in glob_walk(glob_pattern(c, here, view), keep=keep):
                    tick()
                    out.append(before + got[len(real):].lstrip("/"))
    return out


def unknown_dir_refusal(toks, i):
    """The reason a command run in a directory the guard cannot name is refused, or None: a relative write there could land in the run's record, a
    skills directory or the pack library."""
    for what, dest in write_targets(toks, i):
        if dest and not DEVICE.match(dest) and not dest.startswith(("/", "~", "$", "`")) and not (what.startswith("git ") and dest == "."):
            return OwnReason("%s on %s writes below a directory that a variable, a substitution or a glob built in a cd (or an env -C or a CDPATH), which the guard cannot read, so it cannot tell "
                             "where %s is; write the directory out" % (what, dest, dest))
    return None


def review_refusal(call, depth=0):
    """The reason a call is refused by what the run and the class hold a member to, or None."""
    cwd = call.cwd
    if call.kind == "write":
        fp = call.path
        if not fp:
            return None
        full = os.path.realpath(os.path.join(cwd, fp))
        why = control_refusal(full) or run_dir_refusal(full)
        if why:
            return why
        run = run_dir(os.path.dirname(full)) or run_dir(cwd) or tmp_run(full)
        if CLASS == "read-only" and not run:
            return coded(OwnReason(NO_RUN), "ro-write-outside")
        if run and is_review(run) and not member_space(full, run):
            return coded("under the read-only class only the report and the manifest in OUT, and the temporary directory (TMP), may be written (%s is not)" % fp, "ro-write-outside")
        return None
    if call.kind != "shell":
        return None
    seen, places, runs_git = set(), [], False
    for n, ps, seg, dirs in walk(call.command, cwd):
        toks, i = parsed(seg)
        prog = os.path.basename(toks[i]) if i < len(toks) else ""
        for here in dirs:  # a cd that may not happen leaves several: each is judged
            if (seg, here) in seen:
                continue
            seen.add((seg, here))
            if here == UNKNOWN_DIR:
                why = unknown_dir_refusal(toks, i)
                if why:
                    return why
                continue
            why = review_segment(toks, i, here, seg)
            if why:
                return why
            for text in handed_texts(call.command, seg, toks, i) + xargs_replaced(ps, n) if depth < 3 else ():  # the string is a command line of its own
                why = review_refusal(call._replace(command=text, cwd=here), depth + 1)
                if why:
                    return why
            runs_git = runs_git or prog == "git" or (prog in SHELLS or prog in ("eval", "xargs", "find", "make")) and bool(re.search(r"\bgit\b", seg))
            places += [dest for what, dest in write_targets(toks, i) if dest and GIT_PLACE.search(resolve(here, dest))]
    if places and runs_git:
        return OwnReason("%s is where git reads its configuration or its hooks from, and this command also runs git: what it holds, git would run; write it in a command of its own "
                         "or not at all" % places[0])
    return None


def handed_texts(command, seg, toks, i):
    """The command lines a segment hands a shell, as texts to read again. One a substitution builds is not here: bash_skill_refusal refuses it."""
    out = []
    raw = shell_string(os.path.basename(toks[i]), toks[i + 1:], raw=True) if i < len(toks) else None
    if raw is not None:
        out += with_assigned(as_program(raw), line_assignments(command))
        out += [p for t in with_assigned(raw, line_assignments(command)) for p in as_programs(t)[1:]]
    for text, readable, _ in handed_strings(seg) + program_strings(command, seg):
        if readable:
            out += [p for t in with_assigned(text, line_assignments(command)) for p in as_programs(t)]
    return list(dict.fromkeys(out))


def review_segment(toks, i, here, text=""):
    def reading(run):
        return CLASS == "read-only" or bool(run) and is_review(run)
    prog = os.path.basename(toks[i]) if i < len(toks) else ""
    if toks and text.rstrip()[-1:] in ("<", ">", "|", "&") and redirect_dest(toks, len(toks) - 1) == "":
        return OwnReason("a redirection with no file name left in its command (a substitution or a separator stands where it should be) writes where the guard cannot read; "
                         "write the path out")
    if reading(run_dir(here)):  # what a read-only tool runs or reads its options from is not set by a member
        bad = next((n for n in env_names(toks, i) if restricted_name(n)), None)
        if bad:
            return coded(OwnReason(RESTRICTED_MSG % (bad, bad)), "ro-env-restricted")
    ro = reading(run_dir(here))
    src_last = None  # cp -t DIR SRC: write_targets names SRC too; it is read, not written
    if prog in COPIERS and prog != "rsync" and any(cluster_value(toks[i + 1:], n, "t") is not None or toks[i + 1 + n].startswith("--target-directory") for n in range(len(toks) - i - 1)):
        src_last = (operands(toks[i + 1:]) or [None])[-1]
    for what, braced in write_targets(toks, i):
        for dest in brace_expand(braced):                  # echo x > OUT/{a,../clone/b}: each word it stands for
            tick()
            why = unreadable_target(what, dest, here)
            if why:
                return why
            if ro and not DEVICE.match(dest) and UNKNOWN.search(extglob_as_glob(expand_path(dest) if what in ("git clone", "git init") else expand_path(dest).rpartition("/")[0])):  # a clone or an init makes the whole name: its last word too
                return coded(OwnReason("under the read-only class %s writes through a directory name that a variable, a substitution or a glob builds (%s), which the guard cannot read "
                                       "to tell the clone from OUT; write the path out" % (what, dest)), "ro-write-outside")
            full = resolve(here, dest)
            why = control_refusal(full) or (None if what == "git config" and dest == "." else run_dir_refusal(full))  # git config --list in the run directory reads: its "." is where it was run
            if why:
                return why
            run = run_dir(full if os.path.isdir(full) else os.path.dirname(full)) or run_dir(here) or tmp_run(full)
            if CLASS == "read-only" and not run:
                return coded(OwnReason(NO_RUN), "ro-write-outside")
            if what.split()[0] in DESTRUCTIVE:
                why = run_refusal(full, here)
                if why and not (what == "mv" and fits_beside(move_places(toks[i + 1:]), dest, full, here, lambda p: run_refusal(p, here))):
                    return why
            if run and reading(run) and not DEVICE.match(dest) and not member_space(full, run) and braced != src_last:
                second = what in ("git clone", "git init", "git worktree") and inside(full, os.path.join(os.path.realpath(run), "clone"))  # a second tree made in the clone
                return coded("under the read-only class only OUT and the temporary directory (TMP) are written: nothing in the clone or anywhere else may be changed (%s into %s)"
                             % (what, dest), "ro-second-tree" if second else "ro-write-outside")
    if prog in TOUCHERS or prog == "find":  # the sources of cp, mv and ln, and every file a command takes away, are the run's record too
        rest = toks[i + 1:]
        files = operands(rest, any(os.path.basename(t) == "xargs" for t in toks[:i])) + [t[3:] for t in rest if t.startswith(("if=", "of="))]
        if prog == "find" and not any(t in FIND_ACTIONS for t in rest):
            files = []
        for a in files[:200]:
            why = unreadable_target(prog + " (operand)", a, here, False) or control_refusal(resolve(here, a))
            if why:
                return why
            if prog in DESTRUCTIVE | {"find"}:
                why = run_refusal(resolve(here, a), here)
                if why and not (prog == "mv" and fits_beside(move_places(rest), a, resolve(here, a), here, lambda p: run_refusal(p, here))):
                    return why
    return None


# --- skills: who may change one, and where they live

class MemoryReason(MarshalReason):
    """A refusal about a memory tier: decide() prints it as it is (it carries its own advice)."""


def conf_dirs(P, home):
    """The configuration directories a qargi installation may keep its packs, credentials and install record in."""
    return (P.conf(), os.path.join(P.root(), "config"), os.path.join(home, ".qargi", "config"))


_RESOURCE_DIRS = []
# The directories of Claude Code, held whatever the library says: a definition of that name that is broken does not load, and the roots must not shrink
# with it.
CLAUDE_RESOURCE_DIRS = ((".claude", "skills"), (".claude", "agents")), ("~/.claude/skills", "~/.claude/agents")


def resource_dirs():
    """(project, user, shell): the skills and agents directories the resources of every provider definition name, sealed or not, and
    CLAUDE_RESOURCE_DIRS. project: tuples of path components, found anywhere in a path; user and shell: real paths. Unreadable when the library cannot be
    read."""
    if not _RESOURCE_DIRS:
        provider = _provider()
        home = os.path.expanduser("~")
        project = [tuple(c) for c in CLAUDE_RESOURCE_DIRS[0]]
        user = [os.path.join(home, u[2:]) for u in CLAUDE_RESOURCE_DIRS[1]]
        skipped, shell = [], []
        for name in provider.names():
            try:
                defs = list(provider.definitions_unsealed(name).values())  # unsealed or changed packs too: what they name stays protected
            except Exception as e:
                skipped.append("%s (%s)" % (name, str(e).splitlines()[0][:100] if str(e) else type(e).__name__))
                continue
            for doc in defs:
                res = doc.get("resources")
                for kind in ("skills", "agents"):
                    r = res.get(kind) if isinstance(res, dict) else None
                    r = r if isinstance(r, dict) else {}
                    d, u = r.get("project_dir"), r.get("user_dir")
                    comps = tuple(c for c in os.path.normpath(d).split("/") if c not in ("", ".")) if isinstance(d, str) and d else ()
                    if comps and not d.startswith(("/", "~")) and ".." not in comps and comps not in project:
                        project.append(comps)
                    if isinstance(u, str) and u.startswith("~/") and len(u) > 2 and os.path.join(home, u[2:]) not in user:
                        user.append(os.path.join(home, u[2:]))
                sh = res.get("shell") if isinstance(res, dict) else None
                if isinstance(sh, dict):
                    shell.append(shell_spec(sh, home))
        if skipped:
            raise Unreadable("provider definitions that do not load: %s; the guard cannot tell which skills and agents directories they name, so it cannot tell whether this call "
                             "reaches one; refusing the call until the library is fixed (qargi provider check NAME, or remove the definition)" % "; ".join(skipped))
        _RESOURCE_DIRS.append((project, user, shell))
    return _RESOURCE_DIRS[0]


ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
SHELL_FILE_ENV = ("BASH_ENV",)  # bash reads the file this names before it runs a command line


def shell_spec(sh, home):
    """The parts of a resources.shell; what cannot be one is left out (a directory that is absolute or climbs with .., a name that is no variable)."""
    u, env, dirs, files = sh.get("user_dir"), sh.get("user_dir_env"), sh.get("dirs"), sh.get("file_env")
    base = os.path.join(home, u[2:]) if isinstance(u, str) and u.startswith("~/") and len(u) > 2 and ".." not in u.split("/") else None
    env = env if isinstance(env, str) and ENV_NAME.fullmatch(env) else None
    keep = []
    for d in dirs if isinstance(dirs, list) else ():
        comps = tuple(c for c in os.path.normpath(d).split("/") if c not in ("", ".")) if isinstance(d, str) and d else ()
        if comps and not d.startswith(("/", "~")) and ".." not in comps:
            keep.append("/".join(comps))
    names = tuple(n for n in (files if isinstance(files, list) else ()) if isinstance(n, str) and ENV_NAME.fullmatch(n))
    return base, env, tuple(keep), names


def shell_env_names():
    """The variables the shell setup files are found by: those the definitions name, and SHELL_FILE_ENV."""
    return tuple(n for base, env, dirs, files in resource_dirs()[2] for n in ((env,) if env else ()) + files) + SHELL_FILE_ENV


def shell_setup_roots():
    """The files the shell of a runtime's session reads before each command, below the runtime's own directory and below the one its variable
    names: the hook's environment may differ from the session's."""
    out = set()

    def named(n):
        v = os.environ.get(n) if n else None
        return os.path.abspath(os.path.expanduser(v)) if v else None
    for base, env, dirs, files in resource_dirs()[2]:
        bases = [b for b in (base, named(env)) if b]
        out.update(os.path.join(b, d) for b in bases for d in dirs)
        out.update(f for f in map(named, files) if f and not os.path.isdir(f))
    out.update(f for f in map(named, SHELL_FILE_ENV) if f and not os.path.isdir(f))
    return {os.path.realpath(p) for p in out}


_ROOTS = {}


def protected_roots():
    """Real paths, once per environment."""
    key = tuple(os.environ.get(k) for k in ("HOME", "QARGI_CONF", "QARGI_HOME", "QARGI_STATE", "XDG_CONFIG_HOME") + shell_env_names())
    if key not in _ROOTS:
        _ROOTS[key] = _protected_roots()
    return _ROOTS[key]


def managed_places(P, home):
    """What --managed tells the member, its project and its class by."""
    return {os.path.join(conf, name) for conf in conf_dirs(P, home) for name in ("agents.json", "projects", "roles")} if MANAGED[0] else set()


UNPACKERS = {"tar", "unzip", "patch"}  # what they write is named in a file that the guard does not read


def unpacked_over(what, full):
    """The place of managed_places below the directory full, when `what` unpacks into it, or None."""
    if not MANAGED[0] or what not in UNPACKERS:
        return None
    import paths as P  # protected_roots put the directory on the path
    return next((r for r in sorted(managed_places(P, os.path.expanduser("~"))) if inside(real_dir(r), full) or inside(r, full)), None)


def _protected_roots():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import paths as P  # here, not at the top: an import failure is then a refusal (see main)
    home = os.path.expanduser("~")
    # The library where the data lives, and the default and QARGI_HOME ones beside an override. Of a configuration directory only the credentials, the
    # install records and the secret-scan allowlists: a member may run verbs that change the rest.
    roots = set(resource_dirs()[1]) | {os.path.join(home, ".claude", "plugins")}
    for conf in conf_dirs(P, home):
        roots.update(os.path.join(conf, name) for name in ("packs", "credentials", "install.json", "install.d", "install.lock", "secret-scan", "preferences"))
    roots.update(managed_places(P, home))
    roots.add(os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"), "anthropic"))
    # the installed skills are links into the tool, and a write through such a link resolves here
    installed = P.installed_tool_root()
    if installed:
        roots.add(installed)
    roots.update(render_roots(P, home))
    roots.update(gate_state_roots(P, home))  # a read below it is refused too (Gated)
    roots.update(providers_state_roots(P, home))
    roots.update(feature_roots(P, home))
    roots.update(state_sub("campaigns", P, home))
    roots.update(state_sub("media", P, home))  # a read of media/judge is refused too (Judged)
    roots.update(state_sub("grants", P, home))  # a read below grants/keys is refused too (GrantKeyed)
    roots.update(state_sub("artifacts", P, home))  # a read below it is refused too (Stored)
    roots.update(switch_roots(P, home))
    roots.update(lead_state_roots(P, home))
    roots.update(lead_import_roots(P, home))
    roots.update(saved_runs_roots(P, home))
    roots.update(scrub_ok_roots(P, home))
    roots.update(attempts_roots(P, home))
    roots.update(state_sub("run-owners", P, home))
    roots.update(approved_roots(P, home))
    roots.update(history_roots(P, home))
    roots.update(resume_roots(P, home))
    roots.update(intake_roots(P, home))
    roots.update(backup_roots(P, home))
    roots.update(plans_roots(P, home))
    roots.update(journal_roots(P, home))
    roots.update(memory_roots(P, home))
    roots.update(shell_setup_roots())
    roots.update(lead_roots(home) | lead_files(home))
    lead = lead_files(home)  # the most specific reason first
    return sorted(r for r in {os.path.realpath(r) for r in roots} if r not in lead) + sorted(lead)


LEAD_FILES = (".claude/settings.json", ".claude/settings.local.json", ".claude/CLAUDE.md", ".claude.json", ".claude/commands", ".claude/hooks", ".bashrc", ".bash_profile",
              ".bash_login", ".profile", ".zshrc", ".zshenv", ".zprofile", ".ssh/config", ".ssh/authorized_keys")  # the settings and startup files of the lead's own session


def lead_files(home=None):
    """A hook, a command or a program set in one of these runs in the lead's session (real paths)."""
    home = home or os.path.expanduser("~")
    return {os.path.realpath(os.path.join(home, f)) for f in LEAD_FILES}


def lead_roots(home=None):
    """Git reads them for every repository of the lead, and an alias or a hook path set there runs in the lead's own commands."""
    home = home or os.path.expanduser("~")
    xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    return {os.path.realpath(r) for r in (os.path.join(home, ".gitconfig"), os.path.join(home, ".config", "git"), os.path.join(xdg, "git"), os.path.join(home, ".git"))}


def state_sub(name, P=None, home=None):
    """The directory `name` of the state, in each of the places qargi keeps it, the default beside an override (real paths)."""
    if P is None:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import paths as P
    home = home or os.path.expanduser("~")
    return {os.path.realpath(os.path.join(st, name)) for st in (P.state(), os.path.join(P.root(), "state"), os.path.join(home, ".qargi", "state"))}


def render_roots(P=None, home=None):
    """The renders a runtime loads its skills, tools and members from."""
    return state_sub("render", P, home)


def gate_state_roots(P=None, home=None):
    """The render gate's key, envelopes, journals and held receipts (lib/render_gate.py); a read below it is refused too."""
    return state_sub("render-gate", P, home)


def providers_state_roots(P=None, home=None):
    """The verification records that decide which capabilities of a library runtime count."""
    return state_sub("providers", P, home)


def feature_roots(P=None, home=None):
    """The marshal's record of each open feature."""
    return state_sub("features", P, home)


def lead_state_roots(P=None, home=None):
    """`qargi lead compact-check` reads both to say whether a compact is safe."""
    return state_sub("handoff", P, home) | state_sub("busy", P, home)


def lead_import_roots(P=None, home=None):
    """The record of each import of a lead's state bundle: a step marked done there is one a resumed import skips."""
    return state_sub("lead-state", P, home)


def saved_runs_roots(P=None, home=None):
    """The copies of passed runs that `qargi review apply --from-saved` applies."""
    return state_sub("runs", P, home)


def scrub_ok_roots(P=None, home=None):
    """`qargi review apply` takes a series recorded here as scrubbed."""
    return state_sub("scrub_ok", P, home)


def attempts_roots(P=None, home=None):
    """A change would move the baseline the member's own ref check stands on, or say that the run had ended."""
    return state_sub("attempts", P, home)


def approved_roots(P=None, home=None):
    """`qargi local clean` compares the stored answers with these copies; the answers themselves a member may be able to write."""
    return state_sub("approved", P, home)


def history_roots(P=None, home=None):
    """The history of the whole-suite runs and its logs, the queue of those runs, and the runs made for other hosts."""
    return state_sub("history", P, home) | state_sub("suite-logs", P, home) | state_sub("suite-queue", P, home) | state_sub("suite-remote", P, home)


def resume_roots(P=None, home=None):
    """The verdicts a merge asks for, the push requests with their answers, and the records a re-run completes from."""
    return state_sub("finish-intent", P, home) | state_sub("apply", P, home) | state_sub("push-requests", P, home) | state_sub("task-checks", P, home)


def intake_roots(P=None, home=None):
    """The lead's records of capability needs, of research and of the pack origins' last check."""
    return state_sub("capabilities", P, home) | state_sub("research", P, home) | state_sub("packs", P, home)


def backup_roots(P=None, home=None):
    """A planted or changed backup is what a restore would put back."""
    return state_sub(os.path.join("backups", "checkout"), P, home)


def plans_roots(P=None, home=None):
    """A planted or changed record would tell the lead a wrong story of a plan."""
    return state_sub("plans", P, home)


def switch_roots(P=None, home=None):
    """The per-project `.enabled` switch of the shared-refs backend."""
    return state_sub("marshal", P, home)


def memory_roots(P=None, home=None):
    """A tier placed elsewhere by the project's answers is not guarded."""
    if P is None:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import paths as P
    home = home or os.path.expanduser("~")
    return {os.path.realpath(os.path.join(r, "memory")) for r in (P.root(), os.path.join(home, ".qargi"))}


JOURNAL = "ref-journal.jsonl"
VERIFY_ENV = "verify-env.json"  # the declaration the lead last accepted, which the verify verbs compare the answers with
AUDIT = "audit.log"                                          # the audit log: what the lead's verbs did and by whose words, and the former commits of refs clean accepted
REGISTRY = "local-runs.jsonl"  # it names the temporary directory `qargi local clean` removes for each run


_STATE = {}


def state_dirs(P=None, home=None):
    key = tuple(os.environ.get(k) for k in ("HOME", "QARGI_CONF", "QARGI_HOME", "QARGI_STATE")) if P is None and home is None else None
    if key is not None and key in _STATE:
        return _STATE[key]
    if P is None:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import paths as P
    home = home or os.path.expanduser("~")
    got = {os.path.realpath(st) for st in (P.state(), os.path.join(P.root(), "state"), os.path.join(home, ".qargi", "state"))}
    if key is not None:
        _STATE[key] = got
    return got


STATE_RECORDS = (JOURNAL, REGISTRY, VERIFY_ENV, AUDIT)  # each with its lock and the files named like it


def journal_roots(P=None, home=None):
    """The files of STATE_RECORDS and the lock of each (real paths); rotated and temporary ones are found by journal_sibling."""
    return {os.path.join(st, n) for st in state_dirs(P, home) for r in STATE_RECORDS for n in (r, r + ".lock")}


def journal_sibling(full):
    """The root of STATE_RECORDS when full is a file next to it named like it, else None."""
    for st in state_dirs():
        for n in STATE_RECORDS:
            if os.path.dirname(full) == st and os.path.basename(full).startswith(n):
                return os.path.join(st, n)
    return None


def refusal_text(what, dest, root):
    """The sentence for a refused write: the generic one, or for the render and the marshal's records the reason."""
    if os.path.basename(root).startswith(REGISTRY) and (root in journal_roots() or journal_sibling(root)):
        return MarshalReason("%s on %s would change %s, the lead's registry of local runs (it says which temporary directory `qargi local clean` removes for each run); %s"
                             % (what, dest, root, MARSHAL_NOTE))
    if os.path.basename(root).startswith(VERIFY_ENV) and (root in journal_roots() or journal_sibling(root)):
        return OwnReason("%s on %s would change %s, the declaration of verify.environment the lead last accepted (feature and release verify compare the stored answer with it); "
                         "a member does not write it: propose the answer in your report" % (what, dest, root))
    if os.path.basename(root).startswith(AUDIT) and (root in journal_roots() or journal_sibling(root)):
        return OwnReason("%s on %s would change %s, the audit log of the lead's verbs; a member does not write it (a qargi verb you may run adds its own line)" % (what, dest, root))
    if root in journal_roots() or journal_sibling(root):
        return MarshalReason("%s on %s would change %s, the lead's ref journal of branch moves; %s" % (what, dest, root, MARSHAL_NOTE))
    name = os.path.basename(dest.rstrip("/"))
    if root in feature_roots() and name.startswith(".accepted-"):
        return MarshalReason("%s on %s would change %s, the marshal's acceptance marks (the newest signed record this machine has accepted, "
                             "which a rollback is measured against); %s" % (what, dest, root, MARSHAL_NOTE))
    if root in feature_roots():
        return MarshalReason("%s on %s would change %s, the marshal's record of the open features; %s" % (what, dest, root, MARSHAL_NOTE))
    if root in lead_state_roots():
        return MarshalReason("%s on %s would change %s, where the lead's handoff note and whole-suite runs are recorded (qargi lead compact-check reads them); %s"
                             % (what, dest, root, MARSHAL_NOTE))
    if root in lead_import_roots():
        return OwnReason("%s on %s would change %s, the lead's records of the imports of a lead's state (the steps an import has done, which a resumed import "
                         "skips, and the release records it archived); a member does not write them" % (what, dest, root))
    if root in saved_runs_roots():
        return OwnReason("%s on %s would change %s, the lead's saved copies of passed local runs (review apply --from-saved applies them); "
                         "a member writes only its own OUT" % (what, dest, root))
    if root in scrub_ok_roots():
        return OwnReason("%s on %s would change %s, the lead's record of the series whose declared scrub passed (review apply skips the scrub for a series "
                         "recorded there); a member does not write it" % (what, dest, root))
    if root in attempts_roots():
        return OwnReason("%s on %s would change %s, the lead's lifecycle records of the runs (the snapshots the refs are compared with, what was dispatched and whether it "
                         "ended); a member does not write them" % (what, dest, root))
    if root in state_sub("run-owners"):
        return OwnReason("%s on %s would change %s, the record of which agent works in which run (lib/run_owner.py); a member does not write it" % (what, dest, root))
    if root in approved_roots():
        return OwnReason("%s on %s would change %s, the lead's approved copies of project answers (qargi local clean accepts changed refs by them); a member does not write "
                         "them: propose the answer in your report" % (what, dest, root))
    if root in history_roots():
        return OwnReason("%s on %s would change %s, the lead's history of the whole-suite runs and the review reports, the logs of the runs (qargi history cites them as evidence), "
                         "the queue of the whole-suite runs (qargi suite status reads it) or the runs made for other hosts (qargi suite serve); a member does not write it" % (what, dest, root))
    if root in resume_roots():
        return OwnReason("%s on %s would change %s, the lead's record of a finishing verb or of an apply that a re-run completes from (finish-intent/ and apply/), of a push request and its answers (push-requests/), or of a task check (task-checks/); "
                         "a member does not write it" % (what, dest, root))
    if root in intake_roots():
        return OwnReason("%s on %s would change %s, the lead's records of capability needs, research and pack origins (capabilities/, research/ and packs/ of the state); "
                         "a member does not write them: state a need in your task output" % (what, dest, root))
    if root in backup_roots():
        return OwnReason("%s on %s would change %s, the lead's backups of a checkout's unmanaged files and the record of their archive (backups/checkout/ of the "
                         "state); a member does not write them: report the unmanaged files in your task output" % (what, dest, root))
    if root in plans_roots():
        return OwnReason("%s on %s would change %s, the lead's stored plans (plans/ of the state: qargi plan show prints them, and a stale token's refusal "
                         "reads them); a member does not write them: report the plan and its token in your task output" % (what, dest, root))
    if root in switch_roots() and name.endswith(".suite-signers"):
        return MarshalReason("%s on %s would change %s, the signers of the whole-suite runs on another host (the keys whose runs the owner accepts); %s"
                             % (what, dest, root, MARSHAL_NOTE))
    if root in switch_roots() and name.endswith(".signers"):
        return MarshalReason("%s on %s would change %s, the marshal's allowed signers (the keys whose records are accepted); %s"
                             % (what, dest, root, MARSHAL_NOTE))
    if root in switch_roots():
        return MarshalReason("%s on %s would change %s, the marshal's per-project switch of the shared-refs backend; %s" % (what, dest, root, MARSHAL_NOTE))
    if root in shell_setup_roots():
        return OwnReason("%s on %s would change %s, a file that the shell of the session's runtime reads before each command (an alias, a function or a shell option set there "
                         "changes what every later command does, while the guard judges a command by its text); a member does not change it, propose the change in your report"
                         % (what, dest, root))
    if root in lead_files():
        return OwnReason("%s on %s would change %s, a setting or startup file of the lead's own session (a hook, a command or a program set there runs in the lead's session); "
                         "a member does not change it, propose the change in your report" % (what, dest, root))
    if root in lead_roots():
        return OwnReason("%s on %s would change %s, the lead's own git configuration (git reads it for every repository, so an alias or a hook set there runs in the lead's commands); "
                         "a member does not change it, propose the change in your report" % (what, dest, root))
    if root in memory_roots():
        return MemoryReason("%s on %s would change %s, a memory tier; %s" % (what, dest, root, MEMORY_NOTE))
    if root in gate_state_roots():
        return OwnReason("%s on %s would change %s, the render gate's state (render-gate of the state: its private key, the envelopes, their intent journals "
                         "and held receipts); a member never reads or writes what the gate signs and verifies with: report in your task output what you need, "
                         "and the lead runs the gate" % (what, dest, root))
    if root in render_roots():
        return ("%s on %s would change %s, the render of a project's skills, tools and members that a runtime loads; it is managed by "
                "qargi and changed only by the lead" % (what, dest, root))
    return "%s on %s would change %s, a protected location (skills, the pack library, credentials)" % (what, dest, root)


# --- the signing key: a read of it is refused (a read of the other credentials stays allowed)

_KEY_DIRS = []


def key_dirs():
    """The credentials directories that may hold the lead's signing key, found like the protected roots."""
    if not _KEY_DIRS:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import paths as P
        _KEY_DIRS.append({os.path.realpath(os.path.join(c, "credentials")) for c in conf_dirs(P, os.path.expanduser("~"))})
    return _KEY_DIRS[0]


def is_key(full):
    return os.path.basename(full).startswith(KEY_PREFIXES) and os.path.dirname(full) in key_dirs()


def holds_key(full):
    """True when the real path full is a credentials directory with a signing key in it, or a directory above one."""
    return any(inside(d, full) and has_key_file(d) for d in key_dirs())


def below_key_dir(full):
    """A search that walks down from it reaches the key; one that starts above it, at the home directory, does not name it."""
    return any(full == d and has_key_file(d) for d in key_dirs())


class _StubNames:
    """The plain entries named as an owner's handle file, as keep of glob_walk takes a set of names: `cat DIR/qargi-owner-*` finds them."""
    def __contains__(self, n):
        return n.startswith(OWNER_STUB) and not n.endswith(".pub")


STUB_NAMES = _StubNames()


def near_key(real, linked=False):
    """keep of glob_walk for the key checks: every plain entry of a credentials directory or of one above it; elsewhere only the entries named as
    an owner's handle file."""
    return True if any(inside(d, real) for d in key_dirs()) or near_sealed(real) else STUB_NAMES


def has_key_file(d):
    try:
        return any(n.startswith(KEY_PREFIXES) for n in os.listdir(d))
    except OSError:
        return False


# --- what a member is never handed: the research quote text, the lead's judge state, the artifact store, the render gate's state and the owner's key
# files. A read below one is refused as a read of the signing key is.

_SEALED = []


class Sealed(str):
    """What key_named gives back for a word that reads a sealed directory: the word, marked for the reason (WHAT ends its sentence). PARENT: a
    search, or a word with a variable, that starts at the directory right above reaches it too."""
    WHAT = ""
    PARENT = True
    FILE = False

    @classmethod
    def under(cls, full, q):
        """A path below the directory q (q itself holds no text), or the file q and a temporary file of its making."""
        if not cls.FILE:
            return full != q and inside(full, q)
        return full == q or (os.path.dirname(full) == os.path.dirname(q) and os.path.basename(full).startswith("." + os.path.basename(q) + "."))

    @classmethod
    def there(cls, q):
        return os.path.exists(q) if cls.FILE else os.path.isdir(q)

    @classmethod
    def named(cls, text, q):
        """True when the text of a program names a path of the sealed entry q: below the directory, or the file."""
        return (q in text) if cls.FILE else (q + os.sep in text)

    def refusal(self, prog, tool=None):
        return OwnReason("%s on %s %s" % (tool or prog or "a redirection", self, self.WHAT))


class Quoted(Sealed):
    """A word that reads the research quote text (STATE/research/quotes, reports or cache)."""
    WHAT = ("would read research quote text (research/quotes, reports or cache of the state), or names a path there the guard cannot read to the end; "
            "a member is never handed quote text: report in your task output what you need from the research, and the lead gives you its signals and counts")


class Judged(Sealed):
    """A word that reads the lead's judge state."""
    WHAT = ("would read the lead's judge state (media/judge of the state: the judge salt, the pending files and the judge log), or names a path there the guard "
            "cannot read to the end; a member never reads what the key of a judge's brief is rebuilt from: report in your task output what you need, and the lead "
            "runs the judge's verbs")


class Stored(Sealed):
    """A word that reads the lead's artifact store."""
    WHAT = ("would read the lead's artifact store (artifacts of the state: the objects and their index), or names a path there the guard cannot read to the end; "
            "a member never reads the store: check a pointer with qargi artifact check, which reads no store in a member's run, report the file in your task "
            "output, and the lead imports it and checks it against the store")
    PARENT = False  # the directory above it is the state itself: STATE/$X is no word that reads the store


class GrantKeyed(Sealed):
    """A word that reads a grantee's key below grants/keys of the state."""
    WHAT = ("would read a grantee's key (grants/keys of the state), or names a path there the guard cannot read to the end; a grant is used only by the lead whose key "
            "it names, and a member holds none: report in your task output what you need")


class Gated(Sealed):
    """The key has a reason of its own (GateKeyed)."""
    WHAT = ("would read the render gate's state (render-gate of the state: the envelopes, the intent journals and the held receipt chains), or names a path there "
            "the guard cannot read to the end; a member never reads or writes what the gate signs and verifies with: report in your task output what you need, "
            "and the lead runs the gate")
    PARENT = False  # as for Stored


class GateKeyed(Gated):
    """A word that reads the render gate's private key (STATE/render-gate/gate_ed25519)."""
    WHAT = ("would read the render gate's private key (render-gate/gate_ed25519 of the state), or names a path there the guard cannot read to the end; "
            "a member never reads or writes what the gate signs and verifies with: report in your task output what you need, and the lead runs the gate")
    FILE = True


class OwnerKeyed(Sealed):
    """The file release.sign.key of a project's answers names, or one named as docs/flow/owner-keys-sitting.md names the handle files."""
    WHAT = ("would read an owner key file (the key file release.sign.key of a project's answers names, the directory of the first sitting ~/owner-keys, or a "
            "security key's handle file named qargi-owner-*), or names a path there the guard cannot read to the end; only the owner signs, at their own terminal "
            "(a passphrase-encrypted software key read by a member can be guessed offline): report in your task output what you need")
    FILE = True
    PARENT = False  # the directory above is any directory: a search there is refused only while the key is there (holds_sealed)


class OwnerKeyDir(OwnerKeyed):
    """A word that reads below the directory of the first sitting: the handle files, the public halves and what a recovery wrote."""
    FILE = False


OWNER_STUB = "qargi-owner-"  # the name docs/flow/owner-keys-sitting.md gives the handle files; their public halves end in .pub
OWNER_SITTING = "owner-keys"                                # the directory of the first sitting, below the home


def owner_homes():
    """HOME, and the home of this user's account entry: a ~/ may mean either."""
    homes = {os.path.expanduser("~")}
    try:
        import pwd
        homes.add(pwd.getpwuid(os.getuid()).pw_dir)
    except (ImportError, KeyError):
        pass
    return {h for h in homes if h and h.startswith("/")}


def owner_key_files(P=None):
    """The key of `release sign-tag --key FILE` is recorded nowhere, so a file of another name in another directory is not seen."""
    if P is None:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import paths as P
    out = set()
    homes = owner_homes()
    for c in conf_dirs(P, os.path.expanduser("~")):
        d = os.path.join(c, "projects")
        try:
            names = sorted(n for n in os.listdir(d) if n.endswith(".json"))
        except OSError:
            continue
        for n in names:
            tick()
            try:
                with open(os.path.join(d, n), encoding="utf-8") as f:
                    doc = json.load(f)
            except (OSError, ValueError):
                continue
            rel = doc.get("release") if isinstance(doc, dict) else None
            sign = rel.get("sign") if isinstance(rel, dict) else None
            key = sign.get("key") if isinstance(sign, dict) else None
            if not isinstance(key, str) or "\x00" in key:
                continue
            if key.startswith("/"):
                out.add(os.path.realpath(key))
            elif key.startswith("~/"):
                out.update(os.path.realpath(os.path.join(h, key[2:])) for h in homes)
    return out


def owner_stub(full):
    """Only a file that is there counts, so a word that is text (grep qargi-owner-1 docs) is no read of one."""
    b = os.path.basename(full)
    return b.startswith(OWNER_STUB) and not b.endswith(".pub") and os.path.isfile(full)


def holds_stub(full):
    """True when the real path full is a directory with an owner's handle file in it: a recursive reader or a search named on it reads the file."""
    try:
        return os.path.isdir(full) and any(owner_stub(os.path.join(full, n)) for n in os.listdir(full) if n.startswith(OWNER_STUB))
    except OSError:
        return False


def sealed_dirs():
    """The sealed directories and files (real paths), each with the class of its reason, the quote text first."""
    if not _SEALED:
        found = {}
        for d in ("quotes", "reports", "cache"):
            found.update(dict.fromkeys(state_sub(os.path.join("research", d)), Quoted))
        for q in state_sub(os.path.join("media", "judge")):
            found.setdefault(q, Judged)
        for q in state_sub("artifacts"):
            found.setdefault(q, Stored)
        for q in state_sub(os.path.join("grants", "keys")):
            found.setdefault(q, GrantKeyed)
        for q in state_sub("render-gate"):
            found.setdefault(os.path.join(q, "gate_ed25519"), GateKeyed)
            found.setdefault(q, Gated)
        for q in sorted(owner_key_files()):
            found.setdefault(q, OwnerKeyed)
        for h in sorted(owner_homes()):
            found.setdefault(os.path.realpath(os.path.join(h, OWNER_SITTING)), OwnerKeyDir)
        _SEALED.append(found)
    return _SEALED[0]


def is_sealed(full):
    """The reason class when full lies below a sealed directory or is a sealed file, else None. The directory itself holds no text: ls and cd stay
    allowed."""
    return next((k for q, k in sealed_dirs().items() if k.under(full, q)), None) or (OwnerKeyed if owner_stub(full) else None)


def holds_sealed(full):
    """The reason class when full is a sealed directory or file that is there, or a directory above one, else None."""
    return next((k for q, k in sealed_dirs().items() if inside(q, full) and k.there(q)), None) or (OwnerKeyed if holds_stub(full) else None)


def below_sealed(full):
    """The reason class when a search that walks down from full reaches a sealed directory from where it starts, else None (see PARENT)."""
    return next((k for q, k in sealed_dirs().items() if inside(full, q) or (k.PARENT and full == os.path.dirname(q))), None) or (OwnerKeyed if holds_stub(full) else None)


def near_sealed(real):
    """near_key for the sealed directories."""
    return any(inside(real, q) or inside(q, real) for q in sealed_dirs())


def glob_walk(pattern, here=None, keep=None, missing=False):
    """The paths a glob pattern names, as (the path, its real path), each directory read once. keep(real, linked) says which plain entries a caller
    wants; links are always followed and given. Raises TooBroad past a bound."""
    dirs, links, scanned, found = [GLOB_DIRS], [GLOB_LINKS], [GLOB_ENTRIES], []
    keep = keep or (lambda real, linked: True)

    def looked():
        dirs[0] -= 1
        if dirs[0] < 0:
            raise TooBroad("more than %d directories to read" % GLOB_DIRS)
        tick()

    def follow(p):
        links[0] -= 1
        if links[0] < 0:
            raise TooBroad("more than %d symbolic links to follow" % GLOB_LINKS)
        tick()
        return os.path.realpath(p)

    def walk(base, real, parts, linked=False):
        if not parts:
            found.append((base, real))
            return
        head, rest = parts[0], parts[1:]
        if not has_glob(head):
            if head in (".", ".."):
                walk(os.path.join(base, head), real if head == "." else os.path.dirname(real), rest, linked)
                return
            looked()
            full = os.path.join(real, head)
            try:
                mode = os.lstat(full).st_mode
            except OSError:
                if missing:
                    found.append((os.path.join(base, head, *rest), os.path.normpath(os.path.join(full, *rest))))
                return
            link = stat.S_ISLNK(mode)
            got = follow(full) if link else full
            if not rest or (os.path.isdir(got) if link else stat.S_ISDIR(mode)):
                walk(os.path.join(base, head), got, rest, linked or link)
            return
        looked()
        match = glob_matcher(head)
        if match is None:  # no name is that long
            return
        try:
            it = os.scandir(real)
        except OSError:
            return
        plain = True if rest else keep(real, linked)  # in a directory component every plain directory it matches is gone into
        with it:
            for e in it:
                scanned[0] -= 1
                if scanned[0] < 0:
                    raise TooBroad("more than %d directory entries to read" % GLOB_ENTRIES)
                if not scanned[0] % 256:
                    tick()
                n = e.name
                link = e.is_symlink()
                if link:  # the only entries that can lead elsewhere
                    if not match(n):
                        continue
                    got = follow(os.path.join(real, n))
                    if rest and not os.path.isdir(got):
                        continue
                elif plain is None or not match(n) or (plain is not True and n not in plain):
                    continue
                elif rest and not e.is_dir(follow_symlinks=False):
                    continue
                else:
                    got = os.path.join(real, n)
                walk(os.path.join(base, n), got, rest, linked or link)
    start = "/" if here is None or pattern.startswith("/") else here
    walk(start, real_dir(start) if start.startswith("/") else os.path.realpath(start), [c for c in pattern.split("/") if c])
    return found


_BRACE_WORK = [0]


@functools.cache
def brace_expand(word, limit=MAX_BRACE):
    """One level per pass. Raises TooManyBraces past limit or MAX_BRACE_WORK: a cut list would leave words unchecked."""
    if "{" not in word:
        return (word,)
    words, out = [word], []
    while words:
        tick()
        w = words.pop()
        m = re.search(r"\{([^{}]*,[^{}]*)\}", w)
        if not m:
            out.append(w)
        else:
            words += [w[:m.start()] + alt + w[m.end():] for alt in m.group(1).split(",")]
        if len(words) + len(out) > limit:
            raise TooManyBraces()
    _BRACE_WORK[0] += len(out)
    if _BRACE_WORK[0] > MAX_BRACE_WORK:
        raise TooManyBraces()
    return tuple(out)


TRIMMED = re.compile(r"\$\{\w+(?:%%?|##?)[^{}]*\}")  # a part of the variable's own value
PARAM_HEAD = re.compile(r"\$\{[!#]?(?:-?\w+|[@*#?!$-])(?:\[[^\]]*\])?(?::?[-+=?])?")  # the start of a parameter expansion; its subscript and operator are no glob


UNREAD = re.compile(r"[$`]|[?*+@!]\(")  # what makes a name the guard does not know: a variable, a substitution or an extglob pattern
EXTGLOB = re.compile(r"[?*+@!]\([^()]*\)")  # read as the glob * that holds every name it could stand for


def has_glob(s):
    r"""The same as re.search(r"[*?\\[]", s), which reads a long word slowly."""
    return "*" in s or "?" in s or "[" in s


SET_OPERATION = re.compile(r"([&~|])")  # a character re would read as a set operation in a class


def glob_class(body):
    """The regular expression of a closed bracket class with the text body, as fnmatch.translate writes it."""
    if "-" not in body:
        stuff = body.replace("\\", r"\\")
    else:
        chunks, start = [], 0
        k = 2 if body[:1] == "!" else 1
        while True:
            k = body.find("-", k)
            if k < 0:
                break
            chunks.append(body[start:k])
            start, k = k + 1, k + 3
        if body[start:]:
            chunks.append(body[start:])
        else:
            chunks[-1] += "-"
        merged, cur = [], [[chunks[-1], 0]]  # the chunk being merged into, as [text, offset] pieces, the first piece last
        for prev in reversed(chunks[:-1]):
            top = cur[-1]
            if cur and prev[-1] > top[0][top[1]]:  # an empty range: prev[:-1] + cur[1:]
                top[1] += 1
                if top[1] == len(top[0]):
                    cur.pop()
                if prev[:-1]:
                    cur.append([prev[:-1], 0])
                if not cur:
                    cur = [["", 0]]
            else:
                merged.append("".join(t[o:] for t, o in reversed(cur)))
                cur = [[prev, 0]]
        merged.append("".join(t[o:] for t, o in reversed(cur)))
        stuff = "-".join(c.replace("\\", r"\\").replace("-", r"\-") for c in reversed(merged))
    if not stuff:
        return "(?!)"
    if stuff == "!":
        return "."
    stuff = SET_OPERATION.sub(r"\\\1", stuff)
    if stuff[0] == "!":
        stuff = "^" + stuff[1:]
    elif stuff[0] in ("^", "["):
        stuff = "\\" + stuff
    return "[%s]" % stuff


POSIX_CLASSES = {"alpha": "a-zA-Z", "upper": "A-Z", "lower": "a-z", "alnum": "0-9a-zA-Z", "digit": "0-9", "xdigit": "0-9A-Fa-f", "space": r"\s", "blank": r" \t",
                 "punct": "!-/:-@\\[-`{-~", "graph": "!-~", "print": " -~", "cntrl": r"\x00-\x1f\x7f", "word": r"\w"}
WIDE_CLASSES = {"alpha", "upper", "lower", "alnum", "space", "blank", "punct", "graph", "print", "cntrl", "word"}  # a locale may count characters past ASCII in them


def bash_bracket(pattern, i, ends):
    r"""bash's reading of the bracket at pattern[i] when it differs from fnmatch's: (its regular expression, the index of its closing ]), ("\\[", i)
    for a plain [, else None. It may read more than bash, never less."""
    n, j = len(pattern), i + 1
    neg = j < n and pattern[j] in "!^"
    if neg:
        j += 1
    caret = neg and pattern[i + 1] == "^"
    start = j
    if j < n and pattern[j] == "]":
        j += 1
    forms, walked, dead = False, [], ends.setdefault("dead", set())
    while j < n and pattern[j] != "]":
        if j in dead:  # a scan that found no end went on from here
            j = n
            break
        walked.append(j)
        if pattern[j] == "[" and pattern[j + 1:j + 2] in (":", "=", "."):
            term = pattern[j + 1] + "]"
            e = ends.get(term)
            if e is None or e[0] > j + 2 or -1 < e[1] < j + 2:  # not searched from here, or found before here
                e = ends[term] = (j + 2, pattern.find(term, j + 2))
            if e[1] >= 0:
                forms = True
                j = e[1] + 2
                continue
        j += 1
    if j >= n:
        dead.update(walked)  # each place is walked by one scan that finds no end, so a run of unclosed brackets costs its length
        return r"\[", i  # no ] closes it: a plain [
    if not (forms or caret):
        return None
    if not forms:
        return glob_class("!" + pattern[start:j]), j
    body, items, k, unsure = pattern[start:j], [], 0, False
    while k < len(body):
        if body[k] == "[" and body[k + 1:k + 2] in (":", "=", "."):
            term = body[k + 1] + "]"
            e = body.find(term, k + 2)
            if e >= 0:
                name = body[k + 2:e]
                if body[k + 1] == ":" and name in POSIX_CLASSES and not neg:
                    items.append(POSIX_CLASSES[name] + ("\x80-\U0010ffff" if name in WIDE_CLASSES else ""))
                else:
                    unsure = True
                k = e + 2
                continue
        if k + 2 < len(body) and body[k + 1] == "-" and not (body[k + 2] == "[" and body[k + 3:k + 4] in (":", "=", ".")):
            if body[k] <= body[k + 2]:
                items.append(re.escape(body[k]) + "-" + re.escape(body[k + 2]))
            k += 3
            continue
        items.append(re.escape(body[k]))
        k += 1
    if unsure or neg:
        return ".", j
    return ("[%s]" % "".join(items) if items else "(?!)"), j


def glob_parts(pattern, bash=False):
    """In time linear in the pattern: ("*", "*") for a run of stars, ("text", TEXT), ("one", REGEX) for ? and a bracket. bash: bash's reading of
    the brackets."""
    i, n = 0, len(pattern)
    last = pattern.rfind("]")
    ends = {}  # where each :] =] .] is found after a position (a failed search is not repeated)
    while i < n:
        c = pattern[i]
        if c == "*":
            while i < n and pattern[i] == "*":
                i += 1
            yield "*", "*"
            continue
        if c == "?":
            yield "one", "."
        elif c == "[":
            read = bash_bracket(pattern, i, ends) if bash or pattern[i + 1:i + 2] == "^" else None  # [^...] negates in every shell: fnmatch's set of ^ is never read
            if read:  # bash's syntax, which fnmatch does not know
                regex, i = read
                yield "one", regex
            else:
                j = i + 1
                if j < n and pattern[j] == "!":
                    j += 1
                if j < n and pattern[j] == "]":
                    j += 1
                if last < j:  # no ] after it closes it: a plain [
                    yield "one", r"\["
                else:
                    e = pattern.find("]", j)
                    yield "one", glob_class(pattern[i + 1:e])
                    i = e
        else:
            k = i
            while k < n and pattern[k] not in "*?[":
                k += 1
            yield "text", pattern[i:k]
            i = k
            continue
        i += 1


def glob_translate(pattern, bash=False):
    """(the regular expression of a glob pattern, the fewest characters a name it matches has), in time linear in the pattern: fnmatch.translate
    looks for the ] of every [ to the end, which made a word of open brackets quadratic."""
    parts, stars, least = [], [], 0
    for kind, value in glob_parts(pattern, bash):
        if kind == "*":
            stars.append(len(parts))
            parts.append("*")
        elif kind == "text":
            parts.append(re.escape(value))
            least += len(value)
        else:
            parts.append(value)
            least += 1
    if not stars:
        return r"(?s:%s)\Z" % "".join(parts), least
    out = parts[:stars[0]]
    for a, b in zip(stars, stars[1:]):
        out += ["(?>.*?"] + parts[a + 1:b] + [")"]
    out += [".*"] + parts[stars[-1] + 1:]
    return r"(?s:%s)\Z" % "".join(out), least


def glob_matcher(pattern):
    """The match function of a glob pattern for one name: true when fnmatch or bash matches it. None when the pattern needs more characters than
    any name has."""
    return _glob_matcher(pattern, _QUOTED_LEAD[0])


@functools.lru_cache(maxsize=1024)
def _glob_matcher(pattern, lead):
    """lead: a text of the call escaped or quoted what follows a [, so a leading ^ or ! may be a literal."""
    tick()
    readings = [glob_translate(p, bash) for p, bash in glob_readings(pattern, lead)]
    found = [re.compile(regex).match for regex, least in dict.fromkeys(readings) if least <= NAME_MAX]
    if not found:
        return None
    if len(found) == 1:
        return found[0]
    return lambda name: next((m for m in (f(name) for f in found) if m is not None), None)


def glob_readings(pattern, lead=False):
    """[(pattern, bash)] the guard reads a glob pattern as: the words carry no backslash, so a bracket may stand for more than one set, and each is
    read."""
    out = [(pattern, False)]
    if "[" in pattern and any(c in pattern for c in "^:=."):
        out.append((pattern, True))
    lit = caret_hyphens(pattern) if "[^" in pattern and "-" in pattern else None
    if lit and lit != pattern:
        out.append((lit, True))
    if lead and ("[^" in pattern or "[!" in pattern):
        lit = LEAD_MEMBER.sub(r"[\\\1", pattern)
        out += [(lit, False), (lit, True)]
    return out


LEAD_MEMBER = re.compile(r"\[([!^])")  # a ^ or ! that follows a [, read as a member behind a backslash


def caret_hyphens(pattern):
    """pattern with every hyphen of each bracket that starts with ^ moved to the end of the bracket, where it is a literal -."""
    out, k, n = [], 0, len(pattern)
    while k < n:
        tick() if not k % 4096 else None
        if pattern.startswith("[^", k):
            j = k + 2 + (pattern[k + 2:k + 3] == "]")
            e = pattern.find("]", j)
            body = pattern[k + 2:e] if e >= 0 else ""
            if e >= 0 and "-" in body and not re.search(r"\[[:=.]", body):
                out.append("[^" + body.replace("-", "") + "-]")
                k = e + 1
                continue
        out.append(pattern[k])
        k += 1
    return "".join(out)


def glob_match(name, pattern):
    """fnmatch.fnmatchcase for a name of a directory entry, in time linear in the pattern."""
    match = glob_matcher(pattern)
    return match is not None and match(name) is not None


def extglob_as_glob(b):
    """Whether or not the line turns extglob on; nested patterns innermost first."""
    if "(" not in b:
        return b
    for _ in range(8):
        c = EXTGLOB.sub("*", b)
        if c == b:
            break
        b = c
    return b


def extglob_readings(word):
    """The word as written and, with an extglob pattern, with each one read as *: with extglob on, bash also matches a name that starts with a dot."""
    g = extglob_as_glob(word)
    return (word,) if g == word else (word, g)


def unresolved_directory(b):
    """True when the last component of b starts with the key's name prefix and an earlier one is not known: it could be a credentials directory."""
    head, sep, base = b.rpartition("/")
    return bool(sep) and base.startswith(KEY_PREFIXES) and ("$" in head or "`" in head or head.count(")") > head.count("(") or head.count("}") > head.count("{"))


@functools.cache
def key_named(word, here, recursive, assigned=None):
    """The signing key (or, for a recursive reader, a directory holding it) that one shell word stands for, else None: variables, braces, globs and
    links resolved, options and program text included. A sealed directory is given back as its Sealed class."""
    tick()
    cands = {word, word.lstrip("<"), re.sub(r"^(?:\d+|&)?[<>]+[&|]?", "", word), word.split("=", 1)[-1]}  # 3<key, <key, <>key, <&key
    if word.startswith("-") and not word.startswith("--"):
        cands.add(word[2:])
    for c in list(cands):  # the elements of an array literal are words to glob
        inner = c.strip("()")
        if inner != c:
            cands |= {inner, re.sub(r"^\[[^\]]*\]=", "", inner), inner.rsplit("=", 1)[-1]}
    reads = getattr(assigned, "reads", None) or {}
    if assigned or reads:  # the word is read as each value the line gives the variable too, also one it makes unknown (Assigned.reads)
        cands |= {v for c in cands for t in (assigned, reads) for v in with_assigned(c, t)}
    unsure = set()  # a name the line makes unknown could name any directory, whatever the environment says
    if assigned is not None:  # $d as $-d: a word no environment expands, judged as a variable that is not set
        unsure = {VARIABLE.sub(lambda m: re.sub(r"^\$\{?", r"\g<0>-", m.group(0)) if unknown_name(m, assigned) else m.group(0), c) for c in cands} - cands
        cands |= unsure
    for c in cands:
        if not c or c.startswith("-"):
            continue
        followed = ((with_assigned(c, assigned) != [c] or with_assigned(c, reads) != [c])  # the values the line gives are candidates themselves, and are judged as the real path
                    and not any(unknown_name(m, assigned) for m in VARIABLE.finditer(c)))  # unless the line makes the name unknown too
        texts = dict.fromkeys(expand_path(c, lit) for lit in (True, False))  # one text when no value holds a pattern character: its braces count once (MAX_BRACE_WORK)
        readings = dict.fromkeys(b for e in texts for b in brace_expand(e))
        views = private_views(c)
        for b in readings:  # the values as names (MASKED) and as the patterns an unquoted expansion makes
            shown = word if c in unsure else views[-1][0](b)  # the word as the member wrote it
            if not followed and unresolved_directory(b):
                return shown  # a name that starts with marshal_ after a directory the guard cannot name
            m = UNREAD.search(b)
            if m:  # what it stands for is not known, and a name there could be the key
                head = b[:m.start()].rpartition("/")[0]
                for name, pattern in views:
                    if has_glob(head):  # any directory the glob matches could be the credentials directory
                        dirs = [real for _, real in glob_walk(pattern(head), here, near_key)]
                    else:
                        dirs = [resolve(here, name(head) + "/" if head or b.startswith("/") else ".")]
                    if any(below_key_dir(x) for x in dirs):
                        return shown
                    kind = next(filter(None, map(below_sealed, dirs)), None)
                    if kind:
                        return kind(shown)  # the name it builds could be a quote or the judge salt
            b = extglob_as_glob(b)
            if "${" in b:
                base = os.path.basename(TRIMMED.sub("x", b))  # the * and the / of ${f%%:*} belong to the pattern, not to the path
                if bool(recursive) or base.startswith(KEY_PREFIXES) or re.search(r"[*?\[]", PARAM_HEAD.sub("${x", base)):  # parameters are no globs; a default word after an operator still is one
                    return shown  # a directory the guard cannot read could be the credentials directory
            plain = re.sub(r"/(?:\./)+", "/", re.sub(r"/{2,}", "/", b)) if "//" in b or "/./" in b else b  # dir//key and dir/./key are the path dir/key
            for name, pattern in views:
                if any(d + os.sep + k in name(plain) for d in key_dirs() for k in KEY_PREFIXES):  # a path inside text, e.g. python -c "open('...')"
                    return shown
                kind = next((k for q, k in sealed_dirs().items() if k.named(name(plain), q)), None)
                if kind:
                    return kind(shown)
                paths = [real for _, real in glob_walk(pattern(b), here, near_key)] if has_glob(b) else []  # every link it matches, and the plain entries near the key
                for full in [resolve(here, name(b))] + paths:
                    if is_key(full) or (recursive == "tree" and holds_key(full)) or (recursive == "below" and below_key_dir(full)):
                        return shown
                    kind = is_sealed(full) or (recursive in ("tree", "below") and holds_sealed(full)) or (recursive == "below" and below_sealed(full))
                    if kind:
                        return kind(shown)
    return None


def key_unsure_text(prog, word):
    """The refusal of a word the guard cannot read to the end: a variable, a substitution or an extglob pattern where the name could lead into a credentials directory."""
    return MarshalReason("%s on %s: the guard cannot tell what the variable, substitution or pattern in this word names, so it cannot rule out the lead's signing key "
                         "(credentials/%s*, credentials/%s*); write the name out in the command (a literal path such as credentials/other.token, no variable or substitution in or after the "
                         "directory), or report what you need in your task output" % ((prog or "a redirection", word) + KEY_PREFIXES))


def key_refusal_text(prog, word, tool=None):
    return MarshalReason("%s on %s would read the marshal's signing key (credentials/%s*) or a grantee's key (credentials/%s*); %s" % (tool or prog or "a redirection", word, KEY_PREFIXES[0], KEY_PREFIXES[1], KEY_NOTE))


KEY_SEARCHERS = {"grep", "egrep", "fgrep", "rg", "ag", "find"}  # these walk down from the path they are given: only the credentials directory itself reaches the key, a search above it is one of everything else


def operand_positions(words):
    """The indexes in words of the operands, as operands() takes them."""
    out, k = [], 0
    while k < len(words):
        t = words[k]
        if BARE_REDIR.match(t):
            k += 2
            continue
        if not t.startswith("-") and not LEADING_REDIR.match(t) and not REDIR.match(t):
            out.append(k)
        k += 1
    return out


def key_destinations(prog, toks, i):
    """The indexes of the words that only say where a copy, a move, a link or an extraction puts its files: a directory above the credentials
    directory is written to there, not read."""
    rest = toks[i + 1:]
    out = set()
    if prog in COPIERS or prog in KEY_LINKERS or prog == "cp":
        targeted = False
        for k, t in enumerate(rest):
            m = re.match(r"^-[A-Za-z0-9]*?t(.*)$", t) if prog != "rsync" and t.startswith("-") and not t.startswith("--") else None
            if m or t == "--target-directory" or t.startswith("--target-directory="):
                out.add(i + 1 + k if (m and m.group(1)) or "=" in t else i + 2 + k)  # -tDIR and --target-directory=DIR are one word, -t DIR and -rt DIR two
                targeted = True
        pos = operand_positions(rest)
        if pos and not targeted:
            out.add(i + 1 + pos[-1])
    elif prog in TARS and tar_extracts(rest):
        for k, t in enumerate(rest):
            if t in ("-C", "--directory"):
                out.add(i + 2 + k)
            elif t.startswith("--directory=") or (t.startswith("-C") and len(t) > 2 and not t.startswith("--")):
                out.add(i + 1 + k)
    return out


def key_read(toks, i, here, assigned=None):
    """The reason a Bash segment reads the lead's signing key, or None: any word that names it, whatever the program, also before it or with no
    program at all. The operands of ls, stat and test are not read, a redirection in front of them is."""
    prog, rest = (os.path.basename(toks[i]), toks[i + 1:]) if i < len(toks) else ("", [])
    mode = False
    if prog in KEY_SEARCHERS:
        mode = "below" if prog != "find" or any(t in FIND_ACTIONS for t in rest) else False
    elif prog in KEY_RECURSIVE or prog in KEY_LINKERS or (prog == "cp" and any(LINK_FLAGS.match(t) or t in ("--symbolic-link", "--link") for t in rest)):
        mode = "tree"
    skip = key_destinations(prog, toks, i) if mode == "tree" else set()
    for k, t in enumerate(toks[:i] if prog in KEY_METADATA else toks):
        tick()
        if k in skip:
            continue
        named = key_named(t, here, mode, assigned)
        if isinstance(named, Sealed):
            return named.refusal(prog)
        if named:
            return key_unsure_text(prog, named) if UNREAD.search(named) or unresolved_directory(named) else key_refusal_text(prog, named)
    return None


def in_clone(full):
    """A skills directory in the clone is the work product. Call it only with a resolved path: a symbolic link in the clone leads out of it."""
    run = run_dir(os.path.dirname(full)) or run_dir(full)
    return bool(run) and inside(full, os.path.join(os.path.realpath(run), "clone"))


@functools.cache
def protected(full, destructive=False):
    """The protected location a real path belongs to, or None. destructive: also when the path is a directory that holds one, at any depth."""
    for r in protected_roots():
        if inside(full, r) or (destructive and inside(r, full)):
            return r
    j = journal_sibling(full)
    if j:
        return j
    if in_clone(full):  # after the named roots: a link in the clone that leads to one was resolved and is denied above
        return None
    parts = full.split(os.sep)
    for comps in resource_dirs()[0]:  # a project's installed skills and member definitions, which hold the hook that guards a member
        n = len(comps)
        if any(tuple(parts[k:k + n]) == comps for k in range(len(parts) - n + 1)):
            return "/".join(comps)
        # rm -rf .claude, with .claude/skills in it
        if destructive and any(tuple(parts[-m:]) == comps[:m] and os.path.isdir(os.path.join(full, *comps[m:])) for m in range(1, n)):
            return "/".join(comps)
    return holds_resource(full) if destructive else None  # the skills directory below it goes with it


_HOLD = [HOLD_DIRS]  # the directories holds_resource may still look into for this call (clear_caches)


def holds_resource(full):
    """The first project's skills or agents directory below the real directory full that is not in a run's clone, else None. Links are not
    followed: rm and mv take the link. Raises TooDeep past HOLD_DIRS or for a directory it cannot read."""
    if not os.path.isdir(full) or os.path.islink(full):
        return None
    heads = {}
    for comps in resource_dirs()[0]:
        heads.setdefault(comps[0], []).append(comps[1:])
    todo = [full]
    while todo:
        d = todo.pop()
        _HOLD[0] -= 1
        if _HOLD[0] < 0:
            raise TooDeep("more than %d directories below %s" % (HOLD_DIRS, full))
        tick()
        try:
            with os.scandir(d) as it:
                for e in it:
                    if not e.is_dir(follow_symlinks=False):
                        continue
                    for rest in heads.get(e.name, ()):
                        found = os.path.join(e.path, *rest)
                        if os.path.isdir(found) and not in_clone(found):
                            return found
                    if not (e.name == "clone" and is_run(d)):
                        todo.append(e.path)
        except FileNotFoundError:
            continue  # gone since it was listed: it holds nothing any more
        except OSError as err:
            raise TooDeep("%s: %s" % (d, err.strerror or err), unreadable=True)
    return None


def skill_refusal(call):
    """The reason a call would change a skill, or None."""
    fp = call.path
    if call.kind == "write":
        root = protected(resolve(call.cwd, fp)) if fp else None
        if root:
            return refusal_text(call.name, fp, root)
        return many_names(call.name, fp, os.path.join(call.cwd, os.path.expanduser(fp))) if fp else None  # a second name of a file is that file (hard_linked)
    if call.kind in ("read", "search"):  # the signing key, alone or in a directory the search reaches
        full = resolve(call.cwd, fp) if fp else ""
        kind = full and (is_sealed(full) or (call.kind == "search" and (below_sealed(full) or holds_sealed(full))))
        if kind:
            return kind(fp).refusal(call.name)
        return key_refusal_text(call.name, fp) if full and (is_key(full) or (call.kind == "search" and below_key_dir(full))) else None
    if call.kind != "shell":
        return None
    masked = mask_data(call.command)
    why = bash_skill_refusal(masked, call.cwd, 0)
    if getattr(why, "code", None) == "member-lead-verb":  # read the line once more as text (mask_text), for that verb alone
        text = mask_text(call.command)
        if text not in (call.command, masked) and bash_skill_refusal(masked, call.cwd, 0, verbs=False) is None and bash_skill_refusal(text, call.cwd, 0) is None:
            why = None
    return why or separator_path_refusal(call.command, call.cwd)


SEPARATOR_WORD = re.compile(r"[;|&\n]")
WORD_QUOTING = re.compile(r"[\"'\\]")


def separator_path_refusal(command, here):
    """The backstop of the plain split, which never sees a path with a quoted ; | & or newline whole: such a word that resolves into a protected
    location or names the signing key is refused."""
    if not WORD_QUOTING.search(command) or not SEPARATOR_WORD.search(command):
        return None
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=True)  # the redirection operators are words of their own: `x>"a;b"` is x, >, a;b
        lex.whitespace_split, lex.commenters = True, ""
        words = set(lex)
    except ValueError:  # an open quote (an apostrophe in a heredoc body): the quoted strings alone
        words = {a or b for a, b in re.findall(r"'([^']*)'|\"([^\"]*)\"", command)}
    for w in words:
        tick()
        if len(w) > 4096 or not SEPARATOR_WORD.search(w):
            continue
        full = resolve(here, w)
        root = protected(full)
        if root:
            return refusal_text("a command", w, root)
        if is_key(full) or below_key_dir(full):
            return key_refusal_text("", w, "a command")
        kind = is_sealed(full) or below_sealed(full)
        if kind:
            return kind(w).refusal("", "a command")
    return None


def names_lead(t, name="QARGI_LEAD"):
    """Also QARGI_LEAD+=x, -u QARGI_LEAD, --unset=QARGI_LEAD and the bare name."""
    lhs, _, rhs = t.partition("=")
    return lhs.rstrip("+") == name or (lhs in ("--unset", "-u") and rhs == name) or t == "-u" + name


def lead_refusal(toks, i):
    """The reason a segment sets or unsets QARGI_LEAD or QARGI_INSTANCE, or None."""
    prog, rest = (os.path.basename(toks[i]), toks[i + 1:]) if i < len(toks) else ("", [])
    if "QARGI_LEAD" in env_names(toks, i) or any(names_lead(t) for t in toks[:i + 1]) or (prog in LEAD_BUILTINS and any(names_lead(t) for t in rest)):
        return MarshalReason("setting or unsetting QARGI_LEAD changes who the lead is and is not available to an agent; " + MARSHAL_NOTE)
    if "QARGI_INSTANCE" in env_names(toks, i) or any(names_lead(t, "QARGI_INSTANCE") for t in toks[:i + 1]) or (prog in LEAD_BUILTINS and any(names_lead(t, "QARGI_INSTANCE") for t in rest)):
        return MarshalReason("setting or unsetting QARGI_INSTANCE changes which qargi instance the lead's records name, as QARGI_LEAD changes who the lead is, and is not available to an agent; " + MARSHAL_NOTE)
    if MEMBER_MARK in env_names(toks, i) or any(names_lead(t, MEMBER_MARK) for t in toks[:i + 1]) or (prog in LEAD_BUILTINS and any(names_lead(t, MEMBER_MARK) for t in rest)):
        return MarshalReason("setting or unsetting %s removes the mark that tells the marshal a member is running, so that its commands renew nothing, and is not available to an agent; %s"
                             % (MEMBER_MARK, MARSHAL_NOTE))
    return None


def bash_skill_refusal(command, here, depth, outer=None, verbs=True):
    joined = ansi_c(command.replace("\\\n", ""))  # a line continuation joins the lines, as in segments()
    if word_then_subst(HANDOFF_SUBST, joined):
        return MarshalReason("qargi marshal handoff with a command substitution in its arguments could be given --write, which writes a file and is not available to an agent; %s"
                             % MARSHAL_NOTE)
    if word_then_subst(PROJECT_SET_SUBST, joined):
        return "qargi project set with a command substitution in its arguments takes a path the guard cannot read, which could be a models answer, and is not available to an agent"
    if word_then_subst(AUDIT_SUBST, joined):
        return "qargi skill accept (packs_audit.py with a command substitution in its arguments could be `store`) changes a skill and is not available to an agent"
    seen, unread_text, frags = set(), None, fragments(command)  # the (text, directory) pairs judged; the refusal of an unreadable program text, given when nothing else in the line is refused
    assigned = join_assignments(outer, line_assignments(command))  # the variables the line sets, and the line that handed it this text
    for n, ps, seg, dirs in walk(command, here, assigned):
        toks, i = parsed(seg)
        if any(t.startswith("QARGI_NESTED=") for t in toks[:i]):
            return "setting QARGI_NESTED skips a plan-token check and is not available to an agent"
        prog, rest = (os.path.basename(toks[i]), toks[i + 1:]) if i < len(toks) else ("", [])
        why = lead_refusal(toks, i)
        if why:
            return why
        if "QARGI_NESTED" in env_names(toks, i):             # export|declare|typeset|readonly|local NAME, printf -v NAME, read NAME
            return "setting QARGI_NESTED skips a plan-token check and is not available to an agent"
        for at in dirs:  # a cd that may not happen leaves several directories: each is judged
            if (seg, at) in seen:
                continue
            seen.add((seg, at))
            if at == UNKNOWN_DIR:
                why = unknown_dir_refusal(toks, i)
                if why:
                    return why
                continue
            joined = xargs_joined(ps, n, toks, i)
            if joined is not None:  # xargs cut from its replacement or program by a quoted separator: read whole as well
                why = bash_skill_refusal(joined, [at], depth, assigned, verbs)
                if why:
                    return why
            if i < len(toks) and prog not in ("cd", "pushd", "popd"):
                why = skill_verb(prog, rest, via_xargs=any(os.path.basename(t) == "xargs" for t in toks[:i]), here=at, exe=toks[i],
                                 quoted_ops=quoted_operator(seg), xargs_rep=xargs_replace_of(toks, i), braces=seg not in frags,
                                 path=[d for t in toks[:i] if t.startswith("PYTHONPATH=") for d in t[len("PYTHONPATH="):].split(":")]) if verbs else None
                if why:
                    return why
                inner = shell_string(prog, rest) if depth < 3 else None
                if inner is not None:
                    inner += " ; " + " ; ".join(p.text for p in ps[n + 1:n + 201]).replace('"', " ").replace("'", " ")  # a `;` inside the quoted string split it: read the pieces that follow as part of it
                    why = bash_skill_refusal(inner, [at], depth + 1, assigned, verbs)
                    if why:
                        return why
                    for kept in as_programs(shell_string(prog, rest, raw=True))[1:]:  # and with its quotes kept, as the inner shell cuts it
                        why = bash_skill_refusal(kept, [at], depth + 1, assigned, verbs)
                        if why:
                            return why
                why = session_refusal(prog, rest)
                if why:
                    return why
                for text, readable, what in handed_strings(seg) + program_strings(command, seg):  # read as sh -c reads its string
                    if readable is None:  # a program text that runs or writes what the guard cannot read: refused after the rest of the line
                        unread_text = unread_text or OwnReason("%s runs a command or writes a file that the guard cannot read (%s), so it is not available to an agent; "
                                                     "write the command or the path out in the program, or write the program to a file with your file tool and "
                                                     "run that file" % (what, text))
                        continue
                    if not readable:
                        return OwnReason("%s hands a shell a command line that a command substitution builds (%s), which the guard cannot read, so it is not "
                                         "available to an agent; write the command out, or single-quote it so that the substitution runs inside the string" % (what, text))
                    if depth >= 3:
                        return OwnReason("%s hands a shell a command line more than three shells deep, which the guard does not read, so it is not available to an "
                                         "agent; write the command out" % what)
                    for t in with_assigned(text, assigned):  # a name the line does not give stays a word the rules read as unknown
                        for p in as_programs(t):
                            why = bash_skill_refusal(p, [at], depth + 1, assigned, verbs)
                            if why:
                                return why
                if prog in SHELLS or prog in SOURCES:  # its program on its standard input, or in a file this line writes: read what the line shows of it
                    fed, unread = program_fed(ps, n, at)
                    if unread or (fed and depth >= 3):
                        return fed_refusal(prog, unread or "a program nested more than three shells deep")
                    if xargs_replace_of(toks, i) == "" and shell_string(prog, rest) is not None:
                        # one it cannot read could stand in any word
                        return OwnReason("%s -c behind xargs with a replacement string the guard cannot read (one of -I, -J, -i or --replace with any character but "
                                         "letters, digits, _ @ %% + . , : = ^ and the pair {}, or - first, or set in an option cluster) puts each line of its input into the "
                                         "command line where the guard cannot follow it, and that could make a lead's verb, so it is not available to an agent; "
                                         "use a plain replacement string such as -I{}" % prog)
                    for text in fed + xargs_replaced(ps, n):  # and the -c string behind xargs -I with each item of the input in it
                        for p in as_programs(text):
                            why = bash_skill_refusal(p, [at], depth + 1, assigned, verbs)
                            if why:
                                return why
            elif i >= len(toks) and depth < 3:  # what the words hand on all the same (parallel ::: CMD, PAGER=CMD)
                for text, readable, what in handed_strings(seg):
                    if readable is None:
                        unread_text = unread_text or OwnReason("%s runs a command that the guard cannot read (%s), so it is not available to an agent; write the "
                                                               "command out" % (what, text))
                    for t in with_assigned(text, assigned) if readable else ():
                        for p in as_programs(t):
                            why = bash_skill_refusal(p, [at], depth + 1, assigned, verbs)
                            if why:
                                return why
            readings = wrapper_readings(seg)
            if len(readings) > MAX_READINGS:
                return OwnReason("a command whose wrapper options can be read in more than %d ways (options the guard cannot read, values that read as redirections) "
                                 "is not available to an agent; write the command with fewer of them or in parts" % MAX_READINGS)
            for alt in readings:  # a wrapper's option the guard cannot read may take the next word: that reading is judged too
                if depth >= 3:  # each such option, like each nested shell, is one reading deeper
                    unread, valued = _parsed(seg)[2:]
                    return OwnReason("the wrapper option %s, %s, is not available to an agent after three such options or nested shells (each such option is read "
                                     "both ways, one reading deeper); write the command with fewer of them or in parts"
                                     % (toks[(unread or valued)[0]], "which the guard cannot read (it may take the next word as its value, which changes what the program is)"
                                        if unread else "whose value the guard cannot read (it reads as a redirection, so the value may be that word or a later one, "
                                        "which changes what the program is)"))
                why = bash_skill_refusal(alt, [at], depth + 1, assigned, verbs)
                if why:
                    return why
            why = protected_write(toks, i, at, assigned) or key_read(toks, i, at, assigned)  # redirections alone, or in front of a program, write and read too
            w = next((k for k in range(min(i, len(toks))) if os.path.basename(toks[k]) in KEY_WHOLE and not assignment(toks[k])), None)
            if not why and w is not None:
                why = key_read(toks, w, at, assigned)  # and with the wrapper as the program: an option of its own can name the key
            if why:
                return why
    return unreadable_project_verb(command) or unread_text


def lex(seg):
    """Notes the text (note_quoted_lead) on every call, cached or not."""
    note_quoted_lead(seg)
    return _lex(seg)


@functools.cache
def _lex(seg):
    """The words of a command segment as the shell would cut them, each with whether the shell expands it: [(word, bool)]."""
    seg = ansi_c(seg)
    out, cur, expands, started, quote, k = [], [], False, False, "", 0
    while k < len(seg):
        c = seg[k]
        if quote == "'":
            if c == "'":
                quote = ""
            else:
                cur.append(c)
        elif c == "\\" and k + 1 < len(seg):
            k += 1
            if quote == '"' and seg[k] not in '$`"\\':
                cur.append("\\")
            cur.append(seg[k])
        elif c == "'" and quote == "":
            quote, started = "'", True
        elif c == '"':
            quote, started = ("" if quote else '"'), True
        elif c in "$`":
            cur.append(c)
            expands = True
        elif quote == "" and c in UNREADABLE:
            cur.append(c)
            expands = True
        elif quote == "" and c.isspace():
            if cur or started:
                out.append(("".join(cur), expands))
            cur, expands, started = [], False, False
        else:
            cur.append(c)
        k += 1
    if cur or started:
        out.append(("".join(cur), expands))
    return tuple(out)


def unreadable_project_verb(command):
    """The reason a command runs a `project` verb the guard could not read, or None: a quote, a substitution, xargs, a brace or a glob can hide
    which one it is or what it is given."""
    seen = set()
    for seg in segments(command):
        tick()
        if seg in seen:
            continue
        seen.add(seg)
        forms = [seg]
        if any(os.path.basename(w) in SHELLS or w == "eval" for w, _ in lex(seg)):
            forms.append(re.sub(r"[\\'\"]", "", seg))
        for form in forms:
            words = lex(form)
            names = [re.sub(r"[)`;&]+$", "", w) for w, _ in words]
            expands, xargs = any(e for _, e in words), False
            for k, w in enumerate(names):
                tick()
                if os.path.basename(w) in ("project", "project.sh"):
                    rest = []  # the first three words after it that are no option
                    for j in range(k + 1, len(names)):
                        if not names[j].startswith("-"):
                            rest.append((names[j], words[j][1]))
                            if len(rest) == 3:
                                break
                    named = [n for n, _ in rest if n in PROJECT_VERBS]
                    if (named or (rest and rest[0][1])) and (expands or xargs):
                        return ("qargi project %s with a variable, a substitution, a brace, a glob or xargs in the command takes words the guard cannot read, and project set of a models answer, "
                                "project init and project link are not available to an agent" % (named[0] if named else "(a verb the shell builds)"))
                xargs = xargs or os.path.basename(w) == "xargs"
    return None


def quoted_string(t):
    """True when the word t reads as a redirection but must have been quoted: it holds a blank or a separator after the operator, where the shell
    would cut an unquoted word."""
    m = LEADING_REDIR.match(t)
    return is_redirection(t) and bool(m and re.search(r"[\s;|&]", t[m.end():]))


def shell_string(prog, rest, raw=False):
    """The command text a shell is given to run (sh -c STRING, eval STRING), or None. raw keeps the quotes in it; without raw they are dropped,
    which is conservative."""
    if prog == "eval":
        text = " ".join(rest)
    elif prog in SHELLS:
        c = next((k for k, t in enumerate(rest) if SHELL_C.match(re.split(r"[<>]", t)[0])), None)  # or -c>/dev/null (read_options: not readable)
        if c is None:
            return None
        k, ends, readable, _ = read_options(prog, rest)
        if readable and "c" in ends:  # the string is the first word past the options, not the word after -c
            text = " ; ".join([t for t in rest[c + 1:k] if quoted_string(t)] + [" ".join(rest[k:])])  # empty when no word follows: the string is in the pieces that follow (bash -c$(true) STRING)
        elif readable:
            text = " ".join(rest[c + 1:])
        else:  # any word after -c may be the string, so each is read as a command
            text = " ; ".join(t for t in rest[c + 1:] if not is_redirection(t) or quoted_string(t))
    else:
        return None
    return text if raw else as_program(text)


STRING_OPTIONS = {  # (short options, long options) whose value is a command line a shell runs
    "split": ((), ("--filter",)),
    "tar": (("I", "F"), ("--to-command", "--use-compress-program", "--info-script", "--new-volume-script", "--rsh-command", "--rmt-command")),
    "script": (("c",), ("--command",)),
    "su": (("c",), ("--command", "--session-command")),
    "runuser": (("c",), ("--command", "--session-command")),
    "flock": (("c",), ("--command",)),
    "nc": (("c", "e"), ("--exec", "--sh-exec", "--lua-exec")),
}
for _alias, _name in (("gtar", "tar"), ("bsdtar", "tar"), ("ncat", "nc"), ("netcat", "nc")):
    STRING_OPTIONS[_alias] = STRING_OPTIONS[_name]
GIT_STRING_OPTIONS = {"rebase": (("x",), ("--exec",)), "difftool": (("x",), ("--extcmd",)),
                      "filter-branch": ((), ("--env-filter", "--tree-filter", "--index-filter", "--parent-filter", "--msg-filter", "--commit-filter", "--tag-name-filter"))}
JOINERS = {"watch", "parallel", "sem"}  # wrappers that join the words after their options into a command line a shell runs
STRING_ENV = {"PAGER", "EDITOR", "VISUAL", "MANPAGER", "LESSOPEN", "LESSCLOSE", "BROWSER", "GIT_PAGER", "GIT_EDITOR", "GIT_SSH_COMMAND",
              "PROMPT_COMMAND"}  # variables whose value is a command line that a program may run (git, man, less, bash -i)
SOURCED_ENV = {"BASH_ENV", "ENV"}  # the name of a file a shell sources when it starts, expanded first: read as `. VALUE`
ASSIGNERS = {"export", "declare", "typeset", "readonly", "local"}  # builtins whose NAME=VALUE words assign
TAR_VALUE_LETTERS = "bCfFgHIKLNTVX"  # GNU tar's short options that take a value: in the old-style first word each takes the next word
PARALLEL_SOURCES = re.compile(r"^::::?\+?$")  # :::, :::+ (values on the line), ::::, ::::+ (files of values)
PARALLEL_REPLACE = re.compile(r"\{\d*(?:\.|/|//|/\.|#|%)?\}|\{\d*=.*?=\}", re.S)  # parallel's replacement strings
PARALLEL_OWN_STRINGS = {"--plus", "--rpl", "--er", "--extensionreplace", "--bnr", "--basenamereplace", "--dnr", "--dirnamereplace", "--bner",
                        "--basenameextensionreplace", "--sr", "--seqreplace", "--slotreplace", "--tagstring"}  # options that define or rename a replacement string
PARALLEL_INPUT = "$PARALLEL_INPUT"  # the value of a source the line does not show: a variable the line does not give
MAX_PARALLEL = 256  # more is refused (TooManyItems)
MAX_XARGS = 200  # more is refused
PARALLEL_EDITS = {"": lambda v: v, ".": lambda v: os.path.splitext(v)[0], "/": os.path.basename, "//": os.path.dirname,
                  "/.": lambda v: os.path.splitext(os.path.basename(v))[0], "#": lambda v: "1", "%": lambda v: "1"}  # what {}, {.}, {/}, {//}, {/.}, {#}, {%} make of a value
TERMINALS = {"tmux", "screen", "dtach", "abduco", "byobu", "zellij"}  # run a command in a terminal session, or type into one, where the guard never reads it
TMUX_READ = {"ls", "list-sessions", "list-windows", "lsw", "list-panes", "lsp", "list-clients", "lsc", "list-buffers", "lsb", "list-commands", "lscm", "list-keys",
             "lsk", "has-session", "has", "display-message", "display", "capture-pane", "capturep", "show-options", "show", "show-environment", "showenv",
             "show-messages", "showmsgs", "info", "server-info", "-V"}
SCHEDULERS = {"at", "batch", "crontab"}  # run a command later, read from their input or a file
EDITORS = {"vi", "vim", "nvim", "ex", "view", "vimdiff", "gvim", "rvim", "evim"}  # options of theirs run editor commands, and an editor command can run a shell


def option_strings(words, shorts, longs):
    """[(value, expands)] of the options in words whose value is a command line, long, abbreviated or in a cluster."""
    out, k = [], 0
    while k < len(words):
        t, x = words[k]
        k += 1
        if t == "--":
            break
        if t.startswith("--") and len(t) > 2:
            name, eq, value = t.partition("=")
            if any(o == name or (len(name) > 2 and o.startswith(name)) for o in longs):  # getopt_long takes any unique prefix; an ambiguous one runs nothing
                if eq:
                    out.append((value, x))
                elif k < len(words):
                    out.append(words[k])
                    k += 1
            continue
        if t.startswith("-") and len(t) > 1:
            for j, c in enumerate(t[1:], 1):
                if c in shorts:
                    if t[j + 1:]:
                        out.append((t[j + 1:], x))
                    elif k < len(words):
                        out.append(words[k])
                        k += 1
                    break
    return out


def split_file(words):
    """The files split would write without --filter, PREFIX*, as a glob."""
    plain, k = [], 0
    while k < len(words):
        t = words[k][0]
        name = t.split("=")[0]
        if t.startswith("--") and len(name) > 2 and "--filter".startswith(name):
            k += 1 if "=" in t else 2
            continue
        plain.append(t)
        k += 1
    dests = [d for _, d in split_targets("split", plain)]
    return dests[0] if len(dests) == 1 else "*"


def parallel_readings(template, between, after, template_words=None):
    """The command lines GNU parallel runs for the template: each combination of the values of its sources put in the replacement strings, or after
    the words. A value the line does not show is PARALLEL_INPUT. Raises TooManyItems past MAX_PARALLEL."""
    if any(t in ("--pipe", "--pipepart") for t in between):
        return [], None
    own = next((t for t in between if t.split("=")[0] in PARALLEL_OWN_STRINGS), None)
    if own:
        return [], "parallel %s defines replacement strings the guard does not read" % own
    sources, group = [], None
    unread = any(t in ("-a", "--arg-file") or t.startswith("--arg-file=") or (t.startswith("-a") and not t.startswith("--")) for t in between)
    for t in after:
        if PARALLEL_SOURCES.match(t):
            group = [] if not t.startswith("::::") else None
            unread = unread or group is None
            if group is not None:
                sources.append(group)
        elif group is not None:
            group.append(t)
    sources = [g for g in sources if g]
    unread = unread or not sources
    repl = [between[k + 1] for k, t in enumerate(between[:-1]) if t == "-I" and between[k + 1]]
    repl += [t[2:] for t in between if t.startswith("-I") and len(t) > 2] + [t.split("=", 1)[1] or "{}" for t in between if t.startswith("--replace=")]
    repl += ["{}" for t in between if t in ("-i", "--replace")]
    count = 1
    for g in sources:
        count *= len(g)
    if not unread and count > MAX_PARALLEL:
        raise TooManyItems("parallel")
    combos = [[PARALLEL_INPUT] * max(1, len(sources))] if unread else [list(c) for c in itertools.product(*sources)]
    out = []
    for values in combos:
        tick()

        def one(m, values=values):
            if "=" in m.group():
                return PARALLEL_INPUT
            n = re.match(r"\{(\d*)(.*)\}", m.group())
            vs = [values[int(n.group(1)) - 1]] if n.group(1) and 0 < int(n.group(1)) <= len(values) else values
            return " ".join(v if v == PARALLEL_INPUT else PARALLEL_EDITS[n.group(2)](v) for v in vs)
        if not PARALLEL_REPLACE.search(template) and not any(r in template for r in repl):
            out.append(template + " " + " ".join(values))
            continue
        text = PARALLEL_REPLACE.sub(one, template)
        for r in repl:
            text = text.replace(r, " ".join(values))
        out.append(text)
    quoted = any(t in ("-q", "--quote") for t in between)
    for text in out if unread else ():  # a value the guard does not see, where it is the command
        if parallel_input_program(text, template, template_words, repl, quoted, between):
            return out, "parallel runs a command its input or a file gives (%s), which the guard does not see" % text.strip()
    return out, None


PARALLEL_PLAIN = re.compile(r"[\w./,:=+@%~-]*")  # a word a shell cuts at its blanks alone: parallel_input_program reads such a template by its blanks


def parallel_input_program(text, template, template_words, repl, quoted, between):
    """True when a value the line does not show can be the command that parallel runs, a word before it, anything of a shell's line, or an
    interpreter's options, program or script."""
    words = text.split()
    k = skip_wrappers(list(words))[0] if words else 0
    prog = os.path.basename(words[k]) if k < len(words) else ""
    if k >= len(words) or PARALLEL_INPUT in words[k]:
        return True
    if prog in SHELLS or prog == "eval":
        return PARALLEL_INPUT in text
    lang = interpreter_of(prog)
    if lang is None or PARALLEL_INPUT not in text:
        return False
    def holds(w):
        return PARALLEL_REPLACE.search(w) or any(r in w for r in repl)

    if template_words is None or "{=" in template or any(not t.startswith("-") and t not in repl and (holds(t) or assignment(t) or os.path.basename(t) in WRAP) for t in between):
        return True

    def plain_of(w):  # the word without its replacement strings
        w = PARALLEL_REPLACE.sub("", w)
        for r in repl:
            w = w.replace(r, "")
        return w
    pieces = template_words if quoted else [p for w in template_words for p in w.split()]
    if not quoted and not all(PARALLEL_PLAIN.fullmatch(plain_of(p)) for p in pieces):
        return True
    words = [PARALLEL_INPUT if holds(p) else p for p in pieces] + ([] if any(holds(p) for p in pieces) else [PARALLEL_INPUT])
    k = skip_wrappers(list(words))[0]
    if k >= len(words) or os.path.basename(words[k]) != prog:
        return True
    rest = words[k + 1:]
    end = rest.index("--") if "--" in rest else len(rest)
    if any(PARALLEL_INPUT in w for w in words[:k] + rest[:end]):
        return True
    texts = program_words(lang, [(w, True) for w in rest])
    if any(PARALLEL_INPUT in t for t, _ in texts):
        return True
    return lang in ("perl", "ruby", "python") and not texts and end + 1 < len(rest) and PARALLEL_INPUT in rest[end + 1]


def handed_strings(seg):
    """[(text, readable, what)]: the command lines the segment hands a shell beside sh -c and eval (shell_string). readable False: a substitution
    builds it."""
    words = list(lex(seg))
    names = [w for w, _ in words]
    if not names:
        return []
    i = skip_wrappers(list(names))[0]
    out = []

    def add(text, x, what):
        readable = not (x and ("$(" in text or "`" in text))  # a variable is put in or stays an unknown word
        out.append((text, readable, what))
    for k in range(min(i + 1, len(names))):
        name = os.path.basename(names[k])
        rest = words[k + 1:]
        if k < i and not (name == "runuser" and not any(t in ("-u", "--user") or t.startswith("--user=") for t in names[k + 1:i])):
            rest = words[k + 1:i + 1]  # a wrapper's own words end at its program; the program word stays, since it may be the string of flock -c
        if name in STRING_OPTIONS:
            for v, x in option_strings(rest, *STRING_OPTIONS[name]):
                if name == "split":  # split sets FILE to the name the piece would have had
                    v = re.sub(r"\$(?:\{FILE\}|FILE\b)", split_file(rest), v)
                add(v, x, "%s option" % name)
            if name in ("tar", "gtar", "bsdtar"):  # dot, echo, bell and ttyout= run nothing
                for v, x in option_strings(rest, (), ("--checkpoint-action",)):
                    if v.startswith("exec="):
                        add(v[5:], x, "tar --checkpoint-action")
                if rest and re.fullmatch(r"[A-Za-z]+", rest[0][0]):  # the old-style first word (tar xIf PROG FILE)
                    nxt = 1
                    for c in rest[0][0]:
                        if c in TAR_VALUE_LETTERS:
                            if c in "IF" and nxt < len(rest):
                                add(rest[nxt][0], rest[nxt][1], "tar %s" % c)
                            nxt += 1
        if name in JOINERS and k < i:
            between = names[k + 1:i]
            if name != "watch" or not any(t in ("-x", "--exec") or re.match(r"^-[a-z]*x", t) for t in between):
                tail, after = words[i:], []
                if name != "watch":
                    cut = next((j for j, (t, _) in enumerate(tail) if t.startswith(":::")), len(tail))
                    tail, after = tail[:cut], tail[cut:]
                text, x = " ".join(t for t, _ in tail), any(x for _, x in tail)
                if tail:
                    add(text, x, name)
                if name == "parallel":  # with no template each value is the command
                    try:
                        whole = bool(split_words(seg))  # an unbalanced quote: the words are not all here
                    except ValueError:
                        whole = False
                    readings, why = parallel_readings(text, between, [t for t, _ in after], [t for t, _ in tail] if whole else None)
                    if why:
                        out.append((why, None, name))
                    for v in readings:
                        add(v, x, name)
    if i < len(names) and re.search(r"\s", names[i]):
        add(" ".join(names[i:]), any(x for _, x in words[i:]), "a program word with a blank")
    given = words[:i] + (words[i + 1:] if i < len(names) and os.path.basename(names[i]) in ASSIGNERS else [])  # VAR=x in front, export|declare ... VAR=x
    for t, x in given:
        m = ASSIGNMENT.match(t)
        if m and m.group(1) in STRING_ENV:
            for part in t[m.end():].split(":") if m.group(1) == "BROWSER" else [t[m.end():]]:  # commands to try in turn, :-separated
                add(part, x, m.group(1))
        elif m and m.group(1) in SOURCED_ENV:
            add(". " + t[m.end():], x, m.group(1))
    if i >= len(names):
        return out
    prog, rest = os.path.basename(names[i]), words[i + 1:]
    if prog == "alias":  # VALUE runs where NAME is used
        for t, x in rest:
            if "=" in t and not t.startswith("-"):
                add(t.split("=", 1)[1], x, "alias")
    elif prog == "less":  # +!CMD runs CMD in a shell, +|MCMD pipes to CMD; ++CMD is +CMD for every file
        for t, x in rest:
            if t == "--":
                break
            c = t.lstrip("+") if t.startswith("+") else ""
            if c.startswith("!"):
                add(c[1:], x, "less +!")
            elif c.startswith("|") and len(c) > 2:
                add(c[2:], x, "less +|")
    if prog in SHELLS or prog == "eval":  # read by shell_string; here a string the outer shell expands, with the values the line gives
        given = rest if prog == "eval" else next((rest[j + 1:j + 2] for j, (t, _) in enumerate(rest) if SHELL_C.match(t)), [])
        if given and any(x for _, x in given):
            add(" ".join(t for t, _ in given), True, prog if prog == "eval" else prog + " -c")
    elif prog == "trap":
        args = [w for w in rest if w[0] != "--"]
        if len(args) > 1 and args[0][0] not in ("", "-") and args[0][0] not in ("-p", "-l"):
            add(args[0][0], args[0][1], "trap")
    elif prog in ("make", "gmake"):
        for t, x in rest:
            if t.startswith("SHELL="):
                add(t[6:], x, "make SHELL=")
    elif prog == "socat":
        for t, x in rest:
            m = re.match(r"^(?:EXEC|SYSTEM):(.*)$", t, re.I)
            if m:
                add(m.group(1).split(",")[0], x, "socat")
    elif prog == "git":
        plain = [t for t, _ in rest]
        _, k = git_global(plain)
        sub = plain[k] if k < len(plain) else ""
        after = rest[k + 1:]
        if sub in GIT_STRING_OPTIONS:
            for v, x in option_strings(after, *GIT_STRING_OPTIONS[sub]):
                add(v, x, "git " + sub)
        elif sub == "submodule":
            ops = [w for w in after if not w[0].startswith("-")]
            if ops and ops[0][0] == "foreach":
                tail = after[after.index(ops[0]) + 1:]
                tail = [w for w in tail if w[0] not in ("--recursive", "-q", "--quiet")]
                if tail:
                    add(" ".join(t for t, _ in tail), any(x for _, x in tail), "git submodule foreach")
        elif sub == "bisect" and after[:1] and after[0][0] == "run" and after[1:]:
            add(" ".join(t for t, _ in after[1:]), any(x for _, x in after[1:]), "git bisect run")
    return out


def session_refusal(prog, rest):
    """The reason a terminal session, a scheduler or an editor given commands is refused, or None: the guard reads none of what it runs."""
    if prog == "tmux":
        k = 0
        while k < len(rest) and rest[k].startswith("-") and rest[k] not in ("-V",):
            if rest[k] == "-c":
                break  # tmux -c CMD runs CMD with the shell
            k += 2 if rest[k] in ("-L", "-S", "-f", "-T") else 1
        if k < len(rest) and rest[k] in TMUX_READ:
            return None
        return OwnReason("tmux %s runs a command in a terminal session, or types into one, where the guard never reads it, and is not available to an agent; "
                         "run the command itself" % " ".join(rest[k:k + 1]) if rest[k:k + 1] else "tmux starts a terminal session where the guard never reads what runs, "
                         "and is not available to an agent; run the command itself")
    if prog in TERMINALS:
        if prog == "screen" and any(t in ("-ls", "-list", "-v", "-version", "--version", "-h", "--help") for t in rest):
            return None
        return OwnReason("%s runs a command in a terminal session, or types into one, where the guard never reads it, and is not available to an agent; run the "
                         "command itself" % prog)
    if prog in SCHEDULERS:
        if (prog == "crontab" and rest[:1] == ["-l"]) or (prog == "at" and rest[:1] and rest[0] in ("-l", "-r", "-d")):
            return None
        return OwnReason("%s runs a command later, from a text the guard never reads, and is not available to an agent; run the command itself" % prog)
    if prog in EDITORS:
        if any(t in ("-c", "--cmd", "-S", "-s", "-e", "-E", "-es", "-Es") or t.startswith(("+", "--cmd=", "-c")) and not re.match(r"^\+\d*$", t) for t in rest) or prog == "ex":
            return OwnReason("%s given commands on its command line (-c, --cmd, +CMD, -S, -s, -e) runs editor commands, which can run a shell, that the guard cannot read, "
                             "and is not available to an agent; edit the file with your file tool" % prog)
    return None


def as_program(text):
    """A program text read as shell_string reads one: its quotes dropped."""
    return text.replace('"', "").replace("'", "").replace("\\$", "$").replace("\\`", "`")


def as_programs(text):
    """as_program, and with its quotes kept, as the inner shell reads it."""
    plain, kept = as_program(text), text.replace("\\$", "$").replace("\\`", "`")
    return [plain] if kept == plain else [plain, kept]


def handed_unread(command, depth=0):
    """The first construct that shell_scan does not model in a command line that the line hands a shell, three shells deep, or None."""
    if depth >= 3:
        return None
    for _, ps in shell_passes(command, "main", 0):
        for p in ps:
            toks, i = parsed(p.text)
            inner = shell_string(os.path.basename(toks[i]), toks[i + 1:], raw=True) if i < len(toks) else None
            texts = ([inner] if inner is not None else []) + [t for t, readable, _ in handed_strings(p.text) + program_strings(command, p.text) if readable]
            for text in texts:
                kept = as_programs(text)[-1]
                why = shell_unread(kept) or handed_unread(kept, depth + 1)
                if why:
                    return why
    return None


# --- the program text an interpreter is handed on its command line (perl -e, ruby -e, python -c, awk PROGRAM, sed SCRIPT)

AWKS = {"awk", "gawk", "mawk", "nawk"}
SEDS = {"sed", "gsed"}
PROGRAM_OPTS = {  # per language: the letters that take a value, stuck or in the next word; those whose value is only ever stuck
    "perl": ("IMm", "xidDFV"),
    "ruby": ("ICrEF", "xiK"),
    "python": ("WX", ""),
    "awk": ("fvFilEW", "odpDLM"),
    "sed": ("lf", "i"),
}
PROGRAM_OPTIONAL = {"perl": {"l": r"[0-7]*", "0": r"(?:x[0-9A-Fa-f]*|[0-7]*)", "C": r"(?:\d+|[IOESioDALa]*)"},  # letters whose value is optional and stuck: the pattern of what they take
                    "ruby": {"0": r"[0-7]*", "W": r"(?:\d+|:[\w-]+)?", "T": r"\d*"}}
PROGRAM_LONGS = {"awk": ("--source", "--file", "--assign", "--field-separator", "--include", "--load", "--exec"), "sed": ("--expression", "--file", "--line-length"),
                 "ruby": ("--encoding",), "perl": (), "python": ("--check-hash-based-pycs",)}  # the long options that take the next word when no = gives the value
PROGRAM_SPECIAL = re.compile(r"[\s;|&<>()$`\"'\\]")  # what a path a program writes cannot hold and be one plain word of a shell line


def interpreter_of(prog):
    """"perl", "ruby", "python", "awk", "sed", or None."""
    for lang, pattern in (("perl", r"perl[0-9.]*"), ("ruby", r"ruby[0-9.]*"), ("python", r"python[0-9.]*")):
        if re.fullmatch(pattern, prog):
            return lang
    return "awk" if prog in AWKS else "sed" if prog in SEDS else None


def program_words(lang, words):
    """[(text, expands)] of the program texts an interpreter of the language lang is given among its words, its redirections taken out."""
    takes, glued = PROGRAM_OPTS[lang]
    out, k, files, first = [], 0, False, None
    while k < len(words):
        tick()
        t, x = words[k]
        k += 1
        if t == "--":
            if lang in ("awk", "sed") and k < len(words) and first is None and not out:
                first = words[k]
                out.append(first)
            break
        if t.startswith("--") and len(t) > 2:
            name, eq, value = t.partition("=")
            if name in PROGRAM_LONGS[lang] and not eq and k < len(words):
                value, x, k = words[k][0], words[k][1], k + 1
            if name in ("--source", "--expression"):
                out.append((value, x))
            files = files or name in ("--file", "--exec")
            continue
        if t.startswith("-") and len(t) > 1:
            j = 1
            while j < len(t):
                c, rest = t[j], t[j + 1:]
                j += 1
                optional = PROGRAM_OPTIONAL.get(lang, {}).get(c)
                if optional:  # a value only when one follows, and the cluster goes on
                    j += re.match(optional, rest).end()
                    continue
                if (c == "e" and lang != "python") or (c == "E" and lang == "perl") or (c == "c" and lang == "python"):
                    if rest:
                        out.append((rest, x))
                    elif k < len(words):
                        out.append(words[k])
                        k += 1
                    if lang == "python":
                        return out  # the words after it are the program's arguments
                    break
                if c in takes:
                    files = files or c == "f" or (lang == "awk" and c == "E")
                    k += 0 if rest else 1
                    break
                if lang == "python" and c == "m":
                    return out
                if c in glued:
                    break
            continue
        if lang in ("perl", "ruby", "python"):
            return out  # the program's file, or the first argument of a -e program
        if first is None and not files and not out:
            first = (t, x)
            out.append(first)
    if files and first is not None:
        out.remove(first)  # awk -f FILE, sed -f FILE: the first word was a file to read, not the program
    return out


class Unread(Exception):
    """The text is the reason of the refusal."""


@functools.cache
def program_effects(lang, text):
    """(command lines, reason or None) of a program text: the shell lines that stand for what it runs and writes (as_effect), and why the rest
    cannot be read."""
    try:
        if lang == "sed":
            return sed_effects(text), None
        if lang == "awk":
            return awk_effects(text), None
        return code_effects(lang, text)
    except Unread as e:
        return [], str(e)


def fed(lang, cmd):
    """CMD fed by that program's output, which the guard does not read: program_fed refuses a shell there."""
    return "%s | %s" % (lang, cmd)


def shell_word(path):
    """Unread when it is empty or holds what a shell reads otherwise."""
    if not path or PROGRAM_SPECIAL.search(path):
        raise Unread("a path the guard cannot carry as one word (%r)" % path[:80])
    return path


def as_effect(kind, paths):
    """The shell lines of an effect of kind write, remove or make, or move, copy, link or symlink (from the first path to the second), on literal
    paths."""
    p = [shell_word(x) for x in paths]
    if kind == "write":
        return [": >> " + x for x in p]
    if kind == "remove":
        return ["rm -rf -- " + x for x in p]
    if kind == "make":
        return ["mkdir -p -- " + x for x in p]
    return ["%s -- %s %s" % ({"move": "mv", "copy": "cp -r", "link": "ln", "symlink": "ln -s"}[kind], p[0], p[1])]


def sed_effects(script):
    """The effects of a sed script, read command by command as GNU sed reads it. e with no command and the e flag of s run the pattern space, which
    cannot be read."""
    out, k, n, depth = [], 0, len(script), 0
    bad = "a sed script the guard cannot read"
    unfound = {}  # where sed_bracket found no end of a form, so that a search is not repeated

    def to_eol(k):
        e = script.find("\n", k)
        return (script[k:], n) if e < 0 else (script[k:e], e)

    def delimited(k, d, regex=False):
        while k < n and script[k] != d:
            if script[k] == "\n" and d != "\n":
                break
            if regex and script[k] == "[" and d not in "[]":
                k = sed_bracket(script, k, d, unfound)
                continue
            k += 2 if script[k] == "\\" else 1
        if k >= n or script[k] != d:
            raise Unread(bad)
        return k + 1

    def address(k):
        if k < n and script[k].isdigit():
            while k < n and (script[k].isdigit() or script[k] == "~"):
                k += 1
        elif k < n and script[k] == "$":
            k += 1
        elif k < n and script[k] in "/\\":
            d = "/" if script[k] == "/" else script[k + 1:k + 2]
            k = delimited(k + (1 if script[k] == "/" else 2), d or "\n", True)
            while k < n and script[k] in "IM":
                k += 1
        return k
    while k < n:
        tick()
        if script[k] in " \t\n;":
            k += 1
            continue
        if script[k] == "#":
            k = to_eol(k)[1]
            continue
        k = address(k)
        while k < n and script[k] in " \t":  # GNU sed takes blanks around the comma of a range
            k += 1
        if k < n and script[k] == ",":
            k += 1
            while k < n and script[k] in " \t":
                k += 1
            k = address(k + (k < n and script[k] in "+~"))
        while k < n and script[k] in " \t!":
            k += 1
        if k >= n:
            raise Unread(bad)
        c, k = script[k], k + 1
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        elif c in "=dDgGhHlnNpPxzFqQL":
            while k < n and script[k].isdigit():
                k += 1
        elif c in ":btTv":
            while k < n and script[k] not in ";\n":
                k += 1
        elif c in "aic":
            line, k = to_eol(k)
            while line.endswith("\\") and k < n:  # a backslash at the end of the line goes on to the next
                line, k = to_eol(k + 1)
        elif c in "rR":
            k = to_eol(k)[1]
        elif c in "wW":
            name, k = to_eol(k)
            out += as_effect("write", [name.strip()])
        elif c == "e":
            cmd, k = to_eol(k)
            if not cmd.strip():
                raise Unread("sed's e command runs the pattern space, which the guard cannot read")
            out.append(cmd.strip())
        elif c in "sy" and k < n and script[k] not in "\n\\":
            d = script[k]
            k = delimited(delimited(k + 1, d, c == "s"), d)
            while c == "s" and k < n and script[k] in "gpiImMe0123456789w":
                if script[k] == "e":
                    raise Unread("the e flag of sed's s command runs the pattern space, which the guard cannot read")
                if script[k] == "w":
                    name, k = to_eol(k + 1)
                    out += as_effect("write", [name.strip()])
                    break
                k += 1
        else:
            raise Unread("%s (%s)" % (bad, c))
    return out


def sed_bracket(script, k, d, unfound):
    """The index past the bracket expression at script[k], as GNU sed reads it: a ] right after the [ or [^ is a member, and so is a backslash."""
    n, j = len(script), k + 1
    if unfound.get("nl", -1) < k:
        e = script.find("\n", k)
        unfound["nl"] = n if e < 0 else e
    line = unfound["nl"]
    if j < n and script[j] == "^":
        j += 1
    if j < n and script[j] == "]":
        j += 1
    first, forms = j, False
    while j < n and script[j] != "]":
        if script[j] == "\n":
            return j
        if script[j] == "[" and script[j + 1:j + 2] in (":", "=", ".") and unfound.get(script[j + 1]) != line:
            e = script.find(script[j + 1] + "]", j + 2, line)
            if e < 0:
                unfound[script[j + 1]] = line
                j += 1
                continue
            forms, j = True, e + 2
            continue
        j += 1
    if j >= n:
        return n
    if forms and any(c in script[script.find("]", first) + 1:j] for c in (d, "[")):
        raise Unread("a sed bracket expression that sed versions end at different places")
    return j + 1


AWK_TOKEN = re.compile(r'(?:[ \t\r]|\\\n)*(?:(\n)|(#[^\n]*)|("(?:\\.|[^"\\\n])*")|([A-Za-z_]\w*)|(\d[\w.]*)|(\|\||\|&|&&|>>|>=|<=|==|!=|!~|\+\+|--|[-+*%^/]=|.))', re.S)
AWK_REGEX_AFTER = {"print", "printf", "return", "in", "getline", "if", "while", "for", "do", "else"}  # words after which a / starts a regular expression


def awk_tokens(text):
    """[(kind, value)]: "nl", "str", "id", "num", "re", "op"."""
    out, k, n = [], 0, len(text)
    while k < n:
        tick()
        m = AWK_TOKEN.match(text, k)
        if not m or m.end() == k:
            break
        k = m.end()
        nl, _, string, ident, num, op = m.groups()
        if nl:
            out.append(("nl", "\n"))
        elif string:
            out.append(("str", re.sub(r"\\(.)", lambda e: {"n": "\n", "t": "\t"}.get(e.group(1), e.group(1)), string[1:-1])))
        elif ident:
            out.append(("id", ident))
        elif num:
            out.append(("num", num))
        elif op == "/" and (not out or out[-1][0] == "nl" or out[-1][0] == "op" and out[-1][1] not in (")", "]") or out[-1] in [("id", w) for w in AWK_REGEX_AFTER]):
            j, cls = k, False  # to the / that no backslash escapes and no bracket holds
            while j < n and (text[j] != "/" or cls) and text[j] != "\n":
                if text[j] == "\\":
                    j += 2
                    continue
                cls = text[j] == "[" or (cls and text[j] != "]")
                j += 1
            if j >= n or text[j] != "/":
                raise Unread("an awk program the guard cannot read")
            out.append(("re", text[k:j]))
            k = j + 1
        elif op and op.strip():
            out.append(("op", op))
    return out


def awk_effects(text):
    """The effects of an awk program. A command or a file that is no single string literal cannot be read."""
    toks, out, printing, depth, k = awk_tokens(text), [], None, 0, 0

    def literal(part, what):
        part = [t for t in part if t[0] != "nl"]
        if len(part) == 1 and part[0][0] == "str":
            return part[0][1]
        raise Unread("awk's %s with a value the guard cannot read" % what)
    while k < len(toks):
        tick()
        kind, v = toks[k]
        if kind == "id" and v in ("print", "printf"):
            printing = depth  # the depth of the brackets the statement started at: a > or | there is a redirection
        elif kind == "nl" or (kind == "op" and v in (";", "{", "}")):
            printing = None
        elif kind == "op" and v in ("(", "["):
            depth += 1
        elif kind == "op" and v in (")", "]"):
            depth -= 1
        elif kind == "id" and v == "system" and toks[k + 1:k + 2] == [("op", "(")]:
            d, j = 0, k + 1
            while j < len(toks):
                d += toks[j][1] in ("(", "[") and toks[j][0] == "op"
                d -= toks[j][1] in (")", "]") and toks[j][0] == "op"
                if d == 0:
                    break
                j += 1
            out.append(literal(toks[k + 2:j], "system()"))
            k = j + 1
            continue
        elif kind == "op" and v in ("|", "|&") and (printing is None or depth != printing):  # CMD | getline: the command stands before the pipe
            if k == 0 or toks[k + 1:k + 2] != [("id", "getline")]:
                raise Unread("an awk pipe the guard cannot read")
            out.append(literal(toks[k - 1:k], "| getline"))
        elif kind == "op" and v in ("|", "|&", ">", ">>") and printing is not None and depth == printing:
            j = k + 1  # the expression after it, to the end of the statement
            while j < len(toks) and toks[j][0] != "nl" and toks[j] not in (("op", ";"), ("op", "}")):
                j += 1
            value = literal(toks[k + 1:j], "print %s" % v)
            out += [fed("awk", value)] if v in ("|", "|&") else as_effect("write", [value])
            k = j
            continue
        k += 1
    return out


class TokenFail(Exception):
    """A perl, ruby or python program that code_tokens cannot cut: code_effects reads its words."""


PERL_QUOTES = {"q", "qq", "qw", "qx", "m", "qr", "s", "tr", "y"}
PAIRS = {"(": ")", "[": "]", "{": "}", "<": ">"}
CODE_REGEX_AFTER = {"split", "grep", "map", "if", "unless", "and", "or", "not", "return", "while", "until", "when", "print", "push", "unshift", "x", "join",
                    "elsif", "puts", "scan", "gsub", "sub", "match", "case"}  # words after which a / starts a regular expression (perl, ruby)
CODE_OPS = ("**=", "...", "<=>", "||=", "&&=", "//=", "<<=", ">>=", "=>", "->", "::", "&&", "||", "//", "==", "!=", "<=", ">=", "=~", "!~", "..", "**", "++", "--",
            "+=", "-=", "*=", "/=", ".=", "%=", "<<", ">>", "|=", "&=", "^=")
PERL_VAR = re.compile(r"[$@%]#?(?:\{[^}]*\}|(?:::)?\w+(?:::\w+)*|\^\w|\W)")
RUBY_VAR = re.compile(r"(?:\$(?:\w+|\W)|@@?\w+)")


def delimited_text(text, k, close, open_=None):
    """(the text from k to the close no backslash escapes, the index past it); brackets nest when open_ is given."""
    depth, j, n = 1, k, len(text)
    while j < n:
        c = text[j]
        if c == "\\":
            j += 2
            continue
        if open_ and c == open_:
            depth += 1
        elif c == close:
            depth -= 1
            if depth == 0:
                return text[k:j], j + 1
        j += 1
    raise TokenFail()


def interpolates(lang, body):
    """True when the body of a double-quoted string takes a value from the program."""
    if lang == "perl":
        return bool(re.search(r"(?<!\\)(?:\\\\)*[$@](?=[\w{:$^!/\\])", body))
    if lang == "ruby":
        return bool(re.search(r"(?<!\\)(?:\\\\)*#[{@$]", body))
    return bool(re.search(r"\{(?!\{)", body))


def unescaped(body):
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t", "0": "\0"}.get(m.group(1), m.group(1)), body, flags=re.S)


def code_tokens(lang, text):
    """[(kind, value)]: "id", "var", "str" (as written), "istr" (takes a value from the program), "list", "cmd" and "icmd" (a backtick, qx or %x
    command), and the rest as operators. Raises TokenFail."""
    out, k, n = [], 0, len(text)

    def operand():
        if not out:
            return False
        kind, v = out[-1]
        return v in (")", "]", "}") if kind == "op" else not (kind == "id" and v in CODE_REGEX_AFTER)

    def string(k, prefix=""):
        """(token, the index past it); python: after its prefix."""
        q = text[k:k + 3] if lang == "python" and text[k:k + 3] in ("'''", '"""') else text[k]
        if len(q) == 3:
            e = text.find(q, k + 3)
            if e < 0:
                raise TokenFail()
            body, end = text[k + 3:e], e + 3
        else:
            body, end = delimited_text(text, k + 1, q)
        if lang == "python":
            raw, f = "r" in prefix.lower(), "f" in prefix.lower()
            return ("istr" if f and interpolates(lang, body) else "str", body if raw else unescaped(body)), end
        if q == "'":
            return ("str", re.sub(r"\\([\\'])", r"\1", body)), end
        if q == "`":
            return ("icmd" if interpolates(lang, body) else "cmd", body), end
        return ("istr" if interpolates(lang, body) else "str", unescaped(body)), end
    while k < n:
        tick()
        c = text[k]
        if c == "\n" and lang != "perl":
            out.append(("op", "\n"))
            k += 1
        elif c.isspace():
            k += 1
        elif c == "#":
            e = text.find("\n", k)
            k = n if e < 0 else e
        elif lang == "perl" and c in "$@%" and not (c == "%" and operand()) or lang == "ruby" and c in "$@":
            m = (PERL_VAR if lang == "perl" else RUBY_VAR).match(text, k)
            if not m:
                raise TokenFail()
            out.append(("var", m.group()))
            k = m.end()
        elif c.isalpha() or c == "_":
            m = re.compile(r"[A-Za-z_]\w*(?:::\w+)*" if lang == "perl" else r"[A-Za-z_]\w*[?!]?").match(text, k)
            word, k = m.group(), m.end()
            if lang == "python" and word.lower() in ("r", "b", "u", "f", "rb", "br", "fr", "rf") and k < n and text[k] in "'\"":
                tok, k = string(k, word)
                out.append(tok)
                continue
            if lang == "perl" and word in PERL_QUOTES:
                j = k
                while j < n and text[j] in " \t":
                    j += 1
                d = text[j:j + 1]
                if d and not d.isalnum() and d not in "_,;)=" and not (j > k and d == "#"):
                    close = PAIRS.get(d, d)
                    body, k = delimited_text(text, j + 1, close, d if d in PAIRS else None)
                    if word in ("s", "tr", "y"):
                        if d in PAIRS:
                            while k < n and text[k].isspace():
                                k += 1
                            d2 = text[k:k + 1]
                            if not d2:
                                raise TokenFail()
                            repl, k = delimited_text(text, k + 1, PAIRS.get(d2, d2), d2 if d2 in PAIRS else None)
                        else:
                            repl, k = delimited_text(text, k, close)
                        flags = re.match(r"[a-zA-Z]*", text[k:]).group()
                        k += len(flags)
                        out.append(("subst", (flags, repl) if word == "s" else ("", "")))
                        continue
                    k += len(re.match(r"[a-zA-Z]*", text[k:]).group()) if word in ("m", "qr") else 0
                    out.append(("str", re.sub(r"\\([\\%s])" % re.escape(close), r"\1", body)) if word == "q" else
                               ("istr" if interpolates(lang, body) else "str", unescaped(body)) if word == "qq" else
                               ("list", body.split()) if word == "qw" else
                               ("icmd" if d != "'" and interpolates(lang, body) else "cmd", body) if word == "qx" else ("re", body))
                    continue
            if word in ("__END__", "__DATA__"):
                break
            out.append(("id", word))
        elif c.isdigit():
            m = re.compile(r"\d[\w.]*").match(text, k)
            out.append(("num", m.group()))
            k = m.end()
        elif c in "'\"" or (c == "`" and lang != "python"):
            tok, k = string(k)
            out.append(tok)
        elif lang == "ruby" and c == "%" and not operand() and re.match(r"%[qQwWxriIs]?[^\w\s]", text[k:k + 3]):
            m = re.compile(r"%([qQwWxriIs]?)([^\w\s])").match(text, k)
            close = PAIRS.get(m.group(2), m.group(2))
            body, k = delimited_text(text, m.end(), close, m.group(2) if m.group(2) in PAIRS else None)
            t = m.group(1)
            out.append(("str", body) if t == "q" else ("list", body.split()) if t in ("w", "i") else ("re", body) if t == "r" else
                       ("icmd" if interpolates(lang, body) else "cmd", body) if t == "x" else ("istr" if interpolates(lang, body) else "str", unescaped(body)))
        elif c == "/" and lang != "python" and not operand():
            body, k = delimited_text(text, k + 1, "/")
            k += len(re.match(r"[a-zA-Z]*", text[k:]).group())
            out.append(("re", body))
        elif c == "<" and lang != "python" and not operand() and re.match(r"<<[~-]?[\"'A-Za-z_]", text[k:k + 4]):
            raise TokenFail()
        else:
            op = next((o for o in CODE_OPS if text.startswith(o, k)), c)
            out.append(("op", op))
            k += len(op)
    return out


# What a call does: ("run",) runs its command; ("open", HOW) opens a file or a pipe; (EFFECT, "first"|"all"|"two") changes the path that is its first
# argument, every path among them, or from the first to the second (EFFECT as in as_effect); ("unread",) runs or writes in a way the guard cannot read.
PERL_CALLS = {"system": ("run",), "exec": ("run",), "readpipe": ("run",), "syscall": ("unread",), "open": ("open", "perl"), "sysopen": ("unread",),
              "unlink": ("remove", "all"), "rmdir": ("remove", "all"), "mkdir": ("make", "first"), "chmod": ("write", "all"), "chown": ("write", "all"),
              "utime": ("write", "all"), "truncate": ("write", "first"), "rename": ("move", "two"), "link": ("link", "two"), "symlink": ("symlink", "two"),
              "copy": ("copy", "two"), "cp": ("copy", "two"), "move": ("move", "two"), "mv": ("move", "two"), "make_path": ("make", "all"), "mkpath": ("make", "all"),
              "remove_tree": ("remove", "all"), "rmtree": ("remove", "all"), "dbmopen": ("unread",), "tie": ("unread",), "open2": ("unread",), "open3": ("unread",)}
RUBY_CALLS = {"system": ("run",), "exec": ("run",), "spawn": ("run",), "IO.popen": ("run",), "Process.spawn": ("run",), "PTY.spawn": ("run",), "Kernel.system": ("run",),
              "Kernel.exec": ("run",), "Kernel.spawn": ("run",), "syscall": ("unread",), "open": ("open", "ruby"), "Kernel.open": ("open", "ruby"),
              "File.open": ("open", "ruby"), "File.new": ("open", "ruby"), "IO.sysopen": ("open", "ruby"), "IO.read": ("open", "ruby-read"),
              "IO.readlines": ("open", "ruby-read"), "IO.foreach": ("open", "ruby-read"), "IO.binread": ("open", "ruby-read"), "File.write": ("write", "first"),
              "File.binwrite": ("write", "first"), "IO.write": ("write", "first"), "IO.binwrite": ("write", "first"), "File.truncate": ("write", "first"),
              "File.chmod": ("write", "all"), "File.lchmod": ("write", "all"), "File.chown": ("write", "all"), "File.lchown": ("write", "all"), "File.utime": ("write", "all"),
              "File.delete": ("remove", "all"), "File.unlink": ("remove", "all"), "Dir.rmdir": ("remove", "all"), "Dir.delete": ("remove", "all"),
              "Dir.unlink": ("remove", "all"), "Dir.mkdir": ("make", "first"), "File.rename": ("move", "two"), "File.link": ("link", "two"), "File.symlink": ("symlink", "two")}
RUBY_FILEUTILS = {"rm": "remove", "rm_f": "remove", "rm_r": "remove", "rm_rf": "remove", "remove": "remove", "rmtree": "remove", "rmdir": "remove",
                  "remove_dir": "remove", "remove_file": "remove", "remove_entry": "remove", "mkdir": "make", "mkdir_p": "make", "makedirs": "make", "mkpath": "make",
                  "touch": "write", "chmod": "write", "chmod_R": "write", "chown": "write", "chown_R": "write", "mv": "move", "move": "move", "cp": "copy",
                  "cp_r": "copy", "copy": "copy", "copy_file": "copy", "copy_entry": "copy", "install": "copy", "ln": "link", "link": "link", "ln_s": "symlink",
                  "ln_sf": "symlink", "symlink": "symlink"}
PYTHON_CALLS = {"os.system": ("run",), "os.popen": ("run",), "pty.spawn": ("run",), "platform.popen": ("run",), "open": ("open", "python"), "io.open": ("open", "python"),
                "codecs.open": ("open", "python"), "gzip.open": ("open", "python"), "bz2.open": ("open", "python"), "lzma.open": ("open", "python"),
                "os.open": ("open", "os"), "os.remove": ("remove", "first"), "os.unlink": ("remove", "first"), "os.rmdir": ("remove", "first"),
                "os.removedirs": ("remove", "first"), "shutil.rmtree": ("remove", "first"), "os.mkdir": ("make", "first"), "os.makedirs": ("make", "first"),
                "os.truncate": ("write", "first"), "os.chmod": ("write", "first"), "os.lchmod": ("write", "first"), "os.chown": ("write", "first"),
                "os.lchown": ("write", "first"), "os.utime": ("write", "first"), "os.mkfifo": ("write", "first"), "os.mknod": ("write", "first"),
                "sqlite3.connect": ("write", "first"), "os.rename": ("move", "two"), "os.renames": ("move", "two"), "os.replace": ("move", "two"),
                "shutil.move": ("move", "two"), "os.link": ("link", "two"), "os.symlink": ("symlink", "two"), "shutil.copy": ("copy", "two"),
                "shutil.copy2": ("copy", "two"), "shutil.copyfile": ("copy", "two"), "shutil.copytree": ("copy", "two"), "shutil.chown": ("write", "first"),
                "shutil.make_archive": ("unread",), "shutil.unpack_archive": ("unread",), "shutil.copymode": ("unread",), "shutil.copystat": ("unread",)}
PYTHON_RUNS = ("os.exec", "os.spawn", "os.posix_spawn")  # every function of these names runs a command
SUBPROCESS_RUNS = {"run", "call", "check_call", "check_output", "Popen", "getoutput", "getstatusoutput"}
PYTHON_PATH_METHODS = {"write_text": "write", "write_bytes": "write", "touch": "write", "chmod": "write", "unlink": "remove", "rmdir": "remove", "mkdir": "make",
                       "rename": "move", "symlink_to": "symlink", "hardlink_to": "link", "open": "open", "extractall": "unread", "extract": "unread"}  # .METHOD(..) of a path
DYNAMIC = {"perl": {"syscall"},
           "ruby": {"eval", "instance_eval", "class_eval", "module_eval", "instance_exec", "class_exec", "send", "public_send", "__send__", "method",
                    "define_method", "const_get", "binding", "ObjectSpace"},
           "python": {"exec", "eval", "compile", "__import__", "getattr", "globals", "vars", "__builtins__"}}
PYTHON_DYNAMIC_MODULES = ("importlib.", "ctypes.", "runpy.")  # every call of these runs code the program builds or loads (but PYTHON_READ_MODULES)
PYTHON_READ_MODULES = ("importlib.metadata.", "importlib.resources.")  # what a package declares: read, nothing run
PYTHON_DYNAMIC_CALLS = {"pickle.load", "pickle.loads", "marshal.load", "marshal.loads", "ctypes", "importlib", "runpy"}  # load code from data
SUBPROCESS_KWARGS = {"shell", "check", "text", "capture_output", "universal_newlines", "stdout", "stderr", "stdin", "timeout", "encoding", "errors", "bufsize",
                     "close_fds", "input", "start_new_session"}  # the keywords of a subprocess call that change neither the command nor where it runs
STATEMENT_END = {"or", "and", "if", "unless", "while", "until", "do", "foreach", "for"}  # the words that end the arguments of a call without ( )


def code_effects(lang, text):
    """A program that cannot be cut into tokens cannot be read when the name of a call that runs or writes is among its words; with none it runs
    and writes nothing."""
    try:
        toks = code_tokens(lang, text)
    except TokenFail:
        names = {n.split(".")[-1].split("::")[-1] for n in (PERL_CALLS if lang == "perl" else RUBY_CALLS if lang == "ruby" else PYTHON_CALLS)} | DYNAMIC[lang]
        words = set(re.findall(r"[A-Za-z_]\w*", text))
        if "`" in text or words & (names | {"subprocess", "FileUtils", "shutil", "Open3", "eval", "qx", "IPC", "pathlib", "Path", "importlib", "ctypes", "runpy", "pickle", "marshal"}):
            raise Unread("a %s program the guard cannot cut into words, which may run or write something" % lang)
        return [], None
    return CodeReader(lang, toks).effects()


class CodeReader:
    """The calls of a tokenized perl, ruby or python program read with their arguments: what each runs and writes, as shell lines."""

    def __init__(self, lang, toks):
        self.lang, self.toks, self.out, self.alias, self.star, self.why = lang, toks, [], {}, set(), None
        if lang == "python":
            self.imports()

    def imports(self):
        """What each local name stands for (alias), and the modules imported with * (star)."""
        t, k = self.toks, 0
        while k < len(t):
            if t[k] in (("id", "import"), ("id", "from")) and (k == 0 or t[k - 1][0] == "op" and t[k - 1][1] in (";", "\n", ":")):
                j = k
                while j < len(t) and not (t[j][0] == "op" and t[j][1] in (";", "\n")):
                    j += 1
                stmt, k = t[k:j], j
                at = stmt.index(("id", "import")) if ("id", "import") in stmt else len(stmt)
                module = "".join(v for _, v in stmt[1:at]) if stmt[0] == ("id", "from") else ""
                groups, cur = [], []
                for tok in stmt[at + 1:]:
                    if tok == ("op", ","):
                        groups.append(cur)
                        cur = []
                    elif tok == ("op", "*"):
                        self.star.add(module)
                    elif tok[0] == "id" or tok == ("op", "."):
                        cur.append(tok[1])
                for g in groups + [cur]:
                    cut = g.index("as") if "as" in g else len(g)
                    dotted, local = "".join(g[:cut]), (g[cut + 1] if cut + 1 < len(g) else None)
                    if dotted and module:
                        self.alias[local or dotted] = module + "." + dotted
                    elif dotted and local:
                        self.alias[local] = dotted
            k += 1

    def name_at(self, k):
        """(the dotted name of the call whose first word is at k, the index past it): ruby's :: and python's . joined; python's through its
        imports."""
        t, parts, j = self.toks, [self.toks[k][1]], k + 1
        while self.lang != "perl" and j + 1 < len(t) and t[j] in (("op", "."), ("op", "::")) and t[j + 1][0] == "id":
            parts.append(t[j + 1][1])
            j += 2
        if self.lang == "perl":
            return re.sub(r"^(?:CORE::GLOBAL::|CORE::|File::Copy::|File::Path::|POSIX::)", "", parts[0]), j
        if self.lang == "python":
            if parts[0] in self.alias:
                parts = self.alias[parts[0]].split(".") + parts[1:]
            elif len(parts) == 1:
                parts = next((m.split(".") + parts for m in self.star if self.kind_of(m + "." + parts[0])), parts)
        return ".".join(parts), j

    def kind_of(self, name):
        if self.lang == "perl":
            return ("unread",) if name.startswith("IPC::") else PERL_CALLS.get(name)
        if self.lang == "ruby":
            if name.startswith("Open3."):
                return ("run",)
            if name.startswith("FileUtils."):
                return (RUBY_FILEUTILS[name[10:]], "all") if name[10:] in RUBY_FILEUTILS else ("unread",)
            return RUBY_CALLS.get(name)
        if name.startswith(PYTHON_RUNS) or name.startswith("subprocess.") and name[11:] in SUBPROCESS_RUNS:
            return ("run",)
        return PYTHON_CALLS.get(name)

    def arguments(self, j):
        """(the arguments of a call whose name ends before j, each a list of tokens, the index past them), or (None, j) for a python name that is
        not called. perl and ruby take them without a ( too."""
        t, args, cur, depth = self.toks, [], [], 0
        paren = j < len(t) and t[j] == ("op", "(")
        if paren:
            j += 1
        elif self.lang == "python":
            return None, j
        while j < len(t):
            tick()
            kind, v = t[j]
            if kind == "op" and v in ("(", "[", "{"):
                depth += 1
            elif kind == "op" and v in (")", "]", "}"):
                if depth == 0:
                    j += paren
                    break
                depth -= 1
            elif depth == 0 and not paren and (kind == "op" and v in (";", "\n", "||", "&&", "?") or kind == "id" and v in STATEMENT_END):
                break
            if depth == 0 and kind == "op" and (v == "," or v == "=>" and self.lang == "perl"):
                args.append(cur)
                cur = []
            else:
                cur.append(t[j])
            j += 1
        if cur:
            args.append(cur)
        return args, j

    @staticmethod
    def value(arg):
        """("str", V), ("num",), ("list", [V..]), ("kw", NAME, VALUE), or ("other",) for anything else."""
        if len(arg) >= 3 and arg[0][0] == "id" and arg[1] in (("op", "="), ("op", ":")):
            return ("kw", arg[0][1], CodeReader.value(arg[2:]))
        if len(arg) == 1:
            kind, v = arg[0]
            if kind in ("str", "list"):
                return (kind, v)
            if kind == "num" or (kind == "id" and v in ("undef", "None", "nil")):
                return ("num",)
        if len(arg) >= 2 and arg[0] in (("op", "["), ("op", "(")) and arg[-1] in (("op", "]"), ("op", ")")):
            inner = [x for x in arg[1:-1] if x != ("op", "\n")]
            if inner and inner[-1] == ("op", ","):
                inner = inner[:-1]
            if all(x[0] == "str" for x in inner[::2]) and all(x == ("op", ",") for x in inner[1::2]):
                return ("list", [x[1] for x in inner[::2]])
        return ("other",)

    def effects(self):
        """(the shell lines of what the program runs and writes, the first reason it cannot be read or None). The calls among the arguments of
        another are read too, also after one that cannot be read."""
        k = 0
        while k < len(self.toks):
            try:
                k = self.step(k)
            except Unread as e:
                self.why = self.why or str(e)
                k += 1
        return self.out, self.why

    def step(self, k):
        """Returns the index of the next token to read."""
        t, lang = self.toks, self.lang
        tick()
        kind, v = t[k]
        prev = t[k - 1] if k else ("op", ";")
        nxt = t[k + 1] if k + 1 < len(t) else ("op", ";")
        if lang == "python" and (kind, v) in (("id", "import"), ("id", "from")) and prev[0] == "op" and prev[1] in (";", "\n", ":"):
            while k < len(t) and t[k] not in (("op", ";"), ("op", "\n")):
                k += 1  # an import names, it calls nothing
            return k
        if kind == "cmd":
            self.out.append(v)
        elif kind == "icmd":
            raise Unread("a %s backtick command that takes a value from the program" % lang)
        elif kind == "subst" and v[0].count("e") >= 2:
            raise Unread("perl's s///ee runs the text its replacement makes as code")
        elif kind == "subst" and "e" in v[0]:
            out, why = code_effects("perl", v[1])
            self.out += out
            if why:
                raise Unread(why)
        elif lang == "perl" and kind == "op" and (v == "&" and prev[0] not in ("var", "num", "str", "id") and prev[1] not in (")", "]", "}") and nxt[0] == "var"
                                                  or v == "&" and nxt == ("op", "{") or v == "->" and (nxt[0] == "var" or nxt == ("op", "("))):
            raise Unread("a perl call through a reference the guard cannot read")
        elif lang == "python" and kind == "op" and v == "." and nxt[0] == "id" and nxt[1] in PYTHON_PATH_METHODS and t[k + 2:k + 3] == [("op", "(")]:
            self.path_method(k)
            return k + 2
        elif kind == "id":
            if v in DYNAMIC[lang] and (lang == "ruby" or prev != ("op", ".")) or lang == "perl" and v == "eval" and nxt != ("op", "{"):
                raise Unread("%s's %s runs code the program builds" % (lang, v))
            if lang == "python" and prev != ("op", "."):
                dotted = self.name_at(k)[0]
                if dotted in PYTHON_DYNAMIC_CALLS or dotted.startswith(PYTHON_DYNAMIC_MODULES) and not dotted.startswith(PYTHON_READ_MODULES):
                    raise Unread("python's %s runs code the program builds or loads" % dotted)
            if prev in (("op", "."), ("op", "->"), ("op", "::")) or (lang != "python" and nxt in (("op", "=>"), ("op", ":"))) or (prev == ("op", "{") and nxt == ("op", "}")):
                return k + 1  # a method of another object, a hash key
            name, j = self.name_at(k)
            what = self.kind_of(name)
            if what:
                args, _ = self.arguments(j)
                if args is None:
                    raise Unread("python's %s named and not called, which the guard does not follow" % name)
                self.call(name, what, args)
                return j  # another call may be among its arguments
        return k + 1

    def call(self, name, what, args):
        vals = [self.value(a) for a in args]
        pos, kws = [a for a in vals if a[0] != "kw"], {a[1]: a[2] for a in vals if a[0] == "kw"}
        if what[0] == "unread":
            raise Unread("%s's %s runs or writes in a way the guard does not read" % (self.lang, name))
        if what[0] == "run":
            return self.run(name, pos, kws, self.feeds(name, args, pos, kws))
        if what[0] == "open":
            return self.open_(name, what[1], args, pos, kws)
        effect, how = what
        paths = []
        for a in pos[:1] if how == "first" else pos[:2] if how == "two" else pos:
            if a[0] == "str":
                paths.append(a[1])
            elif a[0] == "list":
                paths += a[1]
            elif a[0] != "num" or how != "all":
                raise Unread("%s's %s with a path the guard cannot read" % (self.lang, name))
        if not paths or (how == "two" and len(paths) < 2):
            raise Unread("%s's %s with a path the guard cannot read" % (self.lang, name))
        self.out += as_effect(effect, paths)

    def feeds(self, name, args, pos, kws):
        """True when the call writes into the standard input of the command it runs."""
        if self.lang == "python":
            if name == "os.popen":
                return len(pos) > 1 and (pos[1][0] != "str" or "w" in pos[1][1])
            stdin = [a[2:] for a in args if a[:2] == [("id", "stdin"), ("op", "=")]]
            return "input" in kws or any([v for _, v in x] not in (["subprocess", ".", "DEVNULL"], ["DEVNULL"], ["None"]) for x in stdin)
        if self.lang == "ruby":
            if name == "IO.popen":
                return len(pos) > 1 and (pos[1][0] != "str" or bool(re.search(r"[w+]", pos[1][1])))
            return name.startswith("Open3.popen") or name.startswith("Open3.capture") and "stdin_data" in kws
        return False

    def run(self, name, pos, kws, feeding=False):
        cwd = ""
        for key, v in kws.items():
            if key == "cwd" and v[0] == "str":
                cwd = "cd %s && " % shell_word(v[1])
            elif key not in SUBPROCESS_KWARGS | {"stdin_data", "mode"}:
                raise Unread("%s's %s with %s=, which the guard does not read" % (self.lang, name, key))
        if feeding:  # the command reads what the program writes into it
            cmds = []
            saved, self.out = self.out, cmds
            try:
                self.run(name, pos[:1] if self.lang == "python" and name == "os.popen" or self.lang == "ruby" and name == "IO.popen" else pos, kws)
            finally:
                self.out = saved
            self.out += [fed(self.lang, c) for c in cmds]
            return None
        if self.lang == "python" and name.startswith(PYTHON_RUNS):  # the arguments are the command
            lists, strs = [a for a in pos if a[0] == "list"], [a[1] for a in pos if a[0] == "str"]
            if lists and len(lists) == 1:
                return self.out.append(cwd + shlex.join(lists[0][1]))
            if not lists and len(strs) >= 2 and len(strs) == len(pos):
                return self.out.append(cwd + shlex.join(strs[1:]))
            raise Unread("python's %s with a command the guard cannot read" % name)
        if pos and pos[0][0] == "list" and len(pos) == 1:
            return self.out.append(cwd + shlex.join(pos[0][1]))
        if pos and all(a[0] == "str" for a in pos):
            return self.out.append(cwd + (pos[0][1] if len(pos) == 1 else shlex.join(a[1] for a in pos)))
        raise Unread("%s's %s with a command the guard cannot read" % (self.lang, name))

    def open_(self, name, how, args, pos, kws):
        if how == "perl":  # open FH, SPEC; open FH, MODE, PATH [, LIST]
            spec = pos[1:]
            if not spec or spec[0][0] != "str":
                raise Unread("perl's open with a mode or a file the guard cannot read")
            mode = spec[0][1].strip()
            if len(spec) == 1:  # the mode is in the text, before the name, or a | before or after a command
                if mode.startswith("|") or mode.endswith("|"):
                    cmd = mode.strip("|").strip()
                    if cmd in ("", "-"):
                        raise Unread("perl's open of a fork, which the guard does not read")
                    return self.out.append(fed("perl", cmd) if mode.startswith("|") else cmd)  # the program writes into CMD
                m = re.match(r"^(\+?>>?|\+<)\s*(.*)$", mode)
                if m and not m.group(2).startswith("&"):
                    self.out += as_effect("write", [m.group(2).strip()])
                return
            if "|" in mode:
                rest = spec[1:]
                if all(a[0] == "str" for a in rest):
                    cmd = rest[0][1] if len(rest) == 1 else shlex.join(a[1] for a in rest)
                    return self.out.append(fed("perl", cmd) if mode.startswith("|") else cmd)  # the program writes into CMD
                raise Unread("perl's open of a pipe to a command the guard cannot read")
            if re.match(r"^(\+?>|\+<)", mode) and "&" not in mode:
                if spec[1][0] != "str":
                    raise Unread("perl's open for writing of a path the guard cannot read")
                self.out += as_effect("write", [spec[1][1]])
            return
        if how == "os":  # written with O_WRONLY, O_RDWR, O_CREAT, O_TRUNC or O_APPEND
            flags = args[1] if len(args) > 1 else []
            names = [v for kind, v in flags if kind == "id" and v != "os"]
            if any(not re.fullmatch(r"O_[A-Z_]+", x) for x in names) or any(kind not in ("id", "op") for kind, _ in flags):
                raise Unread("os.open with flags the guard cannot read")
            if any(re.search(r"O_(WRONLY|RDWR|CREAT|TRUNC|APPEND)", x) for x in names):
                if not pos or pos[0][0] != "str":
                    raise Unread("os.open for writing of a path the guard cannot read")
                self.out += as_effect("write", [pos[0][1]])
            return
        first = pos[0] if pos else kws.get("file", ("other",))
        if how in ("ruby", "ruby-read") and first[0] == "str" and first[1].lstrip().startswith("|"):
            mode = pos[1] if len(pos) > 1 else kws.get("mode", ("str", "r"))
            cmd = first[1].lstrip()[1:].strip()
            return self.out.append(fed("ruby", cmd) if how == "ruby" and (mode[0] != "str" or re.search(r"[wa+]", mode[1])) else cmd)
        if how == "ruby-read" or how == "ruby" and name in ("open", "Kernel.open"):
            if first[0] != "str":
                raise Unread("ruby's %s of a name the guard cannot read (a | at its start runs a command)" % name)
            if how == "ruby-read":
                return
        mode = pos[1] if len(pos) > 1 else kws.get("mode", ("str", "r"))
        if mode[0] != "str":
            raise Unread("%s's %s with a mode the guard cannot read" % (self.lang, name))
        if re.search(r"[wax+]", mode[1]):
            if first[0] != "str":
                raise Unread("%s's %s for writing of a path the guard cannot read" % (self.lang, name))
            self.out += as_effect("write", [first[1]])

    def path_method(self, k):
        """pathlib.Path(LITERAL).METHOD(..) at the . at k; on any other receiver the path cannot be read, but for .open() that reads. The index
        past the call."""
        t, method = self.toks, self.toks[k + 1][1]
        args, j = self.arguments(k + 2)
        vals = [self.value(a) for a in args or []]
        path = None
        if t[k - 1] == ("op", ")"):
            d, s = 0, k - 1  # the ( that the ) before the . closes, and the name before it
            while s >= 0:
                d += t[s] == ("op", ")")
                d -= t[s] == ("op", "(")
                if d == 0:
                    break
                s -= 1
            inner = t[s + 1:k - 1]
            head = t[s - 1][1] if s >= 1 and t[s - 1][0] == "id" else ""
            if head in ("Path", "PosixPath", "PurePath") and len(inner) == 1 and inner[0][0] == "str":
                path = inner[0][1]
        effect = PYTHON_PATH_METHODS[method]
        if effect == "open":
            mode = next((a for a in vals if a[0] != "kw"), None) or next((a[2] for a in vals if a[0] == "kw" and a[1] == "mode"), ("str", "r"))
            if mode[0] != "str" or re.search(r"[wax+]", mode[1]):
                if path is None or mode[0] != "str":
                    raise Unread("python's .open() for writing of a path or with a mode the guard cannot read")
                self.out += as_effect("write", [path])
            return j
        if path is None or effect == "unread":
            raise Unread("python's .%s() of a path the guard cannot read" % method)
        if effect in ("move", "symlink", "link"):
            target = vals[:1]
            if not target or target[0][0] != "str":
                raise Unread("python's .%s() to a path the guard cannot read" % method)
            self.out += as_effect(effect, [target[0][1], path] if effect in ("symlink", "link") else [path, target[0][1]])
            return j
        self.out += as_effect(effect, [path])
        return j


def simple_commands(text):
    """The simple commands of a line as the shell cuts it: at every ; & | and newline, and at the of a group, that no quote, backslash or
    substitution holds."""
    out, start, k, quote, stack, subs, n = [], 0, 0, "", [], 0, len(text)
    while k < n:
        if not k % 4096:
            tick()
        c = text[k]
        if quote == "'":
            quote = "" if c == "'" else quote
        elif c == "\\":
            k += 2
            continue
        elif quote == '"':
            quote = "" if c == '"' else quote
        elif c in "'\"":
            quote = c
        elif c == "(":
            sub = text[k - 1:k] in ("$", "<", ">")
            stack.append(sub)
            subs += sub
            if not subs:
                out.append(text[start:k])
                start = k + 1
        elif c == ")" and stack and stack[-1]:
            stack.pop()
            subs -= 1
        elif c in ";&|\n)" and not subs:
            if c == ")" and stack:
                stack.pop()
            out.append(text[start:k])
            start = k + 1
        k += 1
    out.append(text[start:])
    return [x.strip() for x in out if x.strip()]


def command_key(text):
    """What the plain cut of the line makes the first segment of a simple command."""
    return re.split(r"[;&|\n]", text, maxsplit=1)[0].strip().lstrip("({ \t").strip()


@functools.lru_cache(maxsize=64)
def line_commands(command):
    """{command_key: [simple commands]} of a line and of its substitutions: where program_strings finds the whole text of a segment that the plain
    cut ended early."""
    index = {}
    for text in [command] + substitutions(command):
        for sc in simple_commands(text):
            index.setdefault(command_key(sc), []).append(sc.lstrip("({ \t"))
    return index


def program_strings(command, seg):
    """[(text, readable, what)] as handed_strings gives them, for the program text of the segment's interpreter: a line for each command it runs
    and each file it writes; readable None with the reason when it cannot be read."""
    toks, i = parsed(seg)
    if i >= len(toks) or interpreter_of(os.path.basename(toks[i])) is None:
        return []
    out = []
    for text in dict.fromkeys(line_commands(command).get(command_key(seg)) or [seg.lstrip("({ \t")]):
        out += command_program(text)
    return list(dict.fromkeys(out))


@functools.cache
def command_program(text):
    """program_strings of one simple command (cleared with each call)."""
    words = list(lex(text))
    names = [w for w, _ in words]
    j = skip_wrappers(list(names))[0]
    prog = os.path.basename(names[j]) if j < len(names) else ""
    lang, what = interpreter_of(prog), "%s's program text" % prog
    if lang is None or (lang == "sed" and "--sandbox" in names):
        return []
    out, plain, k = [], [], j + 1
    while k < len(words):
        t = words[k][0]
        if LEADING_REDIR.match(t):
            k += 2 if BARE_REDIR.match(t) else 1
            continue
        plain.append(words[k])
        k += 1
    for body, x in program_words(lang, plain):
        if x and ("$(" in body or "`" in body):
            out.append(("%s is built by a command substitution" % what, None, what))
            continue
        texts, why = program_effects(lang, body)
        if why:
            out.append((why, None, what))
        out += [(c, True, what) for c in texts]
    return list(dict.fromkeys(out))


# --- a shell that reads its program from its standard input or from a file the line writes (sh -s, bash <<< TEXT, echo TEXT | sh, . /dev/stdin)

SOURCES = {"source", "."}  # run a file in the shell itself, as sh FILE does in a new one
STDIN_NAMES = {"-", "/dev/stdin", "/dev/fd/0", "/proc/self/fd/0"}
SHELL_VALUE_OPTS = re.compile(r"^(?:[-+][A-Za-z]*[oO]|--rcfile|--init-file)$")  # shell options that take the next word
SHELL_STDIN_OPT = re.compile(r"^-[A-Za-z]*s[A-Za-z]*$")  # the program is read from the standard input, the words are its arguments
STDIN_REDIR = re.compile(r"^0?(<<<|<<-?|<>|<&|<)(.*)$", re.S)  # here-string, heredoc, file, descriptor
XARGS_REPLACE = re.compile(r"^(?:-I|-i|--r(?:e(?:p(?:l(?:a(?:ce?)?)?)?)?)?(?:=|$))")  # xargs puts its input into the words of the command; --r is already --replace
PRINTERS = {"echo", "printf"}  # the line shows what they write
PASSERS = {"cat", "tee"}  # hand their standard input on (cat with no file, tee always)
PRINTF_CONV = re.compile(r"%(?:%|[-+ 0#']*(\*|\d+)?(?:\.(\*|\d*))?([a-zA-Z]))")
FED_NOTE = ("write the script to a file with your file tool and run it with `bash FILE` (a heredoc on the command line is read too)")


def shell_source(prog, rest, pre):
    """Where a shell (or source and .) takes its program from: "string" (shell_string reads it), ("file", NAME), "stdin", ("either", NAMES, STDIN)
    when the options cannot be read, or None."""
    if prog not in SHELLS and prog not in SOURCES:
        return None
    x = next((k for k, t in enumerate(pre) if os.path.basename(t) == "xargs"), None)
    replaces = x is not None and any(XARGS_REPLACE.match(t) for t in pre[x + 1:])
    words, k = [], 0
    while k < len(rest):  # a process substitution is a word (the name of a file)
        t = rest[k]
        if t.startswith(("<(", ">(")) or not LEADING_REDIR.match(t):
            words.append(t)
        elif BARE_REDIR.match(t):
            k += 1
        k += 1
    k, ends, readable, _ = read_options(prog, words)
    if not readable:
        c = next((j for j, t in enumerate(words) if SHELL_C.match(re.split(r"[<>]", t)[0])), None) if prog in SHELLS else None
        if c is None:
            names = [t for t in words[k:] if not t.startswith(("-", "+")) or t in STDIN_NAMES or len(t) < 2]
            return ("either", [t for t in names if t not in STDIN_NAMES], prog in SHELLS or x is not None or any(t in STDIN_NAMES for t in names))
        ends, k = "c", c + 1
    if "c" in ends:
        return "stdin" if x is not None and (k >= len(words) or replaces) else "string"
    if "s" in ends:
        return "stdin"
    if k < len(words):
        return "stdin" if words[k] in STDIN_NAMES else ("file", words[k])
    return "stdin" if prog in SHELLS or x is not None else None  # xargs brings the name of a file from it


def stdin_redirect(toks):
    """("<<<", TEXT), ("<<", DELIM), ("<", FILE), ("<&", N), or None; the last one counts."""
    last, k = None, 0
    while k < len(toks):
        t = toks[k]
        m = STDIN_REDIR.match(t)
        if m and not t.startswith("<("):
            op, val = m.group(1), m.group(2)
            if not val and k + 1 < len(toks):
                val, k = toks[k + 1], k + 1
            last = (op, val)
        elif BARE_REDIR.match(t):
            k += 1
        k += 1
    return last


def here_string_expands(seg):
    """True when the outer shell expands the word of the last here-string of a segment."""
    words, out = lex(seg), False
    for k, (w, e) in enumerate(words):
        m = re.match(r"^0?<<<", w)
        if m:
            out = e if w[m.end():] else (k + 1 < len(words) and words[k + 1][1])
    return out


def printf_text(fmt, args):
    """Close enough to read a command in it: the escapes decoded, a conversion given its argument as it is, the format used again while arguments
    are left."""
    fmt, args, out = escapes_decoded(fmt), list(args), []
    while True:
        used, last = False, 0
        for m in PRINTF_CONV.finditer(fmt):
            tick()
            out.append(fmt[last:m.start()])
            last = m.end()
            if m.group() == "%%":
                out.append("%")
                continue
            for star in (m.group(1), m.group(2)):
                if star == "*" and args:
                    args.pop(0)
            a, used = (args.pop(0) if args else ""), True
            out.append(escapes_decoded(a) if m.group(3) == "b" else a[:1] if m.group(3) == "c" else a)
        out.append(fmt[last:])
        if not args or not used:
            return "".join(out)


def printed(prog, words):
    """echo's words as they are and with their escapes decoded (sh's echo decodes them); nothing for printf -v, which assigns."""
    if prog == "echo":
        k = 0
        while k < len(words) and re.fullmatch(r"-[neE]+", words[k]):
            k += 1
        raw = " ".join(words[k:])
        return list(dict.fromkeys([raw, escapes_decoded(raw)]))
    if words[:1] == ["--"]:
        words = words[1:]
    if not words or words[0].startswith("-v"):
        return []
    return [printf_text(words[0], words[1:])]


def plain_words(rest):
    out, k = [], 0
    while k < len(rest):
        t = rest[k]
        if BARE_REDIR.match(t):
            k += 1
        elif not LEADING_REDIR.match(t) and not REDIR.match(t):
            out.append(t)
        k += 1
    return out


def input_of(ps, n, depth=0):
    """What the command ps[n] reads on its standard input: (the texts the line shows, what gives it when the guard cannot read it or None). A
    heredoc gives none: the plain split reads its body."""
    seg = ps[n].text
    r = stdin_redirect(parsed(seg)[0])
    if r:
        op, val = r
        if op == "<<<":
            return ([], "a here-string that a variable, a substitution or a glob builds") if here_string_expands(seg) else ([val], None)
        if op in ("<<", "<<-") or (op == "<" and val == "/dev/null") or (op == "<&" and val == "-"):
            return [], None
        if not ((op == "<" and val in STDIN_NAMES - {"-"}) or (op == "<&" and val == "0")):
            if not val or val.startswith(("<(", "(")):
                return [], "a process substitution"  # the cut that takes the substitution out leaves the < with no word
            return [], ("descriptor %s" % val) if op == "<&" else ("the file %s" % val)
    if ps[n].piped and n > 0:
        return output_of(ps, n - 1, depth)
    return [], None


def output_of(ps, m, depth=0):
    """What the command ps[m] writes to its standard output, as input_of says it."""
    seg = ps[m].text
    toks, i = parsed(seg)
    if i >= len(toks):
        return [], "a command the guard cannot read"
    prog, rest = os.path.basename(toks[i]), toks[i + 1:]
    if prog in PRINTERS:
        if any(e for _, e in lex(seg)):
            return [], "%s of a word that a variable, a substitution or a glob builds" % prog
        return printed(prog, plain_words(rest)), None
    if prog in PASSERS and depth < 8:
        if prog == "cat" and [t for t in operands(rest) if t != "-"]:
            return [], "the files cat reads"
        return input_of(ps, m, depth + 1)
    return [], "the output of %s" % prog


@functools.lru_cache(maxsize=64)
def pass_writes(ps, here):
    """{real path: (index, what)}, the first writer of each."""
    out = {}
    for m, p in enumerate(ps):
        tick()
        toks, i = parsed(p.text)
        for what, dest in write_targets(toks, i):
            if dest:
                out.setdefault(resolve(here, dest), (m, what))
    return out


def program_fed(ps, n, here):
    """What the shell ps[n] runs when that is not a -c string or a file that was there before the command: (texts, why), as input_of says it."""
    toks, i = parsed(ps[n].text)
    if i >= len(toks):
        return [], None
    src = shell_source(os.path.basename(toks[i]), toks[i + 1:], toks[:i])
    if src == "stdin":
        return stdin_of(ps, n, toks, i)
    if not isinstance(src, tuple):
        return [], None
    if src[0] == "file":
        return file_fed(ps, src[1], here)
    texts, why = stdin_of(ps, n, toks, i) if src[2] else ([], None)  # the standard input and every file that may be the program
    for name in src[1]:
        more, w = file_fed(ps, name, here)
        texts, why = texts + more, why or w
    return texts, why


def stdin_of(ps, n, toks, i):
    """As input_of says it; behind xargs -a FILE the words come from a file the guard cannot read."""
    name = xargs_arg_file(toks, i)
    if name is not None:
        return [], "the file %s that xargs -a reads" % (name or "(a word the guard cannot read)")
    return input_of(ps, n)


def xargs_arg_file(toks, i):
    """"" when its name is not on the line, None when no xargs reads a file."""
    for x in (k for k in range(min(i, len(toks))) if os.path.basename(toks[k]) == "xargs" and not assignment(toks[k])):
        for k, v in xargs_options(toks, x, min(i, len(toks)))[0]:
            t = toks[k]
            value = toks[v] if v is not None else (toks[k + 1] if k + 1 < len(toks) else "")
            name = t.split("=", 1)[0]
            if name.startswith("--"):
                if len(name) > 2 and name.startswith("--a") and "--arg-file".startswith(name):
                    return t.split("=", 1)[1] if "=" in t else value
                continue
            for j, c in enumerate(t[1:], 1):  # a letter that takes a value ends the cluster
                if "-" + c in XARGS_VALUE_OPTS or c in "eil":
                    if c == "a":
                        return t[j + 1:] or value
                    break
    return None


def file_fed(ps, name, here):
    """As program_fed says it."""
    if name.startswith(("<(", ">(")):
        return [], "a process substitution"
    w = pass_writes(ps, here).get(resolve(here, name))
    if w is None:
        return [], None
    m, what = w
    if what == "a redirection":
        return output_of(ps, m)
    if what == "tee":
        return input_of(ps, m)
    return [], "%s, which writes %s in the same command" % (what, name)


def xargs_options(toks, x, end):
    """[(index, index of its value word or None)] and the index past them, up to the first word that is no option (or end)."""
    out, k = [], x + 1
    while k < end:
        t = toks[k]
        if is_redirection(t):
            k = past_redirections(toks, k)
            continue
        if t == "--":
            out.append((k, None))
            k += 1
            break
        if len(t) < 2 or not t.startswith("-"):
            break
        if wrapper_option("xargs", t) == 1 and k + 1 < end:
            out.append((k, k + 1))
            k += 2
        else:
            out.append((k, None))
            k += 1
    return out, k


def xargs_replacements(toks, i):
    """(reps, unread): every replacement string an xargs before the program sets, as written, and unread True when one is set where the guard
    cannot tell it."""
    xs = [k for k in range(min(i, len(toks))) if os.path.basename(toks[k]) == "xargs" and not assignment(toks[k])]
    if not xs:
        return None, False
    reps, unread = [], False
    for x in xs:
        for k, v in xargs_options(toks, x, min(i, len(toks)))[0]:
            t = toks[k]
            value = toks[v] if v is not None else ""
            name = t.split("=", 1)[0]
            if t in ("-I", "-J"):
                reps.append(value)
            elif re.match(r"^-[IJi]", t):
                reps.append(t[2:] or ("{}" if t == "-i" else value))
            elif t == "--replace":
                reps.append("{}")
            elif t.startswith("--replace="):
                reps.append(t[len("--replace="):])
            elif re.match(r"^-[^-]", t) and re.search(r"[IJi]", t[2:]):
                j = 2 + re.search(r"[IJi]", t[2:]).start()
                unread = True
                reps.append(t[j + 1:] or ("{}" if t[j] == "i" else value))
            elif len(name) > 2 and name.startswith("--r") and "--replace".startswith(name):  # no other long option of xargs starts with r
                unread = True
                reps.append(t.split("=", 1)[1] if "=" in t else "{}")
    return reps, unread


def xargs_replaced(ps, n):
    """The -c strings a shell behind xargs -I runs, one per line of the input that the line shows. Empty when the input cannot be read; raises
    TooManyItems past MAX_XARGS."""
    toks, i = parsed(ps[n].text)
    if i >= len(toks) or os.path.basename(toks[i]) not in SHELLS:
        return []
    repl = xargs_replace_of(toks, i)
    inner = shell_string(os.path.basename(toks[i]), toks[i + 1:], raw=True) if repl else None
    if inner is None or repl not in inner:
        return []
    texts, why = input_of(ps, n)
    if why:
        return []
    items = dict.fromkeys(line.strip() for t in texts for line in t.splitlines() or [""])
    if len(items) > MAX_XARGS:
        raise TooManyItems("xargs")
    return [inner.replace(repl, item) for item in items]


def xargs_program_refusal(toks, i):
    """The reason the program xargs runs comes from its input, or None."""
    reps, _ = xargs_replacements(toks, i)
    if reps is None:
        return None
    if i < len(toks) and os.path.basename(toks[i]) in SHELLS and not any(SHELL_C.match(t) for t in toks[i + 1:]) and \
            not isinstance(shell_source(os.path.basename(toks[i]), toks[i + 1:], toks[:i]), tuple):
        # xargs hands the shell the input as its words, so it may be -c and a command line
        return ("a shell behind xargs with no -c string and no script written out (%s) takes its options and its command line from the input "
                "(`echo -c 'git push' | xargs sh`), which could be git push or a lead's verb, and is not available to an agent; write the command out"
                % " ".join(toks[i:i + 2]))
    if i < len(toks) and INTERPRETER_NAME.fullmatch(os.path.basename(toks[i])):
        how, text = interpreter_program(os.path.basename(toks[i]), without_redirections(toks[i + 1:]))
        if how in ("none", "open") or (how == "code" and any(r in text for r in reps)) or (how == "script" and any(text.startswith(r) for r in reps)):
            # The program option and its text, or the text alone, come from the input. A script whose name only ends in the input (./{}, tests/{}) stays
            # a file.
            return ("an interpreter behind xargs (%s) with no program written out, or with a replacement string in its program or at the start of its script's "
                    "name, takes its program from the input, which could run git push or a lead's verb, and is not available to an agent; write the program to "
                    "a file with your file tool and run that file, or write the script's name with a directory before the replacement (./{})"
                    % " ".join(toks[i:i + 3]))
    xs = [k for k in range(min(i, len(toks))) if os.path.basename(toks[k]) == "xargs" and not assignment(toks[k])]
    own = {k for x in xs for o in xargs_options(toks, x, min(i, len(toks)))[0] for k in o if k is not None}
    if i >= len(toks):
        # A wrapper there runs what the input names. Any other word is the program in another reading of the options, judged there.
        j = xargs_options(toks, xs[0], len(toks))[1]
        if j < len(toks) and os.path.basename(toks[j]) in WRAP and not assignment(toks[j]):
            return ("xargs with a wrapper after it and no program written out (%s) runs the program its input names, which could be git push or a lead's verb, "
                    "and is not available to an agent; write the program out on the line" % " ".join(toks[xs[0]:]))
        return None
    words = [toks[k] for k in range(xs[0] + 1, i + 1) if k not in own and k not in xs and not env_value(toks, xs[0], k, i, reps)]
    hit = next((w for w in words for r in reps if r and r in w), None)
    if hit is not None:
        return ("xargs with its replacement string in the program word or in a word in front of it (%s) takes the program from its input, which could be git "
                "push or a lead's verb, and is not available to an agent; write the program out on the line" % hit)
    return None


def env_value(toks, x, k, i, reps):
    """True when toks[k] is an assignment that an env behind xargs reads, with every replacement string in the VALUE only, and the NAME decides
    nothing about what runs."""
    m = ASSIGNMENT.match(toks[k])
    if not m or "" in reps or any(r in m.group(0) for r in reps) or not any(os.path.basename(toks[j]) == "env" for j in range(x + 1, k)):
        return False
    prog = os.path.basename(toks[i]) if i < len(toks) else ""
    if prog in SHELLS or prog in SOURCES or prog == "eval" or INTERPRETER_NAME.fullmatch(prog):
        return False
    name = m.group(1)
    return not (name in RESTRICTED_ENV or name.startswith(RESTRICTED_ENV_PREFIX) or name in STRING_ENV or name in SOURCED_ENV)


def fed_refusal(prog, why):
    return TextReason("%s takes its program from %s, which the guard cannot read, so it is not available to an agent; %s" % (prog, why, FED_NOTE))


def own_script(path, here):
    """True when path, named from here, is a file in the lib directory of this tool or of the installed copy, or for ROOT_SCRIPTS one at the root."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import paths as P
    installed = P.installed_tool_root()
    roots = {os.path.dirname(os.path.dirname(os.path.realpath(os.path.abspath(__file__))))} | ({os.path.realpath(installed)} if installed else set())
    top = os.path.basename(path) in ROOT_SCRIPTS
    return os.path.dirname(resolve(here, path)) in (roots if top else {os.path.join(r, "lib") for r in roots})


def pure_campaign_args(args):
    """Only the literal supplied-file check, with no campaign id. Option values are kept: dropping all '-' words mistakes a filename for a flag."""
    if not args or args[0] != "check" or any(
            builds_word(w) or any(c in w for c in "*?[]{}") for w in args):
        return False
    seen = set()
    i = 1
    while i < len(args):
        flag, equal, value = args[i].partition("=")
        i += 1
        if flag == "--" and i == len(args):
            break
        if flag in seen:
            return False
        seen.add(flag)
        if flag == "--json" and not equal:
            continue
        if flag != "--spec":
            return False
        if not equal:
            if i == len(args) or args[i].startswith("--"):
                return False
            value = args[i]
            i += 1
        if not value:
            return False
    return "--spec" in seen


PY_FLAGS = frozenset("bBdEhiIOPqRsSuvVx?")  # no value; X and W take one, c and m end the options
PY_LONG = {"--help": 0, "--version": 0, "--help-env": 0, "--help-xoptions": 0, "--help-all": 0, "--check-hash-based-pycs": 1}  # how many words each takes
SHELL_FLAGS = frozenset("abefhkmnptuvxBCEHPTilrD")  # no value; o and O take the next word each, c and s say where the program is
SHELL_LONG = {"--rcfile": 1, "--init-file": 1, "--debug": 0, "--debugger": 0, "--dump-po-strings": 0, "--dump-strings": 0, "--help": 0, "--login": 0,
              "--noediting": 0, "--noprofile": 0, "--norc": 0, "--posix": 0, "--pretty-print": 0, "--protected": 0, "--restricted": 0, "--verbose": 0, "--version": 0, "--wordexp": 0}
UNREAD_NAME = re.compile(r"[$`*?\[{]")  # a file name whose last part has one of these is built or expanded by the shell
BUILT_VALUE = re.compile(r"\$\(|\$\{|`")  # unquoted, it may be cut into more words or none, so where the options end is not known


def is_redirection(t):
    return not t.startswith(("<(", ">(")) and bool(LEADING_REDIR.match(t) or REDIR.match(t))


def past_redirections(rest, k):
    """The shell takes redirections out before the program sees the words, so one between a wrapper's option and its value does not take the
    value's place."""
    while k < len(rest) and is_redirection(rest[k]):
        k += 2 if BARE_REDIR.match(rest[k]) else 1
    return k


def without_redirections(words):
    """rest as the program sees it. A word that reads as a redirection but holds a blank or a separator was quoted, and stays."""
    out, k = [], 0
    while k < len(words):
        t = words[k]
        if is_redirection(t) and not quoted_string(t):
            k += 2 if BARE_REDIR.match(t) else 1
        else:
            out.append(t)
            k += 1
    return out


def read_options(prog, rest):
    """The options of an interpreter at the start of its words rest: (k, ends, readable, dirs). k: the first word past them; ends: the letters that
    say the program is not a file; readable False when the guard cannot tell where they end; dirs: the directories source -p names."""
    py = bool(re.match(r"^python[0-9.]*$", prog))
    k, ends, dirs, shorts = 0, "", [], False

    def value(k):  # (the index past the value of an option whose value starts at k, the value or None)
        if k < len(rest) and is_redirection(rest[k]):  # a redirection, or a quoted value that reads as one: not readable
            return k, None
        return (k + 1, rest[k]) if k < len(rest) else (k, None)

    while k < len(rest):
        tick()
        t = rest[k]
        if is_redirection(t):
            k = past_redirections(rest, k)
            continue
        if t == "--" or (t == "-" and prog in SHELLS):  # a shell's `-` too; python's `-` is the standard input, source's a file named -
            k += 1
            break
        if len(t) < 2 or not (t.startswith("-") or (t.startswith("+") and prog in SHELLS)):
            break
        if BUILT_VALUE.search(t) or "<" in t or ">" in t:  # the value is the next word, unless a quote kept it
            if prog in SOURCES and t.startswith("-p"):  # every directory it may name, for own_named
                v = t[2:]
                cut = re.split(r"&?[<>]", v, maxsplit=1)[0]
                dirs.append(v)  # a $ or a backtick in it counts as the tool's
                if cut != v:  # the shell cuts the word there: the directory is the part before it or the next word
                    j = past_redirections(rest, k + 1)
                    dirs += [cut] if cut else rest[j:j + 1]
            return k, ends, False, dirs
        if prog in SOURCES:
            if not t.startswith("-p"):
                return k, ends, False, dirs
            if t == "-p" and k + 1 < len(rest) and is_redirection(rest[k + 1]):  # both directories
                j = past_redirections(rest, k + 1)
                dirs += [rest[k + 1]] + rest[j:j + 1]
                return k + 1, ends, False, dirs
            k, v = value(k + 1) if t == "-p" else (k + 1, t[2:])
            dirs.append(v or "")
            if v is None or BUILT_VALUE.search(v):
                return k, ends, False, dirs
            continue
        name = t if t.startswith("--") else None
        if not py and not name and t.startswith("-") and "-" + t in SHELL_LONG:  # bash's long name with one dash
            if prog == "sh":  # sh may be bash (a long name) or another shell (letters)
                return k, ends, False, dirs
            if prog == "bash" and not shorts:
                name = "-" + t
        if name:
            n = (PY_LONG if py else SHELL_LONG).get(name)
            if n is None:
                return k, ends, False, dirs
            k += 1
            for _ in range(n):
                k, v = value(k)
                if v is None or BUILT_VALUE.search(v):
                    return k, ends, False, dirs
            continue
        shorts, need = True, 0
        for j, c in enumerate(t[1:], 1):
            if py and c in "XW":
                need = 0 if t[j + 1:] else 1
                break
            if py and c in "cm":  # the options end here
                return k + 1, ends + c, True, dirs
            if not py and c in "cs":
                ends += c
                continue
            if not py and c in "oO":  # each takes the next word
                if any(x not in "oO" for x in t[j + 1:]):  # bash takes the next word, another shell may take "errexit"
                    return k, ends, False, dirs
                need += 1
                continue
            if c not in (PY_FLAGS if py else SHELL_FLAGS):
                return k, ends, False, dirs
        k += 1
        for _ in range(need):
            k, v = value(k)
            if v is None or BUILT_VALUE.search(v):
                return k, ends, False, dirs
    return past_redirections(rest, k), ends, True, dirs


def interpreted(prog, rest):
    """Where an interpreter finds the file it runs among its words: (k, True) for rest[k], (None, True) when it runs no file, (None, False) when
    the guard cannot read it."""
    k, ends, readable, _ = read_options(prog, rest)
    if not readable:
        return None, False
    if ends or k >= len(rest) or (rest[k] == "-" and re.match(r"^python[0-9.]*$", prog)):
        return None, True
    return (None, False) if UNREAD_NAME.search(os.path.basename(rest[k])) else (k, True)


def scripts_of(prog, rest):
    """The indices in rest of the words that may be the lead-only script an interpreter runs: every word that names one when the options or the
    file's name cannot be read (fail closed)."""
    if prog not in SHELLS and prog not in SOURCES and not re.match(r"^python[0-9.]*$", prog):
        return []
    k, readable = interpreted(prog, rest)
    if k is None and not readable:
        return [j for j, t in enumerate(rest) if os.path.basename(t) in SCRIPTS]
    if k is None:
        k = next((j for j, t in enumerate(rest) if not t.startswith("-")), None)
    return [k] if k is not None and os.path.basename(rest[k]) in SCRIPTS else []


def own_named(prog, rest, script, here):
    """True when script, run by prog from the directory here, names the tool's own file. source -p PATH looks a name with no slash up in PATH and
    not where the shell is."""
    if prog in SOURCES and "/" not in script:
        dirs = read_options(prog, rest)[3]
        if dirs:
            return any(UNREAD_NAME.search(d) or own_script(os.path.join(d or ".", script), here) for v in dirs for d in v.split(":"))
    return own_script(script, here)


def module_calls(prog, rest, here, path=()):
    """The word lists that `python -m NAME ARGS` stands for when NAME is one of SCRIPTS and its file, found in the current directory or PYTHONPATH,
    is the tool's own."""
    if not re.match(r"^python[0-9.]*$", prog):
        return []
    k, ends, readable, _ = read_options(prog, rest)
    at = ([k - 1] if "m" in ends else []) if readable else [j for j, t in enumerate(rest) if re.match(r"-[A-Za-z?]*m", t)]
    out = []
    for j in at:
        glued = rest[j][rest[j].index("m") + 1:]
        n = j if glued else past_redirections(rest, j + 1)
        if n >= len(rest):
            continue
        name = (glued or rest[n]).replace(".", "/") + ".py"
        if os.path.basename(name) in SCRIPTS:
            out += [[f] + rest[j + 1:n] + rest[n + 1:] for f in [os.path.join(d or ".", name) for d in [".", *path]] if own_script(f, here)][:1]
    return out


def quoted_operator(seg):
    """True when the text may hold a redirection operator that is quoted or escaped: a word that reads as a redirection may then be an argument the
    program receives."""
    return "$'" in seg or '$"' in seg or any(("<" in c or ">" in c) and re.search(r"['\"\\]", c) for c in seg.split())


def piece_end(text, quote):
    """(the quote open at the end of a piece, True when it ends in a backslash that escapes the separator after it). A comment's quotes are text."""
    k, n = 0, len(text)
    while k < n:
        c = text[k]
        if quote == "'":
            quote = "" if c == "'" else quote
        elif c == "\\":
            if k + 1 >= n:
                return quote, not quote
            k += 1
        elif c == "#" and not quote and (k == 0 or text[k - 1] in " \t"):
            return "", False
        elif c == "'" and not quote:
            quote = "'"
        elif c == '"':
            quote = "" if quote else '"'
        k += 1
    return quote, False


def xargs_joined(ps, n, toks, i):
    """The command of piece n read on past the separators the plain split cut inside a quote, when an xargs stands in it, or None. Raises
    XargsUnjoined."""
    if n + 1 >= len(ps) or not any(os.path.basename(t) == "xargs" for t in toks[:i]):
        return None
    text = ps[n].text
    quote, escaped = piece_end(text, "")
    if not quote and not escaped:
        return None
    for count, p in enumerate(ps[n + 1:], 1):
        tick()
        if count > MAX_XARGS:
            raise XargsUnjoined("more than %d pieces" % MAX_XARGS)
        text = (text[:-1] + "\x01" if escaped else text) + " " + p.text
        quote, escaped = piece_end(p.text, quote)
        if not quote and not escaped:
            break
    try:
        split_words(text)
    except ValueError:
        raise XargsUnjoined("quotes the guard cannot pair")
    return text


XARGS_PLAIN = re.compile(r"(?:[A-Za-z0-9_@%+.,:=^]|\{\})(?:[A-Za-z0-9_@%+.,:=^-]|\{\})*\Z")  # a replacement string the guard matches in a word exactly as xargs does
# A brace only as the pair {}: bash expands -I{a,b} before xargs sees it, and a ~ that starts a word.


def xargs_replace_of(toks, i):
    """The replacement string the xargs before the program sets, "" when the guard cannot read it, None when none is set."""
    reps, unread = xargs_replacements(toks, i)
    if not reps:
        return None
    # Any other character may be read differently than xargs reads it: the readings below skip options, cut words at a parenthesis and take out
    # redirections.
    if unread or len(set(reps)) > 1 or not reps[0] or not XARGS_PLAIN.match(reps[0]):
        return ""
    return reps[0]


def skill_verb(prog, rest, via_xargs=False, here=".", exe=None, quoted_ops=True, xargs_rep=None, braces=True, path=()):
    """The reason a qargi command (or the script behind it, run directly) is a verb a member may not run, or None. via_xargs: its arguments come
    from standard input. here: the directory it runs in. exe: the word that names the program."""
    for words in module_calls(prog, rest, here, path):
        why = skill_verb(prog, words, via_xargs, here, exe, quoted_ops, xargs_rep, braces)
        if why:
            return why
    why = skill_verb_reading(prog, rest, via_xargs, here, exe, None, False, quoted_ops, xargs_rep, braces)
    if not why and any(is_redirection(t) and not quoted_string(t) for t in rest):
        why = skill_verb_reading(prog, rest, via_xargs, here, exe, None, True, quoted_ops, xargs_rep, braces)
    return coded(why, "member-lead-verb") if why else None


def skill_verb_reading(prog, rest, via_xargs, here, exe, at, strip, quoted_ops=True, xargs_rep=None, braces=True):
    """skill_verb for one reading of the words. strip: the area and the verb are read without the redirections. quoted_ops False: no operator of
    the segment is quoted, so a redirection is never an argument."""
    # a ) with no ( in a word closes a substitution whose start the plain split cut off: the command ends there
    cut = [t.split(")")[0] if ")" in t and "(" not in t else t for t in rest]
    # xargs sees the uncut words: if shortening a word loses a match, the replacement cannot be located safely
    if xargs_rep and any(raw != word and xargs_rep in raw and xargs_rep not in word for raw, word in zip(rest, cut)):
        xargs_rep = ""
    words = [t for t in (without_redirections(cut) if strip else cut) if not t.startswith("-")]
    name, script = prog, exe or prog
    if prog not in SCRIPTS and at is None:  # also a script a shell runs, or sources into itself
        for k in scripts_of(prog, cut):  # past the interpreter's options and their values; each word that may be it
            tick()
            why = skill_verb_reading(prog, rest, via_xargs, here, exe, k, strip, quoted_ops, xargs_rep, braces)
            if why:
                return why
        return None
    if prog not in SCRIPTS:
        k = at
        name, script, words = os.path.basename(cut[k]), cut[k], [t for t in (without_redirections(cut[k + 1:]) if strip else cut[k + 1:]) if not t.startswith("-")]
    if name in OWN_ONLY and not own_named(prog, cut, script, here):
        return None
    argv = cut if prog in SCRIPTS else cut[k + 1:]  # options too; without the redirections when no operator is quoted
    if not quoted_ops:
        argv = without_redirections(argv)
    online = next((t for t in argv if online_word(t)), None)
    if online:  # it lets any verb reach outside hosts
        return OwnReason("%s with %s reaches outside hosts (research, a registry or a pack's origin), which is the lead's to do; run the verb without it, which reads the "
                         "last result and fetches nothing, or report in your task output what you need looked up" % (name if name != "qargi" else "qargi " + " ".join(words[:2]), online))
    grant = next((t for t in argv if grant_word(t)), None) if not (name == "grant.py" and words[:1] == ["verify"]) else None  # the verifier of a grant reads the grant file it is given with --grant
    if grant:  # it uses a grant in place of the owner's words, whatever the verb
        return OwnReason("%s with %s uses a grant in place of the owner's words, and a member holds no grant and is not available to one; report in your task output the "
                         "operation that needs approval" % (name if name != "qargi" else "qargi " + " ".join(words[:2]), grant))
    if name in ("research.py", "research_fetch.py"):  # any use reaches outside hosts or writes the lead's research records
        return OwnReason("lib/%s is research (qargi discover research): it fetches from outside hosts and writes the lead's research records (STATE/research), and is the lead's "
                         "to run; report in your task output what you need researched" % name)
    if name in ("packs_origin.py", "packs_txn.py", "packs_run_draft.py"):  # the acquisition, the library transaction and the draft import behind skill|tool import, update and seal
        return ("lib/%s is behind qargi skill|tool import, update and seal (it fetches a pack from its origin, changes the pack library or imports a run's draft) "
                "and is not available to an agent" % name)
    if name == "checkout_exclude.py":  # only qargi's own link, agent and install verbs change the exclude file
        return OwnReason("lib/checkout_exclude.py writes the checkout's exclude file (the line each qargi writer adds for a file it puts in a checkout), which only the "
                         "lead's link, agent and install verbs change, and is not available to an agent; report in your task output a file that needs hiding")
    if name == "packs_audit.py" and via_xargs and (not words or xargs_rep == "" or (xargs_rep and xargs_rep in words[0])):
        # with the verb written out the input is operands; with none, or a replacement string that may stand in it, it could be store or archive-apply
        return OwnReason("packs_audit.py through xargs with no verb written out, or with a replacement string (-I, -i, --replace) that may stand in it, takes its verb "
                         "from the standard input, where store (skill accept) or archive-plan|archive-apply (the archive of a checkout's unmanaged files) could be, and "
                         "is not available to an agent; write the verb out (inventory, report and acceptance only read; scan and target write the file they are given)")
    if name == "packs_audit.py" and words[:1] and words[0].startswith("archive"):  # they move a checkout's unmanaged files; inventory reads
        return OwnReason("packs_audit.py %s plans or moves the unmanaged files of a checkout into the lead's backups (qargi packs check --archive-unmanaged, from a plan and a "
                         "token) and is the lead's to run (packs_audit.py inventory only reads and is allowed); report the unmanaged files in your task output" % words[0])
    if name == "refusal.py":
        # basis store writes a plan record that qargi plan show presents as the lead's evidence. The other verbs print or read. A verb the guard cannot
        # read could be either.
        unread = [t for t in words[:2] if any(c in t for c in UNREADABLE)]
        first, second = (words + ["", ""])[:2]
        if (first == "basis" and second not in ("moved",)) or (unread and (first == "basis" or unread[0] == first)) \
                or (via_xargs and (not words or first == "basis" or xargs_rep == "" or (xargs_rep and xargs_rep in first))):
            return OwnReason("lib/refusal.py %s writes a plan record in the lead's state (STATE/plans), which qargi plan show presents as the lead's evidence, and "
                             "is the lead's to run (refusal.py refuse, notice, check, page, sites and basis moved only print or read and are allowed, but a verb "
                             "written out); report in your task output the plan you need" % (" ".join(words[:2]) or "(no verb)"))
        return None
    # These scripts take the area or verb as their first word; the plan scripts return before the common verb check below.
    if via_xargs and name in ("packs.sh", "transfer.py", "tierplan.py", "memplan.py") and xargs_rep is not None:
        if xargs_rep == "" or (words and xargs_rep in words[0]):
            return OwnReason("%s through xargs could take its area or verb from the input, which could select a lead's verb; "
                             "write the area and verb out on the line" % name)
    if name == "capability.py":
        words = ["capability"] + words
    if name == "campaign.py" or (name in ("qargi", "jsonplan.py") and words[:1] == ["campaign"]):
        args = rest
        if prog not in SCRIPTS:
            args = rest[k + 1:]
        if name != "campaign.py":
            args = args[1:]
        if not via_xargs and pure_campaign_args(args):
            return None
        return OwnReason("campaign state requires a lead context; only literal campaign check --spec FILE [--json] is available to a member")
    if name == "linker.py":  # the engine behind packs link and unlink
        words = ["packs", "link"]
    if name == "install.sh":  # it writes outside every path the guard reads
        return OwnReason("install.sh of the tool installs, refreshes and uninstalls qargi (the links in the skills and agents directories and the install records) and is the lead's "
                         "to run; an install.sh of the clone you work in stays yours, and a change to the tool's install you report in your task output")
    if name == "install_record.py":  # so does the engine behind it
        return OwnReason("lib/install_record.py of the tool is the install engine install.sh runs: its uninstall and apply remove and relink the skills, agents and "
                         "files the install records list, and it is the lead's to run; one of the clone you work in stays yours, and a change to the tool's "
                         "install you report in your task output")
    if name == "render.py":
        return "lib/render.py is the renderer of member definitions and can run the command a definition names; it is not available to an agent"
    if name == "env.py":  # show reads; plan and apply are refused below
        words = ["env"] + words
    if name == "env_apply.py":  # the library of env plan and apply
        words = ["env", "apply"]
    if name == "discover.py":
        words = ["discover"] + words
    if name == "cloud.py":
        words = ["cloud"] + words
    if name == "medium.py":
        words = ["medium"] + words
    if name == "artifact.py":
        words = ["artifact"] + words
    if name == "generator.py":
        words = ["generator"] + words
    if name == "gate.py":
        words = ["gate"] + words
    if name == "gate_merge.py":
        words = ["gate", "merge"]
    if name == "render_verbs.py":
        words = ["render"] + words
    if name == "render_adapter.py":
        words = ["render", "adapter"]
    if name == "upgrade.sh":
        words = ["upgrade"] + words
    if name == "marshal.sh":
        words = ["marshal"] + words
    if name == "feature.sh":
        words = ["feature"] + words
    if name == "branch.sh":
        words = ["branch"] + words
    if name in ("changelog.sh", "changelog_numbers.py"):  # the script of the verb and its library
        words = ["changelog"] + words
    if name == "upstream.sh":
        words = ["upstream"] + words
    if name == "backlog.sh":
        words = ["backlog"] + words
    if name == "backlog.py":  # a direct call can apply a done with no plan
        words = ["backlog", "done"]
    if name == "ref.sh":
        words = ["ref"] + words
    if name == "task_check.py":
        words = ["review", "done"]
    if name == "finish_request.py":
        words = ["feature", "finish"]
    if name in ("push_request.sh", "push_request.py"):
        words = ["push-request"] + words
    if name == "release.sh":
        words = ["release"] + words
    if name in ("grant.sh", "grant.py"):  # verify only reads the files it is given
        words = ["grant"] + words
    if name in ("grant_ledger.py", "grant_cond.py"):
        words = ["grant", "ledger"]
    if name == "release_sign.py":
        words = ["release", "sign"]
    if name == "packs_link.py":
        words = ["packs", "unlink" if "unlink" in words[:2] else "link"]
    if name == "project_link.py":
        words = ["project", "unlink" if "unlink" in words[:2] else "link"]
    if name == "jsonplan.py":  # it runs the bin/qargi beside it: the verb is judged as if it were called by name
        words = [w for w in words if w != "--json"]
    if name == "local_run.py":
        words = ["local", "run"]
    if name == "local.sh":
        words = ["local"] + words
    if name == "agent.sh":
        words = ["agent"] + words
    if name == "team.sh":
        words = ["team"] + words
    if name == "project.sh":
        words = ["project"] + words
    if name == "gated_answers.py":  # the store behind the gated answers
        return "lib/gated_answers.py stores models.extensions, models.accept_no_barrier, models.reads_ack and packs.member_skills, as well as models.accept_no_sandbox and models.runtime_exec, for the verbs that have a plan token and is not available to an agent"
    if name == "owned_approval.py":                      # record and forget change the copy; any use of the script is refused
        return "lib/owned_approval.py stores the lead's approved copy of runs.owned_refs, which says which refs clean accepts, and is not available to an agent: propose the pattern in your report"
    if name == "attempts.py":  # reading commands are open, with the command written out
        if words[:1] and words[0] in ATTEMPTS_READ and not (via_xargs and (xargs_rep == "" or (xargs_rep and xargs_rep in words[0]))):
            return None
        return OwnReason("lib/attempts.py %s changes the lead's lifecycle record of a run (the refs it is compared with, whether its member ended, what may be removed), and is not "
                         "available to an agent; the commands that only read (show, gate, base-sha) are allowed, written out" % (words[0] if words else "(no command)"))
    if name == "run_owner.py":
        return OwnReason("lib/run_owner.py changes the lead's record of which agent works in which run, and is not available to an agent; report in your task output the run "
                         "you need freed")
    if name == "guard.py" or (name in ("qargi", "jsonplan.py") and words[:1] == ["__guard"]):
        return OwnReason("qargi __guard is run by the hook: fed by hand it would tie any agent to any run, and it is not available to an agent")
    if name == "suite_env.py":  # only approved set and forget change the accepted declaration
        unread = [t for t in words[:2] if any(c in t for c in UNREADABLE)]
        if (words[:1] == ["approved"] and (words[1:2] not in (["get"], ["check"]) or "set" in words[2:] or "forget" in words[2:])) or (unread and unread[0] == words[0]) \
                or (via_xargs and (not words or xargs_rep == "" or (xargs_rep and any(xargs_rep in w for w in words[:2])))):
            return OwnReason("lib/suite_env.py %s changes the declaration of verify.environment the lead accepted (feature and release verify compare the stored answer with it), and is "
                             "not available to an agent; approved get and approved check only read and are allowed, written out" % (" ".join(words[:2]) or "(no command)"))
        return None
    if name == "lib.sh":
        return OwnReason("lib/lib.sh of the tool gives the shell the functions qargi's verbs change the lead's registry and lifecycle records with, and is not available to an "
                         "agent; run the qargi verb you need, or report in your task output what is missing; a lib.sh of the clone you work in stays yours")
    if name == "packs_audit.py":  # only `store` writes accepted.json
        if words[:1] != ["store"] and not any("$" in w or "`" in w for w in words):
            return None
        words = ["skill", "unaccept" if "unaccept" in words[:2] else "accept"]
    if name in ("history.py", "history_write.py"):
        words = ["history"] + words
    if name == "signoff.py":  # it writes the mark of a sign-off
        words = ["feature", "review"] + words
    if name == "prefs.py":
        words = ["prefs"] + words
    if name in ("suite.sh", "suite_queue.py", "suite_serve.sh", "suite_remote.py"):
        words = ["suite"] + words
    if name == "marshal_handoff.py":
        words = ["marshal", "handoff"] + words
    if name in ("provider.py", "provider.sh"):
        words = ["provider"] + words
    if name in ("tierplan.py", "memplan.py"):  # apply writes the tiers, and even plan writes a plan file; show only reads
        return MemoryReason("%s %s changes a memory tier and is not available to an agent; %s" % (name, words[0], MEMORY_NOTE)) \
            if words[:1] in (["apply"], ["plan-init"], ["plan-move"], ["plan"]) else None
    if name in ("memory.sh", "tierwrite.sh"):
        words = ["memory"] + words
    if name == "lead.sh":
        words = ["lead"] + words
    if name == "cred.sh":
        words = ["credential"] + words
    if name == "lead_state.py":  # any use but move-check is lead state
        words = ["lead", "move-check"] if words[:1] == ["move-check"] and not via_xargs else ["lead", "state"] + words
    if name == "review.sh":  # all but check are the lead's
        words = ["review"] + words
    area, verb = (words + ["", ""])[:2]
    if via_xargs and name in ("qargi", "jsonplan.py") and (not area or xargs_rep == "" or (xargs_rep and xargs_rep in area)):
        # the area and its verb come from the standard input, where any verb of the lead could be
        return OwnReason("qargi through xargs with no area written out, or with a replacement string (-I, -J, -i, --replace) that may stand in it, takes its area "
                         "and verb from the input, where any of the lead's verbs could be; write the area and the verb out on the line")
    if area == "lead" and via_xargs and (not verb or xargs_rep == "" or (xargs_rep and xargs_rep in verb)):
        return OwnReason("qargi lead through xargs with no verb written out, or with a replacement string that may supply it, takes its "
                         "verb from the input, which could be state export or import, grant or revoke (the lead's: they write the lead's state, its records and its trust, "
                         "or the cloud lead's push grant); "
                         "name the verb on the line (qargi lead move-check only reads and is allowed); report in your task output what you need moved")
    if area == "credential" and via_xargs and (not verb or xargs_rep == "" or (xargs_rep and xargs_rep in verb)):
        return OwnReason("qargi credential through xargs with no verb written out, or with a replacement string that may supply it, takes its verb from the input, "
                         "which could be setup (the lead's: it stores the lead's write token and records the cloud lead's push grant); name the verb on the line "
                         "(qargi credential check only probes a token and is allowed); report what you need in your task output")
    # Only these literal top-level commands take operands without dispatching a verb. Unknown areas and direct calls of the scripts stay closed.
    operand_only = name == "qargi" and area in ("doctor", "help", "status") and argv[:1] == [area]
    if via_xargs and xargs_rep is not None and not operand_only:
        candidate = verb
        if name in ("qargi", "jsonplan.py") and "--project" in argv:
            # The value of --project is an operand, even when the command takes no verb.
            args = without_redirections(argv) if strip else argv
            positional = [w for i, w in enumerate(args) if not w.startswith("-") and (not i or args[i - 1] != "--project")]
            candidate = (positional + ["", ""])[1]
        if xargs_rep == "" or xargs_rep in candidate:
            return OwnReason("qargi through xargs with a replacement string in the verb takes its verb from the input, which could select a lead's verb; "
                             "write the area and the verb out on the line")
    if area == "lead" and verb == "state":
        # a member never holds the lead's bundle
        return OwnReason("qargi lead state %s is the lead's (export writes the lead's state and its handoff note into a bundle, import takes a bundle into the lead's "
                         "configuration, state and repository from a plan and the owner's words); qargi lead move-check only reads and is allowed; report in your task "
                         "output what you need moved" % ((words + ["", "", ""])[2] or "(no verb)"))
    if area == "credential" and verb == "setup":
        # check only probes a token and stays open
        return OwnReason("qargi credential setup stores the lead's write token and records the cloud lead's push grant (lead.push.cloud) and is not available to an agent; "
                         "report what you need in your task output")
    if area == "lead" and verb in ("grant", "revoke"):
        # status only reads and stays open
        return OwnReason("qargi lead %s %s and is not available to an agent; report what you need in your task output"
                         % (verb, "creates or rotates the cloud lead's push grant, with the owner's words at the terminal," if verb == "grant" else "takes the cloud lead's push grant away"))
    if area == "ref":
        return OwnReason("qargi ref %s writes the lead's ref journal, which local verify trusts (record --rewrite also moves a branch of the lead's repository), and is the lead's to run; "
                         "report in your task output a branch you think should be rewritten or noted" % (verb or "(no verb)"))
    if area == "push-request":
        return OwnReason("qargi push-request %s asks for a push in the lead's name, or reads and settles the answers, and is the lead's to run; "
                         "report in your task output what you think is ready to go out" % (verb or "(no verb)"))
    if area == "branch":
        return OwnReason("qargi branch %s deletes merged branches and the worktrees qargi made (with --remote, branches on origin with the lead's credentials) and is the lead's "
                         "to run, from a plan and a token; report in your task output which branches are merged" % (verb or "(no verb)"))
    if area == "changelog":
        # Only --check reads. A --check that is the value of --project is no flag, and a word an expansion builds could be anything.
        check = any(t == "--check" and (i == 0 or rest[i - 1] != "--project") for i, t in enumerate(rest))
        if not ((verb == "renumber" and check and not via_xargs and not any("$" in t or "`" in t for t in rest))
                or (verb == "" and any(t in ("-h", "--help") for t in rest))):
            return OwnReason("qargi changelog %s rewrites the changelog of a work tree and is the lead's to run; only qargi changelog renumber --check (it writes nothing) is available to an agent; "
                             "report the duplicate item numbers in your task output" % (verb or "(no verb)"))
    if area == "backlog" and verb not in BACKLOG_OPEN:
        if verb == "graph":
            return OwnReason("qargi backlog graph is a read-only query reserved for the lead under the current CLI policy; "
                             "report graph findings in your task output")
        return OwnReason("qargi backlog %s moves an item out of the backlog file into the dated archive and rewrites the file (from a plan and a token) and is the lead's to run "
                         "(qargi backlog list only reads and is allowed); report in your task output which backlog items your change finishes, with the evidence" % (verb or "(no verb)"))
    if area == "flow":
        # plan check only reads, but the command is the lead's: a verb added to flow later gets no member permission. The pure reader (python3
        # lib/run_plan.py plan check FILE) stays open.
        return OwnReason("qargi flow %s is a read-only query reserved for the lead under the current CLI policy; "
                         "report the plan findings in your task output" % (verb or "(no verb)"))
    if area == "prefs":
        return OwnReason("qargi prefs %s reads or stores the owner's lasting rules, which are for the lead's session and the owner's terminal; "
                         "report in your task output what the owner should decide" % (verb or "(no verb)"))
    if area == "history":
        # qargi history only reads the history file, and lib/history.py and lib/history_write.py are the scripts behind it, which a member does not run: the second appends to the lead's history.
        return OwnReason("qargi history is a read-only query reserved for the lead under the current CLI policy (the history of the whole-suite runs and the review reports is the lead's evidence); "
                         "report in your task output what you need from it")
    if area == "suite":
        # every verb is the lead's: run takes the slot of the queue and runs a command, quiet holds the lead's runs back, serve signs with the lead's
        # key
        if verb.startswith("quiet"):
            return OwnReason("qargi suite %s is the lead's under the current CLI policy (it sets, or shows, the quiet start of the lead's host, which holds the lead's whole-suite runs "
                             "back while the host is busy); run the checks that cover your change yourself, and report in your task output what you need of the host" % verb)
        return OwnReason("qargi suite %s is the lead's under the current CLI policy (it takes, or reads, the slot of the lead's queue of whole-suite runs); "
                         "run the checks that cover your change yourself, and report in your task output what you need from the queue" % (verb or "(no verb)"))
    if area == "upstream" and verb not in UPSTREAM_OPEN:
        return OwnReason("qargi upstream %s %s and is the lead's to run (qargi upstream review only reads the last fetch and is allowed); "
                         "report in your task output that the upstream line needs looking at"
                         % (verb or "(no verb)", "fetches into the lead's repository, which changes the remote-tracking refs that qargi local verify compares" if verb == "status"
                            else "fast-forwards the branch that carries the upstream line (and journals the move), from a plan and a token,"))
    if braces and brace_words(words[:2]):
        return ("qargi %s %s: an area or a verb that a brace expression builds stands for several words (it could be any of the lead's verbs) and is not available "
                "to an agent; write the words out" % (area, verb))
    if (name == "qargi" and builds_word(area)) or (area in BUILT_VERB_AREAS and builds_word(verb)):
        return "qargi %s %s: a verb that a variable or a substitution builds (it could be any of the verbs that change a skill or the marshal) is not available to an agent" % (area, verb)
    if area == "research" or (area == "discover" and verb == "research"):
        return OwnReason("qargi %s fetches from outside hosts and writes the lead's research records (STATE/research), and is the lead's to run; report in your task "
                         "output what you need researched" % ("research" if area == "research" else "discover research"))
    if area == "capability" and (via_xargs or verb not in CAPABILITY_READ):
        # list and show only read; through xargs the verb, or --online, comes from the standard input
        return OwnReason("qargi capability %s records or decides a capability need in the lead's records (STATE/capabilities) and is the lead's to run (qargi capability "
                         "list and show only read and are allowed, but not through xargs); state the need in your task output" % (verb or "(no verb)"))
    if area == "medium" and (via_xargs or verb not in MEDIUM_READ):
        # through xargs the verb comes from the input, here and for the areas below
        if verb in ("judge", "judge-record", "judged") and not via_xargs:
            return OwnReason("qargi medium %s is the lead's (a judge's run is prepared, recorded and read by the lead, in the lead's state, STATE/media, so that the producer of "
                             "a spec never sees or shapes its judge); report the spec file in your task output" % verb)
        return ("qargi medium %s changes a medium pack in the library and is not available to an agent (qargi medium list, show, check and lint only read and are allowed, "
                "but not through xargs)" % (verb or "(no verb)"))
    if area == "artifact" and (via_xargs or verb not in ARTIFACT_READ):
        return OwnReason("qargi artifact %s is the lead's: it writes or reads the lead's artifact store (STATE/artifacts), which a member never reads (qargi artifact check "
                         "of a pointer in your clone is allowed, but not through xargs); report the file in your task output and the lead imports it" % (verb or "(no verb)"))
    if area == "grant" and (via_xargs or verb not in GRANT_READ):
        return OwnReason("qargi grant %s makes, changes, moves or reads the lead's grants, their use ledger or a grantee key (STATE/grants, credentials/grantee_*), and a member "
                         "holds no grant (qargi grant list and show only read and are allowed, but not through xargs); report in your task output the operation that needs approval"
                         % (verb or "(no verb)"))
    if area == "gate" and (via_xargs or verb not in GATE_READ):
        return OwnReason("qargi gate %s is the lead's: run signs a check record with the lead's gate key and appends it to the lead's ledger, merge merges on a "
                         "passing record, gc-subjects deletes subject refs and key reads the lead's key (qargi gate check only reads and is allowed, but not "
                         "through xargs); report in your task output the checks you ran and the tree they passed on" % (verb or "(no verb)"))
    if area == "render":
        return OwnReason("qargi render %s is the lead's: the render gate signs with the lead's gate key, keeps the lead's intent journal and receipts "
                         "(STATE/render-gate) and spends under the owner's envelope; report in your task output what should be rendered" % (verb or "(no verb)"))
    if area == "generator" and (via_xargs or verb not in GENERATOR_READ):
        return ("qargi generator %s changes a generator pack in the library or spends, and is not available to an agent (qargi generator list, show and lint only read and "
                "are allowed, but not through xargs)" % (verb or "(no verb)"))
    if (area, verb) in ONLINE_OPEN and (via_xargs or any(any(c in t for c in UNREADABLE) for t in argv)):
        return OwnReason("qargi %s %s with a word the guard cannot read (a variable, a substitution, a brace or a glob, or the input of xargs) could be given %s, which reaches "
                         "outside hosts and is the lead's to do; write the words out" % (area, verb, ONLINE))
    if (area, verb) == ("packs", "check") and (via_xargs or any(archive_word(t) or any(c in t for c in UNREADABLE) for t in argv)):
        return OwnReason("qargi packs check with %s (or a word the guard cannot read, or the input of xargs, which could be it) plans or moves the unmanaged files of a "
                         "checkout into the lead's backups and is the lead's to run (qargi packs check without it only reads and is allowed); report the unmanaged files "
                         "in your task output" % ARCHIVE)
    if area in ("skill", "tool") and verb in ORIGIN_VERBS:
        return "qargi %s %s changes a skill and is not available to an agent" % (area, verb)
    if area == "memory" and words[1:2] != [] and (verb in MEMORY_VERBS or (verb not in MEMORY_READ and any(w in MEMORY_VERBS for w in words[1:4]))):
        which = verb if verb in MEMORY_VERBS else next(w for w in words[1:4] if w in MEMORY_VERBS)
        return MemoryReason("qargi memory %s changes a memory tier and is not available to an agent; %s" % (which, MEMORY_NOTE))
    if area == "project" and verb in ("link", "unlink"):
        return "qargi project %s changes what the checkout and the runtime's memory directory load (skills, agents, memory) and is not available to an agent" % verb
    if area == "project" and verb == "unset":
        return "qargi project unset removes an answer of the project the lead runs on (the answers qargi project set refuses a member are among them, and unset has no plan token) and is not available to an agent: propose the removal in your report"
    if area == "project" and verb == "remove":
        return "qargi project remove retires a project of the lead: it removes its stored answers and its members (a plan token and the owner's words) and is not available to an agent: propose the removal in your report"
    if area == "project" and verb == "init":
        return "qargi project init stores a whole answers file (the models answers that choose the runtime and what counts as a barrier among them) and is not available to an agent"
    if area == "project" and verb == "set":
        # The models answers choose the runtime and what counts as a read-only barrier, and project set has no plan token for them. A path that is
        # missing or that the guard cannot read is refused too.
        if via_xargs or len(words) <= 3 or any(c in words[3] for c in UNREADABLE):
            return "qargi project set takes a path the guard cannot read here (it is missing, or comes from xargs, a variable, a substitution, a brace or a glob), and a models answer is not available to an agent"
        why = member_kept_answer(words[3])
        if why:
            return why
    if area == "provider" and verb == "accept":
        if any(t.split("=")[0] in ("--executable", "--clear") for t in cut):  # words has no option: they are read from the uncut line
            return "qargi provider accept --executable|--clear pins the program a runtime's members are started with (models.runtime_exec) and is not available to an agent"
        return "qargi provider accept records that you accept a provider with no read-only barrier and is not available to an agent"
    if area == "provider" and verb == "check":
        return "qargi provider check records what it verified of a library pack (and may run the pack's code) and is not available to an agent"
    if area == "provider" and verb == "adapter-run":
        return "qargi provider adapter-run runs the adapter of a runtime, and with --check makes a private copy of a library adapter, and is not available to an agent"
    if area == "provider" and verb not in PROVIDER_READ:
        return "qargi provider %s changes the provider definitions and is not available to an agent" % verb
    stripped = without_redirections(words)  # the reading where every redirection is one; words is the one where a quoted one is an argument
    if area in ("feature", "release") and ("verify" in words[1:4] or "verify" in stripped[1:4]):
        # A member that another session started has no member mark and works outside its run directory, so the shell's own refusal does not see it. The
        # attempt without --approved only prints a token and stays open.
        argv = cut if prog in SCRIPTS else cut[k + 1:]
        raw = argv
        argv = without_redirections(raw)  # a redirect to a path built from a variable is no argument of the verb
        unreadable = via_xargs or any(any(c in t for c in UNREADABLE) for t in argv)
        # a quoted '>' reads as a redirection and would take the next word (--approved) with it: looked for in the raw words too
        waive, approved = "--waive-environment" in raw, "--approved" in raw
        if (waive and approved) or unreadable:
            return OwnReason("qargi %s verify with --waive-environment and --approved waives a part of verify.environment with the owner's words (a flag the guard cannot read could be either) "
                             "and is not available to an agent; report the refusal and the plan token it printed instead" % area)
    if area == "release" and any(w == "site" for w in words[1:4]):
        return "qargi release site commits the built documentation site on the lead's site branch and is not available to an agent; report that the site of the release needs building"
    if area == "release" and any(w == "sign" for w in words[1:4]):
        return ("qargi release sign signs the release files with the lead's key, whose passphrase only the person types, and is not available to an agent; "
                "--request (which writes the request for the owner's signing machine) and --signature (which takes the owner's signature in) are refused with it; report that the release files need signing")
    if area == "release" and any(w == "sign-tag" for w in words[1:4]):
        return ("qargi release sign-tag signs the release tag with the owner's own key, on the owner's terminal, and is not available to an agent; "
                "--request (which writes the request for the owner's signing machine) and --signature (which takes the owner's signature in) are refused with it; "
                "report that the tag of the prepared release needs signing")
    if area == "release" and any(w == "assets" for w in words[1:4]):
        return "qargi release assets runs the project's release.assets_command, which is project code, with the lead's rights, and is not available to an agent; report that the release files need building"
    if area == "release" and any(w == "fix" for w in words[1:4]):
        return "qargi release fix makes a worktree on the release branch and can push it with the lead's credentials, and is not available to an agent; report the fix the release branch needs"
    if area == "release" and any(w == "step" for w in words[1:4]):
        return "qargi release step marks an after-release step done in the lead's record of the release and is not available to an agent; report in your task output that the step needs recording"
    # plan runs project code as well: make -n still runs $(shell ...) and + lines. A verb held in a variable could be either.
    if area == "env" and (verb in ENV_LEAD or builds_word(verb)):
        return ("qargi env %s runs the project's dry-run or bootstrap command, which is project code, with the lead's rights, and is not available to an agent "
                "(qargi env show only reads); report what you need in your task output" % (verb if verb in ENV_LEAD else "plan|apply"))
    # publish is looked for in the raw words (a quoted '>' would take it) and in the words without the redirections (real ones before it push it out of
    # the first three). A verb held in a variable could be publish too.
    if area == "release" and ("publish" in words[1:4] or "publish" in stripped[1:4] or any("$" in w or "`" in w for w in stripped[1:4])):
        return "qargi release publish creates a GitHub release and is not available to an agent; report that the tag needs publishing"
    if area == "feature" and verb == "park":
        return OwnReason("qargi feature park resets the parking branch to develop and checks it out in the main checkout (and journals the move), which is the lead's to do; "
                         "report in your task output that the main checkout needs parking")
    if area == "feature" and verb not in FEATURE_OPEN:
        return MarshalReason("qargi feature %s writes the feature marshal (the lead's record) and is not available to an agent (only %s are); %s"
                             % (verb, ", ".join(v for v in FEATURE_OPEN if v), MARSHAL_NOTE))
    if area == "marshal" and verb in MARSHAL_SIGNING:
        return MarshalReason("qargi marshal %s %s and is not available to an agent (only status, check and handoff without --write are); %s" % (verb, MARSHAL_SIGNING[verb], MARSHAL_NOTE))
    if area == "marshal" and verb == "handoff" and via_xargs:
        return MarshalReason("qargi marshal handoff through xargs takes arguments the guard cannot read (one could be --write, which writes a file) and is not available to an agent; %s"
                             % MARSHAL_NOTE)
    if area == "marshal" and verb == "handoff" and any(t == "--write" or t.startswith("--write=") or ("--write".startswith(t) and len(t) > 2 and t.startswith("--"))
                                                       or "$" in t or "`" in t for t in rest):
        return MarshalReason("qargi marshal handoff --write writes a file (or takes an argument it cannot read from a variable) and is not available to an agent (handoff without --write, status and check are); %s"
                             % MARSHAL_NOTE)
    if area == "marshal" and verb not in MARSHAL_READ:
        return MarshalReason("qargi marshal %s changes the feature marshal and is not available to an agent (only status, check and handoff without --write are); %s"
                             % (verb or "(no verb)", MARSHAL_NOTE))
    if (area, verb) in LEAD_VERBS or area in ("task", "setup") or MANAGED[0] and (area, verb) in MANAGED_VERBS:
        return ("qargi %s%s is the lead's (it prepares, verifies or removes runs and agents, or dispatches work, with the lead's credentials and its own record) and is not "
                "available to an agent; report what you need in your task output" % (area, " " + verb if verb else ""))
    if (area in ("skill", "tool") and verb in SKILL_VERBS) or (area, verb) in (("packs", "member-skills"), ("discover", "install"), ("packs", "apply"), ("packs", "seed"), ("packs", "link"), ("packs", "unlink"),
                                                                     ("packs", "render"), ("packs", "load"), ("local", "run")) \
            or (area == "import" and name in ("qargi", "transfer.py")) or (area == "cloud" and verb in ("set", "unset", "login")) or area == "upgrade":
        if area == "upgrade":
            return "qargi upgrade changes the installed tool and its skills and is not available to an agent"
        if area == "cloud":
            return "qargi cloud %s changes which cloud workspace a project uses and is not available to an agent" % verb
        if area == "local":
            return "qargi local run starts the runtime's command for the lead, with the environment it names, and is not available to an agent"
        if area == "packs" and verb in ("render", "load"):
            return ("qargi packs %s writes the packs a role gets (%s) and is not available to an agent"
                    % (verb, "a render directory" if verb == "render" else "their verified copies in the state"))
        return "%s changes a skill and is not available to an agent" % ("qargi import" if area == "import" else "qargi %s %s" % (area, verb))
    return None


def protected_write(toks, i, here, assigned=None):
    """The reason a segment writes under a protected location, or None. i is past the last word when the segment is redirections alone."""
    prog, rest = (os.path.basename(toks[i]), toks[i + 1:]) if i < len(toks) else ("", [])
    xargs = any(os.path.basename(t) == "xargs" for t in toks[:i])
    args = operands(rest, xargs)
    cands = list(write_targets(toks, i))
    direct = 0 if prog == "patch" and patch_tries(rest) else len(cands)  # the rest are operands, of which some are only read
    for words in [args] if prog in SCRIPTS else [operands(rest[k + 1:], xargs) for k in scripts_of(prog, rest)]:  # a script an interpreter runs, past its options
        if words[:2] == ["packs", "render"]:  # render writes its output directory: judge every operand
            cands += [("qargi packs render", c) for t in words[2:] for c in {t, t.split("=", 1)[-1]}]
    if prog == "find" and any(t in FIND_ACTIONS for t in rest):
        removes = "-delete" in rest or any(os.path.basename(t) in DESTRUCTIVE for t in rest)  # they remove the tree below the path
        cands += [("find -delete" if removes else "find", t) for t in rest if not t.startswith("-") and t not in ("(", "!")][:8]
    cands += git_pathspec_targets(toks, i, here)
    if prog == "tar":
        cands += [(prog, a) for a in tar_targets(rest)]
    elif prog in EXTRACTORS:
        for t in rest:
            cands += [(prog, c) for c in {t, t.split("=", 1)[-1], t[2:] if t.startswith("-") and not t.startswith("--") else t}]
    linker = prog if prog in ("ln", "link") or (prog == "cp" and any(LINK_FLAGS.match(t) or t in ("--link", "--symbolic-link") for t in rest)) else None
    if prog == "rsync":  # the files it makes are hard links of DIR's
        for k in range(len(rest)):
            v = option_value(rest, k, ("--link-dest",))
            root = protected(resolve(here, v), True) if v else None
            if root and root not in key_dirs():
                return OwnReason("rsync --link-dest %s makes links to %s (or a directory that holds it), a protected location, under names the guard cannot follow in the "
                                 "same command line; link to something else" % (v, root))
    if linker:  # the link is a name the guard has not seen when a later write through it is judged
        links, homes, made = link_places(rest, args, here)
        away = any(h != real_dir(here) for h in homes)  # the link is made in another directory, where a glob's word is resolved whatever its name
        for a in links:
            tick()
            for one in brace_expand(a):
                why = unresolved_root(linker, one, here, assigned, True)  # judged as that directory taken whole
                if why:
                    return why
                for word in [one] + glob_words(one, here, None if away else could_take):  # each word the shell makes of it, judged as the source written out
                    heres = [here] + (homes if not word.startswith(("/", "~")) else [])
                    for h in heres:
                        root = protected(resolve(h, word), True)
                        if root and (root not in key_dirs() or h != here):  # a link to the credentials directory read from here has a reason of its own (key_read)
                            return OwnReason("%s of %s makes a link to %s (or a directory that holds it), a protected location, under a name the guard cannot follow in the same command line; "
                                             "link to something else" % (linker if linker != "cp" else "cp with a link option", a, root))
                    name = os.path.basename(word.rstrip("/"))
                    for d in made if name not in ("", ".", "..") else ():
                        root = protected(os.path.join(d, name))  # the link itself, made where a skills directory would be
                        if root:
                            return refusal_text(linker, os.path.join(d, name), root)
    for n, (what, dest) in enumerate(cands):
        tick()
        if not dest or dest.startswith("-") and dest != "-":
            continue
        for one in brace_expand(dest):
            over = what in COPY_OVER and copy_over(prog, rest, one, here)  # judged as mv judges its destination
            why = glob_root(what, one, here) or unresolved_root(what, one, here, assigned, unpacks=n < direct)
            if why:
                return why
            full = resolve(here, one)
            why = hard_linked(what, one, full, here, rest, assigned)
            if why:
                return why
            if what == "git init" and full == real_dir(os.path.expanduser("~")):
                return OwnReason("git init in the home directory makes it a repository whose .git/config and hooks the lead's own commands would read; a member does not do it")
            if what == "git config --file" and not in_clone(full):
                return OwnReason("git config --file %s writes a git configuration file outside the clone (a path in GIT_CONFIG_GLOBAL or an include can make git read it); "
                                 "a member changes the configuration of its clone only" % dest)
            if (what == "mv" or over) and protected(full) is None and fits_beside(copy_places(prog, rest, here), one, full, here, lambda p: protected(p, True)):
                continue  # only a directory above the protected location, and what is moved into it neither is, holds nor meets one
            root = protected(full, takes_whole(what) or what == "find -delete" or over) or (unpacked_over(what, full) if n < direct else None)
            if root:
                return refusal_text(what, dest, root)
    return None


NAME_ONLY = {"rm", "rmdir", "unlink", "rename", "mv", "ln", "mkdir", "mkfifo", "sed -i", "perl -i", "awk -i inplace", "patch", "tar", "unzip", "find -delete",
             "install", "flock"}  # they remove or replace a name, or make a new file: no other name of the file changes


def hard_linked(what, dest, full, here, rest, assigned=None):
    """The reason a write lands in an existing regular file with more than one name, or None: it changes the file under every name, and the others
    could be anywhere."""
    if what in NAME_ONLY or (what.startswith("git ") and not what.endswith(" --output")):
        return None
    if what == "rsync" and not any(t == "--inplace" or t.startswith("--append") for t in rest):
        return None  # rsync writes a new file and renames it over the name
    if what in ("cp", "ditto"):
        if "--remove-destination" in rest:
            return None
        dirs, sources = move_places(rest)
        if not dirs and not sources:
            dirs = operands(rest)[-1:]
        if not any(dest == d or dest in brace_expand(d) for d in dirs):
            return None
    paths = [full]
    if what == "cp" and os.path.isdir(full):
        dirs, sources = move_places(rest)
        paths += [os.path.join(full, os.path.basename(s.rstrip("/"))) for s in sources if s.rstrip("/")]
    if has_glob(dest):
        paths += [resolve(here, w) for w in glob_words(dest, here)]
    for p in paths:
        tick()
        why = many_names(what, dest, p)
        if why:
            return why
    if what in ("cp", "ditto", "rsync") and os.path.isdir(full):
        dirs, sources = copy_places(what, [t for t in rest if not t.startswith("--del")], here)  # rsync --delete removes what the sources lack and writes what they hold, and copy_places reads its sources as "" for that
        if any(dest == d or dest in brace_expand(d) for d in dirs):
            words = []
            for s in sources:  # the values the line gives a variable, braces, a glob
                for w in with_assigned(s, assigned):
                    for b in brace_expand(w):
                        tick()
                        if ("$" in b or "`" in b) and os.listdir(full):  # into an empty directory nothing is written over
                            return OwnReason("%s on %s copies a source that a variable or a substitution builds (%s) over a directory that is there, whose files "
                                             "the guard cannot match to it to read each for a second name (a hard link); write the source out" % (what, dest, s))
                        words += glob_words(b, here) if has_glob(b) else [b]
            pairs = [(resolve(here, s), full if os.path.basename(s) == "." else os.path.join(full, os.path.basename(s.rstrip("/"))))  # SRC/. merges SRC into the directory
                     for s in words if os.path.basename(s.rstrip("/")) not in ("", "..")]
            return copied_over(what, dest, pairs, copies_tree(what, rest), follows_links(what, rest))
    return None



def copies_tree(what, rest):
    """True when the copy what with the words rest copies a directory with what it holds: cp -r, -R, -a, rsync -r or -a; ditto always."""
    if what == "ditto":
        return True
    letters, value = ("rRa", "tS") if what == "cp" else ("ra", "eBTfM")
    for t in rest:
        if t == "--":
            break
        if t in ("--recursive", "--archive"):
            return True
        if re.match(r"^-[A-Za-z]", t):
            for c in t[1:]:
                if c in letters:
                    return True
                if c in value:  # the rest of the word is the value (cp -tDIR, rsync -essh)
                    break
    return False


def follows_links(what, rest):
    """True when the copy follows a symbolic link below a source instead of copying the link."""
    letters = "L" if what == "cp" else "Lk"
    for t in rest:
        if t == "--":
            break
        if t in ("--dereference", "--copy-links", "--copy-dirlinks", "--copy-unsafe-links") and (what != "cp" or t == "--dereference"):
            return True
        if re.match(r"^-[A-Za-z]", t):
            for c in t[1:]:
                if c in letters:
                    return True
                if c in ("tS" if what == "cp" else "eBTfM"):
                    break
    return False


def copied_over(what, dest, pairs, tree, follow=False):
    """The reason a copy writes into an existing regular file with more than one name below dest, or None. pairs: (the source, the path it is
    copied to); tree: a recursive copy; follow: the links below a source are copied as what they name. HARDLINK_WALK also ends a walk through a
    cycle of links."""
    left, stack = [HARDLINK_WALK], list(pairs)
    while stack:
        src, dst = stack.pop()
        tick()
        if not os.path.isdir(src) or (os.path.islink(src) and not follow):
            why = many_names(what, dest, dst)
            if why:
                return why
            continue
        if not tree or not os.path.isdir(dst):
            continue
        try:
            it = os.scandir(src)
        except OSError:
            continue
        with it:
            for e in it:
                left[0] -= 1
                if left[0] < 0:
                    return OwnReason("%s on %s copies a tree over a directory that holds too many of its entries (more than %d) to read each for a second name (a "
                                     "hard link) in the time the hook has; copy into a new directory, or in parts" % (what, dest, HARDLINK_WALK))
                if not left[0] % 256:
                    tick()
                stack.append((e.path, os.path.join(dst, e.name)))
    return None


def many_names(what, dest, path):
    """os.stat follows a symbolic link in the path."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    if stat.S_ISREG(st.st_mode) and st.st_nlink > 1:
        return OwnReason("%s on %s writes into a file that has %d names (hard links): a write through one changes them all, and the guard cannot tell "
                         "whether another is a protected location (a skill, the pack library, credentials, the record of the run); remove the name first "
                         "(rm %s) and write a new file" % (what, dest, st.st_nlink, path))
    return None


def link_places(rest, args, here):
    """(sources, directories, made) of ln: the words it links to, the directories a relative source is read from, and those the link is made in
    under the source's own name."""
    targeted = any(t in ("-t", "--target-directory") or t.startswith("--target-directory=") for t in rest)
    dirs, sources = move_places(rest)
    tdirs = [v for k in range(len(rest)) for v in (option_value(rest, k, ("--target-directory", "-t")), cluster_value(rest, k, "t")) if v is not None]
    if tdirs:
        targeted = True
    links = list(dict.fromkeys((args if targeted else args[:-1]) + sources))
    if not args:
        return links, [real_dir(here)], []
    if not tdirs and len(args) == 1 and not (dirs == [] and sources == []):
        return args, [real_dir(here)], [real_dir(here)]  # the link is SRC's name where the shell is
    homes, made = [os.path.dirname(resolve(here, args[-1]))], []
    for d in tdirs or ([args[-1]] if dirs else []):
        full = resolve(here, d)
        if tdirs or d.endswith("/") or os.path.isdir(full):
            homes.append(full)
            made.append(full)
    return links, list(dict.fromkeys(homes)), made


def move_places(rest):
    """(directories, sources) of an mv; ([], []) for -T, which makes the source the destination itself."""
    dirs, drop = [], set()
    if any(t == "--no-target-directory" or re.match(r"^-[A-Za-z]*T", t) for t in rest):
        return [], []  # -T renames the source to DIR itself: nothing is "moved into" it
    for k, t in enumerate(rest):
        v = option_value(rest, k, ("--target-directory", "-t"))
        v = cluster_value(rest, k, "t") if v is None else v
        if v is not None:
            dirs.append(v)
            m = re.match(r"^-[A-Za-z0-9]*?t(.*)$", t)
            if k + 1 < len(rest) and (t == "--target-directory" or m and not m.group(1)):
                drop.add(k + 1)
    args = operands([t for k, t in enumerate(rest) if k not in drop])
    return (dirs, args) if dirs else (args[-1:], args[:-1])


COPY_CONTENTS = 1000  # the entries of a source directory judged one by one; a larger one takes the directory's place


def copy_places(prog, rest, here):
    """As move_places, for a copy too. A source whose content is merged into the directory stands for its entries; "" for one that takes the
    directory's place."""
    args = operands(rest)
    if prog == "rsync":
        if any(t.startswith("--del") for t in rest):
            return args[-1:], [""] if args[:-1] else []
        dirs, sources = args[-1:], [a + "." if a.endswith("/") else a for a in args[:-1]]
    elif prog == "ditto":
        dirs, sources = args[-1:], [a.rstrip("/") + "/." if os.path.isdir(resolve(here, a)) else a for a in args[:-1]]
    elif prog != "mv" and any(t == "--no-target-directory" or re.match(r"^-[A-Za-z]*T", t) for t in rest):
        dirs, sources = args[-1:], [a.rstrip("/") + "/." if os.path.isdir(resolve(here, a)) else "" for a in args[:-1]]  # a file takes the directory's place
    else:
        dirs, sources = move_places(rest)
    return dirs, sources if prog == "mv" else [c for a in sources for c in copy_contents(a, here)]


def copy_contents(word, here):
    """The word itself, or for SRC/. the entries of SRC, whose names are the ones made in the directory."""
    if os.path.basename(word) != ".":
        return [word]
    try:
        names = os.listdir(resolve(here, word))
    except OSError:
        return [word] if MANAGED[0] else []
    return [os.path.join(word[:-1], n) for n in names] if len(names) <= COPY_CONTENTS else [word]


def copy_over(prog, rest, one, here):
    """True when the word one is the directory a copy copies into or over, not one of its sources."""
    dirs, sources = copy_places(prog, rest, here)
    return bool(sources) and any(one in brace_expand(d) for d in dirs)


def fits_beside(moves, one, full, here, taken):
    """True when the word `one`, which is above a place the guard keeps, is only the directory things are moved into: no source is, holds or takes
    the place of that place (taken(path) says so) or has a name the guard cannot read."""
    dirs, sources = moves
    if not sources or not os.path.isdir(full) or not any(one in brace_expand(d) for d in dirs):
        return False
    for s in sources:
        name = os.path.basename(s.rstrip("/"))
        if name in ("", ".", "..") or re.search(r"[$`*?\[{~\\]", name) or extglob_as_glob(name) != name or taken(resolve(here, s)) or taken(os.path.join(full, name)):
            return False
    return True


def tar_targets(rest):
    """Every operand when it extracts or appends, only the archive when it creates or lists: reading a protected directory into an archive stays
    allowed."""
    modes = [t.lstrip("-") for k, t in enumerate(rest) if re.match(r"^-?[A-Za-z]+$", t) and (k == 0 or t.startswith("-"))]
    longs = [t for t in rest if t.startswith("--")]
    if any(set(m) & set("xru") for m in modes) or any(t.split("=")[0] in ("--extract", "--get", "--append", "--update", "--delete") for t in longs):
        return [c for t in rest for c in (t, t.split("=", 1)[-1], t[2:] if t.startswith("-") and not t.startswith("--") else t)]
    out = []
    for k, t in enumerate(rest):
        if k + 1 < len(rest) and ((re.match(r"^-?[A-Za-z]+$", t) and "f" in t.lstrip("-") and (k == 0 or t.startswith("-"))) or t == "--file"):
            out.append(rest[k + 1])
        elif t.startswith("--file="):
            out.append(t.split("=", 1)[1])
    return out


# --- HOOK PROTOCOL: how a runtime's hook hands a call over and how it is told no: the data of a definition's barrier.hook
# (docs/members-and-providers/providers.md). path_pointers are tried in order, the first that is set counts; a search tool without its own list uses the
# one of read. A call that names no tool is a shell command; a tool in no list is not judged, unless its name has the form of the runtime's MCP tool
# names (mcp_refusal). The text of a refusal belongs to the decisions: the protocol only carries it.

Call = collections.namedtuple("Call", "kind name command path cwd")  # kind: shell, write, read, search or None; name: the runtime's name of the tool
KINDS = ("shell", "write", "read", "search")


def pointer(doc, ptr):
    """None where it is missing, null or empty on the way. A step into a value that is neither an object nor a list is an error, so a tool_input of
    the wrong type is not read as "nothing"."""
    cur = doc
    for key in ptr.split("/")[1:]:
        key = key.replace("~1", "/").replace("~0", "~")
        if not cur:
            return None
        if isinstance(cur, dict):
            cur = cur.get(key)
        elif isinstance(cur, list) and key.isdigit():
            cur = cur[int(key)] if int(key) < len(cur) else None
        else:
            raise TypeError("%s: a %s has no member %s" % (ptr, type(cur).__name__, key))
    return cur


def kind_of(hook, name):
    if not name:
        return "shell"
    for k in KINDS:
        if name in hook["tool_names"].get(k, ()):
            return k
    return None


def path_pointers(hook, kind):
    pp = hook.get("path_pointers") or []
    if isinstance(pp, dict):
        return pp.get(kind) or (pp.get("read") if kind == "search" else None) or []
    return pp if kind in ("write", "read", "search") else []


def parse_call(hook, data):
    if not isinstance(data, dict):
        raise TypeError("the hook's input is not a JSON object")
    name = pointer(data, hook["tool_pointer"])
    command = pointer(data, hook["command_pointer"]) or ""  # read for every call: a tool_input that cannot be read is an error
    kind = kind_of(hook, name)
    path = next((v for v in (pointer(data, p) for p in path_pointers(hook, kind)) if v), "")
    for gp in (hook.get("glob_pointers") or {}).get(name) or () if kind in ("read", "search") else ():
        pattern = pointer(data, gp)
        if pattern:
            if not isinstance(pattern, str) or not isinstance(path, str):
                raise TypeError("%s: a glob pattern is a string" % gp)
            path = pattern_reach(path, pattern)
            if path:
                # a read tool with a glob can walk a tree too: a read with no starting path stays refused under the sandbox
                kind = "search"
            break
    cwd = (pointer(data, hook["cwd_pointer"]) if hook.get("cwd_pointer") else None) or os.getcwd()
    return Call(kind, name, command if kind == "shell" else "", path, cwd)


GLOB_CHARS = re.compile(r"[*?\[\]{}()!+@]")  # an extglob and a brace too


class GlobTraversal(ValueError):
    """A glob can leave the tree rooted at its literal prefix."""


def pattern_dir(pattern):
    """The directory a glob pattern starts in: "" for one that starts with a pattern, / for one at the root."""
    m = GLOB_CHARS.search(pattern)
    if not m:
        return pattern
    # After a wildcard the reach of a parent step depends on the matches and links the tool follows.
    if ".." in pattern[m.start():].split("/"):
        raise GlobTraversal
    literal = pattern[:m.start()]
    if "/" not in literal:
        return ""
    return literal[:literal.rindex("/")] or "/"


def pattern_reach(base, pattern):
    """An absolute pattern reaches its own root."""
    root = pattern_dir(pattern)
    return os.path.join(base, root) if base else root


def fill(node, reason):
    """The JSON is built from the data, never by splicing text into it."""
    if isinstance(node, str):
        return node.replace("{reason}", reason)
    if isinstance(node, list):
        return [fill(v, reason) for v in node]
    if isinstance(node, dict):
        return {k: fill(v, reason) for k, v in node.items()}
    return node


def refuse(hook, reason):
    """Returns the exit status to end with."""
    if hook is None:  # no validated protocol to answer in
        print(reason, file=sys.stderr)
        return 2
    deny = hook["deny"]
    if "stdout" in deny:
        print(json.dumps(fill(deny["stdout"], reason)))
    else:
        print(reason, file=sys.stdout if deny.get("stream") == "stdout" else sys.stderr)
    return deny["exit"]


# member_pointer and project_dir_env, both optional, are for --managed alone (lib/managed_member.py); agent_pointer, optional too, is for every hook
# (lib/run_owner.py)

HOOK_KEYS = ("input", "tool_pointer", "command_pointer", "cwd_pointer", "path_pointers", "tool_names", "glob_pointers", "member_pointer", "agent_pointer", "project_dir_env", "deny", "allow")


class HookError(Exception):
    """The hook protocol of a provider cannot be used."""


def _provider():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import provider  # here, not at the top: an import failure is then a refusal (see main)
    return provider


def _is_pointer(v):
    return isinstance(v, str) and v.startswith("/") and len(v) > 1


def _is_exit(v):
    return isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 255


def hook_problem(h):
    """What is wrong with hook protocol data, or None. Data that does not say everything the guard reads, or says more, is not used: a guard that
    misreads a call would pass it."""
    if not isinstance(h, dict):
        return "barrier.hook is not an object"
    for k in sorted(set(h) - set(HOOK_KEYS)):
        return "barrier.hook.%s is not a key of the hook protocol" % k
    if h.get("input") != "json-stdin":
        return "barrier.hook.input must be \"json-stdin\""
    for k in ("tool_pointer", "command_pointer") + tuple(k for k in ("cwd_pointer", "member_pointer", "agent_pointer") if k in h):
        if not _is_pointer(h.get(k)):
            return "barrier.hook.%s must be a JSON pointer (it starts with /)" % k
    if "project_dir_env" in h and not (isinstance(h["project_dir_env"], str) and re.fullmatch(r"[A-Z][A-Z0-9_]*", h["project_dir_env"])):
        return "barrier.hook.project_dir_env must be the name of an environment variable (A-Z, 0-9 and _)"
    pp = h.get("path_pointers", [])
    lists = pp if isinstance(pp, dict) else {"": pp}
    if not (isinstance(pp, (list, dict)) and set(lists) <= set(KINDS) | {""}
            and all(isinstance(v, list) and all(_is_pointer(p) for p in v) for v in lists.values())):
        return "barrier.hook.path_pointers must be a list of JSON pointers, or a map of %s to such lists" % "/".join(KINDS)
    names = h.get("tool_names")
    if not (isinstance(names, dict) and set(names) <= set(KINDS) and all(isinstance(v, list) and all(isinstance(n, str) for n in v) for v in names.values())):
        return "barrier.hook.tool_names must be a map of %s to lists of tool names" % "/".join(KINDS)
    seen = [n for v in names.values() for n in v]
    for n in sorted(set(seen)):
        if seen.count(n) > 1:
            return "barrier.hook.tool_names: the tool %s is listed twice" % n
    # Complete, not only well formed: a write tool with no path pointers would pass its calls unjudged.
    if not names.get("shell"):
        return "barrier.hook.tool_names.shell must list the tool that runs a command (without it no command is judged)"
    for kind in ("write", "read", "search"):
        if names.get(kind) and not path_pointers(h, kind):
            return "barrier.hook.path_pointers must give at least one pointer for %s (tool_names lists %s)" % (kind, ", ".join(names[kind]))
    gp = h.get("glob_pointers", {})
    readers = set(names.get("read") or ()) | set(names.get("search") or ())
    if not (isinstance(gp, dict) and all(isinstance(v, list) and v and all(_is_pointer(p) for p in v) for v in gp.values())):
        return "barrier.hook.glob_pointers must be a map of tool names to lists of JSON pointers"
    for n in sorted(set(gp) - readers):
        return "barrier.hook.glob_pointers names %s, which tool_names does not list as a read or search tool" % n
    deny = h.get("deny")
    if not (isinstance(deny, dict) and _is_exit(deny.get("exit")) and (("stdout" in deny) != ("stream" in deny))
            and set(deny) <= {"exit", "stream", "stdout"} and (deny.get("stream") in ("stderr", "stdout") if "stream" in deny else isinstance(deny["stdout"], dict))):
        return "barrier.hook.deny must be {exit, stream: stderr|stdout} or {exit, stdout: {...}}"
    if not (isinstance(h.get("allow"), dict) and set(h["allow"]) == {"exit"} and _is_exit(h["allow"]["exit"])):
        return "barrier.hook.allow must be {exit: N}"
    # A refusal must differ from a pass: with the stream form the exit is the only sign, with the stdout form the JSON must be an object that carries
    # the reason.
    if "stream" in deny and deny["exit"] == h["allow"]["exit"]:
        return "barrier.hook.deny.exit must differ from barrier.hook.allow.exit (a refusal that exits like an allow is read as an allow)"
    if "stdout" in deny and not _has_reason(deny["stdout"]):
        return "barrier.hook.deny.stdout must be a non-empty object with at least one string containing {reason} (otherwise a refusal says nothing a runtime reads as a denial)"
    return None


def _has_reason(node):
    """True when a string anywhere in node (a non-empty JSON value) contains the placeholder {reason}."""
    if isinstance(node, str):
        return "{reason}" in node
    if isinstance(node, list):
        return any(_has_reason(v) for v in node)
    if isinstance(node, dict):
        return any(_has_reason(v) for v in node.values())
    return False


def provider_hook(name):
    """With its definition, so that even MCP errors can use the hook's denial."""
    provider = _provider()
    try:
        d = provider.definition(name, "local")
    except provider.ProviderError as e:
        raise HookError(str(e))
    barrier = d.get("barrier") if isinstance(d.get("barrier"), dict) else {}
    if barrier.get("kind") != "hook":
        raise HookError("provider %s has no hook barrier (its barrier is %s), so there is no hook protocol to read"
                        % (name, repr(barrier["kind"]) if barrier.get("kind") else "not described"))
    why = hook_problem(barrier.get("hook"))
    if why:
        raise HookError("the hook protocol of provider %s cannot be used: %s" % (name, why))
    return barrier["hook"], d


def provider_mcp(hook, doc):
    mcp = doc.get("resources", {}).get("mcp")
    return checked_mcp(hook, mcp) if mcp is not None else None


def hook_of(name):
    """For member rendering."""
    hook, doc = provider_hook(name)
    provider_mcp(hook, doc)
    return hook


# --- MCP TOOLS: a member calls only the tools its role's tool packs give it (lib/packs_mcp.py has the rules). A name that starts as the runtime's MCP
# names do without having their form counts as an MCP call too, which no pack gives. The project and the role come from the registry line of the run. An
# MCP call names no path, so a member outside every run is known by `--project P --roles a,b` of its hook command, and the call must then be allowed for
# every one of those roles: the guard cannot tell which of them the task is.

def checked_mcp(hook, mcp):
    """Validate the names the hook must leave to pack authorization."""
    import packs_mcp
    # An unusable form would leave MCP calls unclaimed, and a tool the hook classifies would bypass pack authorization.
    form = packs_mcp.form_of(mcp)
    if form is None or re.search(r"[{}]", packs_mcp.PLACEHOLDER.sub("", form["rule"])):
        raise HookError("invalid MCP naming rule")
    packs_mcp.part(form["name_key"], "probe")
    if any(packs_mcp.is_claimed(form, name) for names in hook["tool_names"].values() for name in names):
        raise HookError("hook and MCP tool names overlap")
    return mcp


def shipped_defaults():
    """The unqualified hook, its acceptance key and its MCP names come from the same shipped definition."""
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import member_policy
    doc = member_policy.shipped().default
    hook = doc["barrier"]["hook"]
    why = hook_problem(hook)
    if why:
        raise HookError(why)
    try:
        mcp = doc["resources"]["mcp"]
        names = checked_mcp(hook, {k: mcp[k] for k in ("permission_rule", "name_key")})
    except Exception:
        # keep only the protocol, to refuse every call
        return None, hook, None
    return doc["provider"], hook, names


try:
    DEFAULT_RUNTIME, DEFAULT_HOOK, DEFAULT_MCP = shipped_defaults()
except Exception:
    # The dispatcher imports this module: refuse at the common entry point.
    DEFAULT_RUNTIME, DEFAULT_HOOK, DEFAULT_MCP = None, None, None

_MCP = [DEFAULT_MCP]  # the MCP names of the runtime whose hook this is; None: it has none, and no call is an MCP call
MEMBER = {"project": "", "roles": ()}  # whose member the hook command says this is
MANAGED = [False]  # the member is found from the hook's input (lib/managed_member.py)
MEMBER_PROJECT = re.compile(r"[a-z][a-z0-9]{0,23}\Z")  # as valid_project of lib/lib.sh
MEMBER_ROLE = re.compile(r"[a-z][a-z0-9-]*\Z")
MCP_NOTE = "Say in your report what you needed the tool for; the lead decides which tools a role is given"


class McpReason(MarshalReason):
    """A refusal of an MCP tool call: decide_call() ends it with MCP_NOTE."""


def read_member(argv):
    """("", ()) when it names neither, None when one is missing or malformed: the caller then refuses every call."""
    got = {}
    for opt in ("--project", "--roles"):
        if opt in argv:
            k = argv.index(opt)
            if k + 1 >= len(argv):
                return None
            got[opt] = argv[k + 1]
    if not got:
        return "", ()
    roles = tuple(got.get("--roles", "").split(","))
    if len(got) != 2 or not MEMBER_PROJECT.match(got["--project"]) or not all(MEMBER_ROLE.match(r) for r in roles):
        return None
    return got["--project"], roles


def registered_run(run):
    """The last line that names the run, or None. The run's own files are not read for this: a member can write them."""
    real, found = os.path.realpath(run), None
    for path, row in registry_rows():
        if path == real:
            found = row
    return found


def read_only_role(name):
    """True unless the role is known and of the write class: a role the guard cannot read is held to the read-only class."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import role
    try:
        return role.role_class(name) != "write"
    except Exception:
        return True


def mcp_refusal(call):
    """The reason a call of an MCP tool is refused, or None."""
    if call.kind is not None or not call.name or not _MCP[0]:
        return None
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import packs_mcp as M
    import paths as P
    form = M.form_of(_MCP[0])
    if not M.is_claimed(form, call.name):
        return None
    mark = os.environ.get(MEMBER_MARK)
    run = os.path.realpath(mark) if mark and is_run(os.path.realpath(mark)) else run_dir(call.cwd)
    if run:
        rec = registered_run(run) or {}
        project, role = rec.get("project"), rec.get("ability")
        if not (isinstance(project, str) and MEMBER_PROJECT.match(project) and isinstance(role, str) and MEMBER_ROLE.match(role)):
            return McpReason("the lead's registry names no project and role for the run %s, so the guard cannot tell which tool packs apply to the call of %s; a member "
                             "calls an MCP tool in a run the lead prepared for a stored project" % (run, M.shown(call.name)))
        if rec.get("class") not in ("write", "read-only"):
            return McpReason("the lead's registry has no valid class for the run %s, so the guard cannot authorize the call of %s" % (run, M.shown(call.name)))
        cases = [(role, is_review(run) or rec.get("class") == "read-only")]
    elif MEMBER["project"] and MEMBER["roles"]:
        project = MEMBER["project"]
        cases = [(r, CLASS == "read-only" or read_only_role(r)) for r in MEMBER["roles"]]
    else:
        return McpReason("no run directory is found from the directory of this call and the hook command does not say whose member this is, so the guard cannot tell "
                         "which tool packs apply to the call of %s; every member is rendered with its project and roles in the hook command "
                         "(the lead refreshes an older one)" % M.shown(call.name))
    for role, read_only in cases:
        why = M.refusal(P.conf(), project, role, read_only, call.name, form)
        if why:
            more = "" if len(cases) == 1 else (" (no run directory is found from the directory of this call, so the guard cannot tell which of the member's roles "
                                               "the task is, and the call must be allowed for each of %s)" % ", ".join(r for r, _ in cases))
            return McpReason(why + more)
    return None


# --- MEMBER SANDBOX: a shell call runs inside `qargi __box RUN` (lib/member_box.py). The requirement is read from the project's answers at every call:
# the member file holds no copy that could go stale. The envelope is one anchored pattern, no parser: the shell runs TOOL/bin/qargi with its standard
# input from a quoted heredoc, so nothing of the body is expanded or run outside the box, and the body ends at the one line that equals the tag.

_RUNTIME = [DEFAULT_RUNTIME]  # the key of the owner's acceptance; main sets it for --provider NAME
BOX_TAG = r"QARGI_BOX[A-Za-z0-9_]{0,32}"
BOX_RUN = r"(/[A-Za-z0-9._/-]+)"
PLAIN_PATH = re.compile(BOX_RUN + r"\Z")  # a path the shell reads as one word, unquoted
Need = collections.namedtuple("Need", "required project run row")  # run: the run the call is made in; row: its registry line


class SandboxUnread(Exception):
    """The guard cannot read whether the member sandbox holds the call: the message says why."""


def box_tool():
    """Keep __box on the checkout that selected the run registry."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import paths as P
    # Without overrides a different recorded installation would read live state, while this checkout prepared the run in its own .qargi.
    if not P.explicit():
        return P.tool_root()
    return P.installed_tool_root() or P.tool_root()


def box_line(tool, run):
    return "%s/bin/qargi __box %s <<'QARGI_BOX'" % (tool, run or "RUN")


def box_pattern(tool):
    return re.compile(r"\A" + re.escape(tool) + r"/bin/qargi __box " + BOX_RUN + r" <<'(" + BOX_TAG + r")'\n(?P<body>.*)\n\2\n?\Z", re.DOTALL)


def sandbox_acceptance(project):
    """({by, at, reason}), or None. Raises SandboxUnread when the answers cannot be read."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import paths as P
    import gated_answers as GA
    try:
        with open(os.path.join(P.conf(), "projects", project + ".json"), encoding="utf-8") as f:
            doc = json.load(f)
        if not isinstance(doc, dict):
            raise ValueError("not a JSON object")
        return GA.sandbox_acceptances(doc).get(_RUNTIME[0])
    except (OSError, ValueError, RecursionError, GA.Refused) as e:
        raise SandboxUnread("the answers of project %s cannot be read (%s), so the guard cannot tell whether the member sandbox holds this call; refusing it"
                            % (project, " ".join(str(e).split())[:200] or type(e).__name__))


def member_run(call):
    """The run the member mark names, else the nearest one above the call's directory, or None."""
    mark = os.environ.get(MEMBER_MARK)
    if mark and is_run(os.path.realpath(mark)):
        return os.path.realpath(mark)
    return run_dir(call.cwd) if call.cwd else None


HOOK_WITHOUT_PROJECT = ("qargi guard: the hook command names no project (--project P --roles a,b) and this call is made in a member's run (%s is set), so "
                        "the guard cannot tell whether the member sandbox holds the member; refusing every call until the member is refreshed "
                        "(qargi agent refresh NAME --project P), which writes its project and roles into the hook command." % MEMBER_MARK)


def sandbox_need(call):
    """Whether the member sandbox holds the call, and the project that is read from: the hook command's, else the one the registry records for the
    run. With neither, the call is judged without it."""
    run = member_run(call)
    row = (registered_run(run) or {}) if run else {}
    project = MEMBER["project"]
    if not project:
        p = row.get("project")
        project = p if isinstance(p, str) and MEMBER_PROJECT.match(p) else ""
    if not project:
        return Need(False, "", run, row)
    accepted = sandbox_acceptance(project)
    if CLASS == "read-only":
        write = False
    elif row and row.get("project") == project:
        write = row.get("class") == "write"
    else:
        write = bool(MEMBER["roles"]) and not any(read_only_role(r) for r in MEMBER["roles"])
    return Need(not (accepted and write), project, run, row)


def box_registry_row(run):
    """The last registry line for the directory RUN, only when it names the run as written; None also for a registry that is a link or cannot be
    read."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import paths as P
    reg, real, found = os.path.join(P.state(), REGISTRY), os.path.realpath(run), None
    if os.path.islink(reg) or not os.path.isfile(reg):
        return None
    try:
        with open(reg, encoding="utf-8", errors="replace") as f:
            for n, line in enumerate(f):
                if not n % 256:
                    tick()
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if isinstance(e, dict) and isinstance(e.get("run"), str) and os.path.realpath(e["run"]) == real:
                    found = e
    except OSError:
        return None
    return found if found and found.get("run") == run else None


def wrong_runtime(row):
    """A missing command request alone cannot identify an in-session run."""
    runtime = _RUNTIME[0]
    return (not runtime or "command_request" in row or row.get("in_session_runtime") != runtime
            or row.get("runtime", runtime) != runtime)


def box_run_refusal(run, row, need):
    """The reason the member may not work in the run, or None: it must be open, of the sandbox's project, of one of the member's roles, not of the
    write class for a read-only member, and the run the call is made in when there is one."""
    if not row:
        return "the lead's registry names no run %s (write the run directory as your task block gives it)" % run
    if row.get("closed") or row.get("cleaned"):
        return "the run %s is closed or cleaned" % run
    if wrong_runtime(row):
        return "the run %s is not for this in-session runtime" % run
    project = row.get("project")
    if not (isinstance(project, str) and MEMBER_PROJECT.match(project)):
        return "the lead's registry names no project for the run %s" % run
    if need.project and project != need.project:
        return "the run %s is a run of project %s, not of %s" % (run, project, need.project)
    cls = row.get("class")
    if cls not in ("write", "read-only"):
        return "the lead's registry has no valid class for the run %s" % run
    if MEMBER["roles"] and row.get("ability") not in MEMBER["roles"]:
        return "the run %s is a run of the role %s, which is not one of this member's roles (%s)" % (run, row.get("ability"), ", ".join(MEMBER["roles"]))
    if CLASS == "read-only" and cls != "read-only":
        return "the run %s is of the write class and this member is of the read-only class" % run
    if need.run and os.path.realpath(run) != need.run:
        return "the run %s is not the run this call is made in (%s)" % (run, need.run)
    return None


def box_refusal(need, tool, why, code="member-box-envelope"):
    """Why, and the exact envelope to use instead."""
    held = ("the member sandbox holds the members of project %s" % need.project) if need.project else "this is an envelope of the member sandbox"
    return with_code(code, "qargi guard: %s, and %s, so a shell command runs only inside its envelope: the line %s, the command on the lines after it, and a last "
                           "line QARGI_BOX (the BOX: line of your CARD; RUN is the run directory of your task block)." % (why, held, box_line(tool, need.run if need.run else None)))


def enveloped(call, need):
    """(refusal, body call): the body is judged as the command, in the clone; (None, None) when the command is no envelope and the sandbox does not
    hold it."""
    command = call.command or ""
    if "\0" in command or len(command) > MAX_COMMAND:
        return raw_refusal(command), None
    tool = box_tool()
    if not PLAIN_PATH.match(tool):
        return ("qargi guard: the tool root %s cannot be written as one word in a command, so no envelope of the member sandbox can name it; refusing the call "
                "until qargi is installed in a plain directory." % json.dumps(tool)), None
    m = box_pattern(tool).match(command)
    if not m:
        if not need.required:
            return None, None
        return box_refusal(need, tool, "this command is not the envelope"), None
    run, tag, body = m.group(1), m.group(2), m.group("body")
    if tag in body.split("\n"):
        return box_refusal(need, tool, "a line of the envelope's body is its closing line %s, which would end the body early and run the rest outside the box" % tag), None
    why = box_run_refusal(run, box_registry_row(run), need)
    if why:
        return box_refusal(need, tool, why, "member-box-run"), None
    return None, Call(call.kind, call.name, body, "", os.path.join(run, "clone"))


def file_registry():
    """Read all candidate registries before considering a writer exception."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import paths_doc
    _, latest = paths_doc.sandbox_registries(sorted(state_dirs()), tick=tick)
    return {path: row for path, (row, _) in latest.items()}


def file_refusal(call, need):
    """The refusal of a file tool's call, or None: the resolved path must be one the box of the member's run shows (written: binds writable). The
    run is the one the call is made in, else the one the path lies in."""
    if call.path:
        full = resolve(call.cwd, call.path)
    elif call.kind == "search":
        full = os.path.realpath(call.cwd)
    elif not need.required:
        return None
    else:
        return with_code("member-box-path", "qargi guard: the call of %s names no path, and the member sandbox holds the members of project %s, so it is not available "
                                            "to an agent." % (call.name, need.project))
    write = call.kind == "write"
    enclosing = run_dir(full if os.path.isdir(full) else os.path.dirname(full))
    run = need.run or enclosing
    # A later row can move or release a TMP, so only the latest row of a run counts and retires an earlier match.
    search = call.kind == "search"
    targets = {path: (None, False) for path in (run, enclosing) if path}
    for path, row in registry_rows():
        tick()
        if path == run or path == enclosing:
            targets[path] = (row, False)  # check these runs even if closed or cleaned
            continue
        if "cleaned" in row:
            continue
        tmp = registered_tmp(row)
        contains = tmp is not None and inside(full, tmp)
        touches_run = inside(full, path) or (search and inside(path, full))
        # A missing command RUN, or one stripped of its markers, stays reserved: it can deny a path but cannot supply a box.
        if contains or (search and tmp and inside(tmp, full)) or (touches_run and ("command_request" in row or run_like(path))):
            targets[path] = (row, contains)
    # An external TMP can outlive RUN until cleanup and can deny access even inside another run's view. Only a live run that contains the target can
    # supply a box.
    for target, (row, contains) in targets.items():
        tick()
        if contains and not run and is_run(target):
            run = target
        if need.required and target == run:
            continue
        if (need.project or row) and wrong_runtime(row or {}):
            return with_code("member-box-run", "qargi guard: the target run is not for this in-session runtime.")
    if not need.required:
        return None
    held = "the member sandbox holds the members of project %s, so %s reaches only what the box of the member's run shows" % (need.project, call.name)
    if not run:
        return with_code("member-box-path", "qargi guard: %s lies in no run of the lead's registry and this call is made in none, and %s; name a path in the clone, "
                                            "OUT or TMP of your run, or read it with a shell command in the envelope." % (call.path or full, held))
    row = targets[run][0] or {}
    why = box_run_refusal(run, row, need)
    if why:
        return with_code("member-box-run", "qargi guard: %s, and %s." % (why, held))
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import member_sandbox
    if not member_sandbox.visible(full, row, write=write, search=search, tick=tick):
        return with_code("member-box-path", "qargi guard: the box of the run %s does not %s %s (resolved: %s), and %s; %s the clone, OUT or TMP of your run."
                         % (run, "let a member write" if write else "show", call.path or full, full, held, "write in" if write else "read"))
    return None


def managed_refusal(run, row):
    """Or None: the member is found by its name, and a call in a run the lead gave to another one is refused."""
    if not (MANAGED[0] and row):
        return None
    project, role, cls = row.get("project"), row.get("ability"), row.get("class")
    if project != MEMBER["project"]:
        why = "a run of project %s, not of %s" % (json.dumps(project), MEMBER["project"])
    elif role not in MEMBER["roles"]:
        why = "a run of the role %s, which is not one of this member's roles (%s)" % (json.dumps(role), ", ".join(MEMBER["roles"]))
    elif CLASS == "read-only" and cls != "read-only":
        why = "of the class %s and this member is of the read-only class" % json.dumps(cls)
    else:
        return None
    return with_code("member-box-run", "qargi guard: the lead's registry says that the run %s this call is made in is %s." % (run, why))


# What bash sets itself, whatever its environment holds.
SHELL_OWN = {"PWD", "OLDPWD", "RANDOM", "SRANDOM", "SECONDS", "LINENO", "PPID", "UID", "EUID", "GROUPS", "IFS", "BASHPID", "BASH_VERSION", "EPOCHSECONDS", "EPOCHREALTIME", "PIPESTATUS"}


def unseen_variable(command):
    """A managed hook may lack the environment of the member's shell. A command that expands a variable missing here, and does not surely set it,
    is refused: with the value the guard might have refused the path."""
    if "$" not in command:
        return None
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import shell_vars
    _DEADLINE[0] = _CLOCK[0]() + BUDGET
    try:
        name = shell_vars.unseen(command, lambda n: n in SHELL_OWN or n in os.environ, lambda toks: skip_wrappers(toks)[0], command_program, tick)
    except TooSlow:
        return with_code("member-managed-variable", "qargi guard: reading the variables of the command took longer than %d seconds; refusing the call." % BUDGET)
    if name is None:
        return None
    return with_code("member-managed-variable", "qargi guard: the command expands the variable %s, whose value the managed hook does not see, so the guard cannot tell what "
                     "the command names; refusing the call." % name[:80])


# The id of the agent that makes the call: "" when the input has none, None when the runtime's definition does not say where it is.
AGENT = [None]


def agent_id(hook, data):
    if not hook.get("agent_pointer"):
        return None
    import run_owner
    try:
        value = pointer(data, hook["agent_pointer"])
    except TypeError:
        value = None
    return value if isinstance(value, str) and run_owner.AGENT.match(value) else ""


def runs_reached(call, need, body):
    """The runs that a call which passed every other rule works in: the one it is made in, the one its envelope names, the one its path lies in,
    and for a search those inside its path."""
    named = {need.run} if need.run else set()
    boxed = {os.path.realpath(os.path.dirname(body.cwd))} if body else set()
    rows = dict(registry_rows())
    if call.kind in ("write", "read", "search") and (call.path or call.kind == "search") and not (need.required and need.run):
        full = resolve(call.cwd, call.path) if call.path else os.path.realpath(call.cwd)
        above = [(place, run) for run, row in rows.items() if "cleaned" not in row for place in (run, registered_tmp(row)) if place and inside(full, place)]
        if above:
            named.add(max(above, key=lambda x: len(x[0]))[1])
        if call.kind == "search":
            named.update(run for run, row in rows.items() if any(place and inside(place, full) for place in (run, registered_tmp(row))))
    return sorted(boxed | {run for run in named if run in rows and "cleaned" not in rows[run]})


def owner_refusal(call, need, body=None):
    """Or None. The last rule of all: it ties the agent to the run, which a call refused anyway must not do."""
    if AGENT[0] is None:
        return None
    runs = runs_reached(call, need, body)
    if not runs:
        return None
    if not AGENT[0]:
        return with_code("member-agent-id", "qargi guard: the hook's input names no agent, and the call works in the run %s; refusing the call." % runs[0])
    if len(runs) > 1:
        return with_code("member-run-owner", "qargi guard: the call reaches more than one run (%s), and an agent works in one run." % ", ".join(runs))
    import run_owner
    try:
        run_owner.claim(AGENT[0], runs[0])
    except run_owner.Taken as e:
        return with_code("member-run-owner", "qargi guard: %s." % e)
    except run_owner.Unusable as e:
        return with_code("member-run-owner-record", "qargi guard: the record of the agents and their runs: %s; refusing the call." % e)
    return None


def screen(call):
    """judge() with the member sandbox in front: the refusal a call earns, or None."""
    if call.kind not in KINDS:
        clear_caches()
        run = member_run(call) if MANAGED[0] or AGENT[0] is not None else None
        row = registered_run(run) if run else None
        return managed_refusal(run, row) or judge(call) or owner_refusal(call, Need(False, "", run, row))
    clear_caches()
    try:
        mark = os.environ.get(MEMBER_MARK)
        if mark is not None and (not mark or not is_run(os.path.realpath(mark))):
            return with_code("member-box-run", "qargi guard: the member mark does not name a run.")
        if call.kind != "shell":
            _DEADLINE[0] = _CLOCK[0]() + BUDGET
            try:
                _FILE_RUNS[0] = file_registry()
            except (OSError, ValueError, RecursionError):
                return with_code("member-box-run", "qargi guard: cannot validate the registry of local runs.")
        need = sandbox_need(call)
        why = managed_refusal(need.run, need.row)
        if why:
            return why
        if need.run and (need.project or need.row) and wrong_runtime(need.row):
            return with_code("member-box-run", "qargi guard: the current run is not for this in-session runtime.")
        if call.kind == "shell":
            why, body = enveloped(call, need)
        else:
            if need.run and ("closed" in need.row or "cleaned" in need.row):
                return with_code("member-box-run", "qargi guard: the current run is closed or cleaned.")
            why, body = file_refusal(call, need), None
            tick()
        return (why or judge(body or call) or (unseen_variable(call.command) if MANAGED[0] and call.kind == "shell" and body is None else None)
                or owner_refusal(call, need, body))
    except TooSlow:
        return with_code("member-box-run", "qargi guard: checking the registry of local runs took longer than %d seconds." % BUDGET)
    except SandboxUnread as e:
        return "qargi guard: %s." % e
    finally:
        _FILE_RUNS[0] = _DEADLINE[0] = None
        clear_caches()


# --- the decisions

def clear_caches():
    """A call is judged from one reading of the files and the environment; a judge that outlives one call must not keep them."""
    _BRACE_WORK[0] = 0
    _HOLD[0] = HOLD_DIRS
    _QUOTED_LEAD[0] = False
    for cache in (_RESOURCE_DIRS, _ROOTS, _KEY_DIRS, _SEALED, _STATE):
        cache.clear()
    for f in (line_assignments, real_dir, resolve, run_like, in_a_clone, run_dir, protected, key_named, ability_of, run_class, brace_expand, run_tmps, tmp_run, pass_writes,
              command_program, program_effects):
        f.cache_clear()


def raw_refusal(command):
    """The refusal of a command the guard does not read at all, or None."""
    if "\0" in command:
        return "qargi guard: a NUL byte in a command cuts it short for the shell and hides the rest from this check, so it is not available to an agent. Write the text without it."
    if len(command) > MAX_COMMAND:
        return ("qargi guard: a command of more than %d characters cannot be checked in the time the hook has, so it is not available to an agent. "
                "Write the text to a file with the Write tool, or run it in parts." % MAX_COMMAND)
    return None


def judge(call):
    """The refusal, a sentence for the member that ends in what to do instead, or None."""
    why = raw_refusal(call.command or "") if call.kind == "shell" else None
    if why:
        return why
    clear_caches()
    if _DEADLINE[0] is None:  # screened file calls already spent part of this budget
        _DEADLINE[0] = _CLOCK[0]() + BUDGET
    try:
        _OUT[0] = out_dir(call)
        result = decide_call(call)
        if call.kind != "shell":
            tick()
        return result
    except TooNested:
        return ("qargi guard: substitutions nested more than %d deep cannot be checked in the time the hook has, so the command is not available to an agent. "
                "Write it in parts." % MAX_NESTED)
    except TooDeep as e:
        if e.unreadable:
            return ("qargi guard: a directory this command removes, moves or copies over holds a directory the guard cannot read (%s), which could hold a project's skills or "
                    "agents directory, so it is not available to an agent. Make that directory readable, or remove or move the other parts." % e)
        return ("qargi guard: a directory this command removes, moves or copies over holds too many directories to look through for a project's skills or agents directory (%s), "
                "so it is not available to an agent. Remove or move its parts." % e)
    except TooBroad as e:
        return ("qargi guard: a glob in this command names too many directories to check (%s), so it is not available to an agent. "
                "Write a narrower path." % e)
    except TooManyBraces:
        return ("qargi guard: a brace expression in this command stands for more than %d words (or the braces of the command for more than %d), which cannot be checked one by one "
                "in the time the hook has, so it is not available to an agent. Write the paths out or run it in parts." % (MAX_BRACE, MAX_BRACE_WORK))
    except TooManyValues:
        return ("qargi guard: a value of this command built from other variables is longer than %d characters, or a word built from variables stands for more than %d words, "
                "which cannot be followed one by one in the time the hook has, so it is not available to an agent. Write the paths out or run it in parts."
                % (MAX_VALUE_LEN, MAX_BRACE))
    except TooManyItems as e:
        return ("qargi guard: %s hands its command more than %d values (or lines) to read one by one, which cannot be checked in the time the hook has, so it is "
                "not available to an agent. Run it in parts." % (e, MAX_XARGS if str(e) == "xargs" else MAX_PARALLEL))
    except XargsUnjoined as e:
        return ("qargi guard: an xargs command that a quoted or escaped ; | & or newline cuts into pieces could not be read whole (%s), so it is not available "
                "to an agent. Write the replacement string and the words around it without such separators." % e)
    except TooManyDirs:
        return ("qargi guard: this command changes directory in more than %d ways the guard cannot tell apart (a cd inside ( ), a substitution, a condition or a pipe may "
                "or may not change where the next command runs), so it is not available to an agent. Write it in parts." % MAX_DIRS)
    except TooSlow:
        return ("qargi guard: checking this command took longer than %d seconds, so it is not available to an agent. "
                "Run it in smaller parts." % BUDGET)
    finally:
        _DEADLINE[0] = _OUT[0] = None
        _QUOTED_LEAD[0] = False


QUOTED = re.compile(r"[\"']|<<")
TEXT_HINT = (" The guard cuts a command at every ; && || | and newline, inside quotes and heredocs too (not when every command of the line is echo, cat, tee, grep, egrep, fgrep "
             "or git commit|log|status|diff|show|add, possibly with head, tail, wc, true or false, and no comment, escaping backslash or substitution; a commit message in a quoted heredoc, "
             "git commit -m \"$(cat <<'EOF' ... EOF)\", is text too; a qargi verb is text also when every command of the line is echo, cat, tee, grep, egrep, fgrep, head, tail, wc, true, "
             "false, cd, pushd, popd or printf without -v, in a single-quoted string or a heredoc body in which nothing expands): if the verb is only text (a commit message, a note), "
             "write the text to a file with your file tool and commit with git commit -F FILE.")


def decide_call(call):
    why = mcp_refusal(call)
    if why:
        return "qargi guard: %s. %s." % (why, MCP_NOTE)
    hint = TEXT_HINT if call.kind == "shell" and QUOTED.search(call.command or "") else ""
    PLACES_EXPORTED[0] = not is_review(run_dir(call.cwd or ""))
    why = blocked(call.command) if call.kind == "shell" else None
    if why:
        return framed(coded(why, "member-push"), "qargi guard: %s. Agents never push; return patches instead.%s" % (why, hint))
    why = skill_refusal(call)
    if isinstance(why, MarshalReason):
        return framed(why, "qargi guard: %s.%s" % (why, hint if type(why) in (MarshalReason, TextReason) else ""))
    if why:
        return framed(why, "qargi guard: %s. Only a person, through qargi's own skills, changes a skill; propose the change in your report.%s" % (why, hint))
    why = review_refusal(call)
    if isinstance(why, MarshalReason):
        return framed(why, "qargi guard: %s." % why)
    if why:
        return framed(why, "qargi guard: %s. A review reads the work and writes its report to OUT." % why)
    why = (shell_unread(call.command) or handed_unread(call.command)) if call.kind == "shell" else None
    if why:
        return UNREAD_MESSAGE % why
    return None


UNREAD_MESSAGE = ("qargi guard: the guard cannot read this shell construct (%s), at the top of the line, in a substitution or in a command line handed to a "
                  "shell, so the command is not available to an agent; write the command plainly: a script in a file written with your file tool and run as "
                  "`bash FILE`, text in plain quotes.")


def decide(hook):
    global CLASS
    raw = sys.stdin.buffer.read()  # bytes, so that text the guard cannot decode is told from text that is no JSON
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return refuse(hook, "qargi guard: the input is not valid UTF-8, so the guard cannot read the call; refusing it.")
    try:
        data = json.loads(text)
    except ValueError as e:
        # every protocol sends JSON: empty or cut-off input is a call the guard cannot read, not one to let through
        what = "is empty" if not text.strip() else "is not valid JSON (%s)" % str(e).splitlines()[0][:100]
        return refuse(hook, "qargi guard: the hook input %s, so the guard cannot read the call; refusing it." % what)
    if MANAGED[0]:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import managed_member
        try:
            who = managed_member.resolve(hook, data, _RUNTIME[0], pointer)
        except managed_member.Unresolved as e:
            return refuse(hook, with_code(e.code, "qargi guard: %s; refusing the call." % e))
        MEMBER["project"], MEMBER["roles"], CLASS = who.project, who.roles, who.cls
    AGENT[0] = agent_id(hook, data)
    if MANAGED[0] and not AGENT[0]:  # a session started as an agent has the member's name and no id: nothing keeps it apart from the others
        return refuse(hook, with_code("member-agent-id", "qargi guard: " + (
            "the definition of the runtime %s does not say where its hook names the agent (barrier.hook.agent_pointer)" % _RUNTIME[0] if AGENT[0] is None else
            "the hook's input names no agent (%s is missing, empty or no id)" % hook["agent_pointer"]) + "; refusing the call."))
    try:
        call = parse_call(hook, data)
    except GlobTraversal:
        return refuse(hook, with_code("member-box-path", "qargi guard: a glob with a .. path component after a wildcard can leave the search directory."))
    why = screen(call)
    return refuse(hook, why) if why else hook["allow"]["exit"]


def main():
    global CLASS
    _MCP[0] = DEFAULT_MCP
    _RUNTIME[0] = DEFAULT_RUNTIME
    name = read_provider(sys.argv[1:])
    hook = DEFAULT_HOOK
    if name is not None:
        hook = None
        try:
            if not name:
                raise HookError("--provider needs the name of a provider")
            hook, doc = provider_hook(name)
            if DEFAULT_MCP is not None:
                _MCP[0] = provider_mcp(hook, doc)
                _RUNTIME[0] = name
        except Exception as e:
            # only a validated explicit hook can supply its denial protocol
            if DEFAULT_MCP is not None:
                return refuse(hook, "qargi guard: cannot use the hook protocol of provider %s (%s); refusing every call until the hook command or the definition is fixed."
                              % (name or "?", e))
    if DEFAULT_MCP is None:
        return refuse(hook, "qargi guard: cannot read the shipped member policy, refusing every call.")
    MANAGED[0] = any(a.startswith("--managed") for a in sys.argv[1:])
    if MANAGED[0]:
        if sorted(sys.argv[1:]) != sorted(["--managed"] + ([] if name is None else ["--provider", name])):
            return refuse(hook, with_code("member-managed-hook", "qargi guard: --managed takes no option but --provider NAME (the member's project, roles and class come "
                                                            "from the registry of members); refusing every call until the hook command is fixed."))
        CLASS, MEMBER["project"], MEMBER["roles"] = "", "", ()
        return decided(hook)
    cls = read_class(sys.argv[1:])
    if cls not in CLASSES:
        return refuse(hook, "qargi guard: unknown class %r in the hook command; refusing every call until the member is refreshed." % cls)
    CLASS = cls
    who = read_member(sys.argv[1:])
    if who is None:
        return refuse(hook, "qargi guard: the hook command does not name the member's project and roles in a way the guard can read (--project P --roles a,b); "
                            "refusing every call until the member is refreshed.")
    MEMBER["project"], MEMBER["roles"] = who
    if not who[0] and MEMBER_MARK in os.environ:
        return refuse(hook, with_code("member-hook-stale", HOOK_WITHOUT_PROJECT))
    return decided(hook)


def decided(hook):
    """decide(), where an error is a refusal."""
    try:
        return decide(hook)
    except Unreadable as e:  # the message names it
        return refuse(hook, "qargi guard: %s." % e)
    except Exception as e:  # fail closed: a guard that cannot decide refuses
        return refuse(hook, "qargi guard: internal error (%s: %s); refusing the call because the guard could not check it."
                      % (type(e).__name__, e))


if __name__ == "__main__":
    sys.exit(main())
